"""Review and consent stay bound to the owner, live grant and project policy."""

import asyncio
from urllib.parse import parse_qs, urlsplit

import pytest
import test_google_workspace as google_cases
import test_microsoft_workspace as microsoft_cases
from conftest import post
from test_google_workspace import authorize, config, finish, record, stored
from test_microsoft_workspace import consent, profile

from adc import integrations
from adc.adapters import base
from adc.adapters.office import CAL, DRIVE, GOOGLE, META

provider = google_cases.provider
graph = microsoft_cases.graph

READS = ["gmail.profile", "drive.get"]


def start(c, operations=READS, **extra):
    key = post(c, "/connections", config(operations, **extra))["id"]
    assert finish(c, authorize(c, key)).status_code == 303
    assert record(c, key)["status"] == "connected"
    return key


def preview(c, key, ops, access="selected"):
    return post(c, f"/connections/{key}/workspace-preview", {"operations": ops, "file_access": access})


def apply(c, key, review):
    return c.post(c.p + f"/connections/{key}/workspace-change", json={"review": review["review"]})


def confirm(c, key, review):
    response = apply(c, key, review)
    assert response.is_success, response.text
    return {k: v[0] for k, v in parse_qs(urlsplit(response.json()["url"]).query).items()}


def action(c, key, op, params):
    return post(
        c, f"/connections/{key}/actions", {"operation": op, "params": params}, **{"Idempotency-Key": op}
    )


def test_reselect_existing_grant_and_retire_old_checks(client, provider):
    c = client
    key = start(c)
    path = f"/connections/{key}"
    report = post(c, path + "/workspace-check")
    assert report["ok"]
    before = stored(c, key)
    calls = len(provider["calls"])
    ops = ["drive.get", "calendar.list", "drive.update"]
    change = preview(c, key, ops, "existing")
    assert change["writes"] == ["drive.update"]
    assert change["operations"] == {
        "added": ["calendar.list", "drive.update"],
        "removed": ["gmail.profile"],
        "before": sorted(READS),
        "after": sorted(ops),
    }
    assert change["file_access"] == {"before": "selected", "after": "existing"}
    assert change["scopes"]["added"] == sorted([CAL + ".readonly", GOOGLE + "drive.metadata.readonly"])
    assert change["scopes"]["removed"] == [META]
    assert DRIVE in change["scopes"]["after"]
    assert "reader@" not in str(change) and "sample-access" not in str(change)
    stale = preview(c, key, [])
    auth = confirm(c, key, change)
    assert apply(c, key, change).status_code == 400
    assert sorted(auth["scope"].split()) == change["scopes"]["after"]
    assert stored(c, key) == before and len(provider["calls"]) == calls
    provider["token"]["scope"] = auth["scope"]
    assert finish(c, auth).status_code == 303
    assert finish(c, auth).status_code == 400
    assert apply(c, key, stale).status_code == 409
    saved = record(c, key)
    assert saved["config"]["operations"] == ops and saved["boundary"] == "organization"
    assert c.get(c.p + path + "/diagnostics").json()["service_check"] is None
    google = next(
        x for x in c.get(c.p + "/enterprise").json()["connections"] if x["provider"] == "google"
    )
    assert google["connections"][0]["checked_at"] is None
    assert all(item["probe"] is None for item in google["connections"][0]["operations"])
    with c.store.tx(write=False) as tx:
        assert tx.one("SELECT data FROM events WHERE type='connection.workspace_consent'")["data"][
            "changes"
        ]["writes"] == ["drive.update"]
        assert not tx.one("SELECT 1 FROM tool_grants") and not tx.one("SELECT 1 FROM actions")
    auth = confirm(c, key, preview(c, key, []))
    assert set(auth["scope"].split()) == {"openid", "email"}
    provider["token"]["scope"] = auth["scope"]
    assert finish(c, auth).status_code == 303
    assert not record(c, key)["config"]["operations"]
    result = c.post(
        c.p + path + "/actions",
        json={"operation": "drive.get", "params": {"id": "abc"}},
        headers={"Idempotency-Key": "removed"},
    )
    assert result.status_code >= 400


