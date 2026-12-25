"""Worker pairing, runtime isolation and independent agent registration."""

from fastapi import APIRouter, Depends, Request

from .adapters.catalog import AGENTS, MANAGED
from .agent_evidence import client_access, last_delegation
from .events import emit
from .execution import pulse
from .gemini import policy as gemini
from .identity import NODE_GRANTS, Actor, issue, manager, member, reader
from .mcp_policy import CONTACT_SCOPE
from .models import (
    Agent,
    AgentProfile,
    CapabilityRecord,
    Enable,
    Enroll,
    Grants,
    Heartbeat,
    Worker,
    WorkerProfile,
)
from .orchestrator import halt_execution
from .security import digest, now, redact, require, uid
from .tool_access import revoke_grants

router = APIRouter(prefix="/api/v1")
P = "/projects/{project_id}"


def register_worker(tx, actor, body, managed_enabled):
    managed = body.kind == "managed"
    require(not managed or managed_enabled, "Managed worker disabled on this installation")
    worker = tx.add(
        "workers",
        id=uid("wrk"),
        project_id=actor.project,
        **body.model_dump(),
        created_at=now(),
        enabled=True,
        adapters=[],
        resources={},
        heartbeat=None,
    )
    emit(tx, actor.project, actor.id, "worker.registered", worker_id=worker["id"], kind=body.kind)
    if managed:
        return worker
    return {**worker, **pairing_code(tx, worker)}


def pairing_code(tx, worker):
    require(worker["kind"] != "managed" and worker["enabled"], "Cannot pair this worker")
    tx.sql(
        "UPDATE credentials SET revoked_at=? WHERE subject=? AND kind='pair' AND revoked_at IS NULL",
        now(),
        worker["id"],
    )
    pair = issue(tx, "pair", worker["id"], worker["project_id"], [], "One-use enrollment", 900)
    return {"code": pair["token"], "expires_at": pair["expires_at"]}


def register_agent(tx, actor, body):
    from .pilots import restricted

    if restricted(tx, actor.project):
        require(
            body.boundary == "organization" and body.adapter in {"text", "external"},
            "Use an organization identity with an external client or a text executor in this sandbox",
            403,
        )
    require(body.provider in AGENTS, "Select a known provider or custom", 422)
    if body.service_id:
        require(
            body.provider in ("custom", "local-model"),
            "Built-in service families cannot be relabeled",
            422,
        )
        require(redact(body.service_id) == body.service_id, "Use a public service identifier", 422)
    if body.provider != "custom":
        require(
            AGENTS[body.provider]["adapter"] == body.adapter
            or (body.adapter == "external" and AGENTS[body.provider]["external_client"]),
            "Adapter does not match this client",
            422,
        )
    else:
        require(
            body.adapter == "external" or body.adapter.startswith("custom-"), "Use a custom adapter", 422
        )
    if body.adapter == "external":
        require(not body.worker_id, "External agents claim with their own credentials", 422)
    else:
        require(body.worker_id, "Choose an execution worker", 422)
        worker = tx.get("workers", actor.project, body.worker_id)
        require(worker["enabled"], "Worker disabled")
        if worker["kind"] == "managed":
            require(body.adapter in MANAGED, "Managed nodes only support bundled adapters", 422)
        else:
            require(body.adapter != "model-api", "Model API credentials stay on the control plane", 422)
            conflicts = tx.one(
                "SELECT 1 FROM agents WHERE worker_id=? AND (boundary<>? OR "
                "(adapter=? AND adapter<>'text' AND account<>?))",
                body.worker_id,
                body.boundary,
                body.adapter,
                body.account,
            )
            require(not conflicts, "Use a separate worker for another boundary or CLI account")
    if body.adapter == "local-model":
        require(len(body.models) == 1, "Select the exact local model pinned by this worker", 422)
        pin = worker["resources"].get("local_model")
        require(
            not pin or pin == body.models[0], "The worker is configured for a different local model", 422
        )
    if body.adapter == "model-api":
        require(body.connection_id and body.models, "Select a model API connection and model", 422)
        conn = tx.get("connections", actor.project, body.connection_id)
        require(
            conn["provider"] == body.provider
            and conn["boundary"] == body.boundary
            and conn["status"] == "connected",
            "Connection provider, boundary or test status does not match",
            422,
        )
    else:
        require(not body.connection_id, "This adapter does not consume model API credentials", 422)
    require(body.adapter != "text" or not body.models, "The text adapter does not use a model", 422)
    created = tx.add(
        "agents",
        id=uid("agt"),
        project_id=actor.project,
        **body.model_dump(),
        created_at=now(),
        enabled=True,
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "agent.registered",
        agent_id=created["id"],
        provider=body.provider,
        worker_id=body.worker_id,
        permissions=body.permissions,
    )
    return created


