"""Conditional updates use the original file, an explicit approval and a verified readback."""

import asyncio
from copy import deepcopy

import httpx
import pytest
import test_google_workspace as google_cases
from conftest import post
from test_google_workspace import config
from test_office_changes import action, start

from adc import integrations
from adc.adapters import base
from adc.adapters.base import AdapterError
from adc.adapters.office import Google
from adc.security import digest

provider = google_cases.provider
TEXT = "A test update\nSecond line\n"
PARAMS = {"id": "old_file-1", "expected_version": "9007199254740994", "text": TEXT}
NEXT = "9007199254740995"
FILE = "https://www.googleapis.com/drive/v3/files/old_file-1"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files/old_file-1"


@pytest.fixture
def drive(monkeypatch):
    before = {
        "id": PARAMS["id"],
        "version": PARAMS["expected_version"],
        "mimeType": "text/plain",
        "size": "50",
        "trashed": False,
        "capabilities": {"canEdit": True, "canModifyContent": True},
    }
    after = {**before, "size": str(len(TEXT.encode())), "version": NEXT, "sha256Checksum": digest(TEXT)}
    state = {
        "before": before,
        "receipt": deepcopy(after),
        "after": after,
        "patch": 200,
        "read": 200,
        "preflight": 200,
        "etag": '"v17"',
        "calls": [],
    }
    old = base.httpx.AsyncClient

    def respond(r):
        path = str(r.url).split("?")[0]
        assert r.headers["Authorization"].startswith("Bearer ")
        assert r.url.params.get("supportsAllDrives") == "true"
        assert "fields" in r.url.params
        state["calls"].append(r.method)
        if r.method == "PATCH":
            assert path == UPLOAD and r.url.params["uploadType"] == "media"
            assert r.headers["content-type"] == "text/plain; charset=UTF-8"
            if state["etag"] == '"v17"':
                assert r.headers["if-match"] == '"v17"'
            else:
                assert "if-match" not in r.headers
            assert r.content == TEXT.encode()
            if state["patch"] == "timeout":
                raise httpx.ReadTimeout("private detail", request=r)
            return httpx.Response(state["patch"], json=state["receipt"])
        assert r.method == "GET" and path == FILE and "alt" not in r.url.params
        if len(state["calls"]) == 1:
            assert "canModifyContent" in r.url.params["fields"]
            return httpx.Response(
                state["preflight"],
                headers={"ETag": state["etag"]} if state["etag"] else {},
                json=state["before"],
            )
        return httpx.Response(state["read"], json=state["after"])

    monkeypatch.setattr(
        base.httpx, "AsyncClient", lambda **kw: old(transport=httpx.MockTransport(respond), **kw)
    )
    return state


def replace(**extra):
    adapter = Google(config(["drive.update"]), {"access_token": "test"})
    return asyncio.run(adapter.perform("drive.update", {**PARAMS, **extra}))


def test_exact_conditional_upload_and_readback(drive):
    item = replace()
    assert drive["calls"] == ["GET", "PATCH", "GET"]
    assert item == {
        "id": PARAMS["id"],
        "previous_version": PARAMS["expected_version"],
        "version": NEXT,
        "verified": True,
        "sha256Checksum": digest(TEXT),
        "if_match_sent": True,
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "../other"},
        {"id": "abc:second"},
        {"expected_version": "0"},
        {"expected_version": "007"},
        {"expected_version": 7},
        {"expected_version": "1.5"},
        {"expected_version": "2" + "0" * 30},
        {"text": "sample\x00file"},
        {"text": "\u2600" * 46000},
        {"conflict_mode": "overwrite"},
        {"mime": "text/html"},
        {"revision": "1"},
        {"text": ""},
    ],
)
def test_invalid_update_never_contacts_provider(drive, bad):
    with pytest.raises(AdapterError):
        replace(**bad)
    assert not drive["calls"]


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "another"},
        {"version": NEXT},
        {"version": None},
        {"trashed": True},
        {"trashed": None},
        {"mimeType": "application/vnd.google-apps.document"},
        {"mimeType": "application/vnd.google-apps.spreadsheet"},
        {"mimeType": "text/html"},
        {"mimeType": "application/octet-stream"},
        {"size": "131073"},
        {"size": None},
        {"capabilities": {}},
        {"capabilities": {"canEdit": True, "canModifyContent": False}},
        {"capabilities": {"canEdit": False, "canModifyContent": True}},
    ],
)
def test_unsafe_or_changed_target_stops_before_upload(drive, bad):
    drive["before"].update(bad)
    with pytest.raises(AdapterError) as result:
        replace()
    assert not result.value.uncertain
    assert drive["calls"] == ["GET"]


