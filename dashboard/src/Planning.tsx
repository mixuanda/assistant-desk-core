import { useEffect, useState } from "react";
import {
  api,
  val,
  list,
  fullTime,
  useDesk,
  useResource,
  Form,
  message,
  Wait,
  Empty,
  Panel,
  nameOf,
  ErrorLine,
  Badge,
} from "./ui";
import type { Task, Slot, Budget } from "./types";

export const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
function local(seconds?: number) {
  if (!seconds) return "";
  const d = new Date(seconds * 1000);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 19);
}
export function timestamp(value: string) {
  if (!value) return undefined;
  const utc = Date.parse(value);
  if (!Number.isFinite(utc)) throw Error("Choose a valid date and time.");
  return Math.floor(utc / 1000);
}
function number(text: string) {
  return text ? Number(text) : undefined;
}
export function planPayload(f: FormData, prefix = "") {
  const read = (key: string) => val(f, prefix + key);
  const estimate = {
    input_tokens: number(read("input_tokens")),
    output_tokens: number(read("output_tokens")),
    cost_usd: number(read("cost_usd")),
  };
  return {
    due_at: timestamp(read("due_at")),
    eta_at: timestamp(read("eta_at")),
    estimate: Object.values(estimate).some((v) => v != null)
      ? estimate
      : undefined,
  };
}

export function forecast(u?: Budget) {
  const pieces = [
    u?.input_tokens != null ? u.input_tokens.toLocaleString() + " input" : null,
    u?.output_tokens != null
      ? u.output_tokens.toLocaleString() + " output"
      : null,
    u?.cost_usd != null
      ? "$" + u.cost_usd.toLocaleString(undefined, { maximumFractionDigits: 6 })
      : null,
  ];
  return pieces.filter(Boolean).join(" · ") || "Unknown";
}
export function Schedule({
  prefix = "",
  task: t,
}: {
  prefix?: string;
  task?: Task;
}) {
  return (
    <>
      <div className="fields">
        <label>
          Business deadline
          <input
            type="datetime-local"
            step="1"
            name={prefix + "due_at"}
            defaultValue={local(t?.due_at)}
          />
        </label>
        <label>
          Expected delivery
          <input
            type="datetime-local"
            step="1"
            name={prefix + "eta_at"}
            defaultValue={local(t?.eta_at)}
          />
        </label>
      </div>
      <small>
        Times in {zone}. Changing a plan leaves the execution timeout unchanged.
      </small>
      <div className="fields">
        <label>
          Estimated input tokens
          <input
            name={prefix + "input_tokens"}
            type="number"
            min="0"
            defaultValue={t?.estimate?.input_tokens}
            placeholder="Unknown"
          />
        </label>
        <label>
          Estimated output tokens
          <input
            name={prefix + "output_tokens"}
            type="number"
            min="0"
            defaultValue={t?.estimate?.output_tokens}
            placeholder="Unknown"
          />
        </label>
        <label>
          Estimated cost in USD
          <input
            name={prefix + "cost_usd"}
            type="number"
            min="0"
            step="any"
            defaultValue={t?.estimate?.cost_usd}
            placeholder="Unknown"
          />
        </label>
      </div>
    </>
  );
}

export function ChangePlan({ task }: { task: Task }) {
  const { p, close, refresh, notify } = useDesk();
  return (
    <Form
      label="Save plan"
      submit={async (f) => {
        await api(p + "/tasks/" + task.id + "/plan", "PUT", {
          ...Object.fromEntries(
            Object.entries(planPayload(f)).map(([k, v]) => [k, v ?? null]),
          ),
          plan_version: task.plan_version,
          note: val(f, "note"),
        });
        close();
        refresh();
        notify("Plan updated");
      }}
    >
      <h3>{task.title}</h3>
      <Schedule task={task} />
      <label>
        Why is the plan changing?
        <textarea name="note" rows={2} maxLength={2000} required />
      </label>
    </Form>
  );
}
export function planRequest(f: FormData, prefix: string) {
  return {
    ...planPayload(f, prefix),
    goal: val(f, prefix + "goal") || undefined,
    scope: val(f, prefix + "scope") || undefined,
    distinct_tasks: list(f, prefix + "distinct"),
    overlap_note: val(f, prefix + "overlap_note") || undefined,
  };
}

