import { useRef, useState, type ChangeEvent } from "react";
import {
  ArrowUpRight,
  CalendarDays,
  CheckCircle2,
  Cloud,
  FileText,
  KeyRound,
  Mail,
  Plus,
  Settings2,
  Sheet,
  ShieldCheck,
  ShieldQuestion,
  Upload,
} from "lucide-react";
import type { Connection, Spec } from "./types";
import {
  api,
  Badge,
  CopyText,
  ErrorLine,
  Form,
  fullTime,
  go,
  Panel,
  useDesk,
  useResource,
  val,
} from "./ui";

const apps = [
  {
    key: "gmail",
    name: "Gmail",
    Icon: Mail,
    description:
      "Check the mailbox, read messages, create a draft or send mail.",
  },
  {
    key: "drive",
    name: "Drive",
    Icon: Cloud,
    description:
      "Find files, upload new text or replace a plain-text file by ID and version.",
  },
  {
    key: "calendar",
    name: "Calendar",
    Icon: CalendarDays,
    description: "List events, create an event or reschedule it.",
  },
  {
    key: "docs",
    name: "Docs",
    Icon: FileText,
    description:
      "Read tabs, create a document or append text. Full replacement is unavailable.",
  },
  {
    key: "sheets",
    name: "Sheets",
    Icon: Sheet,
    description:
      "Read cells, create a spreadsheet, append rows or update a range.",
  },
];
const presets = [
  { name: "Identity only", grants: [] as string[] },
  {
    name: "Mail & file checks",
    grants: ["gmail.profile", "drive.list", "drive.get"],
  },
  {
    name: "Mailbox overview",
    grants: ["gmail.profile", "gmail.inbox", "gmail.metadata"],
  },
  {
    name: "File lookup",
    grants: [
      "drive.list",
      "drive.get",
      "docs.text",
      "sheets.info",
      "sheets.read",
    ],
  },
  { name: "Read calendar", grants: ["calendar.list", "calendar.get"] },
];

export function GoogleClient({ callback }: { callback: string }) {
  const [use, setUse] = useState("interactive");
  return (
    <>
      <label className="span">
        Google client use
        <select
          name="oauth_use"
          value={use}
          onChange={(e) => setUse(e.target.value)}
        >
          <option value="interactive">
            Owner actions · standard web client
          </option>
          <option value="agent">Agent tools · dedicated AI client</option>
        </select>
        <small>
          {use === "agent"
            ? "Create a separate web client in Google Cloud, select “Use this client for an AI-powered agent” and import its JSON. Only approved agent requests can use these tools."
            : "Choose this for your first sign-in and manual checks. Owner access cannot be delegated to agents."}
        </small>
      </label>
      <ClientFields key={use} callback={callback} />
    </>
  );
}

function ClientFields({ callback }: { callback: string }) {
  const id = useRef<HTMLInputElement>(null);
  const secret = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  async function load(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !id.current || !secret.current) return;
    setNotice("");
    setError("");
    id.current.value = "";
    secret.current.value = "";
    if (file.size > 65536) {
      setError("Choose a Google OAuth web client JSON file under 64 KiB.");
      return;
    }
    try {
      const { web } = JSON.parse(await file.text());
      if (
        !web ||
        typeof web.client_id !== "string" ||
        !web.client_id.endsWith(".apps.googleusercontent.com") ||
        typeof web.client_secret !== "string" ||
        !web.client_secret.trim()
      ) {
        setError(
          "Choose a Web application client. Desktop clients and service accounts use different credentials.",
        );
        return;
      }
      if (
        !Array.isArray(web.redirect_uris) ||
        !web.redirect_uris.includes(callback)
      ) {
        setError(
          "The file is missing this exact redirect URI. Add it in Google Cloud and download the client again.",
        );
        return;
      }
      if (!id.current || !secret.current) return;
      id.current.value = web.client_id;
      secret.current.value = web.client_secret;
      setNotice(
        "Web client loaded. The redirect URI matches this installation.",
      );
    } catch {
      setError(
        "Could not read this file. Choose the JSON downloaded for a Google web client.",
      );
    }
  }
  return (
    <>
      <div className="span google-import">
        <label>
          <span>
            <Upload size={15} /> Import web client JSON (optional)
          </span>
          <input type="file" accept=".json,application/json" onChange={load} />
        </label>
        <small>
          The file is read locally. Saving sends only the client ID, secret and
          selected settings to your ADC server.
        </small>
        {notice && <small role="status">{notice}</small>}
        <ErrorLine text={error} />
      </div>
      <label>
        Client ID
        <input name="client_id" ref={id} required autoComplete="off" />
      </label>
      <label>
        Client secret
        <input
          name="client_secret"
          ref={secret}
          type="password"
          required
          autoComplete="off"
        />
      </label>
    </>
  );
}

