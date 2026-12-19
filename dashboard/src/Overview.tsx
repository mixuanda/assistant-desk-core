import { useState } from "react";
import {
  Activity,
  ArrowRight,
  Bot,
  Check,
  ChevronRight,
  CircleAlert,
  ClipboardCheck,
  Layers3,
  ListChecks,
  Network,
  RadioTower,
  Server,
  Workflow,
} from "lucide-react";
import {
  age,
  api,
  Avatar,
  Badge,
  CopyText,
  Empty,
  ErrorLine,
  Form,
  fullTime,
  go,
  Heading,
  LinkRow,
  message,
  nameOf,
  Panel,
  See,
  short,
  useDesk,
  val,
} from "./ui";
import { AgentForm, WorkerForm, WorkerList } from "./Registry";
import { AddTask, TaskForm, TaskTable } from "./Tasks";
import { ConnectionForm } from "./Connections";
import type { Agent, AuditEvent, Task } from "./types";

const executable = (a: Agent) => a.enabled && a.permissions.includes("execute");

export function Timeline({ events }: { events: AuditEvent[] }) {
  const { overview, me } = useDesk();
  return (
    <div className="activity">
      {events.map((e) => {
        const name =
          e.source === me.id
            ? me.name
            : e.source === "system"
              ? "ADC Core"
              : nameOf([...overview.workers, ...overview.agents], e.source);
        const title = overview.recent.find((t) => t.id === e.task_id)?.title;
        return (
          <div key={e.id}>
            <Avatar name={name} small />
            <div>
              <b>{name}</b>{" "}
              <span>{e.type.replaceAll(".", " ").replaceAll("_", " ")}</span>
              {e.task_id && (
                <a href={"#/tasks/" + e.task_id}>
                  {" "}
                  {title || short(e.task_id)}
                </a>
              )}
            </div>
            <small title={fullTime(e.at)}>{age(e.at)}</small>
          </div>
        );
      })}
    </div>
  );
}
function ActivityChart() {
  const { overview } = useDesk();
  const days = Array.from({ length: 14 }, (_, i) => {
    const time = new Date((overview.as_of - 86400 * (13 - i)) * 1000);
    const day = time.toISOString().slice(0, 10);
    return {
      date: time.toLocaleDateString("en", {
        month: "short",
        day: "numeric",
        timeZone: "UTC",
      }),
      day,
      ...(overview.by_day.find((d) => d.day === day) || {
        created: 0,
        succeeded: 0,
      }),
    };
  });
  const max = Math.max(1, ...days.map((d) => d.created));
  return (
    <div className="chart">
      <div className="chart-legend">
        <i />
        Created
        <i />
        Succeeded
      </div>
      <div
        className="bars"
        role="img"
        aria-label={
          "Task counts by creation date, UTC. " +
          days
            .map(
              (d) =>
                d.date +
                " " +
                d.created +
                " created and " +
                d.succeeded +
                " successful.",
            )
            .join(" ")
        }
      >
        {days.map((d) => (
          <div
            key={d.day}
            title={
              d.date +
              " · " +
              d.created +
              " created, " +
              d.succeeded +
              " succeeded"
            }
          >
            <span style={{ height: (d.created / max) * 100 + "%" }} />
            <span style={{ height: (d.succeeded / max) * 100 + "%" }} />
          </div>
        ))}
      </div>
      <div className="between">
        <small>{days[0].date}</small>
        <small>Today · UTC</small>
      </div>
    </div>
  );
}

