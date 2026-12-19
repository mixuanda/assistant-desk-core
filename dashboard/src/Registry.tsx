import { useState } from "react";
import {
  ArrowRight,
  Bot,
  ChevronRight,
  Cpu,
  KeyRound,
  Link2,
  MoreHorizontal,
  Plus,
  Power,
  RadioTower,
  Server,
  Settings2,
} from "lucide-react";
import {
  age,
  api,
  Avatar,
  Badge,
  Confirm,
  CopyText,
  Empty,
  ErrorLine,
  Form,
  fullTime,
  go,
  Heading,
  Json,
  KeyValues,
  list,
  message,
  nameOf,
  Panel,
  Reveal,
  short,
  sizes,
  split,
  Tabs,
  titleCase,
  useDesk,
  useResource,
  val,
  Wait,
} from "./ui";
import type { Agent, AgentRole, Connection, Session, Worker } from "./types";
import { AccessSummary, dispatchLabel } from "./ClientAccess";
import { TaskForm } from "./Tasks";
import { CredentialForm } from "./Ops";
import { InboxProbe } from "./McpSetup";

function Permissions({
  current = ["read", "inbox", "execute"],
}: {
  current?: string[];
}) {
  const rights = {
    read: "Read assigned work",
    inbox: "Read and acknowledge events",
    execute: "Execute assigned tasks",
    dispatch: "Delegate within this account boundary",
    approve: "Approve independent reviews",
    tools: "Request approved connector operations",
  };
  return (
    <fieldset>
      <legend>Permissions</legend>
      <div className="checks">
        {Object.entries(rights).map(([v, label]) => (
          <label key={v}>
            <input
              type="checkbox"
              value={v}
              name="permissions"
              defaultChecked={current.includes(v)}
            />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
export function AgentForm({
  local = false,
  coordinator = false,
}: {
  local?: boolean;
  coordinator?: boolean;
}) {
  const { catalog, p, overview, refresh, close, notify, project } = useDesk();
  const pilot = project.pilots_only;
  const choices = Object.entries(catalog.agents).filter(
    ([, client]) =>
      (!coordinator || client.external_client) &&
      (!pilot || client.external_client || client.adapter === "text"),
  );
  const [provider, change] = useState(() =>
      coordinator
        ? [
            "dot",
            "duet",
            "chatgpt",
            "cowork",
            "work",
            "gemini",
            "gemini-agent",
          ].find(
            (k) =>
              catalog.agents[k] &&
              !overview.agents.some(
                (a) => a.provider === k && a.role === "coordinator",
              ),
          ) || "custom"
        : "text",
    ),
    [boundary, setBoundary] = useState(
      pilot || provider === "gemini-agent" ? "organization" : "personal",
    );
  const [alias, setAlias] = useState<string>();
  const [custom, choose] = useState("external");
  const [node, setNode] = useState("");
  const [clientMode, setClientMode] = useState(
    coordinator || pilot ? "external" : "worker",
  );
  const spec = catalog.agents[provider];
  const [role, setRole] = useState(coordinator ? "coordinator" : "executor");
  const suggestedName =
    (coordinator || spec.suggested_role === "coordinator") &&
    provider !== "custom"
      ? spec.name
      : local && provider === "text"
        ? "Text analyst"
        : "";
  const cliClient = spec.external_client && spec.adapter !== "external";
  const adapter =
    cliClient && clientMode === "external"
      ? "external"
      : provider === "custom" && custom !== "external"
        ? "custom-node"
        : spec.adapter;
  const { data: connections } = useResource<Connection[]>(p + "/connections");
  const workers = overview.workers.filter(
    (w) =>
      w.enabled &&
      (adapter === "text" ||
        (adapter === "model-api") === (w.kind === "managed")),
  );
  const selectedWorker =
    workers.find((w) => w.id === node) ||
    workers.find(
      (w) => w.availability === "online" && w.adapters.includes(adapter),
    ) ||
    workers[0];
  const linked =
    connections?.filter(
      (c) =>
        c.status === "connected" &&
        c.boundary === boundary &&
        c.provider === provider,
    ) || [];
  return (
    <Form
      label={coordinator ? "Register coordinator" : "Register agent"}
      submit={async (f) => {
        const agent = await api<Agent>(p + "/agents", "POST", {
          name: val(f, "name"),
          provider,
          adapter: adapter === "custom-node" ? val(f, "custom") : adapter,
          boundary,
          account: val(f, "account"),
          service_id: val(f, "service_id") || undefined,
          role,
          models: split(val(f, "models")),
          capabilities: split(val(f, "capabilities")),
          permissions: list(f, "permissions"),
          worker_id: val(f, "worker_id") || undefined,
          connection_id: val(f, "connection_id") || undefined,
        });
        refresh();
        close();
        notify(agent.name + " registered");
      }}
    >
      {coordinator && (
        <p>
          Coordinators delegate tasks and receive updates through MCP or REST.
          Registration creates an identity only. Connect each client separately.
        </p>
      )}
      <div className="fields">
        <label>
          Provider or client
          <select
            value={provider}
            onChange={(e) => {
              const next = e.target.value;
              if (pilot || next === "gemini-agent") setBoundary("organization");
              else if (provider === "gemini-agent") setBoundary("personal");
              change(next);
              setNode("");
              if (!coordinator) {
                setRole(catalog.agents[next].suggested_role || "executor");
                setClientMode(pilot ? "external" : "worker");
                choose("external");
              }
            }}
          >
            {choices.map(([k, a]) => (
              <option key={k} value={k}>
                {a.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Agent name
          <input
            name="name"
            required
            placeholder="e.g. Researcher"
            value={alias ?? suggestedName}
            onChange={(e) => setAlias(e.target.value)}
          />
        </label>
      </div>
      <div className="notice">
        <span>
          <b>
            {spec.status} · {adapter}
          </b>
          <br />
          {cliClient && adapter === "external"
            ? "Use a separate scoped credential from this client. Assign work to a worker identity for CLI execution."
            : spec.note}
        </span>
      </div>
      {!pilot && !coordinator && cliClient && (
        <label>
          Connection method
          <select
            value={clientMode}
            onChange={(e) => setClientMode(e.target.value)}
          >
            <option value="worker">Paired worker · CLI execution</option>
            <option value="external">External client · MCP / REST</option>
          </select>
        </label>
      )}
      {!pilot && !coordinator && provider === "custom" && (
        <label>
          Execution method
          <select value={custom} onChange={(e) => choose(e.target.value)}>
            <option value="external">External MCP / REST</option>
            <option value="node">Custom worker</option>
          </select>
        </label>
      )}
      {["custom", "local-model"].includes(provider) && (
        <label>
          Underlying service for independent reviews
          <input
            name="service_id"
            maxLength={128}
            placeholder="Shared service ID, e.g. openai"
          />
          <small>
            Use the same ID across models and accounts. Without it this service
            cannot count toward an independent service review.
          </small>
        </label>
      )}
      {adapter === "custom-node" && (
        <label>
          Adapter ID
          <input
            name="custom"
            required
            pattern="custom-.+"
            placeholder="custom-review"
          />
        </label>
      )}
      <div className="fields">
        <label>
          Account boundary
          <select
            value={boundary}
            onChange={(e) => setBoundary(e.target.value)}
          >
            {!pilot && <option>personal</option>}
            <option>organization</option>
          </select>
        </label>
        <label>
          Account label
          <input
            name="account"
            key={provider + boundary}
            defaultValue={
              ["text", "local-model"].includes(provider)
                ? "local"
                : role === "coordinator" && suggestedName
                  ? suggestedName + " " + boundary
                  : ""
            }
            placeholder="Local alias, no credentials"
            required
          />
        </label>
        {!coordinator && (
          <label>
            Role
            <select
              name="role"
              value={role}
              onChange={(e) => setRole(e.target.value)}
            >
              <option>executor</option>
              <option>coordinator</option>
              <option>reviewer</option>
            </select>
          </label>
        )}
        {adapter !== "external" && (
          <label>
            Execution environment
            <select
              required
              name="worker_id"
              value={selectedWorker?.id || ""}
              onChange={(e) => setNode(e.target.value)}
            >
              {!workers.length && <option value="">No eligible worker</option>}
              {workers.map((w) => (
                <option value={w.id} key={w.id}>
                  {w.name} · {w.kind}
                  {w.adapters.includes(adapter) ? " · " + adapter : ""}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {adapter !== "external" && !workers.length && (
        <a className="see" href="#/workers">
          Configure a compatible worker first <ChevronRight />
        </a>
      )}
      {selectedWorker &&
        ["codex", "agy", "claude-code", "gemini-cli"].includes(adapter) &&
        !selectedWorker.adapters.includes(adapter) && (
          <div className="notice">
            {selectedWorker.resources.cli_login?.[adapter] === false
              ? "The provider login check failed. Sign in on the dedicated worker and check its next heartbeat."
              : "This worker has not advertised " +
                adapter +
                ". Tasks will wait until the matching adapter is available."}
          </div>
        )}
      {adapter === "model-api" && (
        <label>
          Verified API connection
          <select name="connection_id" required>
            {!linked.length && <option value="">No matching connection</option>}
            {linked.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <a className="see" href="#/connections">
            Configure and test credentials
          </a>
        </label>
      )}
      <label>
        Capabilities
        <input
          name="capabilities"
          key={provider + adapter + role}
          placeholder="research, review, summarize"
          defaultValue={
            role === "coordinator"
              ? "task coordination, inbox"
              : provider === "text"
                ? "text-analysis"
                : ""
          }
        />
      </label>
      {adapter === "local-model" ? (
        <label>
          Pinned model ID
          <input
            key={selectedWorker?.id || "unpaired"}
            name="models"
            defaultValue={selectedWorker?.resources.local_model || ""}
            placeholder="Exact model from the worker"
            required
            readOnly={!!selectedWorker?.resources.local_model}
          />
          <small>
            {selectedWorker?.adapters.includes("local-model")
              ? "The node reported this model in its latest heartbeat."
              : "Start the paired worker with --adapters local-model --local-model MODEL_ID. Jobs wait until the server reports this model."}
          </small>
        </label>
      ) : (
        !coordinator &&
        adapter !== "text" && (
          <label>
            Allowed model IDs
            <input
              name="models"
              placeholder="Comma-separated, first is default"
              required={adapter === "model-api"}
            />
          </label>
        )
      )}
      <Permissions
        key={provider + adapter + role + boundary}
        current={
          role === "coordinator"
            ? ["read", "inbox", "dispatch"]
            : role === "reviewer"
              ? ["read", "approve"]
              : undefined
        }
      />
      <small>
        Role selects initial grants. Review each permission before saving.
      </small>
    </Form>
  );
}

type Grant = { connection_id: string; operations: Record<string, unknown> };
function ToolAccess({ agent }: { agent: Agent }) {
  const { p, catalog, refresh, close, notify } = useDesk();
  const path = p + "/agents/" + agent.id + "/tools";
  const { data: grants, error } = useResource<Grant[]>(path);
  const { data: connections, error: connError } = useResource<Connection[]>(
    p + "/connections",
  );
  const [selected, select] = useState("");
  if (!grants || !connections) return <Wait error={error || connError} />;
  const options = connections.filter(
    (c) =>
      c.boundary === agent.boundary &&
      ((c.status === "connected" &&
        c.config.operations?.length &&
        (!["google", "microsoft"].includes(c.provider) ||
          c.config.oauth_use === "agent")) ||
        grants.some((g) => g.connection_id === c.id)),
  );
  if (!options.length)
    return (
      <Empty
        title="No matching connection"
        body="Verify a connector in the same account boundary and select its operations. Google and Microsoft require a dedicated agent client."
        action={
          <a className="button" href="#/connections" onClick={close}>
            Open connections
          </a>
        }
      />
    );
  const conn = options.find((c) => c.id === selected) || options[0];
  const current = grants.find((g) => g.connection_id === conn.id);
  const ownerOnly =
    ["google", "microsoft"].includes(conn.provider) &&
    conn.config.oauth_use !== "agent";
  return (
    <Form
      label={ownerOnly ? "Revoke previous grant" : "Save tool access"}
      submit={async (f) => {
        await api(path + "/" + conn.id, "PUT", { operations: list(f, "ops") });
        refresh();
        close();
        notify("Tool access updated");
      }}
    >
      <label>
        Connection
        <select value={conn.id} onChange={(e) => select(e.target.value)}>
          {options.map((c) => (
            <option value={c.id} key={c.id}>
              {c.name} · {c.status}
            </option>
          ))}
        </select>
      </label>
      <KeyValues
        items={{
          Agent: agent.name,
          Boundary: agent.boundary,
          Identity: conn.identity,
          Provider: catalog.connections[conn.provider].name,
        }}
      />
      <div className="notice">
        {ownerOnly
          ? "This older grant is inactive. Revoke it and connect a dedicated agent client to issue a new grant."
          : "Only a credential with the tools scope can request these operations. Each request needs an owner decision before the provider is contacted."}
      </div>
      <fieldset key={conn.id}>
        <legend>Allowed requests</legend>
        <div className="checks scroll">
          {conn.config.operations?.map((k) => (
            <label
              key={k}
              title={
                catalog.connections[conn.provider].operations[k].description
              }
            >
              <input
                type="checkbox"
                name="ops"
                value={k}
                disabled={ownerOnly || conn.status !== "connected"}
                defaultChecked={!!current?.operations[k]}
              />
              {k}
            </label>
          ))}
        </div>
      </fieldset>
      <small>
        Clear all operations to revoke access. A change cancels outstanding
        requests that have not started and closes access to previous results.
      </small>
    </Form>
  );
}

type Diagnostics = {
  last_delegation?: {
    task_id: string;
    executor_id: string;
    status: string;
    created_at: number;
    dispatched_at?: number;
    accepted_at?: number;
    started_at?: number;
    ended_at?: number;
    completion_event_id?: string;
    received_at?: number;
  };
  probe?: { id: string; at: number; received_at?: number };
  delivery?: { status: string; delivered_at?: number };
  last_run?: { id: string; task_id: string; status: string };
  last_completion?: { id: string; ended_at: number };
  continued_session?: { session_id: string; completed_turns: number };
  operator_observations: {
    at: number;
    source: string;
    data: {
      capability: string;
      finding: string;
      client_version: string;
      evidence: string;
    };
  }[];
};
function Observations({ agent }: { agent: Agent }) {
  const { p, manage, refresh, notify, close, overview } = useDesk();
  const path = p + "/agents/" + agent.id;
  const { data, error } = useResource<Diagnostics>(path + "/diagnostics");
  if (!data) return <Wait error={error} />;
  const run = data.last_run;
  const handoff = data.last_delegation;
  const current = overview.agents.find((a) => a.id === agent.id) || agent;
  return (
    <div className="stack">
      <h3>{current.name} · Inbox history</h3>
      <KeyValues
        items={{
          "Last inbox probe": data.probe
            ? fullTime(data.probe.at)
            : "No probe sent",
          "Probe acknowledged": data.probe?.received_at
            ? fullTime(data.probe.received_at)
            : data.probe
              ? "Waiting for receipt"
              : "No receipt",
          "Latest webhook": data.delivery?.status || "No delivery recorded",
        }}
      />
      {handoff ? (
        <>
          <div className="between">
            <h3>Latest delegated task</h3>
            <Badge value={handoff.status} />
          </div>
          <KeyValues
            items={{
              Executor: nameOf(overview.agents, handoff.executor_id),
              Requested: fullTime(handoff.created_at),
              Offered: handoff.dispatched_at
                ? fullTime(handoff.dispatched_at)
                : "No offer recorded",
              Accepted: handoff.accepted_at
                ? fullTime(handoff.accepted_at)
                : "No acceptance recorded",
              Started: handoff.started_at
                ? fullTime(handoff.started_at)
                : "No start recorded",
              "Attempt ended": handoff.ended_at
                ? fullTime(handoff.ended_at)
                : "No end recorded",
              "Completion acknowledged": handoff.received_at
                ? current.name + " · " + fullTime(handoff.received_at)
                : handoff.completion_event_id
                  ? "Waiting for " + current.name
                  : "No success event",
            }}
          />
          <a
            className="see"
            onClick={close}
            href={"#/tasks/" + handoff.task_id}
          >
            Open delegated task <ChevronRight />
          </a>
        </>
      ) : (
        (current.role === "coordinator" ||
          current.permissions.includes("dispatch")) && (
          <p>
            No delegated task recorded. Submit a test task to a different
            executor from this client.
          </p>
        )
      )}
      {(run || current.permissions.includes("execute")) && (
        <>
          <h3>Work executed by {current.name}</h3>
          <KeyValues
            items={{
              "Last completion": fullTime(data.last_completion?.ended_at),
              "Completed turns in last continued session":
                data.continued_session?.completed_turns,
            }}
          />
          {run && (
            <a className="see" onClick={close} href={"#/tasks/" + run.task_id}>
              Latest attempt · {run.status}
              <ChevronRight />
            </a>
          )}
        </>
      )}
      <details>
        <summary>Evidence references</summary>
        <Json
          value={{
            probe: data.probe,
            delegation: handoff,
            delivery: data.delivery,
            latest: run,
            completed: data.last_completion,
            continuation: data.continued_session,
          }}
        />
      </details>
      <h3>Operator observations</h3>
      <small>
        Separate records for this account and client version. A receipt alone
        cannot verify native wake-up.
      </small>
      {data.operator_observations.length ? (
        data.operator_observations.map(({ at, source, data: d }, i) => (
          <div className="sub-item" key={i}>
            <div className="between">
              <b>{d.capability.replaceAll("_", " ")}</b>
              <Badge value={d.finding} />
            </div>
            <p>{d.evidence}</p>
            <small>
              {d.client_version} · {fullTime(at)} · {short(source)}
            </small>
          </div>
        ))
      ) : (
        <small>No manual evidence recorded</small>
      )}
      {manage && (
        <details>
          <summary>Record an observation</summary>
          <Form
            label="Record evidence"
            submit={async (f) => {
              await api(path + "/observations", "POST", {
                capability: val(f, "capability"),
                finding: val(f, "finding"),
                client_version: val(f, "version"),
                evidence: val(f, "evidence"),
              });
              refresh();
              close();
              notify("Observation added to the audit trail");
            }}
          >
            <div className="fields">
              <label>
                Capability
                <select name="capability">
                  {[
                    "mcp",
                    "execution",
                    "continuation",
                    "native_wakeup",
                    "subscription_renewal",
                    "webhook",
                  ].map((k) => (
                    <option key={k} value={k}>
                      {k.replaceAll("_", " ")}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Finding
                <select name="finding">
                  {[
                    "unknown",
                    "observed",
                    "unavailable",
                    "unsupported",
                    "experimental",
                  ].map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
            </div>
            <label>
              Client and version
              <input name="version" maxLength={96} required />
            </label>
            <label>
              Evidence or limitation
              <textarea
                name="evidence"
                maxLength={2000}
                required
                placeholder="Event reference, observed behavior or explicit access limit. Omit credentials."
              />
            </label>
          </Form>
        </details>
      )}
    </div>
  );
}

function AgentActions({ agent: initial }: { agent: Agent }) {
  const {
    project,
    p,
    show,
    notify,
    close,
    refresh,
    manage,
    dispatch,
    catalog,
    overview,
  } = useDesk();
  const current = overview.agents.find((a) => a.id === initial.id);
  if (!current) return <Empty title="Identity no longer available" />;
  const agent = current;
  return (
    <div className="stack">
      <div className="between">
        <div className="ident">
          <Avatar name={agent.name} />
          <b>{agent.name}</b>
        </div>
        <Badge value={current.client_access?.state ?? current.availability} />
      </div>
      <CopyText text={agent.id} />
      <KeyValues
        items={{
          Client: catalog.agents[agent.provider]?.name,
          Role: titleCase(agent.role),
          Adapter: agent.adapter,
          Account: agent.account,
          ...(agent.service_id ? { "Review service": agent.service_id } : {}),
          Boundary: agent.boundary,
          Worker: agent.worker_id
            ? nameOf(overview.workers, agent.worker_id)
            : "External",
          Models: agent.models.join(", ") || "Client default",
          Permissions: agent.permissions.join(", ") || "None",
          ...(current.last_seen
            ? { "Last recorded client access": fullTime(current.last_seen) }
            : {}),
        }}
      />
      <AccessSummary agent={current} />
      {current.enabled && current.adapter === "external" && (
        <a className="see" href={setupLink(current)}>
          Set up and verify {current.name} <ArrowRight />
        </a>
      )}
      <div className="notice">{catalog.agents[agent.provider]?.note}</div>
      <button
        onClick={() =>
          show("Connection diagnostics", <Observations agent={current} />, true)
        }
      >
        <RadioTower />
        Evidence & diagnostics
      </button>
      {dispatch &&
        !project.pilots_only &&
        agent.enabled &&
        agent.permissions.includes("execute") && (
          <button
            className="primary"
            onClick={() =>
              show("New task", <TaskForm initialAgent={agent.id} />, true)
            }
          >
            <Plus />
            Assign task
          </button>
        )}
      {manage && (
        <>
          {current.enabled && current.permissions.includes("tools") && (
            <button
              onClick={() =>
                show("Tool access", <ToolAccess agent={current} />)
              }
            >
              <Link2 />
              Manage tool access
            </button>
          )}
          {current.enabled && (
            <button
              onClick={() =>
                show(
                  "Issue agent credential",
                  <CredentialForm agent={current} />,
                )
              }
            >
              <KeyRound />
              Issue scoped credential
            </button>
          )}
          <InboxProbe key={current.id} agent={current} />
          <details>
            <summary>
              <Settings2 size={15} /> Edit agent profile
            </summary>
            <Form
              submit={async (f) => {
                await api(p + "/agents/" + agent.id + "/profile", "PUT", {
                  role: val(f, "role"),
                  capabilities: split(val(f, "capabilities")),
                  models: split(val(f, "models")),
                });
                refresh();
                close();
                notify("Profile updated");
              }}
            >
              <label>
                Role
                <select name="role" defaultValue={current.role}>
                  <option>executor</option>
                  <option>coordinator</option>
                  <option>reviewer</option>
                </select>
              </label>
              <label>
                Capabilities
                <input
                  name="capabilities"
                  defaultValue={current.capabilities.join(", ")}
                />
              </label>
              {current.adapter !== "text" && (
                <label>
                  Allowed model IDs
                  <input
                    name="models"
                    defaultValue={current.models.join(", ")}
                    readOnly={current.adapter === "local-model"}
                    required={current.adapter === "model-api"}
                  />
                </label>
              )}
              <small>
                A role change preserves permissions. Review them separately. Use
                a new identity to change provider, account, boundary or worker.
              </small>
            </Form>
          </details>
          <details>
            <summary>
              <Settings2 size={15} /> Change permissions
            </summary>
            <Form
              submit={async (f) => {
                await api(p + "/agents/" + agent.id + "/permissions", "PUT", {
                  permissions: list(f, "permissions"),
                });
                close();
                refresh();
                notify("Permissions saved");
              }}
            >
              <Permissions current={current.permissions} />
              <small>
                Removing permissions narrows current credentials. Removing
                execution stops active leases. Removing tools or inbox revokes
                the corresponding grants or subscriptions.
              </small>
            </Form>
          </details>
          <Toggle kind="agents" item={agent} />
        </>
      )}
    </div>
  );
}
const setupLink = (agent: Agent) =>
  "#/connections?tab=MCP&agent=" + encodeURIComponent(agent.id);

function AgentCard({ agent: a }: { agent: Agent }) {
  const { catalog, overview, show } = useDesk();
  const client = catalog.agents[a.provider]?.name || a.provider;
  const inspect = () => show("Agent details", <AgentActions agent={a} />);
  const access = a.client_access;
  const external = a.adapter === "external";
  return (
    <Panel className="identity-card">
      <div className="between">
        <div className="ident">
          <Avatar name={a.name} />
          <div>
            <h3>{a.name}</h3>
            <small>
              {external && a.name === client
                ? "External client · MCP / REST"
                : client}
            </small>
          </div>
        </div>
        <button
          aria-label={"Inspect " + a.name}
          className="icon"
          onClick={inspect}
        >
          <MoreHorizontal />
        </button>
      </div>
      <div className="tags">
        <Badge value={access?.state ?? a.availability} />
        <span>{a.boundary}</span>
      </div>
      <KeyValues
        items={{
          Account: a.account,
          ...(external
            ? {
                ...(a.role === "coordinator"
                  ? { Dispatch: dispatchLabel(a) }
                  : a.role === "reviewer"
                    ? {
                        Review: access?.can_review
                          ? "Granted"
                          : "No active grant",
                      }
                    : {
                        Execution: access?.can_execute
                          ? "Granted"
                          : "No active grant",
                      }),
                "Last contact": a.last_seen ? age(a.last_seen) : "None yet",
              }
            : {
                Worker: nameOf(overview.workers, a.worker_id),
                Capabilities: a.capabilities.join(", ") || "Unspecified",
              }),
        }}
      />
      <div className="agent-card-links">
        <button className="card-link" onClick={inspect}>
          <Bot /> View identity
        </button>
        {external && !!a.enabled && (
          <a
            aria-label={"Set up and verify " + a.name}
            className="see"
            href={setupLink(a)}
          >
            {access?.last_contact_at ? "Verify" : "Set up"} <ChevronRight />
          </a>
        )}
      </div>
    </Panel>
  );
}

const groups: { role: AgentRole; title: string; description: string }[] = [
  {
    role: "coordinator",
    title: "Coordinators",
    description: "Delegate work and receive task updates.",
  },
  {
    role: "executor",
    title: "Executors",
    description: "Run assigned tasks on workers or in external clients.",
  },
  {
    role: "reviewer",
    title: "Reviewers",
    description: "Review independent requests within their account boundary.",
  },
];

export function Agents() {
  const { overview, show, manage } = useDesk();
  const add = manage && (
    <button
      className="primary"
      onClick={() => show("Register agent", <AgentForm />, true)}
    >
      <Plus /> Register agent
    </button>
  );
  return (
    <>
      <Heading
        title="Agents"
        detail="See who can delegate, execute or review work in this project."
      >
        {add}
      </Heading>
      <div className="agent-groups">
        {groups.map(({ role, title, description }) => {
          const agents = overview.agents
            .filter((a) => a.role === role)
            .sort((a, b) => a.name.localeCompare(b.name));
          const coordinator = role === "coordinator";
          if (
            !agents.length &&
            (role === "reviewer" || (coordinator && !manage))
          )
            return null;
          return (
            <section aria-label={title} key={role} className="agent-group">
              <div className="between role-head">
                <div>
                  <h2>
                    {title} <span>{agents.length}</span>
                  </h2>
                  <p>
                    {!agents.length && coordinator
                      ? "Optional. Add Dot, Duet, Work or Gemini to delegate tasks and receive updates."
                      : description}
                  </p>
                </div>
                {coordinator && manage && (
                  <button
                    onClick={() =>
                      show("Add coordinator", <AgentForm coordinator />, true)
                    }
                  >
                    <Plus /> Add coordinator
                  </button>
                )}
              </div>
              {!!agents.length && (
                <div className="cards">
                  {agents.map((a) => (
                    <AgentCard key={a.id} agent={a} />
                  ))}
                </div>
              )}
              {!agents.length && !coordinator && (
                <Panel>
                  <Empty
                    title="No executors registered"
                    body="Connect an external executor, bind a CLI or run local text analysis."
                    action={add}
                  />
                </Panel>
              )}
            </section>
          );
        })}
      </div>
    </>
  );
}

export function WorkerForm({ managed = false }: { managed?: boolean }) {
  const { p, me, refresh, close, show, notify } = useDesk();
  const [kind, change] = useState(me.local_worker ? "managed" : "local");
  return (
    <Form
      label={kind === "managed" ? "Create worker" : "Generate pairing code"}
      submit={async (f) => {
        const result = await api<Worker>(p + "/workers", "POST", {
          name: val(f, "name"),
          kind,
          capacity: Number(val(f, "capacity")),
          labels: split(val(f, "labels")),
        });
        refresh();
        if (result.code)
          show("Pair " + result.name, <Pair code={result.code} />);
        else {
          close();
          notify("Worker created. Waiting for its first heartbeat.");
        }
      }}
    >
      <label>
        Worker name
        <input
          name="name"
          required
          placeholder="e.g. Studio node"
          defaultValue={managed && me.local_worker ? "Local worker" : ""}
        />
      </label>
      <label>
        Environment
        <select value={kind} onChange={(e) => change(e.target.value)}>
          {me.local_worker && (
            <option value="managed">Managed by this server</option>
          )}
          <option value="local">Separate local machine</option>
          <option value="vps">VPS</option>
          <option value="oracle">Oracle Cloud</option>
          <option value="gcp">Google Cloud</option>
          <option value="cloud">Other cloud</option>
          <option value="custom">Custom node</option>
        </select>
      </label>
      <div className="notice">
        {kind === "managed"
          ? "Runs bundled text analysis and authorized model requests. No shell or local CLI access."
          : "Pair the node using the ADC CLI. It connects outbound to the control plane. No inbound SSH connection is required."}
      </div>
      <div className="fields">
        <label>
          Concurrent slots
          <input
            type="number"
            min="1"
            max="32"
            name="capacity"
            defaultValue="1"
            required
          />
        </label>
        <label>
          Labels
          <input name="labels" placeholder="linux, editorial" />
        </label>
      </div>
    </Form>
  );
}
function Pair({ code }: { code: string }) {
  const { me } = useDesk();
  const [adapter, setAdapter] = useState("codex");
  return (
    <div className="stack">
      <p>
        On the node, create private directories, pair at the prompt and start
        the worker.
      </p>
      <CopyText text='install -d -m 0700 "$HOME/.config/adc" "$HOME/adc-work"' />
      <CopyText
        text={
          "adc pair --origin " +
          me.worker_origin +
          ' --file "$HOME/.config/adc/node.json"'
        }
      />
      <CopyText text='adc worker --file "$HOME/.config/adc/node.json" --directory "$HOME/adc-work" --adapters text' />
      <details>
        <summary>Connect a signed-in AI CLI</summary>
        <div className="stack">
          <label>
            CLI on this worker
            <select
              value={adapter}
              onChange={(e) => setAdapter(e.target.value)}
            >
              <option value="codex">Codex CLI</option>
              <option value="claude-code">Claude Code</option>
              <option value="agy">Antigravity CLI · Google AI</option>
              <option value="gemini-cli">Gemini CLI · Code Assist</option>
            </select>
          </label>
          <p>
            Use a dedicated OS account and empty work directory. Sign in through
            the provider's CLI first. The optional live check sends two short
            prompts and uses provider quota.
          </p>
          <CopyText
            text={
              "adc check-cli " +
              adapter +
              ' --directory "$HOME/adc-work" --live'
            }
          />
          <p>Launch one worker process with that adapter.</p>
          <CopyText
            text={
              'adc worker --file "$HOME/.config/adc/node.json" --directory "$HOME/adc-work" --adapters ' +
              adapter +
              (adapter === "gemini-cli" ? "" : " --check-login")
            }
          />
        </div>
      </details>
      <details>
        <summary>Run a local model server on this worker</summary>
        <p>
          Start a trusted text model service on loopback. Use its exact ID and
          port in this worker command. The node checks the model list before
          advertising it.
        </p>
        <CopyText text='adc worker --file "$HOME/.config/adc/node.json" --directory "$HOME/adc-work" --adapters local-model --local-model MODEL_ID --local-port 11434' />
      </details>
      <Reveal
        value={code}
        detail="One use · expires in 15 minutes. Successful pairing revokes the previous node credential."
      />
    </div>
  );
}
function Toggle({ kind, item }: { kind: string; item: Agent | Worker }) {
  const { p, show } = useDesk(),
    name = item.enabled ? "Disable" : "Enable";
  return (
    <button
      className={item.enabled ? "text-danger" : ""}
      onClick={() =>
        show(
          name + " " + item.name,
          <Confirm
            path={p + "/" + kind + "/" + item.id + "/enabled"}
            method="PUT"
            body={{ enabled: !item.enabled }}
            danger={!!item.enabled}
            text={
              item.enabled
                ? "Credentials will be revoked. Check running work and external effects before disabling this identity."
                : "Re-enable this identity. Revoked keys must be replaced."
            }
            label={name}
          />,
        )
      }
    >
      <Power />
      {name}
    </button>
  );
}
function WorkerData({ worker }: { worker: Worker }) {
  const { p, overview, show, manage, close, refresh, notify } = useDesk();
  const [error, setError] = useState("");
  const w = overview.workers.find((x) => x.id === worker.id) ?? worker;
  return (
    <div className="stack">
      <CopyText text={w.id} />
      <KeyValues
        items={{
          Status: <Badge value={w.availability} />,
          "Last heartbeat": fullTime(w.heartbeat),
          ...(w.kind === "managed"
            ? {}
            : {
                "Pairing expires": w.credential_expires_at
                  ? fullTime(w.credential_expires_at)
                  : "No active pairing",
              }),
          System: w.resources.platform,
          Architecture: w.resources.architecture,
          "Node version": w.resources.version,
          "CPU cores": w.resources.cpu_count,
          Memory: sizes(w.resources.memory_bytes),
          "Free storage": sizes(w.resources.free_disk_bytes),
          Adapters: w.adapters.join(", ") || "None reported",
          ...(w.resources.cli_login
            ? {
                "CLI sign-in": Object.entries(w.resources.cli_login)
                  .map(
                    ([name, ok]) =>
                      name + (ok ? " · signed in" : " · check failed"),
                  )
                  .join(", "),
                "Login checked": fullTime(w.resources.cli_checked_at),
              }
            : {}),
          ...(w.resources.local_model
            ? {
                "Local model": w.resources.local_model,
                "Model server": w.adapters.includes("local-model")
                  ? "Model listed"
                  : "Unavailable",
              }
            : {}),
          Labels: w.labels.join(", ") || "None",
        }}
      />
      {w.kind !== "managed" &&
        !!w.credential_expires_at &&
        w.credential_expires_at <= Date.now() / 1000 + 14 * 86400 && (
          <div className="notice warn">
            {w.credential_expires_at <= Date.now() / 1000
              ? "The worker credential expired."
              : "The worker credential expires within 14 days."}{" "}
            Finish active runs, then pair the node again. Provider sign-ins are
            separate.
          </div>
        )}
      {manage && (
        <details>
          <summary>Edit capacity & labels</summary>
          <Form
            submit={async (f) => {
              await api(p + "/workers/" + w.id + "/profile", "PUT", {
                capacity: Number(val(f, "capacity")),
                labels: split(val(f, "labels")),
              });
              refresh();
              close();
              notify("Worker updated");
            }}
          >
            <label>
              Concurrent slots
              <input
                name="capacity"
                type="number"
                min="1"
                max="32"
                required
                defaultValue={w.capacity}
              />
            </label>
            <label>
              Labels
              <input name="labels" defaultValue={w.labels.join(", ")} />
            </label>
            <small>
              Existing leases finish normally when you reduce capacity.
            </small>
          </Form>
        </details>
      )}
      {manage && w.enabled && w.kind !== "managed" && (
        <button
          onClick={async () => {
            try {
              const result = await api<{ code: string }>(
                p + "/workers/" + w.id + "/pair",
                "POST",
              );
              show("Pair worker", <Pair code={result.code} />);
            } catch (e) {
              setError(message(e));
            }
          }}
        >
          <Link2 />
          New pairing code
        </button>
      )}
      <ErrorLine text={error} />
      {manage && <Toggle kind="workers" item={w} />}
    </div>
  );
}
export function WorkerList({ brief = false }: { brief?: boolean }) {
  const { overview, show } = useDesk();
  return overview.workers.length ? (
    <div className="node-list">
      {overview.workers.slice(0, brief ? 4 : undefined).map((w) => (
        <button
          key={w.id}
          className="node"
          onClick={() => show(w.name, <WorkerData worker={w} />)}
        >
          <span className="glyph">
            <Server />
          </span>
          <span>
            <strong>{w.name}</strong>
            <small>
              {w.busy}/{w.capacity} slots · {age(w.heartbeat)}
            </small>
          </span>
          <Badge value={w.availability} />
        </button>
      ))}
    </div>
  ) : (
    <Empty title="No workers registered" body="Add a managed or remote node." />
  );
}
function SessionData({ id }: { id: string }) {
  const { p, dispatch, show, close, project } = useDesk();
  const { data: s, error } = useResource<Session>(p + "/sessions/" + id);
  if (!s) return <Wait error={error} />;
  return (
    <div className="stack">
      <CopyText text={s.id} />
      <Badge value={s.status} />
      {s.external_id && <CopyText text={s.external_id} />}
      {s.link?.startsWith("https://") && (
        <a href={s.link} target="_blank" rel="noreferrer" className="see">
          Provider session
        </a>
      )}
      {s.tasks?.map((t) => (
        <button
          key={t.id}
          className="linkrow"
          onClick={() => {
            close();
            go("tasks/" + t.id);
          }}
        >
          <span>{t.title}</span>
          <Badge value={t.status} />
        </button>
      ))}
      {s.checkpoint && (
        <details>
          <summary>Checkpoint</summary>
          <Json value={s.checkpoint} />
        </details>
      )}
      {s.status === "succeeded" &&
        (s.external_id || s.checkpoint) &&
        dispatch &&
        !project.pilots_only && (
          <button
            className="primary"
            onClick={() =>
              show("Continue session", <TaskForm session={s} />, true)
            }
          >
            Continue
          </button>
        )}
    </div>
  );
}
export function Workers() {
  const { p, overview, manage, show } = useDesk();
  const [tab, change] = useState("Workers");
  const { data: sessions, error } = useResource<Session[]>(
    tab === "Sessions" ? p + "/sessions?limit=200" : null,
  );
  return (
    <>
      <Heading
        title="Workers & sessions"
        detail="Inspect resource reports and resume work under the original identity."
      >
        {manage && (
          <button
            className="primary"
            onClick={() => show("Register worker", <WorkerForm />)}
          >
            <Plus />
            Add worker
          </button>
        )}
      </Heading>
      <Tabs items={["Workers", "Sessions"]} active={tab} change={change} />
      {tab === "Workers" ? (
        <div className="cards">
          {!overview.workers.length && (
            <Panel className="span">
              <WorkerList />
            </Panel>
          )}
          {overview.workers.map((w) => (
            <Panel key={w.id} className="identity-card">
              <div className="between">
                <div className="ident">
                  <span className="glyph">
                    <Server />
                  </span>
                  <div>
                    <h3>{w.name}</h3>
                    <small>{w.kind}</small>
                  </div>
                </div>
                <Badge value={w.availability} />
              </div>
              <KeyValues
                items={{
                  Capacity: w.busy + " / " + w.capacity + " slots",
                  Heartbeat: age(w.heartbeat),
                  System: w.resources.platform || "Unknown",
                  Adapters: w.adapters.join(", ") || "None reported",
                }}
              />
              <button
                className="card-link"
                onClick={() => show(w.name, <WorkerData worker={w} />)}
              >
                <Cpu />
                Resources & pairing
                <ChevronRight />
              </button>
            </Panel>
          ))}
        </div>
      ) : (
        <Panel>
          {sessions ? (
            sessions.length ? (
              sessions.map((s) => (
                <button
                  className="linkrow"
                  key={s.id}
                  onClick={() =>
                    show("Session history", <SessionData id={s.id} />)
                  }
                >
                  <span>
                    <strong>
                      {short(s.id)} · {nameOf(overview.agents, s.agent_id)}
                    </strong>
                    <small>
                      {s.external_id || "No external ID"} · {age(s.updated_at)}
                    </small>
                  </span>
                  <Badge value={s.status} />
                </button>
              ))
            ) : (
              <Empty title="No sessions" />
            )
          ) : (
            <Wait error={error} />
          )}
        </Panel>
      )}
    </>
  );
}
