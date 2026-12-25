"""Project-scoped connector lifecycle, OAuth and durable, approval-gated operations."""

import asyncio
import secrets
from collections import defaultdict
from urllib.parse import urlencode

from cryptography.exceptions import InvalidTag

from . import drafts, intake, intake_receipts, receipt_reactions, reviewed_routing
from . import workspace as permissions
from .adapters import ADAPTERS, OFFICE, allows_operation_source, read_action
from .adapters.base import AdapterError, request
from .events import emit
from .orchestrator import request_approval
from .protocols.authorization import pkce, put_state, read_state
from .security import digest, json_text, now, redact, require, uid
from .tool_access import revoke_grants

_locks = defaultdict(asyncio.Lock)


def adapter(store, record):
    return ADAPTERS[record["provider"]](record, store.vault.open(record["id"], record["encrypted"]))


def present(store, record):
    return {
        **{k: v for k, v in record.items() if k != "encrypted"},
        "scopes": ADAPTERS[record["provider"]](record, {}).scopes(),
        "callback": store.settings.events_base + "/hooks/" + record["id"]
        if ADAPTERS[record["provider"]].inbound
        else None,
    }


def validate_route(tx, actor, client):
    config = client.config
    if reviewed_routing.FIELD in config:
        reviewed_routing.validate(tx, client.record)
    if config.get("route_agent"):
        from .pilots import restricted

        require(not restricted(tx, actor.project), "Pilot sandboxes cannot enable automatic routes", 403)
        require(client.inbound, "No inbound events for this connector", 422)
        agent = tx.get("agents", actor.project, config["route_agent"])
        require(
            agent["boundary"] == client.record["boundary"],
            "Route agent belongs to a different boundary",
            403,
        )
        require(
            agent["enabled"] and "execute" in agent["permissions"],
            "Select an enabled execution agent",
            422,
        )
    if config.get("writeback"):
        require(
            reviewed_routing.target(config), "Choose an automatic route before enabling its reply", 422
        )
        op = client.automatic_reply
        require(op, "No automatic reply for this provider", 422)
        require(op in config.get("operations", []), "Select the write permission for " + op, 422)


def update_routing(store, tx, actor, key, body):
    require(actor.interactive, "Use an interactive owner login", 403)
    conn = tx.get("connections", actor.project, key)
    require(conn["status"] != "revoked" and ADAPTERS[conn["provider"]].inbound, "Route unavailable")
    if body.route_agent:
        require(conn["status"] == "connected", "Test the connection before enabling a route")
    reviewed = reviewed_routing.FIELD in conn["config"]
    if reviewed or body.reviewed_route or body.close_reviewed_route:
        intake_receipts.owner(tx, actor)
        require(
            not reviewed or body.reviewed_route or body.close_reviewed_route,
            "Explicitly close the reviewed route before choosing another mode.",
            409,
        )
        require(not body.close_reviewed_route or reviewed, "There is no reviewed route to close.", 409)
    config = {
        k: v
        for k, v in conn["config"].items()
        if k not in {"route_agent", "writeback", reviewed_routing.FIELD}
    }
    config.update(body.model_dump(exclude_none=True, exclude={"close_reviewed_route"}))
    if config != conn["config"] and conn["provider"] == "linear":
        intake_receipts.invalidate(tx, actor.project, key=key)
    conn["config"] = config
    validate_route(tx, actor, ADAPTERS[conn["provider"]](conn, {}))
    tx.edit("connections", key, config=config)
    emit(
        tx,
        actor.project,
        actor.id,
        "connection.routing_changed",
        connection_id=key,
        route_agent=reviewed_routing.target(config),
        writeback=body.writeback,
        **(
            {"review_pin": reviewed_routing.seal(conn), "lead_id": body.reviewed_route.lead_id}
            if body.reviewed_route
            else {}
        ),
        **({"closed_reviewed_route": True} if body.close_reviewed_route else {}),
    )
    return present(store, conn)


def office_client_key(provider, client_id):
    return provider + ".client." + digest(client_id.strip().casefold())


def remember_office_client(store, tx, record):
    """A corrupt credential must not prevent local revocation."""
    try:
        creds = store.vault.open(record["id"], record["encrypted"])
    except (InvalidTag, ValueError, TypeError):
        return False
    client_id = creds.get("client_id") if isinstance(creds, dict) else None
    if not isinstance(client_id, str) or not client_id.strip():
        return False
    key = office_client_key(record["provider"], client_id)
    purpose = record["config"].get("oauth_use", "interactive")
    if tx.meta(key, purpose) != purpose:
        return False
    tx.set_meta(key, purpose)
    return True