function OverviewMetrics() {
  const { overview: o } = useDesk(),
    s = o.tasks;
  const total = Object.values(s).reduce((sum, n) => sum + n, 0),
    running = s.running || 0,
    online = o.workers.filter((w) => w.availability === "online").length;
  const metrics = [
    {
      name: "Total tasks",
      value: total,
      icon: Layers3,
      sub: (s.succeeded || 0) + " completed",
      to: "tasks",
    },
    {
      name: "Running",
      value: running,
      icon: Activity,
      sub: (s.queued || 0) + " queued",
      to: "tasks?status=running",
    },
    {
      name: "Workers online",
      value: online,
      icon: Server,
      sub: o.workers.length + " registered",
      to: "workers",
    },
    {
      name: "Pending approval",
      value: o.counts.approvals,
      icon: ClipboardCheck,
      sub:
        o.counts.founder +
        (o.counts.founder === 1 ? " owner decision" : " owner decisions"),
      to: "approvals",
    },
  ];
  return (
    <div className="metrics">
      {metrics.map(({ name, value, icon: Icon, sub, to }, i) => (
        <a className={"metric metric" + i} key={name} href={"#/" + to}>
          <div className="between">
            {name}
            <span className="glyph">
              <Icon />
            </span>
          </div>
          <strong>{value}</strong>
          <small>{sub}</small>
        </a>
      ))}
    </div>
  );
}
function SetupBanner() {
  const { overview: o, show } = useDesk();
  const hasExecutor = o.agents.some(executable);
  const hasWorker = o.workers.some((w) => w.enabled);
  const next =
    !hasWorker && !hasExecutor
      ? {
          label: "Add a worker",
          action: () => show("Add a worker", <WorkerForm managed />),
        }
      : !hasExecutor
        ? {
            label: "Register an agent",
            action: () => show("Register agent", <AgentForm local />, true),
          }
        : {
            label: "Dispatch a task",
            action: () => show("New task", <TaskForm />, true),
          };
  return (
    <div className="setup-banner">
      <div>
        <div className="kicker">Getting started</div>
        <h2>Run your first task</h2>
        <p>
          Start with a managed worker and a local text analyst, or connect an
          existing agent.
        </p>
        <div className="actions">
          <button className="primary" onClick={next.action}>
            {next.label}
            <ArrowRight />
          </button>
          <a href="#/guide">Open setup guide</a>
        </div>
      </div>
      <div className="steps-art" aria-hidden>
        {[Server, Bot, ListChecks].map((Icon, i) => (
          <div
            key={i}
            className={
              [hasWorker || hasExecutor, hasExecutor, o.checks.completed][i]
                ? "ready"
                : ""
            }
          >
            <Icon />
            <b>
              {
                [
                  hasExecutor && !hasWorker ? "Client" : "Worker",
                  "Executor",
                  "Task",
                ][i]
              }
            </b>
            {i < 2 && <ChevronRight />}
          </div>
        ))}
      </div>
    </div>
  );
}
export function OverviewPage() {
  const { overview: o, manage, project } = useDesk(),
    s = o.tasks,
    c = o.counts;
  const issues =
    (s.failed || 0) +
    (s.interrupted || 0) +
    (s.timed_out || 0) +
    (s.changes_requested || 0) +
    (s.blocked || 0);
  const connections =
    c.delivery_errors +
    c.subscriptions_expired +
    c.connections +
    c.action_errors;
  return (
    <>
      <Heading
        title="Overview"
        detail={
          "Last updated " +
          fullTime(o.as_of) +
          " · " +
          (project.pilots_only
            ? "Pilot sandbox"
            : project.automation
              ? "Automation on"
              : "Manual dispatch")
        }
      >
        <AddTask />
      </Heading>
      <div className="stack page-stack">
        {project.pilots_only ? (
          <div className="notice">
            <span>
              Only the designated coordinator can start reserved work or
              continue a pilot session.{" "}
              {manage && (
                <a href="#/enterprise">Open enterprise access and handoffs</a>
              )}
            </span>
          </div>
        ) : (
          manage && !o.checks.completed && <SetupBanner />
        )}
        <OverviewMetrics />
        <div className="two-col">
          <div className="stack page-stack">
            <Panel title="Recent tasks" aside={<See to="tasks" />}>
              <TaskTable brief tasks={o.recent} />
            </Panel>
            <Panel
              title="Recent activity"
              aside={<See to="logs" label="Audit trail" />}
            >
              <Timeline events={o.activity.slice(0, 7)} />
            </Panel>
          </div>
          <div className="stack page-stack">
            <Panel
              title="Needs attention"
              aside={<CircleAlert size={18} className="muted" />}
            >
              {issues + connections + c.approvals + c.incoming > 0 ? (
                <div>
                  {!!c.approvals && (
                    <LinkRow
                      title={
                        c.approvals +
                        (c.approvals === 1
                          ? " pending approval"
                          : " pending approvals")
                      }
                      detail={
                        c.founder +
                        (c.founder === 1
                          ? " requires an owner"
                          : " require an owner")
                      }
                      action={() => go("approvals")}
                    />
                  )}
                  {!!issues && (
                    <LinkRow
                      title={
                        issues +
                        (issues === 1
                          ? " blocked or unsuccessful task"
                          : " blocked or unsuccessful tasks")
                      }
                      action={() => go("approvals?tab=Blockers")}
                    />
                  )}
                  {!!connections && (
                    <LinkRow
                      title={
                        connections +
                        (connections === 1
                          ? " connection or delivery alert"
                          : " connection or delivery alerts")
                      }
                      action={() => go("connections")}
                    />
                  )}
                  {!!c.incoming && manage && (
                    <LinkRow
                      title={
                        c.incoming +
                        (c.incoming === 1
                          ? " incoming event"
                          : " incoming events")
                      }
                      action={() => go("connections?tab=Inbox")}
                    />
                  )}
                </div>
              ) : (
                <div className="quiet">
                  <span>
                    <Check size={16} />
                  </span>
                  No open approvals or alerts
                </div>
              )}
            </Panel>
            <Panel title="Workers" aside={<See to="workers" />}>
              <WorkerList brief />
            </Panel>
            {!!o.recent.length && (
              <Panel title="Task activity" aside={<small>14 days</small>}>
                <ActivityChart />
              </Panel>
            )}
          </div>
        </div>
      </div>
    </>
  );
}

