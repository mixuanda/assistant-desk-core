"""Local operator commands. Host access has the same trust as the database owner."""

import argparse
import asyncio
import getpass
import json
import os
import signal
import sqlite3
import stat
import sys
from pathlib import Path

import uvicorn
from fastapi import HTTPException
from pydantic import ValidationError

from . import __version__, maintenance, transfer
from .accounts import Setup, bootstrap, empty_project
from .adapters.base import AdapterError
from .config import Settings, private_write
from .db import SCHEMA_VERSION, Store, verify
from .events import emit
from .identity import ROLES, Actor, issue
from .integrations import check_workspace, setup_connection
from .main import STATIC, create_app
from .models import Agent, Connection, Policy, Worker, WorkspaceCheck
from .protocols.mcp import stdio
from .registry import register_agent, register_worker
from .security import json_text, require
from .workers.local_model import LocalModel
from .workers.node import Remote, enroll, poll
from .workers.runners import COMMANDS, RunError, live_check


def arguments():
    p = argparse.ArgumentParser(prog="adc", description="Assistant Desk Core")
    p.add_argument("--version", action="version", version=__version__)
    commands = p.add_subparsers(dest="cmd", required=True)
    serve = commands.add_parser("serve", help="Run a single control plane process")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8787)
    init = commands.add_parser("init", help="Create the first administrator and project")
    init.add_argument("--name", default="admin")
    init.add_argument("--project", required=True)
    init.add_argument("--password-file", type=Path)
    init.add_argument(
        "--pilot-only",
        action="store_true",
        help="Start with an isolated organization sandbox and disabled identities",
    )
    commands.add_parser("projects")
    commands.add_parser("doctor")
    status = commands.add_parser("status", help="Read installation-wide maintenance signals")
    status.add_argument("--check", action="store_true", help="Exit nonzero if review is needed")
    office = commands.add_parser(
        "check-workspace",
        help="Check granted Gmail, Drive and Calendar endpoints without requesting contents",
    )
    office.add_argument("project")
    office.add_argument("connection")
    check = commands.add_parser(
        "check-cli", help="Run a live two-turn provider check in an isolated workspace"
    )
    check.add_argument("adapter", choices=sorted(COMMANDS))
    check.add_argument("--directory", type=Path, required=True)
    check.add_argument(
        "--live", action="store_true", required=True, help="Send two test prompts using provider quota"
    )
    network = commands.add_parser(
        "network", help="Inspect configured routes without opening the database"
    )
    network.add_argument(
        "--check", action="store_true", help="Test each configured origin without credentials"
    )
    configure = commands.add_parser("configure", help="Apply an additive JSON project manifest")
    configure.add_argument("project")
    configure.add_argument("manifest", type=Path)
    configure.add_argument("--output", type=Path, required=True)
    bind = commands.add_parser(
        "bind-gemini", help="Pin a dedicated organization coordinator and text executor"
    )
    bind.add_argument("project")
    bind.add_argument("coordinator")
    bind.add_argument("executor")
    bind.add_argument("--credential-id", required=True, help="ADC credential ID, never the token")
    bind.add_argument("--replace", help="Existing credential ID for key rotation")
    renew = commands.add_parser("renew-gemini", help="Renew only a live, pinned Gemini core key")
    renew.add_argument(
        "--profile", type=Path, required=True, help="JSON with only the three binding IDs"
    )
    renew.add_argument("--key-dir", type=Path, required=True)
    renew.add_argument("--now", action="store_true", help="Rotate before the 14-day renewal window")
    prepare = commands.add_parser(
        "prepare", help="Stage first-project executors before the owner sets a password"
    )
    prepare.add_argument("manifest", type=Path)
    prepare.add_argument("--output", type=Path, required=True)
    key = commands.add_parser("token", help="Issue a scoped key into a new private file")
    key.add_argument("project")
    key.add_argument("--subject", required=True)
    key.add_argument("--scopes", nargs="+", required=True)
    key.add_argument("--days", type=int, default=30, choices=range(1, 366), metavar="DAYS")
    key.add_argument("--output", type=Path, required=True)
    commands.add_parser("backup")
    export = commands.add_parser("export-backup", help="Encrypt a verified local snapshot with age")
    export.add_argument(
        "--recipient-file", required=True, type=Path, help="Native age public recipient file or -"
    )
    export.add_argument("--sha256", required=True, help="Expected SHA-256 of the verified snapshot")
    export.add_argument("--output", type=Path, required=True, help="New age file or - for stdout")
    drill = commands.add_parser(
        "verify-backup", help="Rehearse a fenced restore without starting services"
    )
    drill.add_argument("snapshot", type=Path, nargs="?", help="Omit to verify the latest local snapshot")
    drill.add_argument("--key", type=Path, help="Separate recovery key for an external snapshot")
    drill.add_argument("--sha256", help="Trusted digest for an external snapshot")
    restore = commands.add_parser("restore")
    restore.add_argument("snapshot", type=Path)
    restore.add_argument("--key", required=True, type=Path)
    restore.add_argument("--to", required=True, type=Path)
    restore.add_argument("--sha256", help="Check the exact source bytes before restoring")
    activate = commands.add_parser("activate")
    activate.add_argument("--source-stopped", required=True, metavar="EVIDENCE")
    mcp = commands.add_parser("mcp", help="Start a scoped stdio bridge")
    mcp.add_argument("--origin", help="ADC origin for the stdio bridge")
    pair = commands.add_parser("pair", help="Enroll a remote node")
    pair.add_argument("--origin", required=True)
    pair.add_argument("--file", required=True, type=Path)
    pair.add_argument("--code-file", type=Path)
    worker = commands.add_parser("worker", help="Poll outbound for approved work")
    worker.add_argument(
        "--file", required=True, type=Path, help="Private node file, or - for service stdin"
    )
    worker.add_argument("--directory", type=Path, required=True)
    worker.add_argument("--adapters", nargs="+", default=["text"])
    worker.add_argument(
        "--check-login",
        action="store_true",
        help="Withhold codex, claude-code or agy work when the provider status command fails",
    )
    worker.add_argument("--local-model", help="Exact model ID for the local-model adapter")
    worker.add_argument("--local-port", type=int, help="Loopback model server port, default 11434")
    worker.add_argument("--local-key-file", type=Path, help="Optional private model-server credential")
    org = commands.add_parser("enterprise", help="Inspect organization access or prepare disabled roles")
    org.add_argument("project")
    modes = org.add_subparsers(dest="mode", required=True)
    modes.add_parser("report")
    modes.add_parser("prepare").add_argument("--disabled-only", action="store_true", required=True)
    sandbox = modes.add_parser("sandbox", help="Create an isolated project for the same sole owner")
    sandbox.add_argument("--name", required=True)
    sandbox.add_argument("--disabled-only", action="store_true", required=True)
    check = modes.add_parser("check")
    for role in ("requester", "executor", "lead"):
        check.add_argument("--" + role, required=True)
    check.add_argument("--acceptance", choices=("small", "medium", "large"), required=True)
    shadow = commands.add_parser("shadow", help="Compare organization metadata without scheduling work")
    shadow.add_argument("project")
    actions = shadow.add_subparsers(dest="mode", required=True)
    for mode in ("diff", "stage", "batch"):
        scan = actions.add_parser(mode)
        scan.add_argument("inventory", help="Snapshot file or - for stdin")
        if mode == "stage":
            scan.add_argument("--allow-empty", action="store_true")
        if mode == "batch":
            scan.add_argument(
                "--stage", action="store_true", help="Commit all listed inventories together"
            )
    actions.add_parser("report")
    review = actions.add_parser("items")
    review.add_argument("source")
    review.add_argument("--after")
    review.add_argument("--prefix")
    review.add_argument("--state")
    review.add_argument("--presence", choices=("current", "missing"))
    case = actions.add_parser("case")
    case.add_argument("prefix")
    case.add_argument("--offset", type=int, default=0)
    trace = actions.add_parser("trace")
    trace.add_argument("source")
    trace.add_argument("ref")
    trace.add_argument("--before", type=int)
    pilot = commands.add_parser("pilot", help="Hold, export or confirm one new organization handoff")
    pilot.add_argument("project")
    custody = pilot.add_subparsers(dest="mode", required=True)
    hold = custody.add_parser("reserve")
    hold.add_argument("file", type=Path)
    hold.add_argument("--source-stopped", action="store_true", required=True)
    reconcile = custody.add_parser("reconcile", help="Verify custody for one restored offer")
    reconcile.add_argument("file", type=Path)
    reconcile.add_argument("--source-stopped", action="store_true", required=True)
    reconcile.add_argument("--evidence", required=True)
    release = custody.add_parser("release")
    release.add_argument("id")
    release.add_argument("--evidence", required=True)
    release.add_argument("--confirmed-stopped", action="store_true")
    export = custody.add_parser("export")
    export.add_argument("id")
    export.add_argument("--output", type=Path, required=True)
    custody.add_parser("confirm").add_argument("file", type=Path)
    migrate = commands.add_parser("migrate")
    migrate.add_argument("project")
    sub = migrate.add_subparsers(dest="mode", required=True)
    for mode in ("stage", "diff"):
        sub.add_parser(mode).add_argument("bundle", type=Path)
    for mode in ("adopt", "release", "export"):
        s = sub.add_parser(mode)
        s.add_argument("key")
        if mode == "adopt":
            s.add_argument("--fingerprint", required=True)
        if mode != "export":
            s.add_argument("--evidence", required=True)
        if mode != "adopt":
            s.add_argument("--output", required=True, type=Path)
    return p.parse_args()


