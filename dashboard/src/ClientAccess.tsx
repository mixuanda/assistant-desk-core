import type { Agent, ClientAccess } from "./types";
import { fullTime, KeyValues } from "./ui";

const accessNotes: Record<ClientAccess["state"], string> = {
  registered: "Registered in ADC. No active client credential.",
  awaiting_contact:
    "Access issued. Waiting for the first request with a current credential.",
  needs_refresh:
    "No active access token. Reconnect the client to refresh its OAuth access.",
  disconnected:
    "Earlier access has ended. Check expiry, revocation and the MCP endpoint.",
  seen: "A client recently authenticated with a current credential.",
  idle: "A client has authenticated before, with no recent request.",
  disabled: "Disabled. Enabling this identity will require new credentials.",
};

export function dispatchLabel(agent: Agent) {
  if (!agent.enabled) return "Disabled";
  if (!agent.permissions.includes("dispatch")) return "Not permitted";
  const access = agent.client_access;
  if (!access) return "Check credentials";
  if (access.can_dispatch) return "Granted";
  if (access.state === "needs_refresh") return "Refresh required";
  if (access.state === "registered" || access.state === "disconnected")
    return "No credential";
  return "Scope missing";
}

export function AccessSummary({ agent }: { agent: Agent }) {
  const access = agent.client_access;
  if (!access) return null;
  if (!["seen", "idle", "awaiting_contact"].includes(access.state)) {
    return <div className="notice">{accessNotes[access.state]}</div>;
  }
  return (
    <div className="client-access stack">
      <p>{accessNotes[access.state]}</p>
      <KeyValues
        items={{
          "Last use": access.last_contact_at
            ? fullTime(access.last_contact_at)
            : "No recorded use",
          ...(access.oauth_modes?.length
            ? {
                "OAuth access": access.oauth_modes
                  .map((mode) =>
                    mode === "contact"
                      ? "Organization contact only"
                      : mode === "shared"
                        ? "Shared · choose per call"
                        : "Single identity",
                  )
                  .join(" / "),
              }
            : {}),
          ...(agent.role === "coordinator" ||
          agent.permissions.includes("dispatch")
            ? {
                Dispatch: dispatchLabel(agent),
                "Read, dispatch & inbox": access.can_coordinate
                  ? "One credential covers all three"
                  : "No single credential covers all three",
              }
            : {}),
          ...(agent.permissions.includes("inbox")
            ? {
                Inbox: access.can_acknowledge ? "Granted" : "No active grant",
              }
            : {}),
          ...(agent.permissions.includes("execute")
            ? { Execution: access.can_execute ? "Granted" : "No active grant" }
            : {}),
          ...(agent.permissions.includes("approve")
            ? {
                "Independent reviews": access.can_review
                  ? "Granted"
                  : "No active grant",
              }
            : {}),
        }}
      />
      <small>
        Grants describe the permissions of current credentials. Check the
        specific client with <code>whoami</code> and a fresh inbox probe.
      </small>
    </div>
  );
}