function Probe() {
  const { p, overview, refresh, close, notify } = useDesk();
  const agents = overview.agents.filter(
    (a) =>
      a.enabled &&
      ((a.adapter === "text" && executable(a)) ||
        (a.permissions.includes("inbox") && a.adapter === "external")),
  );
  const [result, setResult] = useState(""),
    [agent, set] = useState(agents[0]?.id);
  if (!agents.length)
    return (
      <Empty
        title="Use a manual dispatch"
        body="For a local model, hosted API or CLI, dispatch a task below and review the actual result."
      />
    );
  const local = agents.find((a) => a.id === agent)?.adapter === "text";
  if (result)
    return (
      <div className="stack">
        <p>
          Open the external client’s inbox and acknowledge the probe ID. A
          transport response alone will not complete the check.
        </p>
        <CopyText text={result} />
        <button onClick={close}>Done</button>
      </div>
    );
  return (
    <Form
      label="Run check"
      submit={async (f) => {
        const id = val(f, "agent");
        if (local) {
          const job = await api<Task>(
            p + "/tasks",
            "POST",
            {
              title: "Round-trip check",
              agent_id: id,
              prompt:
                "Analyze this short sample. Count repeated words and record the session.",
            },
            crypto.randomUUID(),
          );
          close();
          notify("Check dispatched");
          go("tasks/" + job.id);
        } else {
          const e = await api<{ id: string }>(
            p + "/agents/" + id + "/ping",
            "POST",
          );
          setResult(e.id);
        }
        refresh();
      }}
    >
      <label>
        Agent
        <select
          name="agent"
          value={agent}
          onChange={(e) => set(e.target.value)}
        >
          {agents.map((a) => (
            <option value={a.id} key={a.id}>
              {a.name}
            </option>
          ))}
        </select>
      </label>
      <div className="notice">
        {local
          ? "Dispatch a short text analysis and verify the execution receipt and result."
          : "Send a signed-inbox probe. Acknowledge it using the bound MCP or REST identity."}
      </div>
    </Form>
  );
}
export function Guide() {
  const { me } = useDesk();
  const {
    project,
    p,
    overview: o,
    manage,
    show,
    refresh,
    reload,
    notify,
  } = useDesk();
  const [error, setError] = useState("");
  if (!manage)
    return <Empty title="Only project owners can configure this workspace" />;
  const steps = [
    {
      title: "Create a project",
      icon: Check,
      description: project.name + " is ready.",
      done: true,
      button: "Project settings",
      action: () => go("settings"),
    },
    {
      title: "Register a worker",
      icon: Server,
      description:
        "Choose a managed node for local analysis or pair another machine. External agents can pull work directly.",
      done: o.workers.some((w) => w.availability === "online"),
      button: "Add worker",
      action: () => show("Register worker", <WorkerForm managed />),
    },
    {
      title: "Register an executor",
      icon: Bot,
      description:
        "Choose an agent with execute permission. Use the text analyst for an offline first run.",
      done: o.agents.some(executable),
      button: "Register agent",
      action: () => show("Register agent", <AgentForm local />, true),
    },
    {
      title: "Register a coordinator",
      icon: Layers3,
      description:
        "Optional. Give Dot, Duet or another client a separate identity. Verify each client from Agents before delegation.",
      done: o.agents.some((a) => a.enabled && a.role === "coordinator"),
      button: "Open agents",
      action: () => go("agents"),
    },
    {
      title: "Connect your tools",
      icon: Network,
      description:
        "Optional. Select Slack, Linear, Google, GitHub or another supported integration, then test the account.",
      done: o.checks.connected,
      button: "Connect tool",
      action: () => show("New connection", <ConnectionForm />, true),
    },
    {
      title: "Verify communication",
      icon: RadioTower,
      description:
        "Check a local result or get an explicit receipt from an external client. Test native wake-up per provider.",
      done: o.checks.receipt || o.checks.completed,
      button: "Run a check",
      action: () => show("Check communication", <Probe />),
    },
    {
      title: "Dispatch work",
      icon: ListChecks,
      description:
        "Assign a real task. Inspect the agent, execution times and returned evidence.",
      done: o.checks.completed,
      button: "New task",
      action: () => show("New task", <TaskForm />, true),
    },
    {
      title: "Enable automation",
      icon: Workflow,
      description:
        "Optional. Enable capability routing and configured event routes. External requests still require review.",
      done: !!project.automation,
      button: project.automation ? "Review policy" : "Enable automation",
      action: async () => {
        if (project.automation) {
          go("settings");
          return;
        }
        try {
          await api(p + "/policy", "PUT", {
            ...project.policy,
            automation: true,
          });
          await reload();
          refresh();
          notify("Automation enabled");
        } catch (e) {
          setError(message(e));
        }
      },
    },
  ];
  return (
    <>
      <Heading
        title="Setup guide"
        detail="Configure one independent project at a time."
      >
        {me.admin && (
          <button onClick={() => go("settings?tab=Network")}>
            <Network />
            Network setup
          </button>
        )}
        <See label="Overview" to="overview" />
      </Heading>
      <ErrorLine text={error} />
      <Panel className="guide">
        {steps.map(
          ({ title, icon: Icon, description, done, button, action }, i) => (
            <div key={i} className={done ? "complete" : ""}>
              <span className="glyph">{done ? <Check /> : <Icon />}</span>
              <div>
                <h3>
                  {i + 1}. {title}
                </h3>
                <p>{description}</p>
              </div>
              {done ? <Badge value="done" /> : null}
              <button onClick={action}>{button}</button>
            </div>
          ),
        )}
      </Panel>
    </>
  );
}
