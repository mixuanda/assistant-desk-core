import { useState } from "react";
import type { Task } from "./types";
import { Plus, ChevronLeft, ChevronRight, Layers3 } from "lucide-react";
import {
  api,
  Badge,
  Empty,
  Form,
  fullTime,
  Json,
  list,
  nameOf,
  Panel,
  requestId,
  short,
  titleCase,
  useDesk,
  useResource,
  val,
  Wait,
} from "./ui";
import { Planning, Schedule, planRequest, planPayload } from "./Planning";
import { DeliveryFormat } from "./TextArtifact";

type Part = {
  ref: string;
  id: string;
  title: string;
  agent_id: string;
  status: string;
  revision?: string;
  retained: boolean;
};
type Proposed = {
  id: string;
  title: string;
  revision: string;
  requester: string;
  created_at: number;
  status: string;
  lead_id: string;
  successor?: string;
  previous?: string;
  thread_task?: string;
  steps: Part[];
};
type Review = Proposed & {
  material: {
    spec: { goal: string; scope: string; parts: Spec[]; integration: Spec };
    inputs: Record<string, string[]>;
    rebuild?: { replace: string[]; note: string };
    thread?: { reply: PlanReply; first_task: string; task_id: string };
  };
};
type Spec = {
  ref?: string;
  text_artifact?: boolean;
  title?: string;
  agent_id: string;
  criteria: string;
  acceptance: string;
  prompt: string;
};
type Page = { items: Proposed[]; before?: number };

export type PlanReply = {
  phase: "plan";
  responsibilities: string;
  dependencies: string;
  next_step: string;
};
export function ReplyFields({ approved }: { approved?: PlanReply }) {
  return (
    <>
      {approved && (
        <small>
          The reviewed text is fixed. Check it against the original request.
        </small>
      )}
      <label>
        Responsibilities
        <textarea
          name="responsibilities"
          rows={2}
          required
          maxLength={2000}
          defaultValue={approved?.responsibilities}
          readOnly={!!approved}
        />
      </label>
      <label>
        Dependencies
        <textarea
          name="dependencies"
          rows={2}
          required
          maxLength={2000}
          defaultValue={approved?.dependencies}
          readOnly={!!approved}
        />
      </label>
      <label>
        Next step
        <textarea
          name="next_step"
          rows={2}
          required
          maxLength={2000}
          defaultValue={approved?.next_step}
          readOnly={!!approved}
        />
      </label>
    </>
  );
}

function planReply(f: FormData): PlanReply {
  return {
    phase: "plan",
    responsibilities: val(f, "responsibilities"),
    dependencies: val(f, "dependencies"),
    next_step: val(f, "next_step"),
  };
}

function Unit({
  prefix,
  n,
  boundary,
  lead,
  origin,
}: {
  prefix: string;
  n?: number;
  boundary: string;
  lead: string;
  origin?: Task;
}) {
  const { overview } = useDesk();
  const [id, assign] = useState(n == null && origin ? origin.agent_id : "");
  const choices = overview.agents.filter(
    (a) =>
      (n != null || !origin || a.id === origin.agent_id) &&
      a.id !== lead &&
      a.enabled &&
      a.permissions.includes("execute") &&
      a.boundary === boundary,
  );
  const agent = choices.find((a) => a.id === id);
  const root = n == null;
  return (
    <div className="stack plan-unit">
      <h3>{root ? "Integrated delivery" : "Part " + n}</h3>
      {root ? (
        <p>
          All listed parts must be accepted. The final run must include the
          integrated artifact and evidence.
        </p>
      ) : (
        <label>
          Part title
          <input required name={prefix + "title"} maxLength={200} />
        </label>
      )}
      <div className="fields">
        <label>
          Executor
          <select
            name={prefix + "agent_id"}
            required
            value={agent?.id || ""}
            onChange={(e) => assign(e.target.value)}
          >
            <option value="">Select an executor</option>
            {choices.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} · {a.availability}
              </option>
            ))}
          </select>
        </label>
        {!!agent?.models?.length && (
          <label>
            Model
            <select key={agent.id} name={prefix + "model"}>
              {agent.models
                .filter((m) => !root || !origin || m === origin.model)
                .map((m) => (
                  <option key={m}>{m}</option>
                ))}
            </select>
          </label>
        )}
        <label>
          Delivery review
          <select
            name={prefix + "acceptance"}
            defaultValue={
              root
                ? origin?.review_level === "independent"
                  ? "medium"
                  : origin?.review_level && origin.review_level !== "none"
                    ? origin.review_level
                    : "large"
                : "small"
            }
          >
            {(!root ||
              !["medium", "large", "independent"].includes(
                origin?.review_level || "",
              )) && <option value="small">Small · lead</option>}
            {(!root || origin?.review_level !== "large") && (
              <option value="medium">Medium · 1 service and lead</option>
            )}
            <option value="large">Large · 2 services and lead</option>
          </select>
        </label>
      </div>
      <label>
        Instructions
        <textarea rows={2} name={prefix + "prompt"} required maxLength={2000} />
      </label>
      <label>
        Evidence and acceptance criteria
        <textarea
          rows={2}
          required
          defaultValue={root ? origin?.criteria : undefined}
          readOnly={root && !!origin?.criteria}
          name={prefix + "criteria"}
          maxLength={2000}
        />
      </label>
      {!root && n > 1 && (
        <div>
          <b>Wait for</b>
          <div className="actions">
            {Array.from({ length: n - 1 }, (_, i) => (
              <label className="check" key={i}>
                <input
                  type="checkbox"
                  value={"part-" + (i + 1)}
                  name={prefix + "requires"}
                />
                Part {i + 1}
              </label>
            ))}
          </div>
        </div>
      )}
      {root && agent && (
        <DeliveryFormat
          key={agent.id}
          prefix={prefix}
          adapter={agent.adapter}
        />
      )}
      {origin ? (
        <small>Owner approval required before execution</small>
      ) : (
        <label className="check">
          <input type="checkbox" name={prefix + "founder"} />
          Require an owner decision before execution
        </label>
      )}
      {!root && (
        <details className="plan-disclosure">
          <summary>Schedule & estimates</summary>
          <div className="stack">
            <Schedule prefix={prefix} />
          </div>
        </details>
      )}
    </div>
  );
}