export function GooglePermissions({
  spec,
  ops,
  update,
  initialAccess = "selected",
}: {
  initialAccess?: "existing" | "selected";
  spec: Spec;
  ops: string[];
  update: (value: string[]) => void;
}) {
  const { project } = useDesk();
  const [library, setLibrary] = useState(initialAccess === "existing");
  const fileReads = ops.some((k) => spec.library_scopes?.[k]);
  const permissions = new Set([
    ...spec.base_scopes,
    ...ops.flatMap((k) =>
      library && spec.library_scopes?.[k]
        ? [spec.library_scopes[k]]
        : spec.operations[k].scopes,
    ),
  ]);
  const base = "https://www.googleapis.com/auth/";
  if (permissions.has(base + "gmail.readonly"))
    permissions.delete(base + "gmail.metadata");
  if (permissions.has(base + "calendar.events"))
    permissions.delete(base + "calendar.events.readonly");
  if (permissions.has(base + "drive.readonly")) {
    for (const item of [
      "drive.metadata.readonly",
      "documents.readonly",
      "spreadsheets.readonly",
    ])
      permissions.delete(base + item);
  }
  const scopes = Array.from(permissions).sort();
  return (
    <fieldset className="ga-permissions">
      <legend>Google permissions</legend>
      <p>
        {project.pilots_only
          ? "Pilot sandbox. Writes are blocked. Select reads or keep identity only."
          : "Choose only what this account needs. Every write requires a separate approval."}
      </p>
      <div className="ga-presets">
        {presets.map((preset) => (
          <button
            type="button"
            key={preset.name}
            aria-pressed={
              ops.length === preset.grants.length &&
              ops.every((k) => preset.grants.includes(k))
            }
            onClick={() => {
              setLibrary(false);
              update([...preset.grants]);
            }}
          >
            {preset.name}
          </button>
        ))}
      </div>
      {fileReads && (
        <label className="ga-file-access">
          File access
          <select
            name="file_access"
            value={library ? "existing" : "selected"}
            onChange={(e) => setLibrary(e.target.value === "existing")}
          >
            <option value="selected">Files granted to this app</option>
            <option value="existing">
              Existing files · expanded read access
            </option>
          </select>
          <small>
            {library
              ? "Google read permissions can cover existing files visible to this account. Writes still require drive.file and ADC approval."
              : "Only files created by or explicitly shared with this app are visible."}
          </small>
        </label>
      )}
      {apps.map(({ key, name, Icon }) => {
        const keys = Object.keys(spec.operations).filter((k) =>
          k.startsWith(key + "."),
        );
        return (
          <details key={key}>
            <summary>
              <Icon size={16} aria-hidden />
              {name}
              <small>
                {keys.filter((k) => ops.includes(k)).length} of {keys.length}
              </small>
            </summary>
            <div className="ga-options">
              {keys.map((k) => (
                <label key={k} className="check">
                  <input
                    type="checkbox"
                    name="operations"
                    value={k}
                    checked={ops.includes(k)}
                    onChange={(e) =>
                      update(
                        e.target.checked
                          ? [...ops, k]
                          : ops.filter((v) => v !== k),
                      )
                    }
                  />
                  <span>
                    {spec.operations[k].description}
                    <small>{k}</small>
                  </span>
                  {spec.operations[k].write && (
                    <small className="ga-write">Write</small>
                  )}
                </label>
              ))}
            </div>
          </details>
        );
      })}
      <div className="ga-grants">
        <strong>
          {ops.length} operations ·{" "}
          {ops.filter((k) => spec.operations[k].write).length} writes
        </strong>
        <small>
          ADC requires owner approval for writes. Check the underlying Google
          permissions before consenting.
        </small>
        {scopes.some((v) => v.endsWith("/drive.file")) && (
          <small>
            Google's drive.file permission includes editing files granted to the
            app. ADC limits use to the operations selected here.
          </small>
        )}
        {scopes.some((v) => v.endsWith("/gmail.readonly")) && (
          <small>
            Google grants read access to the mailbox, including message bodies.
            Use Mailbox overview for metadata only.
          </small>
        )}
        {scopes.includes(base + "gmail.compose") && (
          <small>
            Google's draft permission also covers sending. ADC requires a
            separate send operation and approval.
          </small>
        )}
        {scopes.includes(base + "drive.readonly") && (
          <small>
            Google grants read access across this account's Drive. ADC only
            reads the selected operations. Choose app files above for narrower
            access.
          </small>
        )}
        <details>
          <summary>Requested OAuth scopes ({scopes.length})</summary>
          {scopes.map((scope) => (
            <code key={scope}>{scope}</code>
          ))}
        </details>
      </div>
    </fieldset>
  );
}

