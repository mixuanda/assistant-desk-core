import { useState } from "react";
import { CircleCheck, CircleX, LoaderCircle, ScanSearch } from "lucide-react";
import { api, Badge, ErrorLine, fullTime, message, useDesk } from "./ui";
import type { Action, ReplyReport } from "./types";

const labels = {
  object: "Message ID",
  target: "Destination",
  author: "Author",
  text: "Exact text",
} as const;

export function ReplyCheck({
  action,
  info,
}: {
  action: Action;
  info: NonNullable<Action["reply_check"]>;
}) {
  const { p, refresh } = useDesk();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState<ReplyReport>();
  const result =
    !receipt || (info.last && info.last.at >= receipt.at) ? info.last : receipt;
  const target =
    action.operation === "message.post"
      ? info.permission === "thread.read"
        ? "Channel & thread"
        : "Channel"
      : action.operation === "issue.comment"
        ? "Issue or PR"
        : "Agent session";

  async function check() {
    setError("");
    setBusy(true);
    try {
      setReceipt(
        await api<ReplyReport>(
          p + "/actions/" + action.id + "/verify-reply",
          "POST",
        ),
      );
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
      refresh();
    }
  }

  return (
    <section className="reply-check" aria-label="Reply verification">
      <div className="between">
        <h3>Verify the original reply</h3>
        <Badge value={result?.state || "unchecked"} />
      </div>
      <p>
        Compare the saved receipt with the message at its original destination.
        This uses <code>{info.permission}</code> and sends no reply.
      </p>
      <div role="status" aria-live="polite">
        {result && (
          <>
            {result.state !== "unavailable" && (
              <dl>
                {(Object.keys(labels) as (keyof typeof labels)[]).map((key) => {
                  const match = result.checks[key];
                  return (
                    <div key={key}>
                      <dt>{key === "target" ? target : labels[key]}</dt>
                      <dd className={match ? "match" : "different"}>
                        {match ? <CircleCheck /> : <CircleX />}
                        {match ? "Match" : "Different"}
                      </dd>
                    </div>
                  );
                })}
              </dl>
            )}
            {result.state === "different" && (
              <div className="notice warn">
                Review the original message before acting. Edits and provider
                formatting can change the text.
              </div>
            )}
            {result.state === "unavailable" && (
              <div className="notice warn">
                {result.detail || "The provider could not confirm this reply."}
              </div>
            )}
            <small>Last checked {fullTime(result.at)}</small>
          </>
        )}
      </div>
      <ErrorLine text={error} />
      {info.available ? (
        <button className="primary" disabled={busy} onClick={check}>
          {busy ? <LoaderCircle className="spin" /> : <ScanSearch />}
          {busy ? "Checking…" : result ? "Check again" : "Verify reply"}
        </button>
      ) : (
        <div className="notice warn">{info.reason}</div>
      )}
    </section>
  );
}
