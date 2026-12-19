"""The host can reconcile a stream without importing runnable work."""

import json
import sqlite3
from argparse import Namespace

import pytest
from fastapi import HTTPException

from adc import cli, shadow, transfer
from adc.operations import offline_tx
from adc.security import digest, now


def sample(c, *, age=90, **values):
    return shadow.Snapshot.model_validate(
        dict(
            version=1,
            project_id=c.pid,
            boundary="organization",
            source="office",
            issuer=digest("private"),
            captured_at=now() - age,
            items=[
                {
                    "ref": digest("one"),
                    "kind": "request",
                    "state": "awaiting_acceptance",
                    "case_ref": digest("issue"),
                },
                {
                    "ref": digest("two"),
                    "kind": "attempt",
                    "state": "delivery_accepted",
                    "case_ref": digest("issue"),
                    "parent_ref": digest("one"),
                    "session_ref": digest("session"),
                },
            ],
        )
        | values
    )


def compare(c, source, stage=True, **kw):
    with c.store.tx() as tx:
        return shadow.compare(tx, transfer.host_owner(tx, c.pid), source, stage=stage, **kw)


def test_read_only_inventory_history_and_removals(client):
    c = client
    s = sample(c)

    def counts():
        with c.store.tx(write=False) as tx:
            return {
                table: tx.one("SELECT COUNT(*) n FROM " + table)["n"]
                for table in (
                    "events",
                    "tasks",
                    "runs",
                    "imports",
                    "approvals",
                    "actions",
                    "deliveries",
                    "sessions",
                    "alerts",
                )
            }

    before = counts()
    first = compare(c, s, False)
    assert first["delta"]["added"] == 2 and first["cases"] == first["sessions"] == 1
    with c.store.tx(write=False) as tx:
        assert shadow.reports(tx, c.pid) == []
    assert compare(c, s)["fingerprint"] == first["fingerprint"]
    replay = compare(c, s.model_copy(update={"items": list(reversed(s.items))}))
    assert replay["revision"] == 1 and replay["delta"]["unchanged"] == 2
    same = sample(c, age=75)
    assert compare(c, same)["revision"] == 1
    r = s.items[0].model_copy(update={"state": "failed"})
    new = sample(c, age=60, items=[r])
    assert compare(c, new)["delta"] == {
        "changed": 1,
        "unchanged": 0,
        "missing": 1,
        "added": 0,
        "returned": 0,
    }
    with c.store.tx(write=False) as tx:
        one = shadow.details(tx, c.pid, "office", limit=1)
        two = shadow.details(tx, c.pid, "office", after=one["next"], limit=1)
        changes = {row["change"]: row for row in one["items"] + two["items"]}
        assert (
            changes["missing"]["present"] == 0
            and changes["changed"]["prior_state"] == "awaiting_acceptance"
        )
        assert len(one["history"]) == 2 and two["next"] is None
        assert not shadow.reports(tx, "different")
        with pytest.raises(HTTPException):
            shadow.details(tx, "different", "office")
    assert compare(c, sample(c, age=45))["delta"]["returned"] == 1
    with pytest.raises(HTTPException, match="empty snapshot"):
        compare(c, sample(c, age=30, items=[]))
    assert compare(c, sample(c, age=15, items=[]), allow_empty=True)["delta"]["missing"] == 2
    assert counts() == before


def test_inventory_conflicts_are_atomic(client):
    c = client
    s = sample(c)
    compare(c, s)
    for conflict in [
        {"project_id": "other"},
        {"issuer": digest("other")},
        {"captured_at": s.captured_at - 1},
        {"captured_at": now() + 500},
        {"items": [s.items[0]]},
        {"items": s.items * 2},
        {"captured_at": now(), "items": [s.items[0].model_copy(update={"kind": "attempt"})]},
        {"captured_at": now(), "items": [s.items[0].model_copy(update={"parent_ref": s.items[0].ref})]},
    ]:
        with pytest.raises(HTTPException):
            compare(c, s.model_copy(update=conflict))
    with c.store.tx() as tx:
        assert shadow.reports(tx, c.pid)[0]["total"] == 2
        assert shadow.details(tx, c.pid, "office")["revision"] == 1
        tx.set_meta("fenced", True)
    with pytest.raises(HTTPException, match="fenced"):
        compare(c, s)


