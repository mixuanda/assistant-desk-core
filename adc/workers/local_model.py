"""Paired worker adapter for an operator-controlled loopback model server."""

import asyncio
import json
import logging
import re
from pathlib import Path
from time import monotonic

import httpx

from ..security import digest, redact
from .runners import Result, RunError, conversation, finish_conversation

log = logging.getLogger("adc.local_model")


class LocalModel:
    def __init__(self, model: str, port: int, key_file: Path | None = None):
        if (
            not model
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:/_-]{0,95}", model)
            or redact(model) != model
        ):
            raise RunError("Set --local-model to one non-secret, exact model ID (up to 96 characters).")
        if not 1 <= port <= 65535:
            raise RunError("Use a valid loopback TCP port.")
        self.model = model
        self.origin = f"http://127.0.0.1:{port}/v1/"
        self.headers = {}
        if key_file:
            if not key_file.is_file() or key_file.stat().st_mode & 0o077:
                raise RunError("Use a private local model credential file (0600).")
            value = key_file.read_text().strip()
            if not value or not value.isascii() or not value.isprintable():
                raise RunError("Invalid model server credential.")
            self.headers["Authorization"] = "Bearer " + value
        self.check_at = 0.0
        self.ready = False

    async def request(self, method, path, **kwargs):
        try:
            # The address and credentials can only be selected at node startup.
            async with httpx.AsyncClient(
                base_url=self.origin,
                headers=self.headers,
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(15, read=None, connect=3),
            ) as client:
                async with client.stream(method, path, **kwargs) as response:
                    if not response.is_success:
                        raise RunError(f"Local model server returned HTTP {response.status_code}.")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 2 * 1024 * 1024:
                            raise RunError("Local model response exceeds 2 MiB.")
                    data = json.loads(body)
                    if not isinstance(data, dict):
                        raise RunError("Expected a model server JSON object.")
                    return data
        except (httpx.HTTPError, ValueError):
            raise RunError("Check the local model service, credentials and response format.") from None

    async def available(self):
        if monotonic() >= self.check_at:
            try:
                async with asyncio.timeout(3):
                    data = await self.request("GET", "models")
                self.ready = any(
                    isinstance(m, dict) and m.get("id") == self.model for m in data.get("data") or []
                )
            except (RunError, TimeoutError, TypeError):
                self.ready = False
            if not self.ready:
                log.warning("Local model unavailable. Check the service and allowed model ID.")
            self.check_at = monotonic() + (30 if self.ready else 10)
        return self.ready

    async def execute(self, job, progress):
        if job["task"]["model"] != self.model or not await self.available():
            raise RunError("This model is not available on the assigned worker.")
        history = conversation(job)
        await progress("log", message="Submitting a text-only turn to the pinned local model.")
        data = await self.request(
            "POST",
            "chat/completions",
            json={"model": self.model, "messages": history, "stream": False, "n": 1},
        )
        choices = data.get("choices")
        if data.get("model") != self.model or not isinstance(choices, list) or len(choices) != 1:
            raise RunError("Unexpected local response model or choice count.")
        choice = choices[0]
        if not isinstance(choice, dict) or choice.get("finish_reason") != "stop":
            raise RunError("Local model did not finish a complete text turn.")
        message = choice.get("message")
        if (
            not isinstance(message, dict)
            or message.get("role") != "assistant"
            or message.get("tool_calls")
        ):
            raise RunError("Expected a text-only assistant response.")
        text = message.get("content")
        if not isinstance(text, str) or not text.strip() or len(text) > 65536:
            raise RunError("The server returned empty or oversized text.")
        stats = data.get("usage") or {}
        usage = {
            key: stats[source]
            for source, key in (
                ("prompt_tokens", "input_tokens"),
                ("completion_tokens", "output_tokens"),
            )
            if isinstance(stats, dict)
            and type(stats.get(source)) is int
            and 0 <= stats[source] <= 10**12
        }
        evidence = ["model:" + self.model, "sha256:" + digest(text)]
        if isinstance(data.get("id"), str) and 0 < len(data["id"].strip()) <= 512:
            evidence.append("response:" + data["id"])
        return Result(
            text, checkpoint=finish_conversation(history, text), usage=usage or None, evidence=evidence
        )