function unit(f: FormData, prefix: string) {
  const read = (key: string) => val(f, prefix + key);
  return {
    prompt: read("prompt"),
    agent_id: read("agent_id"),
    model: read("model") || undefined,
    criteria: read("criteria"),
    acceptance: read("acceptance"),
    approval: f.has(prefix + "founder") ? "founder" : "none",
    ...planPayload(f, prefix),
  };
}

export function Propose({ origin }: { origin?: Task }) {
  const { p, overview, refresh, notify, close } = useDesk();
  const [id] = useState(requestId);
  const [n, set] = useState(2);
  const [lead, select] = useState(origin?.lead_id || "");
  const [title, name] = useState(origin?.title || "");
  const target = overview.agents.find((a) => a.id === origin?.agent_id);
  const leads = overview.agents.filter(
    (a) =>
      a.enabled &&
      (!origin ||
        (a.id !== origin.agent_id &&
          a.boundary === target?.boundary &&
          (!origin.lead_id || origin.lead_id === a.id))) &&
      a.role === "coordinator" &&
      a.permissions.includes("read") &&
      a.permissions.includes("approve"),
  );
  const boundary = leads.find((a) => a.id === lead)?.boundary;
  return (
    <Form
      label="Request plan review"
      disabled={!leads.length}
      submit={async (f) => {
        const { goal, scope, distinct_tasks, overlap_note } = planRequest(
          f,
          "integration.",
        );
        const parts = Array.from({ length: n }, (_, i) => {
          const ref = "part-" + (i + 1);
          const prefix = ref + ".";
          return {
            ref,
            title: val(f, prefix + "title"),
            requires: list(f, prefix + "requires"),
            ...unit(f, prefix),
          };
        });
        await api(
          p + (origin ? "/tasks/" + origin.id : "") + "/plans",
          "POST",
          {
            reply: origin ? planReply(f) : undefined,
            request_id: id,
            title,
            goal,
            scope,
            distinct_tasks,
            overlap_note,
            lead_id: lead,
            parts,
            integration: {
              ...unit(f, "integration."),
              text_artifact: f.has("integration.text_artifact") || undefined,
            },
          },
        );
        refresh();
        close();
        notify("Plan submitted for review. No tasks launched.");
      }}
    >
      <p>
        Plan the work before creating tasks. A separate coordinator reviews all
        parts and the integration criteria. You can launch the approved version
        later.
      </p>
      {origin && (
        <div className="notice stack">
          <b>Original request · {short(origin.id)}</b>
          <p className="prose">{origin.prompt}</p>
          <small>
            Keep {target?.name} for the final result. Launch replaces the
            unstarted instructions with the reviewed brief, keeps the original
            event and session, and requires fresh owner decisions for all steps.
          </small>
        </div>
      )}
      <label>
        Plan title
        <input
          name="title"
          value={title}
          onChange={(e) => name(e.target.value)}
          maxLength={200}
          required
        />
      </label>
      <label>
        Plan reviewer and delivery lead
        <select
          required
          name="lead_id"
          value={lead}
          onChange={(e) => select(e.target.value)}
        >
          <option value="">
            {leads.length
              ? "Select a coordinator"
              : "Register a coordinator with read and approve access"}
          </option>
          {leads.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} · {a.boundary}
            </option>
          ))}
        </select>
      </label>
      {boundary && (
        <>
          <Planning
            title={title}
            prefix="integration."
            agent={origin?.agent_id}
            session={origin?.session_id}
            boundary={boundary}
            requiredGoal
          />
          {Array.from({ length: n }, (_, i) => (
            <Unit
              key={i}
              n={i + 1}
              origin={origin}
              prefix={"part-" + (i + 1) + "."}
              boundary={boundary}
              lead={lead}
            />
          ))}
          <div className="actions">
            {n < 20 && (
              <button type="button" onClick={() => set(n + 1)}>
                <Plus />
                Add part
              </button>
            )}
            {n > 2 && (
              <button type="button" onClick={() => set(n - 1)}>
                Remove last part
              </button>
            )}
          </div>
          <Unit
            prefix="integration."
            boundary={boundary}
            lead={lead}
            origin={origin}
          />
          {origin && (
            <div className="stack plan-unit">
              <h3>Reply on the original thread</h3>
              <p>
                Summarize the plan for the requester. Launch prepares this exact
                text for separate approval. All steps wait for readback.
              </p>
              <ReplyFields />
            </div>
          )}
        </>
      )}
    </Form>
  );
}