export function Planning({
  requiredGoal = false,
  title,
  prefix,
  boundary,
  agent,
  session,
}: {
  requiredGoal?: boolean;
  title: string;
  prefix: string;
  boundary?: string;
  agent?: string;
  session?: string;
}) {
  const { p } = useDesk();
  const [goal, change] = useState("");
  const [candidates, found] = useState<Task[]>([]);
  const [error, fail] = useState("");
  const { data } = useResource<Slot[]>(agent ? p + "/desk/capacity" : null);
  const slot = data?.find((q) => q.id === agent);
  useEffect(() => {
    let live = true;
    found([]);
    fail("");
    if (!goal.trim()) return;
    const timer = setTimeout(
      () =>
        api<Task[]>(p + "/desk/matches", "POST", {
          goal: goal.trim(),
          title: title.trim() || undefined,
          session_id: session,
          boundary,
        })
          .then((rows) => {
            if (live) {
              if (rows.length > 50)
                fail(
                  "Narrow the goal and title before comparing more than 50 tasks.",
                );
              else found(rows);
            }
          })
          .catch((e) => {
            if (live) fail(message(e));
          }),
      300,
    );
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [goal, p, boundary, session, title]);
  return (
    <>
      {slot && (
        <small className="plan-info">
          {slot.available} of {slot.capacity}{" "}
          {slot.capacity === 1 ? "slot" : "slots"} available · {slot.queued}{" "}
          queued · Allowance {remaining(slot)} · Reported {forecast(slot.usage)}
        </small>
      )}
      <details className="plan-disclosure" open={requiredGoal || undefined}>
        <summary>
          {requiredGoal
            ? "Goal, scope & integration schedule"
            : "Goal, schedule & estimates"}
        </summary>
        <div className="stack">
          <label>
            Goal
            <input
              required={requiredGoal}
              name={prefix + "goal"}
              value={goal}
              onChange={(e) => change(e.target.value)}
              maxLength={2000}
              placeholder="What should change for the user?"
            />
          </label>
          <label>
            Scope
            <input
              required={requiredGoal}
              name={prefix + "scope"}
              maxLength={2000}
              placeholder="Which work and objects are included?"
            />
          </label>
          <ErrorLine text={error} />
          {!!candidates.length && (
            <div className="notice stack">
              <b>Compare matching goals and titles</b>
              <small>
                Open a task to reuse it. To start different work, confirm each
                match and explain the difference.
              </small>
              {candidates.map((t) => (
                <div key={t.id}>
                  <a href={"#/tasks/" + t.id} target="_blank" rel="noreferrer">
                    {t.title} · {t.goal || "No goal recorded"} ·{" "}
                    {t.scope || "No scope recorded"}
                  </a>
                  <label className="check">
                    <input
                      name={prefix + "distinct"}
                      type="checkbox"
                      required
                      value={t.id}
                    />
                    Different work
                  </label>
                </div>
              ))}
              <label>
                Why a separate task?
                <input
                  name={prefix + "overlap_note"}
                  required
                  maxLength={2000}
                />
              </label>
            </div>
          )}
          <Schedule prefix={prefix} />
        </div>
      </details>
    </>
  );
}
export function remaining(slot: Slot) {
  const q = slot.quota;
  if (!q || q.expired || q.remaining == null) return "unknown";
  return q.remaining.toLocaleString() + " " + q.unit;
}
function QuotaForm({ s }: { s: Slot }) {
  const { overview, p, refresh, close, notify } = useDesk();
  return (
    <Form
      label="Save observation"
      submit={async (f) => {
        await api(p + "/agents/" + s.id + "/quota", "POST", {
          observed_at: timestamp(val(f, "observed")),
          expires_at: timestamp(val(f, "expires")),
          consumed: number(val(f, "used")),
          remaining: number(val(f, "remaining")),
          unit: val(f, "unit"),
          reference: val(f, "reference"),
        });
        close();
        refresh();
        notify("Allowance evidence saved");
      }}
    >
      <h3>{nameOf(overview.agents, s.id)}</h3>
      <p>
        Copy only values you can verify at the provider. Leave unknown fields
        blank.
      </p>
      <label>
        Unit
        <select name="unit">
          {["tokens", "requests", "credits", "usd"].map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
      </label>
      <div className="fields">
        <label>
          Used
          <input
            type="number"
            name="used"
            step="any"
            min="0"
            placeholder="Unknown"
          />
        </label>
        <label>
          Remaining
          <input
            type="number"
            name="remaining"
            step="any"
            min="0"
            placeholder="Unknown"
          />
        </label>
        <label>
          Observed at
          <input
            type="datetime-local"
            step="1"
            name="observed"
            defaultValue={local(Date.now() / 1000)}
            required
          />
        </label>
        <label>
          Valid until
          <input type="datetime-local" step="1" name="expires" required />
        </label>
      </div>
      <label>
        Source of measurement
        <input
          name="reference"
          required
          maxLength={2000}
          placeholder="Billing report or usage reference, no credentials"
        />
      </label>
    </Form>
  );
}
export function Capacity() {
  const { p, manage, overview, show } = useDesk();
  const { data, error } = useResource<Slot[]>(p + "/desk/capacity");
  if (!data) return <Wait error={error} />;
  return (
    <Panel title="Execution capacity">
      <div className="padded">
        <small>
          Shared worker limits apply across executors. Activity and access
          checks do not reserve a slot. Allowances are operator observations.
        </small>
      </div>
      {data.length ? (
        data.map((s) => (
          <div key={s.id} className="sub-item stack">
            <div className="between">
              <h3>{nameOf(overview.agents, s.id)}</h3>
              <Badge value={s.availability} />
            </div>
            <div className="desk-grid">
              <div>
                <small>
                  {s.worker_id
                    ? nameOf(overview.workers, s.worker_id)
                    : "External client"}
                </small>
                <b>
                  {s.available} / {s.capacity} available
                </b>
              </div>
              <div>
                <small>Workload</small>
                <b>
                  {s.active} active · {s.queued} queued
                </b>
              </div>
              <div>
                <small>Remaining allowance</small>
                <b>{remaining(s)}</b>
              </div>
              <div>
                <small>
                  Reported across {s.usage?.reported || 0} of{" "}
                  {s.usage?.runs || 0} {s.usage?.runs === 1 ? "run" : "runs"}
                </small>
                <b>{forecast(s.usage)}</b>
              </div>
            </div>
            {s.quota && (
              <p className="notice">
                {s.quota.expired ? "Expired observation" : "Owner observation"}{" "}
                · {s.quota.reference} · {fullTime(s.quota.observed_at)} –{" "}
                {fullTime(s.quota.expires_at)} · Used{" "}
                {s.quota.consumed ?? "unknown"} · Remaining{" "}
                {s.quota.remaining ?? "unknown"} {s.quota.unit}
              </p>
            )}
            {manage && (
              <div>
                <button
                  onClick={() => show("Record allowance", <QuotaForm s={s} />)}
                >
                  Record allowance
                </button>
              </div>
            )}
          </div>
        ))
      ) : (
        <Empty title="No execution agents" />
      )}
    </Panel>
  );
}