@pytest.mark.parametrize(
    "failure", ["denied", "offline", "scope", "identity", "domain", "subject", "missing_scope"]
)
def test_failed_reconsent_preserves_grant_and_check(client, provider, failure):
    c = client
    key = start(c)
    path = f"/connections/{key}"
    report = post(c, path + "/workspace-check")
    before = stored(c, key)
    auth = confirm(c, key, preview(c, key, ["drive.get", "calendar.create"]))
    provider["token"]["scope"] = auth["scope"]
    if failure == "denied":
        done = c.get(
            "/oauth/callback",
            params={"state": auth["state"], "error": "access_denied"},
            follow_redirects=False,
        )
    else:
        if failure == "offline":
            provider["token"].pop("refresh_token")
        elif failure == "scope":
            provider["token"]["scope"] = "openid email"
        elif failure == "missing_scope":
            provider["token"].pop("scope")
        else:
            provider["user"][{"identity": "email", "domain": "hd", "subject": "sub"}[failure]] = (
                "other@example.org"
            )
        done = finish(c, auth)
    assert done.status_code == 303 and stored(c, key) == before
    assert "kept the previous" in record(c, key)["diagnostic"]
    assert c.get(c.p + path + "/diagnostics").json()["service_check"] == report


def test_review_session_connection_and_revocation_guards(client, provider):
    c = client
    key = start(c)
    path = c.p + f"/connections/{key}/workspace-preview"
    for body in [
        {"operations": READS},
        {"operations": ["nope"]},
        {"operations": ["gmail.profile"] * 2},
        {"operations": [], "domain": "other.example.org"},
        {"operations": [], "oauth_use": "agent"},
    ]:
        assert c.post(path, json=body).status_code == 422
    second = config([])
    second["name"] = "Other account"
    other = post(c, "/connections", second)["id"]
    change = preview(c, key, [])
    assert apply(c, other, change).status_code == 403
    assert (
        c.post(
            c.p + f"/connections/{key}/workspace-change",
            json={"review": change["review"], "operations": ["drive.update"]},
        ).status_code
        == 422
    )
    with c.store.tx() as tx:
        tx.sql("UPDATE oauth_states SET expires_at=0 WHERE purpose='workspace-review'")
    assert apply(c, key, change).status_code == 400
    change = preview(c, key, [])
    assert c.delete(c.p + f"/connections/{key}").is_success
    assert apply(c, key, change).status_code >= 400
    with c.store.tx(write=False) as tx:
        assert not tx.one("SELECT 1 FROM oauth_states WHERE purpose='workspace-review'")


def test_no_owner_review_for_agent_application(client, provider):
    c = client
    key = start(c, oauth_use="agent")
    assert (
        c.post(c.p + f"/connections/{key}/workspace-preview", json={"operations": []}).status_code == 409
    )


def test_recheck_sandbox_at_every_stage(client, provider):
    c = client
    key = start(c)
    path = c.p + f"/connections/{key}/workspace-preview"
    before = stored(c, key)
    change = preview(c, key, ["drive.update"])
    auth = confirm(c, key, preview(c, key, ["drive.update"]))
    with c.store.tx() as tx:
        tx.set_meta("enterprise.pilots_only." + c.pid, True)
    assert c.post(path, json={"operations": ["drive.update"]}).status_code == 403
    assert apply(c, key, change).status_code == 403
    assert finish(c, auth).status_code == 403
    assert stored(c, key) == before
    change = preview(c, key, ["drive.list"])
    assert change["pilot"] and not change["writes"]
    assert finish(c, confirm(c, key, change)).status_code == 303
    assert record(c, key)["config"]["operations"] == ["drive.list"]


@pytest.mark.parametrize("status", ["queued", "sending", "uncertain", "awaiting_approval"])
def test_changes_block_unresolved_operations(client, provider, status):
    c = client
    key = start(c)
    auth = confirm(c, key, preview(c, key, []))
    item = action(c, key, "gmail.profile", {})
    with c.store.tx() as tx:
        tx.edit("actions", item["id"], status=status)
    assert (
        c.post(c.p + f"/connections/{key}/workspace-preview", json={"operations": []}).status_code == 409
    )
    assert finish(c, auth).status_code == 409
    assert record(c, key)["config"]["operations"] == READS