def reserve_office_client(store, tx, client):
    """Remember the purpose of each client across projects and local revocations."""
    provider = client.record["provider"]
    index = provider + ".clients_indexed"
    if not tx.meta(index):
        # Connections created before client separation default to owner access only.
        for previous in tx.all(
            "SELECT id, provider, config, encrypted FROM connections WHERE provider=? AND encrypted IS NOT NULL",
            provider,
        ):
            require(
                remember_office_client(store, tx, previous),
                "Cannot verify an earlier office client. Review existing connections with the host owner.",
            )
        tx.set_meta(index, True)
    key = office_client_key(provider, client.secrets["client_id"])
    purpose = client.config.get("oauth_use", "interactive")
    require(
        tx.meta(key, purpose) == purpose,
        f"Use different {OFFICE[provider]} OAuth client IDs for owner actions and agent tools.",
    )
    tx.set_meta(key, purpose)


def setup_connection(store, tx, actor, body):
    require(body.provider in ADAPTERS, "Unknown provider", 422)
    key = uid("con")
    record = {
        "id": key,
        "project_id": actor.project,
        "created_at": now(),
        "status": "pending",
        **body.model_dump(exclude={"secrets"}),
        "encrypted": store.vault.seal(key, body.secrets),
    }
    client = adapter(store, record)
    client.validate()
    from .pilots import restricted

    if restricted(tx, actor.project):
        require(
            body.boundary == "organization"
            and not any(client.operations[k].write for k in body.config.get("operations", [])),
            "Pilot sandbox connections require an organization account and read operations only",
            403,
        )
    if body.provider == "linear":
        drafts.check_setup(tx, actor.project, record["config"], record["boundary"])
    if body.provider == "slack" and receipt_reactions.OP in body.config.get("operations", []):
        require(
            body.boundary == "organization"
            and body.config.get("expected_identity")
            and body.config.get("channel")
            and body.config.get("receipt_agent")
            and body.config.get("receipt_agent") != body.config.get("route_agent"),
            "Choose one channel, pinned Slack bot and separate receipt agent",
            422,
        )
        receiver = tx.get("agents", actor.project, body.config["receipt_agent"])
        require(
            receiver["enabled"]
            and receiver["boundary"] == "organization"
            and {"tools", "inbox"}.issubset(receiver["permissions"]),
            "Check the receiving agent",
            403,
        )
    if body.provider in OFFICE:
        record["config"].setdefault("oauth_use", "interactive")
        reserve_office_client(store, tx, client)
    validate_route(tx, actor, client)
    if body.config.get("reviewer_user"):
        require(
            tx.one(
                "SELECT 1 FROM members WHERE project_id=? AND user_id=? AND role IN ('reviewer','owner')",
                actor.project,
                body.config["reviewer_user"],
            ),
            "Select an existing project reviewer",
            422,
        )
    tx.add("connections", **record)
    emit(
        tx,
        actor.project,
        actor.id,
        "connection.created",
        connection_id=key,
        provider=body.provider,
        boundary=body.boundary,
        scopes=client.scopes(),
    )
    return present(store, tx.get("connections", actor.project, key))


def office_version(record):
    return digest(json_text([record["config"], record["identity"], record["encrypted"]]))


def matches_consent(record, consent):
    return consent is None or consent["version"] == office_version(record)


def workspace_preview(store, tx, actor, key, body):
    require(actor.interactive, "Use the owner dashboard to review permissions", 403)
    record = tx.get("connections", actor.project, key)
    selection = body.model_dump()
    _, report = permissions.candidate(store, tx, record, selection, reviewed=True)
    review = put_state(
        tx,
        "workspace-review",
        {
            "project": actor.project,
            "connection": key,
            "actor": actor.id,
            "session": actor.credential,
            "version": office_version(record),
            "workspace": selection,
            "reviewed": permissions.fingerprint(report),
        },
    )
    return {"review": review, **report}


def workspace_candidate(store, tx, record, consent):
    expected = consent.get("reviewed")
    proposed, report = permissions.candidate(
        store, tx, record, consent["workspace"], reviewed=bool(expected)
    )
    require(
        not expected or expected == permissions.fingerprint(report),
        "Review the updated permissions again.",
    )
    return proposed, report


