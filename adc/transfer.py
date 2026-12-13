"""Provider-neutral, offline shadow inventory with an explicit single-owner handoff."""

from typing import Literal

from pydantic import Field

from .events import emit
from .identity import Actor
from .models import Boundary, Identifier, Model, Name, Note, Progress, Task
from .orchestrator import create_task
from .security import digest, json_text, now, redact, require, uid


class Record(Model):
    external_key: Identifier
    owner: Name
    agent_id: Identifier
    boundary: Boundary
    account: Name
    permissions: list[str]
    title: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=65536)
    status: Name
    dependencies: list[Identifier] = []
    history: list[dict]
    evidence: list[Note]
    notifications: list[dict]
    source: dict
    session: dict | None = None
    model: Name | None = None
    result: dict | None = None
    priority: int = Field(default=0, ge=-10, le=10)


class Bundle(Model):
    version: Literal[1]
    tasks: list[Record] = Field(min_length=1, max_length=10000)


def inspect(tx, pid, record):
    key = record.external_key
    previous = tx.one("SELECT * FROM imports WHERE project_id=? AND external_key=?", pid, key)
    fields = record.model_dump()
    require(
        record.owner != "local" and redact(fields) == fields,
        "Remove credentials and use the original owner",
        422,
    )
    fingerprint = digest(json_text(fields))
    agent = tx.get("agents", pid, record.agent_id)
    problems = []
    if record.boundary != agent["boundary"] or agent["account"] != record.account:
        problems.append("identity")
    if set(agent["permissions"]) != set(record.permissions):
        problems.append("permissions")
    if record.model and record.model not in agent["models"]:
        problems.append("model")
    if record.status not in {"queued", "succeeded"}:
        problems.append("reconcile_status")
    if record.session:
        session = record.session
        Progress(
            kind="checkpoint",
            event_id="import",
            external_session=session.get("external_id"),
            link=session.get("link"),
            checkpoint=session.get("checkpoint"),
        )
        if len(json_text(session.get("checkpoint"))) > 65536:
            problems.append("checkpoint_size")
        if tx.one(
            "SELECT 1 FROM sessions WHERE agent_id=? AND external_id=?",
            record.agent_id,
            session.get("external_id"),
        ):
            problems.append("session_already_bound")
    if record.status == "queued" and (not agent["enabled"] or "execute" not in agent["permissions"]):
        problems.append("executor_unavailable")
    if previous and previous["owner"] == "local":
        problems.append("local_owner")
    return {
        "external_key": key,
        "fingerprint": fingerprint,
        "changed": not previous or previous["fingerprint"] != fingerprint,
        "differences": problems,
    }


def inventory(tx, actor, bundle, stage=False):
    actor.need("founder")
    pid = actor.project
    keys = {r.external_key for r in bundle.tasks}
    require(len(keys) == len(bundle.tasks), "Duplicate source ID")
    report = []
    for record in bundle.tasks:
        row = inspect(tx, pid, record)
        if stage:
            require("local_owner" not in row["differences"], "Conflicting local task owner")
            require(
                not tx.one(
                    "SELECT 1 FROM imports WHERE project_id=? AND external_key=? AND task_id IS NOT NULL",
                    pid,
                    record.external_key,
                ),
                "Released record is retained as history. Use a new generation ID.",
            )
            tx.sql(
                "INSERT OR REPLACE INTO imports(project_id,external_key,fingerprint,snapshot,owner,updated_at) "
                "VALUES(?,?,?,?,?,?)",
                pid,
                record.external_key,
                row["fingerprint"],
                record.model_dump(),
                record.owner,
                now(),
            )
        report.append(row)
    if stage:
        emit(tx, pid, actor.id, "migration.staged", count=len(report))
    return report


def archive(tx, actor, record, deps, source):
    """Preserve source results without synthesizing an execution or approval in ADC."""
    pid = actor.project
    agent = tx.get("agents", pid, record.agent_id)
    for parent in deps:
        dep = tx.get("tasks", pid, parent)
        require(dep["status"] == "succeeded", "Unresolved dependency")
        require(
            tx.get("agents", pid, dep["agent_id"])["boundary"] == record.boundary,
            "Account boundary mismatch",
        )
    session = tx.add(
        "sessions",
        id=uid("ses"),
        project_id=pid,
        agent_id=agent["id"],
        worker_id=agent["worker_id"],
        status="succeeded",
        created_at=now(),
        updated_at=now(),
    )
    task = tx.add(
        "tasks",
        id=uid("tsk"),
        project_id=pid,
        title=record.title,
        prompt=record.prompt,
        agent_id=agent["id"],
        worker_id=agent["worker_id"],
        session_id=session["id"],
        model=record.model,
        priority=record.priority,
        status="succeeded",
        timeout=900,
        requester=actor.id,
        source_json=source,
        writeback=False,
        created_at=now(),
        updated_at=now(),
        ownership="local",
        result=record.result,
    )
    for parent in deps:
        tx.add("dependencies", task_id=task["id"], depends_on=parent)
    return task


