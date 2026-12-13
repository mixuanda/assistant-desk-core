import { useState } from "react";
import {
  BellRing,
  CalendarClock,
  CheckCircle2,
  CircleAlert,
  Database,
  HardDrive,
  RefreshCw,
  Server,
  ShieldCheck,
} from "lucide-react";
import {
  api,
  CopyText,
  ErrorLine,
  Form,
  fullTime,
  KeyValues,
  message,
  Panel,
  root,
  useDesk,
  useResource,
  val,
  Wait,
} from "./ui";

const heading = {
  none: "No snapshot yet",
  unsafe: "Check backup permissions",
  missing: "Latest snapshot missing",
  unverified: "Restore check pending",
  changed: "Snapshot changed",
  failed: "Restore check failed",
  verified: "Restore verified",
};
type HostReport = {
  at: number;
  version: string;
  schema: number;
  ok: boolean;
  checks: {
    active: boolean;
    claimed: boolean;
    quiet: boolean;
    snapshot: boolean;
    workers: boolean;
    receipts: boolean;
    subscriptions: boolean;
  };
  backup: {
    file?: string;
    sha256?: string;
    at?: number;
    bytes?: number;
    verified_at?: number;
    overdue: boolean;
    state: keyof typeof heading;
  };
  workers: {
    enabled: number;
    online: number;
    paired: number;
    unpaired: number;
    expiring: number;
    earliest_expiry: number | null;
    version_mismatch: number;
    login_failed: number;
  };
  traffic: {
    active_runs: number;
    queued_tasks: number;
    operations: number;
    deliveries: number;
    authorizations: number;
  };
  follow_up: {
    uncertain: number;
    dead: number;
    pending_decisions: number;
    expiring_subscriptions: number;
  };
};
function Signal({ ok }: { ok: boolean }) {
  return ok ? (
    <CheckCircle2 className="signal-ok" aria-label="Passed" size={18} />
  ) : (
    <CircleAlert className="signal-review" aria-label="Review" size={18} />
  );
}
function filesize(bytes: number) {
  if (bytes < 1024) return bytes + " B";
  return bytes >= 1024 ** 2
    ? (bytes / 1024 ** 2).toFixed(1) + " MiB"
    : (bytes / 1024).toFixed(1) + " KiB";
}

