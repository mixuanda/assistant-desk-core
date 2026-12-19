import { ProgressThread } from "./Thread";
import { Followups, ReleaseDecisions } from "./Followups";
import { DeskTask } from "./Workboard";
import { Planning, planRequest } from "./Planning";
import { useState } from "react";
import { DeliveryPolicy } from "./DeliveryPolicy";
import { TextArtifact } from "./TextArtifact";
import { ActionData } from "./Connections";
import {
  ArrowLeft,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  GitBranch,
  ListChecks,
  Plus,
  RotateCcw,
  Square,
  X,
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
  nameOf,
  Panel,
  requestId,
  short,
  useDesk,
  useResource,
  val,
  Wait,
} from "./ui";
import type { AuditEvent, Log, Run, Session, Task } from "./types";

export function AddTask() {
  const { dispatch, show, project } = useDesk();
  if (project.pilots_only) return null;
  return dispatch ? (
    <button
      className="primary"
      onClick={() => show("New task", <TaskForm />, true)}
    >
      <Plus />
      New task
    </button>
  ) : null;
}

function Stage({
  index,
  session,
  parent,
  initialAgent,
}: {
  index: number;
  session?: Session;
  parent?: Task;
  initialAgent?: string;
}) {
  const { overview, project, p } = useDesk();
  const parentBoundary = overview.agents.find(
    (a) => a.id === parent?.agent_id,
  )?.boundary;
  const eligible = overview.agents.filter(
    (a) =>
      a.enabled &&
      a.permissions.includes("execute") &&
      (!parentBoundary || a.boundary === parentBoundary),
  );
  const [environment, selectEnvironment] = useState(
    session?.worker_id || (session ? "external" : ""),
  );
  const matches = (id: string) =>
    eligible.filter((a) => !id || (a.worker_id || "external") === id);
  const agents = matches(environment);
  const [agentId, change] = useState(
    session?.agent_id || initialAgent || agents[0]?.id || "",
  );
  const { data: deps } = useResource<Task[]>(
    index === 0 ? p + "/tasks?limit=200" : null,
  );
  const agent = agents.find((a) => a.id === agentId);
  const prefix = index + ".";
  const [boundary, changeBoundary] = useState(parentBoundary || "personal");
  const [title, setTitle] = useState(
    session ? "Continue session" : parent ? "Follow up on " + parent.title : "",
  );
  const [gate, setGate] = useState("none");
  return (
    <div className="stack">
      <label>
        Task title
        <input
          required
          name={prefix + "title"}
          placeholder="What needs to happen?"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          maxLength={200}
        />
      </label>
      <label>
        Instructions
        <textarea
          required
          name={prefix + "prompt"}
          rows={4}
          placeholder="Describe the work, expected result, and constraints."
          maxLength={65536}
        />
      </label>
      <div className="fields">
        <label>
          Environment
          <select
            value={environment}
            disabled={!!session}
            onChange={(e) => {
              const choice = e.target.value;
              selectEnvironment(choice);
              const filtered = matches(choice);
              if (
                !filtered.some((a) => a.id === agentId) &&
                (agentId || choice === "external")
              )
                change(filtered[0]?.id || "");
            }}
          >
            <option value="">Any eligible environment</option>
            {eligible.some((a) => !a.worker_id) && (
              <option value="external">External client</option>
            )}
            {overview.workers
              .filter((w) => eligible.some((a) => a.worker_id === w.id))
              .map((w) => (
                <option value={w.id} key={w.id}>
                  {w.name} · {w.availability}
                </option>
              ))}
          </select>
          <input
            type="hidden"
            name={prefix + "worker_id"}
            value={
              agent?.worker_id ||
              (environment === "external" ? "" : environment)
            }
          />
        </label>
        <label>
          Agent
          <select
            value={agentId}
            disabled={!!session}
            onChange={(e) => change(e.target.value)}
          >
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} · {a.availability}
              </option>
            ))}
            {project.automation && !session && environment !== "external" && (
              <option value="">Route automatically</option>
            )}
          </select>
          <input type="hidden" name={prefix + "agent_id"} value={agentId} />
        </label>
        {!agent && (
          <label>
            Account boundary
            <select
              name={prefix + "boundary"}
              value={boundary}
              onChange={(e) => changeBoundary(e.target.value)}
            >
              {(parentBoundary
                ? [parentBoundary]
                : ["personal", "organization"]
              ).map((b) => (
                <option key={b}>{b}</option>
              ))}
            </select>
          </label>
        )}
        {agent?.models.length ? (
          <label>
            Model
            <select name={prefix + "model"}>
              {agent.models.map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          </label>
        ) : !agent ? (
          <>
            <label>
              Required capability
              <input name={prefix + "capability"} required />
            </label>
            <label>
              Model ID
              <input
                name={prefix + "model"}
                placeholder="Optional routing constraint"
              />
            </label>
          </>
        ) : null}
        <label>
          Priority
          <select name={prefix + "priority"} defaultValue="0">
            <option value="10">Urgent</option>
            <option value="5">High</option>
            <option value="0">Normal</option>
            <option value="-5">Low</option>
          </select>
        </label>
        <label>
          Timeout in seconds
          <input
            type="number"
            min="5"
            max={project.policy.max_timeout}
            name={prefix + "timeout"}
            defaultValue={Math.min(900, project.policy.max_timeout)}
            required
          />
        </label>
        <label>
          Before execution
          <select
            name={prefix + "approval"}
            value={gate}
            onChange={(e) => setGate(e.target.value)}
          >
            <option value="none">Project policy</option>
            <option value="review">Review plan and delivery</option>
            <option value="founder">Founder decision</option>
          </select>
        </label>
      </div>
      {gate !== "none" && (
        <label>
          Decision needed
          <input
            name={prefix + "reason"}
            placeholder="What should the reviewer verify?"
            required
          />
        </label>
      )}
      <Planning
        title={title}
        prefix={prefix}
        boundary={agent?.boundary || boundary}
        agent={agentId}
        session={session?.id}
      />
      <DeliveryPolicy
        prefix={prefix}
        agentId={agentId}
        boundary={agent?.boundary || boundary}
        defaultReview={gate === "review"}
        composable={index > 0 || !!deps?.length}
      />
      {index === 0 && !!deps?.length && (
        <details open={!!parent}>
          <summary>Dependencies{parent ? " · 1 selected" : ""}</summary>
          <div className="checks scroll">
            {[
              ...(parent && !deps.some((t) => t.id === parent.id)
                ? [parent]
                : []),
              ...deps,
            ]
              .filter(
                (t) =>
                  t.ownership === "local" &&
                  !t.superseded_by &&
                  (!agent ||
                    overview.agents.find((a) => a.id === t.agent_id)
                      ?.boundary === agent.boundary),
              )
              .map((t) => (
                <label key={t.id}>
                  <input
                    name={prefix + "depends_on"}
                    type="checkbox"
                    value={t.id}
                    defaultChecked={t.id === parent?.id}
                  />
                  {t.title} · {t.status}
                </label>
              ))}
          </div>
        </details>
      )}
      {session && (
        <div className="notice">
          Continue {short(session.id)} with the same agent and environment.
        </div>
      )}
      {agent && (
        <small>
          {agent.boundary} · {agent.account} ·{" "}
          {agent.worker_id
            ? nameOf(overview.workers, agent.worker_id)
            : "External client"}{" "}
          · {agent.adapter}. An offline executor keeps tasks queued.
        </small>
      )}
    </div>
  );
}
export function TaskForm({
  session,
  parent,
  initialAgent,
}: {
  session?: Session;
  parent?: Task;
  initialAgent?: string;
}) {
  const { overview, p, refresh, close, notify, manage } = useDesk();
  const [stages, setStages] = useState(1),
    [id] = useState(requestId);
  if (
    !overview.agents.some((a) => a.enabled && a.permissions.includes("execute"))
  )
    return (
      <Empty
        title="No execution agent"
        body="Register an enabled agent with execution permission first."
        action={
          manage && (
            <button
              onClick={() => {
                close();
                go("agents");
              }}
            >
              Open agents
            </button>
          )
        }
      />
    );
  return (
    <Form
      label={stages > 1 ? "Dispatch workflow" : "Dispatch task"}
      submit={async (form) => {
        const rows = Array.from({ length: stages }, (_, i) => {
          const get = (k: string) => val(form, i + "." + k);
          return {
            ...planRequest(form, i + "."),
            title: get("title"),
            prompt: get("prompt"),
            agent_id: get("agent_id") || undefined,
            capability: get("capability") || undefined,
            boundary: get("boundary") || undefined,
            worker_id: get("worker_id") || undefined,
            model: get("model") || undefined,
            priority: Number(get("priority")),
            timeout: Number(get("timeout")),
            approval: get("approval"),
            acceptance: get("acceptance") || "auto",
            criteria: get("criteria") || undefined,
            lead_id: get("lead_id") || undefined,
            composite: form.has(i + ".composite"),
            text_artifact: form.has(i + ".text_artifact") || undefined,
            reason: get("reason") || undefined,
            session_id: i === 0 ? session?.id : undefined,
            depends_on: list(form, i + ".depends_on"),
          };
        });
        const first =
          stages > 1
            ? (
                await api<{ tasks: Task[] }>(
                  p + "/workflows",
                  "POST",
                  { stages: rows },
                  id,
                )
              ).tasks[0]
            : await api<Task>(p + "/tasks", "POST", rows[0], id);
        refresh();
        close();
        notify(stages > 1 ? "Workflow created" : "Task created");
        go("tasks/" + first.id);
      }}
    >
      {Array.from({ length: stages }, (_, i) => (
        <div key={i} className="stack">
          {stages > 1 && (
            <div className="between">
              <h3>Stage {i + 1}</h3>
              {i === stages - 1 && (
                <button
                  type="button"
                  className="icon"
                  aria-label="Remove last stage"
                  onClick={() => setStages(i)}
                >
                  <X />
                </button>
              )}
            </div>
          )}
          <Stage
            index={i}
            session={i === 0 ? session : undefined}
            parent={i === 0 ? parent : undefined}
            initialAgent={i === 0 ? initialAgent : undefined}
          />
        </div>
      ))}
      {stages < 20 && (
        <button
          type="button"
          className="subtle"
          onClick={() => setStages(stages + 1)}
        >
          <GitBranch />
          Add a dependent stage
        </button>
      )}
    </Form>
  );
}
export function TaskTable({
  tasks,
  brief = false,
}: {
  tasks: Task[];
  brief?: boolean;
}) {
  const { overview } = useDesk();
  if (!tasks.length)
    return (
      <Empty
        title="No tasks here"
        body="Dispatched work and its latest verified state will appear here."
      />
    );
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Task</th>
            <th>Status</th>
            <th>Agent</th>
            {!brief && <th>Priority</th>}
            <th>Updated</th>
          </tr>
        </thead>
        <tbody>
          {tasks.map((t) => (
            <tr
              className="clickable"
              key={t.id}
              onClick={() => go("tasks/" + t.id)}
            >
              <td className="title-cell">
                <a href={"#/tasks/" + t.id}>{t.title}</a>
                <small>
                  {t.stage ? "Stage " + t.stage + " · " : ""}
                  {short(t.id)}
                </small>
              </td>
              <td>
                <Badge
                  value={t.ownership === "released" ? "released" : t.status}
                />
              </td>
              <td>
                <span className="ident">
                  <Avatar small name={nameOf(overview.agents, t.agent_id)} />
                  {nameOf(overview.agents, t.agent_id)}
                </span>
              </td>
              {!brief && (
                <td>
                  {t.priority >= 10
                    ? "Urgent"
                    : t.priority > 0
                      ? "High"
                      : t.priority < 0
                        ? "Low"
                        : "Normal"}
                </td>
              )}
              <td className="muted" title={fullTime(t.updated_at)}>
                {age(t.updated_at)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function TaskPage() {
  const { p } = useDesk();
  const query = new URLSearchParams(location.hash.split("?")[1] || "");
  const [status, setStatus] = useState(query.get("status") || ""),
    [text, search] = useState(query.get("q") || "");
  const [cursors, page] = useState<number[]>([0]);
  const size = 25;
  const { data, error } = useResource<Task[]>(
    p +
      "/tasks?" +
      new URLSearchParams({
        limit: String(size + 1),
        status,
        search: text,
        before: String(cursors.at(-1)),
      }),
  );
  return (
    <>
      <Heading
        title="Tasks"
        detail="Dispatch work and follow each stage through to completion."
      >
        <AddTask />
      </Heading>
      <Panel>
        <div className="filters">
          <input
            type="search"
            aria-label="Filter task titles"
            value={text}
            onChange={(e) => {
              search(e.target.value);
              page([0]);
            }}
            placeholder="Filter by title or task ID"
          />
          <select
            aria-label="Task status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              page([0]);
            }}
          >
            <option value="">All statuses</option>
            {[
              "queued",
              "awaiting_approval",
              "awaiting_review",
              "changes_requested",
              "blocked",
              "dispatched",
              "accepted",
              "running",
              "cancelling",
              "succeeded",
              "cancelled",
              "failed",
              "timed_out",
              "interrupted",
              "rejected",
            ].map((v) => (
              <option value={v} key={v}>
                {v.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </div>
        {data ? (
          <TaskTable tasks={data.slice(0, size)} />
        ) : (
          <Wait error={error} />
        )}
        <div className="pager">
          <small>Page {cursors.length}</small>
          <button
            className="icon"
            aria-label="Previous page"
            disabled={cursors.length <= 1}
            onClick={() => page(cursors.slice(0, -1))}
          >
            <ChevronLeft />
          </button>
          <button
            className="icon"
            aria-label="Next page"
            disabled={!data || data.length <= size}
            onClick={() => data && page([...cursors, data[size - 1].cursor])}
          >
            <ChevronRight />
          </button>
        </div>
      </Panel>
    </>
  );
}

function Recovery({ task }: { task: Task }) {
  const { p, close, refresh } = useDesk();
  return (
    <Form
      label="Request recovery"
      submit={async (f) => {
        await api(p + "/tasks/" + task.id + "/recover", "POST", {
          mode: val(f, "mode"),
          reason: val(f, "reason"),
          confirmed_stopped: f.has("stopped"),
        });
        close();
        refresh();
      }}
    >
      <p>
        The owner must review prior side effects before another attempt can
        start.
      </p>
      <label>
        Recovery mode
        <select name="mode">
          <option value="retry">Start a new session</option>
          {(task.session?.external_id || task.session?.checkpoint) && (
            <option value="resume">Resume the prior session</option>
          )}
        </select>
      </label>
      <label>
        Evidence and reason
        <textarea name="reason" required />
      </label>
      <label className="check">
        <input type="checkbox" name="stopped" required />I verified the prior
        executor has stopped.
      </label>
    </Form>
  );
}

function Attempt({ run }: { run: Run }) {
  const { p } = useDesk();
  const { data: logs, error } = useResource<Log[]>(
    p + "/logs?run_id=" + run.id,
  );
  return (
    <article className="attempt">
      <div className="between">
        <h3>Attempt {run.attempt}</h3>
        <Badge value={run.status} />
      </div>
      <div className="milestones">
        {Object.entries({
          Dispatched: run.dispatched_at,
          Accepted: run.accepted_at,
          Started: run.started_at,
          Ended: run.ended_at,
        }).map(([key, at]) => (
          <div key={key} className={at ? "occurred" : ""}>
            <i />
            <b>{key}</b>
            <small>{at ? fullTime(at) : "No receipt"}</small>
          </div>
        ))}
      </div>
      <CopyText text={run.id} />
      <small>Execution session · {run.session_id}</small>
      {run.reason && <p>{run.reason}</p>}
      {!run.ended_at && (
        <small>
          Lease until {fullTime(run.lease_until)} · Deadline{" "}
          {fullTime(run.deadline)}
        </small>
      )}
      {logs?.length ? (
        <pre>
          {logs
            .slice()
            .reverse()
            .map((l) => fullTime(l.at) + " [" + l.level + "] " + l.message)
            .join("\n")}
        </pre>
      ) : (
        <small>No log entries</small>
      )}
      <ErrorLine text={error} />
      {run.usage && <Json value={run.usage} />}
    </article>
  );
}
export function TaskDetail({ id }: { id: string }) {
  const { p, me, overview, show, dispatch, approve, manage, project } =
    useDesk();
  const { data: t, error } = useResource<Task>(
    p + "/tasks/" + encodeURIComponent(id),
  );
  const { data: events } = useResource<AuditEvent[]>(
    p + "/events?descending=true&task_id=" + encodeURIComponent(id),
  );
  if (!t) return <Wait error={error} />;
  const canAct = dispatch && t.ownership === "local" && !t.superseded_by;
  const done = [
    "succeeded",
    "changes_requested",
    "rejected",
    "cancelled",
    "failed",
    "interrupted",
    "timed_out",
  ].includes(t.status);
  return (
    <div className="stack page-stack">
      <a href="#/tasks" className="see">
        <ArrowLeft />
        All tasks
      </a>
      {t.superseded_by && (
        <p className="notice warn">
          This is a historical delivery.{" "}
          <a href={"#/tasks/" + t.superseded_by}>Open the replacement</a>
        </p>
      )}
      <Heading
        title={t.title}
        detail={
          t.workflow_id
            ? "Stage " + t.stage + " · " + t.workflow_id
            : short(t.id)
        }
      >
        {canAct && !project.pilots_only && t.status === "succeeded" && (
          <>
            <button
              onClick={() =>
                show("Hand off work", <TaskForm parent={t} />, true)
              }
            >
              <GitBranch />
              Handoff
            </button>
            {t.session?.status === "succeeded" &&
              (t.session?.external_id || t.session?.checkpoint) && (
                <button
                  className="primary"
                  onClick={() =>
                    show(
                      "Continue session",
                      <TaskForm session={t.session} />,
                      true,
                    )
                  }
                >
                  <ArrowRight />
                  Continue
                </button>
              )}
          </>
        )}
        {canAct && !done && t.status !== "cancelling" && (
          <button
            onClick={() =>
              show(
                "Stop task",
                <Confirm
                  path={p + "/tasks/" + id + "/cancel"}
                  text="Ask the executor to stop. Already committed side effects will remain."
                  label="Stop task"
                  danger
                />,
              )
            }
          >
            <Square />
            Cancel task
          </button>
        )}
        {canAct && done && !["succeeded", "rejected"].includes(t.status) && (
          <button onClick={() => show("Recover task", <Recovery task={t} />)}>
            <RotateCcw />
            Recover
          </button>
        )}
        {approve &&
          ["awaiting_approval", "awaiting_review"].includes(t.status) && (
            <a className="button primary" href="#/approvals">
              <ListChecks />
              Review
            </a>
          )}
      </Heading>
      <div className="two-col">
        <div className="stack">
          <Panel title="Instructions" aside={<Badge value={t.status} />}>
            <div className="padded stack">
              <p className="prose">{t.prompt}</p>
              {t.reason && <div className="notice warn">{t.reason}</div>}
              {t.dependencies?.map((d) => (
                <a
                  className="between relation"
                  href={"#/tasks/" + d.id}
                  key={d.id}
                >
                  {d.title}
                  <Badge value={d.status} />
                </a>
              ))}
            </div>
          </Panel>
          {t.result && (
            <Panel title="Result">
              <div className="padded stack">
                <p className="prose">
                  {typeof t.result.text === "string"
                    ? t.result.text
                    : JSON.stringify(t.result, null, 2)}
                </p>
                <small>
                  Reported by{" "}
                  {nameOf(
                    [...overview.workers, ...overview.agents],
                    t.result.reported_by,
                  )}{" "}
                  · Agent {nameOf(overview.agents, t.result.agent_id)}
                </small>
                {t.evidence?.map((v, i) => (
                  <CopyText key={i} text={v} />
                ))}
              </div>
            </Panel>
          )}
          {t.ownership === "local" && !!t.writeback && t.source_json && (
            <ProgressThread task={t} />
          )}
          {!t.superseded_by && <DeskTask task={t} />}
          {!t.superseded_by && t.ownership === "local" && (
            <Followups task={t} />
          )}
          {!t.superseded_by && t.ownership === "local" && (
            <ReleaseDecisions task={t} />
          )}

          {t.review_level && t.review_level !== "none" && (
            <Panel
              title="Delivery review"
              aside={<Badge value={t.review_level} />}
            >
              <div className="padded stack">
                {t.lead_id && (
                  <b>Review lead · {nameOf(overview.agents, t.lead_id)}</b>
                )}
                {t.criteria && <p className="prose">{t.criteria}</p>}
                {t.status === "awaiting_review" && (
                  <div className="notice">
                    The run finished. Release of dependent tasks and final
                    replies is on hold.
                  </div>
                )}
                {t.submissions?.map((s) => (
                  <details key={s.id} open={s.id === t.revision}>
                    <summary>
                      {short(s.id)} · {fullTime(s.created_at)}
                    </summary>
                    <CopyText text={s.id} />
                    <TextArtifact material={s.material} />
                    {t.approvals
                      ?.filter((a) => a.revision === s.id)
                      .map((a) => (
                        <div className="sub-item" key={a.id}>
                          <div className="between">
                            <b>
                              {a.kind === "signoff"
                                ? "Coordinator sign-off"
                                : "Independent review"}
                            </b>
                            <Badge value={a.status} />
                          </div>
                          {a.decision && (
                            <p>
                              {a.decision} · {a.service}
                            </p>
                          )}
                        </div>
                      ))}
                    <details>
                      <summary>Submitted evidence</summary>
                      <Json value={s.material} />
                    </details>
                  </details>
                ))}
              </div>
            </Panel>
          )}
          <Panel title="Execution history">
            {t.runs?.length ? (
              t.runs
                .slice()
                .reverse()
                .map((r) => <Attempt key={r.id} run={r} />)
            ) : (
              <Empty title="No execution receipt yet" />
            )}
          </Panel>
          {t.source_json && (
            <Panel title="Source & writeback">
              <div className="padded stack">
                <Json value={t.source_json} />
                {t.writebacks?.map((a) => (
                  <div key={a.id}>
                    <div className="between">
                      <b>{a.operation}</b>
                      <Badge value={a.status} />
                    </div>
                    {a.result && <Json value={a.result} />}
                    <ErrorLine text={a.error} />
                    {manage && (
                      <button
                        onClick={() =>
                          show(
                            "Operation receipt",
                            <ActionData id={a.id} />,
                            true,
                          )
                        }
                      >
                        View operation
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </Panel>
          )}
        </div>
        <div className="stack">
          <Panel title="Assignment">
            <div className="padded stack">
              <KeyValues
                items={{
                  "Requested by": nameOf([me, ...overview.agents], t.requester),
                  Executor: nameOf(overview.agents, t.agent_id),
                  Environment: t.worker_id
                    ? nameOf(overview.workers, t.worker_id)
                    : "External client",
                  Model:
                    t.model ||
                    (overview.agents.find((a) => a.id === t.agent_id)
                      ?.adapter === "text"
                      ? "Not applicable"
                      : "Client default"),
                  Owner: t.ownership,
                  Created: fullTime(t.created_at),
                  Updated: fullTime(t.updated_at),
                }}
              />
              <small>Task ID</small>
              <CopyText text={t.id} />
              <small>Session ID</small>
              <CopyText text={t.session_id} />
              {t.session?.external_id &&
                t.session.external_id !== t.session_id && (
                  <>
                    <small>Provider session</small>
                    <CopyText text={t.session.external_id} />
                  </>
                )}
              {t.session?.link && t.session.link.startsWith("https://") && (
                <a
                  className="see"
                  href={t.session.link}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open provider session <ArrowRight />
                </a>
              )}
              {t.session?.checkpoint && (
                <details>
                  <summary>Last checkpoint</summary>
                  <Json value={t.session.checkpoint} />
                </details>
              )}
            </div>
          </Panel>
          <Panel title="Event timeline">
            <div className="timeline">
              {events?.map((e) => (
                <div key={e.id}>
                  <i />
                  <strong>{e.type}</strong>
                  <small>
                    {fullTime(e.at)} · {short(e.source)}
                  </small>
                </div>
              ))}
            </div>
          </Panel>
        </div>
      </div>
    </div>
  );
}
