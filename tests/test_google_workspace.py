"""Workspace contract tests use synthetic responses and no tenant credentials."""

import asyncio
import base64
import hashlib
from email import message_from_bytes
from email.policy import default
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from conftest import external, post

from adc import integrations
from adc.adapters import base, office
from adc.adapters.base import AdapterError
from adc.adapters.office import CAL, DRIVE, GMAIL, GOOGLE, META, Google
from adc.security import now

EMAIL = "reader@example.org"
GOOGLE_USER = {"email": EMAIL, "email_verified": True, "hd": "example.org", "sub": "test-subject"}
OAUTH_CLIENT = {"client_id": "sample.apps.googleusercontent.com", "client_secret": "local-sample"}
START = "2026-01-02T10:00:00+08:00"
END = "2026-01-02T11:00:00+08:00"
MAIL = {"to": "test@example.org", "subject": "Sample", "text": "First line"}
VALUES = {"id": "abc", "range": "Test!A1:B2", "values": [["Item", "Qty"], ["=sample", 3]]}
PARAGRAPH = {"paragraph": {"elements": [{"textRun": {"content": "Tab text"}}]}}
DOCUMENT = {
    "documentId": "abc",
    "tabs": [
        {
            "tabId": "one",
            "documentTab": {"body": {"content": [PARAGRAPH]}},
            "childTabs": [
                {
                    "tabId": "two",
                    "documentTab": {
                        "body": {
                            "content": [
                                {"table": {"tableRows": [{"tableCells": [{"content": [PARAGRAPH]}]}]}}
                            ]
                        }
                    },
                }
            ],
        }
    ],
}
MESSAGE = {
    "id": "abc",
    "threadId": "t01",
    "payload": {
        "mimeType": "multipart/mixed",
        "headers": [{"name": "Subject", "value": "Test"}, {"name": "X-Test", "value": "hidden"}],
        "parts": [
            {
                "mimeType": "multipart/alternative",
                "parts": [
                    {"mimeType": "text/plain", "body": {"data": "SGVsbG8"}},
                    {"mimeType": "text/html", "body": {"data": "PGI+WA=="}},
                ],
            },
            {"mimeType": "text/plain", "filename": "other.txt", "body": {"data": "WA=="}},
            {"mimeType": "text/plain", "body": {"attachmentId": "other-file"}},
        ],
    },
}


def config(ops, **extra):
    return {
        "name": "Workspace sandbox",
        "auth": "oauth",
        "provider": "google",
        "boundary": "organization",
        "secrets": OAUTH_CLIENT.copy(),
        "config": {
            "domain": "example.org",
            "expected_identity": EMAIL.upper(),
            "operations": ops,
            **extra,
        },
    }


def authorize(c, key):
    url = post(c, f"/connections/{key}/authorize")["url"]
    assert urlsplit(url)._replace(query="").geturl() == Google.authorize_url
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def finish(c, params):
    return c.get(
        "/oauth/callback",
        params={"code": "example-code", "state": params["state"]},
        follow_redirects=False,
    )


def record(c, key):
    return next(x for x in c.get(c.p + "/connections").json() if x["id"] == key)


@pytest.fixture
def provider(monkeypatch):
    data = {
        "token": {
            "access_token": "sample-access",
            "refresh_token": "sample-refresh",
            "expires_in": 3600,
            "scope": f"openid {GOOGLE}userinfo.email {META} {DRIVE} {GOOGLE}gmail.compose",
        },
        "user": GOOGLE_USER.copy(),
        "calls": [],
    }

    async def token(method, url, **kw):
        assert method == "POST" and url == Google.token_url
        data["calls"].append(kw["data"])
        return data["token"].copy()

    async def api(method, url, **kw):
        assert kw["headers"] == {"Authorization": "Bearer " + data["token"]["access_token"]}
        if url == "https://openidconnect.googleapis.com/v1/userinfo":
            return data["user"].copy()
        data["calls"].append((method, url))
        if url.endswith("/users/me/profile"):
            return {"emailAddress": EMAIL, "messagesTotal": 3, "threadsTotal": 2, "historyId": "hidden"}
        if url.endswith("/users/me/drafts"):
            return {"id": "unsent-draft"}
        raise AssertionError("Unexpected call")

    monkeypatch.setattr(integrations, "request", token)
    monkeypatch.setattr(base, "request", api)
    return data