def list_workers(tx, pid, lease):
    result = tx.all(
        "SELECT w.*,(SELECT COUNT(*) FROM runs WHERE actor=w.id AND ended_at IS NULL) AS busy, "
        "(SELECT MAX(c.expires_at) FROM credentials c WHERE c.kind='worker' AND c.subject=w.id "
        "AND c.project_id=w.project_id AND c.revoked_at IS NULL) AS credential_expires_at "
        "FROM workers w WHERE project_id=? ORDER BY created_at DESC",
        pid,
    )
    for w in result:
        w["availability"] = (
            "disabled"
            if not w["enabled"]
            else "unknown"
            if not w["heartbeat"]
            else "disconnected"
            if w["kind"] != "managed" and (w["credential_expires_at"] or 0) <= now()
            else "online"
            if w["heartbeat"] > now() - lease
            else "offline"
        )
    return result


def list_agents(tx, pid, lease):
    workers = {r["id"]: r for r in list_workers(tx, pid, lease)}
    rows = tx.all("SELECT * FROM agents WHERE project_id=? ORDER BY created_at DESC", pid)
    access = client_access(tx, pid, rows, lease)
    for a in rows:
        worker = workers.get(a["worker_id"])
        if pin := gemini.lookup(tx, a):
            a["gemini_gateway"] = {
                "executor_id": pin["executor_id"],
                "available": bool(gemini.active(tx, a)),
                "bound_at": pin["bound_at"],
                "key_expires_at": tx.get("credentials", pid, pin["credential_id"])["expires_at"],
            }
        if a["id"] in access:
            client = a["client_access"] = access[a["id"]]
            state = client["state"]
            if state in {"registered", "awaiting_contact"}:
                state = "unknown"
            elif state == "needs_refresh":
                state = "disconnected"
        elif not a["enabled"]:
            state = "disabled"
        elif worker:
            state = worker["availability"]
            login = worker["resources"].get("cli_login") or {}
            if state == "online" and login.get(a["adapter"]) is False:
                state = "disconnected"
            elif (
                state == "online"
                and a["adapter"] == "local-model"
                and (
                    a["adapter"] not in worker["adapters"]
                    or worker["resources"].get("local_model") not in a["models"]
                )
            ):
                state = "disconnected"
            elif state == "online" and a["adapter"] not in worker["adapters"]:
                state = "unsupported"
            if (
                a["connection_id"]
                and tx.get("connections", pid, a["connection_id"])["status"] != "connected"
            ):
                state = "disconnected"
        else:
            state = "disconnected"
        a["availability"] = state
    return rows


@router.post(P + "/workers", status_code=201)
def add_worker(body: Worker, request: Request, actor: Actor = Depends(manager)):
    store = request.app.state.store
    with store.tx() as tx:
        return register_worker(tx, actor, body, store.settings.local_worker)


@router.get(P + "/workers")
def workers(request: Request, actor: Actor = Depends(reader)):
    store = request.app.state.store
    with store.tx(write=False) as tx:
        return list_workers(tx, actor.project, store.settings.lease_seconds)


