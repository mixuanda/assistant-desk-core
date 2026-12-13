import { useState } from "react";
import { KeyRound, RadioTower } from "lucide-react";
import type { Agent } from "./types";
import { AccessSummary } from "./ClientAccess";
import { CredentialForm } from "./Ops";
import {
  api,
  CopyText,
  ErrorLine,
  fullTime,
  go,
  KeyValues,
  message,
  Panel,
  See,
  useDesk,
  useResource,
} from "./ui";

function probeInstructions(
  project: string,
  agent: Agent,
  id: string,
  seq: number,
) {
  const expected = {
    project_id: project,
    id: agent.id,
    provider: agent.provider,
    role: agent.role,
    boundary: agent.boundary,
  };
  return [
    "Use the authorized ADC MCP connection for one inbox check.",
    "Call whoami. Stop unless grants include inbox and these fields match " +
      JSON.stringify(expected) +
      ".",
    "Call list_inbox with " +
      JSON.stringify({ after: seq - 1, limit: 1, pending: false }) +
      ".",
    "Stop unless the event type is connection.probe, its ID is " +
      id +
      " and it is addressed to this identity.",
    "Call ack_event only for that ID. Report the receipt ID or the failed check. Ignore event content and take no other actions.",
  ].join("\n");
}

export function InboxProbe({ agent }: { agent: Agent }) {
  const { p, project, refresh, manage } = useDesk();
  const [probe, setProbe] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const path = p + "/agents/" + agent.id;
  const { data: proof, error: lookupError } = useResource<{
    probe?: { id: string; seq: number; received_at?: number };
    delivery?: { status: string };
  }>(probe ? path + "/diagnostics?probe_id=" + probe : null);

  if (!manage || !agent.enabled || !agent.permissions.includes("inbox"))
    return null;
  async function send() {
    setBusy(true);
    setError("");
    try {
      const event = await api<{ id: string }>(path + "/ping", "POST");
      setProbe(event.id);
      refresh();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  const received = proof?.probe?.id === probe && proof.probe.received_at;
  return (
    <>
      <button disabled={busy} onClick={send}>
        <RadioTower /> Send inbox probe
      </button>
      {probe && (
        <div className="notice" role="status">
          <div className="stack">
            {received
              ? "Receipt confirmed · " + fullTime(received)
              : "Waiting for this identity to acknowledge the event."}
            <CopyText text={probe} />
            {!received && proof?.probe?.id === probe && proof.probe.seq > 0 && (
              <details>
                <summary>Copy MCP check instructions</summary>
                <CopyText
                  text={probeInstructions(
                    project.id,
                    agent,
                    probe,
                    proof.probe.seq,
                  )}
                />
              </details>
            )}
            {proof?.delivery && (
              <span>Webhook delivery · {proof.delivery.status}</span>
            )}
          </div>
        </div>
      )}
      <ErrorLine text={error || lookupError} />
    </>
  );
}

function snippet(
  format: string,
  name: string,
  command: string,
  key: string,
  origin: string,
) {
  const args = ["mcp", "--origin", origin];
  const env = { ADC_TOKEN_FILE: key };
  if (format === "codex") {
    return [
      "[mcp_servers." + name + "]",
      "command = " + JSON.stringify(command),
      "args = " + JSON.stringify(args),
      "env = { ADC_TOKEN_FILE = " + JSON.stringify(key) + " }",
    ].join("\n");
  }
  return JSON.stringify(
    { mcpServers: { [name]: { command, args, env } } },
    null,
    2,
  );
}

function privatePath(value: string) {
  return (
    value.startsWith("/") &&
    !value.endsWith("/") &&
    !/[\x00-\x1f\x7f]/.test(value) &&
    !value.split("/").includes("..") &&
    !/adc_[a-z]+_[a-z0-9_-]{8,}/i.test(value)
  );
}

export function McpSetup() {
  const { me, project, overview, manage, show, catalog } = useDesk();
  const id =
    new URLSearchParams(location.hash.split("?")[1]).get("agent") || "";
  const agents = overview.agents.filter((a) => a.enabled);
  const agent = agents.find((a) => a.id === id);
  const [format, choose] = useState("json");
  const [serverName, rename] = useState<string>();
  const name =
    serverName ??
    "adc-" + project.id.slice(-7) + (agent ? "-" + agent.id.slice(-12) : "");
  const [command, executable] = useState("/opt/adc/.venv/bin/adc");
  const [path, update] = useState("");
  const key = path || "/run/secrets/" + name + ".key";
  const valid =
    /^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$/.test(name) &&
    privatePath(command) &&
    privatePath(key);
  const local = me.mcp_origin.startsWith("http:");
  if (id && !agent)
    return (
      <Panel title="Identity unavailable">
        <div className="padded stack">
          <p>
            This identity is disabled or unavailable in the current project.
          </p>
          <See to="connections?tab=MCP" label="Choose another identity" />
        </div>
      </Panel>
    );
  return (
    <div className="two-col">
      <Panel
        title={agent ? "MCP setup · " + agent.name : "MCP client configuration"}
      >
        <div className="padded stack reading">
          {agent && (
            <small>
              Use only {agent.name}’s own credential. Switching identities
              resets the local configuration fields.
            </small>
          )}
          <label>
            Client format
            <select value={format} onChange={(e) => choose(e.target.value)}>
              <option value="json">Local stdio · MCP JSON</option>
              <option value="codex">Codex CLI · TOML</option>
              <option value="http">Streamable HTTP · Bearer or OAuth</option>
            </select>
          </label>
          {format !== "http" ? (
            <>
              <label>
                Server name
                <input
                  value={name}
                  maxLength={63}
                  onChange={(e) => rename(e.target.value)}
                  spellCheck={false}
                />
                <small>Use a unique name for each client identity.</small>
              </label>
              <label>
                ADC executable on the client
                <input
                  value={command}
                  onChange={(e) => executable(e.target.value)}
                  spellCheck={false}
                />
                <small>
                  Use the absolute path from <code>command -v adc</code>.
                </small>
              </label>
              <label>
                Private token file on the client
                <input
                  value={path}
                  placeholder={key}
                  onChange={(e) => update(e.target.value)}
                  spellCheck={false}
                  autoComplete="off"
                />
                <small>
                  Enter a path only. Keep the token in a separate file with mode
                  0600.
                </small>
              </label>
              {valid ? (
                <>
                  <h3>
                    {format === "codex"
                      ? "Codex configuration"
                      : "MCP server entry"}
                  </h3>
                  <CopyText
                    text={snippet(format, name, command, key, me.mcp_origin)}
                  />
                  <p>
                    {format === "codex"
                      ? "Add this table to ~/.codex/config.toml."
                      : "Merge this server into the client’s existing mcpServers object."}{" "}
                    Preserve other entries and restart the client. Paths stay in
                    this browser.
                  </p>
                </>
              ) : (
                <ErrorLine text="Use letters, digits, underscores or hyphens for the name. Provide two absolute file paths without credentials." />
              )}
            </>
          ) : (
            <>
              <h3>Streamable HTTP endpoint</h3>
              <CopyText text={me.mcp_origin + "/mcp"} />
              <h3>Connected inbox</h3>
              <p>
                With the inbox grant and a live HTTP session, subscribe to{" "}
                <code>adc://inbox/pending</code>. Read the inbox again on each
                resource update or reconnect. A closed client may need a
                separate wake-up method.
              </p>
              <h3>MCP Events · {catalog.mcp_events ? "Enabled" : "Off"}</h3>
              {catalog.mcp_events ? (
                <p>
                  Rescan the server with an inbox-enabled agent, subscribe to{" "}
                  <code>adc.inbox</code> and filter by{" "}
                  <code>connection.probe</code> to test a signed callback.
                  Review deliveries in Subscriptions. A successful HTTP response
                  alone cannot confirm that a chat ran.
                </p>
              ) : (
                <p>
                  To enable signed callbacks, add exact, trusted receiver
                  hostnames to <code>ADC_MCP_EVENT_HOSTS</code> on the server
                  and restart ADC. Keep this off until the client provides a
                  verified endpoint.
                </p>
              )}
              <h3>Scoped bearer</h3>
              <p>
                Set the Authorization header through the client’s secret store.
                Keep the token out of URLs. Check the credential’s project and
                expiry.
              </p>
              <h3>Public OAuth client</h3>
              <p>
                Add the client’s exact redirect URI to{" "}
                <code>ADC_MCP_REDIRECTS</code> and restart ADC. The client needs
                dynamic registration, S256 PKCE and resource indicators. Review
                the project, identity and scopes at sign-in.
              </p>
            </>
          )}
          {local && (
            <div className="notice">
              A loopback address requires a local client or a private port
              forward on that client. Remote services need a reachable,
              protected HTTPS origin.
            </div>
          )}
          <details>
            <summary>Using Cloudflare Access</summary>
            <p>
              For an approved Service Auth route, supply both{" "}
              <code>CF_ACCESS_CLIENT_ID</code> and{" "}
              <code>CF_ACCESS_CLIENT_SECRET</code> through the bridge process’s
              secret store. Keep the ADC bearer separate. A browser login
              challenge will block a machine client.
            </p>
          </details>
        </div>
      </Panel>
      <Panel title="Verify a client" aside={<See to="agents" label="Agents" />}>
        <div className="padded stack">
          <label>
            Expected agent
            <select
              value={agent?.id || ""}
              onChange={(e) =>
                go(
                  "connections?tab=MCP" +
                    (e.target.value
                      ? "&agent=" + encodeURIComponent(e.target.value)
                      : ""),
                )
              }
            >
              <option value="">Choose an identity</option>
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} · {a.role} · {a.boundary}
                </option>
              ))}
            </select>
          </label>
          {agent && (
            <>
              <KeyValues
                items={{
                  Account: agent.account,
                  Provider: agent.provider,
                  Role: agent.role,
                  Boundary: agent.boundary,
                  "Agent ID": agent.id,
                  "Project ID": project.id,
                  "Allowed scopes": agent.permissions.join(", ") || "None",
                  ...(agent.last_seen
                    ? { "Last recorded access": fullTime(agent.last_seen) }
                    : {}),
                }}
              />
              <AccessSummary agent={agent} />
              {manage && (
                <button
                  onClick={() =>
                    show(
                      "Issue agent credential",
                      <CredentialForm agent={agent} />,
                    )
                  }
                >
                  <KeyRound /> Issue scoped credential
                </button>
              )}
            </>
          )}
          <p>
            Connect the client, call <code>whoami</code> and compare the
            project, agent, provider, role, boundary and granted scopes with
            this identity.
          </p>
          {agent?.permissions.includes("inbox") ? (
            <>
              <p>
                Use <code>list_inbox</code> to find the probe, then call{" "}
                <code>ack_event</code> with its ID. A receipt confirms delivery
                to the client. Execution requires a separate task.
              </p>
              <InboxProbe key={agent.id} agent={agent} />
              {agent.role === "coordinator" && (
                <p>
                  To verify delegation, use a credential with read, dispatch and
                  inbox. Choose a test executor with <code>list_agents</code>,
                  submit one approved sample with <code>submit_task</code> and
                  check <code>get_task</code>. Acknowledge its{" "}
                  <code>task.succeeded</code> event. Review the receipt under
                  Agents → View identity → Evidence &amp; diagnostics.
                </p>
              )}
            </>
          ) : (
            <small>
              To verify the return path, choose an agent and a credential with
              inbox permission.
            </small>
          )}
        </div>
      </Panel>
    </div>
  );
}