def test_action_arrives_during_provider_exchange(client, provider, monkeypatch):
    c = client
    key = start(c)
    before = stored(c, key)
    auth = confirm(c, key, preview(c, key, []))
    original = base.request

    async def check(*args, **kw):
        await asyncio.to_thread(action, c, key, "gmail.profile", {})
        return await original(*args, **kw)

    monkeypatch.setattr(base, "request", check)
    assert finish(c, auth).status_code == 409
    assert stored(c, key) == before


def test_same_scope_diff_still_requires_approval_for_each_update(client, provider):
    c = client
    key = start(c)
    change = preview(c, key, READS + ["drive.update"])
    assert not change["scopes"]["added"] and change["operations"]["added"] == ["drive.update"]
    assert finish(c, confirm(c, key, change)).status_code == 303
    params = {"id": "sample", "expected_version": "3", "text": "Replace the entire file"}
    item = action(c, key, "drive.update", params)
    assert item["status"] == "awaiting_approval"
    assert action(c, key, "drive.update", params)["id"] == item["id"]
    assert not asyncio.run(integrations.execute_one(c.store))
    gate = c.get(c.p + "/approvals?pending=true").json()[0]
    assert gate["kind"] == "founder" and gate["action_id"] == item["id"]
    post(c, "/approvals/" + gate["id"], {"approve": False, "note": "Do not replace"})
    assert not asyncio.run(integrations.execute_one(c.store))


def test_file_check_does_not_infer_access_from_search_or_keep_file_id(client, provider, monkeypatch):
    c = client
    key = start(c)
    path = f"/connections/{key}/workspace-check"
    original = base.request
    result = {"id": "sample_123"}

    async def api(method, url, **kw):
        if url.endswith("/sample_123"):
            assert method == "GET" and kw["params"] == {"fields": "id", "supportsAllDrives": True}
            return result
        return await original(method, url, **kw)

    monkeypatch.setattr(base, "request", api)
    assert not any(x["operation"] == "drive.get" for x in post(c, path)["checks"])
    body = {"file_id": "sample_123"}
    assert post(c, path, body)["ok"]
    result["id"] = "different"
    assert not post(c, path, body)["ok"]
    with c.store.tx(write=False) as tx:
        assert "sample_123" not in str(tx.all("SELECT data FROM events"))
        assert not tx.one("SELECT 1 FROM actions")
    assert c.post(c.p + path, json={"file_id": "../other"}).status_code == 422


def test_microsoft_review_keeps_pinned_tenant_and_checks_graph_permissions(client, graph):
    c = client
    key = post(c, "/connections", profile(["mail.list"]))["id"]
    assert finish(c, consent(c, key)).status_code == 303
    change = preview(c, key, ["drive.folder"])
    assert change["scopes"]["added"] == ["Files.ReadWrite"]
    assert change["scopes"]["removed"] == ["Mail.Read"]
    auth = confirm(c, key, change)
    graph["token"]["scope"] = auth["scope"]
    assert finish(c, auth).status_code == 303
    updated = record(c, key)["config"]
    assert updated["operations"] == ["drive.folder"] and "file_access" not in updated
    assert updated["tenant"] == "example.org"
    assert (
        c.post(
            c.p + f"/connections/{key}/workspace-preview",
            json={"operations": [], "file_access": "existing"},
        ).status_code
        == 422
    )


def test_time_limited_offline_grant_is_independent_of_access_expiry(client, provider):
    c = client
    provider["token"]["refresh_token_expires_in"] = 604800
    key = start(c)
    path = c.p + f"/connections/{key}/diagnostics"
    expiry = c.get(path).json()["renew_by"]
    assert expiry - record(c, key)["expires_at"] in range(601198, 601203)
    assert "sample-refresh" not in c.get(path).text
    provider["token"].pop("refresh_token_expires_in")
    assert post(c, f"/connections/{key}/test")["status"] == "connected"
    assert c.get(path).json()["renew_by"] == expiry
    assert finish(c, confirm(c, key, preview(c, key, []))).status_code == 303
    assert c.get(path).json()["renew_by"] is None


def test_invalid_offline_lifetime_preserves_original_connection(client, provider):
    c = client
    key = start(c)
    before = stored(c, key)
    provider["token"]["refresh_token_expires_in"] = "invalid"
    assert finish(c, confirm(c, key, preview(c, key, []))).status_code == 303
    assert stored(c, key) == before
    assert not c.get(c.p + f"/connections/{key}/diagnostics").json()["renew_by"]
