import { useState } from "react";
import { DeliveryFormat } from "./TextArtifact";
import { useDesk } from "./ui";
export function DeliveryPolicy({
  prefix = "",
  boundary,
  agentId,
  defaultReview = false,
  composable = false,
}: {
  prefix?: string;
  boundary?: string;
  agentId?: string;
  defaultReview?: boolean;
  composable?: boolean;
}) {
  const { overview } = useDesk();
  const [level, select] = useState("auto");
  const [merged, setMerged] = useState(false);
  const agent = overview.agents.find((a) => a.id === agentId);
  const sized = ["small", "medium", "large"].includes(level);
  const leads = overview.agents.filter(
    (a) =>
      a.enabled &&
      a.role === "coordinator" &&
      (!boundary || a.boundary === boundary) &&
      a.id !== agentId &&
      a.permissions.includes("read") &&
      a.permissions.includes("approve"),
  );
  return (
    <>
      <label>
        Delivery review
        <select
          name={prefix + "acceptance"}
          value={level}
          onChange={(e) => select(e.target.value)}
        >
          <option value="auto">
            {defaultReview
              ? "One independent review after execution"
              : "No additional review"}
          </option>
          <option value="independent">One independent review</option>
          <option value="small">Small · coordinator sign-off</option>
          <option value="medium">Medium · one service and coordinator</option>
          <option value="large">
            Large · plan, two services and coordinator
          </option>
        </select>
      </label>
      {(level !== "auto" || defaultReview) && (
        <>
          <label>
            Acceptance criteria
            <textarea
              name={prefix + "criteria"}
              required={sized}
              rows={2}
              maxLength={2000}
              placeholder="Which result and evidence will confirm delivery?"
            />
          </label>
          <small>
            Execution alone will leave this task pending review. Dependencies
            and final replies wait for acceptance.
          </small>
        </>
      )}
      {sized && (
        <>
          <label>
            Review lead
            <select
              key={boundary + String(agentId)}
              name={prefix + "lead_id"}
              required
              defaultValue=""
            >
              <option disabled value="">
                Select a coordinator
              </option>
              {leads.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} · {a.boundary}
                </option>
              ))}
            </select>
          </label>
          {!leads.length && (
            <p className="notice warn">
              No eligible coordinator in this boundary has both read and approve
              access.
            </p>
          )}
          {composable && (
            <>
              <label className="check">
                <input
                  type="checkbox"
                  name={prefix + "composite"}
                  checked={merged}
                  onChange={(e) => setMerged(e.target.checked)}
                />
                Merged delivery with reviewed prerequisites and integration
                evidence
              </label>
              {merged && (
                <DeliveryFormat
                  key={agentId || "automatic"}
                  prefix={prefix}
                  adapter={agent?.adapter}
                />
              )}
            </>
          )}
        </>
      )}
    </>
  );
}