def start_oauth(store, tx, actor, key, *, workspace=None, review=None):
    record = tx.get("connections", actor.project, key)
    require(record["auth"] == "oauth" and record["status"] != "revoked", "OAuth unavailable")
    consent = {}
    if record["provider"] in OFFICE:
        consent = {"version": office_version(record), "session": actor.credential}
    if workspace or review:
        require(actor.interactive, "Interactive owner required", 403)
        if review:
            item = read_state(tx, "workspace-review", review, True)
            require(
                item["project"] == actor.project
                and item["connection"] == key
                and item["actor"] == actor.id
                and item["session"] == actor.credential,
                "Permission review belongs to another session or connection",
                403,
            )
            require(matches_consent(record, item), "Connection changed. Review permissions again.")
            consent.update(workspace=item["workspace"], reviewed=item["reviewed"])
        else:
            consent["workspace"] = workspace.model_dump()
        record, _ = workspace_candidate(store, tx, record, consent)
    client = adapter(store, record)
    verifier = secrets.token_urlsafe(56)
    state = put_state(
        tx,
        "provider",
        {
            "actor": actor.id,
            "session": actor.credential,
            "connection": key,
            "project": actor.project,
            "verifier": verifier,
            **({"consent": consent} if consent else {}),
        },
    )
    values = {
        "response_type": "code",
        "client_id": client.secrets["client_id"],
        "redirect_uri": store.settings.origin + "/oauth/callback",
        "state": state,
        "scope": ("," if record["provider"] in {"linear", "slack"} else " ").join(client.scopes()),
        **client.authorization(),
    }
    if client.pkce:
        values.update(code_challenge_method="S256", code_challenge=pkce(verifier))
    return {"url": client.authorize_url + "?" + urlencode(values)}


def failure(store, record, message, status="error", actor="system"):
    with store.tx() as tx:
        current = tx.get("connections", record["project_id"], record["id"])
        if current["status"] == "revoked" or current["encrypted"] != record["encrypted"]:
            return
        if current["provider"] == "linear":
            intake_receipts.invalidate(tx, current["project_id"], key=record["id"])
        tx.edit("connections", record["id"], status=status, diagnostic=message, tested_at=now())
        emit(
            tx,
            record["project_id"],
            actor,
            "connection.failed",
            connection_id=record["id"],
            diagnostic=message,
        )


async def oauth_token(store, client, **values):
    data = await request(
        "POST",
        client.token_url,
        data={
            "client_id": client.secrets["client_id"],
            "client_secret": client.secrets["client_secret"],
            **values,
        },
    )
    new = client.oauth_data(data)
    if values.get("grant_type") == "authorization_code":
        if client.record["provider"] in OFFICE and not new.get("refresh_token"):
            raise AdapterError(
                "Offline access was not granted. Review the app grant and authorize again.",
                auth=True,
            )
        for key in ("access_token", "refresh_token", "expires_in", "scope", "renew_by"):
            client.secrets.pop(key, None)
    elif client.record["provider"] == "google" and new.get("refresh_token"):
        client.secrets.pop("renew_by", None)
    client.secrets.update(new)
    client.record["expires_at"] = now() + int(new["expires_in"]) if new.get("expires_in") else None


async def verify(store, client, actor, *, consent=None):
    record = client.record
    ident = await client.probe()

    def canonical(value):
        return value.casefold() if record["provider"] in OFFICE else value

    if not ident or any(
        expected and canonical(expected) != canonical(ident)
        for expected in [record.get("identity"), record["config"].get("expected_identity")]
    ):
        raise AdapterError("Authenticated identity differs from the pinned account", auth=True)
    key, pid = record["id"], record["project_id"]
    with store.tx() as tx:
        current = tx.get("connections", pid, key)
        require(
            current["status"] != "revoked"
            and current["encrypted"] == record["encrypted"]
            and matches_consent(current, consent),
            "Connection changed. Retry the operation.",
        )
        if consent:
            require(
                tx.one(
                    """SELECT 1 FROM credentials c JOIN members m ON m.user_id=c.subject
                    WHERE c.kind='session' AND c.id=? AND c.subject=? AND c.expires_at>?
                    AND c.revoked_at IS NULL AND m.project_id=? AND m.role='owner'""",
                    consent["session"],
                    actor,
                    now(),
                    pid,
                ),
                "Sign in again to authorize this account",
                403,
            )
            if "workspace" in consent:
                proposed, report = workspace_candidate(store, tx, current, consent)
                require(proposed["config"] == record["config"], "Authorization settings changed")
                tx.edit("connections", key, config=record["config"])
                emit(
                    tx,
                    pid,
                    actor,
                    "connection.workspace_consent",
                    connection_id=key,
                    operations=record["config"]["operations"],
                    file_access=record["config"].get("file_access"),
                    changes=report,
                )
        drafts.check_binding(tx, record, ident)
        if current["provider"] == "linear" and (consent or current["identity"] != ident):
            intake_receipts.invalidate(tx, pid, key=key)
        # GitHub installation tokens are ephemeral and are never saved.
        if record["auth"] == "installation":
            client.secrets.pop("access_token", None)
        tx.edit(
            "connections",
            key,
            status="connected",
            identity=ident,
            tested_at=now(),
            diagnostic=None,
            encrypted=store.vault.seal(key, client.secrets),
            expires_at=record.get("expires_at"),
        )
        emit(
            tx,
            pid,
            actor,
            "connection.verified",
            connection_id=key,
            provider=record["provider"],
            **(
                {"renew_by": client.secrets["renew_by"]}
                if record["provider"] == "google" and client.secrets.get("renew_by")
                else {}
            ),
        )
        client.record = tx.get("connections", pid, key)
    return client


