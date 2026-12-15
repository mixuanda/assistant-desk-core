import { useState } from "react";
import { ErrorLine, fullTime, Panel, useDesk, useResource, Wait } from "./ui";

const outcomes = {
  selection_required: "Identity missing",
  identity_not_granted: "Identity outside grant",
  insufficient_scope: "Missing permission",
  invalid_arguments: "Invalid arguments",
  coordinator_mismatch: "Different coordinator",
  rejected: "Other rejection",
  accepted: "Accepted",
};

type Observation = {
  at: number;
  receipt: string;
  outcome: keyof typeof outcomes;
  arguments_valid: boolean | null;
};

export function ContinuationChecks() {
  const { p, refresh } = useDesk();
  const [receipt, filter] = useState("");
  const [search, setSearch] = useState("");
  const [problem, setProblem] = useState("");
  const { data, error } = useResource<Observation[]>(
    p + "/mcp/continuations?" + (receipt ? "receipt=" + receipt : "limit=10"),
  );
  return (
    <Panel
      title="Continuation checks"
      className="span"
      aside={
        <button type="button" onClick={refresh}>
          Refresh
        </button>
      }
    >
      <div className="padded stack">
        <p>
          Authenticated <code>continue_session</code> calls for this project.
          Each receipt represents one call, including retries. Only “Different
          coordinator” confirms a mismatch with the previous requester.
        </p>
        <form
          className="actions"
          onSubmit={(e) => {
            e.preventDefault();
            const value = search.trim().toLowerCase();
            if (value && !/^[a-f0-9]{16}$/.test(value)) {
              setProblem(
                "Use the 16 hexadecimal characters from the MCP receipt.",
              );
              return;
            }
            setProblem("");
            filter(value);
          }}
        >
          <input
            type="search"
            placeholder="16-character receipt"
            aria-label="Continuation receipt"
            className="receipt-input"
            maxLength={24}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <button type="submit">Find receipt</button>
          {receipt && (
            <button
              type="button"
              onClick={() => {
                filter("");
                setSearch("");
                setProblem("");
              }}
            >
              Show recent
            </button>
          )}
        </form>
        <ErrorLine text={problem || error} />
        {!data && !error && <Wait />}
        {data?.length === 0 && (
          <div className="notice">
            {receipt
              ? "No matching receipt in this project."
              : "No recent continuation receipts."}{" "}
            Requests stopped before ADC recognizes an authenticated tool call
            leave no receipt.
          </div>
        )}
        {!!data?.length && (
          <div className="receipt-list">
            {data.map((item) => (
              <div className="receipt-line" key={item.receipt}>
                <span>{fullTime(item.at)}</span>
                <code>{item.receipt}</code>
                <span>
                  Arguments{" "}
                  {item.arguments_valid === null
                    ? "unchecked"
                    : item.arguments_valid
                      ? "valid"
                      : "invalid"}
                </span>
                <strong
                  className={item.outcome === "accepted" ? "success" : ""}
                >
                  {outcomes[item.outcome]}
                </strong>
              </div>
            ))}
          </div>
        )}
        <small>
          Times use this browser’s time zone. Showing{" "}
          {receipt ? "the matching receipt" : "the latest 10 calls"}. ADC keeps
          up to 500 receipts per project for seven days. No task text, session
          IDs or caller names are stored here.
        </small>
      </div>
    </Panel>
  );
}
