"""Common agent lifecycle for already-paired, outbound-only workers."""

import asyncio
import contextlib
import json
import logging
import os
import platform
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

import httpx
from fastapi import HTTPException

from .. import __version__
from ..adapters.catalog import MANAGED
from ..config import private_write, valid_origin
from ..db import Store
from ..events import emit
from ..execution import claim, pulse, report
from ..identity import NODE_GRANTS, Actor
from ..models import Progress
from ..security import json_text, now, uid
from .local_model import LocalModel
from .runners import COMMANDS, LOGIN_COMMANDS, RunError, analyze, cli, enabled, login_status

log = logging.getLogger("adc.worker")


def resources(directory):
    info = {
        "platform": platform.system(),
        "architecture": platform.machine(),
        "version": __version__,
        "cpu_count": os.cpu_count(),
        "free_disk_bytes": shutil.disk_usage(directory).free,
    }
    with contextlib.suppress(OSError, ValueError, AttributeError):
        info["memory_bytes"] = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    return info


def access_headers():
    key = os.getenv("CF_ACCESS_CLIENT_ID")
    secret = os.getenv("CF_ACCESS_CLIENT_SECRET")
    if key and secret:
        return {"CF-Access-Client-Id": key, "CF-Access-Client-Secret": secret}
    return {}


def enroll(origin, code, path):
    if path.exists():
        raise ValueError("Choose a new node credential path")
    origin = valid_origin(origin)
    response = httpx.post(
        origin + "/api/v1/enroll",
        json={"code": code, "protocol": 1},
        headers=access_headers(),
        timeout=15,
    )
    if response.status_code != 200:
        raise ValueError(f"Pairing failed (HTTP {response.status_code}). Request a new code.")
    record = response.json()
    private_write(path, json_text({**record, "origin": origin}).encode())
    return record["subject"]


class Remote:
    def __init__(
        self,
        path: Path,
        directory: Path,
        adapters,
        model: LocalModel | None = None,
        *,
        check_login=False,
    ):
        if path == Path("-"):
            # systemd can open a root-only file before dropping privileges.
            if sys.stdin.isatty():
                raise ValueError(
                    "Supply a worker credential file through a closed pipe or service manager"
                )
            with sys.stdin.buffer as channel:
                raw = channel.read(16385)
        else:
            if path.stat().st_mode & 0o077:
                raise ValueError("Worker credentials must be private (0600)")
            with path.open("rb") as channel:
                raw = channel.read(16385)
        if len(raw) > 16384:
            raise ValueError("Worker credentials are too large")
        data = json.loads(raw)
        self.directory = directory.resolve(strict=True)
        self.adapters = enabled(adapters)
        self.login = {a: False for a in self.adapters if a in COMMANDS and check_login}
        if check_login and (not self.login or self.login.keys() - LOGIN_COMMANDS.keys()):
            raise RunError("Login status commands are available for codex, claude-code and agy.")
        self.checked_at = 0
        self.model = model
        if ("local-model" in self.adapters) != bool(self.model):
            raise RunError("Pin a model when enabling local-model.")
        if not self.directory.is_dir():
            raise ValueError("Select an existing work directory")
        self.client = httpx.AsyncClient(
            base_url=f"{valid_origin(data['origin'])}/api/v1/projects/{data['project_id']}/",
            headers={**access_headers(), "Authorization": "Bearer " + data["token"]},
            timeout=12,
        )

    async def send(self, path, body):
        for attempt in range(3):
            try:
                response = await self.client.post(path, json=body)
                response.raise_for_status()
                return response.json()
            except httpx.TransportError:
                if attempt == 2:
                    raise
                await asyncio.sleep(1 + attempt)

    async def heartbeat(self, running):
        details = resources(self.directory)
        available = list(self.adapters)
        if self.login:
            # Avoid delaying lease renewal while any turn is running.
            if not running and now() >= self.checked_at + 300:
                statuses = await asyncio.gather(*(login_status(a, self.directory) for a in self.login))
                self.login = dict(zip(self.login, statuses, strict=True))
                self.checked_at = now()
            available = [a for a in available if self.login.get(a, True)]
            details.update(cli_login=self.login, cli_checked_at=self.checked_at)
        if self.model:
            details["local_model"] = self.model.model
            if not await self.model.available():
                available.remove("local-model")
        return await self.send(
            "heartbeat",
            {"running": running, "resources": details, "adapters": available},
        )

    async def next(self):
        return (await self.send("claim", {}))["job"]

    async def progress(self, key, body):
        return await self.send(f"runs/{key}/events", body.model_dump(exclude_none=True))

    async def execute(self, job, progress):
        if job["adapter"] not in self.adapters or not self.login.get(job["adapter"], True):
            raise RunError("This adapter is not enabled by the node operator.")
        if job["adapter"] == "text":
            return await analyze(job, progress)
        if job["adapter"] == "local-model" and self.model:
            return await self.model.execute(job, progress)
        return await cli(job, progress, self.directory)