def consent_failure(store, record, message, actor, status, consent):
    if not consent or "workspace" not in consent:
        failure(store, record, message, status, actor)
        return
    with store.tx() as tx:
        current = tx.get("connections", record["project_id"], record["id"])
        if current["status"] == "connected" and matches_consent(current, consent):
            tx.edit(
                "connections", record["id"], diagnostic=message + " ADC kept the previous authorization."
            )
            emit(
                tx, record["project_id"], actor, "connection.consent_failed", connection_id=record["id"]
            )


async def connected(store, pid, key, *, test=False, actor="system", authorization=None, consent=None):
    async with _locks[key]:
        with store.tx(write=False) as tx:
            record = tx.get("connections", pid, key)
            if record["status"] == "revoked" or not test and record["status"] != "connected":
                raise AdapterError("Authorize and test this connection first", auth=True)
            require(matches_consent(record, consent), "Connection changed. Start authorization again.")
            if consent and "workspace" in consent:
                record, _ = workspace_candidate(store, tx, record, consent)
        client = adapter(store, record)
        try:
            if record["provider"] in OFFICE and not client.secrets.get(record["provider"] + "_subject"):
                test = True
            if authorization:
                code, verifier = authorization
                await oauth_token(
                    store,
                    client,
                    grant_type="authorization_code",
                    code=code,
                    redirect_uri=store.settings.origin + "/oauth/callback",
                    **({"code_verifier": verifier} if client.pkce else {}),
                )
            elif record["expires_at"] and record["expires_at"] < now() + 90:
                if not client.secrets.get("refresh_token"):
                    raise AdapterError(
                        "Authorization expired. Authorize this connection again.", auth=True
                    )
                await oauth_token(
                    store,
                    client,
                    grant_type="refresh_token",
                    refresh_token=client.secrets["refresh_token"],
                )
                test = True
            return await verify(store, client, actor, consent=consent) if test else client
        except AdapterError as exc:
            consent_failure(store, record, str(exc), actor, "expired" if exc.auth else "error", consent)
            raise
        except (KeyError, TypeError, ValueError, IndexError):
            consent_failure(
                store,
                record,
                "Provider returned an unexpected identity or token response.",
                actor,
                "error",
                consent,
            )
            raise AdapterError(
                "Unexpected provider response. Check credentials and API version."
            ) from None


async def check_workspace(store, actor, key, samples):
    """Test specific provider endpoints without storing provider data or sample IDs."""
    with store.tx(write=False) as tx:
        record = tx.get("connections", actor.project, key)
        require(
            record["provider"] in OFFICE and record["status"] == "connected",
            "Connect and verify an office account first",
        )
        require(
            allows_operation_source(record, delegated=False),
            "Use a standard office client for owner-initiated service checks",
            403,
        )
        require(not tx.meta("fenced"), "Restored installation is fenced", 423)
    client = await connected(store, actor.project, key, test=True, actor=actor.id)
    probes = client.service_checks(samples)
    require(probes, "Select a supported read operation or supply a test file ID.", 422)

    async def run_check(probe):
        result = {"operation": probe[0]}
        try:
            async with asyncio.timeout(15):
                await client.check_service(probe)
            return {**result, "ok": True}
        except TimeoutError:
            return {**result, "ok": False, "detail": "Check timed out. Try again later."}
        except AdapterError as exc:
            if exc.auth:
                failure(store, client.record, str(exc), "expired", actor.id)
                raise
            return {**result, "ok": False, "detail": str(exc)}

    checks = await asyncio.gather(*(run_check(probe) for probe in probes))
    result = {"ok": all(item["ok"] for item in checks), "checks": checks, "at": now()}
    with store.tx() as tx:
        current = tx.get("connections", actor.project, key)
        require(
            current["status"] == "connected" and current["encrypted"] == client.record["encrypted"],
            "Connection changed. Repeat the check.",
        )
        emit(
            tx, actor.project, actor.id, "connection.services_checked", connection_id=key, report=result
        )
    return result


def revoke(store, tx, actor, key):
    record = tx.get("connections", actor.project, key)
    if record["provider"] == "linear":
        intake_receipts.invalidate(tx, actor.project, key=key)
    if (
        record["provider"] in OFFICE
        and record["encrypted"]
        and not tx.meta(record["provider"] + ".clients_indexed")
    ):
        if not remember_office_client(store, tx, record):
            emit(tx, actor.project, actor.id, "connection.client_unreadable", connection_id=key)
    tx.sql(
        "DELETE FROM oauth_states WHERE purpose IN ('provider','workspace-review') "
        "AND json_extract(payload,'$.connection')=?",
        key,
    )
    revoke_grants(tx, actor, connection_id=key)
    tx.edit(
        "connections",
        key,
        status="revoked",
        encrypted=None,
        diagnostic="Local access removed. Revoke the app upstream.",
    )
    tx.sql(
        "UPDATE approvals SET status='withdrawn',decided_at=? WHERE action_id IN "
        "(SELECT id FROM actions WHERE connection_id=?) AND status='pending'",
        now(),
        key,
    )
    tx.sql(
        "UPDATE actions SET status='cancelled',updated_at=? WHERE connection_id=? AND "
        "status IN ('draft','receipt_ready','queued','awaiting_approval')",
        now(),
        key,
    )
    emit(tx, actor.project, actor.id, "connection.revoked", connection_id=key)