def test_scoped_consent_refresh_receipts_approvals_and_revocation(client, provider):
    c = client
    ops = ["gmail.profile", "gmail.draft", "drive.list"]
    result = post(c, "/connections", config(ops))
    key = result["id"]
    path = f"/connections/{key}"
    params = authorize(c, key)
    assert params["access_type"] == "offline" and params["prompt"] == "consent select_account"
    assert params["hd"] == "example.org" and params["login_hint"].casefold() == EMAIL
    assert params["code_challenge_method"] == "S256"
    assert (
        set(params["scope"].split())
        == set(result["scopes"])
        == {"openid", "email", META, DRIVE, GOOGLE + "gmail.compose"}
    )
    assert "client_secret" not in params and "secrets" not in result
    assert (
        c.get(
            "/oauth/callback?state=" + params["state"] + "&code=a&code=b", follow_redirects=False
        ).status_code
        == 400
    )
    callback = finish(c, params)
    assert callback.status_code == 303
    assert callback.headers["location"].endswith("/#/connections?tab=Workspace&connection=" + key)
    assert finish(c, params).is_client_error
    grant = provider["calls"][0]
    assert grant["grant_type"] == "authorization_code"
    assert grant["redirect_uri"] == params["redirect_uri"]
    digest = hashlib.sha256(grant["code_verifier"].encode()).digest()
    assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == params["code_challenge"]
    conn = record(c, key)
    assert conn["status"] == "connected" and conn["identity"] == EMAIL
    for value in ["local-sample", "sample-access", "sample-refresh", "test-subject", "encrypted"]:
        assert value not in str(conn)
    with c.store.tx() as tx:
        row = tx.get("connections", c.pid, key)
        assert c.store.vault.open(key, row["encrypted"])["google_subject"] == "test-subject"
        tx.edit("connections", key, expires_at=now() + 1)
    provider["token"] = {"access_token": "renewed-test-token", "expires_in": 3600}
    post(c, path + "/test")
    assert provider["calls"][-1]["refresh_token"] == "sample-refresh"
    assert provider["calls"][-1]["grant_type"] == "refresh_token"

    def enqueue(op, p):
        return post(c, path + "/actions", {"operation": op, "params": p}, **{"Idempotency-Key": op})

    read = enqueue("gmail.profile", {})
    assert read["status"] == "queued"
    assert asyncio.run(integrations.execute_one(c.store))
    receipt = c.get(c.p + "/actions/" + read["id"]).json()
    assert receipt["result"] == {"emailAddress": EMAIL, "messagesTotal": 3, "threadsTotal": 2}
    write = enqueue("gmail.draft", MAIL)
    assert write["status"] == "awaiting_approval"
    assert not asyncio.run(integrations.execute_one(c.store))
    gate = c.get(c.p + "/approvals").json()[0]
    post(c, "/approvals/" + gate["id"], {"approve": True, "note": "Unsent test draft only"})
    assert asyncio.run(integrations.execute_one(c.store))
    assert provider["calls"][-1][1].endswith("/drafts")
    assert enqueue("gmail.draft", MAIL)["id"] == write["id"]
    assert not asyncio.run(integrations.execute_one(c.store))
    activity = c.get(c.p + path + "/diagnostics").json()["operation_activity"]
    assert {x["operation"] for x in activity if x["last_success"]} == {"gmail.profile", "gmail.draft"}
    assert "First line" not in str(activity)
    assert c.post(
        c.p + path + "/actions",
        json={"operation": "gmail.send", "params": MAIL},
        headers={"Idempotency-Key": "send"},
    ).is_client_error
    personal, _ = external(c, permissions=["tools"])
    assert (
        c.put(
            c.p + f"/agents/{personal}/tools/{key}", json={"operations": ["gmail.profile"]}
        ).status_code
        == 403
    )
    state = authorize(c, key)
    assert c.delete(c.p + path).is_success
    assert finish(c, state).is_client_error
    assert record(c, key)["status"] == "revoked"


@pytest.mark.parametrize(
    "change,diagnostic",
    [
        ({"user": {"email_verified": False}}, "verified Google"),
        ({"user": {"email": "other@example.org"}}, "pinned account"),
        ({"user": {"hd": "other.example"}}, "Wrong Workspace domain"),
        ({"user": {"hd": ""}}, "Wrong Workspace domain"),
        ({"user": {"sub": None}}, "stable account"),
        ({"token": {"scope": "openid email"}}, "only part"),
        ({"token": {"refresh_token": ""}}, "Offline access"),
        ({"token": {"expires_in": 0}}, "token lifetime"),
    ],
)
def test_invalid_google_grants_are_never_connected(client, provider, change, diagnostic):
    for k, v in change.items():
        provider[k].update(v)
    key = post(client, "/connections", config(["gmail.profile"]))["id"]
    assert finish(client, authorize(client, key)).status_code == 303
    conn = record(client, key)
    assert conn["status"] == "expired" and diagnostic in conn["diagnostic"]
    with client.store.tx(write=False) as tx:
        row = tx.get("connections", client.pid, key)
        assert client.store.vault.open(key, row["encrypted"]) == OAUTH_CLIENT


