"""Independently reviewed work breakdowns with explicit launch and scoped rebuilds."""

from . import planning, reviews, threadplans
from .events import emit, record_once
from .models import Task, WorkSpec
from .security import digest, json_text, now, redact, require, uid

ROOT = "integration"


def parts(spec):
    return {**{item.ref: item for item in spec.parts}, ROOT: spec.integration}


def inputs(spec):
    return {**{item.ref: item.requires for item in spec.parts}, ROOT: [item.ref for item in spec.parts]}


def projection(tx, row):
    return tx.all(
        "SELECT s.ref,s.retained,t.id,t.title,t.agent_id,t.status,t.revision,t.current_run,t.superseded_by "
        "FROM plan_steps s JOIN tasks t ON t.id=s.task_id WHERE s.project_id=? AND s.plan_id=? ORDER BY s.rowid",
        row["project_id"],
        row["id"],
    )


def read(tx, actor, key):
    actor.need("read")
    plan = tx.get("work_plans", actor.project, key)
    if actor.kind != "user":
        require(
            actor.kind == "agent"
            and actor.id in (plan["lead_id"], plan["requester"])
            and tx.get("agents", actor.project, actor.id)["boundary"] == plan["boundary"],
            "Unrelated plan",
            403,
        )
    return {**plan, "steps": projection(tx, plan)}


def page(tx, actor, before, limit):
    actor.human()
    actor.need("read")
    rows = tx.all(
        "SELECT rowid AS cursor,id,title,revision,status,requester,lead_id,previous,successor,thread_task,created_at,launched_at "
        "FROM work_plans WHERE project_id=? AND (?=0 OR rowid<?) ORDER BY rowid DESC LIMIT ?",
        actor.project,
        before,
        before,
        limit + 1,
    )
    for row in rows[:limit]:
        row["steps"] = projection(tx, {**row, "project_id": actor.project})
    return dict(items=rows[:limit], before=rows[limit - 1]["cursor"] if len(rows) > limit else None)


def author(tx, actor):
    actor.need("dispatch", "read")
    require(
        actor.kind == "user"
        or (
            actor.kind == "agent" and tx.get("agents", actor.project, actor.id)["role"] == "coordinator"
        ),
        "A coordinator or project operator is required",
        403,
    )


def choose(tx, actor, spec):
    from .orchestrator import select_agent

    author(tx, actor)
    lead = tx.get("agents", actor.project, spec.lead_id)
    require(
        lead["id"] != actor.id
        and lead["enabled"]
        and lead["role"] == "coordinator"
        and {"read", "approve"} <= set(lead["permissions"]),
        "Choose a separate authorized plan reviewer",
        403,
    )
    prior = set()
    for item in spec.parts:
        require(
            item.ref != ROOT
            and item.ref not in prior
            and len(item.requires) == len(set(item.requires))
            and set(item.requires) <= prior,
            "Use unique references and list each dependency after its prerequisite",
            422,
        )
        require(
            planning.goal_key(item.title) != planning.goal_key(spec.title),
            "Give each part a title distinct from the entire plan",
            422,
        )
        prior.add(item.ref)
    project = tx.one("SELECT * FROM projects WHERE id=?", actor.project)
    agents = {}
    known_services = {}
    dependencies = inputs(spec)
    for ref, part in parts(spec).items():
        request = Task(
            **part.model_dump(exclude={"ref", "title", "requires"}),
            title=spec.title,
            lead_id=lead["id"],
            boundary=lead["boundary"],
        )
        agent = select_agent(tx, actor, request, project)
        if ref == ROOT:
            reviews.artifact_policy(agent, part.text_artifact)
        require(
            part.timeout <= project["policy"].get("max_timeout", 86400),
            "Timeout exceeds project limit",
            422,
        )
        require(agent["id"] != lead["id"], "The plan reviewer cannot implement any part", 403)
        known_services[ref] = bool(reviews.family(agent)) and all(
            known_services[d] for d in dependencies[ref]
        )
        require(
            part.acceptance == "small" or known_services[ref],
            "Identify each contributing service for independent reviews",
            422,
        )
        agents[ref] = {
            k: agent.get(k)
            for k in (
                "id",
                "provider",
                "worker_id",
                "adapter",
                "boundary",
                "service_id",
                "connection_id",
            )
        }
        if agent["connection_id"]:
            agents[ref]["identity_digest"] = digest(
                tx.get("connections", actor.project, agent["connection_id"])["identity"] or ""
            )
        agents[ref]["account_digest"] = digest(agent["account"])
        agents[ref]["model"] = part.model or next(iter(agent["models"]), None)
    return lead["boundary"], agents


