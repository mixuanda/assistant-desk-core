"""Synthetic Graph grants, account continuity and low-content service checks."""

from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import external, post
from test_google_workspace import finish, record, stored, upgrade

from adc import integrations
from adc.adapters import base
from adc.adapters.base import AdapterError
from adc.adapters.office import Microsoft

READS = ["mail.list", "drive.list", "calendar.list"]
EMAIL = "owner@example.org"


def profile(operations, **extra):
    return {
        "provider": "microsoft",
        "name": "Office",
        "auth": "oauth",
        "boundary": "organization",
        "config": {
            "tenant": "example.org",
            "expected_identity": EMAIL.upper(),
            "operations": operations,
            **extra,
        },
        "secrets": {"client_id": "application", "client_secret": "example"},
    }


def consent(c, key):
    url = urlsplit(post(c, f"/connections/{key}/authorize")["url"])
    assert url.hostname == "login.microsoftonline.com"
    assert url.path == "/example.org/oauth2/v2.0/authorize"
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert query["login_hint"] == EMAIL.upper() and query["code_challenge_method"] == "S256"
    return query


@pytest.fixture
def graph(monkeypatch):
    result = {
        "token": {
            "access_token": "fixture-ms",
            "refresh_token": "fixture-refresh",
            "expires_in": 3600,
            "scope": "User.Read Mail.Read Calendars.Read https://graph.microsoft.com/Files.Read",
        },
        "user": {"id": "actor-1", "mail": EMAIL},
        "requests": [],
        "fail": None,
    }

    async def token(method, url, **kw):
        assert method == "POST"
        assert url == "https://login.microsoftonline.com/example.org/oauth2/v2.0/token"
        assert "code_verifier" in kw["data"]
        return result["token"].copy()

    async def graph_call(method, url, **kw):
        assert method == "GET" and kw["headers"] == {"Authorization": "Bearer fixture-ms"}
        base = "https://graph.microsoft.com/v1.0/me"
        if url == base:
            assert kw["params"] == {"$select": "id,mail,userPrincipalName"}
            return result["user"].copy()
        assert url in {base + "/messages", base + "/drive/root/children", base + "/events"}
        assert kw["params"] == {"$top": 1, "$select": "id"}
        result["requests"].append(url)
        if result["fail"] and url.endswith(result["fail"]):
            return {"error": "hidden-content"}
        return {"value": [{"id": "hidden-content"}]}

    monkeypatch.setattr(integrations, "request", token)
    monkeypatch.setattr(base, "request", graph_call)
    return result


def test_pinned_graph_identity_and_explicit_service_access(client, graph):
    c = client
    key = post(c, "/connections", profile([]))["id"]
    auth = consent(c, key)
    assert set(auth["scope"].split()) == {"User.Read", "offline_access"}
    assert finish(c, auth).status_code == 303
    assert c.post(c.p + f"/connections/{key}/workspace-check", json={}).status_code == 422
    original = stored(c, key)
    assert original[-1] == "connected"
    auth = upgrade(c, key, READS)
    assert set(auth["scope"].split()) == {
        "User.Read",
        "offline_access",
        "Mail.Read",
        "Files.Read",
        "Calendars.Read",
    }
    graph["user"]["id"] = "actor-2"
    assert finish(c, auth).status_code == 303
    assert stored(c, key) == original
    graph["user"]["id"] = "actor-1"
    assert finish(c, upgrade(c, key, READS)).status_code == 303
    assert record(c, key)["config"]["operations"] == READS
    assert "file_access" not in record(c, key)["config"]
    assert not graph["requests"]
    path = f"/connections/{key}/workspace-check"
    result = post(c, path)
    assert result["ok"] and len(result["checks"]) == 3 and len(graph["requests"]) == 3
    graph["fail"] = "events"
    result = post(c, path)
    assert not result["ok"] and [r["operation"] for r in result["checks"] if not r["ok"]] == [
        "calendar.list"
    ]
    report = c.get(c.p + "/enterprise")
    assert report.is_success and "hidden-content" not in report.text and EMAIL not in report.text
    office = next(x for x in report.json()["connections"] if x["provider"] == "microsoft")[
        "connections"
    ][0]
    assert office["current"] and office["use"] == "interactive"
    assert {v["name"]: v["probe"] for v in office["operations"]} == {
        op: op != "calendar.list" for op in READS
    }
    with c.store.tx(write=False) as tx:
        assert not tx.one("SELECT 1 FROM actions")
        assert not tx.one("SELECT 1 FROM events WHERE data LIKE '%hidden-content%'")