def private_input(file, prompt):
    if not file:
        return getpass.getpass(prompt)
    if file.stat().st_mode & 0o077:
        raise ValueError("Protect the input file with mode 0600 first")
    return file.read_text().strip()


def configure(store, tx, args):
    data = json.loads(args.manifest.read_text())
    staging = args.cmd == "prepare"
    if staging:
        require(
            not tx.one("SELECT 1 FROM users") and not tx.one("SELECT 1 FROM projects"),
            "Preparation is only available on an empty installation. Use configure after setup.",
        )
        require(
            isinstance(data, dict)
            and set(data) == {"version", "workers", "agents"}
            and data.get("workers")
            and data.get("agents"),
            "Prepare only workers and execution agents. Set policy and connections after setup.",
        )
        pid = empty_project(tx, "Pending setup")["id"]
        tx.set_meta("setup_project", pid)
        actor = Actor("host", "host", pid)
        emit(tx, pid, actor.id, "project.prepared")
    else:
        actor = transfer.host_owner(tx, args.project)
    require(
        not set(data) - {"workers", "agents", "connections", "policy", "version", "alert_routes"}
        and data["version"] == 1,
        "Unknown manifest version or field",
    )
    outcome = {"workers": {}, "agents": {}, "connections": {}}
    for entry in data.get("workers", []):
        worker = register_worker(tx, actor, Worker.model_validate(entry), store.settings.local_worker)
        outcome["workers"][worker["name"]] = worker
    for entry in data.get("connections", []):
        require("secrets" not in entry, "Use secret_env to reference credentials")
        entry["secrets"] = {k: os.environ[v] for k, v in entry.pop("secret_env", {}).items()}
        con = setup_connection(store, tx, actor, Connection.model_validate(entry))
        outcome["connections"][con["name"]] = con["id"]
    for entry in data.get("agents", []):
        if staging:
            require(
                entry.get("worker") in outcome["workers"] and "worker_id" not in entry,
                "Use a worker from the same manifest",
            )
        if "worker" in entry:
            entry["worker_id"] = outcome["workers"][entry.pop("worker")]["id"]
        model = Agent.model_validate(entry)
        if staging:
            require(
                model.role == "executor"
                and model.adapter != "external"
                and not model.connection_id
                and "execute" in model.permissions
                and set(model.permissions) <= {"read", "execute", "inbox"},
                "Only worker-bound executors with read, execute and inbox permissions may be prepared",
            )
        agent = register_agent(tx, actor, model)
        outcome["agents"][agent["name"]] = agent["id"]
    if "alert_routes" in data:
        from . import alerts
        from .models import AlertRoute

        require(isinstance(data["alert_routes"], dict), "Expected alert routes keyed by agent ID")
        outcome["alert_routes"] = {}
        for ident, settings in data["alert_routes"].items():
            outcome["alert_routes"][ident] = alerts.configure(
                tx, actor, ident, AlertRoute.model_validate(settings), initialize=True
            )
    if "policy" in data:
        from .pilots import check_policy

        policy = Policy.model_validate(data["policy"])
        check_policy(tx, actor.project, policy)
        tx.edit("projects", actor.project, policy=policy.model_dump(), automation=policy.automation)
        emit(tx, actor.project, actor.id, "policy.updated", settings=policy.model_dump())
    private_write(args.output, json_text(outcome).encode())
    return {"created": {k: list(v) for k, v in outcome.items()}, "details": str(args.output)}