class Managed:
    def __init__(self, store: Store, worker):
        self.store = store
        self.actor = Actor(worker["id"], "worker", worker["project_id"], frozenset(NODE_GRANTS))
        self.lease = store.settings.lease_seconds

    async def heartbeat(self, running):
        with self.store.tx() as tx:
            worker = tx.get("workers", self.actor.project, self.actor.id)
            if not worker["enabled"]:
                raise RunError("Worker disabled")
            at = now()
            if not worker["heartbeat"] or worker["heartbeat"] <= at - self.lease:
                emit(tx, self.actor.project, self.actor.id, "worker.online", adapters=MANAGED)
            tx.edit(
                "workers",
                self.actor.id,
                heartbeat=at,
                resources=resources(self.store.settings.home),
                adapters=MANAGED,
            )
            return {**pulse(tx, self.actor, running, self.lease), "capacity": worker["capacity"]}

    async def next(self):
        with self.store.tx() as tx:
            return claim(tx, self.actor, self.lease)

    async def progress(self, key, body):
        with self.store.tx() as tx:
            return report(tx, self.actor, key, body, self.lease)

    async def execute(self, job, progress):
        if job["adapter"] == "text":
            return await analyze(job, progress)
        if job["adapter"] == "model-api":
            from ..adapters.inference import infer

            return await infer(self.store, job, progress)
        raise RunError("Unknown managed adapter.")


async def run_one(node, job):
    run = job["run"]

    async def progress(kind, **fields):
        return await node.progress(run["id"], Progress(kind=kind, event_id=uid("msg"), **fields))

    try:
        await progress("accept")
        await progress("start")
        async with asyncio.timeout(max(1, run["deadline"] - now())):
            result = await node.execute(job, progress)
        await progress("complete", **{k: v for k, v in asdict(result).items() if v is not None})
    except asyncio.CancelledError:
        with contextlib.suppress(Exception):
            await progress("cancel", message="Executor stopped locally. Verify any remote side effects.")
        raise
    except (httpx.HTTPStatusError, HTTPException) as exc:
        if (isinstance(exc, HTTPException) and exc.status_code == 409) or (
            isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 409
        ):
            with contextlib.suppress(Exception):
                await progress("cancel", message="Execution ended after a stop request.")
        log.warning("Execution update declined for %s", run["id"])
    except Exception as exc:
        diagnostic = str(exc) if isinstance(exc, RunError) else f"Executor error ({type(exc).__name__})"
        log.warning("Run %s ended with %s", run["id"], type(exc).__name__)
        with contextlib.suppress(Exception):
            await progress("fail", message=diagnostic)


async def poll(node, interval=1.0):
    running = {}
    renew = 0
    capacity = 1
    expiry = 0
    loop = asyncio.get_running_loop()

    def expire_local_leases():
        # Stop work even if the next network request is still blocked.
        for job in running.values():
            job.cancel()

    cutoff = None
    try:
        while True:
            try:
                for key, job in list(running.items()):
                    if job.done():
                        del running[key]
                        if not job.cancelled():
                            job.result()
                if now() >= renew:
                    started = loop.time()
                    state = await node.heartbeat(list(running))
                    capacity = state["capacity"]
                    for key in state["stop"]:
                        if key in running:
                            running[key].cancel()
                    renew = now() + min(5, max(1, state["lease_seconds"] // 3))
                    expiry = started + state["lease_seconds"]
                    if cutoff:
                        cutoff.cancel()
                    cutoff = loop.call_at(expiry, expire_local_leases)
                if len(running) < capacity:
                    job = await node.next()
                    if job:
                        if loop.time() >= expiry:
                            renew = 0
                            continue
                        running[job["run"]["id"]] = asyncio.create_task(run_one(node, job))
                        continue
                await asyncio.sleep(interval)
            except (httpx.HTTPError, HTTPException, RunError, ValueError) as exc:
                if (
                    isinstance(exc, RunError)
                    or isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code in {401, 403}
                ):
                    raise RunError(
                        "Node disabled or credential rejected. Check enrollment and access policy."
                    ) from None
                if loop.time() >= expiry:
                    expire_local_leases()
                log.warning("Polling problem (%s). Retrying.", type(exc).__name__)
                await asyncio.sleep(2)
    finally:
        if cutoff:
            cutoff.cancel()
        expire_local_leases()
        await asyncio.gather(*running.values(), return_exceptions=True)
        if isinstance(node, Remote):
            await node.client.aclose()


async def supervise(store):
    nodes = {}
    try:
        while True:
            with store.tx(write=False) as tx:
                records = tx.all("SELECT * FROM workers WHERE kind='managed' AND enabled=1")
            enabled_ids = {w["id"] for w in records}
            for key, task in list(nodes.items()):
                if task.done() or key not in enabled_ids:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    del nodes[key]
            for worker in records:
                if worker["id"] not in nodes:
                    nodes[worker["id"]] = asyncio.create_task(poll(Managed(store, worker), 0.65))
            await asyncio.sleep(1)
    finally:
        for task in nodes.values():
            task.cancel()
        await asyncio.gather(*nodes.values(), return_exceptions=True)