@pytest.mark.parametrize(
    "reason,guidance",
    [
        ("access_denied", "test user"),
        ("admin_policy_enforced", "administrator"),
        ("org_internal", "managed account"),
        ("invalid_scope", "Data Access"),
        ("redirect_uri_mismatch", "Authorized redirect URIs"),
        ("untrusted-return-value", "did not finish"),
    ],
)
def test_google_declined_authorization_has_safe_guidance(client, provider, reason, guidance):
    c = client
    key = post(c, "/connections", config([]))["id"]
    params = authorize(c, key)
    response = c.get(
        "/oauth/callback",
        params={
            "state": params["state"],
            "error": reason,
            "error_description": "untrusted-return-value",
            "code": "code-must-not-be-exchanged",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303 and response.headers["location"].endswith("connection=" + key)
    item = record(c, key)
    assert item["status"] == "pending" and guidance in item["diagnostic"]
    assert "untrusted-return-value" not in str(item) and "code-must-not-be-exchanged" not in str(item)
    assert not provider["calls"]
    assert finish(c, params).status_code >= 400


def test_cancelled_google_reauthorization_explains_existing_grant(client, provider):
    c = client
    key = post(c, "/connections", config([]))["id"]
    finish(c, authorize(c, key))
    params = authorize(c, key)
    c.get(
        "/oauth/callback",
        params={"state": params["state"], "error": "access_denied"},
        follow_redirects=False,
    )
    item = record(c, key)
    assert item["status"] == "connected" and item["identity"] == EMAIL
    assert "kept the previous authorization" in item["diagnostic"]


def test_google_subject_cannot_change_on_reauthorization(client, provider):
    key = post(client, "/connections", config(["gmail.profile"]))["id"]
    finish(client, authorize(client, key))
    provider["user"]["sub"] = "different-identifier"
    finish(client, authorize(client, key))
    conn = record(client, key)
    assert conn["status"] == "expired" and "identifier changed" in conn["diagnostic"]
    other = config([])
    other["name"] = "Personal sandbox"
    other["boundary"] = "personal"
    del other["config"]["domain"]
    key = post(client, "/connections", other)["id"]
    params = authorize(client, key)
    assert "hd" not in params
    finish(client, params)
    assert "personal account" in record(client, key)["diagnostic"]


def test_file_and_mail_scope_selection():
    def scopes(ops, access):
        return set(Google(config(ops, file_access=access), OAUTH_CLIENT).scopes()) - {"openid", "email"}

    checks = ["drive.list", "drive.get", "drive.revisions", "sheets.read", "docs.text"]
    assert scopes(checks, "selected") == {DRIVE}
    assert scopes(checks, "existing") == {
        GOOGLE + n for n in ["drive.metadata.readonly", "documents.readonly", "spreadsheets.readonly"]
    }
    assert scopes(checks + ["drive.text", "docs.append"], "existing") == {
        GOOGLE + "drive.readonly",
        DRIVE,
    }
    assert scopes(["gmail.inbox", "gmail.metadata"], "selected") == {META}
    assert scopes(["gmail.list", "gmail.metadata", "calendar.list", "calendar.create"], "selected") == {
        GMAIL,
        CAL,
    }
    for args in [
        {"domain": "*.example.org"},
        {"domain": "bad"},
        {"domain": "https://example.org"},
        {"domain": ""},
        {"expected_identity": "two@example.org,test@example.org"},
        {"file_access": "all"},
    ]:
        with pytest.raises(AdapterError):
            Google(config([], **args), OAUTH_CLIENT).validate()


CASES = {
    "gmail.profile": ({}, "GET", "/users/me/profile"),
    "gmail.inbox": ({"page": "after"}, "GET", "/users/me/messages"),
    "gmail.list": ({"query": "in:inbox", "page": "after"}, "GET", "/users/me/messages"),
    "gmail.metadata": ({"id": "abc"}, "GET", "/messages/abc"),
    "gmail.text": ({"id": "abc"}, "GET", "/messages/abc"),
    "gmail.get": ({"id": "abc"}, "GET", "/messages/abc"),
    "gmail.draft": (MAIL, "POST", "/users/me/drafts"),
    "gmail.send": (MAIL, "POST", "/messages/send"),
    "drive.list": ({"query": "trashed = false", "page": "after"}, "GET", "/drive/v3/files"),
    "drive.get": ({"id": "abc"}, "GET", "/files/abc"),
    "drive.update": (
        {"id": "abc", "expected_version": "7", "text": "Hello"},
        "PATCH",
        "/upload/drive/v3/files/abc",
    ),
    "drive.revisions": ({"id": "abc", "page": "after"}, "GET", "/files/abc/revisions"),
    "drive.text": ({"id": "abc"}, "GET", "/files/abc"),
    "drive.create": (
        {"name": "Samples", "parent": "p001", "mime": "application/vnd.google-apps.folder"},
        "POST",
        "/drive/v3/files",
    ),
    "drive.upload": (
        {"name": "Example.txt", "text": "Hello", "parent": "p001"},
        "POST",
        "/upload/drive/v3/files",
    ),
    "calendar.list": ({"after": START, "before": END, "page": "after"}, "GET", "/primary/events"),
    "calendar.get": ({"id": "abc", "calendar": EMAIL}, "GET", "/reader%40example.org/events/abc"),
    "calendar.create": ({"title": "Test", "start": START, "end": END}, "POST", "/primary/events"),
    "calendar.update": ({"id": "abc", "start": START, "end": END}, "PATCH", "/primary/events/abc"),
    "docs.create": ({"title": "Test"}, "POST", "/v1/documents"),
    "docs.get": ({"id": "abc"}, "GET", "/documents/abc"),
    "docs.text": ({"id": "abc", "tab": "two"}, "GET", "/documents/abc"),
    "docs.append": ({"id": "abc", "tab": "one", "text": "Sample"}, "POST", "/documents/abc:batchUpdate"),
    "sheets.create": ({"title": "Test"}, "POST", "/v4/spreadsheets"),
    "sheets.info": ({"id": "abc"}, "GET", "/spreadsheets/abc"),
    "sheets.read": ({"id": "abc", "range": VALUES["range"]}, "GET", "/abc/values/Test%21A1%3AB2"),
    "sheets.append": (VALUES, "POST", "/abc/values/Test%21A1%3AB2:append"),
    "sheets.update": (VALUES, "PUT", "/abc/values/Test%21A1%3AB2"),
}


@pytest.mark.parametrize("op", list(Google.operations))
def test_google_operation_contract(op, monkeypatch):
    data, verb, ending = CASES[op]
    calls = []

    async def api(method, url, **kw):
        if op == "drive.update" and method == "GET":
            assert url == "https://www.googleapis.com/drive/v3/files/abc"
            assert kw["headers"]["Authorization"] == "Bearer example-access"
            assert kw["params"]["supportsAllDrives"]
            info = {"id": "abc", "mimeType": "text/plain", "size": "5", "trashed": False}
            if not calls:
                assert kw["with_etag"]
                return {
                    **info,
                    "version": "7",
                    "capabilities": {"canEdit": True, "canModifyContent": True},
                }, '"etag7"'
            return {**info, "version": "8", "sha256Checksum": hashlib.sha256(b"Hello").hexdigest()}
        assert method == verb and url.endswith(ending)
        assert urlsplit(url).hostname in {
            "gmail.googleapis.com",
            "www.googleapis.com",
            "docs.googleapis.com",
            "sheets.googleapis.com",
        }
        assert kw["headers"]["Authorization"] == "Bearer example-access"
        calls.append(kw)
        if op == "drive.update":
            return {"id": "abc", "version": "8"}
        return {
            "gmail.profile": {"emailAddress": EMAIL},
            "gmail.text": MESSAGE,
            "docs.text": DOCUMENT,
        }.get(op, {"id": "ok"})

    monkeypatch.setattr(base, "request", api)
    monkeypatch.setattr(office, "request", api)
    client = Google({**config([op]), "identity": EMAIL}, {"access_token": "example-access"})
    output = asyncio.run(client.perform(op, data))
    assert len(calls) == 1
    call = calls[0]
    params = call.get("params", {})
    if data.get("page"):
        assert params["pageToken"] == data["page"]
    if data.get("query"):
        assert params["q"] == data["query"]
    if op == "gmail.inbox":
        assert params["labelIds"] == "INBOX" and "q" not in params
    if op == "gmail.text":
        assert output["text"] == "Hello" and output["headers"] == MESSAGE["payload"]["headers"][:1]
    if op == "gmail.metadata":
        assert params["format"] == "metadata" and "snippet" not in params["fields"]
    if op in {"gmail.send", "gmail.draft"}:
        mail = call["json"]
        if op == "gmail.draft":
            mail = mail["message"]
        msg = message_from_bytes(base64.urlsafe_b64decode(mail["raw"]), policy=default)
        assert msg["From"] == EMAIL and msg["To"] == MAIL["to"]
        assert msg["Subject"] == MAIL["subject"] and msg.get_content().strip() == MAIL["text"]
    if op == "drive.text":
        assert call["plain_text"] and params["alt"] == "media"
    if op == "drive.update":
        assert call["headers"]["If-Match"] == '"etag7"'
        assert call["content"] == b"Hello" and params["uploadType"] == "media"
        assert output["verified"] and output["version"] == "8" and output["id"] == "abc"
    if op == "drive.upload":
        assert b"Hello" in call["content"] and b'"parents":["p001"]' in call["content"]
        assert call["headers"]["Content-Type"].startswith("multipart/related;")
        assert params["uploadType"] == "multipart"
    if op in {"drive.list", "drive.get"}:
        assert params["supportsAllDrives"] and "version" in params["fields"]
    if op == "calendar.list":
        assert params["timeMin"] == START and params["timeMax"] == END
    if op == "docs.text":
        assert params["includeTabsContent"] and output["tabs"] == [
            {"tabId": "two", "title": None, "text": "Tab text"}
        ]
    if op == "docs.append":
        assert call["json"]["requests"][0]["insertText"]["endOfSegmentLocation"] == {"tabId": "one"}
    if op in {"sheets.append", "sheets.update"}:
        assert params["valueInputOption"] == "RAW" and call["json"]["values"] == VALUES["values"]


@pytest.mark.parametrize(
    "op,bad",
    [
        ("gmail.inbox", {"query": "any"}),
        ("gmail.send", {**MAIL, "subject": "Subject\r\nBcc: hidden@example.org"}),
        ("gmail.draft", {**MAIL, "to": "test@example.org,hidden@example.org"}),
        ("calendar.list", {"after": END, "before": START}),
        ("calendar.create", {"title": "invalid", "start": START, "end": "2026-01-02T11:00"}),
        ("drive.text", {"id": "../other"}),
        ("docs.append", {"id": "abc", "text": "test", "tab": "../other"}),
        ("sheets.append", {**VALUES, "values": [[]]}),
        ("sheets.read", {"id": "abc", "range": ".."}),
    ],
)
def test_bad_parameters_fail_before_approval(op, bad):
    with pytest.raises(AdapterError):
        Google(config([op]), {}).check_operation(op, bad)


def test_plain_file_limits(monkeypatch):
    response = {"content": b"\xef\xbb\xbfHello", "headers": {"Content-Type": "text/plain"}}
    original = httpx.AsyncClient

    def transport(**kwargs):
        return original(
            transport=httpx.MockTransport(lambda r: httpx.Response(200, **response)), **kwargs
        )

    monkeypatch.setattr(base.httpx, "AsyncClient", transport)

    def get():
        return asyncio.run(base.request("GET", "https://www.googleapis.com/", plain_text=True))

    assert get() == {"text": "Hello"}
    response["content"] = b"x" * (128 * 1024 + 1)
    with pytest.raises(AdapterError, match="128 KiB"):
        get()
    response["headers"] = {"Content-Type": "application/pdf"}
    with pytest.raises(AdapterError, match="UTF-8"):
        get()


def test_read_only_service_checks_keep_business_data_out_of_receipts(client, provider, monkeypatch):
    c = client
    provider["token"]["scope"] += " " + CAL + ".readonly"
    ops = ["gmail.profile", "drive.list", "calendar.list", "docs.text", "sheets.info"]
    key = post(c, "/connections", config(ops))["id"]
    finish(c, authorize(c, key))
    path = "/connections/" + key
    calls = []
    userinfo = base.request

    async def api(method, url, **kw):
        if url.endswith("/userinfo"):
            return await userinfo(method, url, **kw)
        assert method == "GET"
        p = kw["params"]
        calls.append(p)
        if url.endswith("/profile"):
            assert p == {"fields": "emailAddress"}
            return {"emailAddress": EMAIL}
        if url.endswith("/files"):
            assert (
                p["fields"] == "kind" and p["pageSize"] == 1 and p["q"].startswith("name = 'adc-check-")
            )
            return {"kind": "drive#fileList"}
        if url.endswith("/events"):
            assert p["fields"] == "kind" and p["maxResults"] == 1 and p["q"].startswith("adc-check-")
            return {"kind": "calendar#events"}
        if url.endswith("/doc_sample"):
            assert p == {"fields": "documentId"}
            return {"documentId": "doc_sample", "title": "Sensitive sample"}
        if url.endswith("/sheet_sample"):
            assert p == {"fields": "spreadsheetId"}
            return {"spreadsheetId": "sheet_sample"}
        raise AssertionError(url)

    monkeypatch.setattr(base, "request", api)
    report = post(c, path + "/workspace-check")
    assert report["ok"] and len(report["checks"]) == 3
    body = {"document_id": "doc_sample", "spreadsheet_id": "sheet_sample"}
    report = post(c, path + "/workspace-check", body)
    assert report["ok"] and {x["operation"] for x in report["checks"]} == set(ops)
    assert len(calls) == 8
    proof = c.get(c.p + path + "/diagnostics").json()
    assert proof["service_check"] == report and proof["operation_activity"] == []
    assert proof["last_successful_operation"] is None
    with c.store.tx(write=False) as tx:
        receipts = tx.all("SELECT data FROM events WHERE type='connection.services_checked'")
        assert len(receipts) == 2 and not tx.one("SELECT 1 FROM actions")
        for value in ["Sensitive sample", "doc_sample", "sheet_sample", EMAIL, "adc-check-"]:
            assert value not in str(receipts)
    assert (
        c.post(c.p + path + "/workspace-check", json={"spreadsheet_id": "../unexpected"}).status_code
        == 422
    )
    assert c.post(c.p + path + "/workspace-check", json={"operation": "gmail.send"}).status_code == 422
    assert len(calls) == 8


def test_service_check_uses_only_granted_reads_and_records_partial_failure(
    client, provider, monkeypatch
):
    c = client
    key = post(c, "/connections", config(["gmail.profile", "drive.list", "gmail.draft"]))["id"]
    finish(c, authorize(c, key))
    path = c.p + "/connections/" + key + "/workspace-check"
    userinfo = base.request

    async def block_drive(method, url, **kw):
        if url.endswith("/files"):
            raise AdapterError("Upstream HTTP 403. Check account and scopes.")
        return await userinfo(method, url, **kw)

    monkeypatch.setattr(base, "request", block_drive)
    assert c.post(path, json={"document_id": "ungranted"}).status_code == 422
    assert c.post(path, json={"spreadsheet_id": "ungranted"}).status_code == 422
    result = c.post(path, json={}).json()
    assert result["ok"] is False
    assert {x["operation"]: x["ok"] for x in result["checks"]} == {
        "gmail.profile": True,
        "drive.list": False,
    }
    assert record(c, key)["status"] == "connected"
    assert c.delete(c.p + "/connections/" + key).is_success
    assert c.post(path, json={}).status_code == 409


def test_failed_read_cannot_be_recorded_as_an_external_write(client, provider, monkeypatch):
    c = client
    key = post(c, "/connections", config(["gmail.profile"]))["id"]
    finish(c, authorize(c, key))
    path = "/connections/" + key + "/actions"
    action = post(
        c, path, {"operation": "gmail.profile", "params": {}}, **{"Idempotency-Key": "read-profile"}
    )

    async def timeout(*args, **kwargs):
        raise AdapterError("Connection timed out", uncertain=True)

    monkeypatch.setattr(base, "request", timeout)
    assert asyncio.run(integrations.execute_one(c.store))
    route = "/actions/" + action["id"]
    receipt = c.get(c.p + route).json()
    assert receipt["read_only"] and receipt["status"] == "failed"
    refusal = c.post(
        c.p + route + "/reconcile", json={"outcome": "confirmed", "evidence": "unknown result"}
    )
    assert refusal.status_code == 409 and "Reads" in refusal.json()["detail"]
    from adc.execution import reconcile

    with c.store.tx() as tx:
        tx.edit("actions", action["id"], status="sending", updated_at=now() - 350)
        reconcile(tx)
    assert c.get(c.p + route).json()["status"] == "failed"


@pytest.mark.parametrize("purpose", ["", "personal", "both", True])
def test_invalid_google_client_purpose_refused(client, purpose):
    data = config(["gmail.profile"], oauth_use=purpose)
    assert client.post(client.p + "/connections", json=data).status_code == 422


@pytest.mark.parametrize("first,second", [("interactive", "agent"), ("agent", "interactive")])
def test_google_client_purpose_is_shared_across_projects_even_after_revocation(client, first, second):
    c = client
    body = config([], oauth_use=first)
    initial = post(c, "/connections", body)
    assert initial["config"]["oauth_use"] == first
    other = c.post("/api/v1/projects", json={"name": "Another sandbox"}).json()["id"]
    url = f"/api/v1/projects/{other}/connections"
    candidate = config([], oauth_use=second)
    candidate["secrets"]["client_id"] = OAUTH_CLIENT["client_id"].upper()
    for _ in range(2):
        response = c.post(url, json=candidate)
        assert response.status_code == 409 and "different Google OAuth" in response.json()["detail"]
        assert OAUTH_CLIENT["client_id"] not in response.text.lower()
        assert c.delete(c.p + "/connections/" + initial["id"]).is_success
    assert c.post(url, json=body).is_success
    with c.store.tx(write=False) as tx:
        reservations = tx.all("SELECT key,value FROM meta WHERE key LIKE 'google.client.%'")
        assert len(reservations) == 1 and OAUTH_CLIENT["client_id"] not in str(reservations)


def test_google_only_agent_client_can_be_delegated_and_owner_cannot_run_its_operations(client, provider):
    c = client
    ops = ["gmail.profile"]
    agent, token = external(c, permissions=["tools"], boundary="organization")
    direct = post(c, "/connections", config(ops))
    assert direct["config"]["oauth_use"] == "interactive"
    finish(c, authorize(c, direct["id"]))
    grants = c.p + f"/agents/{agent}/tools/"
    assert c.put(grants + direct["id"], json={"operations": ops}).status_code == 403
    body = config(ops, oauth_use="agent")
    body["name"] = "Approved agents"
    body["secrets"]["client_id"] = "agent.apps.googleusercontent.com"
    key = post(c, "/connections", body)["id"]
    finish(c, authorize(c, key))
    assert record(c, key)["status"] == "connected"
    action = {"operation": "gmail.profile", "params": {}}
    path = c.p + "/connections/" + key
    assert (
        c.post(path + "/actions", json=action, headers={"Idempotency-Key": "direct"}).status_code == 403
    )
    assert c.post(path + "/workspace-check", json={}).status_code == 403
    assert c.put(grants + key, json={"operations": ops}).is_success
    auth = {"Authorization": "Bearer " + token}
    listed = c.get(c.p + "/tools", headers=auth).json()
    assert len(listed) == 1 and listed[0]["connection_id"] == key
    item = post(c, "/tools/" + key + "/actions", action, token, **{"Idempotency-Key": "delegated"})
    assert item["status"] == "awaiting_approval" and not asyncio.run(integrations.execute_one(c.store))
    gate = c.get(c.p + "/approvals?pending=true").json()[0]
    post(
        c, "/approvals/" + gate["id"], {"approve": True, "note": "Delegated Google test on sample data"}
    )
    assert asyncio.run(integrations.execute_one(c.store))
    result = c.get(c.p + "/tools/actions/" + item["id"], headers=auth).json()
    assert result["status"] == "succeeded" and result["result"]["emailAddress"] == EMAIL
    assert c.put(grants + key, json={"operations": []}).is_success
    assert c.get(c.p + "/tools/actions/" + item["id"], headers=auth).status_code == 403


@pytest.mark.parametrize("revoke_first", [True, False])
def test_existing_google_client_remains_reserved_for_owner_actions(client, provider, revoke_first):
    c = client
    key = post(c, "/connections", config(["gmail.profile"]))["id"]
    finish(c, authorize(c, key))
    with c.store.tx() as tx:
        tx.sql("DELETE FROM meta WHERE key LIKE 'google.%'")
        tx.edit("connections", key, config=config(["gmail.profile"])["config"])
    if revoke_first:
        assert c.delete(c.p + "/connections/" + key).is_success
    new = config([], oauth_use="agent")
    new["name"] = "Other client"
    assert c.post(c.p + "/connections", json=new).status_code == 409
    if not revoke_first:
        post(
            c,
            "/connections/" + key + "/actions",
            {"operation": "gmail.profile", "params": {}},
            **{"Idempotency-Key": "manual"},
        )
        assert asyncio.run(integrations.execute_one(c.store))
        assert provider["calls"][-1][1].endswith("/profile")


def test_unreadable_legacy_google_credentials_do_not_prevent_revocation(client):
    c = client
    first = post(c, "/connections", config([]))["id"]
    second = config([])
    second["name"] = "Other"
    second["secrets"]["client_id"] = "other.apps.googleusercontent.com"
    other = post(c, "/connections", second)["id"]
    with c.store.tx() as tx:
        tx.sql("DELETE FROM meta WHERE key LIKE 'google.%'")
        tx.edit(
            "connections",
            other,
            encrypted=tx.get("connections", c.pid, first)["encrypted"],
        )
    candidate = config([], oauth_use="agent")
    candidate["name"] = "New client"
    reply = c.post(c.p + "/connections", json=candidate)
    assert reply.status_code == 409 and "Cannot verify an earlier" in reply.text
    for key in (first, other):
        assert c.delete(c.p + "/connections/" + key).is_success
        assert record(c, key)["status"] == "revoked"
    reply = c.post(c.p + "/connections", json=candidate)
    assert reply.status_code == 409 and "different Google OAuth" in reply.text
    candidate["secrets"]["client_id"] = "fresh.apps.googleusercontent.com"
    assert c.post(c.p + "/connections", json=candidate).is_success


def test_legacy_google_grant_cannot_send_queued_work_or_show_prior_results(client, provider):
    c = client
    key = post(c, "/connections", config(["gmail.profile"], oauth_use="agent"))["id"]
    finish(c, authorize(c, key))
    agent, token = external(c, permissions=["tools"], boundary="organization")
    path = c.p + f"/agents/{agent}/tools/{key}"
    assert c.put(path, json={"operations": ["gmail.profile"]}).is_success
    body = {"operation": "gmail.profile", "params": {}}
    item = post(c, "/tools/" + key + "/actions", body, token, **{"Idempotency-Key": "sample"})
    gate = c.get(c.p + "/approvals?pending=true").json()[0]
    post(c, "/approvals/" + gate["id"], {"approve": True, "note": "Approved before upgrade"})
    with c.store.tx() as tx:
        tx.edit("connections", key, config=config(["gmail.profile"])["config"])
    calls = len(provider["calls"])
    assert asyncio.run(integrations.execute_one(c.store))
    assert len(provider["calls"]) == calls
    receipt = c.get(c.p + "/actions/" + item["id"]).json()
    assert receipt["status"] == "failed" and "No operation sent" in receipt["error"]
    auth = {"Authorization": "Bearer " + token}
    assert c.get(c.p + "/tools", headers=auth).json() == []
    assert c.get(c.p + "/tools/actions/" + item["id"], headers=auth).status_code == 403
    assert (
        c.post(
            c.p + "/tools/" + key + "/actions", headers={**auth, "Idempotency-Key": "another"}, json=body
        ).status_code
        == 403
    )
    assert c.put(path, json={"operations": []}).is_success


def upgrade(c, key, ops=None, file_access="existing"):
    url = post(
        c,
        f"/connections/{key}/workspace-consent",
        {"operations": ops or ["gmail.profile", "drive.list"], "file_access": file_access},
    )["url"]
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def signed_in(c, **extra):
    key = post(c, "/connections", config([], **extra))["id"]
    assert finish(c, authorize(c, key)).status_code == 303
    assert record(c, key)["status"] == "connected"
    return key


def stored(c, key):
    with c.store.tx(write=False) as tx:
        row = tx.get("connections", c.pid, key)
        return row["encrypted"], row["tested_at"], row["config"], row["status"]


def test_upgrade_workspace_permissions_requires_matching_fresh_consent(client, provider):
    c = client
    key = signed_in(c)
    before = stored(c, key)
    stale = upgrade(c, key)
    old = authorize(c, key)
    params = upgrade(c, key)
    assert params["code_challenge_method"] == "S256"
    assert params["hd"] == "example.org"
    assert set(params["scope"].split()) == {"openid", "email", META, GOOGLE + "drive.metadata.readonly"}
    assert stored(c, key) == before
    provider["token"]["scope"] = params["scope"]
    assert finish(c, params).status_code == 303
    assert finish(c, params).status_code == 400
    saved = stored(c, key)
    assert saved[2]["operations"] == ["gmail.profile", "drive.list"]
    assert saved[2]["file_access"] == "existing" and saved[2]["oauth_use"] == "interactive"
    assert saved[0] != before[0]
    assert saved[3] == "connected"
    assert finish(c, stale).status_code == 409
    assert finish(c, old).status_code == 409
    assert len(provider["calls"]) == 2
    assert stored(c, key) == saved
    assert (
        c.post(
            c.p + f"/connections/{key}/workspace-consent",
            json={"operations": ["gmail.get"], "file_access": "selected"},
        ).status_code
        == 409
    )
    with c.store.tx(write=False) as tx:
        assert tx.one("SELECT COUNT(*) AS n FROM tool_grants")["n"] == 0
        assert tx.one("SELECT COUNT(*) AS n FROM actions")["n"] == 0
        assert (
            tx.one("SELECT COUNT(*) AS n FROM events WHERE type='connection.workspace_consent'")["n"]
            == 1
        )


@pytest.mark.parametrize("result", ["denied", "short", "domain", "subject", "email", "offline", "token"])
def test_workspace_upgrade_failure_keeps_original_credential(client, provider, result):
    c = client
    key = signed_in(c)
    before = stored(c, key)
    params = upgrade(c, key, file_access="selected")
    assert DRIVE in params["scope"]
    if result == "denied":
        assert (
            c.get(
                "/oauth/callback",
                params={"state": params["state"], "error": "access_denied"},
                follow_redirects=False,
            ).status_code
            == 303
        )
    else:
        if result == "short":
            provider["token"]["scope"] = "openid email"
        elif result == "offline":
            del provider["token"]["refresh_token"]
        elif result == "token":
            provider["token"]["expires_in"] = "invalid"
        else:
            field = {"domain": "hd", "subject": "sub", "email": "email"}[result]
            provider["user"][field] = "other@example.org"
        assert finish(c, params).status_code == 303
    assert "kept the previous" in record(c, key)["diagnostic"]
    assert stored(c, key) == before
    assert finish(c, params).status_code == 400


@pytest.mark.parametrize(
    "ops", [[], ["gmail.send"], ["drive.create", "drive.list"], ["bad"], ["gmail.profile"] * 2]
)
def test_upgrade_blocks_writes_and_unknown_operations(client, provider, ops):
    c = client
    key = signed_in(c)
    assert (
        c.post(
            c.p + f"/connections/{key}/workspace-consent",
            json={"operations": ops, "file_access": "existing"},
        ).status_code
        == 422
    )
    assert not record(c, key)["config"]["operations"]


def test_upgrade_cannot_repurpose_agent_or_revoked_client(client, provider):
    c = client
    key = signed_in(c, oauth_use="agent")
    body = {"operations": ["drive.list"], "file_access": "existing"}
    assert c.post(c.p + f"/connections/{key}/workspace-consent", json=body).status_code == 409
    profile = config([])
    profile["secrets"]["client_id"] = "another.apps.googleusercontent.com"
    profile["name"] = "Another connection"
    key = post(c, "/connections", profile)["id"]
    assert c.post(c.p + f"/connections/{key}/workspace-consent", json=body).status_code == 409
    assert finish(c, authorize(c, key)).status_code == 303
    params = upgrade(c, key)
    assert c.delete(c.p + f"/connections/{key}").is_success
    # Revocation also invalidates all unconsumed provider states.
    assert finish(c, params).status_code == 400
    assert record(c, key)["status"] == "revoked"