function Preview({ plan, action }: { plan: Proposed; action: string }) {
  const { p, notify, refresh, close, overview } = useDesk();
  const { data, error } = useResource<Review>(p + "/plans/" + plan.id);
  const [key] = useState(requestId);
  if (!data) return <Wait error={error} />;
  const { spec, inputs, rebuild } = data.material;
  const parts = [
    ...spec.parts,
    { ...spec.integration, ref: "integration", title: "Integrated delivery" },
  ];
  const launching = action === "launch",
    rework = action === "rebuild";
  const card = (
    <div className="stack">
      <h3>{plan.title}</h3>
      <div>
        <p>
          <b>Goal</b> · {spec.goal}
        </p>
        <p>
          <b>Scope</b> · {spec.scope}
        </p>
      </div>
      <small className="wrap">Revision {data.revision}</small>
      {data.material.thread && (
        <div className="stack notice">
          <b>Original thread · {short(data.material.thread.first_task)}</b>
          <p>
            Responsibilities · {data.material.thread.reply.responsibilities}
          </p>
          <p>Dependencies · {data.material.thread.reply.dependencies}</p>
          <p>Next step · {data.material.thread.reply.next_step}</p>
        </div>
      )}
      {rebuild && (
        <p className="notice warn">
          Recheck {rebuild.replace.join(", ")} · {rebuild.note}. Each
          replacement requires founder approval.
        </p>
      )}
      {parts.map((s) => (
        <div className="desk-changes" key={s.ref}>
          <div className="between">
            <b>{s.title}</b>
            <small>{s.ref}</small>
          </div>
          <p>
            {nameOf(overview.agents, s.agent_id)} · {titleCase(s.acceptance)}{" "}
            review
          </p>
          {s.ref === "integration" && (
            <p>
              <b>Artifact</b> ·{" "}
              {s.text_artifact
                ? "Final text with SHA-256"
                : "External build or file reference"}
            </p>
          )}
          <p>{s.prompt}</p>
          <p>
            <b>Acceptance</b> · {s.criteria}
          </p>
          <small>
            Requires {inputs[s.ref!].join(", ") || "no prior parts"}
          </small>
        </div>
      ))}
      <details>
        <summary>Full reviewed data</summary>
        <Json value={data.material} />
      </details>
    </div>
  );
  if (action === "inspect") return card;
  return (
    <Form
      label={
        launching
          ? "Launch approved plan"
          : rework
            ? "Request fresh review"
            : "Withdraw plan"
      }
      danger={action === "withdraw"}
      submit={async (f) => {
        await api(p + "/plans/" + action, "POST", {
          plan_id: data.id,
          revision: action === "withdraw" ? undefined : data.revision,
          note: val(f, "note") || undefined,
          ...(rework
            ? {
                ref: val(f, "ref"),
                request_id: key,
                reply: data.thread_task ? planReply(f) : undefined,
              }
            : {}),
        });
        close();
        refresh();
        notify(
          launching
            ? "Plan launched"
            : rework
              ? "Replacement plan awaiting review"
              : "Plan withdrawn",
        );
      }}
    >
      {card}
      {launching ? (
        <label className="check">
          <input type="checkbox" required />
          {data.thread_task
            ? "Launch this version. Wait for approval of each step and verified readback of the plan reply."
            : "Launch this version. Eligible tasks without additional gates may start immediately."}
        </label>
      ) : (
        <>
          {rework && (
            <>
              <p>
                Replace the affected part, every dependent part and the
                integrated delivery. Unrelated accepted tasks remain in place.
              </p>
              <label>
                Affected part
                <select required name="ref">
                  <option value="">Choose a part</option>
                  {parts.map((s) => (
                    <option key={s.ref} value={s.ref}>
                      {s.title}
                    </option>
                  ))}
                </select>
              </label>
              {data.thread_task && (
                <div className="stack plan-unit">
                  <h3>Revised plan reply</h3>
                  <p>
                    Explain the change on the same thread. The first confirmed
                    understanding stays in place.
                  </p>
                  <ReplyFields />
                </div>
              )}
            </>
          )}
          <label>
            Reason and evidence
            <textarea name="note" required maxLength={2000} />
          </label>
        </>
      )}
    </Form>
  );
}

