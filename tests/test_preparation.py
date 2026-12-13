"""A host may enroll workers without assuming an administrator's browser identity."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from adc.config import Settings
from adc.main import create_app

EXAMPLE = Path(__file__).parents[1] / "examples/first-workers.json"


def cli(home, *args, ok=True):
    result = subprocess.run(
        [sys.executable, "-m", "adc.cli", *map(str, args)],
        capture_output=True,
        text=True,
        env={**{k: v for k, v in os.environ.items() if not k.startswith("ADC_")}, "ADC_HOME": str(home)},
        timeout=30,
    )
    if ok:
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    assert result.returncode != 0
    return result.stderr


def test_enroll_real_api_before_claiming_new_project(tmp_path):
    home = tmp_path / "home"
    out = tmp_path / "inventory.json"
    args = ["prepare", EXAMPLE, "--output", out]
    result = cli(home, *args)
    assert "code" not in result
    assert out.stat().st_mode & 0o077 == 0
    prepared = json.loads(out.read_text())
    worker = prepared["workers"]["Codex CLI worker"]
    assert len(prepared["agents"]) == len(prepared["workers"]) == 4
    assert "empty installation" in cli(home, *args, ok=False)
    settings = Settings(home, run_background=False)
    app = create_app(settings)
    with TestClient(app, base_url=settings.origin, headers={"X-ADC-Client": "setup test"}) as c:
        assert c.get("/api/v1/setup").json() == {
            "initialized": False,
            "prepared": {"workers": 4, "agents": 4},
        }
        assert c.get("/api/v1/me").status_code == 401
        auth = c.post("/api/v1/enroll", json={"code": worker["code"]}).json()
        assert auth["subject"] == worker["id"]
        assert c.post("/api/v1/enroll", json={"code": worker["code"]}).status_code == 401
        assert "initial owner setup" in cli(
            home,
            "token",
            auth["project_id"],
            "--subject",
            prepared["agents"]["Codex CLI"],
            "--scopes",
            "inbox",
            "--output",
            tmp_path / "invalid",
            ok=False,
        )
        p = "/api/v1/projects/" + auth["project_id"]
        headers = {"Authorization": "Bearer " + auth["token"]}
        assert c.get(p + "/agents", headers=headers).status_code == 403
        assert c.post(p + "/claim", headers=headers, json={}).status_code == 409
        receipt = c.post(
            p + "/heartbeat",
            headers=headers,
            json={
                "resources": {"platform": "Linux", "architecture": "test", "version": "sample"},
                "adapters": ["codex"],
            },
        )
        assert (
            receipt.is_success and c.post(p + "/claim", headers=headers, json={}).json()["job"] is None
        )
        body = {
            "name": "Root admin",
            "project": "My first project",
            "password": "Disposable test passphrase",
        }
        assert c.post("/api/v1/setup", json={**body, "code": "invalid sample code"}).status_code == 403
        code = (home / "setup-code").read_text()
        response = c.post("/api/v1/setup", json={**body, "code": code})
        assert response.status_code == 201 and response.json()["project_id"] == auth["project_id"]
        assert not (home / "setup-code").exists()
        assert c.get("/api/v1/setup").json() == {"initialized": True}
        assert c.post("/api/v1/setup", json={**body, "code": code}).status_code == 409
        project = c.get("/api/v1/me").json()["projects"][0]
        assert project["name"] == body["project"] and project["role"] == "owner"
        assert not project["automation"] and project["policy"]["approve_cli"]
        agents = c.get(p + "/agents").json()
        assert len(agents) == 4 and all("tools" not in a["permissions"] for a in agents)
        task = c.post(
            p + "/tasks",
            json={
                "agent_id": prepared["agents"]["Codex CLI"],
                "title": "Test",
                "prompt": "Hold for review",
            },
        ).json()
        assert task["status"] == "awaiting_approval"
    with app.state.store.tx(write=False) as tx:
        assert tx.meta("setup_project") is None
        assert tx.one("SELECT count(*) as n FROM members")["n"] == 1
    assert "empty installation" in cli(home, *args, ok=False)


@pytest.mark.parametrize("change", ["policy", "connections", "tools", "external", "existing-output"])
def test_reject_unsafe_preparation_rolls_back(tmp_path, change):
    home = tmp_path / "home"
    data = json.loads(EXAMPLE.read_text())
    out = tmp_path / "out"
    if change == "policy":
        data["policy"] = {"automation": True, "approve_cli": False}
    elif change == "connections":
        data["connections"] = []
    elif change == "tools":
        data["agents"][1]["permissions"].append("tools")
    elif change == "external":
        data["agents"][1]["adapter"] = "external"
    else:
        out.write_text("other file")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(data))
    cli(home, "prepare", manifest, "--output", out, ok=False)
    assert cli(home, "projects") == []
    assert cli(home, "doctor")["initialized"] is False
    if change == "existing-output":
        assert out.read_text() == "other file"
    else:
        assert not out.exists()


@pytest.mark.parametrize(
    ("example", "names"),
    [
        ("coordinators.json", ["Dot", "Duet"]),
        ("personal-clients.json", ["ChatGPT chat", "Claude Cowork"]),
    ],
)
def test_add_coordinators_only_after_claim_with_no_tokens_or_other_changes(
    client, tmp_path, example, names
):
    c = client
    home = c.store.settings.home
    manifest = EXAMPLE.with_name(example)
    out = tmp_path / "register.json"
    assert "Prepare only workers" in cli(
        tmp_path / "blank", "prepare", manifest, "--output", out, ok=False
    )
    assert not out.exists()
    initial = c.get("/api/v1/me").json()["projects"]
    credentials = c.get(c.p + "/credentials").json()
    result = cli(home, "configure", c.pid, manifest, "--output", out)
    assert result["created"] == {"agents": names, "workers": [], "connections": []}
    mapping = json.loads(out.read_text())
    assert out.stat().st_mode & 0o077 == 0
    assert len(set(mapping["agents"].values())) == 2
    agents = c.get(c.p + "/agents").json()
    assert len(agents) == 2
    for agent in agents:
        assert agent["id"] == mapping["agents"][agent["name"]]
        assert agent["role"] == "coordinator" and agent["adapter"] == "external"
        assert agent["permissions"] == ["read", "dispatch", "inbox"]
        assert agent["client_access"]["state"] == "registered"
    duplicate = tmp_path / "duplicate.json"
    cli(home, "configure", c.pid, manifest, "--output", duplicate, ok=False)
    assert not duplicate.exists() and c.get(c.p + "/agents").json() == agents
    assert c.get(c.p + "/credentials").json() == credentials
    assert c.get("/api/v1/me").json()["projects"] == initial
