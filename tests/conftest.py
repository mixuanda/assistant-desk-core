import pytest
from fastapi.testclient import TestClient

from adc.config import Settings
from adc.main import create_app


@pytest.fixture
def client(tmp_path):
    cfg = Settings(
        tmp_path,
        run_background=False,
        webhook_hosts=("events.example.org",),
        oauth_redirects=("https://client.example.org/callback",),
    )
    app = create_app(cfg)
    with TestClient(app, base_url=cfg.origin, headers={"X-ADC-Client": "tests"}) as api:
        setup = api.post(
            "/api/v1/setup",
            json={
                "code": app.state.store.setup_code(),
                "name": "owner",
                "password": "sample local passphrase",
                "project": "Sandbox",
            },
        )
        assert setup.status_code == 201, setup.text
        api.pid = setup.json()["project_id"]
        api.p = "/api/v1/projects/" + api.pid
        api.store = app.state.store
        yield api


def post(client, path, body=None, token=None, **extra):
    headers = {"Authorization": "Bearer " + token} if token else {}
    response = client.post(client.p + path, json=body or {}, headers={**headers, **extra})
    assert response.is_success, response.text
    return response.json()


def external(client, name="Editor", permissions=None, boundary="personal"):
    permissions = permissions or ["execute", "inbox", "read"]
    agent = post(
        client,
        "/agents",
        {
            "name": name,
            "provider": "custom",
            "adapter": "external",
            "account": "example",
            "boundary": boundary,
            "permissions": permissions,
            "capabilities": ["edit"],
        },
    )
    key = post(
        client, "/credentials", {"label": "test", "agent_id": agent["id"], "permissions": permissions}
    )
    return agent["id"], key["token"]