export function Plans() {
  const { me, p, show, dispatch, manage, overview } = useDesk();
  const [history, page] = useState<number[]>([0]);
  const { data, error } = useResource<Page>(
    p + "/plans?limit=15&before=" + history[history.length - 1],
  );
  return (
    <Panel
      title="Work plans"
      aside={
        dispatch && (
          <button
            className="primary"
            onClick={() => show("New work plan", <Propose />, true)}
          >
            <Plus />
            New plan
          </button>
        )
      }
    >
      <div className="desk-caption">
        <small>
          Review dependencies and evidence before launching parallel work. Each
          plan includes a separate integrated delivery.
        </small>
      </div>
      {!data ? (
        <Wait error={error} />
      ) : !data.items.length ? (
        <Empty
          title="No plans yet"
          body="Start with two or more parts and an integration check."
        />
      ) : (
        data.items.map((r) => {
          const mine =
            me.id === r.requester && dispatch && (!r.thread_task || manage);
          const root = r.steps.find((s) => s.ref === "integration");
          const next = (action: string, label: string) =>
            show(label, <Preview action={action} plan={r} />, true);
          return (
            <article key={r.id} className="sub-item stack desk-row">
              <div className="between">
                <h3>{r.title}</h3>
                <Badge
                  value={r.successor ? "superseded" : root?.status || r.status}
                />
              </div>
              <small>
                {r.previous ? "Rebuild · " : ""}
                {short(r.id)} · {fullTime(r.created_at)} · Lead{" "}
                {nameOf(overview.agents, r.lead_id)} · {short(r.revision)}
              </small>
              {r.thread_task && (
                <a href={"#/tasks/" + (root?.id || r.thread_task)}>
                  Original thread · {short(root?.id || r.thread_task)}
                </a>
              )}
              {!!r.steps.length && (
                <div className="desk-changes">
                  {r.steps.map((s) => (
                    <div key={s.id} className="between">
                      <div>
                        <a href={"#/tasks/" + s.id}>
                          {s.ref === "integration" ? (
                            <>
                              <Layers3 size={14} /> Integrated delivery
                            </>
                          ) : (
                            s.title
                          )}
                        </a>
                        <small>
                          {" "}
                          · {nameOf(overview.agents, s.agent_id)}
                          {s.retained ? " · Reused" : ""}
                        </small>
                      </div>
                      <Badge value={s.status} />
                    </div>
                  ))}
                </div>
              )}
              <div className="actions desk-controls">
                <button onClick={() => next("inspect", "Review details")}>
                  Inspect plan
                </button>
                {mine && r.status === "approved" && (
                  <button
                    className="primary"
                    onClick={() => next("launch", "Launch this plan")}
                  >
                    Launch
                  </button>
                )}
                {(mine || manage) &&
                  ["pending", "approved"].includes(r.status) && (
                    <button
                      onClick={() => next("withdraw", "Withdraw this plan")}
                    >
                      Withdraw
                    </button>
                  )}
                {mine &&
                  !r.successor &&
                  root &&
                  ["failed", "changes_requested"].includes(root.status) && (
                    <button
                      onClick={() => next("rebuild", "Recheck affected work")}
                    >
                      Rebuild
                    </button>
                  )}
              </div>
            </article>
          );
        })
      )}
      {(history.length > 1 || data?.before) && (
        <div className="padded between">
          <button
            disabled={history.length < 2}
            onClick={() => page(history.slice(0, -1))}
          >
            <ChevronLeft />
            Previous
          </button>
          <button
            disabled={!data?.before}
            onClick={() => data?.before && page([...history, data.before])}
          >
            Next
            <ChevronRight />
          </button>
        </div>
      )}
    </Panel>
  );
}
