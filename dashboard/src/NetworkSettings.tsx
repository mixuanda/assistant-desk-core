import { useState, type FormEvent } from "react";
import {
  CheckCircle2,
  CircleAlert,
  Globe2,
  KeyRound,
  Laptop,
  LoaderCircle,
  RadioTower,
  RefreshCw,
  Server,
  ShieldCheck,
} from "lucide-react";
import {
  api,
  CopyText,
  ErrorLine,
  fullTime,
  message,
  Panel,
  root,
  useResource,
  Wait,
} from "./ui";

const modes = {
  local: {
    label: "Local",
    explanation:
      "Keep every endpoint on this machine. No tunnel, domain or vendor account is required.",
    action:
      "Use the same loopback address in the browser, MCP client and worker.",
  },
  tailscale: {
    label: "Tailscale",
    explanation:
      "Keep the dashboard and nodes inside your private network. Connect from a device on the same tailnet.",
    action:
      "Use Tailscale Serve with an HTTPS name, or leave the loopback URL and forward the matching port over SSH. Limit tailnet access to the intended devices.",
  },
  hybrid: {
    label: "Tailscale + Cloudflare",
    explanation:
      "Keep administration and worker traffic private. Give remote agents a dedicated HTTPS route. Signed callbacks can stay private.",
    action:
      "Publish the MCP hostname through a tunnel. Leave callbacks blank to keep them private. Preserve Host. The person approving OAuth must be able to reach the private dashboard.",
  },
  cloudflare: {
    label: "Cloudflare Tunnel",
    explanation:
      "Protect the dashboard with Access. Use separate routes for MCP clients and signed callbacks.",
    action:
      "Create the Access application and replace the team slug and audience below before starting ADC. Keep interactive login off the webhook hostname.",
  },
  "reverse-proxy": {
    label: "Custom reverse proxy",
    explanation:
      "Use your existing HTTPS proxy. Point the upstream at ADC on loopback and preserve the original Host header.",
    action:
      "Enable streaming for MCP, preserve raw event bodies and avoid logging credentials or callback URLs. Restrict direct access to the origin.",
  },
};
type Mode = keyof typeof modes;
type Routes = {
  dashboard: string;
  mcp: string;
  events: string;
  worker: string;
};
type State = {
  mode: Mode;
  origins: Routes;
  access: Partial<Record<keyof Routes, boolean>>;
  oauth_redirects: number;
  personal_clients: string[];
  organization_contact?: boolean;
  outbound_hosts: number;
  mcp_event_hosts: number;
};
type Report = {
  ok: boolean;
  at: number;
  checks: {
    name: string;
    url: string;
    status: string;
    http?: number;
    detail: string;
  }[];
};
const routes = [
  { key: "dashboard", title: "Dashboard & REST", icon: Laptop, path: "" },
  { key: "mcp", title: "MCP", icon: RadioTower, path: "/mcp" },
  {
    key: "events",
    title: "Signed callbacks",
    icon: Globe2,
    path: "/hooks/{connection}",
  },
  {
    key: "worker",
    title: "Worker pairing",
    icon: Server,
    path: "/api/v1/enroll",
  },
] as const;
const local = "http://127.0.0.1:8787";
function preset(mode: Mode) {
  const edge = mode === "hybrid" || mode === "cloudflare";
  return {
    dashboard:
      mode === "cloudflare" || mode === "reverse-proxy"
        ? "https://desk.example.org"
        : local,
    mcp: edge ? "https://mcp.example.org" : "",
    events: mode === "cloudflare" ? "https://events.example.org" : "",
    worker: mode === "cloudflare" ? local : "",
  };
}
function Planner({ config }: { config: State }) {
  const [mode, select] = useState(config.mode);
  const [draft, set] = useState<Routes>({
    ...config.origins,
    ...Object.fromEntries(
      (["mcp", "worker", "events"] as const)
        .filter((k) => config.origins[k] === config.origins.dashboard)
        .map((k) => [k, ""]),
    ),
  });
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [result, render] = useState("");
  function update(data: Routes) {
    render("");
    fail("");
    set(data);
  }
  async function plan(e: FormEvent) {
    e.preventDefault();
    wait(true);
    fail("");
    render("");
    try {
      const output = await api<{ environment: string }>(
        root + "/network/plan",
        "POST",
        {
          network_mode: mode,
          origin: draft.dashboard.trim(),
          mcp_origin: draft.mcp.trim(),
          events_origin: draft.events.trim(),
          worker_origin: draft.worker.trim(),
        },
      );
      render(output.environment);
    } catch (e) {
      fail(message(e));
    } finally {
      wait(false);
    }
  }
  return (
    <Panel title="Plan a deployment">
      <form onSubmit={plan} className="padded stack network-plan">
        <label>
          Network mode
          <select
            value={mode}
            disabled={busy}
            onChange={(e) => {
              const v = e.target.value as Mode;
              select(v);
              update(preset(v));
            }}
          >
            {Object.entries(modes).map(([v, m]) => (
              <option value={v} key={v}>
                {m.label}
              </option>
            ))}
          </select>
        </label>
        <p>{modes[mode].explanation}</p>
        {routes.map(({ key, title }) => (
          <label key={key}>
            {title} origin
            <input
              type="url"
              autoComplete="off"
              spellCheck={false}
              maxLength={300}
              disabled={busy}
              required={
                key === "dashboard" || (mode === "hybrid" && key === "mcp")
              }
              placeholder={key === "dashboard" ? local : "Use dashboard origin"}
              value={draft[key]}
              onChange={(e) => update({ ...draft, [key]: e.target.value })}
            />
          </label>
        ))}
        <small>
          Use a scheme, hostname and optional port. Leave a route blank to share
          the dashboard origin.
        </small>
        <ErrorLine text={error} />
        <button type="submit" disabled={busy}>
          {busy ? "Validating…" : "Generate configuration"}
        </button>
        {result && (
          <div className="stack" aria-live="polite">
            <h3>Environment variables</h3>
            <CopyText text={result} />
            <p>{modes[mode].action}</p>
            <p>
              Review the existing Access policies and OAuth redirect list. Save
              the previous configuration, update the host, restart ADC and check
              each route.
            </p>
          </div>
        )}
        <small>
          Planning does not edit the host, publish DNS records or contact the
          addresses you type.
        </small>
      </form>
    </Panel>
  );
}