def queue_action(
    tx,
    actor,
    connection,
    op,
    params,
    task=None,
    *,
    grant_id=None,
    agent_name=None,
    draft_id=None,
    phase=None,
    question_draft=False,
    editing=None,
    fixed_event=None,
):
    require(connection["status"] == "connected", "Connection must be tested first")
    require(
        allows_operation_source(connection, delegated=bool(grant_id)),
        "Choose the correct office client for owner actions or agent tools",
        403,
    )
    provider = ADAPTERS[connection["provider"]](connection, {})
    if op == "issue.create":
        require(
            connection["provider"] == "linear"
            and draft_id
            and grant_id
            and actor.kind == "agent"
            and draft_id == params.get("draft_id"),
            "Only the original app can submit a reviewed issue",
            403,
        )
    if op == receipt_reactions.OP:
        params = receipt_reactions.request(tx, actor, connection, grant_id, params)
    spec = provider.check_operation(op, params)
    if spec.write:
        from .pilots import restricted

        require(
            not restricted(tx, actor.project), "External writes are disabled in a pilot sandbox", 403
        )
    if op == "review.notify":
        gate = tx.get("approvals", actor.project, params["approval_id"])
        require(
            gate["status"] == "pending" and gate["kind"] == "review",
            "Only pending reviews support Slack decisions",
        )
        review = tx.get("tasks", actor.project, gate["task_id"])
        require(
            tx.get("agents", actor.project, review["agent_id"])["boundary"] == connection["boundary"],
            "Review belongs to another account boundary",
            403,
        )
        params = {**params, "text": review["title"] + " · " + gate["reason"] + " · " + gate["id"]}
    gated = spec.write or bool(grant_id)
    if question_draft or editing:
        require(
            connection["provider"] == "linear"
            and op == "issue.comment"
            and not grant_id
            and not task
            and not phase
            and gated,
            "Only direct Linear questions support local drafts",
            403,
        )
    action_id = uid("act_fixed" if fixed_event else "act")
    if fixed_event:
        require(
            not (grant_id or draft_id or phase or question_draft or editing)
            and gated
            and connection["provider"] == "linear",
            "Invalid receipt request",
            403,
        )
        if intake_receipts.reserve(tx, actor, connection, op, params, task, fixed_event, action_id):
            gated = False
        elif not connection["config"].get("writeback") and not (task and task["writeback"]):
            # No implicit proposal, generic write authority or later manual fallback.
            return None
        else:
            action_id = uid("act")
    fields = dict(
        project_id=actor.project,
        connection_id=connection["id"],
        grant_id=grant_id,
        operation=op,
        params=params,
        task_id=task["id"] if task and not phase else None,
        update_task_id=task["id"] if phase else None,
        phase=phase,
        status="draft"
        if question_draft
        else "awaiting_approval"
        if gated
        else "receipt_ready"
        if fixed_event
        else "queued",
        requester=actor.id,
        created_at=now(),
        updated_at=now(),
    )
    if editing:
        require(
            actor.interactive
            and editing["connection_id"] == connection["id"]
            and editing["project_id"] == actor.project
            and all(editing["params"].get(k) == params.get(k) for k in ("issue", "parent")),
            "Verify the original question and author before answering",
            403,
        )
        tx.edit("actions", editing["id"], **fields)
        item = tx.get("actions", actor.project, editing["id"])
    else:
        item = tx.add("actions", id=action_id, **fields)
    if question_draft:
        return item
    if gated:
        reason = f"Review {op} as {connection['identity']} via {connection['name']}."
        if op == "drive.update" and connection["provider"] == "google":
            reason += (
                f" Replace the full text of file {params['id']} at version {params['expected_version']}."
                " Approve only with exclusive editing. Drive cannot guarantee atomic conflict detection."
            )
            if params.get("conflict_mode") == "single_writer":
                reason += " Update allowed without a strong ETag."
        if grant_id:
            reason += f" Share the result with {agent_name} ({actor.id})."
        request_approval(tx, actor, "founder", reason, task, item["id"])
    emit(
        tx,
        actor.project,
        actor.id,
        "action.requested",
        task=task,
        action_id=item["id"],
        operation=op,
        recipients=[actor.id] if grant_id else [],
    )
    return item


