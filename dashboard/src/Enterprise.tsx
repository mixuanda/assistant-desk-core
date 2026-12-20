import { useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpenCheck,
  BriefcaseBusiness,
  CalendarRange,
  FileKey2,
  GitBranch,
  Inbox,
  ListChecks,
  LockKeyhole,
  Mail,
  MessageSquare,
  Plus,
  ShieldCheck,
  Users,
} from "lucide-react";
import { Connect, ConnectionForm } from "./Connections";
import { OfficeAccess } from "./Workspace";
import type { Connection } from "./types";
import {
  api,
  Badge,
  CopyText,
  Empty,
  ErrorLine,
  Form,
  fullTime,
  Heading,
  message,
  Panel,
  See,
  Tabs,
  titleCase,
  useDesk,
  useResource,
  Wait,
} from "./ui";

type Operation = {
  name: string;
  write: boolean;
  delegated: boolean;
  last_success?: number;
  probe: boolean | null;
};
type Link = {
  id: string;
  name: string;
  status: string;
  current: boolean;
  use: string;
  tested_at?: number;
  checked_at?: number;
  uncertain: number;
  reply_state?: string;
  reply_at?: number;
  reply_operation?: string;
  incoming_at?: number;
  inbound: boolean;
  operations: Operation[];
};
type Provider = { provider: string; services: string[]; connections: Link[] };
type Member = {
  id: string;
  name: string;
  provider: string;
  adapter: string;
  role: string;
  availability: string;
  enabled: boolean;
  family?: string;
  eligible: string[];
  gateway: boolean;
};
type Template = {
  key: string;
  name: string;
  provider: string;
  role: string;
  permissions: string[];
  status: string;
};
type Delta = Record<
  "added" | "missing" | "returned" | "changed" | "unchanged",
  number
>;
type Inventory = {
  source: string;
  captured_at: number;
  observed_at?: number;
  revision: number;
  fingerprint: string;
  total: number;
  cases: number;
  sessions: number;
  states: Record<string, number>;
  kinds: Record<string, number>;
  delta: Delta;
};
type Pilot = {
  paused_at?: number;
  id: string;
  source: string;
  source_ref: string;
  status: string;
  updated_at: number;
  expires_at: number;
  acceptance: string;
  turns: number;
  latest_task?: string;
};
type Contact = {
  provider: "dot" | "duet";
  agent_id: string;
  available: boolean;
  paired: boolean;
  binding?: string;
  expires_at?: number;
  probe?: { id: string; at: number; received_at?: number; expires_at: number };
};
type Contacts = { resource: string; scope: string; clients: Contact[] };
type Report = {
  contact?: Contacts | null;
  as_of: number;
  project_id: string;
  connections: Provider[];
  team: Member[];
  templates: Template[];
  observed: { completed: number; reviewed: number; acknowledged: number };
  inventories: Inventory[];
  pilots_only: boolean;
  pilots: Pilot[];
};
type AccessResult = {
  eligible: boolean;
  missing: string[];
  required: number;
  review_services: string[];
};
type Observation = {
  ref: string;
  state: string;
  kind: string;
  present: boolean;
  change: string;
  prior_state?: string;
  last_change: number;
  case_ref?: string;
  session_ref?: string;
  parent_ref?: string;
  bindings: Record<string, string>;
};
type Detail = {
  revision: number;
  items: Observation[];
  next?: string;
  history: { revision: number; captured_at: number; data: { delta: Delta } }[];
};
const providers: Record<
  string,
  { name: string; description: string; icon: typeof Mail }
> = {
  google: {
    name: "Google Workspace",
    description: "Gmail, Drive, Calendar, Docs and Sheets",
    icon: Mail,
  },
  microsoft: {
    name: "Microsoft 365",
    description: "Outlook mail, calendar and OneDrive",
    icon: CalendarRange,
  },
  linear: {
    name: "Linear",
    description: "Issues, comments and agent sessions",
    icon: ListChecks,
  },
  slack: {
    name: "Slack",
    description: "Channels, threads and review decisions",
    icon: MessageSquare,
  },
  github: {
    name: "GitHub",
    description: "Repositories, checks and delivery evidence",
    icon: GitBranch,
  },
};
const ref = (id: string) => id.slice(0, 10) + "…" + id.slice(-4);