def adopt(tx, actor, key, fingerprint, release_evidence):
    actor.need("founder")
    pid = actor.project
    row = tx.one("SELECT * FROM imports WHERE project_id=? AND external_key=?", pid, key)
    require(row and not row["task_id"] and row["owner"] != "local", "Task already handed off or missing")
    record = Record.model_validate(row["snapshot"])
    require(row["fingerprint"] == fingerprint, "Source snapshot has changed")
    require(
        release_evidence.strip() and not inspect(tx, pid, record)["differences"],
        "Require evidence of release, compatible permissions, a stopped source and matching identity",
    )
    deps = []
    for parent in record.dependencies:
        mapped = tx.one(
            "SELECT task_id FROM imports WHERE project_id=? AND external_key=? AND owner='local'",
            pid,
            parent,
        )
        require(mapped and mapped["task_id"], "Adopt dependencies before this task")
        deps.append(mapped["task_id"])
    source = {"import_key": key, "original": record.source}
    if record.status == "succeeded":
        require(record.result and record.evidence, "Completed imports need a source result and evidence")
        task = archive(tx, actor, record, deps, source)
    else:
        task = create_task(
            tx,
            actor,
            Task(
                title=record.title,
                prompt=record.prompt,
                agent_id=record.agent_id,
                model=record.model,
                priority=record.priority,
                depends_on=deps,
                approval="founder",
                reason="Review the migration, notification rules and source release before executing.",
            ),
            source=source,
        )
    task_id = task["id"]
    tx.edit("tasks", task_id, external_key=key, evidence=record.evidence)
    if record.session:
        session = record.session
        tx.edit(
            "sessions",
            task["session_id"],
            external_id=session.get("external_id"),
            checkpoint=session.get("checkpoint"),
            link=session.get("link"),
        )
    tx.sql(
        "UPDATE imports SET owner='local',task_id=?,updated_at=? WHERE project_id=? AND external_key=?",
        task_id,
        now(),
        pid,
        key,
    )
    emit(
        tx,
        pid,
        actor.id,
        "migration.adopted",
        task=task,
        prior_owner=record.owner,
        original_status=record.status,
        release_evidence=release_evidence,
        fingerprint=fingerprint,
    )
    return {"task_id": task_id, "external_key": key}


def continuations(tx, pid, key):
    return tx.all(
        "SELECT * FROM tasks WHERE project_id=? AND json_extract(source_json,'$.import_lineage')=? "
        "ORDER BY rowid",
        pid,
        key,
    )


def release(tx, actor, key, evidence):
    actor.need("founder")
    pid = actor.project
    row = tx.one(
        "SELECT * FROM imports WHERE project_id=? AND external_key=? AND owner='local'", pid, key
    )
    require(row and evidence.strip(), "Expected a locally owned task and rollback evidence")
    group = [tx.get("tasks", pid, row["task_id"]), *continuations(tx, pid, key)]
    ids = [t["id"] for t in group]
    for task in group:
        require(
            task["status"] not in {"dispatched", "accepted", "running", "cancelling"},
            "Stop and verify execution first",
        )
        require(
            not tx.one(
                "SELECT 1 FROM dependencies d JOIN tasks t ON t.id=d.task_id WHERE d.depends_on=? "
                "AND t.ownership='local' AND t.id NOT IN (SELECT value FROM json_each(?))",
                task["id"],
                ids,
            ),
            "Release dependents first",
        )
        require(
            not tx.one(
                "SELECT 1 FROM actions WHERE task_id=? AND status IN "
                "('queued','sending','uncertain','awaiting_approval')",
                task["id"],
            ),
            "Resolve writebacks first",
        )
        require(
            not tx.one(
                "SELECT 1 FROM followups WHERE task_id=? AND kind='internal' AND status NOT IN ('closed','withdrawn')",
                task["id"],
            ),
            "Resolve or withdraw internal blockers first",
        )
    for task in group:
        tx.edit("tasks", task["id"], ownership="released")
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? WHERE task_id=? AND status='pending'",
            now(),
            task["id"],
        )
        emit(tx, pid, actor.id, "migration.released", task=task, evidence=[evidence])
    tx.sql(
        "UPDATE imports SET owner=?,updated_at=? WHERE project_id=? AND external_key=?",
        row["snapshot"]["owner"],
        now(),
        pid,
        key,
    )
    return export(tx, pid, key)


def export_task(tx, pid, task):
    return dict(
        task=task,
        session=tx.get("sessions", pid, task["session_id"]),
        prior_sessions=tx.all(
            "SELECT DISTINCT s.* FROM sessions s JOIN runs r ON s.id=r.session_id "
            "WHERE r.task_id=? AND s.id<>?",
            task["id"],
            task["session_id"],
        ),
        runs=tx.all("SELECT * FROM runs WHERE task_id=? ORDER BY attempt", task["id"]),
        logs=tx.all(
            "SELECT l.* FROM logs l JOIN runs r ON l.run_id=r.id WHERE r.task_id=? ORDER BY l.seq",
            task["id"],
        ),
        dependencies=tx.all("SELECT depends_on FROM dependencies WHERE task_id=?", task["id"]),
        writebacks=tx.all("SELECT * FROM actions WHERE task_id=?", task["id"]),
        approvals=tx.all("SELECT * FROM approvals WHERE task_id=?", task["id"]),
        submissions=tx.all("SELECT * FROM submissions WHERE task_id=?", task["id"]),
        events=tx.all("SELECT * FROM events WHERE task_id=? ORDER BY seq", task["id"]),
    )


def export(tx, pid, key):
    row = tx.one("SELECT * FROM imports WHERE project_id=? AND external_key=?", pid, key)
    require(row, "Unknown migration record", 404)
    if row["task_id"]:
        row.update(export_task(tx, pid, tx.get("tasks", pid, row["task_id"])))
        row["continuations"] = [export_task(tx, pid, t) for t in continuations(tx, pid, key)]
    return row


def host_owner(tx, project):
    require(tx.one("SELECT 1 FROM projects WHERE id=?", project), "Unknown project", 404)
    require(tx.meta("setup_project") != project, "Complete initial owner setup first")
    return Actor("host", "user", project, frozenset({"founder", "dispatch", "manage", "read"}))
