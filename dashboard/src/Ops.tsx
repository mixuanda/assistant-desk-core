import { useState } from "react";
import { Maintenance } from "./Maintenance";
import { TextArtifact } from "./TextArtifact";
import { NetworkSettings } from "./NetworkSettings";
import {
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  KeyRound,
  Lock,
  Plus,
  ShieldCheck,
  UserPlus,
  X,
} from "lucide-react";
import {
  age,
  api,
  Badge,
  Confirm,
  CopyText,
  Empty,
  ErrorLine,
  Form,
  fullTime,
  Heading,
  Json,
  KeyValues,
  LinkRow,
  list,
  message,
  nameOf,
  Panel,
  Reveal,
  root,
  short,
  Tabs,
  useDesk,
  usePaged,
  useResource,
  val,
  Wait,
} from "./ui";
import type {
  Agent,
  Approval,
  AuditEvent,
  Credential,
  Item,
  Log,
  Project,
} from "./types";

export function ProjectForm() {
  const { reload, choose, close } = useDesk();
  return (
    <Form
      label="Create project"
      submit={async (f) => {
        const result = await api<Project>(root + "/projects", "POST", {
          name: val(f, "name"),
        });
        await reload();
        close();
        choose(result.id);
      }}
    >
      <label>
        Project name
        <input name="name" required maxLength={96} />
      </label>
      <div className="notice">
        This project starts with its own agents, credentials, workers and audit
        log.
      </div>
    </Form>
  );
}
function Review({ item, allow }: { item: Approval; allow: boolean }) {
  const { p, close, refresh, notify } = useDesk();
  return (
    <Form
      label={allow ? "Approve" : "Reject"}
      danger={!allow}
      submit={async (f) => {
        await api(
          p + "/approvals/" + item.id,
          "POST",
          {
            approve: allow,
            note: val(f, "note"),
            revision: item.revision ?? undefined,
          },
          item.id + "-" + allow,
        );
        close();
        refresh();
        notify(allow ? "Request approved" : "Request rejected");
      }}
    >
      <h3>{item.title || item.operation}</h3>
      <p>{item.reason}</p>
      {item.revision && (
        <div className="notice stack">
          <b>Decision applies only to this revision</b>
          <code className="wrap">{item.revision}</code>
          <TextArtifact material={item.submission} />
          <Json value={item.submission} />
          {!!item.reviews?.length && (
            <>
              <b>Prior checks</b>
              <Json value={item.reviews} />
            </>
          )}
        </div>
      )}
      {item.params && <Json value={item.params} />}
      <label>
        Decision and evidence
        <textarea
          name="note"
          rows={3}
          placeholder="Explain your decision"
          required
          maxLength={2000}
        />
      </label>
    </Form>
  );
}
type Blocker = {
  id: string;
  title: string;
  reason?: string;
  status: string;
  parent?: string;
  parent_status?: string;
  parent_id?: string;
};
export function Approvals() {
  const { p, manage, approve, show } = useDesk();
  const [tab, change] = useState(
    new URLSearchParams(location.hash.split("?")[1]).get("tab") || "Pending",
  );
  const { data, error, pager } = usePaged<Approval>(
    tab !== "Blockers" ? p + "/approvals?decided=" + (tab === "History") : null,
  );
  const { data: blockers, error: bErr } = useResource<Blocker[]>(
    tab === "Blockers" ? p + "/blockers" : null,
  );
  const items = data?.filter(
    (r) => (r.status === "pending") === (tab === "Pending"),
  );
  return (
    <>
      <Heading
        title="Approvals & blockers"
        detail="Separate owner decisions from unresolved dependencies and execution problems."
      />
      <Tabs
        items={["Pending", "Blockers", "History"]}
        active={tab}
        change={change}
      />
      {tab === "Blockers" ? (
        <Panel title="Internal blockers">
          {blockers ? (
            blockers.length ? (
              blockers.map((b, i) => (
                <div className="sub-item" key={i}>
                  <div className="between">
                    <a href={"#/tasks/" + b.id}>
                      <b>{b.title}</b>
                    </a>
                    <Badge value={b.status} />
                  </div>
                  {b.parent_id ? (
                    <p>
                      Waiting for{" "}
                      <a href={"#/tasks/" + b.parent_id}>{b.parent}</a> ·{" "}
                      {b.parent_status}
                    </p>
                  ) : (
                    <p>{b.reason} Review the last attempt before recovery.</p>
                  )}
                </div>
              ))
            ) : (
              <Empty title="No internal blockers" />
            )
          ) : (
            <Wait error={bErr} />
          )}
        </Panel>
      ) : items ? (
        <div className="stack">
          {items.length ? (
            items.map((r) => (
              <Panel key={r.id} className="decision">
                <div className="between">
                  <div className="ident">
                    <span
                      className={
                        "glyph " + (r.kind === "founder" ? "amber" : "")
                      }
                    >
                      <ShieldCheck />
                    </span>
                    <div>
                      <h3>{r.title || r.operation || "Review request"}</h3>
                      <small>
                        {r.kind === "founder"
                          ? "Owner decision"
                          : r.kind === "delivery"
                            ? "Delivery review"
                            : r.kind === "signoff"
                              ? "Coordinator sign-off"
                              : r.kind === "issue_draft"
                                ? "Linear issue proposal"
                                : r.kind === "work_plan"
                                  ? "Work plan review"
                                  : "Pre-run review"}{" "}
                        · {age(r.created_at)}
                      </small>
                    </div>
                  </div>
                  <Badge value={r.status} />
                </div>
                <p>{r.reason}</p>
                {r.revision && (
                  <p className="wrap">
                    Revision <code>{r.revision}</code>
                    {r.service && " · " + r.service}
                  </p>
                )}
                {r.can_decide === false && r.status === "pending" && (
                  <p className="notice">
                    {r.kind === "signoff" ||
                    r.kind === "issue_draft" ||
                    r.kind === "work_plan"
                      ? "The designated coordinator must sign off."
                      : "Waiting for an eligible independent reviewer."}
                  </p>
                )}
                {r.kind === "work_plan" && r.submission && (
                  <details>
                    <summary>Inspect parts and integration criteria</summary>
                    <Json value={r.submission} />
                  </details>
                )}
                {r.kind === "issue_draft" && r.submission && (
                  <details>
                    <summary>Inspect proposed issue and search results</summary>
                    <Json value={r.submission} />
                  </details>
                )}
                {r.params && (
                  <details>
                    <summary>Inspect requested operation</summary>
                    <Json value={r.params} />
                  </details>
                )}
                {r.decision && (
                  <p className="notice">
                    {r.decision} · {short(r.decided_by)}
                  </p>
                )}
                <div className="between">
                  <div className="row">
                    {r.task_id && (
                      <a className="see" href={"#/tasks/" + r.task_id}>
                        Inspect task <ArrowRight />
                      </a>
                    )}
                    <small>{short(r.id)}</small>
                  </div>
                  {r.status === "pending" &&
                    approve &&
                    r.can_decide !== false &&
                    (r.kind !== "founder" || manage) && (
                      <div className="actions">
                        <button
                          onClick={() =>
                            show(
                              "Reject request",
                              <Review item={r} allow={false} />,
                            )
                          }
                        >
                          <X />
                          Reject
                        </button>
                        <button
                          className="primary"
                          onClick={() =>
                            show("Approve request", <Review item={r} allow />)
                          }
                        >
                          <Check />
                          Approve
                        </button>
                      </div>
                    )}
                </div>
              </Panel>
            ))
          ) : (
            <Panel>
              <Empty
                title={
                  tab === "Pending"
                    ? "No decisions pending"
                    : "No past decisions"
                }
              />
            </Panel>
          )}
          {pager}
        </div>
      ) : (
        <Wait error={error} />
      )}
    </>
  );
}

