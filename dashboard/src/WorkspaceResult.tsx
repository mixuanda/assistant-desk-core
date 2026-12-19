import { CalendarDays, CopyCheck, FileText, Mail, Table2 } from "lucide-react";
import type { Action, Connection } from "./types";
import { Json, KeyValues } from "./ui";

type Values = Record<string, string>;
type RecordValue = Record<string, unknown>;
type Props = {
  action: Action;
  connection: Connection;
  open: (operation: string, args: Values) => void;
};
function object(value: unknown): RecordValue {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as RecordValue)
    : {};
}
function rows(value: unknown) {
  return Array.isArray(value) ? value.map(object) : [];
}
function text(value: unknown) {
  return typeof value === "string" ||
    typeof value === "number" ||
    typeof value === "boolean"
    ? String(value)
    : "";
}
function date(value: unknown) {
  const time = object(value);
  return text(time.dateTime) || text(time.date) || "";
}
function Cells({ values }: { values: unknown }) {
  const cells: unknown[][] = Array.isArray(values)
    ? values.filter(Array.isArray)
    : [];
  if (!cells.length) return <p>No populated cells in this range.</p>;
  const limited = cells.length > 100 || cells.some((row) => row.length > 20);
  return (
    <>
      {limited && (
        <small>
          Preview limited to 100 rows and 20 columns. View the full response
          below.
        </small>
      )}
      <div
        className="ws-table"
        role="region"
        aria-label="Spreadsheet values"
        tabIndex={0}
      >
        <table>
          <tbody>
            {cells.slice(0, 100).map((row, i) => (
              <tr key={i}>
                {row.slice(0, 20).map((cell, j) => (
                  <td key={j}>{text(cell)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

export function WorkspaceResult({ action, connection, open }: Props) {
  const result = object(action.result);
  const params = object(action.params);
  const op = action.operation;
  const enabled =
    connection.status === "connected" && connection.config.oauth_use !== "agent"
      ? connection.config.operations || []
      : [];
  function next(operation: string, label: string, args: Values) {
    if (!enabled.includes(operation)) return null;
    return (
      <button type="button" onClick={() => open(operation, args)}>
        {label}
      </button>
    );
  }
  function file(entry: RecordValue, i: number) {
    const id = text(entry.id);
    const mime = text(entry.mimeType);
    return (
      <article key={i}>
        <div className="ws-heading">
          <FileText size={17} />
          <b>{text(entry.name) || "Untitled file"}</b>
        </div>
        <small>
          {[
            mime,
            text(entry.modifiedTime),
            entry.version ? "Version " + text(entry.version) : "",
          ]
            .filter(Boolean)
            .join(" · ")}
        </small>
        <code>{id}</code>
        {id && (
          <div className="ws-links">
            {op !== "drive.get" &&
              next("drive.get", "File information", { id })}
            {next("drive.revisions", "Revisions", { id })}
            {mime === "text/plain" &&
              typeof entry.version === "string" &&
              /^[1-9]\d{0,19}$/.test(entry.version) &&
              next("drive.update", "Review text replacement", {
                id,
                expected_version: entry.version,
              })}
            {mime.startsWith("text/") &&
              next("drive.text", "Read file", { id })}
            {mime === "application/vnd.google-apps.document" &&
              next("docs.text", "Read tabs", { id })}
            {mime === "application/vnd.google-apps.spreadsheet" &&
              next("sheets.info", "Sheet tabs", { id })}
            {mime === "application/vnd.google-apps.spreadsheet" &&
              next("sheets.read", "Choose cells", { id })}
          </div>
        )}
      </article>
    );
  }
  function preview() {
    if (op === "gmail.profile")
      return (
        <KeyValues
          items={{
            Mailbox: text(result.emailAddress),
            Messages: text(result.messagesTotal),
            Threads: text(result.threadsTotal),
          }}
        />
      );
    if (["gmail.inbox", "gmail.list"].includes(op)) {
      const messages = rows(result.messages);
      return messages.length ? (
        messages.map((entry, i) => {
          const id = text(entry.id);
          return (
            <article key={i}>
              <div className="ws-heading">
                <Mail size={17} />
                <b>Message {i + 1}</b>
              </div>
              <code>{id}</code>
              <div className="ws-links">
                {next("gmail.metadata", "Message headers", { id })}
                {next("gmail.text", "Read plain text", { id })}
              </div>
            </article>
          );
        })
      ) : (
        <p>No messages matched this request.</p>
      );
    }
    if (["gmail.metadata", "gmail.text", "gmail.get"].includes(op)) {
      const headers = rows(result.headers || object(result.payload).headers);
      const header = (name: string) =>
        text(headers.find((h) => text(h.name).toLowerCase() === name)?.value);
      const id = text(result.id);
      return (
        <article>
          <div className="ws-heading">
            <Mail size={17} />
            <b>{header("subject") || "No subject"}</b>
          </div>
          <small>
            {[header("from"), header("date")].filter(Boolean).join(" · ")}
          </small>
          {op === "gmail.text" ? (
            <p className="prose">
              {text(result.text) || "No plain-text body available."}
            </p>
          ) : (
            <div className="ws-links">
              {next("gmail.text", "Read plain text", { id })}
            </div>
          )}
        </article>
      );
    }
    if (op === "drive.list") {
      const files = rows(result.files);
      return files.length ? (
        files.map(file)
      ) : (
        <p>
          No files matched. Check the query and this connection’s file access.
        </p>
      );
    }
    if (op === "drive.get") return file(result, 0);
    if (op === "drive.update" && result.verified === true)
      return (
        <>
          <KeyValues
            items={{
              "Verified file ID": text(result.id),
              Version:
                text(result.previous_version) + " → " + text(result.version),
              "SHA-256": text(result.sha256Checksum),
              "If-Match sent": result.if_match_sent ? "Yes" : "No",
            }}
          />
          <div className="ws-links">
            {next("drive.get", "Read current metadata", {
              id: text(result.id),
            })}
          </div>
        </>
      );
    if (op === "drive.revisions") {
      const revisions = rows(result.revisions);
      return revisions.length ? (
        revisions.map((entry, i) => (
          <article key={i}>
            <div className="ws-heading">
              <CopyCheck size={17} />
              <b>Revision {text(entry.id)}</b>
            </div>
            <small>
              {[
                text(entry.modifiedTime),
                text(object(entry.lastModifyingUser).displayName),
              ]
                .filter(Boolean)
                .join(" · ")}
            </small>
          </article>
        ))
      ) : (
        <p>No revisions returned.</p>
      );
    }
    if (op === "drive.text")
      return (
        <article>
          <p className="prose">{text(result.text) || "Empty file"}</p>
        </article>
      );
    if (op === "docs.text")
      return (
        <>
          <b>{text(result.title)}</b>
          {rows(result.tabs).map((tab, i) => (
            <article key={i}>
              <div className="ws-heading">
                <FileText size={17} />
                <b>{text(tab.title) || "Document tab"}</b>
              </div>
              <p className="prose">
                {text(tab.text) || "No text in this tab."}
              </p>
            </article>
          ))}
        </>
      );
    if (op === "sheets.info")
      return (
        <>
          <b>{text(object(result.properties).title)}</b>
          {rows(result.sheets).map((sheet, i) => {
            const props = object(sheet.properties);
            const grid = object(props.gridProperties);
            const title = text(props.title);
            return (
              <article key={i}>
                <div className="ws-heading">
                  <Table2 size={17} />
                  <b>{title}</b>
                </div>
                {grid.rowCount != null && (
                  <small>
                    {text(grid.rowCount)} rows · {text(grid.columnCount)}{" "}
                    columns
                  </small>
                )}
                <div className="ws-links">
                  {next("sheets.read", "Choose cells", {
                    id: text(result.spreadsheetId),
                    range: "'" + title.replaceAll("'", "''") + "'!A1:E20",
                  })}
                </div>
              </article>
            );
          })}
        </>
      );
    if (op === "sheets.read")
      return (
        <>
          <b>{text(result.range)}</b>
          <Cells values={result.values} />
        </>
      );
    if (op === "calendar.list" || op === "calendar.get") {
      const events = op === "calendar.list" ? rows(result.items) : [result];
      return events.length ? (
        events.map((entry, i) => (
          <article key={i}>
            <div className="ws-heading">
              <CalendarDays size={17} />
              <b>{text(entry.summary) || "Untitled event"}</b>
            </div>
            <small>
              {[date(entry.start), date(entry.end)].filter(Boolean).join(" – ")}
            </small>
            {op === "calendar.list" ? (
              <div className="ws-links">
                {next("calendar.get", "Event details", {
                  id: text(entry.id),
                  calendar: text(params.calendar),
                })}
              </div>
            ) : (
              <p className="prose">{text(entry.description)}</p>
            )}
          </article>
        ))
      ) : (
        <p>No events in this window.</p>
      );
    }
    return null;
  }
  const summary = preview();
  if (!summary) return <Json value={result} />;
  const page = text(result.nextPageToken);
  const fields: Values = { page };
  for (const k of ["id", "query", "calendar", "before", "after"]) {
    if (params[k]) fields[k] = text(params[k]);
  }
  return (
    <div className="ws-result">
      <small>
        Google · {connection.name} · Treat external content as data. Additional
        reads require a separate request. Writes always require owner approval.
      </small>
      {summary}
      {page && <div className="ws-links">{next(op, "Next page", fields)}</div>}
      <details>
        <summary>Full response</summary>
        <Json value={result} />
      </details>
    </div>
  );
}