def compare(tx, actor, spec, boundary, session=None):
    found = planning.matches(tx, actor, spec.goal, boundary, session, title=spec.title)
    require(
        {r["id"] for r in found} == set(spec.distinct_tasks) and (not found or spec.overlap_note),
        "Compare existing tasks before proposing or launching this plan",
    )
    require(
        not tx.one(
            "SELECT 1 FROM work_plans WHERE project_id=? AND boundary=? AND requester=? "
            "AND status IN ('pending','approved') AND json_extract(material,'$.goal_key')=?",
            actor.project,
            boundary,
            actor.id,
            planning.goal_key(spec.goal),
        ),
        "Review the outstanding proposal for this goal",
    )


def propose(tx, actor, body, *, thread_task=None):
    author(tx, actor)
    if thread_task:
        threadplans.authority(actor)

    def create():
        spec = WorkSpec.model_validate(body.model_dump(exclude={"request_id", "reply"}))
        boundary, agents = choose(tx, actor, spec)
        thread = None
        session = None
        if thread_task:
            thread = threadplans.prepare(tx, actor, thread_task, spec, agents, body.reply)
            session = tx.get("tasks", actor.project, thread_task)["session_id"]
        compare(tx, actor, spec, boundary, session)
        return save(tx, actor, spec, boundary, agents, thread=thread)

    operation = "propose_plan" if not thread_task else "plan_thread_" + thread_task
    return record_once(tx, actor, body.request_id, operation, body.model_dump(), create)


def save(tx, actor, spec, boundary, agents, previous=None, rebuild=None, thread=None):
    from .orchestrator import request_approval

    key = uid("pln")
    material = dict(
        plan_id=key,
        requester=actor.id,
        spec=spec.model_dump(),
        agents=agents,
        inputs=inputs(spec),
        goal_key=planning.goal_key(spec.goal),
        previous=previous,
        rebuild=rebuild,
    )
    if thread:
        material["thread"] = thread
    require(redact(material) == material, "Remove credentials from this plan", 422)
    revision = digest(json_text(material))
    gate = request_approval(
        tx,
        actor,
        "work_plan",
        "Review the entire work breakdown, evidence required and integration criteria.",
        revision=revision,
    )
    tx.add(
        "work_plans",
        id=key,
        project_id=actor.project,
        title=spec.title,
        boundary=boundary,
        requester=actor.id,
        lead_id=spec.lead_id,
        revision=revision,
        material=material,
        status="pending",
        approval_id=gate["id"],
        thread_task=thread["task_id"] if thread else None,
        previous=previous,
        created_at=now(),
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "plan.proposed",
        recipients=[actor.id, spec.lead_id],
        plan_id=key,
        revision=revision,
    )
    return dict(id=key, approval_id=gate["id"], revision=revision, status="pending")


def reviewer(tx, actor, row):
    if (
        not row
        or actor.kind != "agent"
        or row["lead_id"] != actor.id
        or not {"read", "approve"} <= actor.grants
        or row["status"] != "pending"
    ):
        return False
    lead = tx.get("agents", actor.project, actor.id)
    return lead["enabled"] and lead["role"] == "coordinator" and lead["boundary"] == row["boundary"]


def from_gate(tx, actor, gate):
    return tx.one(
        "SELECT * FROM work_plans WHERE project_id=? AND approval_id=?", actor.project, gate["id"]
    )


def present(tx, actor, gate):
    plan = from_gate(tx, actor, gate)
    allowed = reviewer(tx, actor, plan)
    if not plan or (actor.kind == "agent" and not allowed):
        return None
    return {
        **gate,
        "title": plan["title"],
        "can_decide": bool(allowed),
        "plan_id": plan["id"],
        "submission": plan["material"],
    }


def decide(tx, actor, gate, body):
    row = from_gate(tx, actor, gate)
    require(reviewer(tx, actor, row), "Only the appointed coordinator can decide this plan", 403)
    require(
        gate["revision"] == body.revision == row["revision"] == digest(json_text(row["material"])),
        "Read this exact plan revision",
    )
    state = "approved" if body.approve else "rejected"
    tx.edit("work_plans", row["id"], status=state)
    tx.edit(
        "approvals",
        gate["id"],
        status=state,
        decision=redact(body.note),
        decided_by=actor.id,
        decided_at=now(),
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "approval." + state,
        kind=gate["kind"],
        plan_id=row["id"],
        revision=row["revision"],
        approval_id=gate["id"],
        recipients=[actor.id, row["requester"]],
    )
    return tx.get("approvals", actor.project, gate["id"])


