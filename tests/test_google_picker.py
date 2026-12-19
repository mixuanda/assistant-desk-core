"""Only the two fixed browser assets may leave the optional loopback companion."""

import runpy
from pathlib import Path
from threading import Thread

import httpx


def test_picker_origin_privacy_and_allowlist():
    picker = runpy.run_path(str(Path(__file__).parents[1] / "examples/google_picker/serve.py"))
    host = picker["HOST"]
    assert host == "127.0.0.1"
    with picker["ThreadingHTTPServer"]((host, 0), picker["Companion"]) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            with httpx.Client(base_url=f"http://{host}:{server.server_port}", trust_env=False) as c:
                home = c.get("/")
                assert home.status_code == 200 and home.headers["Cache-Control"] == "no-store"
                assert home.headers["X-Frame-Options"] == "DENY"
                assert "frame-ancestors 'none'" in home.headers["Content-Security-Policy"]
                assert "form-action 'none'" in home.headers["Content-Security-Policy"]
                assert "unsafe-eval" not in home.headers["Content-Security-Policy"]
                script = c.get("/picker.js")
                assert script.status_code == 200
                assert "include_granted_scopes: false" in script.text and "drive.file" in script.text
                for key in (
                    "localStorage",
                    "sessionStorage",
                    "client_secret",
                    "refresh_token",
                    "/api/v1/",
                    "innerHTML",
                    "postMessage",
                ):
                    assert key not in script.text
                for path in ("/serve.py", "/index.html", "/picker.js?x=y", "/api/v1", "/%2e%2e/adc"):
                    assert c.get(path).status_code == 404
                for headers in [
                    {"Host": "remote.example.org"},
                    {"Sec-Fetch-Site": "cross-site"},
                    {"Sec-Fetch-Site": "same-site"},
                    {"Cookie": "adc_session=synthetic"},
                ]:
                    assert c.get("/", headers=headers).status_code == 403
                assert c.post("/", json={}).status_code == 501
        finally:
            server.shutdown()
            thread.join(5)
        assert not thread.is_alive()