function AuditFeed({ logs }: { logs: boolean }) {
  const { p, show, overview, me } = useDesk();
  const [cursors, set] = useState<number[]>([0]);
  const cursor = cursors.at(-1)!;
  const { data, error } = useResource<(Log | AuditEvent)[]>(
    p +
      (logs
        ? "/logs?limit=51&before="
        : "/events?descending=true&limit=51&after=") +
      cursor,
  );
  if (!data) return <Wait error={error} />;
  const actor = (id: string) =>
    id === me.id
      ? me.name
      : id === "system"
        ? "ADC Core"
        : nameOf([...overview.agents, ...overview.workers], id);
  return (
    <Panel
      title={logs ? "Execution logs" : "Event ledger"}
      aside={<small>Most recent first</small>}
    >
      {data.length ? (
        data.slice(0, 50).map((row) =>
          "level" in row ? (
            <div className="logline" key={row.seq}>
              <small>
                {fullTime(row.at)} · {short(row.run_id)} · {row.level}
              </small>
              <code>{row.message}</code>
            </div>
          ) : (
            <LinkRow
              key={row.id}
              title={row.type}
              detail={
                fullTime(row.at) +
                " · " +
                actor(row.source) +
                " · " +
                (row.task_id ? short(row.task_id) : short(row.id))
              }
              action={() =>
                show(
                  row.type,
                  <div className="stack">
                    {row.task_id && (
                      <a href={"#/tasks/" + row.task_id} className="see">
                        Open task <ArrowRight />
                      </a>
                    )}
                    <Json value={row} />
                  </div>,
                  true,
                )
              }
            />
          ),
        )
      ) : (
        <Empty title="No entries yet" />
      )}
      <div className="pager">
        <small>Page {cursors.length}</small>
        <button
          className="icon"
          aria-label="Previous page"
          disabled={cursors.length === 1}
          onClick={() => set(cursors.slice(0, -1))}
        >
          <ChevronLeft />
        </button>
        <button
          className="icon"
          aria-label="Next page"
          disabled={data.length <= 50}
          onClick={() => set([...cursors, data[49].seq])}
        >
          <ChevronRight />
        </button>
      </div>
    </Panel>
  );
}
export function Audit() {
  const { overview: o } = useDesk();
  const [tab, change] = useState("Audit");
  return (
    <>
      <Heading
        title="Logs & usage"
        detail="Inspect events, redacted executor output and reported model usage."
      />
      <Tabs
        items={["Audit", "Execution logs", "Usage"]}
        active={tab}
        change={change}
      />
      {tab === "Usage" ? (
        <Panel title="Reported usage">
          {o.usage.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Agent</th>
                    <th>Runs</th>
                    <th>Input tokens</th>
                    <th>Output tokens</th>
                    <th>Reported cost</th>
                    <th>Priced runs</th>
                  </tr>
                </thead>
                <tbody>
                  {o.usage.map((u) => (
                    <tr key={u.agent_id}>
                      <td>{nameOf(o.agents, u.agent_id)}</td>
                      <td>{u.runs}</td>
                      <td>{u.input_tokens ?? "Unknown"}</td>
                      <td>{u.output_tokens ?? "Unknown"}</td>
                      <td>
                        {u.cost_usd != null
                          ? "$" + u.cost_usd.toFixed(6)
                          : "Unknown"}
                      </td>
                      <td>
                        {u.priced_runs}/{u.runs}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="padded">
                Totals include only values reported by the executor. Missing
                prices stay unknown.
              </p>
            </div>
          ) : (
            <Empty title="No run data yet" />
          )}
        </Panel>
      ) : (
        <AuditFeed key={tab} logs={tab !== "Audit"} />
      )}
    </>
  );
}

export function CredentialForm({ agent }: { agent?: Agent }) {
  const { p, show, refresh } = useDesk();
  return (
    <Form
      label="Issue credential"
      submit={async (f) => {
        const result = await api<{ token: string }>(
          p + "/credentials",
          "POST",
          {
            label: val(f, "label"),
            permissions: list(f, "permissions"),
            agent_id: agent?.id,
            days: Number(val(f, "days")),
          },
        );
        refresh();
        show(
          "New credential",
          <Reveal
            detail={"Scoped to " + (agent?.name || "your local identity") + "."}
            value={result.token}
          />,
        );
      }}
    >
      <label>
        Label
        <input name="label" required placeholder="e.g. Local MCP client" />
      </label>
      <fieldset>
        <legend>Scopes</legend>
        <div className="checks">
          {(
            agent?.permissions || [
              "monitor",
              "read",
              "dispatch",
              "approve",
              "manage",
            ]
          ).map((v) => (
            <label key={v}>
              <input
                type="checkbox"
                name="permissions"
                value={v}
                defaultChecked={
                  agent ? ["read", "inbox"].includes(v) : v === "monitor"
                }
              />
              {v}
            </label>
          ))}
        </div>
      </fieldset>
      <label>
        Validity in days
        <input
          name="days"
          type="number"
          defaultValue={30}
          min={1}
          max={365}
          required
        />
      </label>
      <small>
        {agent
          ? "Issue only the scopes " +
            agent.name +
            " needs." +
            (agent.role === "coordinator" &&
            agent.permissions.includes("dispatch")
              ? " Read and inbox support a probe. Select dispatch as well to allow delegation."
              : "")
          : "A monitor-only key reads aggregate status without access to task content."}
      </small>
    </Form>
  );
}
function Access() {
  const { p, overview, show, me } = useDesk();
  const { data, error, pager } = usePaged<Credential>(p + "/credentials");
  return (
    <Panel
      title="Scoped credentials"
      aside={
        <button
          onClick={() => show("Issue my project token", <CredentialForm />)}
        >
          <KeyRound />
          New token
        </button>
      }
    >
      {data ? (
        data.length ? (
          data.map((c) => (
            <div className="sub-item" key={c.id}>
              <div className="between">
                <b>{c.label}</b>
                <Badge
                  value={
                    c.revoked_at
                      ? "revoked"
                      : c.expires_at * 1000 < Date.now()
                        ? "expired"
                        : "active"
                  }
                />
              </div>
              <small>
                {c.kind} ·{" "}
                {nameOf(
                  [...overview.agents, ...overview.workers, me],
                  c.subject,
                )}
                {c.alternate_subject && (
                  <>
                    {" "}
                    + {nameOf(overview.agents, c.alternate_subject)} · Shared
                    access
                  </>
                )}{" "}
                · {c.scopes.join(", ")}
              </small>
              <div className="between">
                <small>
                  Expires {fullTime(c.expires_at)} · Last used{" "}
                  {age(c.last_used)}
                </small>
                {!c.revoked_at && (
                  <button
                    className="text-danger"
                    onClick={() =>
                      show(
                        "Revoke credential",
                        <Confirm
                          path={p + "/credentials/" + c.id}
                          method="DELETE"
                          text={
                            c.alternate_subject
                              ? "Revoke this shared connection for both identities, including its refresh tokens. Other connections stay active."
                              : "Immediately revoke this credential and its OAuth token family, if applicable."
                          }
                          danger
                          label="Revoke"
                        />,
                      )
                    }
                  >
                    Revoke
                  </button>
                )}
              </div>
            </div>
          ))
        ) : (
          <Empty title="No credentials issued" />
        )
      ) : (
        <Wait error={error} />
      )}
      {pager}
    </Panel>
  );
}
type Member = Item & { role: string };
function MemberForm({ member }: { member?: Member }) {
  const { p, close, refresh } = useDesk();
  return (
    <Form
      label="Save member"
      submit={async (f) => {
        await api(p + "/members", "PUT", {
          name: val(f, "name"),
          role: val(f, "role"),
          password: f.get("password") || undefined,
        });
        refresh();
        close();
      }}
    >
      <label>
        Local username
        <input
          name="name"
          required
          defaultValue={member?.name}
          readOnly={!!member}
        />
      </label>
      <label>
        Role
        <select name="role" defaultValue={member?.role || "viewer"}>
          <option>viewer</option>
          <option>operator</option>
          <option>reviewer</option>
          <option>owner</option>
        </select>
      </label>
      {!member && (
        <label>
          Initial password
          <input
            name="password"
            type="password"
            autoComplete="new-password"
            minLength={12}
          />
          <small>
            Required only for new accounts. Share via a secure channel.
          </small>
        </label>
      )}
      <div className="notice">
        Operators dispatch work. Reviewers decide independent reviews. Owners
        also manage credentials and sensitive actions.
      </div>
    </Form>
  );
}
function Members() {
  const { p, me, show } = useDesk();
  const { data, error } = useResource<Member[]>(p + "/members");
  return (
    <Panel
      title="Members"
      aside={
        <button onClick={() => show("Add member", <MemberForm />)}>
          <UserPlus />
          Add member
        </button>
      }
    >
      {data ? (
        data.map((m) => (
          <div className="between padded" key={m.id}>
            <div>
              <b>{m.name}</b>
              <small>
                {m.role} · {short(m.id)}
              </small>
            </div>
            {m.id !== me.id && (
              <div className="actions">
                <button
                  onClick={() => show("Change role", <MemberForm member={m} />)}
                >
                  Edit
                </button>
                <button
                  onClick={() =>
                    show(
                      "Remove member",
                      <Confirm
                        method="DELETE"
                        path={p + "/members/" + m.id}
                        danger
                        text={
                          "Remove " +
                          m.name +
                          " from this project and revoke project tokens?"
                        }
                      />,
                    )
                  }
                >
                  Remove
                </button>
              </div>
            )}
          </div>
        ))
      ) : (
        <Wait error={error} />
      )}
    </Panel>
  );
}
function Policy() {
  const { project, p, reload, refresh, notify, close } = useDesk();
  const choices = {
    automation: "Enable automatic routing and configured event rules",
    approve_all: "Require review before every task",
    approve_cli: "Require owner approval for CLI and custom node tasks",
    approve_api: "Require owner approval for hosted and local model API tasks",
  };
  return (
    <Form
      label="Save policy"
      submit={async (f) => {
        await api(p + "/policy", "PUT", {
          ...Object.fromEntries(Object.keys(choices).map((k) => [k, f.has(k)])),
          ...(project.pilots_only
            ? { automation: false, approve_all: true }
            : {}),
          max_timeout: Number(val(f, "timeout")),
        });
        await reload();
        refresh();
        notify("Project policy saved");
        close();
      }}
    >
      {Object.entries(choices).map(([k, label]) => (
        <label key={k} className="check">
          <input
            type="checkbox"
            name={k}
            defaultChecked={!!project.policy[k as keyof typeof choices]}
            disabled={
              !!project.pilots_only && ["automation", "approve_all"].includes(k)
            }
          />
          {label}
        </label>
      ))}
      <label>
        Maximum task timeout in seconds
        <input
          name="timeout"
          type="number"
          defaultValue={project.policy.max_timeout}
          min={10}
          max={604800}
          required
        />
      </label>
      <small>
        Applies to new tasks. Connector writes always require a separate owner
        decision.
      </small>
    </Form>
  );
}
export function Settings() {
  const { project, me, show, close, manage, notify } = useDesk();
  const [tab, change] = useState(
    me.admin && location.hash === "#/settings?tab=Maintenance"
      ? "Maintenance"
      : me.admin && location.hash === "#/settings?tab=Network"
        ? "Network"
        : "Project",
  );
  return (
    <>
      <Heading
        title="Settings"
        detail="Manage this project, personal access and host maintenance."
      >
        {me.admin && (
          <button onClick={() => show("Create project", <ProjectForm />)}>
            <Plus />
            New project
          </button>
        )}
      </Heading>
      <Tabs
        items={[
          "Project",
          ...(manage ? ["Members", "Credentials"] : []),
          ...(me.admin ? ["Network", "Maintenance"] : []),
        ]}
        active={tab}
        change={change}
      />
      {tab === "Project" && (
        <div className="two-col">
          <Panel
            title={project.name}
            aside={
              manage && (
                <button onClick={() => show("Dispatch policy", <Policy />)}>
                  Edit policy
                </button>
              )
            }
          >
            <div className="padded stack">
              <small>Project namespace</small>
              <CopyText text={project.id} />
              <KeyValues
                items={{
                  Role: project.role,
                  Automation: project.automation ? "Enabled" : "Disabled",
                  "Review all": project.policy.approve_all
                    ? "Required"
                    : "Optional",
                  "CLI approval": project.policy.approve_cli
                    ? "Required"
                    : "Optional",
                  "Model API approval": project.policy.approve_api
                    ? "Required"
                    : "Optional",
                  "Timeout limit": project.policy.max_timeout + "s",
                }}
              />
              <div className="notice">
                Members can read project tasks. Use separate projects for teams
                that must not share prompts or results. Agent assignments and
                connector routes enforce account boundaries.
              </div>
              <a className="see" href="#/connections">
                Integration settings <ArrowRight />
              </a>
            </div>
          </Panel>
          <Panel title="My account">
            <div className="padded stack">
              <KeyValues
                items={{
                  Username: me.name,
                  "Host admin": me.admin ? "Yes" : "No",
                }}
              />
              <CopyText text={me.id} />
              <button
                onClick={() =>
                  show(
                    "Change password",
                    <Form
                      submit={async (f) => {
                        await api(root + "/password", "POST", {
                          current: f.get("current"),
                          password: f.get("password"),
                        });
                        close();
                        notify("Password changed");
                      }}
                    >
                      <label>
                        Current password
                        <input
                          name="current"
                          type="password"
                          autoComplete="current-password"
                          required
                        />
                      </label>
                      <label>
                        New password
                        <input
                          name="password"
                          type="password"
                          minLength={12}
                          autoComplete="new-password"
                          required
                        />
                      </label>
                      <p>
                        Other sessions and your personal API keys will be
                        revoked.
                      </p>
                    </Form>,
                  )
                }
              >
                <Lock />
                Change password
              </button>
            </div>
          </Panel>
        </div>
      )}
      {tab === "Members" && <Members />}
      {tab === "Credentials" && <Access />}
      {tab === "Network" && me.admin && <NetworkSettings />}
      {tab === "Maintenance" && <Maintenance />}
    </>
  );
}

export function Consent({ pending }: { pending: string }) {
  const { project, overview, manage, me, choose } = useDesk();
  const path = root + "/consent/" + encodeURIComponent(pending);
  const [selected, select] = useState("");
  const [additional, add] = useState("");
  const [confirmed, confirmPair] = useState(false);
  const [sending, send] = useState(false);
  const [failure, fail] = useState("");
  const { data, error } = useResource<{
    name: string;
    redirect_uri: string;
    client_id: string;
    resource: string;
    scopes: string[];
    provider?: string;
    providers?: string[];
    contact?: { project_id: string; agent_id: string };
  }>(path);
  if (!data) return <Wait error={error} />;
  const pinned = data.contact;
  if (pinned && pinned.project_id !== project.id) {
    const pilot = me.projects.find(
      (p) => p.id === pinned.project_id && p.pilots_only && p.role === "owner",
    );
    return (
      <div className="stack">
        <strong>Organization contact</strong>
        <p>
          Open the assigned pilot project to review this request. You will still
          need to select the identity and approve the connection.
        </p>
        {pilot && (
          <button onClick={() => choose(pilot.id)}>
            Review in {pilot.name}
          </button>
        )}
      </div>
    );
  }
  if (!manage)
    return (
      <Empty
        title="Only project owners may authorize MCP"
        body="Close this dialog, switch projects and start again from your MCP client."
      />
    );
  const providers = data.providers ?? (data.provider ? [data.provider] : []);
  const eligible = overview.agents.filter(
    (a) =>
      a.enabled &&
      (pinned
        ? a.id === pinned.agent_id &&
          project.pilots_only &&
          a.permissions.includes("inbox")
        : data.scopes.every((s) => a.permissions.includes(s))) &&
      (!data.provider ||
        (providers.includes(a.provider) &&
          a.adapter === "external" &&
          a.role === "coordinator" &&
          a.boundary === (pinned ? "organization" : "personal") &&
          !a.worker_id &&
          !a.connection_id)),
  );
  const target = eligible.find((a) => a.id === selected);
  const alternatives =
    target && providers.length > 1
      ? eligible.filter((a) => a.provider !== target.provider)
      : [];
  const second = alternatives.find((a) => a.id === additional);
  const ready = target && (!additional || (second && confirmed));
  const callback = new URL(data.redirect_uri);
  async function decide(allow: boolean) {
    if (sending || (allow && !ready)) return;
    send(true);
    fail("");
    try {
      const response = await api<{ redirect: string }>(path, "POST", {
        agent_id: allow ? target?.id : undefined,
        alternate_agent_id: allow ? second?.id : undefined,
        project_id: project.id,
        allow,
      });
      window.location.replace(response.redirect);
    } catch (e) {
      fail(message(e));
      send(false);
    }
  }
  return (
    <div className="stack oauth-consent">
      <p>
        Continue only if you started this sign-in. Verify the return URL and
        account. The client supplies its own name.
      </p>
      <div className="notice">
        <span>
          Return to <strong>{callback.host}</strong>
          {pinned && <> · Organization contact · {providers.join("")}</>}
          {data.provider && !pinned && (
            <> · Personal coordinator · {providers.join(" or ")}</>
          )}
          {["localhost", "127.0.0.1", "[::1]"].includes(callback.hostname) && (
            <>
              <br />A local process will receive this code. Check the app and
              port first.
            </>
          )}
        </span>
      </div>
      {pinned && (
        <p>
          This connection lasts up to eight hours. It can verify its own
          identity and acknowledge its own pairing check. Tasks, approvals,
          messages and Workspace stay private.
        </p>
      )}
      <KeyValues
        items={{
          Client: data.name,
          "Client ID": data.client_id,
          "Return URL": data.redirect_uri,
          Resource: data.resource,
          Project: project.name,
          Permissions: data.scopes.join(", "),
        }}
      />
      <div className="consent-identities">
        <div>
          <label>
            Act as
            <select
              required
              name="agent"
              value={target?.id || ""}
              disabled={sending || !eligible.length}
              onChange={(e) => {
                select(e.target.value);
                add("");
                confirmPair(false);
              }}
            >
              <option value="">Choose an independent agent</option>
              {eligible.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} · {a.provider}
                </option>
              ))}
            </select>
          </label>
          {!eligible.length && (
            <p>
              No eligible identity in this project. Check the provider, role,
              boundary and permissions.
            </p>
          )}
          {target && (
            <KeyValues
              items={{
                Account: target.account,
                Identity: target.name + " · " + target.boundary,
                "Agent ID": target.id,
              }}
            />
          )}
        </div>
        {target && alternatives.length > 0 && (
          <div>
            <label>
              Second identity (optional)
              <select
                name="alternate"
                value={second?.id || ""}
                disabled={sending}
                onChange={(e) => {
                  add(e.target.value);
                  confirmPair(false);
                }}
              >
                <option value="">Only {target.name}</option>
                {alternatives.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} · {a.provider}
                  </option>
                ))}
              </select>
            </label>
            {second && (
              <KeyValues
                items={{
                  Account: second.account,
                  Identity: second.name + " · " + second.boundary,
                  "Agent ID": second.id,
                }}
              />
            )}
          </div>
        )}
      </div>
      {second && target && (
        <>
          <div className="notice warn" role="note">
            Anyone using this connection can choose either identity on every
            call. ADC cannot verify the active window. This includes private
            notes and alert subscriptions on either enabled identity. Use
            separate grants for independent access or general inbox
            subscriptions.
          </div>
          <label className="check">
            <input
              type="checkbox"
              checked={confirmed}
              disabled={sending}
              onChange={(e) => confirmPair(e.target.checked)}
            />
            Allow this connection to choose {target.name} or {second.name} on
            each call.
          </label>
        </>
      )}
      {data.scopes.includes("dispatch") && (
        <small>
          Dispatch can send work to eligible executors under the current project
          approval policy. With inbox access, opted-in personal coordinators can
          also exchange notes.
        </small>
      )}
      <ErrorLine text={failure} />
      <footer className="actions">
        <button type="button" disabled={sending} onClick={() => decide(false)}>
          Deny
        </button>
        <button
          type="button"
          className="primary"
          disabled={sending || !ready}
          onClick={() => decide(true)}
        >
          {second ? "Grant both identities" : "Grant access"}
        </button>
      </footer>
    </div>
  );
}