def local_token(tx, args):
    actor = transfer.host_owner(tx, args.project)
    agent = tx.one(
        "SELECT * FROM agents WHERE project_id=? AND id=? AND enabled=1", args.project, args.subject
    )
    if agent:
        grants = agent["permissions"]
    else:
        user = tx.one(
            "SELECT role FROM members WHERE project_id=? AND user_id=?", args.project, args.subject
        )
        require(user, "Subject must be an enabled agent or project member")
        grants = ROLES[user["role"]] - {"founder"}
    require(set(args.scopes) <= set(grants), "Invalid permission set")
    result = issue(
        tx,
        "agent" if agent else "user",
        args.subject,
        args.project,
        args.scopes,
        "Host CLI",
        args.days * 86400,
    )
    emit(
        tx,
        args.project,
        actor.id,
        "credential.issued",
        subject=args.subject,
        credential=result["id"],
        scopes=args.scopes,
    )
    private_write(args.output, result.pop("token").encode())
    return result


def migrate(tx, args):
    actor = transfer.host_owner(tx, args.project)
    if args.mode in {"diff", "stage"}:
        bundle = transfer.Bundle.model_validate_json(args.bundle.read_bytes())
        return transfer.inventory(tx, actor, bundle, args.mode == "stage")
    if args.mode == "adopt":
        return transfer.adopt(tx, actor, args.key, args.fingerprint, args.evidence)
    record = (
        transfer.release(tx, actor, args.key, args.evidence)
        if args.mode == "release"
        else transfer.export(tx, args.project, args.key)
    )
    private_write(args.output, json_text(record).encode())
    return {"output": str(args.output), "owner": record["owner"]}