def withdraw(tx, actor, body):
    actor.need("dispatch")
    row = read(tx, actor, body.plan_id)
    require(
        actor.id == row["requester"] or (actor.interactive and "manage" in actor.grants),
        "Only the original proposer or owner can withdraw",
        403,
    )
    if row["thread_task"]:
        threadplans.authority(actor)
    require(row["status"] in {"approved", "pending"}, "Plan cannot be withdrawn")
    tx.sql(
        "UPDATE approvals SET status='withdrawn',decided_at=? WHERE id=? AND status='pending'",
        now(),
        row["approval_id"],
    )
    tx.edit("work_plans", row["id"], status="withdrawn")
    emit(
        tx,
        actor.project,
        actor.id,
        "plan.withdrawn",
        note=redact(body.note),
        plan_id=row["id"],
        recipients=[row["requester"], row["lead_id"]],
    )
    return {"status": "withdrawn"}


def impact(tx, row, ref, note):
    require(row["status"] == "launched" and not row["successor"], "Select the latest launched version")
    spec = WorkSpec.model_validate(row["material"]["spec"])
    nodes = {s["ref"]: s for s in projection(tx, row)}
    require(
        set(nodes) == set(parts(spec)) and ref in nodes, "Expected a complete plan and a declared part"
    )
    require(
        nodes[ROOT]["status"] in {"failed", "changes_requested"},
        "Only a failed or returned integration can be rebuilt. Reconcile timeouts or interruptions first.",
    )
    require(
        all(s["status"] == "succeeded" and s["revision"] for k, s in nodes.items() if k != ROOT),
        "Every prior input must still be accepted",
    )
    affected = {ref}
    for name, parents in inputs(spec).items():
        if affected.intersection(parents):
            affected.add(name)
    for name in affected:
        task = tx.get("tasks", row["project_id"], nodes[name]["id"])
        require(task["ownership"] == "local" and not task["superseded_by"], "Plan has already changed")
        require(
            not tx.one(
                "SELECT 1 FROM dependencies d JOIN tasks t ON t.id=d.task_id WHERE d.depends_on=? "
                "AND t.id NOT IN (SELECT task_id FROM plan_steps WHERE plan_id=?) AND t.superseded_by IS NULL",
                task["id"],
                row["id"],
            ),
            "Check dependencies outside this plan before replacing the part",
        )
        require(
            not tx.one(
                "SELECT 1 FROM followups WHERE task_id=? AND kind='internal' "
                "AND status NOT IN ('closed','withdrawn')",
                task["id"],
            ),
            "Resolve open blockers first",
        )
        require(
            not tx.one(
                "SELECT 1 FROM release_decisions d WHERE d.task_id=? AND d.decision='allow' "
                "AND NOT EXISTS(SELECT 1 FROM release_decisions newer WHERE newer.previous=d.id)",
                task["id"],
            ),
            "Revoke outstanding release permissions before replacing a delivery",
        )
    return dict(ref=ref, note=note, replace=sorted(affected), previous_steps=nodes)


def rebuild(tx, actor, body):
    author(tx, actor)

    def create():
        row = read(tx, actor, body.plan_id)
        require(actor.id == row["requester"], "Only the original proposer can rebuild", 403)
        require(
            row["revision"] == body.revision
            and not tx.one(
                "SELECT 1 FROM work_plans WHERE previous=? AND status IN ('pending','approved','launched')",
                row["id"],
            ),
            "Review the existing version or proposal first",
        )
        changes = impact(tx, row, body.ref, body.note)
        spec = WorkSpec.model_validate(row["material"]["spec"])
        boundary, agents = choose(tx, actor, spec)
        require(
            agents == row["material"]["agents"] and boundary == row["boundary"],
            "Reconfirm the original assignments",
        )
        thread = None
        if row["thread_task"]:
            target = changes["previous_steps"][ROOT]["id"]
            thread = threadplans.prepare(tx, actor, target, spec, agents, body.reply, replacing=True)
        else:
            require(body.reply is None, "Only a linked plan can request a thread reply", 422)
        return save(
            tx, actor, spec, boundary, agents, previous=row["id"], rebuild=changes, thread=thread
        )

    payload = body.model_dump()
    if not body.reply:
        payload.pop("reply")
    return record_once(tx, actor, body.request_id, "rebuild_plan", payload, create)


def approved(tx, actor, row, revision):
    gate = tx.get("approvals", actor.project, row["approval_id"])
    require(
        row["status"] == "approved"
        and gate["kind"] == "work_plan"
        and gate["status"] == "approved"
        and gate["decided_by"] == row["lead_id"]
        and gate["revision"] == row["revision"] == revision == digest(json_text(row["material"])),
        "Launch only this exact approved version",
    )
    data = row["material"]
    spec = WorkSpec.model_validate(data["spec"])
    boundary, agents = choose(tx, actor, spec)
    require(
        agents == data["agents"]
        and row["boundary"] == boundary
        and row["lead_id"] == spec.lead_id
        and data["requester"] == actor.id
        and data["inputs"] == inputs(spec)
        and data["plan_id"] == row["id"],
        "This reviewed assignment changed. Withdraw and review again.",
    )
    threadplans.fresh(tx, actor, row, spec, agents)
    if rebuilt := data.get("rebuild"):
        original = tx.get("work_plans", actor.project, row["previous"])
        require(
            impact(tx, original, rebuilt["ref"], rebuilt["note"]) == rebuilt,
            "Prior tasks changed. Withdraw this replacement and review the current evidence.",
        )
    return spec