type Activity = {
  operation: string;
  last_attempt: number;
  last_success: number | null;
};
type CheckReport = {
  ok: boolean;
  at: number;
  checks: { operation: string; ok: boolean; detail?: string }[];
};
const automaticChecks = ["gmail.profile", "drive.list", "calendar.list"];
const documentReads = ["docs.get", "docs.text"];
const graphChecks = ["mail.list", "drive.list", "calendar.list"];

type Changes = {
  before: string[];
  after: string[];
  added: string[];
  removed: string[];
};
type Review = {
  review: string;
  pilot: boolean;
  operations: Changes;
  scopes: Changes;
  file_access: { before: string | null; after: string | null };
  writes: string[];
};
function Difference({ title, change }: { title: string; change: Changes }) {
  return (
    <section className="ga-diff">
      <h3>{title}</h3>
      {(["added", "removed"] as const).map((key) => (
        <div key={key}>
          <b>{key === "added" ? "Add" : "Remove"}</b>
          <div>
            {change[key].length ? (
              change[key].map((value) => <code key={value}>{value}</code>)
            ) : (
              <small>None</small>
            )}
          </div>
        </div>
      ))}
      <details>
        <summary>Full selection after consent ({change.after.length})</summary>
        {change.after.length ? (
          change.after.map((value) => <code key={value}>{value}</code>)
        ) : (
          <small>Identity only</small>
        )}
      </details>
    </section>
  );
}

