"""A slow action on another connection must not consume the initial receipt window."""

import asyncio
import threading
import time

import pytest
from conftest import post
from fastapi.testclient import TestClient
from test_scoped_receipts import inbox as inbox

from adc.adapters.collaboration import Linear
from adc.config import Settings
from adc.main import create_app
from adc.security import token


@pytest.fixture
def client(tmp_path):
    cfg = Settings(tmp_path, run_background=True, local_worker=False)
    app = create_app(cfg)
    with TestClient(app, base_url=cfg.origin, headers={"X-ADC-Client": "tests"}) as api:
        api.store = app.state.store
        r = api.post(
            "/api/v1/setup",
            json={
                "code": api.store.setup_code(),
                "name": "owner",
                "password": "local sample passphrase",
                "project": "Synthetic example",
            },
        )
        r.raise_for_status()
        api.pid = r.json()["project_id"]
        api.p = "/api/v1/projects/" + api.pid
        yield api


def until(predicate, seconds=4):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.03)
    return False


def slow_read(f, key):
    response = f.c.post(
        f.c.p + "/connections/" + key + "/actions",
        json={"operation": "issue.read", "params": {"issue": "delayed"}},
        headers={"Idempotency-Key": "one-stalled-read"},
    )
    response.raise_for_status()
    return response.json()


@pytest.mark.parametrize("scenario", ["different", "same", "denied"])
def test_background_receipt_under_load(inbox, monkeypatch, scenario):
    f = inbox
    started = threading.Event()
    release = threading.Event()
    perform = Linear.perform

    async def delay(self, op, params):
        if op == "issue.read":
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            return {"id": "delayed"}
        return await perform(self, op, params)

    monkeypatch.setattr(Linear, "perform", delay)
    if scenario == "same":
        other = f.key
    else:
        other = post(
            f.c,
            "/connections",
            dict(
                name="Slow source",
                provider="linear",
                auth="oauth",
                boundary="organization",
                config={"team": "OTHER", "operations": ["issue.read"]},
                secrets=dict(client_id="slow", client_secret=token(), signing_secret=token()),
            ),
        )["id"]
        post(f.c, "/connections/" + other + "/test")
    if scenario != "denied":
        assert f.consent().is_success
    f.clock.ms += 2000
    try:
        slow_read(f, other)
        assert started.wait(4)
        event = f.build()
        item = f.get(f.send(event))
        assert f.send(event)["duplicate"]
        if scenario == "different":
            assert until(lambda: f.get(item)["first_action_status"] == "succeeded"), (
                "Blocked behind an unrelated provider request"
            )
            assert len(f.calls) == 1
            assert f.calls[0]["agentSessionId"] == "session"
        else:
            time.sleep(1.15)
            assert not f.calls
            expected = "receipt_ready" if scenario == "same" else "awaiting_approval"
            assert f.get(item)["first_action_status"] == expected
        with f.c.store.tx(write=False) as tx:
            assert not tx.one("SELECT 1 FROM runs")
            assert tx.one("SELECT status FROM tasks")["status"] == "awaiting_approval"
            assert tx.one("SELECT count(*) AS n FROM actions WHERE status='sending'")["n"] == 1
    finally:
        f.clock.ms += 11000
        release.set()
    if scenario == "same":
        assert until(lambda: f.get(item)["first_action_status"] == "cancelled")
    else:
        assert until(lambda: not sending(f.c))
    assert len(f.calls) == int(scenario == "different")
    assert f.c.get("/readyz").status_code == 200


def sending(c):
    with c.store.tx(write=False) as tx:
        return tx.one("SELECT 1 FROM actions WHERE status='sending'")
