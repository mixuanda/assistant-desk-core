import { DeliveryPolicy } from "./DeliveryPolicy";
import { ReceiptPermission } from "./ReceiptPermission";
import { useState } from "react";
import { McpSetup } from "./McpSetup";
import {
  GoogleClient,
  GooglePermissions,
  Workspace,
  OfficeAccess,
} from "./Workspace";
import { WorkspaceResult } from "./WorkspaceResult";
import { ReplyCheck } from "./ReplyCheck";
import {
  ArrowUpRight,
  ChevronRight,
  ExternalLink,
  Link2,
  Plus,
  RadioTower,
  RefreshCw,
  Unplug,
} from "lucide-react";
import {
  age,
  api,
  Avatar,
  Badge,
  Confirm,
  CopyText,
  Empty,
  ErrorLine,
  Form,
  fullTime,
  Heading,
  Json,
  KeyValues,
  list,
  message,
  nameOf,
  Panel,
  requestId,
  Reveal,
  short,
  split,
  Tabs,
  titleCase,
  useDesk,
  usePaged,
  useResource,
  val,
  Wait,
} from "./ui";
import type {
  Action,
  Connection,
  Delivery,
  Incoming,
  ReplyReport,
  Subscription,
} from "./types";

export function ConnectionForm({
  initialProvider = "google",
}: {
  initialProvider?: string;
}) {
  const { catalog, p, overview, refresh, show, notify, project } = useDesk();
  const pilot = project.pilots_only;
  const [provider, change] = useState(initialProvider),
    [auth, authenticate] = useState(
      catalog.connections[initialProvider].auth[0],
    ),
    [boundary, setBoundary] = useState("organization");
  const [ops, update] = useState<string[]>([]);
  const selected = catalog.connections[provider];
  const spec = pilot
    ? {
        ...selected,
        operations: Object.fromEntries(
          Object.entries(selected.operations).filter(
            ([, entry]) => !entry.write,
          ),
        ),
      }
    : selected;
  const scopes = Array.from(
    new Set([
      ...spec.base_scopes,
      ...ops.flatMap((k) => spec.operations[k].scopes),
    ]),
  );
  const { data: members } = useResource<
    { id: string; name: string; role: string }[]
  >(p + "/members");
  return (
    <Form
      label="Save connection"
      submit={async (f) => {
        const config: Record<string, unknown> = {
          operations: list(f, "operations"),
        };
        for (const field of [
          ...spec.config_fields,
          "expected_identity",
          "route_agent",
        ])
          if (val(f, field)) config[field] = val(f, field);
        if (f.has("writeback")) config.writeback = true;
        const secrets = Object.fromEntries(
          spec.requirements[auth].map((k) => [k, val(f, k)]),
        );
        const record = await api<Connection>(p + "/connections", "POST", {
          name: val(f, "name"),
          provider,
          boundary,
          auth,
          config,
          secrets,
        });
        refresh();
        notify("Connection saved. Verify the identity before use.");
        show(record.name, <Connect initial={record} />);
      }}
    >
      <div className="fields">
        <label>
          Provider
          <select
            value={provider}
            onChange={(e) => {
              const k = e.target.value;
              change(k);
              authenticate(catalog.connections[k].auth[0]);
              update([]);
            }}
          >
            {Object.entries(catalog.connections).map(([k, s]) => (
              <option key={k} value={k}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Connection name
          <input
            name="name"
            required
            placeholder={
              provider === "google"
                ? "e.g. Work identity"
                : "e.g. Operations bot"
            }
          />
          {provider === "google" && (
            <small>Use a unique connection name.</small>
          )}
        </label>
        <label>
          Boundary
          <select
            value={boundary}
            onChange={(e) => setBoundary(e.target.value)}
          >
            <option>organization</option>
            {!pilot && <option>personal</option>}
          </select>
        </label>
        <label>
          Authentication
          <select value={auth} onChange={(e) => authenticate(e.target.value)}>
            {spec.auth.map((v) => (
              <option key={v} value={v}>
                {v === "oauth" ? "OAuth 2.0" : titleCase(v)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="notice">
        {spec.protocol} · {spec.note}
      </div>
      {auth === "oauth" && (
        <div>
          <small>Register this exact OAuth callback</small>
          <CopyText text={catalog.oauth_callback} />
        </div>
      )}
      <div className="fields" key={provider + auth}>
        {provider === "google" ? (
          <GoogleClient callback={catalog.oauth_callback} />
        ) : (
          spec.requirements[auth].map((k) => (
            <label key={k} className={k === "private_key" ? "span" : ""}>
              {titleCase(k)}
              {k === "private_key" ? (
                <textarea name={k} required rows={4} autoComplete="off" />
              ) : (
                <input
                  type={
                    ["client_id", "app_id", "installation_id"].includes(k)
                      ? "text"
                      : "password"
                  }
                  name={k}
                  autoComplete="off"
                  required
                />
              )}
            </label>
          ))
        )}
        {provider === "microsoft" && (
          <label className="span">
            Microsoft application use
            <select name="oauth_use">
              <option value="interactive">Owner actions only</option>
              <option value="agent">Agent tools only</option>
            </select>
            <small>
              Use a separate Entra application ID for each purpose. Agent access
              requires a separate grant and owner approval.
            </small>
          </label>
        )}
        {spec.config_fields
          .filter(
            (k) => k !== "receipt_agent" || ops.includes("receipt.reaction"),
          )
          .filter((k) => k !== "file_access" && k !== "oauth_use")
          .filter(
            (k) =>
              !["author_agent", "issue_reviewer"].includes(k) ||
              ops.includes("issue.create"),
          )
          .filter(
            (k) =>
              !(k === "domain" || k === "tenant") ||
              boundary === "organization",
          )
          .map((k) => (
            <label key={k}>
              {k === "receipt_agent" ? "已阅回执身份" : titleCase(k)}
              {["author_agent", "issue_reviewer", "receipt_agent"].includes(
                k,
              ) ? (
                <select name={k} required key={k + boundary}>
                  <option value="">
                    {k === "receipt_agent"
                      ? "选择独立的收件身份"
                      : k === "author_agent"
                        ? "Select original app identity"
                        : "Select a different coordinator"}
                  </option>
                  {overview.agents
                    .filter(
                      (a) =>
                        a.enabled &&
                        a.boundary === boundary &&
                        (k === "receipt_agent"
                          ? a.permissions.includes("tools") &&
                            a.permissions.includes("inbox")
                          : k === "author_agent"
                            ? a.permissions.includes("tools")
                            : a.role === "coordinator" &&
                              a.permissions.includes("read") &&
                              a.permissions.includes("approve")),
                    )
                    .map((a) => (
                      <option value={a.id} key={a.id}>
                        {a.name}
                      </option>
                    ))}
                </select>
              ) : k === "reviewer_user" ? (
                <select name={k}>
                  <option value="">Optional ADC reviewer</option>
                  {members
                    ?.filter((v) => ["reviewer", "owner"].includes(v.role))
                    .map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.name}
                      </option>
                    ))}
                </select>
              ) : (
                <input
                  name={k}
                  required={
                    ["domain", "tenant", "repository"].includes(k) ||
                    (k === "team" &&
                      ops.some(
                        (o) => o === "issue.create" || o === "issue.search",
                      ))
                  }
                  placeholder={
                    k === "repository"
                      ? "owner/repository"
                      : k === "domain"
                        ? "example.org"
                        : k === "tenant"
                          ? "Tenant ID"
                          : k === "reviewer_id"
                            ? "Slack user ID (optional)"
                            : "Optional"
                  }
                />
              )}
            </label>
          ))}
        <label>
          Expected identity
          <input
            key={provider}
            type={provider === "google" ? "email" : "text"}
            name="expected_identity"
            placeholder={
              provider === "google"
                ? "Primary email address (optional)"
                : "Optional identity pin"
            }
          />
        </label>
      </div>
      {provider === "google" ? (
        <GooglePermissions spec={spec} ops={ops} update={update} />
      ) : (
        !!Object.keys(spec.operations).length && (
          <fieldset>
            <legend>Permitted operations</legend>
            {ops.includes("receipt.reaction") && (
              <p>
                仅限组织中固定的 Slack
                机器人和频道。指定身份先签收背景消息，逐笔审批后才能在原消息标记已阅。不能替代文字接单。
              </p>
            )}
            {ops.includes("issue.create") && (
              <p className="notice">
                Use a dedicated Linear app for the selected author. Select
                issue.search and grant both operations to that agent. The
                coordinator reviews the matching issues and draft. The owner
                approves each write.
              </p>
            )}
            <div className="checks scroll">
              {Object.entries(spec.operations).map(([k, v]) => (
                <label key={k} title={v.description}>
                  <input
                    type="checkbox"
                    name="operations"
                    value={k}
                    checked={ops.includes(k)}
                    onChange={(e) =>
                      update(
                        e.target.checked
                          ? [...ops, k]
                          : ops.filter((x) => x !== k),
                      )
                    }
                  />
                  {k}
                  {v.write && <small>Write</small>}
                </label>
              ))}
            </div>
            <small>
              Writes require owner approval.{" "}
              {scopes.length
                ? "Requested scopes: " + scopes.join(", ")
                : "No optional grants."}
            </small>
          </fieldset>
        )
      )}
      {spec.inbound && !pilot && (
        <fieldset>
          <legend>Native events</legend>
          <label>
            Automatic route
            <select name="route_agent">
              <option value="">Keep in the inbox for manual routing</option>
              {overview.agents
                .filter(
                  (a) =>
                    a.enabled &&
                    a.permissions.includes("execute") &&
                    a.boundary === boundary,
                )
                .map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
            </select>
          </label>
          {spec.automatic_reply && (
            <label className="check">
              <input
                type="checkbox"
                name="writeback"
                disabled={!ops.includes(spec.automatic_reply)}
              />
              Request a reply after completion · requires {spec.automatic_reply}
            </label>
          )}
          <small>
            Requires project automation and the corresponding write grant. The
            inbox remains available without automation.
          </small>
        </fieldset>
      )}
    </Form>
  );
}
function ReviewedRouting({ connection: c }: { connection: Connection }) {
  const { p, refresh, notify, overview } = useDesk();
  const preset = c.config.reviewed_route;
  const url = p + "/connections/" + c.id + "/routing";
  const member = (key: string) =>
    overview.agents.find((a) => a.id === key)?.name || "待核对";
  if (preset)
    return (
      <details open>
        <summary>原生会话已启用交付复核</summary>
        <KeyValues
          items={{
            执行端: member(preset.agent_id),
            最终签核: member(preset.lead_id),
            验收要求: preset.criteria,
            原会话回复: c.config.writeback ? "另行审批" : "关闭",
          }}
        />
        <small>
          本人批准开工后，由两个独立服务复核同一版本，再交协调者签核。关闭后，新请求只进入收件箱。原有任务保留复核要求。
        </small>
        <Form
          label="关闭复核派单，改为仅收件"
          submit={async () => {
            await api(url, "PUT", { close_reviewed_route: true });
            refresh();
            notify("已改为仅收件");
          }}
        >
          <label className="check">
            <input type="checkbox" required />
            确认关闭，并撤回尚未发送的收件授权
          </label>
        </Form>
      </details>
    );
  const people = overview.agents.filter(
    (a) =>
      a.enabled && a.boundary === "organization" && a.adapter === "external",
  );
  const executors = people.filter(
    (a) => a.role === "executor" && a.permissions.includes("execute"),
  );
  const leads = people.filter(
    (a) =>
      a.role === "coordinator" &&
      a.permissions.includes("approve") &&
      a.permissions.includes("read"),
  );
  const canReply = c.config.operations?.includes("session.response");
  return (
    <details>
      <summary>为原生会话设置交付复核</summary>
      <small>
        限已核实的组织应用和团队。保存后替换本连接的普通自动派单，仅对新会话生效。开工须本人批准。交付需两个独立服务复核同一版本，再由指定协调者签核。
      </small>
      <Form
        label="保存复核派单"
        submit={async (f) => {
          await api(url, "PUT", {
            reviewed_route: {
              agent_id: val(f, "executor"),
              lead_id: val(f, "lead"),
              criteria: val(f, "criteria"),
            },
            writeback: f.has("reply"),
          });
          refresh();
          notify("已保存交付复核要求");
        }}
      >
        <label>
          执行端
          <select name="executor" required defaultValue="">
            <option value="">选择组织执行端</option>
            {executors.map((a) => (
              <option value={a.id} key={a.id}>
                {a.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          签核协调者
          <select name="lead" required defaultValue="">
            <option value="">选择独立签核人</option>
            {leads.map((a) => (
              <option value={a.id} key={a.id}>
                {a.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          验收要求
          <textarea
            required
            name="criteria"
            maxLength={512}
            placeholder="写明该团队的共同验收要求，请勿填写密钥或个人资料。"
          />
        </label>
        {canReply ? (
          <label className="check">
            <input name="reply" required type="checkbox" />
            签核后另行审批原会话回复
          </label>
        ) : (
          <small>仅收件连接不回写最终结果。</small>
        )}
        <small>
          需要已验证的执行权限、签核权限及两种独立复核服务。设置不会启用项目自动化或授权外发。若需要限时收件，请另行核准。
        </small>
      </Form>
    </details>
  );
}

export function Connect({ initial }: { initial: Connection }) {
  const { catalog, p, refresh, show, notify, overview } = useDesk();
  const { data } = useResource<Connection[]>(p + "/connections");
  const c = data?.find((x) => x.id === initial.id) || initial;
  const spec = catalog.connections[c.provider];
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const path = p + "/connections/" + c.id;
  const { data: proof } = useResource<{
    renew_by?: number;
    last_signed_event?: { at: number; kind: string };
    last_successful_operation?: { updated_at: number; operation: string };
    last_writeback?: { status: string };
    last_reply_check?: ReplyReport;
  }>(path + "/diagnostics");
  async function verify(oauth: boolean) {
    setBusy(true);
    setError("");
    try {
      if (oauth) {
        const data = await api<{ url: string }>(path + "/authorize", "POST");
        window.location.assign(data.url);
      } else {
        await api(path + "/test", "POST");
        notify(
          c.provider === "webhook"
            ? "Signature configuration valid"
            : "Identity check passed",
        );
      }
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
      refresh();
    }
  }
  return (
    <div className="stack">
      <div className="between">
        <h3>{spec.name}</h3>
        <Badge value={c.status} />
      </div>
      <CopyText text={c.id} />
      <OfficeAccess connection={c} />
      <KeyValues
        items={{
          Identity: c.identity,
          Boundary: c.boundary,
          Authentication: c.auth,
          ...(["google", "microsoft"].includes(c.provider)
            ? {
                "OAuth client use":
                  c.config.oauth_use === "agent"
                    ? "Agent tools only"
                    : "Owner actions only",
              }
            : {}),
          Protocol: spec.protocol,
          "Last check": fullTime(c.tested_at),
          ...(c.provider === "google" || c.provider === "microsoft"
            ? {
                "Access token expiry": fullTime(c.expires_at),
                ...(c.provider === "google"
                  ? {
                      "Offline grant expiry": proof?.renew_by
                        ? fullTime(proof.renew_by)
                        : "Not reported by Google",
                    }
                  : {}),
              }
            : { "Credential expiry": fullTime(c.expires_at) }),
          "Outbound operations": c.config.operations?.join(", ") || "None",
          ...(c.config.author_agent
            ? {
                "Issue author": nameOf(overview.agents, c.config.author_agent),
                "Issue coordinator": nameOf(
                  overview.agents,
                  c.config.issue_reviewer,
                ),
              }
            : {}),
          "Inbound events": spec.inbound
            ? "Signed callback · verify with a real event"
            : "No native wake-up configured",
        }}
      />
      <div className="notice">{spec.note}</div>
      {["google", "microsoft"].includes(c.provider) && (
        <small>
          ADC attempts renewal on use before the access token expires. An
          expired or revoked offline grant requires a new sign-in.
        </small>
      )}
      {c.callback && (
        <div>
          <small>Signed event callback</small>
          <CopyText text={c.callback} />
        </div>
      )}
      {c.auth === "oauth" && (
        <div>
          <small>OAuth callback</small>
          <CopyText text={catalog.oauth_callback} />
        </div>
      )}
      <details>
        <summary>Direction checks & evidence</summary>
        <KeyValues
          items={{
            "Last signed event": proof?.last_signed_event
              ? proof.last_signed_event.kind +
                " · " +
                fullTime(proof.last_signed_event.at)
              : spec.inbound
                ? "Unknown"
                : "Unavailable",
            "Last successful operation": proof?.last_successful_operation
              ? proof.last_successful_operation.operation +
                " · " +
                fullTime(proof.last_successful_operation.updated_at)
              : "Unknown",
            "Latest writeback": proof?.last_writeback?.status,
            ...(proof?.last_reply_check
              ? {
                  "Last readback":
                    titleCase(proof.last_reply_check.state) +
                    " · " +
                    fullTime(proof.last_reply_check.at),
                }
              : {}),
          }}
        />
        <small>
          Identity checks do not confirm provider operations or native wake-up.
        </small>
        {proof && <Json value={proof} />}
      </details>
      {c.provider === "linear" &&
        c.boundary === "organization" &&
        c.status === "connected" && <ReceiptPermission connection={c} />}
      {c.provider === "linear" &&
        c.boundary === "organization" &&
        c.status === "connected" &&
        (c.config.reviewed_route ||
          c.config.operations?.includes("session.progress")) && (
          <ReviewedRouting connection={c} />
        )}
      {spec.inbound && c.status !== "revoked" && !c.config.reviewed_route && (
        <details>
          <summary>Configure automatic route</summary>
          <Form
            label="Save routing"
            submit={async (f) => {
              await api(path + "/routing", "PUT", {
                route_agent: val(f, "agent") || null,
                writeback: f.has("writeback"),
              });
              refresh();
              notify("Routing updated");
            }}
          >
            <label>
              Route new requests to
              <select name="agent" defaultValue={c.config.route_agent || ""}>
                <option value="">Keep in the inbox</option>
                {overview.agents
                  .filter(
                    (a) =>
                      a.enabled &&
                      a.permissions.includes("execute") &&
                      a.boundary === c.boundary,
                  )
                  .map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
              </select>
            </label>
            {spec.automatic_reply && (
              <label className="check">
                <input
                  name="writeback"
                  type="checkbox"
                  defaultChecked={c.config.writeback}
                />
                Request an approved reply on the original thread
              </label>
            )}
            <small>
              Applies to future events only. Project automation and a verified
              connection are required. Clear reply when switching to manual
              routing.
            </small>
          </Form>
        </details>
      )}
      <details>
        <summary>Scopes & routing</summary>
        <Json value={{ scopes: c.scopes, settings: c.config }} />
      </details>
      <ErrorLine text={error || c.diagnostic} />
      {c.status !== "revoked" && (
        <>
          {c.auth === "oauth" && (
            <button
              disabled={busy}
              className="primary"
              onClick={() => verify(true)}
            >
              <ExternalLink />
              Authorize account
            </button>
          )}
          <button
            disabled={busy}
            className={c.auth !== "oauth" ? "primary" : ""}
            onClick={() => verify(false)}
          >
            <RefreshCw />
            {busy ? "Checking…" : "Test connection"}
          </button>
          {c.status === "connected" &&
            c.config.oauth_use !== "agent" &&
            c.config.operations?.some(
              (k) => !["issue.create", "receipt.reaction"].includes(k),
            ) && (
              <button
                onClick={() =>
                  show("Run an operation", <OperationForm connection={c} />)
                }
              >
                <ArrowUpRight />
                Run an operation
              </button>
            )}
          <button
            className="text-danger"
            onClick={() =>
              show(
                "Revoke " + c.name,
                <Confirm
                  path={path}
                  method="DELETE"
                  text="Remove local credentials and cancel outstanding requests that have not started. Revoke the application at the provider separately."
                  danger
                  label="Revoke locally"
                />,
              )
            }
          >
            <Unplug />
            Revoke locally
          </button>
        </>
      )}
    </div>
  );
}

function OperationForm({
  connection: c,
  initial,
  defaults,
}: {
  connection: Connection;
  initial?: string;
  defaults?: Record<string, string>;
}) {
  const { p, refresh, catalog, show } = useDesk();
  const [op, setOp] = useState(
      initial ||
        c.config.operations!.find(
          (k) => !["issue.create", "receipt.reaction"].includes(k),
        )!,
    ),
    [key] = useState(requestId);
  const spec = catalog.connections[c.provider].operations[op];
  const choices = c.config.operations?.filter(
    (k) =>
      !["issue.create", "receipt.reaction"].includes(k) &&
      (!initial ||
        c.provider !== "google" ||
        k.split(".")[0] === initial.split(".")[0]),
  );
  return (
    <Form
      label={spec.write ? "Request approval" : "Queue read"}
      submit={async (f) => {
        const params: Record<string, unknown> = {};
        for (const k of [...spec.required, ...spec.optional])
          if (val(f, k))
            params[k] =
              k === "values"
                ? JSON.parse(val(f, k))
                : ["text", "description"].includes(k)
                  ? String(f.get(k))
                  : val(f, k);
        const action = await api<Action>(
          p + "/connections/" + c.id + "/actions",
          "POST",
          { operation: op, params },
          key,
        );
        refresh();
        show(
          "Operation receipt",
          <ActionData id={action.id} connection={c} />,
          true,
        );
      }}
    >
      <label>
        Operation
        <select value={op} onChange={(e) => setOp(e.target.value)}>
          {choices?.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
      </label>
      <div className="notice">
        {spec.description} ·{" "}
        {spec.write ? "Requires owner approval" : "Read only"} · {c.identity}
      </div>
      {op === "drive.update" && (
        <div className="notice warn">
          <span>
            Replace the full contents of one existing text/plain file (up to 128
            KiB). Use the ID and version from drive.get. Only proceed with
            exclusive editing. Drive cannot guarantee atomic conflict detection.
            ADC checks the version before upload and verifies the original ID,
            new version and content checksum afterwards.
          </span>
        </div>
      )}
      <div className="stack" key={op}>
        {[...spec.required, ...spec.optional].map((k) => (
          <label key={k}>
            {op === "drive.update" && k === "text"
              ? "Full replacement text"
              : titleCase(k)}
            {spec.optional.includes(k) &&
              k !== "conflict_mode" &&
              " (optional)"}
            {k === "conflict_mode" ? (
              <select name="conflict_mode" defaultValue="require_etag">
                <option value="require_etag">
                  Stop if Drive omits a strong ETag
                </option>
                <option value="single_writer">
                  Exclusive editing confirmed · allow missing ETag
                </option>
              </select>
            ) : ["text", "values", "description"].includes(k) ? (
              <textarea
                name={k}
                rows={4}
                placeholder={k === "values" ? '[["A", "B"]]' : ""}
                required={spec.required.includes(k)}
              />
            ) : (
              <input
                name={k}
                defaultValue={op === initial ? defaults?.[k] : ""}
                placeholder={
                  k === "query" && op === "drive.list"
                    ? "name contains 'Sample' and trashed = false"
                    : k === "query" && op === "gmail.list"
                      ? "label:adc-test newer_than:7d"
                      : ["start", "end", "after", "before"].includes(k)
                        ? "ISO-8601 with timezone"
                        : k === "range"
                          ? "Sheet1!A1:D10"
                          : k === "tab"
                            ? "Document tab ID"
                            : ""
                }
                required={spec.required.includes(k)}
              />
            )}
          </label>
        ))}
      </div>
    </Form>
  );
}
function waitingForResult(action: Action) {
  return ["queued", "sending"].includes(action.status);
}
export function ActionData({
  id,
  connection,
}: {
  id: string;
  connection?: Connection;
}) {
  const { p, close, refresh, notify, show } = useDesk();
  const { data: a, error } = useResource<Action>(
    p + "/actions/" + id,
    waitingForResult,
  );
  if (!a) return <Wait error={error} />;
  return (
    <div className="stack">
      <div className="between">
        <b>{a.operation}</b>
        <Badge value={a.status} />
      </div>
      <CopyText text={id} />
      {a.reply_check && (
        <ReplyCheck key={a.id} action={a} info={a.reply_check} />
      )}
      {a.status === "succeeded" && (a.read_only || a.reply_check) ? (
        <details>
          <summary>Request parameters</summary>
          <Json value={a.params} />
        </details>
      ) : (
        <Json value={a.params} />
      )}
      {a.result &&
        (connection?.provider === "google" &&
        connection.id === a.connection_id &&
        a.status === "succeeded" ? (
          <WorkspaceResult
            action={a}
            connection={connection}
            open={(operation, params) =>
              show(
                operation === "drive.update"
                  ? "Review file replacement"
                  : "Review read request",
                <OperationForm
                  connection={connection}
                  initial={operation}
                  defaults={params}
                />,
              )
            }
          />
        ) : a.reply_check ? (
          <details>
            <summary>Original provider receipt</summary>
            <Json value={a.result} />
          </details>
        ) : (
          <Json value={a.result} />
        ))}
      <ErrorLine text={a.error} />
      {a.read_only &&
        !a.grant_id &&
        ["uncertain", "failed"].includes(a.status) &&
        connection?.status === "connected" &&
        connection.config.oauth_use !== "agent" &&
        connection.id === a.connection_id &&
        connection.config.operations?.includes(a.operation) && (
          <button
            onClick={() =>
              show(
                "Review read request",
                <OperationForm
                  connection={connection}
                  initial={a.operation}
                  defaults={Object.fromEntries(
                    Object.entries(a.params || {}).filter(
                      ([, v]) => typeof v === "string",
                    ),
                  )}
                />,
              )
            }
          >
            Review and request again
          </button>
        )}
      {!a.read_only && ["uncertain", "failed"].includes(a.status) && (
        <Form
          label="Record reconciliation"
          submit={async (form) => {
            await api(p + "/actions/" + id + "/reconcile", "POST", {
              outcome: val(form, "outcome"),
              evidence: val(form, "evidence"),
            });
            refresh();
            close();
            notify("Reconciliation recorded");
          }}
        >
          <div className="notice warn">
            Verify the outcome at the provider first. Recording a decision does
            not send the request again.
          </div>
          <label>
            Observed status
            <select name="outcome" required>
              <option value="">Choose an outcome</option>
              <option value="confirmed">Applied by the provider</option>
              <option value="not_applied">Not applied</option>
            </select>
          </label>
          <label>
            Evidence
            <textarea
              name="evidence"
              required
              placeholder="Provider reference or investigation notes"
            />
          </label>
        </Form>
      )}
      {a.status === "awaiting_approval" && (
        <a href="#/approvals" className="button primary" onClick={close}>
          Review approval
        </a>
      )}
    </div>
  );
}
function RouteReply() {
  const [on, set] = useState(false);
  return (
    <>
      <label className="check">
        <input
          type="checkbox"
          name="writeback"
          checked={on}
          onChange={(e) => set(e.target.checked)}
        />
        Request a reply on the original thread
      </label>
      {on && (
        <details className="plan-disclosure">
          <summary>Coordinate three replies for a complex request</summary>
          <div className="stack">
            <small>
              Providing an understanding here holds new execution until the
              acknowledgment and plan are approved, sent and read back. Leave it
              empty for the standard reply.
            </small>
            <label>
              What did the requester ask for?
              <textarea name="understanding" rows={3} maxLength={2000} />
            </label>
          </div>
        </details>
      )}
    </>
  );
}

function IncomingData({
  event: entry,
  connection,
}: {
  event: Incoming;
  connection: Connection;
}) {
  const { p, overview, close, refresh, notify, show } = useDesk();
  const { data: event, error } = useResource<Incoming>(
    p + "/incoming/" + entry.id,
  );
  if (!event) return <Wait error={error} />;
  const source = event.source_json as {
    input_incomplete?: boolean;
    superseded?: boolean;
    missing_scope?: boolean;
  } | null;
  const holdReason = source?.superseded
    ? "The original comment changed or was removed. Review the latest source."
    : source?.missing_scope
      ? "Issue details are unavailable to this connection. Do not dispatch from the title alone."
      : source?.input_incomplete
        ? "The original exceeds the intake limit. Work is on hold until complete instructions are available."
        : null;
  const incomplete = Boolean(holdReason);
  const canCorrect =
    !incomplete && ["context", "pending", "reviewed"].includes(event.status);
  const canRespond = !incomplete && event.status === "pending";
  const clock = event.first_action_check?.first_activity;
  const duration = (ms?: number | null) =>
    ms == null ? "Unknown" : (ms / 1000).toFixed(3) + " s";
  return (
    <div className="stack">
      {holdReason && (
        <p className="notice" role="status">
          {holdReason}
        </p>
      )}
      <p className="prose">{event.summary}</p>
      {event.decision && (
        <div className="notice stack">
          <div className="between">
            <b>{titleCase(event.decision)}</b>
            <small>
              {event.decided_by === "system" ? "Local rules" : "Owner decision"}
            </small>
          </div>
          <p>{event.decision_note}</p>
          {canCorrect && (
            <details>
              <summary>Correct classification</summary>
              <Form
                label="Save decision"
                submit={async (f) => {
                  await api(p + "/incoming/" + event.id + "/decision", "PUT", {
                    decision: val(f, "decision"),
                    note: val(f, "note"),
                  });
                  close();
                  refresh();
                  notify("Decision saved");
                }}
              >
                <label>
                  Handling
                  <select name="decision" defaultValue={event.decision}>
                    <option value="context">Keep as context</option>
                    <option value="question">
                      Answer on the source thread
                    </option>
                    <option value="handoff">Review delegation</option>
                    <option value="clarify">Clarify the request</option>
                  </select>
                </label>
                <label>
                  Reason
                  <input name="note" required maxLength={2000} />
                </label>
                <small>
                  Saving a decision does not start work or send a message.
                </small>
              </Form>
            </details>
          )}
        </div>
      )}
      <Json value={event.source_json} />
      {event.first_action && (
        <div className="notice stack">
          <b>
            {event.kind === "issue.create" ? "工单收件回执" : "首条进度"} ·{" "}
            {titleCase(event.first_action_status || "pending")}
          </b>
          <small>
            Source readback · {event.first_action_check?.state || "unverified"}
          </small>
          {clock && (
            <>
              <small>
                Session created to activity recorded ·{" "}
                {duration(clock.session_to_activity_ms)}
              </small>
              <small>
                Webhook to activity recorded ·{" "}
                {duration(clock.webhook_to_activity_ms)}
              </small>
              <small>
                Approval wait ·{" "}
                {clock.approval_wait_seconds == null
                  ? "Unknown"
                  : clock.approval_wait_seconds + " s (whole seconds)"}
              </small>
              <small>
                Webhook to verified read · {duration(clock.elapsed_to_check_ms)}
              </small>
              <small>
                Check the original client separately for visibility.
              </small>
            </>
          )}
          <CopyText text={event.first_action} />
        </div>
      )}
      {event.reply_action && (
        <div className="notice stack">
          <b>
            {event.draft_reply
              ? "回复草稿 · 尚未送审或发送"
              : "原处回复 · " +
                titleCase(event.reply_action_status || "pending")}
          </b>
          <small>
            Source readback · {event.reply_action_check?.state || "unverified"}
          </small>
          <CopyText text={event.reply_action} />
        </div>
      )}
      {canRespond &&
        (event.decision === "question" || event.decision === "clarify") && (
          <p className="muted">
            Confirm an assignment under <b>Correct classification</b> before
            routing work.
          </p>
        )}
      {canRespond && event.decision === "question" && (
        <details>
          <summary>Prepare a direct reply</summary>
          <Form
            label="Request approval"
            submit={async (f) => {
              await api(p + "/incoming/" + event.id + "/reply", "POST", {
                text: val(f, "reply"),
              });
              close();
              refresh();
              notify("Reply awaiting owner approval");
            }}
          >
            <label>
              Reply in the original thread
              <textarea
                name="reply"
                required
                maxLength={2000}
                rows={4}
                defaultValue={event.draft_reply}
              />
            </label>
            <small>
              The original connection needs permission to reply. The owner
              approves sending separately.
            </small>
          </Form>
        </details>
      )}
      {["pending", "reviewed"].includes(event.status) && (
        <button
          onClick={() =>
            show(
              "Update inbox",
              <Confirm
                method="PUT"
                path={p + "/incoming/" + event.id + "/reviewed"}
                body={{ reviewed: event.status === "pending" }}
                text="Update the inbox without dispatching any work or sending a reply."
              />,
            )
          }
        >
          {event.status === "pending" ? "Mark reviewed" : "Return to inbox"}
        </button>
      )}
      {event.task_id ? (
        <a className="see" href={"#/tasks/" + event.task_id}>
          Open task <ChevronRight />
        </a>
      ) : (
        canRespond &&
        (!event.decision || event.decision === "handoff") && (
          <Form
            label="Route to agent"
            submit={async (f) => {
              await api(p + "/incoming/" + event.id + "/route", "POST", {
                agent_id: val(f, "agent_id"),
                acceptance: val(f, "acceptance") || "auto",
                criteria: val(f, "criteria") || undefined,
                lead_id: val(f, "lead_id") || undefined,
                writeback: f.has("writeback"),
                understanding: val(f, "understanding") || undefined,
              });
              close();
              refresh();
              notify("Task sent to review");
            }}
          >
            <label>
              Agent
              <select name="agent_id" required>
                <option value="">Choose an agent</option>
                {overview.agents
                  .filter(
                    (a) =>
                      a.enabled &&
                      a.permissions.includes("execute") &&
                      a.boundary === connection.boundary,
                  )
                  .map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
              </select>
            </label>
            <DeliveryPolicy boundary={connection.boundary} />
            {connection.provider !== "webhook" && <RouteReply />}
          </Form>
        )
      )}
    </div>
  );
}

function SubscriptionForm() {
  const { p, overview, show, refresh } = useDesk();
  return (
    <Form
      label="Subscribe"
      submit={async (f) => {
        const result = await api<{ secret: string }>(
          p + "/subscriptions",
          "POST",
          {
            agent_id: val(f, "agent"),
            url: val(f, "url"),
            days: Number(val(f, "days")),
            types: split(val(f, "types")),
          },
        );
        refresh();
        show(
          "Signing secret",
          <Reveal
            value={result.secret}
            detail="Use this secret to verify the signature on the exact request body."
          />,
        );
      }}
    >
      <label>
        Receiving agent
        <select name="agent" required>
          {overview.agents
            .filter((a) => a.enabled && a.permissions.includes("inbox"))
            .map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
        </select>
      </label>
      <label>
        Delivery endpoint
        <input
          type="url"
          name="url"
          required
          placeholder="https://events.example.org/adc"
        />
        <small>
          HTTPS only. Add the exact hostname to ADC_WEBHOOK_HOSTS on the server.
        </small>
      </label>
      <label>
        Event types
        <input name="types" placeholder="task.queued, task.succeeded" />
        <small>Leave blank for all events addressed to this agent.</small>
      </label>
      <label>
        Subscription duration in days
        <input
          type="number"
          min={1}
          max={365}
          defaultValue={30}
          name="days"
          required
        />
      </label>
    </Form>
  );
}

function Subscriptions() {
  const { p, overview, show, manage } = useDesk();
  const { data: subs, error } = useResource<Subscription[]>(
    p + "/subscriptions",
  );
  const [filter, choose] = useState("");
  const {
    data: deliveries,
    error: deliveryError,
    pager,
  } = usePaged<Delivery>(
    p + "/deliveries" + (filter ? "?status=" + filter : ""),
  );
  return (
    <div className="stack">
      <Panel
        title="Webhook subscriptions"
        aside={
          manage && (
            <button
              onClick={() =>
                show("Subscribe to agent events", <SubscriptionForm />)
              }
            >
              <RadioTower />
              Subscribe
            </button>
          )
        }
      >
        {subs ? (
          subs.length ? (
            subs.map((s) => (
              <div key={s.id} className="sub-item">
                <div className="between">
                  <b>{nameOf(overview.agents, s.agent_id)}</b>
                  <Badge value={s.status} />
                </div>
                {s.protocol === "mcp-events" ? (
                  <>
                    <small>MCP Events · {s.url} · Client-managed renewal</small>
                    <small>
                      {s.alert_provider
                        ? "adc.alert · " + s.alert_provider
                        : s.types.join(", ") || "All addressed events"}
                      {s.task_filter ? " · " + short(s.task_filter) : ""}
                    </small>
                    {s.verified_at && (
                      <small>Callback verified {fullTime(s.verified_at)}</small>
                    )}
                  </>
                ) : (
                  <CopyText text={s.url} />
                )}
                <small>
                  Expires {fullTime(s.expires_at)} · Last delivered{" "}
                  {fullTime(s.last_success)}
                </small>
                <ErrorLine text={s.last_error} />
                {manage && !["revoked", "unsubscribed"].includes(s.status) && (
                  <div className="actions">
                    {s.protocol !== "mcp-events" && (
                      <button
                        onClick={() =>
                          show(
                            "Renew subscription",
                            <Confirm
                              path={p + "/subscriptions/" + s.id + "/renew"}
                              body={{ days: 30 }}
                              text="Extend delivery by 30 days. Pending events will be eligible for delivery."
                            />,
                          )
                        }
                      >
                        Renew 30 days
                      </button>
                    )}
                    <button
                      onClick={() =>
                        show(
                          "Stop delivery",
                          <Confirm
                            path={p + "/subscriptions/" + s.id}
                            method="DELETE"
                            text="Revoke the signing secret and stop further deliveries."
                            danger
                          />,
                        )
                      }
                    >
                      Revoke
                    </button>
                  </div>
                )}
              </div>
            ))
          ) : (
            <Empty
              title="No outbound subscriptions"
              body="Poll the durable inbox or add a verified HTTPS receiver."
            />
          )
        ) : (
          <Wait error={error} />
        )}
      </Panel>
      <Panel
        title="Delivery attempts"
        aside={
          <select
            aria-label="Delivery status"
            value={filter}
            onChange={(e) => choose(e.target.value)}
          >
            <option value="">All attempts</option>
            {[
              "pending",
              "sending",
              "retry",
              "dead",
              "delivered",
              "cancelled",
            ].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        }
      >
        {!deliveries ? (
          <Wait error={deliveryError} />
        ) : deliveries.length ? (
          deliveries.map((d) => (
            <div className="sub-item" key={d.id}>
              <div className="between">
                <b>
                  {d.type} · {short(d.event_id)}
                </b>
                <Badge value={d.status} />
              </div>
              <small>
                {d.attempts} attempts ·{" "}
                {d.delivered_at
                  ? "Delivered " + fullTime(d.delivered_at)
                  : d.last_error || "Pending"}
              </small>
              {manage &&
                ["retry", "dead"].includes(d.status) &&
                !["HTTP 410", "HTTP 413"].includes(d.last_error || "") && (
                  <button
                    onClick={() =>
                      show(
                        "Retry delivery",
                        <Confirm
                          path={p + "/deliveries/" + d.id + "/retry"}
                          text="Send the same event again using the original delivery ID."
                        />,
                      )
                    }
                  >
                    Retry
                  </button>
                )}
            </div>
          ))
        ) : (
          <Empty title="No deliveries recorded" />
        )}
        {pager}
      </Panel>
    </div>
  );
}
export function Connections() {
  const { p, show, manage, catalog } = useDesk();
  const [tab, choose] = useState(
    new URLSearchParams(location.hash.split("?")[1]).get("tab") || "Providers",
  );
  const { data: items, error } = useResource<Connection[]>(p + "/connections");
  const [inStatus, inFilter] = useState(""),
    [outStatus, outFilter] = useState("");
  const {
    data: incoming,
    error: inError,
    pager: inPages,
  } = usePaged<Incoming>(
    tab === "Inbox" && manage
      ? p + "/incoming?preview=true" + (inStatus ? "&status=" + inStatus : "")
      : null,
  );
  const {
    data: actions,
    error: outError,
    pager: outPages,
  } = usePaged<Action>(
    tab === "Operations" && manage
      ? p + "/actions" + (outStatus ? "?status=" + outStatus : "")
      : null,
  );
  const add = manage && (
    <button
      className="primary"
      onClick={() => show("New connection", <ConnectionForm />, true)}
    >
      <Plus />
      New connection
    </button>
  );
  return (
    <>
      <Heading
        title="Connections"
        detail="Authorize tools, inspect incoming events and track independent replies."
      >
        {add}
      </Heading>
      <Tabs
        items={
          manage
            ? [
                "Providers",
                "Workspace",
                "Inbox",
                "Operations",
                "Subscriptions",
                "MCP",
              ]
            : ["Providers", "Subscriptions", "MCP"]
        }
        active={tab}
        change={choose}
      />
      {tab === "Workspace" &&
        manage &&
        (!items ? (
          <Wait error={error} />
        ) : (
          <Workspace
            items={items}
            create={() =>
              show(
                "Connect Google Workspace",
                <ConnectionForm initialProvider="google" />,
                true,
              )
            }
            inspect={(c) => show(c.name, <Connect initial={c} />)}
            operate={(c, op) =>
              show(
                "Run an operation",
                <OperationForm connection={c} initial={op} />,
              )
            }
          />
        ))}
      {tab === "Providers" &&
        (!items ? (
          <Wait error={error} />
        ) : items.length ? (
          <div className="cards">
            {items.map((c) => (
              <Panel key={c.id} className="identity-card">
                <div className="between">
                  <div className="ident">
                    <Avatar name={catalog.connections[c.provider].name} />
                    <div>
                      <h3>{c.name}</h3>
                      <small>{catalog.connections[c.provider].name}</small>
                    </div>
                  </div>
                  <Badge value={c.status} />
                </div>
                <KeyValues
                  items={{
                    Identity: c.identity,
                    Account: c.boundary,
                    Authentication: c.auth,
                    "Last check": age(c.tested_at),
                  }}
                />
                <OfficeAccess connection={c} />
                <ErrorLine text={c.diagnostic} />
                {manage && (
                  <button
                    className="card-link"
                    onClick={() => show(c.name, <Connect initial={c} />)}
                  >
                    <Link2 />
                    Inspect & test
                    <ChevronRight />
                  </button>
                )}
              </Panel>
            ))}
          </div>
        ) : (
          <Panel>
            <Empty
              title="Connect the tools you use"
              body="Slack, Linear, GitHub, Google Workspace and model APIs are optional."
              action={add}
            />
          </Panel>
        ))}
      {tab === "Inbox" && manage && (
        <Panel
          title="Native events"
          aside={
            <select
              aria-label="Inbox status"
              value={inStatus}
              onChange={(e) => inFilter(e.target.value)}
            >
              <option value="">All events</option>
              {[
                "pending",
                "context",
                "reply_pending",
                "reviewed",
                "routed",
                "handled",
              ].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          }
        >
          {incoming && items ? (
            incoming.length ? (
              incoming.map((e) => (
                <button
                  key={e.id}
                  className="linkrow"
                  onClick={() =>
                    show(
                      e.kind,
                      <IncomingData
                        event={e}
                        connection={items.find(
                          (c) => c.id === e.connection_id,
                        )!}
                      />,
                    )
                  }
                >
                  <span>
                    <strong>
                      {e.decision && titleCase(e.decision) + " · "}
                      {e.kind} · {nameOf(items, e.connection_id)}
                    </strong>
                    <small>
                      {age(e.at)} · {e.summary.slice(0, 120)}
                    </small>
                  </span>
                  <Badge value={e.status} />
                </button>
              ))
            ) : (
              <Empty
                title="Waiting for a signed event"
                body="Find the callback URL in your provider settings."
              />
            )
          ) : (
            <Wait error={inError} />
          )}{" "}
          {inPages}
        </Panel>
      )}
      {tab === "Operations" && manage && (
        <Panel
          title="Read and write receipts"
          aside={
            <select
              aria-label="Operation status"
              value={outStatus}
              onChange={(e) => outFilter(e.target.value)}
            >
              <option value="">All operations</option>
              {[
                "awaiting_approval",
                "queued",
                "sending",
                "succeeded",
                "confirmed",
                "not_applied",
                "uncertain",
                "failed",
                "rejected",
                "cancelled",
              ].map((k) => (
                <option value={k} key={k}>
                  {k.replaceAll("_", " ")}
                </option>
              ))}
            </select>
          }
        >
          {actions && items ? (
            actions.length ? (
              actions.map((a) => (
                <button
                  className="linkrow"
                  key={a.id}
                  onClick={() =>
                    show(
                      "Operation receipt",
                      <ActionData
                        id={a.id}
                        connection={items?.find(
                          (c) => c.id === a.connection_id,
                        )}
                      />,
                      true,
                    )
                  }
                >
                  <span>
                    <strong>
                      {a.operation} · {nameOf(items, a.connection_id)}
                    </strong>
                    <small>
                      {age(a.created_at)} · {short(a.id)}
                    </small>
                  </span>
                  <Badge value={a.status} />
                </button>
              ))
            ) : (
              <Empty
                title="No operations yet"
                body="Open a verified connection and run an operation."
              />
            )
          ) : (
            <Wait error={outError} />
          )}{" "}
          {outPages}
        </Panel>
      )}
      {tab === "Subscriptions" && <Subscriptions />}
      {tab === "MCP" && <McpSetup />}
    </>
  );
}
