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
    description: "Inspect mailbox details, search messages or request a send.",
  },
  {
    key: "drive",
    name: "Drive",
    Icon: Cloud,
    description: "Find files, inspect versions or read small text files.",
  },
  {
    key: "calendar",
    name: "Calendar",
    Icon: CalendarDays,
    description: "Read a time window or request an event change.",
  },
  {
    key: "docs",
    name: "Docs",
    Icon: FileText,
    description: "Read document tabs or request an edit to a specific tab.",
  },
  {
    key: "sheets",
    name: "Sheets",
    Icon: Sheet,
    description:
      "Inspect tabs, read cells or request literal values in a range.",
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
}: {
  spec: Spec;
  ops: string[];
  update: (value: string[]) => void;
}) {
  const [library, setLibrary] = useState(false);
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
        Choose only what this account needs. Start with an identity check or a
        small set of reads.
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

function ReadConsent({ connection: c }: { connection: Connection }) {
  const { catalog, p } = useDesk();
  const [ops, choose] = useState<string[]>([]);
  const spec = catalog.connections[c.provider];
  const read = Object.fromEntries(
    Object.entries(spec.operations).filter(([, op]) => !op.write),
  );
  const google = c.provider === "google";
  const vendor = google ? "Google" : "Microsoft";
  return (
    <Form
      label={"Continue to " + vendor}
      disabled={!ops.length}
      submit={async (form) => {
        const { url } = await api<{ url: string }>(
          p + "/connections/" + c.id + "/workspace-consent",
          "POST",
          {
            operations: ops,
            file_access: val(form, "file_access") || "selected",
          },
        );
        window.location.assign(url);
      }}
    >
      <p>
        Request read access for <b>{c.identity}</b> on <b>{c.name}</b>. Choose
        the same work account at {vendor}. ADC keeps the current connection
        until the account and all requested permissions match.
      </p>
      {google ? (
        <GooglePermissions
          spec={{ ...spec, operations: read }}
          ops={ops}
          update={choose}
        />
      ) : (
        <>
          <fieldset className="ga-permissions">
            <legend>Microsoft Graph read permissions</legend>
            <div className="ga-options">
              {Object.entries(read).map(([name, op]) => (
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
                          : ops.filter((v) => v !== name),
                      )
                    }
                  />
                  <span>
                    {op.description}
                    <small>
                      {name} · {op.scopes.join(", ")}
                    </small>
                  </span>
                </label>
              ))}
            </div>
            <small>
              {Array.from(
                new Set([
                  ...spec.base_scopes,
                  ...ops.flatMap((k) => read[k].scopes),
                ]),
              ).join(" · ")}
            </small>
          </fieldset>
          <small>
            Mail.Read also grants access to message bodies at Microsoft. Choose
            only the operations ADC should offer.
          </small>
        </>
      )}
      <div className="notice">
        Only you can request these reads. Agent access requires a separate
        application and explicit grants.
      </div>
    </Form>
  );
}

export function OfficeAccess({ connection: c }: { connection: Connection }) {
  const { show, manage } = useDesk();
  if (
    !manage ||
    c.status !== "connected" ||
    !["google", "microsoft"].includes(c.provider) ||
    c.config.oauth_use === "agent"
  )
    return null;
  const ops = c.config.operations || [];
  if (!ops.length && c.boundary === "organization") {
    return (
      <button
        className="primary"
        onClick={() =>
          show("Choose read access", <ReadConsent connection={c} />, true)
        }
      >
        <ShieldCheck /> Choose read access
      </button>
    );
  }
  const checks =
    c.provider === "google"
      ? [...automaticChecks, ...documentReads, "sheets.info"]
      : graphChecks;
  return ops.some((k) => checks.includes(k)) ? (
    <button
      onClick={() =>
        show("Check service access", <ServiceCheck connection={c} />)
      }
    >
      <ShieldQuestion /> Check service access
    </button>
  ) : null;
}

function ServiceCheck({ connection }: { connection: Connection }) {
  const { p, refresh, close, notify, show } = useDesk();
  const enabled = connection.config.operations || [];
  const graph = connection.provider === "microsoft";
  const checks = (graph ? graphChecks : automaticChecks).filter((k) =>
    enabled.includes(k),
  );
  const docs = documentReads.some((k) => enabled.includes(k));
  const sheets = enabled.includes("sheets.info");
  return (
    <Form
      label="Run read-only checks"
      submit={async (form) => {
        const document_id = val(form, "document_id") || undefined;
        const spreadsheet_id = val(form, "spreadsheet_id") || undefined;
        if (!checks.length && !document_id && !spreadsheet_id)
          throw new Error("Enter a test file ID to check access.");
        const report = await api<CheckReport>(
          p + "/connections/" + connection.id + "/workspace-check",
          "POST",
          { document_id, spreadsheet_id },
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
      {(docs || sheets) && (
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
  const { p, catalog, show } = useDesk();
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
  }>(c ? p + "/connections/" + c.id + "/diagnostics" : null);
  const enabled = c?.config.operations || [];
  const agentOnly = c?.config.oauth_use === "agent";
  const writes = enabled.filter((k) => spec.operations[k]?.write);
  const checkable = [...automaticChecks, ...documentReads, "sheets.info"].some(
    (k) => enabled.includes(k),
  );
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
                      : "Choose read access to enable services for this work account."}
                  </p>
                  <div className="ws-status">
                    <OfficeAccess connection={c} />
                  </div>
                </>
              )}
              {agentOnly && c.status === "connected" && enabled.length > 0 && (
                <p>
                  Open Agents to grant individual operations. Each request needs
                  a separate owner decision.
                </p>
              )}
              {c.status === "connected" && !agentOnly && checkable && (
                <div className="ws-status">
                  <button
                    onClick={() =>
                      show(
                        "Check Workspace access",
                        <ServiceCheck connection={c} />,
                      )
                    }
                  >
                    <ShieldQuestion /> Check access
                  </button>
                  {proof?.service_check && (
                    <small>
                      Last check · {fullTime(proof.service_check.at)}
                    </small>
                  )}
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
          const check = proof?.service_check?.checks.find((row) =>
            ops.includes(row.operation),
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
                {check?.ok && (
                  <small className="ga-pass">
                    <CheckCircle2 size={14} /> {check.operation} · Access check
                    passed
                  </small>
                )}
                {check && !check.ok && (
                  <ErrorLine text={check.operation + " · " + check.detail} />
                )}
                {successful?.last_success && (
                  <small className="ga-pass">
                    <CheckCircle2 size={14} /> {successful.operation} succeeded
                    · {fullTime(successful.last_success)}
                  </small>
                )}
                {c && ops.length > 0 && !successful && !check && proof && (
                  <small>No successful operations recorded</small>
                )}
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
                in that project.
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
              To change permissions, create a new connection and verify it
              before retiring the old grant.
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