function PermissionEditor({ connection: c }: { connection: Connection }) {
  const { catalog, p, project } = useDesk();
  const [ops, choose] = useState<string[]>(c.config.operations || []);
  const [files, setFiles] = useState(c.config.file_access || "selected");
  const [review, setReview] = useState<Review>();
  const spec = catalog.connections[c.provider];
  const available = Object.fromEntries(
    Object.entries(spec.operations).filter(
      ([, op]) => !project.pilots_only || !op.write,
    ),
  );
  const google = c.provider === "google";
  const vendor = google ? "Google" : "Microsoft";
  const path = p + "/connections/" + c.id;
  const account = (
    <p>
      <strong>{project.name}</strong> ·{" "}
      {project.pilots_only
        ? "Pilot sandbox · read only"
        : "Standard project · each write needs approval"}
      <br />
      {c.name} · <strong>{c.identity}</strong> · Owner actions
    </p>
  );
  if (review) {
    return (
      <Form
        key="confirm"
        label={"Continue to " + vendor}
        submit={async () => {
          const { url } = await api<{ url: string }>(
            path + "/workspace-change",
            "POST",
            { review: review.review },
          );
          window.location.assign(url);
        }}
      >
        {account}
        <Difference title="ADC operations" change={review.operations} />
        <Difference title={vendor + " OAuth scopes"} change={review.scopes} />
        {google && (
          <small>
            File access ·{" "}
            {review.file_access.before === "existing"
              ? "Existing files"
              : "App files"}{" "}
            →{" "}
            {review.file_access.after === "existing"
              ? "Existing files"
              : "App files"}
          </small>
        )}
        {google &&
          review.file_access.after === "existing" &&
          review.file_access.before !== "existing" && (
            <div className="notice warn">
              Expanded reads can cover existing files visible to your account.
              Review the listed scopes carefully.
            </div>
          )}
        {review.writes.length > 0 && (
          <div className="notice warn">
            <span>
              Every write requires a separate owner approval. This includes{" "}
              {review.writes.join(", ")}.
            </span>
          </div>
        )}
        <p>
          Choose the same work account at {vendor}. ADC keeps the current
          connection until the account and permissions are verified. Run service
          checks again after consent.
        </p>
        <small>
          Removing an operation limits ADC. Review existing app grants at{" "}
          {vendor} separately. This change grants no access to agents.
        </small>
        <button type="button" onClick={() => setReview(undefined)}>
          Edit selection
        </button>
      </Form>
    );
  }
  return (
    <Form
      key="select"
      label="Review changes"
      submit={async (form) => {
        const file_access =
          val(form, "file_access") === "existing" ? "existing" : "selected";
        setFiles(file_access);
        setReview(
          await api<Review>(path + "/workspace-preview", "POST", {
            operations: ops,
            file_access,
          }),
        );
      }}
    >
      {account}
      {google ? (
        <GooglePermissions
          spec={{ ...spec, operations: available }}
          ops={ops}
          update={choose}
          initialAccess={files}
        />
      ) : (
        <fieldset className="ga-permissions">
          <legend>Microsoft Graph permissions</legend>
          <div className="ga-options">
            {Object.entries(available).map(([name, op]) => (
              <label key={name} className="check">
                <input
                  type="checkbox"
                  name="operations"
                  value={name}
                  checked={ops.includes(name)}
                  onChange={(e) =>
                    choose(
                      e.target.checked
                        ? [...ops, name]
                        : ops.filter((k) => k !== name),
                    )
                  }
                />
                <span>
                  {op.description}
                  <small>
                    {name} · {op.scopes.join(", ")}
                  </small>
                </span>
                {op.write && <small className="ga-write">Write</small>}
              </label>
            ))}
          </div>
          <small>
            Mail.Read can include message bodies. Clear all operations to keep
            only account verification.
          </small>
        </fieldset>
      )}
      <div className="notice">
        Review additions and removals before authorizing. Agent access requires
        a separate application and explicit grants.
      </div>
    </Form>
  );
}

export function OfficeAccess({
  connection: c,
  compact = false,
}: {
  connection: Connection;
  compact?: boolean;
}) {
  const { show, manage } = useDesk();
  if (
    !manage ||
    c.status !== "connected" ||
    !["google", "microsoft"].includes(c.provider) ||
    c.config.oauth_use === "agent"
  )
    return null;
  const ops = c.config.operations || [];
  const checks =
    c.provider === "google"
      ? [...automaticChecks, ...documentReads, "sheets.info", "drive.get"]
      : graphChecks;
  return (
    <>
      {c.boundary === "organization" && (
        <button
          className={!ops.length ? "primary" : undefined}
          onClick={() =>
            show(
              "Review account permissions",
              <PermissionEditor connection={c} />,
              true,
            )
          }
        >
          <ShieldCheck />{" "}
          {ops.length ? "Change permissions" : "Choose permissions"}
        </button>
      )}
      {ops.some((k) => checks.includes(k)) && (
        <button
          onClick={() =>
            show("Check service access", <ServiceCheck connection={c} />)
          }
        >
          <ShieldQuestion /> {compact ? "Check access" : "Check service access"}
        </button>
      )}
    </>
  );
}

