import { useState } from "react";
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
import type { Connection } from "./types";
import { zone } from "./Planning";

type Digest = {
  text: string;
  channel: string;
  identity: string;
  boundary: string;
  fingerprint: string;
  previous?: { id: string; status: string };
  can_request: boolean;
};
export const sections: Record<string, string> = {
  planned: "Planned today",
  started: "Started today",
  completed: "Run completed",
  delivered: "Delivered today",
  risk: "At risk",
  review: "Awaiting review",
  checks: "Needs a check",
  unconfirmed: "Unconfirmed results",
  blockers: "Open blockers",
  tomorrow: "Tomorrow & carryover",
};

function Review({ data: d, connection }: { data: Digest; connection: string }) {
  const { p, close, refresh, notify } = useDesk();
  return (
    <Form
      label="Request approval"
      submit={async () => {
        await api(p + "/desk/daily/channel", "POST", {
          connection_id: connection,
          zone,
          fingerprint: d.fingerprint,
          previous: d.previous?.id,
        });
        close();
        refresh();
        notify("Daily summary is awaiting owner approval");
      }}
    >
      <h3>Slack · {d.channel}</h3>
      <p>
        Counts for the {d.boundary} boundary. Bot identity {d.identity}.
      </p>
      <p className="notice prose">{d.text}</p>
      <label className="check">
        <input type="checkbox" required />I verified the project channel and
        exact text. A separate founder decision is still required.
      </label>
    </Form>
  );
}
function Channel() {
  const { p, manage, show } = useDesk();
  const [connection, select] = useState("");
  const { data, error } = useResource<Connection[]>(
    manage ? p + "/connections" : null,
  );
  const { data: preview, error: problem } = useResource<Digest>(
    manage && connection
      ? p +
          "/desk/daily/channel?zone=" +
          encodeURIComponent(zone) +
          "&connection_id=" +
          encodeURIComponent(connection)
      : null,
  );
  if (!manage) return null;
  const candidates = data?.filter(
    (c) =>
      c.provider === "slack" &&
      c.status === "connected" &&
      /^C[A-Z0-9]{5,31}$/.test(c.config.channel || "") &&
      ["messages.list", "message.post"].every((op) =>
        c.config.operations?.includes(op),
      ),
  );
  return (
    <details className="plan-disclosure">
      <summary>Optional channel summary</summary>
      {!data ? (
        <Wait error={error} />
      ) : candidates?.length ? (
        <div className="stack">
          <label>
            Approved project channel
            <select value={connection} onChange={(e) => select(e.target.value)}>
              <option value="">Select a channel</option>
              {candidates.map((c) => (
                <option value={c.id} key={c.id}>
                  {c.name} · {c.config.channel} · {c.boundary}
                </option>
              ))}
            </select>
          </label>
          {connection &&
            (preview ? (
              <div className="stack">
                <p className="prose">{preview.text}</p>
                {preview.previous && (
                  <p>
                    {short(preview.previous.id)} ·{" "}
                    {titleCase(preview.previous.status)} · Check the receipt
                    under Connections.
                  </p>
                )}
                {preview.can_request && (
                  <div>
                    <button
                      onClick={() =>
                        show(
                          "Review daily summary",
                          <Review data={preview} connection={connection} />,
                        )
                      }
                    >
                      Review summary
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <Wait error={problem} />
            ))}
        </div>
      ) : (
        <div>
          Use a verified Slack app pinned to a project channel with
          messages.list and message.post permissions.
        </div>
      )}
    </details>
  );
}
type Selection = {
  counts: Record<string, number>;
  day: string;
  as_of: number;
  pending_intake?: number;
};
export function Daily({
  data,
  view,
  change,
}: {
  data?: Selection;
  view: string;
  change: (s: string) => void;
}) {
  return (
    <>
      <Panel title="Daily preview" aside={<Badge value="local" />}>
        <div className="padded stack">
          <div>
            <b>
              {data?.day} · {zone}
            </b>
            <p>
              Each number counts distinct tasks. Today's activity uses local
              calendar days. Risk, follow-ups and receipts are current as of{" "}
              {fullTime(data?.as_of)}.
            </p>
          </div>
          <div className="daily-grid">
            {Object.entries(sections).map(([k, v]) => (
              <button
                key={k}
                aria-pressed={view === k}
                onClick={() => change(k)}
              >
                <span>{v}</span>
                <strong>{data ? data.counts[k] : "—"}</strong>
              </button>
            ))}
          </div>
          <small>
            Tomorrow includes unfinished urgent work and any earlier deadlines
            or estimates. Pending intake · {data?.pending_intake ?? "—"}
          </small>
          <Channel />
        </div>
      </Panel>
    </>
  );
}