export function NetworkSettings() {
  const { data, error } = useResource<State>(root + "/network");
  const [busy, wait] = useState(false);
  const [failure, fail] = useState("");
  const [report, set] = useState<Report>();
  async function check() {
    wait(true);
    fail("");
    set(undefined);
    try {
      set(await api<Report>(root + "/network/check", "POST", {}));
    } catch (e) {
      fail(message(e));
    } finally {
      wait(false);
    }
  }
  if (!data) return <Wait error={error} />;
  return (
    <div className="two-col network-layout">
      <div className="stack">
        <Panel
          title="Active routes"
          aside={<span className="network-mode">{modes[data.mode].label}</span>}
        >
          <div className="network-routes">
            {routes.map(({ key, title, icon: Icon, path }) => (
              <div className="network-route" key={key}>
                <span className="network-icon">
                  <Icon size={18} />
                </span>
                <div>
                  <h3>{title}</h3>
                  <code>{data.origins[key] + path}</code>
                  {data.access[key] && (
                    <small>
                      <ShieldCheck size={14} /> Access assertion required
                    </small>
                  )}
                </div>
              </div>
            ))}
          </div>
          <div className="network-note">
            <KeyRound size={16} />
            <div>
              {data.oauth_redirects
                ? "MCP OAuth enabled · " +
                  data.oauth_redirects +
                  " approved redirect" +
                  (data.oauth_redirects === 1 ? "" : "s")
                : "MCP OAuth off · scoped bearer only"}
              {data.organization_contact && (
                <small>
                  Organization MCP · Identity and pairing checks only
                </small>
              )}
              {!!data.personal_clients.length && (
                <small>
                  Personal MCP · OAuth only · {data.personal_clients.join(", ")}
                </small>
              )}
              <small>
                {data.outbound_hosts} allowed outbound webhook{" "}
                {data.outbound_hosts === 1 ? "host" : "hosts"}
              </small>
              <small>
                {data.mcp_event_hosts
                  ? "MCP Events · " +
                    data.mcp_event_hosts +
                    " approved callback " +
                    (data.mcp_event_hosts === 1 ? "host" : "hosts")
                  : "MCP Events off"}
              </small>
            </div>
          </div>
        </Panel>
        <Panel title="Connection checks">
          <div className="padded stack">
            <p>
              Test the active routes from this server without credentials. An
              Access challenge needs a follow-up check from the authorized
              client.
            </p>
            <div className="actions">
              <button className="primary" onClick={check} disabled={busy}>
                {busy ? <LoaderCircle className="spin" /> : <RefreshCw />}
                {busy ? "Checking routes…" : "Run checks"}
              </button>
              {report && <small>{fullTime(report.at)}</small>}
            </div>
            <ErrorLine text={failure} />
            {report && (
              <div className="network-report" role="status">
                <h3>
                  {report.checks.filter((c) => c.status === "passed").length} of{" "}
                  {report.checks.length} checks passed
                </h3>
                {report.checks.map((c) => (
                  <div
                    key={c.name + c.url}
                    className={"route-check " + c.status}
                  >
                    {c.status === "passed" ? (
                      <CheckCircle2 size={17} />
                    ) : (
                      <CircleAlert size={17} />
                    )}
                    <div>
                      <b>{c.name}</b>
                      <small>{c.url}</small>
                      {c.status !== "passed" && <p>{c.detail}</p>}
                    </div>
                    <span>{c.http ? "HTTP " + c.http : "No response"}</span>
                  </div>
                ))}
              </div>
            )}
            <small>
              Reachability alone cannot confirm agent activity. Use an{" "}
              <a href="#/connections?tab=MCP">inbox probe</a> or send a signed
              test event from your integration.
            </small>
          </div>
        </Panel>
      </div>
      <Planner config={data} />
    </div>
  );
}