def queue_writeback(tx, actor, task):
    from .threads import context

    if context(tx, task):
        emit(tx, actor.project, "system", "thread.delivery_ready", task=task, run_id=task["current_run"])
        return
    source = task["source_json"]
    connection = tx.get("connections", actor.project, source["connection_id"])
    provider = ADAPTERS[connection["provider"]](connection, {})
    try:
        if connection["status"] != "connected":
            raise AdapterError("Connection unavailable")
        op, params = provider.writeback(source, task["result"]["text"])
        queue_action(tx, actor, connection, op, params, task)
    except (AdapterError, KeyError) as exc:
        diagnostic = str(exc) if isinstance(exc, AdapterError) else "Missing source thread reference"
        emit(tx, actor.project, "system", "writeback.blocked", task=task, diagnostic=diagnostic)
        tx.add(
            "actions",
            id=uid("act"),
            project_id=actor.project,
            connection_id=connection["id"],
            operation="writeback",
            params={},
            task_id=task["id"],
            status="failed",
            requester=actor.id,
            created_at=now(),
            updated_at=now(),
            error=diagnostic,
        )


def withdraw_stale_notices(tx):
    """A delayed review button must still have a pending gate and a mapped reviewer."""
    notices = tx.all(
        "SELECT a.* FROM actions a JOIN connections c ON c.id=a.connection_id "
        "WHERE a.status IN ('awaiting_approval','queued') AND a.operation='review.notify' "
        "AND NOT EXISTS (SELECT 1 FROM approvals g JOIN members m ON m.project_id=g.project_id "
        "WHERE g.id=json_extract(a.params,'$.approval_id') AND g.project_id=a.project_id "
        "AND g.kind='review' AND g.status='pending' AND m.role IN ('reviewer','owner') "
        "AND m.user_id=json_extract(c.config,'$.reviewer_user'))"
    )
    for item in notices:
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? WHERE action_id=? AND status='pending'",
            now(),
            item["id"],
        )
        tx.edit(
            "actions",
            item["id"],
            status="cancelled",
            updated_at=now(),
            error="Review or reviewer no longer available",
        )
        emit(
            tx,
            item["project_id"],
            "system",
            "action.cancelled",
            action_id=item["id"],
            recipients=[item["requester"]] if item["grant_id"] else [],
        )


async def execute_receipt(store):
    """Keep a slow unrelated API call from consuming the short receipt window."""
    with store.tx(write=False) as tx:
        if not tx.one("SELECT 1 FROM actions WHERE status='receipt_ready' LIMIT 1"):
            return False
    return await execute_one(store, receipts_only=True)


async def execute_one(store, *, receipts_only=False):
    # Recheck and claim under BEGIN IMMEDIATE. Both consumers serialize a connection.
    with store.tx() as tx:
        if not receipts_only:
            withdraw_stale_notices(tx)
        states = (
            "a.status='receipt_ready'" if receipts_only else "a.status IN ('queued','receipt_ready')"
        )
        action = tx.one(
            f"SELECT a.* FROM actions a WHERE {states} "
            "AND NOT EXISTS (SELECT 1 FROM actions busy WHERE busy.status='sending' "
            "AND busy.connection_id=a.connection_id) "
            "ORDER BY a.status='receipt_ready' DESC,a.rowid LIMIT 1"
        )
        if not action:
            return False
        read_only = read_action(tx, action)
        conn = tx.get("connections", action["project_id"], action["connection_id"])
        from .pilots import restricted

        allowed = allows_operation_source(conn, delegated=bool(action["grant_id"]))
        pilot_write = not read_only and restricted(tx, action["project_id"])
        from .daily import valid_channel
        from .threads import may_send

        issue_blocked = action["operation"] == "issue.create" and not drafts.may_send(tx, action)
        if (
            issue_blocked
            or not valid_channel(tx, conn, action)
            or not may_send(tx, conn, action)
            or not intake_receipts.allowed(tx, conn, action)
            or not receipt_reactions.valid(tx, conn, action)
        ):
            tx.edit(
                "actions",
                action["id"],
                status="cancelled",
                updated_at=now(),
                error="Issue authorization changed. Nothing sent."
                if issue_blocked
                else "Reply or report authorization changed. Nothing sent.",
            )
            emit(
                tx,
                action["project_id"],
                "system",
                "action.cancelled",
                action_id=action["id"],
                recipients=[action["requester"]],
            )
            return True
        tx.edit("actions", action["id"], status="sending", updated_at=now())
    pid = action["project_id"]
    result, error, client = None, None, None
    try:
        async with asyncio.timeout(120):
            if pilot_write:
                raise AdapterError("External writes are disabled in a pilot sandbox. No operation sent.")
            if not allowed:
                raise AdapterError("Use a dedicated office client for this request. No operation sent.")
            client = await connected(store, pid, action["connection_id"])
            if action["operation"] == receipt_reactions.OP:
                client.reaction_guard = lambda: receipt_reactions.before_mutation(store, client, action)
            if action["status"] == "receipt_ready":
                if await client.probe() != conn["identity"]:
                    raise AdapterError("Original app identity changed. No receipt was sent.")
                client.receipt_guard = lambda issue, session: intake_receipts.before_mutation(
                    store, client, action, issue, session
                )
            output = await client.perform(action["operation"], action["params"])
            result = redact(output)
            if len(json_text(result).encode()) > 256000:
                result = None
                raise AdapterError("Result exceeds 256 KB. Narrow the query.", uncertain=True)
            status = "succeeded"
    except AdapterError as exc:
        error = str(exc)
        status = "uncertain" if exc.uncertain and not read_only else "failed"
        if client and exc.auth:
            failure(store, client.record, error, "expired")
    except Exception as exc:
        status = "failed" if read_only else "uncertain"
        error = (
            f"Read failed ({type(exc).__name__}). Check access and parameters."
            if read_only
            else f"Outcome unknown ({type(exc).__name__}). Reconcile with the provider."
        )
    with store.tx() as tx:
        tx.edit("actions", action["id"], status=status, result=result, error=error, updated_at=now())
        task_id = action["task_id"] or action["update_task_id"]
        task = tx.get("tasks", pid, task_id) if task_id else None
        emit(
            tx,
            pid,
            action["connection_id"],
            ("writeback." if task else "action.") + status,
            task=task,
            action_id=action["id"],
            operation=action["operation"],
            diagnostic=error,
            recipients=[action["requester"]] if action["grant_id"] else [],
            connection_identity=client.record["identity"] if client else None,
            reported_author=result.get("author") if isinstance(result, dict) else None,
        )
    return True


