import {
  api,
  Badge,
  Form,
  fullTime,
  Panel,
  short,
  titleCase,
  useDesk,
  useResource,
  Wait,
} from "./ui";
import { ActionData } from "./Connections";
import { Propose, ReplyFields, type PlanReply } from "./Plans";
import type { Task } from "./types";

const names: Record<string, string> = {
  understanding: "Confirm understanding",
  plan: "Explain the plan",
  delivery: "Return the result",
};
type Stage = {
  id?: string;
  status: string;
  operation?: string;
  phase: string;
  check?: string;
  checked_at?: number;
};
type Tracker = {
  active: boolean;
  stopped: boolean;
  ready: boolean;
  steps: Stage[];
  next_phase?: string;
  can_plan?: boolean;
  plan_id?: string;
  proposal?: { id: string; status: string };
  reviewed_reply?: PlanReply;
};

function Prepare({
  task,
  phase,
  approved,
}: {
  task: Task;
  phase: string;
  approved?: PlanReply;
}) {
  const { p, close, refresh, notify } = useDesk();
  return (
    <Form
      label="Request reply approval"
      submit={async (form) => {
        const fields = Object.fromEntries(form.entries());
        await api(p + "/tasks/" + task.id + "/thread", "POST", {
          ...fields,
          phase,
          ...(phase === "delivery"
            ? { run_id: task.current_run, revision: task.revision }
            : {}),
        });
        close();
        refresh();
        notify("Reply is awaiting owner approval");
      }}
    >
      <h3>{task.title}</h3>
      <p className="notice">
        Each message requires a separate owner decision and a readback on the
        original source. Starting this sequence holds new execution until both
        early replies match.
      </p>
      {phase === "understanding" ? (
        <label>
          What did the requester ask for?
          <textarea name="understanding" rows={4} maxLength={2000} required />
        </label>
      ) : phase === "plan" ? (
        <ReplyFields approved={approved} />
      ) : (
        <>
          <small>
            Run {short(task.current_run)} ·{" "}
            {task.revision
              ? "Accepted revision " + short(task.revision)
              : "No delivery gate requested"}
          </small>
          <p className="prose">{task.result?.text}</p>
          <label>
            Review findings
            <textarea name="review" rows={2} required maxLength={2000} />
          </label>
          <label>
            Remaining questions or limitations
            <textarea name="remaining" rows={2} required maxLength={2000} />
          </label>
        </>
      )}
    </Form>
  );
}
export function ProgressThread({ task }: { task: Task }) {
  const { p, show, manage } = useDesk();
  const { data, error } = useResource<Tracker>(
    p + "/tasks/" + task.id + "/thread",
  );
  if (!data) return <Wait error={error} />;
  if (!data.active && (!manage || !data.next_phase)) return null;
  return (
    <Panel
      title="Original thread"
      aside={
        data.active ? (
          <Badge
            value={
              data.stopped
                ? "stopped"
                : data.ready
                  ? "plan_confirmed"
                  : "on_hold"
            }
          />
        ) : undefined
      }
    >
      <div className="padded stack">
        {!data.active ? (
          <p>
            For a complex request, coordinate three replies here. Choosing the
            first phase replaces any unsent generic acknowledgment and holds
            execution until two readbacks match.
          </p>
        ) : (
          <>
            <p>
              Check each operation on its original thread before preparing the
              next reply.
            </p>
            {data.steps.map((r, i) => (
              <div className="desk-changes" key={r.phase}>
                <div className="between">
                  <b>
                    {i + 1} · {names[r.phase]}
                  </b>
                  <Badge value={r.status} />
                </div>
                {r.check && (
                  <small>
                    Readback · {titleCase(r.check)} · {fullTime(r.checked_at)}
                  </small>
                )}
                {manage && r.id && (
                  <div className="actions">
                    <button
                      onClick={() =>
                        show("Reply evidence", <ActionData id={r.id!} />, true)
                      }
                    >
                      View reply
                    </button>
                    {r.status === "awaiting_approval" && (
                      <a href="#/approvals">Review approval</a>
                    )}
                  </div>
                )}
              </div>
            ))}
          </>
        )}
        {manage && data.can_plan && (
          <div className="notice stack">
            <b>Does this need more than one task?</b>
            <p>
              Use this request for the integrated result. A separate coordinator
              reviews the steps and the exact plan reply before you launch.
            </p>
            <div className="actions">
              <button
                className="primary"
                onClick={() =>
                  show("Plan this request", <Propose origin={task} />, true)
                }
              >
                Plan this request
              </button>
            </div>
          </div>
        )}
        {(data.proposal || data.plan_id) && (
          <div className="notice stack">
            <b>
              {data.proposal
                ? "Plan " + titleCase(data.proposal.status)
                : "Linked plan"}
            </b>
            <a href="#/desk?tab=Plans">
              View work plans · {short(data.proposal?.id || data.plan_id)}
            </a>
          </div>
        )}
        {manage && data.next_phase && (
          <div>
            <button
              onClick={() =>
                show(
                  names[data.next_phase!],
                  <Prepare
                    task={task}
                    phase={data.next_phase!}
                    approved={data.reviewed_reply}
                  />,
                  true,
                )
              }
            >
              {names[data.next_phase]}
            </button>
          </div>
        )}
      </div>
    </Panel>
  );
}