@pytest.mark.parametrize("tag", [None, 'W/"weak"', '"a", "b"', "*", "unquoted"])
def test_missing_or_weak_validator_never_downgrades_silently(drive, tag):
    drive["etag"] = tag
    with pytest.raises(AdapterError, match="no strong ETag"):
        replace()
    assert drive["calls"] == ["GET"]


def test_single_writer_exception_is_explicit(drive):
    drive["etag"] = None
    result = replace(conflict_mode="single_writer")
    assert result["verified"] and not result["if_match_sent"]


@pytest.mark.parametrize(
    "field,value,calls,unknown",
    [
        ("preflight", 500, ["GET"], False),
        ("patch", 412, ["GET", "PATCH"], False),
        ("patch", 500, ["GET", "PATCH"], True),
        ("patch", "timeout", ["GET", "PATCH"], True),
        ("read", 403, ["GET", "PATCH", "GET"], True),
        ("read", 401, ["GET", "PATCH", "GET"], True),
    ],
)
def test_no_blind_retry_even_after_lost_confirmation(drive, field, value, calls, unknown):
    drive[field] = value
    with pytest.raises(AdapterError) as result:
        replace(conflict_mode="single_writer")
    assert "private detail" not in str(result.value) and result.value.uncertain is unknown
    assert drive["calls"] == calls


@pytest.mark.parametrize(
    "part,bad",
    [
        ("receipt", {"id": "another"}),
        ("receipt", {"version": None}),
        ("receipt", {"sha256Checksum": "other"}),
        ("after", {"version": "9007199254740996"}),
        ("after", {"id": "another"}),
        ("after", {"sha256Checksum": "other"}),
        ("after", {"mimeType": "text/html"}),
        ("after", {"trashed": True}),
        ("after", {"size": "1"}),
    ],
)
def test_identity_or_integrity_gap_requires_reconciliation(drive, part, bad):
    drive[part].update(bad)
    with pytest.raises(AdapterError) as result:
        replace()
    assert result.value.uncertain
    assert drive["calls"] == ["GET", "PATCH", "GET"]


@pytest.mark.parametrize(
    "case,outcome",
    [("success", "succeeded"), ("changed", "failed"), ("timeout", "uncertain"), ("sandbox", "failed")],
)
def test_approved_action_end_to_end(client, provider, drive, monkeypatch, case, outcome):
    c = client
    key = start(c, ["drive.update"])
    item = action(c, key, "drive.update", PARAMS)
    gate = c.get(c.p + "/approvals?pending=true").json()[0]
    assert gate["kind"] == "founder" and PARAMS["expected_version"] in gate["reason"]
    assert not asyncio.run(integrations.execute_one(c.store)) and not drive["calls"]
    post(c, "/approvals/" + gate["id"], {"approve": True, "note": "Approved for the fixture file only"})
    if case == "changed":
        drive["before"]["version"] = NEXT
    if case == "timeout":
        drive["patch"] = "timeout"
    if case == "sandbox":
        with c.store.tx() as tx:
            tx.set_meta("enterprise.pilots_only." + c.pid, True)
    # The token fixture has finished. Run the actual request wrapper over the synthetic transport.
    monkeypatch.setattr(base, "request", original_request)
    assert asyncio.run(integrations.execute_one(c.store))
    receipt = c.get(c.p + "/actions/" + item["id"]).json()
    assert receipt["status"] == outcome
    if case == "success":
        assert receipt["result"]["id"] == PARAMS["id"] and receipt["result"]["verified"]
    assert not asyncio.run(integrations.execute_one(c.store))
    assert drive["calls"].count("PATCH") == int(case in {"success", "timeout"})
    assert case != "sandbox" or not drive["calls"]


original_request = base.request