def answer(tx, actor, record, text):
    """A question can be answered on the source thread without starting a task."""
    from .security import redact

    intake.require_complete(record)
    require(
        record["status"] == "pending"
        and record["decision"] == "question"
        and not record["task_id"]
        and (not record["reply_action"] or intake_receipts.editable(tx, record)),
        "Choose an unanswered question",
    )
    conn = tx.get("connections", actor.project, record["connection_id"])
    require(
        conn["provider"] in {"slack", "linear"}
        and record["kind"] in {"message", "mention", "comment.create", "comment.update"},
        "This event cannot receive a direct reply",
    )
    require(redact(text) == text, "Remove credentials before requesting a reply", 422)
    provider = ADAPTERS[conn["provider"]](conn, {})
    op, params = provider.writeback(record["source_json"], text)
    action = queue_action(tx, actor, conn, op, params, editing=intake_receipts.editable(tx, record))
    tx.edit("incoming", record["id"], status="reply_pending", reply_action=action["id"])
    emit(
        tx,
        actor.project,
        actor.id,
        "incoming.reply_requested",
        incoming=record["id"],
        action_id=action["id"],
    )
    return action


def prepare_first_activity(tx, actor, record, conn, task):
    if (
        conn["provider"] != "linear"
        or record["kind"] != "session.created"
        or (not task["writeback"] and intake_receipts.minimal_kind(conn) != "session.created")
        or task["status"] != "awaiting_approval"
    ):
        return
    if "session.progress" not in conn["config"].get("operations", []):
        emit(
            tx,
            actor.project,
            "system",
            "integration.activity_unavailable",
            task=task,
            incoming=record["id"],
            reason="No session.progress permission.",
        )
        return
    action = queue_action(
        tx,
        actor,
        conn,
        "session.progress",
        intake_receipts.receipt_params(record),
        task,
        fixed_event=record["id"],
    )
    if action is None:
        return
    tx.edit("incoming", record["id"], first_action=action["id"])
    emit(
        tx,
        actor.project,
        "system",
        "integration.activity_prepared",
        task=task,
        incoming=record["id"],
        action_id=action["id"],
        event_ms=record["source_json"].get("event_ms"),
    )


def withdraw_first_activity(tx, task):
    """An intake acknowledgement ceases to be true after the pre-run decision."""
    item = tx.one(
        "SELECT a.id FROM incoming i JOIN actions a ON a.id=i.first_action "
        "WHERE i.task_id=? AND a.phase IS NULL AND a.operation='session.progress' "
        "AND a.status IN ('receipt_ready','queued','awaiting_approval')",
        task["id"],
    )
    if item:
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? WHERE action_id=? AND status='pending'",
            now(),
            item["id"],
        )
        tx.edit(
            "actions",
            item["id"],
            status="cancelled",
            updated_at=now(),
            error="Task no longer awaiting an initial review.",
        )
        emit(tx, task["project_id"], "system", "writeback.cancelled", task=task, action_id=item["id"])


