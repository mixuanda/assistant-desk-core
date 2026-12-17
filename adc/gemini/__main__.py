"""Operator interface for the Gemini Team gateway. Does not import or serve the dashboard."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

import uvicorn

from .. import __version__
from .gateway import create_gateway
from .state import CONFIG, STATE, Profile, State, read_key


def run():
    parser = argparse.ArgumentParser(prog="adc-gemini")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--state", type=Path, default=STATE)
    commands = parser.add_subparsers(dest="cmd", required=True)
    init = commands.add_parser("init", help="Generate a new OAuth client and profile")
    for name in ("origin", "project", "coordinator", "executor"):
        init.add_argument("--" + name, required=True)
    init.add_argument("--client-file", type=Path, required=True)
    commands.add_parser(
        "adopt", help="Bind an existing standalone gateway database to its verified profile once"
    )
    serve = commands.add_parser("serve", help="Serve the dedicated Gemini endpoint on loopback")
    serve.add_argument("--port", type=int, default=8794)
    serve.add_argument("--core-origin", default="http://127.0.0.1:8787")
    commands.add_parser("status", help="Local consent references and grant expiration times")
    commands.add_parser("approve", help="Approve one pending request").add_argument("ref")
    commands.add_parser("revoke", help="Revoke one grant family").add_argument("ref")
    a = parser.parse_args()
    if a.cmd == "init":
        return Profile.create(a.config, a.client_file, a.origin, a.project, a.coordinator, a.executor)
    profile = Profile.load(a.config)
    if a.cmd not in ("serve", "adopt") and not a.state.exists():
        raise ValueError("No existing authorization database")
    if a.cmd in ("serve", "adopt"):
        read_key(a.config)
    storage = State(a.state, profile, adopt=a.cmd == "adopt")
    if a.cmd == "adopt":
        return {"adopted": True}
    if a.cmd == "serve":
        uvicorn.run(
            create_gateway(storage, lambda: read_key(a.config), a.core_origin),
            host="127.0.0.1",
            port=a.port,
            access_log=False,
            proxy_headers=False,
            workers=1,
            limit_concurrency=48,
            timeout_keep_alive=10,
            timeout_graceful_shutdown=15,
        )
        return
    return storage.manage(a.cmd, getattr(a, "ref", None))


def main():
    os.umask(0o077)
    try:
        result = run()
        if result is not None:
            print(json.dumps(result, indent=2))
    except (ValueError, OSError) as e:
        sys.exit(str(e))
    except (sqlite3.Error, KeyError, TypeError):
        sys.exit("Check the Gemini profile and authorization database")


if __name__ == "__main__":
    main()
