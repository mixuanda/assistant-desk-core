import { Plans } from "./Plans";
import { Daily, sections } from "./Daily";
import { Followups } from "./Followups";
import { useState } from "react";
import {
  Star,
  BookmarkCheck,
  CalendarClock,
  CircleAlert,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Radio,
  Link2,
  ListFilter,
} from "lucide-react";
import {
  api,
  age,
  Badge,
  Empty,
  Confirm,
  ErrorLine,
  Form,
  fullTime,
  Heading,
  message,
  nameOf,
  Panel,
  short,
  Tabs,
  titleCase,
  useDesk,
  useResource,
  val,
  Wait,
} from "./ui";
import { Capacity, ChangePlan, forecast, zone } from "./Planning";
import type { Budget, Task } from "./types";

type Evidence = Task & {
  started_at?: number;
  accepted_at?: number;
  ended_at?: number;
  usage?: Budget;
  lease_until?: number;
  link?: string;
  progress?: string;
  last_log_at?: number;
  day_runs?: {
    id: string;
    attempt: number;
    status: string;
    started_at?: number;
    ended_at?: number;
  }[];
  open_blocker?: {
    id: string;
    status: string;
    lead_id: string;
    resolver: string;
  };
  receipt?: {
    event_id?: string;
    action_id?: string;
    kind: string;
    state: string;
    received: boolean;
    at?: number;
  };
  held: boolean;
  thread_wait: boolean;
  running: boolean;
  late: boolean;
  urgent: boolean;
  bound_session: boolean;
  mismatch: boolean;
  execution_state: string;
  source?: {
    issue: string;
    state?: string;
    url?: string;
    coverage: string;
    at?: number;
    method?: string;
    creation?: { state: string; at?: number };
  };
  last_seq: number | null;
  latest_seq: number;
  unread: number;
  changes?: { type: string; seq: number; at: number }[];
};
type Board = {
  day: string;
  zone: string;
  as_of: number;
  counts: Record<string, number>;
  items: Evidence[];
  before?: number;
};
const views: Record<string, string> = {
  open: "Open work",
  running: "Active leases",
  today: "Today",
  progress: "In progress",
  attention: "Urgent or overdue",
  watching: "Watching",
  changes: "Changes",
  all: "All tasks",
};
const labels: Record<string, string> = {
  running: "Started · live lease",
  unbound: "Started · check session",
  expired: "Verify expired lease",
  ended: "Run ended",
  stopping: "Stop pending",
  not_started: "No start recorded",
};
function Attach({ task: t }: { task: Task }) {
  const { p, notify, refresh, close } = useDesk();
  return (
    <Form
      label="Link issue"
      submit={async (f) => {
        await api(p + "/tasks/" + t.id + "/source", "PUT", {
          action_id: val(f, "action"),
        });
        close();
        refresh();
        notify("Linked to the original issue");
      }}
    >
      <h3>{t.title}</h3>
      <p>
        Choose a successful Linear issue.read receipt or a verified issue.create
        action in this project and account boundary. A creation check confirms
        the issue contents. Use a separate read for current status.
      </p>
      <label>
        Action ID
        <input required name="action" placeholder="act_…" />
      </label>
      <small>Linking does not create or update the upstream issue.</small>
    </Form>
  );
}
function Actions({ item: t }: { item: Evidence }) {
  const { dispatch, manage, p, refresh, notify, show, me } = useDesk();
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState("");
  async function watch(value: boolean) {
    setBusy(true);
    fail("");
    try {
      await api(p + "/tasks/" + t.id + "/watch", "PUT", {
        watching: value,
        through: value ? t.latest_seq : undefined,
      });
      refresh();
      notify(
        !value
          ? "Removed from your list"
          : t.last_seq == null
            ? "Added to your list"
            : "Changes marked as read",
      );
    } catch (e) {
      fail(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="actions desk-controls">
        <button
          className={t.last_seq == null ? "" : "watched"}
          disabled={busy}
          aria-pressed={t.last_seq != null}
          onClick={() => watch(t.last_seq == null)}
        >
          <Star fill={t.last_seq != null ? "currentColor" : "none"} />
          {t.last_seq == null ? "Watch" : "Unwatch"}
        </button>
        {t.receipt?.event_id &&
          t.requester === me.id &&
          !t.receipt.received && (
            <button
              onClick={() =>
                show(
                  "Confirm receipt",
                  <Confirm
                    path={p + "/events/" + t.receipt?.event_id + "/ack"}
                    text={
                      "I have read the result for “" +
                      t.title +
                      "” and confirm receipt under my own identity."
                    }
                    label="Confirm receipt"
                  />,
                )
              }
            >
              Confirm receipt
            </button>
          )}
        {!!t.unread && (
          <button disabled={busy} onClick={() => watch(true)}>
            <BookmarkCheck />
            Mark read
          </button>
        )}
        {dispatch &&
          !t.superseded_by &&
          !["cancelled", "rejected", "succeeded"].includes(t.status) && (
            <button
              onClick={() =>
                show("Update schedule", <ChangePlan task={t} />, true)
              }
            >
              <CalendarClock />
              Edit plan
            </button>
          )}
        {manage && !t.superseded_by && !t.source && (
          <button
            onClick={() => show("Link a Linear issue", <Attach task={t} />)}
          >
            <Link2 />
            Link issue
          </button>
        )}
      </div>
      <ErrorLine text={error} />
    </>
  );
}

function Details({ item: t }: { item: Evidence }) {
  const { overview } = useDesk();
  return (
    <div className="desk-facts">
      <div className="desk-grid">
        <div>
          <small>Execution environment</small>
          <b>
            {t.worker_id
              ? nameOf(overview.workers, t.worker_id)
              : "External client"}
          </b>
        </div>
        <div>
          <small>Model</small>
          <b>{t.model || "Unspecified"}</b>
        </div>
        <div>
          <small>Accepted</small>
          <b>{fullTime(t.accepted_at)}</b>
        </div>
        <div>
          <small>Started</small>
          <b>{fullTime(t.started_at)}</b>
        </div>
        <div>
          <small>Estimate</small>
          <b>{forecast(t.estimate)}</b>
        </div>
        <div>
          <small>This run</small>
          <b>{forecast(t.usage)}</b>
        </div>
        <div>
          <small>Session</small>
          <b>
            {t.link && t.link.startsWith("https://") ? (
              <a href={t.link} target="_blank" rel="noreferrer">
                {short(t.session_id)} <ExternalLink size={12} />
              </a>
            ) : (
              short(t.session_id)
            )}
          </b>
          <small>
            {t.bound_session
              ? "Reference recorded"
              : "No checkpoint or external ID"}
          </small>
        </div>
        <div>
          <small>Last activity</small>
          <b>{fullTime(Math.max(t.updated_at, t.last_log_at || 0))}</b>
        </div>
      </div>
      {t.source && (
        <div className="between">
          <span>
            {t.source.url ? (
              <a target="_blank" href={t.source.url} rel="noreferrer">
                Open original issue <ExternalLink size={13} />
              </a>
            ) : (
              short(t.source.issue)
            )}{" "}
            · {t.source.method || "No sample"}
          </span>
          <small>
            {t.source.coverage} · {fullTime(t.source.at)}
            {t.source.creation && (
              <span>
                {" "}
                · Creation {t.source.creation.state} ·{" "}
                {fullTime(t.source.creation.at)}
              </span>
            )}
          </small>
        </div>
      )}
      {t.goal && (
        <p>
          <b>Goal</b> · {t.goal}
        </p>
      )}
      {t.scope && (
        <p>
          <b>Scope</b> · {t.scope}
        </p>
      )}
      {t.progress && (
        <p className="notice prose">
          {t.progress} · {age(t.last_log_at)}
        </p>
      )}
      {t.dependencies?.map((d) => (
        <a key={d.id} className="between relation" href={"#/tasks/" + d.id}>
          Requires {d.title}
          <Badge value={d.status} />
        </a>
      ))}
      {!!t.changes?.length && (
        <div className="desk-changes">
          <b>
            {t.unread} {t.unread === 1 ? "change" : "changes"} since your last
            check
          </b>
          {t.changes.map((e) => (
            <div key={e.seq} className="between">
              <span>{titleCase(e.type)}</span>
              <small>{fullTime(e.at)}</small>
            </div>
          ))}
          {t.unread > 5 && (
            <a href={"#/tasks/" + t.id}>View full task history</a>
          )}
        </div>
      )}
      <Actions item={t} />
    </div>
  );
}

function Facts({ t }: { t: Evidence }) {
  return (
    <>
      <div className="desk-grid desk-glance">
        <div>
          <small>Execution evidence</small>
          <b className={t.execution_state === "running" ? "desk-active" : ""}>
            {labels[t.execution_state]}
          </b>
        </div>
        <div>
          <small>Linear</small>
          <b>
            {t.source
              ? titleCase(t.source.state || "unknown")
              : "No linked issue"}
          </b>
          {t.source && t.source.coverage !== "recent" && (
            <small>Check {t.source.coverage} sample</small>
          )}
        </div>
        <div>
          <small>Business deadline</small>
          <b className={t.late ? "desk-late" : ""}>
            {t.due_at ? fullTime(t.due_at) : "Not set"}
          </b>
        </div>
        <div>
          <small>Expected delivery</small>
          <b>{t.eta_at ? fullTime(t.eta_at) : "Not set"}</b>
        </div>
      </div>
      {t.thread_wait &&
        ["queued", "blocked", "awaiting_approval"].includes(t.status) && (
          <div className="notice warn">
            Check the original thread. Both early replies and the original
            connection need verification before execution.
          </div>
        )}
      {t.held && (
        <div className="notice warn">
          An internal blocker is holding future claims and recovery.
        </div>
      )}
      {t.open_blocker && (
        <small>
          Blocker · {titleCase(t.open_blocker.status)} · Resolver{" "}
          {t.open_blocker.resolver}
        </small>
      )}
      {t.receipt && (
        <p className={t.receipt.received ? "notice" : "notice warn"}>
          {t.receipt.kind === "source" ? "Original reply" : "Requester receipt"}{" "}
          · {titleCase(t.receipt.state)}
          {t.receipt.at ? " · " + fullTime(t.receipt.at) : ""}
        </p>
      )}
      {!!t.day_runs?.length && (
        <div className="desk-changes">
          <small>Today's attempts · latest 25</small>
          {t.day_runs.map((r) => (
            <div className="between" key={r.id}>
              <span>
                #{r.attempt} · {short(r.id)} · {titleCase(r.status)}
              </span>
              <small>
                {fullTime(r.started_at)} –{" "}
                {r.ended_at ? fullTime(r.ended_at) : "Open"}
              </small>
            </div>
          ))}
        </div>
      )}
      {t.mismatch && (
        <div className="notice warn">
          Linear and the execution record disagree. Check the original issue
          before resuming work.
        </div>
      )}
    </>
  );
}

export function DeskTask({ task }: { task: Task }) {
  const { p } = useDesk();
  const { data, error } = useResource<Board>(
    task.ownership === "local"
      ? p + "/desk?view=all&task_id=" + encodeURIComponent(task.id)
      : null,
  );
  if (task.ownership !== "local") return null;
  const t = data?.items[0];
  return (
    <Panel
      title="Work plan"
      aside={t?.urgent ? <Badge value="urgent" /> : undefined}
    >
      {t ? (
        <div className="padded stack">
          <Facts t={t} />
          <Details item={t} />
        </div>
      ) : (
        <Wait error={error} />
      )}
    </Panel>
  );
}

const metrics = [
  { value: "running", text: "Active leases", icon: Radio },
  { value: "attention", text: "Urgent or overdue", icon: CircleAlert },
  { value: "watching", text: "Watching", icon: Star },
  { value: "changes", text: "Changed tasks", icon: BookmarkCheck },
];

function Queue({ daily = false }: { daily?: boolean }) {
  const filters = daily ? sections : views;
  const { overview, p } = useDesk();
  const [view, set] = useState(daily ? "planned" : "open");
  const [history, page] = useState<number[]>([0]);
  const { data, error } = useResource<Board>(
    p +
      (daily ? "/desk/daily?view=" : "/desk?view=") +
      view +
      "&zone=" +
      encodeURIComponent(zone) +
      "&before=" +
      history[history.length - 1] +
      "&limit=24",
  );
  const viewOf = (v: string) => {
    set(v);
    page([0]);
  };
  return (
    <div className="stack">
      {daily ? (
        <Daily data={data} view={view} change={viewOf} />
      ) : (
        <div className="desk-grid desk-metrics">
          {metrics.map((m) => (
            <button
              key={m.value}
              aria-pressed={m.value === view}
              onClick={() => viewOf(m.value)}
            >
              <span>
                <m.icon size={17} />
                {m.text}
              </span>
              <strong>{data ? data.counts[m.value] : "—"}</strong>
            </button>
          ))}
        </div>
      )}
      <Panel
        title={filters[view]}
        aside={
          <label className="desk-select">
            <ListFilter size={16} />
            <select
              aria-label="Filter tasks"
              value={view}
              onChange={(e) => viewOf(e.target.value)}
            >
              {Object.entries(filters).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
        }
      >
        {!data ? (
          <Wait error={error} />
        ) : (
          <>
            <div className="desk-caption between">
              <small>
                {data.counts[view]} {data.counts[view] === 1 ? "task" : "tasks"}{" "}
                · {data.counts.overdue} overdue · {data.counts.urgent} urgent
                across all open work
              </small>
              <small>
                {fullTime(data.as_of)} · {data.zone}
              </small>
            </div>
            {data.items.length ? (
              data.items.map((t) => (
                <article className="sub-item stack desk-row" key={t.id}>
                  <div className="between">
                    <div>
                      <h3>
                        <a href={"#/tasks/" + t.id}>{t.title}</a>
                      </h3>
                      <small>
                        {nameOf(overview.agents, t.agent_id)} · {short(t.id)} ·{" "}
                        {age(t.updated_at)}
                      </small>
                    </div>
                    <div className="actions">
                      {!!t.unread && (
                        <span className="desk-unread">{t.unread} new</span>
                      )}
                      {t.urgent && <Badge value="urgent" />}
                      <Badge value={t.status} />
                    </div>
                  </div>
                  {t.superseded_by && (
                    <p>
                      This revision has been replaced.{" "}
                      <a href={"#/tasks/" + t.superseded_by}>
                        View the new task
                      </a>{" "}
                      to watch it separately.
                    </p>
                  )}
                  <Facts t={t} />
                  <details>
                    <summary>
                      {t.last_seq != null ? "Watching · " : ""}Evidence &
                      actions
                    </summary>
                    <Details item={t} />
                  </details>
                </article>
              ))
            ) : (
              <Empty
                title={
                  view === "changes"
                    ? "No unread changes"
                    : view === "watching"
                      ? "No watched tasks"
                      : "No matching work"
                }
                body={
                  view === "watching"
                    ? "Open a task and choose Watch to track it here."
                    : undefined
                }
              />
            )}
            {(data.before || history.length > 1) && (
              <div className="padded between">
                <button
                  disabled={history.length === 1}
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
    </div>
  );
}

export function Workboard() {
  const [tab, change] = useState(
    location.hash === "#/desk?tab=Plans" ? "Plans" : "Work queue",
  );
  return (
    <>
      <Heading
        title="Workbench"
        detail="Follow active work, check the evidence and plan the next handoff."
      />
      <div className="desk-tabs">
        <Tabs
          items={["Work queue", "Plans", "Follow-ups", "Daily", "Capacity"]}
          active={tab}
          change={change}
        />
      </div>
      {tab === "Plans" ? (
        <Plans />
      ) : tab === "Follow-ups" ? (
        <Followups />
      ) : tab === "Capacity" ? (
        <Capacity />
      ) : (
        <Queue key={tab} daily={tab === "Daily"} />
      )}
    </>
  );
}