def route(tx, actor, record, agent_id, writeback, approval, understanding=None, **delivery):
    from .models import Task
    from .orchestrator import create_task

    intake.require_complete(record)
    agent = tx.get("agents", actor.project, agent_id)
    connection = tx.get("connections", actor.project, record["connection_id"])
    require(
        record["status"] == "pending" and connection["status"] == "connected", "Event is not routable"
    )
    require(
        agent["boundary"] == connection["boundary"], "Agent and connection must share a boundary", 403
    )
    require(
        record["decision"] in {None, "handoff"},
        "Confirm the assignment before routing a question or ambiguous message",
    )
    approval, delivery = reviewed_routing.enforce(
        tx, actor, connection, record, agent_id, approval, writeback, delivery
    )
    source = {**record["source_json"], "connection_id": connection["id"], "incoming": record["id"]}
    if writeback:
        provider = ADAPTERS[connection["provider"]](connection, {})
        op, params = provider.writeback(source, "Review reply")
        provider.check_operation(op, params)
    session_id = None
    previous = None
    if (
        connection["provider"] == "github"
        and record["kind"] == "issue_comment.created"
        and all(source.get(k) for k in ("repository", "object_id", "number", "user_id", "comment_id"))
    ):
        # A repository may receive comments from many different people. Continue only
        # the same sender's conversation on the same issue with the same ADC agent.
        previous = tx.one(
            "SELECT t.* FROM tasks t JOIN incoming i ON i.task_id=t.id "
            "WHERE t.project_id=? AND t.agent_id=? AND i.connection_id=? AND i.kind='issue_comment.created' "
            "AND json_extract(t.source_json,'$.repository')=? AND json_extract(t.source_json,'$.object_id')=? "
            "AND json_extract(t.source_json,'$.number')=? AND json_extract(t.source_json,'$.user_id')=? "
            "ORDER BY t.rowid DESC LIMIT 1",
            actor.project,
            agent_id,
            connection["id"],
            source["repository"],
            source["object_id"],
            source["number"],
            source["user_id"],
        )
    elif (
        connection["provider"] == "linear"
        and record["kind"] == "comment.create"
        and source.get("confirmed_author")
        and all(source.get(k) for k in ("team", "issue", "parent", "user", "comment"))
    ):
        # Only a manual route of a new reply in the same ordinary discussion.
        # Native sessions, independent top-level comments and edits remain separate.
        previous = tx.one(
            "SELECT t.* FROM tasks t JOIN incoming i ON i.task_id=t.id AND i.project_id=t.project_id "
            "WHERE t.project_id=? AND t.agent_id=? AND i.connection_id=? AND t.ownership='local' "
            "AND i.kind='comment.create' AND json_extract(i.source_json,'$.confirmed_author')=1 "
            "AND json_extract(i.source_json,'$.superseded') IS NULL "
            "AND json_extract(i.source_json,'$.team')=? AND json_extract(i.source_json,'$.issue')=? "
            "AND json_extract(i.source_json,'$.parent')=? AND json_extract(i.source_json,'$.user')=? "
            "AND json_extract(i.source_json,'$.comment')<>? ORDER BY t.rowid DESC LIMIT 1",
            actor.project,
            agent_id,
            connection["id"],
            source["team"],
            source["issue"],
            source["parent"],
            source["user"],
            source["comment"],
        )
    elif source.get("session") or source.get("thread_ts"):
        previous = tx.one(
            "SELECT t.* FROM tasks t WHERE t.agent_id=? AND "
            "json_extract(t.source_json,'$.connection_id')=? AND "
            "(json_extract(t.source_json,'$.session')=? OR (json_extract(t.source_json,'$.thread_ts')=? "
            "AND json_extract(t.source_json,'$.channel')=?)) ORDER BY t.rowid DESC LIMIT 1",
            agent_id,
            connection["id"],
            source.get("session"),
            source.get("thread_ts"),
            source.get("channel"),
        )
    if previous and previous["status"] in ("cancelled", "rejected"):
        previous = None
    if previous and previous["status"] == "succeeded":
        session = tx.get("sessions", actor.project, previous["session_id"])
        if session["external_id"] or session["checkpoint"]:
            session_id = session["id"]
    text = record["summary"].strip() or "Review the linked event."
    task = create_task(
        tx,
        actor,
        Task(
            title=(connection["name"] + " · " + text)[:190],
            prompt=text,
            agent_id=agent_id,
            approval=approval,
            **delivery,
            reason="Review external input before execution.",
            session_id=session_id,
            depends_on=[previous["id"]] if previous and not session_id else [],
        ),
        source=source,
        writeback=writeback,
    )
    tx.edit("incoming", record["id"], status="routed", task_id=task["id"])
    if understanding:
        from .models import Understanding
        from .threads import queue

        queue(tx, actor, task["id"], Understanding(phase="understanding", understanding=understanding))
    else:
        prepare_first_activity(tx, actor, record, connection, task)
    return task