async def worker_service(node):
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(poll(node))
    if os.name == "posix":
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        return
    finally:
        if os.name == "posix":
            loop.remove_signal_handler(signal.SIGTERM)


def run(args):
    cmd = args.cmd
    if cmd == "check-cli":
        return asyncio.run(live_check(args.adapter, args.directory))
    if cmd == "mcp":
        origin = os.getenv("ADC_ORIGIN", "http://127.0.0.1:8787")
        if not os.getenv("ADC_MCP_PERSONAL_CLIENTS"):
            origin = os.getenv("ADC_MCP_ORIGIN") or origin
        return stdio(args.origin or origin)
    if cmd == "pair":
        code = private_input(args.code_file, "One-time code: ")
        return {"worker": enroll(args.origin, code, args.file)}
    if cmd == "worker":
        model = None
        if "local-model" in args.adapters:
            model = LocalModel(
                args.local_model,
                args.local_port if args.local_port is not None else 11434,
                args.local_key_file,
            )
        elif any(v is not None for v in (args.local_model, args.local_port, args.local_key_file)):
            raise RunError("Enable --adapters local-model for model server options.")
        return asyncio.run(
            worker_service(
                Remote(args.file, args.directory, args.adapters, model, check_login=args.check_login)
            )
        )
    if cmd == "restore":
        maintenance.restore(args.snapshot, args.key, args.to, sha256=args.sha256)
        return {"status": "fenced", "home": str(args.to)}
    if cmd == "verify-backup" and any((args.snapshot, args.key, args.sha256 is not None)):
        if not (args.snapshot and args.key and args.sha256):
            raise ValueError(
                "Supply a snapshot, --key and --sha256 together, or none for local verification"
            )
        return maintenance.rehearse(args.snapshot, args.key, args.sha256)
    cfg = Settings.load(getattr(args, "port", 8787))
    if cmd == "renew-gemini":
        from .gemini.renewal import renew

        return renew(cfg, args.profile, args.key_dir, force=args.now)
    if cmd in ("status", "backup", "verify-backup", "export-backup") and not cfg.database.is_file():
        raise ValueError("No ADC database found. Check ADC_HOME.")
    if cmd == "status":
        from .operations import offline_report

        return offline_report(cfg)
    if cmd == "network":
        from .network import describe, probe

        return {**describe(cfg), **(asyncio.run(probe(cfg)) if args.check else {})}
    if cmd == "serve":
        app = create_app(cfg)
        store = app.state.store
        if store.setup_file.exists() and not cfg.setup_code:
            print(
                f"First run: read the one-time setup code from {store.setup_file}",
                file=sys.stderr,
                flush=True,
            )
        uvicorn.run(
            app,
            host=args.host,
            port=args.port,
            access_log=False,
            proxy_headers=False,
            workers=1,
            timeout_graceful_shutdown=10,
        )
        return
    if cmd == "pilot":
        from . import pilots
        from .operations import offline_tx

        require(cfg.database.is_file(), "No ADC database found. Check ADC_HOME.")
        with offline_tx(cfg) as tx:
            actor = transfer.host_owner(tx, args.project)
            if args.mode == "export":
                record = pilots.export(tx, actor, args.id)
                private_write(args.output, json_text(record).encode())
                return {"output": str(args.output), "return_hash": record["return_hash"]}
        if args.mode in {"reserve", "confirm", "reconcile"}:
            message = "Use a private regular file owned by this user with mode 0600"
            require(stat.S_ISREG(args.file.lstat().st_mode), message)
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(args.file, flags), "rb") as f:
                info = os.fstat(f.fileno())
                require(
                    stat.S_ISREG(info.st_mode)
                    and not info.st_mode & 0o077
                    and (not hasattr(os, "geteuid") or info.st_uid == os.geteuid()),
                    message,
                )
                body = pilots.parse(
                    f.read(65537), pilots.Receipt if args.mode == "confirm" else pilots.Offer
                )
        with Store(cfg).tx() as tx:
            actor = transfer.host_owner(tx, args.project)
            if args.mode == "reserve":
                return pilots.reserve(tx, actor, body, source_stopped=args.source_stopped)
            if args.mode == "reconcile":
                return pilots.reconcile(
                    tx, actor, body, args.evidence, source_stopped=args.source_stopped
                )
            if args.mode == "release":
                return pilots.release(
                    tx, actor, args.id, args.evidence, confirmed_stopped=args.confirmed_stopped
                )
            return pilots.confirm(tx, actor, body)
    if cmd == "enterprise":
        from . import enterprise
        from .operations import offline_tx

        require(cfg.database.is_file(), "No ADC database found. Check ADC_HOME.")
        with offline_tx(cfg) as tx:
            actor = transfer.host_owner(tx, args.project)
            if args.mode == "report":
                return enterprise.report(tx, actor)
            if args.mode == "check":
                selection = enterprise.Selection(
                    requester_id=args.requester,
                    executor_id=args.executor,
                    lead_id=args.lead,
                    acceptance=args.acceptance,
                )
                return enterprise.evaluate(tx, args.project, selection)
        require(
            args.mode in {"prepare", "sandbox"} and args.disabled_only, "Confirm disabled identities"
        )
        with Store(cfg).tx() as tx:
            actor = transfer.host_owner(tx, args.project)
            if args.mode == "sandbox":
                return enterprise.sandbox(tx, actor, args.name)
            return enterprise.templates(tx, actor, create=True)
    if cmd == "shadow":
        from . import shadow
        from .operations import offline_tx

        require(cfg.database.is_file(), "No ADC database found. Check ADC_HOME.")
        if args.mode in {"diff", "stage", "batch"}:
            if args.inventory == "-":
                raw = sys.stdin.buffer.read(shadow.MAX_BYTES + 1)
            else:
                with Path(args.inventory).open("rb") as f:
                    raw = f.read(shadow.MAX_BYTES + 1)
            snapshot = shadow.parse(raw, batch=args.mode == "batch")
        with offline_tx(cfg) as tx:
            actor = transfer.host_owner(tx, args.project)
            if args.mode == "report":
                return shadow.reports(tx, args.project)
            if args.mode == "items":
                from pydantic import TypeAdapter

                return shadow.details(
                    tx,
                    args.project,
                    args.source,
                    args.after,
                    state=TypeAdapter(shadow.State | None).validate_python(args.state),
                    prefix=TypeAdapter(shadow.Prefix | None).validate_python(args.prefix),
                    present={"current": True, "missing": False, None: None}[args.presence],
                )
            if args.mode == "case":
                return shadow.case_records(tx, args.project, args.prefix, args.offset)
            if args.mode == "trace":
                return shadow.trace(tx, args.project, args.source, args.ref, args.before)
            if args.mode == "batch" and not args.stage:
                return [shadow.compare(tx, actor, item) for item in snapshot]
            if args.mode == "diff":
                return shadow.compare(tx, actor, snapshot)
        with Store(cfg).tx() as tx:
            if args.mode == "batch":
                actor = transfer.host_owner(tx, args.project)
                return [shadow.compare(tx, actor, item, stage=True) for item in snapshot]
            return shadow.compare(
                tx,
                transfer.host_owner(tx, args.project),
                snapshot,
                stage=True,
                allow_empty=args.allow_empty,
            )
    store = Store(cfg)
    if cmd == "check-workspace":
        with store.tx(write=False) as tx:
            actor = transfer.host_owner(tx, args.project)
        return asyncio.run(check_workspace(store, actor, args.connection, WorkspaceCheck()))
    if cmd == "init":
        password = private_input(args.password_file, "New administrator password: ")
        with store.tx(write=False) as tx:
            require(not tx.one("SELECT 1 FROM users"), "Already initialized")
        user, pid = bootstrap(
            store,
            Setup(name=args.name, password=password, project=args.project, code=store.setup_code()),
            pilots_only=getattr(args, "pilot_only", False),
        )
        return {"user_id": user, "project_id": pid}
    if cmd == "backup":
        return maintenance.snapshot(store, "host")
    if cmd == "verify-backup":
        return maintenance.verify_latest(store)
    if cmd == "export-backup":
        from .backup_export import export_backup

        return export_backup(store, args.recipient_file, args.sha256, args.output)
    if cmd == "activate":
        require(args.source_stopped.strip(), "Record evidence that the source is stopped")
        maintenance.activate(store, args.source_stopped)
        return {"activated": True, "restart_required": True}
    if cmd == "doctor":
        with sqlite3.connect(cfg.database) as db:
            verify(db)
        with store.tx(write=False) as tx:
            return {
                "schema": SCHEMA_VERSION,
                "version": __version__,
                "origin": cfg.origin,
                "database": "ok",
                "dashboard": (STATIC / "index.html").is_file(),
                "fenced": tx.meta("fenced", False),
                "initialized": bool(tx.one("SELECT 1 FROM users")),
                "local_worker": cfg.local_worker,
            }
    with store.tx() as tx:
        if cmd == "projects":
            return tx.all("SELECT id,name FROM projects")
        require(not tx.meta("fenced"), "Restored installation is fenced")
        if cmd == "token":
            return local_token(tx, args)
        if cmd == "bind-gemini":
            from .gemini.policy import bind

            return bind(
                tx,
                transfer.host_owner(tx, args.project),
                args.coordinator,
                args.executor,
                args.credential_id,
                args.replace,
            )
        if cmd in ("configure", "prepare"):
            return configure(store, tx, args)
        if cmd == "migrate":
            return migrate(tx, args)


def main():
    os.umask(0o077)
    try:
        args = arguments()
        result = run(args)
        if result is not None:
            print(json.dumps(result, indent=2))
            if (
                (args.cmd != "status" or args.check)
                and isinstance(result, dict)
                and "checks" in result
                and result.get("ok") is False
            ):
                sys.exit(1)
    except KeyboardInterrupt:
        return
    except ValidationError as exc:
        sys.exit("Invalid fields: " + ", ".join(".".join(map(str, e["loc"])) for e in exc.errors()))
    except HTTPException as exc:
        sys.exit(exc.detail)
    except (ValueError, OSError, AdapterError, RunError) as exc:
        sys.exit(str(exc))
    except (sqlite3.Error, KeyError, TypeError) as exc:
        sys.exit(f"Operation failed ({type(exc).__name__}). Check configuration, IDs, and uniqueness.")


if __name__ == "__main__":
    main()