@pytest.mark.parametrize(
    "tenant",
    [
        "common",
        "consumers",
        "organizations",
        "9188040d-6c67-4c5b-b112-36a304b66dad",
        "../example.org",
        "*.example.org",
        "-bad.example",
        "https://example.org",
        "example..org",
    ],
)
def test_organization_cannot_use_shared_authority(client, tenant):
    c = client
    assert c.post(c.p + "/connections", json=profile([], tenant=tenant)).status_code == 422


@pytest.mark.parametrize(
    "change",
    ["missing_scope", "short_scope", "short_token", "missing_refresh", "no_subject", "other_user"],
)
def test_bad_graph_token_cannot_grant_operations(client, graph, change):
    c = client
    key = post(c, "/connections", profile(READS))["id"]
    if change == "short_scope":
        graph["token"]["scope"] = "User.Read Mail.Read"
    elif change == "missing_scope":
        del graph["token"]["scope"]
    elif change == "short_token":
        graph["token"]["expires_in"] = 0
    elif change == "missing_refresh":
        del graph["token"]["refresh_token"]
    elif change == "no_subject":
        del graph["user"]["id"]
    else:
        graph["user"]["mail"] = "other@example.org"
    assert finish(c, consent(c, key)).status_code == 303
    assert record(c, key)["status"] != "connected" and not graph["requests"]


def test_graph_uses_separate_app_ids_for_delegated_operations(client, graph):
    c = client
    key = post(c, "/connections", profile(READS))["id"]
    finish(c, consent(c, key))
    agent, token = external(c, permissions=["tools"], boundary="organization")
    grants = c.p + f"/agents/{agent}/tools/"
    assert c.put(grants + key, json={"operations": READS}).status_code == 403
    assert c.delete(c.p + "/connections/" + key).is_success
    agent_client = profile(READS, oauth_use="agent")
    agent_client["name"] = "Agent app"
    assert c.post(c.p + "/connections", json=agent_client).status_code == 409
    agent_client["secrets"]["client_id"] = "another-application"
    key = post(c, "/connections", agent_client)["id"]
    finish(c, consent(c, key))
    assert c.post(c.p + f"/connections/{key}/workspace-check", json={}).status_code == 403
    assert c.put(grants + key, json={"operations": ["mail.list"]}).is_success

    def operations():
        installed = next(
            v for v in c.get(c.p + "/enterprise").json()["connections"] if v["provider"] == "microsoft"
        )
        entry = next(row for row in installed["connections"] if row["id"] == key)
        return [op["name"] for op in entry["operations"] if op["delegated"]]

    assert operations() == []
    assert c.get(c.p + "/tools", headers={"Authorization": "Bearer " + token}).is_success
    assert operations() == ["mail.list"]
    assert c.put(grants + key, json={"operations": []}).is_success
    assert operations() == []


def test_ms_id_validation_happens_before_approval():
    client = Microsoft({"config": {"operations": list(Microsoft.operations)}}, {})
    for op, params in [
        ("drive.get", {"id": "a/b"}),
        ("mail.get", {"id": ".."}),
        ("drive.folder", {"name": "a/b"}),
        ("mail.send", {"to": EMAIL, "subject": "a\nb", "text": "test"}),
    ]:
        with pytest.raises(AdapterError):
            client.check_operation(op, params)
    client.check_operation("mail.get", {"id": "XYZ+=-"})