function ConnectionEvidence({
  item,
  connection,
  restricted,
}: {
  item: Link;
  connection?: Connection;
  restricted: boolean;
}) {
  const { show } = useDesk();
  const canRead = item.operations.filter((op) => !op.write).length;
  const used = item.operations.filter((op) => op.last_success).length;
  const delegated = item.operations.filter((op) => op.delegated).length;
  return (
    <section className="org-evidence">
      <div className="between">
        <div>
          <h3>{item.name}</h3>
          <small>
            {item.use === "interactive"
              ? "Owner actions"
              : item.use === "agent"
                ? "Agent tools"
                : "Organization"}{" "}
            ·{" "}
            {item.tested_at
              ? "Identity checked " + fullTime(item.tested_at)
              : "Identity check pending"}
          </small>
        </div>
        <Badge
          value={
            item.current
              ? "connected"
              : item.status === "connected"
                ? "recheck"
                : item.status
          }
        />
      </div>
      {item.uncertain > 0 && (
        <div className="notice warn">
          Verify {item.uncertain} uncertain operation(s) with the provider
          before retrying.
        </div>
      )}
      {item.operations.length ? (
        <details>
          <summary>
            {canRead} reads · {item.operations.length - canRead} writes ·{" "}
            {delegated} delegated · {used} with past success
          </summary>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Operation</th>
                  <th>Access</th>
                  <th>Agent grant</th>
                  <th>Service check</th>
                  <th>Last success</th>
                </tr>
              </thead>
              <tbody>
                {item.operations.map((op) => (
                  <tr key={op.name}>
                    <td>
                      <code>{op.name}</code>
                    </td>
                    <td>
                      {op.write
                        ? restricted
                          ? "Blocked"
                          : "Approval"
                        : "Read"}
                    </td>
                    <td>{op.delegated ? "Active" : "—"}</td>
                    <td>
                      {op.probe == null ? (
                        "Untested"
                      ) : (
                        <span title={fullTime(item.checked_at)}>
                          <Badge value={op.probe ? "passed" : "failed"} />
                        </span>
                      )}
                    </td>
                    <td>
                      {op.last_success
                        ? fullTime(op.last_success)
                        : "No record"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {item.checked_at && (
            <small>Last service check · {fullTime(item.checked_at)}</small>
          )}
          <small>
            Delegation requires an enabled organization identity, a contacted
            private credential and a matching operation grant. Each delegated
            request needs separate approval.
          </small>
        </details>
      ) : (
        <p>
          {item.current
            ? "Identity verified. No operations selected."
            : "No operations selected."}
        </p>
      )}
      {item.inbound && (
        <small>
          Signed event ·{" "}
          {item.incoming_at ? fullTime(item.incoming_at) : "No record"} &nbsp;
          Original reply check ·{" "}
          {item.reply_state
            ? [
                item.reply_operation,
                titleCase(item.reply_state),
                fullTime(item.reply_at),
              ]
                .filter(Boolean)
                .join(" · ")
            : "No record"}
        </small>
      )}
      {connection && (
        <div className="actions">
          <OfficeAccess connection={connection} />
          <button
            onClick={() => show(item.name, <Connect initial={connection} />)}
          >
            Manage access <ArrowUpRight />
          </button>
        </div>
      )}
    </section>
  );
}

function Verification({ client, at }: { client: Contact; at: number }) {
  const { p, project, refresh } = useDesk();
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [disconnect, confirm] = useState(false);
  const { provider, paired, available, binding, probe } = client;
  const dot = provider === "dot";
  const title = dot ? "Dot" : "Duet";
  const received = probe?.received_at;
  const expired = probe && !received && probe.expires_at <= at;
  const pending = probe && !received && !expired;
  async function act(action: "probe" | "disconnect") {
    if (!binding || busy) return;
    wait(true);
    fail("");
    try {
      await api(p + "/enterprise/contact/" + provider, "POST", {
        action,
        binding,
      });
      refresh();
    } catch (e) {
      fail(message(e));
    } finally {
      confirm(false);
      wait(false);
    }
  }
  return (
    <section aria-label={title + " contact"} className="org-contact">
      <div className="between">
        <div>
          <strong>{title}</strong>
          <small>
            {dot ? "ChatGPT · Review lead" : "Claude Cowork · Requester"}
          </small>
        </div>
        <Badge
          value={
            !available
              ? "disabled"
              : !paired
                ? "not_connected"
                : received
                  ? "confirmed"
                  : expired
                    ? "expired"
                    : pending
                      ? "pending"
                      : "connected"
          }
        />
      </div>
      <p role="status">
        {!available
          ? "Check the pinned identity and its inbox permission in Agents."
          : !paired
            ? "Connect from the client, then approve this identity in the private dashboard."
            : received
              ? "Receipt confirmed · " + fullTime(received)
              : expired
                ? "Check expired. Send a new one."
                : pending
                  ? "Waiting for receipt until " +
                    fullTime(probe?.expires_at) +
                    "."
                  : "Connected. Send a check to verify receipt."}
      </p>
      {pending && probe && (
        <details>
          <summary>Copy client instructions</summary>
          <CopyText
            text={
              "Use the organization MCP connection. Call whoami. Stop unless the identity matches " +
              JSON.stringify({
                project_id: project.id,
                id: client.agent_id,
                provider,
                role: "coordinator",
                boundary: "organization",
                grants: ["org.contact"],
              }) +
              ". Call list_inbox with no arguments. Acknowledge only organization.probe " +
              probe.id +
              " addressed to that identity in that project using ack_event. Report the receipt or the failed check. Take no other action."
            }
          />
        </details>
      )}
      {paired && (
        <>
          <small>Pairing ends {fullTime(client.expires_at)}</small>
          {disconnect ? (
            <div className="stack">
              <p>
                Disconnect {title} from this organization endpoint? This ends
                access and refresh for this pairing.
              </p>
              <div className="actions">
                <button disabled={busy} onClick={() => confirm(false)}>
                  Keep connected
                </button>
                <button
                  className="danger"
                  disabled={busy}
                  onClick={() => act("disconnect")}
                >
                  Confirm disconnect
                </button>
              </div>
            </div>
          ) : (
            <div className="actions">
              <button
                disabled={busy || !available || !!pending}
                onClick={() => act("probe")}
              >
                {received || expired ? "Send new check" : "Send check"}
              </button>
              <button disabled={busy} onClick={() => confirm(true)}>
                Disconnect
              </button>
            </div>
          )}
        </>
      )}
      <ErrorLine text={error} />
    </section>
  );
}

function Pairings({ contact, at }: { contact: Contacts; at: number }) {
  const { refresh } = useDesk();
  return (
    <Panel
      title="Organization MCP"
      aside={<button onClick={refresh}>Refresh status</button>}
    >
      <div className="padded stack">
        <p>
          Pair each client separately to verify its identity and receipt. This
          check cannot read tasks, approve work or access Workspace.
        </p>
        <CopyText text={contact.resource} />
        <div className="org-contact-grid">
          {contact.clients.map((c) => (
            <Verification
              key={c.agent_id + (c.binding || "")}
              client={c}
              at={at}
            />
          ))}
        </div>
        <small>
          Contact only · {contact.scope} · Pairings last up to 8 hours. A
          receipt confirms this connection only.
        </small>
      </div>
    </Panel>
  );
}

function Services({ report: r }: { report: Report }) {
  const { show, p } = useDesk();
  const { data: connections, error } = useResource<Connection[]>(
    p + "/connections",
  );
  return (
    <div className="stack">
      <ErrorLine text={error} />
      {r.contact && <Pairings contact={r.contact} at={r.as_of} />}
      <Panel
        title="Organization connections"
        aside={<See to="connections" label="All connections" />}
      >
        {r.connections.map((row) => {
          const { name, description, icon: Icon } = providers[row.provider];
          return (
            <section key={row.provider} className="org-provider">
              <div className="org-provider-head">
                <span className={"org-mark " + row.provider}>
                  <Icon aria-hidden />
                </span>
                <div>
                  <h3>{name}</h3>
                  <p>{description}</p>
                </div>
                <button
                  onClick={() =>
                    show(
                      "Connect " + name,
                      <ConnectionForm initialProvider={row.provider} />,
                      true,
                    )
                  }
                  aria-label={"Connect " + name}
                >
                  <Plus />
                  {row.connections.length ? "Add account" : "Connect"}
                </button>
              </div>
              {row.connections.map((item) => (
                <ConnectionEvidence
                  key={item.id}
                  item={item}
                  connection={connections?.find((c) => c.id === item.id)}
                  restricted={r.pilots_only}
                />
              ))}
            </section>
          );
        })}
      </Panel>
      <p className="org-help">
        Service checks use selected read operations. A successful request
        records the provider response. Confirm the original reply separately for
        each message or issue.
      </p>
    </div>
  );
}

function Prepare({ items }: { items: Template[] }) {
  const { p, refresh, close, notify } = useDesk();
  return (
    <Form
      label="Create disabled identities"
      submit={async () => {
        const result = await api<Template[]>(
          p + "/enterprise/prepare",
          "POST",
          { confirm: "disabled-only" },
        );
        refresh();
        close();
        notify(
          result.filter((x) => x.status === "created_disabled").length +
            " disabled identities created.",
        );
      }}
    >
      <p>
        New identities start disabled without credentials, app access or
        provider sessions. Existing identities keep their settings.
      </p>
      {items.map((x) => (
        <div className="between" key={x.key}>
          <div>
            <strong>{x.name}</strong>
            <small>
              {x.provider} · {x.permissions.join(", ")}
            </small>
          </div>
          <Badge value={x.status === "available" ? "new" : x.status} />
        </div>
      ))}
    </Form>
  );
}

function Team({ report: r }: { report: Report }) {
  const { p, show, revision } = useDesk();
  const [selection, select] = useState<Record<string, string>>({
    acceptance: "medium",
  });
  const [latest, setLatest] = useState<{
    result: AccessResult;
    revision: number;
    signature: string;
  }>();
  const [error, setError] = useState("");
  const [busy, wait] = useState(false);
  const roles = [
    ["requester", "Requester"],
    ["executor", "Executor"],
    ["lead", "Review lead"],
  ];
  const pending = r.templates.filter((x) => x.status === "available").length;
  const conflict = r.templates.filter((x) => x.status === "name_conflict");
  const reviewers = new Set(
    r.team.filter((a) => a.eligible.includes("reviewer")).map((a) => a.family),
  );
  const signature = JSON.stringify(selection);
  const result =
    latest?.revision === revision && latest.signature === signature
      ? latest.result
      : null;
  const update = (key: string, value: string) => {
    select({ ...selection, [key]: value });
    setError("");
    setLatest(undefined);
  };
  return (
    <div className="stack">
      <Panel
        title="Check a review team"
        aside={
          <span className="org-note">
            <ShieldCheck /> {reviewers.size} review services
          </span>
        }
      >
        <div className="padded stack">
          <p>
            Choose three organization identities. Reviews must come from
            services independent of the executor. The designated lead signs the
            delivery after review.
          </p>
          <form
            className="org-select"
            onSubmit={async (e) => {
              e.preventDefault();
              wait(true);
              setError("");
              try {
                const result = await api<AccessResult>(
                  p + "/enterprise/check",
                  "POST",
                  selection,
                );
                setLatest({ result, revision, signature });
              } catch (e) {
                setError(message(e));
              } finally {
                wait(false);
              }
            }}
          >
            {roles.map(([role, label]) => {
              const key = role + "_id",
                options = r.team.filter((a) => a.eligible.includes(role));
              return (
                <label key={role}>
                  {label}
                  <select
                    required
                    disabled={!options.length || busy}
                    value={selection[key] || ""}
                    onChange={(e) => update(key, e.target.value)}
                  >
                    <option value="">
                      {options.length
                        ? "Select identity"
                        : "No eligible identity"}
                    </option>
                    {options.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                </label>
              );
            })}
            <label>
              Delivery size
              <select
                value={selection.acceptance}
                disabled={busy}
                onChange={(e) => update("acceptance", e.target.value)}
              >
                {!r.pilots_only && (
                  <option value="small">Small · lead only</option>
                )}
                <option value="medium">Medium · 1 review</option>
                <option value="large">Large · 2 reviews</option>
              </select>
            </label>
            <button
              type="submit"
              className="primary"
              disabled={
                busy ||
                !roles.every(([k]) =>
                  r.team.some(
                    (a) =>
                      a.id === selection[k + "_id"] && a.eligible.includes(k),
                  ),
                )
              }
            >
              Check team
            </button>
          </form>
          <ErrorLine text={error} />
          {result && (
            <div
              role="status"
              className={"notice" + (result.eligible ? "" : " warn")}
            >
              <div>
                <strong>
                  {result.eligible
                    ? "Access requirements met"
                    : "More access required"}
                </strong>
                <p>
                  {result.missing.join(" ")} Eligible review services ·{" "}
                  {result.review_services.join(", ") || "None"}. No work was
                  started.
                </p>
              </div>
            </div>
          )}
        </div>
      </Panel>
      <Panel
        title="Organization identities"
        aside={
          pending ? (
            <button
              onClick={() =>
                show(
                  "Prepare organization roles",
                  <Prepare items={r.templates} />,
                )
              }
            >
              <Plus /> Prepare roles
            </button>
          ) : (
            <See to="agents" label="Manage agents" />
          )
        }
      >
        {conflict.length > 0 && (
          <div className="notice warn">
            Review existing names in Agents ·{" "}
            {conflict.map((x) => x.name).join(", ")}
          </div>
        )}
        {r.team.length === 0 ? (
          <Empty
            title="No organization identities yet"
            body="Prepare roles to register disabled identities or add one in Agents."
          />
        ) : (
          r.team.map((a) => (
            <div className="org-person" key={a.id}>
              <div>
                <strong>{a.name}</strong>
                <small>
                  {a.role} · {a.provider} · {a.adapter}
                </small>
              </div>
              <div>
                {a.eligible.length
                  ? a.eligible.map((role) => titleCase(role)).join(", ")
                  : a.gateway
                    ? "Gateway only"
                    : !a.enabled
                      ? "Disabled"
                      : "Check private access"}
                <small>{a.family || "Service unspecified"}</small>
              </div>
              <Badge value={a.availability} />
            </div>
          ))
        )}
      </Panel>
      <div className="between">
        <p className="org-help">
          A private key must have been used with all required permissions. A
          past contact can outlast the client session. Verify the actual client
          before dispatch.
        </p>
        <See to="agents" label="Open agents" />
      </div>
    </div>
  );
}
function Changes({ delta: d }: { delta: Delta }) {
  return (
    <div className="org-delta">
      {Object.entries(d).map(([k, v]) => (
        <span key={k} className={v ? "has-" + k : ""}>
          <strong>{v}</strong> {k}
        </span>
      ))}
    </div>
  );
}
function ReferenceList({ item }: { item: Observation }) {
  const data: Record<string, string | undefined> = {
    ref: item.ref,
    case_ref: item.case_ref,
    session_ref: item.session_ref,
    parent_ref: item.parent_ref,
    ...item.bindings,
  };
  return (
    <div className="stack">
      {Object.entries(data).map(([k, v]) =>
        v ? (
          <div key={k}>
            <strong>{titleCase(k)}</strong>
            <CopyText text={v} />
          </div>
        ) : null,
      )}
    </div>
  );
}

type Trace = {
  history: {
    revision: number;
    change: string;
    captured_at: number;
    data: Observation;
  }[];
  before?: number;
  related: {
    source: string;
    ref: string;
    kind: string;
    state: string;
    present: boolean;
  }[];
  more_related: boolean;
};
function TracePanel({ source, item }: { source: string; item: Observation }) {
  const { p } = useDesk();
  const [cursors, set] = useState<number[]>([]);
  const before = cursors[cursors.length - 1];
  const { data: trace, error } = useResource<Trace>(
    p +
      "/enterprise/shadow/" +
      source +
      "/" +
      item.ref +
      (before ? "?before=" + before : ""),
  );
  if (!trace || error) return <Wait error={error} />;
  return (
    <div className="stack">
      <h3>
        {titleCase(item.kind)} ·{" "}
        {item.present ? titleCase(item.state) : "Missing"}
      </h3>
      <p>
        Last change in revision {item.last_change} · {titleCase(item.change)}
      </p>
      {!!trace.related.length && (
        <Panel title="Same case">
          {trace.related.map((r) => (
            <div key={r.source + r.ref} className="padded between">
              <div>
                <strong>
                  {r.source} · {titleCase(r.kind)}
                </strong>
                <small>{ref(r.ref)}</small>
              </div>
              <Badge value={r.present ? r.state : "missing"} />
            </div>
          ))}
          {trace.more_related && <small>Showing the first 100 matches.</small>}
        </Panel>
      )}
      <details>
        <summary>Current references</summary>
        <ReferenceList item={item} />
      </details>
      <h3>Observation history</h3>
      {trace.history.map((h) => (
        <details key={h.revision}>
          <summary>
            r{h.revision} · {titleCase(h.change)} · {titleCase(h.data.state)} ·{" "}
            {fullTime(h.captured_at)}
          </summary>
          <ReferenceList item={h.data} />
        </details>
      ))}
      {(trace.before || cursors.length > 0) && (
        <div className="between">
          <button
            disabled={!cursors.length}
            onClick={() => set(cursors.slice(0, -1))}
          >
            Newer
          </button>
          <button
            disabled={!trace.before}
            onClick={() => trace.before && set([...cursors, trace.before])}
          >
            Older
          </button>
        </div>
      )}
    </div>
  );
}

function InventoryTable({ row }: { row: Inventory }) {
  const { p, show } = useDesk();
  const [cursors, set] = useState<string[]>([]);
  const [filters, apply] = useState("");
  const after = cursors[cursors.length - 1];
  const { data: d, error } = useResource<Detail>(
    p +
      "/enterprise/shadow/" +
      row.source +
      "?limit=20" +
      filters +
      (after ? "&after=" + after : ""),
  );
  function open(item: Observation) {
    show("Source references", <TracePanel source={row.source} item={item} />);
  }
  if (!d || error) return <Wait error={error} />;
  return (
    <div className="stack">
      <form
        className="org-filters"
        onReset={() => {
          set([]);
          apply("");
        }}
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          const query = new URLSearchParams();
          for (const key of ["prefix", "state", "present"]) {
            const value = String(data.get(key) || "")
              .trim()
              .toLowerCase();
            if (value) query.set(key, value);
          }
          set([]);
          apply(query.size ? "&" + query.toString() : "");
        }}
      >
        <label>
          Record, case or session
          <input
            name="prefix"
            placeholder="First 8 or more characters"
            autoComplete="off"
            pattern="[a-fA-F0-9]{8,64}"
            maxLength={64}
            title="Use 8 to 64 hexadecimal characters from a reference"
          />
        </label>
        <label>
          State
          <select name="state">
            <option value="">Any state</option>
            {Object.keys(row.states).map((state) => (
              <option key={state} value={state}>
                {titleCase(state)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Presence
          <select name="present">
            <option value="">All records</option>
            <option value="true">Current</option>
            <option value="false">Missing</option>
          </select>
        </label>
        <div className="actions">
          <button type="submit">Filter</button>
          <button type="reset">Clear</button>
        </div>
      </form>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Source record</th>
              <th>State</th>
              <th>Case</th>
              <th>Latest change</th>
            </tr>
          </thead>
          <tbody>
            {!d.items.length && (
              <tr>
                <td colSpan={4}>No matching records</td>
              </tr>
            )}
            {d.items.map((item) => (
              <tr key={item.ref}>
                <td>
                  <button onClick={() => open(item)}>
                    {titleCase(item.kind)} · {item.ref.slice(0, 10)}{" "}
                    <ArrowUpRight />
                  </button>
                </td>
                <td>
                  {!item.present ? (
                    <Badge value="missing" />
                  ) : (
                    titleCase(item.state)
                  )}
                  {item.prior_state && (
                    <small>Was {titleCase(item.prior_state)}</small>
                  )}
                </td>
                <td>
                  <code>{item.case_ref ? ref(item.case_ref) : "—"}</code>
                </td>
                <td>
                  {titleCase(item.change)} · r{item.last_change}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="between">
        <button
          disabled={!cursors.length}
          onClick={() => set(cursors.slice(0, -1))}
        >
          Previous
        </button>
        <small>Page {cursors.length + 1}</small>
        <button
          disabled={!d.next}
          onClick={() => d.next && set([...cursors, d.next])}
        >
          Next
        </button>
      </div>
      <details>
        <summary>Latest revisions</summary>
        {d.history.map((h) => (
          <section key={h.revision} className="org-history">
            <small>
              Revision {h.revision} · {fullTime(h.captured_at)}
            </small>
            <Changes delta={h.data.delta} />
          </section>
        ))}
        <small>Current inventory fingerprint</small>
        <CopyText text={row.fingerprint} />
      </details>
    </div>
  );
}
function InventoryCard({ row }: { row: Inventory }) {
  const [open, expand] = useState(false);
  return (
    <section className="org-source">
      <div className="between">
        <div>
          <h3>{row.source}</h3>
          <small>
            Revision {row.revision} · Captured {fullTime(row.captured_at)}
          </small>
          {row.observed_at && (
            <small>Source checked {fullTime(row.observed_at)}</small>
          )}
        </div>
        <button aria-expanded={open} onClick={() => expand(!open)}>
          {open ? "Hide records" : "View records"} <ArrowRight />
        </button>
      </div>
      <p>
        {row.total} current records · {row.cases} cases · {row.sessions}{" "}
        sessions
      </p>
      <div className="org-states">
        {Object.entries(row.states).map(([k, v]) => (
          <span key={k}>
            {titleCase(k)} <b>{v}</b>
          </span>
        ))}
      </div>
      <div>
        <small>Last comparison</small>
        <Changes delta={row.delta} />
      </div>
      {open && <InventoryTable row={row} key={row.revision} />}
    </section>
  );
}
function CaseRecords({ prefix }: { prefix: string }) {
  const { p, show } = useDesk();
  const [offset, move] = useState(0);
  const { data, error } = useResource<{
    case_ref: string;
    items: (Observation & {
      source: string;
      observed_at?: number;
      captured_at: number;
    })[];
    next?: number;
  }>(p + "/enterprise/cases/" + prefix + "?offset=" + offset);
  if (!data || error) return <Wait error={error} />;
  return (
    <div className="stack">
      <CopyText text={data.case_ref} />
      {data.items.map((item) => (
        <div className="org-person" key={item.source + item.ref}>
          <div>
            <strong>{item.source}</strong>
            <small>
              {item.observed_at ? "Source checked" : "Captured"}{" "}
              {fullTime(item.observed_at || item.captured_at)}
            </small>
          </div>
          <div>
            <button
              onClick={() =>
                show(
                  "Source references",
                  <TracePanel source={item.source} item={item} />,
                )
              }
            >
              {titleCase(item.kind)} · {item.ref.slice(0, 10)} <ArrowUpRight />
            </button>
          </div>
          <Badge value={item.present ? item.state : "missing"} />
        </div>
      ))}
      {(offset > 0 || data.next) && (
        <div className="between">
          <button disabled={offset === 0} onClick={() => move(offset - 100)}>
            Previous matches
          </button>
          <button
            disabled={!data.next}
            onClick={() => data.next && move(data.next)}
          >
            More matches
          </button>
        </div>
      )}
    </div>
  );
}
function CaseLookup() {
  const [prefix, choose] = useState("");
  return (
    <Panel title="Find a case">
      <form
        className="org-lookup"
        onSubmit={(e) => {
          e.preventDefault();
          choose(
            String(new FormData(e.currentTarget).get("case_ref"))
              .trim()
              .toLowerCase(),
          );
        }}
        onReset={() => choose("")}
      >
        <label>
          Case reference
          <input
            name="case_ref"
            placeholder="First 8 or more characters"
            autoComplete="off"
            pattern="[a-fA-F0-9]{8,64}"
            maxLength={64}
            required
            title="Use 8 to 64 hexadecimal characters from a case reference"
          />
        </label>
        <div className="actions">
          <button type="submit">Find records</button>
          {prefix && <button type="reset">Reset</button>}
        </div>
      </form>
      {prefix ? (
        <CaseRecords prefix={prefix} key={prefix} />
      ) : (
        <p className="org-help">
          Find linked records across sources from one exporter. Use the opaque
          case reference from a source record.
        </p>
      )}
    </Panel>
  );
}

function Handoffs({ report: r }: { report: Report }) {
  return (
    <div className="stack">
      {!!r.inventories.length && <CaseLookup />}
      <Panel
        title="Source inventory"
        aside={
          <span className="org-note">
            <LockKeyhole /> Read only
          </span>
        }
      >
        {r.inventories.length === 0 ? (
          <Empty
            title="No snapshots yet"
            body="On the host, compare a redacted inventory with adc shadow before staging it. Each entry stays outside the execution queue."
          />
        ) : (
          r.inventories.map((row) => (
            <InventoryCard key={row.source} row={row} />
          ))
        )}
      </Panel>
      <Panel
        title="New work handoffs"
        aside={<span className="org-note">Latest 100</span>}
      >
        {!r.pilots.length ? (
          <Empty
            title="No work transferred"
            body={
              r.pilots_only
                ? "The source must stop dispatch for a new item before the host can reserve it. Startup requires the original coordinator and a separate owner decision."
                : "New handoffs require a dedicated project. Prepare a separate pilot sandbox on the host."
            }
          />
        ) : (
          r.pilots.map((v) => (
            <div className="org-person" key={v.id}>
              <div>
                <strong>
                  {v.source} · {ref(v.source_ref)}
                </strong>
                <small>
                  {v.turns} turns · {v.acceptance} · {fullTime(v.updated_at)}
                </small>
              </div>
              {v.latest_task ? (
                <See label="Latest task" to={"tasks/" + v.latest_task} />
              ) : (
                <small>Offer expiry · {fullTime(v.expires_at)}</small>
              )}
              <Badge
                value={
                  v.paused_at
                    ? "reconcile"
                    : v.status === "reserved" && v.expires_at <= r.as_of
                      ? "expired"
                      : v.status
                }
              />
            </div>
          ))
        )}
      </Panel>
      <p className="org-help">
        Released work is frozen here. Returned means the host recorded a
        matching receipt from the source. Restore execution at the source only
        after checking the original session and external effects.
      </p>
    </div>
  );
}
export function Enterprise() {
  const { p, project } = useDesk();
  const { data: r, error } = useResource<Report>(p + "/enterprise");
  const [tab, choose] = useState("Connections");
  if (!r || error) return <Wait error={error} />;
  const accounts = r.connections.flatMap((x) => x.connections);
  const active = accounts.filter((x) => x.current);
  const people = r.team.filter((x) => x.eligible.length > 0);
  const metrics = [
    {
      label: "Verified accounts",
      count: active.length,
      detail:
        active.filter((x) => !x.operations.length).length + " identity only",
      Icon: BriefcaseBusiness,
    },
    {
      label: "Eligible identities",
      count: people.length,
      detail: r.team.length + " registered",
      Icon: Users,
    },
    {
      label: "Completed tasks",
      count: r.observed.completed,
      detail: r.observed.reviewed + " reviewed",
      Icon: BookOpenCheck,
    },
    {
      label: "Requester receipts",
      count: r.observed.acknowledged,
      detail: "For completed tasks",
      Icon: Inbox,
    },
  ];
  return (
    <>
      <Heading
        title="Enterprise"
        detail={"Organization access and handoffs in " + project.name + "."}
      >
        <span className="org-note">
          <FileKey2 /> Owner view
        </span>
      </Heading>
      <div className="stack org-block">
        {r.pilots_only && (
          <div className="notice">
            <LockKeyhole />
            <span>
              <strong>Pilot sandbox.</strong> Only reserved work and its
              original coordinator can start a task. External connector writes
              are blocked.
            </span>
          </div>
        )}
        <div className="org-stats">
          {metrics.map(({ label, count, detail, Icon }) => (
            <section className="panel" key={label}>
              <div className="between">
                <span>{label}</span>
                <Icon size={17} aria-hidden />
              </div>
              <b>{count}</b>
              <small>{detail}</small>
            </section>
          ))}
        </div>
        <Tabs
          items={["Connections", "Review team", "Handoffs"]}
          active={tab}
          change={choose}
        />
        {tab === "Connections" ? (
          <Services report={r} />
        ) : tab === "Review team" ? (
          <Team report={r} />
        ) : (
          <Handoffs report={r} />
        )}
        <small>
          Project totals include locally owned, completed organization tasks
          with a successful run. Checked {fullTime(r.as_of)}.
        </small>
      </div>
    </>
  );
}