function ServiceCheck({ connection }: { connection: Connection }) {
  const { p, refresh, close, notify, show } = useDesk();
  const enabled = connection.config.operations || [];
  const graph = connection.provider === "microsoft";
  const checks = (graph ? graphChecks : automaticChecks).filter((k) =>
    enabled.includes(k),
  );
  const drive = !graph && enabled.includes("drive.get");
  const docs = documentReads.some((k) => enabled.includes(k));
  const sheets = enabled.includes("sheets.info");
  return (
    <Form
      label="Run read-only checks"
      submit={async (form) => {
        const file_id = val(form, "file_id") || undefined;
        const document_id = val(form, "document_id") || undefined;
        const spreadsheet_id = val(form, "spreadsheet_id") || undefined;
        if (!checks.length && !file_id && !document_id && !spreadsheet_id)
          throw new Error("Enter a test file ID to check access.");
        const report = await api<CheckReport>(
          p + "/connections/" + connection.id + "/workspace-check",
          "POST",
          { file_id, document_id, spreadsheet_id },
        );
        refresh();
        if (graph) {
          show(
            "Microsoft service checks",
            <div className="stack">
              <p>
                {connection.name} · {fullTime(report.at)}
              </p>
              {report.checks.map((check) => (
                <div key={check.operation}>
                  <div className="between">
                    <strong>{check.operation}</strong>
                    <Badge value={check.ok ? "passed" : "failed"} />
                  </div>
                  <ErrorLine text={check.detail} />
                </div>
              ))}
              <a className="button" href="#/enterprise" onClick={close}>
                Review enterprise access
              </a>
            </div>,
          );
          return;
        }
        close();
        notify(
          report.ok
            ? "Access checks passed. Review the tested services below."
            : "Some checks failed. Review the affected services below.",
        );
      }}
    >
      {graph ? (
        <p>
          Check <b>{connection.name}</b> as {connection.identity}. Each selected
          list returns at most one object ID. ADC discards the ID and stores the
          check outcome.
        </p>
      ) : (
        <p>
          Check <b>{connection.name}</b> as {connection.identity}. ADC requests
          only the mailbox address, list type or test file ID. It stores the
          check outcome without message bodies, filenames, calendar events or
          file contents.
        </p>
      )}
      {checks.length > 0 && (
        <div className="notice">
          <ShieldCheck />
          <span>{checks.join(" · ")}</span>
        </div>
      )}
      {drive && (
        <label>
          Test Drive file ID
          <input
            name="file_id"
            placeholder="Optional Drive file ID"
            autoComplete="off"
          />
          <small>
            Checks access to this file ID only. A list check cannot verify
            access to an individual file. For an existing file under drive.file,
            use the optional Google Picker companion in the source package with
            the same Google Cloud project first.
          </small>
        </label>
      )}
      {docs && (
        <label>
          Test document ID
          <input
            name="document_id"
            placeholder="Optional Google Docs file ID"
            autoComplete="off"
          />
        </label>
      )}
      {sheets && (
        <label>
          Test spreadsheet ID
          <input
            name="spreadsheet_id"
            placeholder="Optional Google Sheets file ID"
            autoComplete="off"
          />
        </label>
      )}
      {(drive || docs || sheets) && (
        <small>
          Use an accessible test file. Leave its ID empty to skip that check.
        </small>
      )}
    </Form>
  );
}
type Props = {
  items: Connection[];
  create: () => void;
  inspect: (c: Connection) => void;
  operate: (c: Connection, operation: string) => void;
};
export function Workspace({ items, create, inspect, operate }: Props) {
  const { p, catalog, project, me, choose } = useDesk();
  const standard = me.projects.filter(
    (x) => x.pilots_only === false && x.role === "owner",
  );
  const [selected, select] = useState(
    new URLSearchParams(location.hash.split("?")[1]).get("connection") || "",
  );
  const accounts = items.filter(
    (c) => c.provider === "google" && c.status !== "revoked",
  );
  const c = accounts.find((x) => x.id === selected) || accounts[0];
  const spec = catalog.connections.google;
  const { data: proof, error } = useResource<{
    operation_activity: Activity[];
    service_check?: CheckReport;
    renew_by?: number;
  }>(c ? p + "/connections/" + c.id + "/diagnostics" : null);
  const enabled = c?.config.operations || [];
  const agentOnly = c?.config.oauth_use === "agent";
  const writes = enabled.filter((k) => spec.operations[k]?.write);
  return (
    <div className="workspace-layout">
      <Panel
        title="Google Workspace"
        className="ws-main"
        aside={
          <button onClick={create}>
            <Plus /> Add account
          </button>
        }
      >
        <div className="ws-account">
          <div className="ws-policy">
            <strong>{project.name}</strong>
            {project.pilots_only ? (
              <>
                <b>Pilot sandbox · Writes blocked</b>
                <p>
                  To request writes, open a separate standard project as owner,
                  connect an organization account and select individual
                  operations. Pilot grants stay here.
                </p>
                {standard.length ? (
                  <div className="ws-status">
                    {standard.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => {
                          choose(item.id);
                          go("connections?tab=Workspace");
                        }}
                      >
                        Open {item.name} <ArrowUpRight />
                      </button>
                    ))}
                  </div>
                ) : (
                  <small>
                    No standard project available to you as owner on this
                    installation.
                  </small>
                )}
              </>
            ) : (
              <>
                <b>Standard project · Owner approval for every write</b>
                <p>
                  Connect an organization account for work. Select a write
                  operation, then review the exact request in Approvals.
                </p>
              </>
            )}
          </div>
          {c ? (
            <>
              <label>
                Connected account
                <select value={c.id} onChange={(e) => select(e.target.value)}>
                  {accounts.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name} · {item.boundary}
                    </option>
                  ))}
                </select>
              </label>
              <div className="ws-status">
                <Badge value={c.status} />
                <strong>
                  {c.identity ||
                    c.config.expected_identity ||
                    "Awaiting Google consent"}
                </strong>
                <button onClick={() => inspect(c)}>
                  <Settings2 />{" "}
                  {c.status === "connected"
                    ? "Manage access"
                    : "Review & authorize"}
                </button>
              </div>
              <small>
                {c.boundary === "organization"
                  ? "Workspace domain · " + c.config.domain
                  : "Personal Google account"}{" "}
                · {agentOnly ? "Agent tools only" : "Owner actions only"} ·{" "}
                {enabled.length} operations · {writes.length} writes
              </small>
              {c.status === "connected" && !enabled.length && (
                <>
                  <p>
                    Identity verified. No mail or file operations are enabled.{" "}
                    {agentOnly || c.boundary !== "organization"
                      ? "Add a separate connection to select operations."
                      : "Choose permissions to enable services for this work account."}
                  </p>
                </>
              )}
              {agentOnly && c.status === "connected" && enabled.length > 0 && (
                <p>
                  Open Agents to grant individual operations. Each request needs
                  a separate owner decision.
                </p>
              )}
              {c.status === "connected" && !agentOnly && (
                <div className="ws-status ws-permissions">
                  <OfficeAccess connection={c} compact />
                  {proof?.service_check && (
                    <small>
                      Last check · {fullTime(proof.service_check.at)}
                    </small>
                  )}
                </div>
              )}
              {proof?.renew_by && (
                <div className="notice warn">
                  Google reported a time-limited offline grant. Review access
                  before {fullTime(proof.renew_by)}.
                </div>
              )}
              <ErrorLine text={c.diagnostic || error} />
            </>
          ) : (
            <p>
              Connect your organization or a personal Google account. Each
              connection has its own OAuth approval, identity and tool
              permissions.
            </p>
          )}
        </div>
        {apps.map(({ name, key, Icon, description }) => {
          const ops = enabled.filter((k) => k.startsWith(key + "."));
          const successful = proof?.operation_activity
            .filter((row) => ops.includes(row.operation) && row.last_success)
            .sort((a, b) => (b.last_success || 0) - (a.last_success || 0))[0];
          const first = ops.find((k) => !spec.operations[k]?.write) || ops[0];
          const checks =
            proof?.service_check?.checks.filter((row) =>
              ops.includes(row.operation),
            ) || [];
          const unchecked = ops.filter(
            (k) =>
              [
                ...automaticChecks,
                ...documentReads,
                "sheets.info",
                "drive.get",
              ].includes(k) && !checks.some((row) => row.operation === k),
          );
          return (
            <section key={key} className={"ws-row service-" + key}>
              <span className="ws-icon">
                <Icon size={20} />
              </span>
              <div>
                <h3>{name}</h3>
                <p>{description}</p>
                {ops.length > 0 && <small>{ops.join(" · ")}</small>}
                {checks.map((check) =>
                  check.ok ? (
                    <small className="ga-pass" key={check.operation}>
                      <CheckCircle2 size={14} /> {check.operation} · Access
                      check passed
                    </small>
                  ) : (
                    <ErrorLine
                      key={check.operation}
                      text={
                        check.operation +
                        " · Check failed · " +
                        (check.detail || "Review API and account permissions.")
                      }
                    />
                  ),
                )}
                {c?.status === "connected" &&
                  !agentOnly &&
                  !!unchecked.length && (
                    <small>{unchecked.join(" · ")} · Selected, unchecked</small>
                  )}
                {successful?.last_success && (
                  <small className="ga-pass">
                    <CheckCircle2 size={14} /> Past result ·{" "}
                    {successful.operation} succeeded ·{" "}
                    {fullTime(successful.last_success)}
                  </small>
                )}
                {c &&
                  ops.length > 0 &&
                  !successful &&
                  !checks.length &&
                  !unchecked.length &&
                  proof && <small>No successful operations recorded</small>}
              </div>
              {c?.status === "connected" && first && !agentOnly ? (
                <button
                  onClick={() => operate(c, first)}
                  aria-label={"Open " + name + " operations"}
                >
                  Open <ArrowUpRight />
                </button>
              ) : (
                <small>
                  {!c
                    ? "Available"
                    : first
                      ? agentOnly && c.status === "connected"
                        ? "Agent tool"
                        : "Awaiting access"
                      : "Not selected"}
                </small>
              )}
            </section>
          );
        })}
      </Panel>
      <div className="stack">
        <Panel title="Connect an account" className="ws-guide">
          <ol>
            <li>
              <strong>Choose a Google Cloud project</strong>
              <p>
                Configure{" "}
                <a
                  href="https://console.cloud.google.com/auth/branding"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Google Auth Platform
                </a>{" "}
                with the intended audience. For mail and file checks, enable the{" "}
                <a
                  href="https://console.cloud.google.com/apis/enableflow;apiid=gmail.googleapis.com"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Gmail API
                </a>{" "}
                and{" "}
                <a
                  href="https://console.cloud.google.com/apis/enableflow;apiid=drive.googleapis.com"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Drive API
                </a>{" "}
                in that project. Calendar, Docs and Sheets each need their own
                API enabled and operations selected. A service marked “Not
                selected” has no operations on this connection.
              </p>
            </li>
            <li>
              <strong>Create a web client</strong>
              <p>
                In{" "}
                <a
                  href="https://console.cloud.google.com/auth/clients"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Clients
                </a>
                , choose Web application. Add this exact address under
                Authorized redirect URIs. Download the client JSON when you
                create it.
              </p>
              <CopyText text={catalog.oauth_callback} />
            </li>
            <li>
              <strong>Add your work account</strong>
              <p>
                Select Add account, choose organization and enter the verified
                domain and primary email. Import the JSON. Use Identity only to
                verify sign-in without mailbox or file access.
              </p>
            </li>
            <li>
              <strong>Authorize and verify</strong>
              <p>
                Save, select Authorize account and review consent in Google.
                Verify the returned identity. For Mail &amp; file checks, select
                Check access to test the services without reading contents.
              </p>
            </li>
          </ol>
          <div className="ws-timing">
            <strong>Long-term access</strong>
            <p>
              External Google apps in Testing usually issue seven-day refresh
              tokens for Workspace data. Review the app audience and publishing
              status before relying on unattended access.
            </p>
            <a
              href="https://developers.google.com/identity/protocols/oauth2#expiration"
              target="_blank"
              rel="noopener noreferrer"
            >
              Google token lifetime
            </a>
          </div>
          <a
            className="see"
            href="https://support.google.com/cloud/answer/15549257"
            target="_blank"
            rel="noopener noreferrer"
          >
            Google client requirements <ArrowUpRight size={15} />
          </a>
        </Panel>
        <div className="notice">
          <ShieldCheck />{" "}
          <span>
            Use a standard Google client for owner actions. Use a separate
            client registered for AI agents for delegated tools. AI subscription
            sign-ins remain separate.
          </span>
        </div>
        {c && (
          <div className="notice">
            <KeyRound />
            <span>
              {c.boundary === "organization" && !agentOnly
                ? "Use Change permissions to review additions and removals for this account. Use a new connection for a different identity."
                : "Use a separate connection to change the operations for this client."}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