@router.post(P + "/workers/{worker_id}/pair")
def pair(worker_id: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        result = pairing_code(tx, tx.get("workers", actor.project, worker_id))
        emit(tx, actor.project, actor.id, "worker.pair_requested", worker_id=worker_id)
        return result


@router.post("/enroll")
def enroll(body: Enroll, request: Request):
    with request.app.state.store.tx() as tx:
        card = tx.one(
            "SELECT * FROM credentials WHERE kind='pair' AND hash=? AND revoked_at IS NULL "
            "AND expires_at>?",
            digest(body.code),
            now(),
        )
        require(card, "Invalid, expired or consumed pairing code", 401)
        worker = tx.get("workers", card["project_id"], card["subject"])
        require(worker["enabled"], "Worker disabled", 403)
        require(
            not tx.one("SELECT 1 FROM runs WHERE actor=? AND ended_at IS NULL", worker["id"]),
            "Drain active leases before enrolling a replacement worker",
        )
        tx.sql(
            "UPDATE credentials SET revoked_at=? WHERE subject=? AND revoked_at IS NULL",
            now(),
            worker["id"],
        )
        tx.edit("workers", worker["id"], heartbeat=None, resources={}, adapters=[])
        result = issue(
            tx, "worker", worker["id"], card["project_id"], NODE_GRANTS, worker["name"], 90 * 86400
        )
        emit(tx, card["project_id"], worker["id"], "worker.enrolled", expires_at=result["expires_at"])
        return result


@router.post(P + "/heartbeat")
def heartbeat(body: Heartbeat, request: Request, actor: Actor = Depends(member)):
    actor.need("heartbeat")
    store = request.app.state.store
    with store.tx() as tx:
        worker = tx.get("workers", actor.project, actor.id)
        at = now()
        if not worker["heartbeat"] or worker["heartbeat"] <= at - store.settings.lease_seconds:
            emit(tx, actor.project, actor.id, "worker.online", adapters=body.adapters)
        tx.edit(
            "workers",
            actor.id,
            heartbeat=at,
            resources=body.resources.model_dump(),
            adapters=body.adapters,
        )
        return {
            **pulse(tx, actor, body.running, store.settings.lease_seconds),
            "capacity": worker["capacity"],
        }


@router.post(P + "/agents", status_code=201)
def add_agent(body: Agent, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return register_agent(tx, actor, body)


@router.get(P + "/agents")
def agents(request: Request, actor: Actor = Depends(reader)):
    store = request.app.state.store
    with store.tx(write=False) as tx:
        return list_agents(tx, actor.project, store.settings.lease_seconds)


def invalidate_mcp_codes(tx, agent_id):
    # A consent awaiting exchange must not regain authority if access is restored.
    tx.sql(
        "DELETE FROM oauth_states WHERE purpose='code' AND ? IN "
        "(json_extract(payload,'$.subject'),json_extract(payload,'$.alternate_subject'))",
        agent_id,
    )


def revoke_subscriptions(tx, agent_id):
    tx.sql("UPDATE subscriptions SET status='revoked',encrypted=NULL WHERE agent_id=?", agent_id)
    tx.sql(
        "UPDATE deliveries SET status='cancelled' WHERE status!='delivered' AND subscription_id IN "
        "(SELECT id FROM subscriptions WHERE agent_id=?)",
        agent_id,
    )


@router.put(P + "/agents/{agent_id}/permissions")
def permissions(agent_id: str, body: Grants, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        agent = tx.get("agents", actor.project, agent_id)
        removed = set(agent["permissions"]) - set(body.permissions)
        if "execute" in removed:
            from .intake_receipts import invalidate

            invalidate(tx, actor.project, agent=agent_id)
            halt_execution(tx, actor, agent_id=agent_id)
        if "tools" in removed:
            revoke_grants(tx, actor, agent_id=agent_id)
        if "inbox" in removed:
            revoke_subscriptions(tx, agent_id)
        if removed & {"inbox", "dispatch"} or (removed and agent["provider"] == "gemini-agent"):
            from .alerts import disable

            disable(tx, agent_id)
        if removed:
            # A later grant must not silently restore privileges on an older credential.
            invalidate_mcp_codes(tx, agent_id)
            for record in tx.all(
                "SELECT id,scopes FROM credentials WHERE (subject=? OR alternate_subject=?) AND revoked_at IS NULL",
                agent_id,
                agent_id,
            ):
                scopes = sorted(set(record["scopes"]) - removed)
                if scopes and not ("inbox" in removed and CONTACT_SCOPE in scopes):
                    tx.edit("credentials", record["id"], scopes=scopes)
                else:
                    tx.edit("credentials", record["id"], revoked_at=now())
        tx.edit("agents", agent_id, permissions=body.permissions)
        emit(
            tx, actor.project, actor.id, "agent.permissions", agent_id=agent_id, grants=body.permissions
        )
        return tx.get("agents", actor.project, agent_id)


@router.put(P + "/{resource}/{item_id}/enabled")
def enabled(
    resource: str, item_id: str, body: Enable, request: Request, actor: Actor = Depends(manager)
):
    require(resource in {"agents", "workers"}, "Unsupported resource", 404)
    with request.app.state.store.tx() as tx:
        tx.get(resource, actor.project, item_id)
        tx.edit(resource, item_id, enabled=body.enabled)
        if not body.enabled:
            tx.sql(
                "UPDATE credentials SET revoked_at=? WHERE (subject=? OR alternate_subject=?) AND revoked_at IS NULL",
                now(),
                item_id,
                item_id,
            )
            if resource == "agents":
                from .alerts import disable
                from .intake_receipts import invalidate

                invalidate(tx, actor.project, agent=item_id)
                disable(tx, item_id)
                invalidate_mcp_codes(tx, item_id)
                tx.edit("agents", item_id, last_seen=None)
                revoke_subscriptions(tx, item_id)
                revoke_grants(tx, actor, agent_id=item_id)
                halt_execution(tx, actor, agent_id=item_id)
            else:
                tx.edit("workers", item_id, heartbeat=None)
                halt_execution(tx, actor, worker_id=item_id)
        emit(
            tx,
            actor.project,
            actor.id,
            resource[:-1] + (".enabled" if body.enabled else ".disabled"),
            subject=item_id,
        )
    return body


@router.post(P + "/agents/{agent_id}/ping")
def ping(agent_id: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        agent = tx.get("agents", actor.project, agent_id)
        require(agent["enabled"] and "inbox" in agent["permissions"], "Enable the agent's inbox first")
        return emit(
            tx, actor.project, actor.id, "connection.probe", recipients=[agent_id], agent_id=agent_id
        )


@router.put(P + "/agents/{agent_id}/profile")
def edit_agent(agent_id: str, body: AgentProfile, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        agent = tx.get("agents", actor.project, agent_id)
        require(agent["adapter"] != "text" or not body.models, "Text analysis has no model", 422)
        require(agent["adapter"] != "model-api" or body.models, "At least one model is required", 422)
        require(
            agent["adapter"] != "local-model" or body.models == agent["models"],
            "Register a new identity when changing the local model",
            422,
        )
        require(
            not tx.one(
                "SELECT 1 FROM tasks WHERE agent_id=? AND ownership='local' "
                "AND status IN ('blocked','awaiting_approval','queued','dispatched','accepted','running','cancelling') "
                "AND model IS NOT NULL AND model NOT IN (SELECT value FROM json_each(?))",
                agent_id,
                body.models,
            ),
            "Complete or cancel work using that model first",
        )
        if agent["role"] != body.role and agent["provider"] == "gemini-agent":
            from .alerts import disable

            disable(tx, agent_id)
            tx.sql(
                "UPDATE credentials SET revoked_at=? WHERE id IN (SELECT credential_id FROM gemini_bindings WHERE agent_id=?) AND revoked_at IS NULL",
                now(),
                agent_id,
            )
        if agent["role"] != body.role and (
            tx.settings.personal_clients or tx.settings.organization_project
        ):
            # Restoring a coordinator role must not restore its revoked grants.
            invalidate_mcp_codes(tx, agent_id)
            tx.sql(
                "UPDATE credentials SET revoked_at=? WHERE kind IN ('mcp','refresh') "
                "AND (subject=? OR alternate_subject=?) AND revoked_at IS NULL",
                now(),
                agent_id,
                agent_id,
            )
        tx.edit("agents", agent_id, **body.model_dump())
        emit(
            tx, actor.project, actor.id, "agent.profile_updated", agent_id=agent_id, **body.model_dump()
        )
        return tx.get("agents", actor.project, agent_id)


@router.put(P + "/workers/{worker_id}/profile")
def edit_worker(worker_id: str, body: WorkerProfile, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        tx.get("workers", actor.project, worker_id)
        tx.edit("workers", worker_id, **body.model_dump())
        emit(
            tx,
            actor.project,
            actor.id,
            "worker.profile_updated",
            worker_id=worker_id,
            **body.model_dump(),
        )
        return tx.get("workers", actor.project, worker_id)


@router.post(P + "/agents/{agent_id}/observations", status_code=201)
def observe(agent_id: str, body: CapabilityRecord, request: Request, actor: Actor = Depends(manager)):
    require(actor.interactive, "Use an interactive owner login", 403)
    with request.app.state.store.tx() as tx:
        tx.get("agents", actor.project, agent_id)
        return emit(
            tx, actor.project, actor.id, "agent.observation", agent_id=agent_id, **body.model_dump()
        )


@router.get(P + "/agents/{agent_id}/diagnostics")
def diagnostics(
    agent_id: str, request: Request, actor: Actor = Depends(reader), probe_id: str | None = None
):
    with request.app.state.store.tx(write=False) as tx:
        agent = tx.get("agents", actor.project, agent_id)
        probe = tx.one(
            "SELECT e.id,e.seq,e.at,r.at AS received_at FROM event_targets i "
            "JOIN events e ON e.seq=i.seq AND e.project_id=i.project_id "
            "LEFT JOIN receipts r ON r.event_id=e.id AND r.recipient=i.recipient "
            "WHERE i.project_id=? AND i.recipient=? AND e.type='connection.probe' "
            "AND json_extract(e.data,'$.agent_id')=i.recipient AND (? IS NULL OR e.id=?) "
            "ORDER BY i.seq DESC LIMIT 1",
            actor.project,
            agent_id,
            probe_id,
            probe_id,
        )
        delivery = tx.one(
            "SELECT d.id,d.delivered_at,d.event_id,d.status,d.attempts,d.last_error FROM deliveries d "
            "JOIN subscriptions s ON s.id=d.subscription_id WHERE s.agent_id=? AND (? IS NULL OR d.event_id=?) "
            "ORDER BY d.rowid DESC LIMIT 1",
            agent_id,
            probe_id,
            probe_id,
        )
        run = tx.one(
            "SELECT r.id,r.task_id,r.actor,r.session_id,r.status,r.dispatched_at,r.accepted_at,r.started_at,"
            "r.ended_at FROM runs r JOIN tasks t ON t.id=r.task_id WHERE t.agent_id=? ORDER BY r.rowid DESC LIMIT 1",
            agent_id,
        )
        completed = tx.one(
            "SELECT r.task_id,r.id,r.ended_at FROM runs r JOIN tasks t ON t.id=r.task_id "
            "WHERE t.agent_id=? AND r.status='succeeded' AND r.accepted_at IS NOT NULL "
            "AND r.started_at IS NOT NULL AND t.result IS NOT NULL ORDER BY r.ended_at DESC LIMIT 1",
            agent_id,
        )
        continued = tx.one(
            "SELECT r.session_id,COUNT(DISTINCT r.task_id) AS completed_turns,MAX(r.ended_at) AS at "
            "FROM runs r JOIN tasks t ON t.id=r.task_id WHERE t.agent_id=? AND r.status='succeeded' "
            "GROUP BY r.session_id HAVING COUNT(DISTINCT r.task_id)>1 ORDER BY at DESC LIMIT 1",
            agent_id,
        )
        observations = tx.all(
            "SELECT source,at,data FROM events WHERE project_id=? AND type='agent.observation' "
            "AND json_extract(data,'$.agent_id')=? ORDER BY seq DESC LIMIT 30",
            actor.project,
            agent_id,
        )
        return {
            "agent_id": agent_id,
            "as_of": now(),
            "last_client_access": agent["last_seen"],
            "last_delegation": last_delegation(tx, actor.project, agent_id),
            "probe": probe,
            "delivery": delivery,
            "last_run": run,
            "last_completion": completed,
            "continued_session": continued,
            "operator_observations": observations,
        }
