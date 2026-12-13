import { useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Plus,
  ShieldCheck,
  ClipboardCheck,
} from "lucide-react";
import {
  api,
  Badge,
  Empty,
  Form,
  fullTime,
  nameOf,
  Panel,
  short,
  titleCase,
  useDesk,
  useResource,
  val,
  Wait,
} from "./ui";
import type { Task } from "./types";

type Entry = {
  id: string;
  task_id: string;
  title: string;
  kind: string;
  lead_id?: string;
  reason: string;
  impact: string;
  attempted: string;
  resolver: string;
  entry: string;
  clear_when: string;
  status: string;
  version: number;
  created_by: string;
  created_at: number;
  observation: string;
  original_session: string;
  original_run?: string;
  revision?: string;
  history: {
    version: number;
    kind: string;
    at: number;
    recorded_by: string;
    note: string;
  }[];
  current: {
    status: string;
    run?: {
      id: string;
      live: boolean;
      attempt: number;
      status: string;
      ended_at?: number;
    };
    session_id: string;
    has_result: boolean;
    current_session: boolean;
    checkpoint: boolean;
    receipt?: { state: string; received: boolean };
  };
};
type Page = { items: Entry[]; before?: number };
const kinds: Record<string, string> = {
  internal: "Internal blocker",
  owner_action: "My action",
  owner_review: "My delivery check",
};
const fields: Record<string, string> = {
  reason: "What is needed?",
  impact: "What is affected?",
  attempted: "What has been tried?",
  resolver: "Who can resolve it?",
  entry: "Where to act",
  clear_when: "What will prove it is resolved?",
};
function AddItem({ task: t }: { task: Task }) {
  const { manage, overview, p, notify, refresh, close } = useDesk();
  const [kind, select] = useState(manage ? "owner_action" : "internal");
  const boundary = overview.agents.find((a) => a.id === t.agent_id)?.boundary;
  const leads = overview.agents.filter(
    (a) =>
      a.id !== t.agent_id &&
      a.enabled &&
      a.role === "coordinator" &&
      a.boundary === boundary &&
      a.permissions.includes("read") &&
      a.permissions.includes("dispatch"),
  );
  const review =
    t.revision &&
    t.result &&
    ["awaiting_review", "succeeded"].includes(t.status);
  return (
    <Form
      label="Add follow-up"
      submit={async (f) => {
        await api(p + "/tasks/" + t.id + "/followups", "POST", {
          kind,
          lead_id: val(f, "lead_id") || undefined,
          revision: kind === "owner_review" ? t.revision : undefined,
          ...Object.fromEntries(Object.keys(fields).map((k) => [k, val(f, k)])),
        });
        close();
        refresh();
        notify("Follow-up added");
      }}
    >
      <h3>{t.title}</h3>
      <label>
        Responsibility
        <select
          name="kind"
          value={kind}
          onChange={(e) => select(e.target.value)}
        >
          {Object.entries(kinds)
            .filter(([k]) =>
              k === "internal"
                ? !["cancelled", "rejected"].includes(t.status)
                : manage && (k !== "owner_review" || review),
            )
            .map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
        </select>
      </label>
      {kind === "internal" ? (
        <>
          <p className="notice warn">
            This pauses future claims and recovery until the evidence is
            verified. An active run continues. Project members can read this
            record.
          </p>
          <label>
            Responsible coordinator
            <select required name="lead_id" defaultValue="">
              <option value="">
                {leads.length
                  ? "Select a coordinator"
                  : "Register an eligible coordinator first"}
              </option>
              {leads.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </label>
        </>
      ) : (
        <p className="notice">
          Only you can see this reminder here. Completing it leaves the
          execution and delivery gates unchanged.{" "}
          {kind === "owner_review" && "Revision " + short(t.revision)}
        </p>
      )}
      <small>
        Use evidence references. Keep passwords, tokens and signed links out of
        these fields.
      </small>
      <div className="fields">
        {Object.entries(fields).map(([key, title]) => (
          <label key={key}>
            {title}
            <input
              name={key}
              maxLength={key === "resolver" ? 96 : 2000}
              required
            />
          </label>
        ))}
      </div>
    </Form>
  );
}
const actions: Record<string, string> = {
  evidence: "Submit evidence",
  verify: "Verify as owner",
  close: "Close item",
  withdraw: "Withdraw",
};
function Step({ item: i, action }: { item: Entry; action: string }) {
  const { p, notify, refresh, close } = useDesk();
  const override =
    i.kind === "internal" && ["verify", "close"].includes(action);
  return (
    <Form
      label={actions[action]}
      submit={async (f) => {
        await api(p + "/desk/followups/" + i.id, "POST", {
          step: action,
          version: i.version,
          observation: i.observation,
          owner_override: override,
          note: val(f, "note"),
        });
        close();
        refresh();
        notify("Follow-up updated");
      }}
    >
      <h3>{i.reason}</h3>
      <p>{i.clear_when}</p>
      <Observed item={i} />
      {override && (
        <label className="check">
          <input type="checkbox" required />I have checked the original evidence
          and am acting under my own owner identity. This will be recorded as an
          override.
        </label>
      )}
      {action === "verify" && (
        <small>
          Eligible queued tasks can be claimed after verification. Failed runs
          still need a separate recovery request and owner decision.
        </small>
      )}
      {action === "withdraw" && i.kind === "internal" && (
        <p className="notice warn">
          Withdrawing releases this hold. Queued work may be claimed
          immediately.
        </p>
      )}
      <label>
        {action === "evidence" ? "Clearance evidence" : "Reason and evidence"}
        <textarea name="note" maxLength={2000} rows={3} required />
      </label>
    </Form>
  );
}
function Observed({ item: { current: o } }: { item: Entry }) {
  return (
    <div className="desk-grid">
      <div>
        <small>Original task</small>
        <b>{titleCase(o.status)}</b>
        <small>{o.has_result ? "Result recorded" : "No result"}</small>
      </div>
      <div>
        <small>Current run</small>
        <b>
          {o.run
            ? "#" + o.run.attempt + " · " + titleCase(o.run.status)
            : "No run"}
        </b>
        <small>
          {o.run?.live
            ? "Live lease"
            : o.run?.ended_at
              ? fullTime(o.run.ended_at)
              : "No live lease"}
        </small>
      </div>
      <div>
        <small>Session</small>
        <b>{short(o.session_id)}</b>
        <small>
          {!o.current_session
            ? "A newer turn exists"
            : o.checkpoint
              ? "Reference recorded"
              : "No reference"}
        </small>
      </div>
      <div>
        <small>Completion receipt</small>
        <b>{o.receipt ? titleCase(o.receipt.state) : "Awaiting delivery"}</b>
      </div>
    </div>
  );
}
function Case({ item: i }: { item: Entry }) {
  const { overview, me, dispatch, manage, show } = useDesk();
  const internal = i.kind === "internal";
  const done = ["closed", "withdrawn"].includes(i.status);
  const steps: string[] = [];
  if (!done && dispatch) {
    if (!internal) steps.push("close");
    else {
      if (
        ["open", "evidence"].includes(i.status) ||
        [
          "failed",
          "changes_requested",
          "interrupted",
          "timed_out",
          "cancelled",
        ].includes(i.current.status)
      )
        steps.push("evidence");
      if (manage && i.status === "evidence") steps.push("verify");
      if (
        manage &&
        ["verified", "recovery_requested"].includes(i.status) &&
        i.current.receipt?.received
      )
        steps.push("close");
    }
    if (manage || me.id === i.created_by) steps.push("withdraw");
  }
  return (
    <article className="sub-item stack desk-row">
      <div className="between">
        <small>
          {kinds[i.kind]} ·{" "}
          {internal ? nameOf(overview.agents, i.lead_id) : "Private"} ·{" "}
          {fullTime(i.created_at)}
        </small>
        <Badge value={i.status} />
      </div>
      <div>
        <h3>{i.reason}</h3>
        <a href={"#/tasks/" + i.task_id}>{i.title}</a>
      </div>
      <p>{i.impact}</p>
      <Observed item={i} />
      <details>
        <summary>Resolution & history</summary>
        <div className="desk-facts">
          <p>
            <b>Already tried</b> · {i.attempted}
          </p>
          <p>
            <b>{i.resolver}</b> · {i.entry}
          </p>
          <p>
            <b>Clear when</b> · {i.clear_when}
          </p>
          <small>
            Original session {short(i.original_session)} ·{" "}
            {i.original_run ? short(i.original_run) : "No run"}{" "}
            {i.revision && " · " + short(i.revision)}
          </small>
          <div className="desk-changes">
            {i.history.map((h) => (
              <div key={h.version}>
                <div className="between">
                  <b>{titleCase(h.kind)}</b>
                  <small>{fullTime(h.at)}</small>
                </div>
                <small>
                  {h.recorded_by === me.id
                    ? "You"
                    : nameOf(overview.agents, h.recorded_by)}{" "}
                  · {h.note}
                </small>
              </div>
            ))}
          </div>
          {steps.length > 0 && (
            <div className="actions desk-controls">
              {steps.map((k) => (
                <button
                  key={k}
                  onClick={() => show(actions[k], <Step item={i} action={k} />)}
                >
                  {actions[k]}
                </button>
              ))}
            </div>
          )}
        </div>
      </details>
    </article>
  );
}

export function Followups({ task }: { task?: Task }) {
  const { p, dispatch, manage, show } = useDesk();
  const [view, set] = useState(task ? "all" : "internal");
  const [history, page] = useState<number[]>([0]);
  const { data, error } = useResource<Page>(
    p +
      "/desk/followups?view=" +
      view +
      (task ? "&task_id=" + task.id : "") +
      "&before=" +
      history[history.length - 1] +
      "&limit=20",
  );
  const label = task
    ? "Follow-ups"
    : view === "internal"
      ? "Internal blockers"
      : view === "mine"
        ? "My owner items"
        : "History";
  const canAdd =
    task &&
    dispatch &&
    (manage || !["cancelled", "rejected"].includes(task.status));
  return (
    <Panel
      title={label}
      aside={
        task ? (
          canAdd && (
            <button
              onClick={() =>
                show("New follow-up", <AddItem task={task} />, true)
              }
            >
              <Plus />
              Add
            </button>
          )
        ) : (
          <label className="desk-select">
            <select
              aria-label="Follow-up view"
              value={view}
              onChange={(e) => {
                set(e.target.value);
                page([0]);
              }}
            >
              <option value="internal">Internal blockers</option>
              {manage && <option value="mine">My owner items</option>}
              <option value="history">History</option>
            </select>
          </label>
        )
      }
    >
      {!data ? (
        <Wait error={error} />
      ) : (
        <>
          {!task && (
            <div className="desk-caption">
              <small>
                {view === "mine"
                  ? "Only actions and delivery checks you explicitly added appear here."
                  : view === "history"
                    ? "Closed and withdrawn items you can read."
                    : "Resolve a blocker with evidence, verify the original execution and follow up through the final receipt."}
              </small>
            </div>
          )}
          {data.items.length ? (
            data.items.map((i) => <Case item={i} key={i.id} />)
          ) : task ? (
            <div className="padded">
              <small>No follow-ups recorded.</small>
            </div>
          ) : (
            <Empty
              title="No items in this view"
              body="Open a task to add a follow-up."
            />
          )}
          {(history.length > 1 || data.before) && (
            <div className="padded between">
              <button
                disabled={history.length < 2}
                onClick={() => page(history.slice(0, -1))}
              >
                <ChevronLeft />
                Previous
              </button>
              <button
                disabled={!data.before}
                onClick={() => data.before && page([...history, data.before])}
              >
                Next
                <ChevronRight />
              </button>
            </div>
          )}
        </>
      )}
    </Panel>
  );
}

type Verdict = {
  id: string;
  purpose: string;
  revision: string;
  target: string;
  decision: string;
  note: string;
  decided_at: number;
  decided_by: string;
};
function AddDecision({ task: t, rows }: { task: Task; rows: Verdict[] }) {
  const { p, notify, close, refresh } = useDesk();
  const [action, change] = useState("merge");
  const [target, select] = useState("");
  const prior = rows.find(
    (r) =>
      r.revision === t.revision &&
      r.purpose === action &&
      r.target === target.trim(),
  );
  return (
    <Form
      label="Record decision"
      submit={async (f) => {
        await api(p + "/tasks/" + t.id + "/decisions", "POST", {
          purpose: action,
          revision: t.revision,
          decision: val(f, "decision"),
          target: target.trim(),
          note: val(f, "note"),
          previous: prior?.id,
        });
        close();
        refresh();
        notify("Decision saved");
      }}
    >
      <h3>{t.title}</h3>
      <small className="prose">Accepted revision {t.revision}</small>
      <p className="notice">
        This record applies only to this object and action. No external
        operation will run.
      </p>
      <label>
        Action
        <select value={action} onChange={(e) => change(e.target.value)}>
          {["merge", "publish", "send"].map((k) => (
            <option key={k} value={k}>
              {titleCase(k)}
            </option>
          ))}
        </select>
      </label>
      <label>
        Exact target
        <input
          value={target}
          onChange={(e) => select(e.target.value)}
          name="target"
          required
          maxLength={2000}
          placeholder="Branch, release or recipient reference"
        />
      </label>
      {prior && (
        <small>
          Last decision · {titleCase(prior.decision)} ·{" "}
          {fullTime(prior.decided_at)}
        </small>
      )}
      <label>
        Decision
        <select
          required
          name="decision"
          defaultValue=""
          key={prior?.id || action}
        >
          <option value="">Select a decision</option>
          {prior?.decision !== "allow" && <option value="allow">Allow</option>}
          {prior?.decision !== "deny" && <option value="deny">Deny</option>}
          {prior?.decision === "allow" && (
            <option value="revoke">Revoke permission</option>
          )}
        </select>
      </label>
      <label>
        Reason
        <textarea name="note" required rows={2} maxLength={2000} />
      </label>
    </Form>
  );
}
export function ReleaseDecisions({ task: t }: { task: Task }) {
  const { me, p, show, manage } = useDesk();
  const ready = t.status === "succeeded" && t.revision;
  const { data, error } = useResource<Verdict[]>(
    ready ? p + "/tasks/" + t.id + "/decisions" : null,
  );
  if (!ready) return null;
  return (
    <Panel title="Release decisions">
      <div className="padded stack">
        <p>
          <ShieldCheck size={16} /> Accepted revision {short(t.revision)}. Each
          target needs a separate decision.
        </p>
        {!data ? (
          <Wait error={error} />
        ) : (
          <>
            {["merge", "publish", "send"].map((k) => (
              <div className="stack" key={k}>
                <div className="between">
                  <b>{titleCase(k)}</b>
                  <small>
                    {data.some((r) => r.purpose === k)
                      ? "Latest first"
                      : "No decision"}
                  </small>
                </div>
                {data
                  .filter((r) => r.purpose === k)
                  .map((r) => (
                    <div key={r.id} className="desk-changes">
                      <div className="between">
                        <b>{r.target}</b>
                        <Badge value={r.decision} />
                      </div>
                      <p>{r.note}</p>
                      <small>
                        {me.id === r.decided_by ? "You" : short(r.decided_by)} ·{" "}
                        {fullTime(r.decided_at)}
                      </small>
                    </div>
                  ))}
              </div>
            ))}
            {manage && (
              <div>
                <button
                  onClick={() =>
                    show(
                      "Release decision",
                      <AddDecision task={t} rows={data} />,
                    )
                  }
                >
                  <ClipboardCheck />
                  Record decision
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </Panel>
  );
}