def test_only_opaque_metadata_is_permitted(client):
    model = sample(client)
    assert shadow.parse(model.model_dump_json().encode()) == model
    for raw in [
        b"x" * (shadow.MAX_BYTES + 1),
        b"\xff",
        b'{"version":1,"version":1}',
        b"[" * 1400,
        *[
            json.dumps(model.model_dump() | obj).encode()
            for obj in [
                {"version": True},
                {"captured_at": "now"},
                {"boundary": "personal"},
                {"issuer": "untrusted"},
                {"items": [model.items[0].model_dump() | {"private_field": "private_value"}]},
                {"items": [{"ref": "name", "kind": "request", "state": "free text"}]},
                {"items": [model.items[1].model_dump() | {"state": "accepted"}]},
            ]
        ],
    ]:
        with pytest.raises(ValueError, match="opaque") as problem:
            shadow.parse(raw)
        assert "private" not in str(problem.value)


def test_shadow_cli_no_implicit_initialization(client, tmp_path, monkeypatch):
    c = client
    path = tmp_path / "sample.json"
    path.write_text(sample(c).model_dump_json())
    args = Namespace(cmd="shadow", mode="diff", project=c.pid, inventory=str(path))
    empty = tmp_path / "no-installation"
    monkeypatch.setenv("ADC_HOME", str(empty))
    with pytest.raises(HTTPException, match="No ADC database"):
        cli.run(args)
    assert not empty.exists()
    monkeypatch.setenv("ADC_HOME", str(c.store.settings.home))
    with offline_tx(c.store.settings) as tx, pytest.raises(sqlite3.OperationalError):
        tx.set_meta("example", 1)
    assert cli.run(args)["total"] == 2
    args.mode = "report"
    assert cli.run(args) == []
    args.mode = "stage"
    args.allow_empty = False
    assert cli.run(args)["revision"] == 1
    args.mode = "report"
    assert cli.run(args)[0]["total"] == 2


def test_atomic_snapshots_keep_case_and_change_evidence(client, tmp_path, monkeypatch):
    c = client
    monkeypatch.setenv("ADC_HOME", str(c.store.settings.home))
    path = tmp_path / "sample.json"
    args = Namespace(cmd="shadow", mode="batch", stage=False, project=c.pid, inventory=str(path))

    def batch(*streams):
        path.write_text(json.dumps([s.model_dump() for s in streams]))
        return cli.run(args)

    s = sample(c)
    binding = {"reviewer": digest("reviewer"), "artifact": digest("artifact")}
    other = s.model_copy(
        update={
            "source": "review",
            "items": [
                s.items[0].model_copy(
                    update={"ref": digest("other"), "kind": "approval", "bindings": binding}
                )
            ],
        }
    )
    assert len(batch(s, other)) == 2
    with c.store.tx(write=False) as tx:
        assert not shadow.reports(tx, c.pid)
    args.stage = True
    batch(s, other)
    batch(other, s)
    with c.store.tx(write=False) as tx:
        assert tx.one("SELECT COUNT(*) AS n FROM shadow_history")["n"] == 3
    new = s.model_copy(update={"captured_at": s.captured_at + 10, "items": s.items[1:]})
    invalid = other.model_copy(update={"captured_at": new.captured_at, "items": []})
    with pytest.raises(HTTPException, match="empty"):
        batch(new, invalid)
    with c.store.tx(write=False) as tx:
        assert all(row["revision"] == 1 for row in shadow.reports(tx, c.pid))
    alt = other.items[0].model_copy(update={"bindings": {**binding, "reviewer": digest("replacement")}})
    result = batch(new, invalid.model_copy(update={"items": [alt]}))
    assert result[0]["delta"]["missing"] == result[1]["delta"]["changed"] == 1
    response = c.get(c.p + "/enterprise/shadow/review/" + alt.ref)
    assert response.is_success
    data = response.json()
    assert [x["data"]["bindings"]["reviewer"] for x in data["history"]] == [
        digest("replacement"),
        binding["reviewer"],
    ]
    assert len(data["related"]) == 2 and sum(x["present"] for x in data["related"]) == 1
    assert (
        c.get(c.p + "/enterprise/shadow/review/" + alt.ref + "?before=2").json()["history"]
        == data["history"][1:]
    )
    with c.store.tx(write=False) as tx:
        assert not tx.one("SELECT 1 FROM tasks")
        assert not tx.one("SELECT 1 FROM actions")
    for pair in [
        (s, s),
        (new, other),
        (other, s.model_copy(update={"issuer": digest("bad")})),
        (
            s,
            other.model_copy(
                update={"items": [alt.model_copy(update={"bindings": {"reviewer": "raw"}})]}
            ),
        ),
        (
            s,
            other.model_copy(
                update={"items": [alt.model_copy(update={"bindings": {"extra": digest("x")}})]}
            ),
        ),
    ]:
        with pytest.raises(ValueError, match="opaque"):
            batch(*pair)