export function Maintenance() {
  const { me, refresh, notify, show, reload, close } = useDesk();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"backup" | "verify-backup" | null>(null);
  const endpoint = root + "/maintenance";
  const { data, error: fetchError } = useResource<HostReport>(
    endpoint + "/status",
  );
  const policy = me.maintenance;
  if (!policy) return null;
  if (!data) return <Wait error={fetchError} />;
  const { backup: b, workers: w, checks, traffic: t, follow_up: f } = data;
  const canWrite = checks.active && !busy && !fetchError;
  const canVerify =
    !!canWrite &&
    ["failed", "unverified", "verified", "changed"].includes(b.state);
  async function run(name: "backup" | "verify-backup") {
    setBusy(name);
    setError("");
    try {
      await api(endpoint + "/" + name, "POST");
      notify(
        name === "backup"
          ? "Snapshot created. Verify the restore on this host."
          : "Restore verified. The isolated copy was removed.",
      );
    } catch (exc) {
      setError(message(exc));
    } finally {
      refresh();
      setBusy(null);
    }
  }
  return (
    <div className="stack maintenance">
      <ErrorLine text={fetchError} />
      {!checks.active && (
        <div className="notice warn">
          This copy is fenced. Keep it offline until recovery is complete.
        </div>
      )}
      <div className="maint-summary">
        <div>
          <HardDrive size={19} />
          <strong>Installation checks</strong>
          <span>
            ADC {data.version} · Schema {data.schema} · All projects
          </span>
        </div>
        <small>Checked {fullTime(data.at)}</small>
      </div>
      <div className="maint-layout">
        <div className="stack">
          <Panel
            title={
              <>
                <Database size={18} /> Local snapshot
              </>
            }
            aside={<Signal ok={checks.snapshot} />}
          >
            <div className="padded stack">
              <div className="maint-latest">
                <h3>{heading[b.state]}</h3>
                {b.file && <code>{b.file}</code>}
                {b.at && (
                  <small>
                    Created {fullTime(b.at)}
                    {b.bytes != null && " · " + filesize(b.bytes)}
                  </small>
                )}
                {b.verified_at && (
                  <small className="signal-ok">
                    Fenced restore passed {fullTime(b.verified_at)}
                  </small>
                )}
              </div>
              {b.overdue && (
                <div className="notice warn">
                  The scheduled snapshot is overdue. Check available storage and
                  service logs.
                </div>
              )}
              {b.state === "unsafe" && (
                <div className="notice warn">
                  Check for a regular file in the private backups directory. Use
                  mode 0600 on the file and 0700 on the directory.
                </div>
              )}
              {b.state === "changed" && (
                <div className="notice warn">
                  The file no longer matches its recorded metadata. Check its
                  origin and verify it again before use.
                </div>
              )}
              {b.sha256 && (
                <div>
                  <small>Expected SHA-256</small>
                  <CopyText text={b.sha256} />
                </div>
              )}
              <div className="actions">
                <button
                  className="primary"
                  disabled={!canWrite}
                  onClick={() => run("backup")}
                >
                  <Database />
                  {busy === "backup" ? "Creating…" : "Back up now"}
                </button>
                <button
                  disabled={!canVerify}
                  onClick={() => run("verify-backup")}
                >
                  <ShieldCheck />
                  {busy === "verify-backup" ? "Verifying…" : "Verify restore"}
                </button>
              </div>
              <ErrorLine text={error} />
              <p>
                Verification checks the digest and key, restores into a
                temporary directory and confirms that execution is fenced. Allow
                space for two copies. The running project stays active.
              </p>
            </div>
          </Panel>
          <Panel
            title={
              <>
                <CalendarClock size={18} /> Backup & upgrades
              </>
            }
            aside={
              <button
                disabled={!canWrite}
                onClick={() =>
                  show(
                    "Maintenance policy",
                    <Form
                      submit={async (f) => {
                        await api(root + "/maintenance", "PUT", {
                          backup_hours: Number(val(f, "hours")),
                          retain: Number(val(f, "retain")),
                          upgrade_channel: val(f, "channel"),
                        });
                        await reload();
                        close();
                      }}
                    >
                      <label>
                        Backup interval in hours (0 for manual)
                        <input
                          required
                          name="hours"
                          type="number"
                          defaultValue={policy.backup_hours}
                          min={0}
                          max={720}
                        />
                      </label>
                      <label>
                        Scheduled snapshots to retain
                        <input
                          required
                          name="retain"
                          type="number"
                          min={1}
                          max={100}
                          defaultValue={policy.retain}
                        />
                      </label>
                      <label>
                        Preferred release channel
                        <select
                          name="channel"
                          defaultValue={policy.upgrade_channel}
                        >
                          <option>manual</option>
                          <option>stable</option>
                          <option>preview</option>
                        </select>
                      </label>
                    </Form>,
                  )
                }
              >
                Configure
              </button>
            }
          >
            <div className="padded stack">
              <KeyValues
                items={{
                  "Backup interval": policy.backup_hours
                    ? policy.backup_hours + " hours"
                    : "Manual",
                  "Scheduled copies": policy.retain,
                  "Upgrade preference": policy.upgrade_channel,
                }}
              />
              <p>
                Snapshots stay on this host. Keep an encrypted off-host copy and
                store the master key separately. Upgrades are always applied by
                the operator.
              </p>
            </div>
          </Panel>
        </div>
        <div className="stack">
          <Panel
            title={
              <>
                <Server size={18} /> Worker access
              </>
            }
            aside={<Signal ok={checks.workers} />}
          >
            <div className="padded stack">
              <KeyValues
                items={{
                  Online: w.online + " of " + w.enabled + " enabled",
                  "Active pairings": w.paired,
                  "Need pairing": w.unpaired,
                  "Expire within 14 days": w.expiring,
                  "Next expiry": w.earliest_expiry
                    ? fullTime(w.earliest_expiry)
                    : "No active pairing",
                  "Failed sign-in checks": w.login_failed,
                  "Version mismatches": w.version_mismatch,
                }}
              />
              {!checks.workers && (
                <p>
                  Review heartbeats, CLI sign-ins and credential expiry in the
                  relevant project. Drain active work before re-pairing.
                </p>
              )}
              <a className="see" href="#/workers">
                View this project's workers →
              </a>
            </div>
          </Panel>
          <Panel
            title={
              <>
                <RefreshCw size={17} /> Changes in flight
              </>
            }
            aside={<Signal ok={checks.quiet} />}
          >
            <div className="padded stack">
              <KeyValues
                items={{
                  "Active runs": t.active_runs,
                  "Queued tasks": t.queued_tasks,
                  Operations: t.operations,
                  Deliveries: t.deliveries,
                  "Authorization flows": t.authorizations,
                }}
              />
              <p>
                {checks.quiet
                  ? "No active or queued work detected. Recheck before stopping the service."
                  : "Let work and sign-ins finish before stopping the service."}{" "}
                This check does not pause new requests.
              </p>
            </div>
          </Panel>
          <Panel
            title={
              <>
                <BellRing size={17} /> Follow-up
              </>
            }
            aside={
              <Signal
                ok={
                  checks.receipts &&
                  checks.subscriptions &&
                  !f.pending_decisions
                }
              />
            }
          >
            <div className="padded stack">
              <KeyValues
                items={{
                  "Pending decisions": f.pending_decisions,
                  "Unconfirmed writes": f.uncertain,
                  "Dead deliveries": f.dead,
                  "Routes expiring in 24 hours": f.expiring_subscriptions,
                }}
              />
              {(!checks.receipts || !checks.subscriptions) && (
                <p>
                  Inspect the affected project's operations and subscriptions.
                  Reconcile any uncertain write before trying again.
                </p>
              )}
            </div>
          </Panel>
        </div>
      </div>
    </div>
  );
}
