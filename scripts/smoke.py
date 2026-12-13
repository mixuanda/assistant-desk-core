"""Exercise an installed wheel without touching an existing ADC instance."""

import argparse
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

import httpx


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def wait_for(fetch, description):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        try:
            result = fetch()
            if result:
                return result
        except httpx.ConnectError:
            pass
        time.sleep(0.15)
    raise TimeoutError(description)


def exercise(user, home, analyst):
    check("/assets/" in user.get("/").raise_for_status().text, "Dashboard unavailable")
    status = user.get("/api/v1/setup").raise_for_status().json()
    check(status["prepared"] == {"workers": 4, "agents": 4}, "Unexpected preparation")
    data = {
        "code": (home / "setup-code").read_text().strip(),
        "name": "Operator",
        "password": secrets.token_urlsafe(32),
        "project": "Release checks",
    }
    pid = user.post("/api/v1/setup", json=data).raise_for_status().json()["project_id"]
    base = "/api/v1/projects/" + pid
    check(
        not (home / "setup-code").exists() and user.post("/api/v1/setup", json=data).is_error,
        "Code reuse",
    )

    def submit(path, **body):
        return user.post(base + path, json=body).raise_for_status().json()

    def completed(task):
        result = user.get(base + "/tasks/" + task["id"]).raise_for_status().json()
        if result["status"] == "succeeded":
            check(
                result["result"]["agent_id"] == analyst and result["evidence"], "Missing task evidence"
            )
            return result

    request = {"title": "Count words", "agent_id": analyst, "prompt": "blue blue sky"}
    task = submit("/tasks", approval="founder", **request)
    check(task["status"] == "awaiting_approval", "Missing approval gate")
    gate = user.get(base + "/approvals?pending=true").raise_for_status().json()[0]
    submit("/approvals/" + gate["id"], approve=True, note="Local analysis of synthetic text")
    first = wait_for(lambda: completed(task), "First task")
    check("3 words" in first["result"]["text"], "Word count mismatch")
    follow = submit("/tasks", **{**request, "session_id": first["session_id"], "prompt": "again"})
    second = wait_for(lambda: completed(follow), "Continuation")
    text = second["result"]["text"]
    check("turn 2" in text and "4 words across" in text, "Session mismatch")
    snapshot = user.post("/api/v1/maintenance/backup", json={}).raise_for_status().json()
    report = user.post("/api/v1/maintenance/verify-backup").raise_for_status().json()
    check(report["fenced"] and report["sha256"] == snapshot["sha256"], "Verification mismatch")
    check(report["counts"]["tasks"] == 2 and report["counts"]["sessions"] == 1, "Lost task history")
    return snapshot


def encrypted_export(work, run, checksum):
    identity = work / "temporary-identity"
    recipient = work / "recipient"
    encrypted = work / "backup.age"
    decrypted = work / "recovered.sqlite3"
    subprocess.run(["age-keygen", "-o", identity], check=True, stderr=subprocess.DEVNULL, timeout=20)
    with recipient.open("xb") as f:
        subprocess.run(["age-keygen", "-y", identity], stdout=f, check=True, timeout=20)
    result = run(
        "export-backup", "--recipient-file", recipient, "--sha256", checksum, "--output", encrypted
    )
    check(hashlib.sha256(encrypted.read_bytes()).hexdigest() == result["encrypted_sha256"], "Bad export")
    with decrypted.open("xb") as f:
        os.chmod(decrypted, 0o600)
        subprocess.run(["age", "-d", "-i", identity, encrypted], stdout=f, check=True, timeout=20)
    check(hashlib.sha256(decrypted.read_bytes()).hexdigest() == checksum, "Wrong decrypted snapshot")
    return decrypted


def smoke(work, *, age=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    origin = "http://127.0.0.1:" + port
    home = work / "home"
    exe = Path(sys.executable).parent / "adc"
    manifest = Path(__file__).resolve().parents[1] / "examples/first-workers.json"
    prepared = work / "registry.json"
    env = {"PATH": os.environ["PATH"], "HOME": str(work), "ADC_HOME": str(home), "ADC_ORIGIN": origin}

    def run(*args, state=home):
        return json.loads(
            subprocess.check_output(
                [exe, *args], cwd=work, env={**env, "ADC_HOME": str(state)}, timeout=25
            )
        )

    run("prepare", manifest, "--output", prepared)
    agent = json.loads(prepared.read_text())["agents"]["Text analyst"]
    result = run("doctor")
    check(result["dashboard"] and not result["initialized"], "Unexpected installation")
    check(result["version"] == version("assistant-desk-core"), "Incorrect binary version")
    server = subprocess.Popen([exe, "serve", "--port", port], cwd=work, env=env)
    try:
        with httpx.Client(base_url=origin, headers={"X-ADC-Client": "release"}, trust_env=False) as user:

            def ready():
                check(server.poll() is None, "Server failed to start")
                return user.get("/readyz").is_success

            wait_for(ready, "Readiness endpoint")
            backup = exercise(user, home, agent)
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
            raise
    copy = home / "backups" / backup["file"]
    check(hashlib.sha256(copy.read_bytes()).hexdigest() == backup["sha256"], "Snapshot checksum failure")
    check(run("status")["backup"]["state"] == "verified", "Missing recovery receipt")
    if age:
        copy = encrypted_export(work, run, backup["sha256"])
        print("Encrypted snapshot export, decryption and digest verification passed.")
    restored = work / "restored"
    params = [copy, "--key", home / "master.key", "--sha256", backup["sha256"]]
    proof = run("verify-backup", *params, state=work / "unused")
    check(proof["fenced"] and not (work / "unused").exists(), "External verification isolation failed")
    run("restore", *params, "--to", restored)
    report = run("doctor", state=restored)
    check(report["initialized"] and report["fenced"] and report["database"] == "ok", "Restore failed")
    print(
        "ADC", result["version"], "passed setup, approval, execution, continuation and fenced restore."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--age", action="store_true", help="Include optional age export and recovery")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        smoke(Path(temp), age=args.age)