def test_shadow_history_pagination_and_project_authorization(client):
    c = client
    s = sample(c)
    for index in range(30):
        model = s.items[0].model_copy(update={"bindings": {"version": digest(str(index))}})
        compare(c, s.model_copy(update={"captured_at": s.captured_at + index, "items": [model]}))
    with c.store.tx(write=False) as tx:
        one = shadow.trace(tx, c.pid, s.source, s.items[0].ref)
        assert len(one["history"]) == 25 and one["before"] == 6
        two = shadow.trace(tx, c.pid, s.source, s.items[0].ref, one["before"])
        assert len(two["history"]) == 5 and two["before"] is None
        with pytest.raises(HTTPException):
            shadow.trace(tx, "other", s.source, s.items[0].ref)


def test_source_time_is_not_refreshed_by_export(client):
    c = client
    past = now() - 1000
    first = sample(c, observed_at=past)
    compare(c, first)
    for updated in [None, past - 1, now() + 30]:
        with pytest.raises(HTTPException):
            compare(c, sample(c, age=30, observed_at=updated))
    with pytest.raises(HTTPException):
        compare(c, first.model_copy(update={"observed_at": past + 1}))
    again = compare(c, sample(c, age=20, observed_at=past + 1))
    assert again["revision"] == 1
    with c.store.tx(write=False) as tx:
        assert shadow.reports(tx, c.pid)[0]["observed_at"] == past + 1


def test_shadow_prefix_presence_and_source_namespaces(client):
    c = client
    first = sample(c)
    compare(c, first)
    compare(c, sample(c, source="another", issuer=digest("separate-exporter")))
    compare(c, sample(c, source="same"))
    compare(c, sample(c, age=5, items=[first.items[0]]))
    url = c.p + "/enterprise/shadow/office"
    query = {"present": "true", "state": "awaiting_acceptance", "prefix": digest("issue")[:9]}
    result = c.get(url, params=query).json()
    assert len(result["items"]) == 1
    assert result["items"][0]["present"] is True
    result = c.get(url, params={"present": "false", "prefix": digest("session")[:10]}).json()
    assert result["items"][0]["ref"] == digest("two")
    assert result["items"][0]["present"] is False
    for params in [{"prefix": "%"}, {"prefix": "abcdefgh"}, {"prefix": "a" * 7}, {"state": "secret"}]:
        assert c.get(url, params=params).status_code == 422
    details = c.get(url + "/" + digest("one")).json()
    assert sorted(r["source"] for r in details["related"]) == ["office", "same", "same"]


def test_case_drilldown_unique_prefix_pagination_and_namespace(client):
    c = client
    a, b = digest("case-1"), digest("case-2")
    b = a[:8] + b[8:]
    first = sample(c)
    records = [
        first.items[0].model_copy(update={"ref": digest(str(i)), "case_ref": a}) for i in range(103)
    ]
    compare(c, sample(c, items=records))
    compare(c, sample(c, source="events", items=[first.items[1].model_copy(update={"case_ref": b})]))
    url = c.p + "/enterprise/cases/"
    assert c.get(url + a[:8]).status_code == 409
    assert c.get(url + "invalid").status_code == 422
    assert c.get(url + digest("missing")).status_code == 404
    page = c.get(url + a[:18]).json()
    assert page["case_ref"] == a and len(page["items"]) == page["next"] == 100
    final = c.get(url + a, params={"offset": page["next"]}).json()
    assert final["next"] is None
    assert len({r["ref"] for r in page["items"] + final["items"]}) == 103
    compare(c, sample(c, source="another-issuer", issuer=digest("different"), items=records[:1]))
    assert c.get(url + a).status_code == 409