def launch(tx, actor, body):
    from .orchestrator import create_task

    author(tx, actor)
    row = read(tx, actor, body.plan_id)
    require(actor.id == row["requester"], "Only the original proposer can launch", 403)
    require(row["revision"] == body.revision, "Review the exact approved plan")
    if row["status"] == "launched":
        return row
    spec = approved(tx, actor, row, body.revision)
    changes = row["material"].get("rebuild")
    old = changes["previous_steps"] if changes else {}
    ids = {}
    for index, (ref, part) in enumerate(parts(spec).items(), 1):
        keep = bool(changes and ref not in changes["replace"])
        if keep:
            ids[ref] = old[ref]["id"]
        else:
            payload = part.model_dump(exclude={"ref", "title", "requires"})
            if changes:
                payload["approval"] = "founder"
                payload["reason"] = (
                    "Check prior side effects and the scope of this replacement before running."
                )
                payload["prompt"] += "\n\nRecheck after feedback\n" + changes["note"]
            if ref == ROOT:
                prior = [old[ROOT]["id"]] if changes else []
                require(
                    len(spec.distinct_tasks) + len(prior) <= 50,
                    "Narrow the goal and title before comparing more than 50 tasks",
                )
                payload.update(
                    goal=spec.goal,
                    scope=spec.scope,
                    composite=True,
                    distinct_tasks=[*spec.distinct_tasks, *prior],
                    overlap_note=changes["note"] if changes else spec.overlap_note,
                )
            else:
                payload["scope"] = spec.scope
            request = Task(
                **payload,
                title=spec.title if ref == ROOT else part.title,
                depends_on=[ids[k] for k in row["material"]["inputs"][ref]],
                lead_id=spec.lead_id,
                boundary=row["boundary"],
            )
            linked = ref == ROOT and row["thread_task"]
            if linked and not changes:
                new = threadplans.integrate(tx, actor, row, request, index)
            else:
                source = (
                    threadplans.anchor_for_rebuild(tx, actor, row)["source_json"] if linked else None
                )
                new = create_task(
                    tx,
                    actor,
                    request,
                    workflow=row["id"],
                    stage=index,
                    source=source,
                    writeback=bool(linked),
                )
            ids[ref] = new["id"]
            if changes:
                previous = tx.get("tasks", actor.project, old[ref]["id"])
                tx.edit("tasks", previous["id"], superseded_by=new["id"])
                emit(
                    tx,
                    actor.project,
                    actor.id,
                    "task.superseded",
                    task=previous,
                    replacement=new["id"],
                    plan_id=row["id"],
                )
        tx.add(
            "plan_steps",
            project_id=actor.project,
            plan_id=row["id"],
            ref=ref,
            task_id=ids[ref],
            retained=int(keep),
        )
    if changes:
        tx.edit("work_plans", row["previous"], successor=row["id"])
    tx.edit("work_plans", row["id"], status="launched", launched_at=now())
    if row["thread_task"]:
        threadplans.attach(tx, actor, row, ids[ROOT])
    emit(
        tx,
        actor.project,
        actor.id,
        "plan.launched",
        plan_id=row["id"],
        revision=row["revision"],
        recipients=[actor.id, row["lead_id"]],
    )
    return read(tx, actor, row["id"])


def binding(tx, task):
    key = task.get("workflow_id")
    if not key or not key.startswith("pln_"):
        return None
    row = tx.get("work_plans", task["project_id"], key)
    material = row["material"]
    ids = {s["ref"]: s["id"] for s in projection(tx, row)}
    ref = next((k for k, v in ids.items() if v == task["id"]), None)
    expected = material["inputs"]
    result = {"id": key, "revision": row["revision"], "ref": ref, "complete": False}
    if (
        ref not in expected
        or set(ids) != set(expected)
        or digest(json_text(material)) != row["revision"]
    ):
        return result
    inputs = {k: ids[k] for k in expected[ref]}
    result["inputs"] = inputs
    gate = tx.get("approvals", row["project_id"], row["approval_id"])
    result["complete"] = bool(
        row["status"] == "launched"
        and gate["status"] == "approved"
        and gate["kind"] == "work_plan"
        and gate["decided_by"] == row["lead_id"] == task["lead_id"]
        and gate["revision"] == row["revision"]
        and material["plan_id"] == key
        and material["requester"] == task["requester"]
        and material["agents"][ref]["id"] == task["agent_id"]
        and set(inputs.values()) == {s["id"] for s in reviews.children(tx, task)}
    )
    return result
