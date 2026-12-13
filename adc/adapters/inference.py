"""Optional model APIs. Kept distinct from CLI sign-in and subscription clients."""

from urllib.parse import quote

from ..security import digest
from ..workers.runners import Result, RunError, conversation, finish_conversation
from .base import Adapter, AdapterError


class ModelAPI(Adapter):
    auth = ("api_key",)
    requirements = {"api_key": ("api_key",)}
    note = "Billed API access. A model list check is not proof of inference."
    models_path = "/models"

    def headers(self):
        return {"Authorization": "Bearer " + self.secrets["api_key"]}

    async def probe(self):
        response = await self.api("GET", self.models_path)
        if not isinstance(response.get("data", response.get("models")), list):
            raise AdapterError("Expected an authorized model list")
        return "key:" + digest(self.secrets["api_key"])[:12]


class OpenAI(ModelAPI):
    name = "OpenAI Responses API"
    api_base = "https://api.openai.com/v1"

    async def run(self, model, history):
        data = await self.api(
            "POST", "/responses", json={"model": model, "input": history, "store": False}
        )
        text = "\n".join(
            c["text"]
            for out in data["output"]
            if out["type"] == "message"
            for c in out["content"]
            if c["type"] == "output_text"
        )
        if data.get("status") != "completed":
            raise AdapterError("Provider did not report a completed response")
        return text, data.get("id"), data.get("usage") or {}


class Anthropic(ModelAPI):
    name = "Anthropic Messages API"
    api_base = "https://api.anthropic.com/v1"

    def headers(self):
        return {"x-api-key": self.secrets["api_key"], "anthropic-version": "2023-06-01"}

    async def run(self, model, history):
        data = await self.api(
            "POST", "/messages", json={"model": model, "messages": history, "max_tokens": 4096}
        )
        if data.get("stop_reason") not in {"end_turn", "stop_sequence"}:
            raise AdapterError("Model stopped before completing its answer")
        return (
            "\n".join(item["text"] for item in data["content"] if item["type"] == "text"),
            data["id"],
            data["usage"],
        )


class Gemini(ModelAPI):
    name = "Gemini API"
    api_base = "https://generativelanguage.googleapis.com/v1beta"

    def headers(self):
        return {"x-goog-api-key": self.secrets["api_key"]}

    async def run(self, model, history):
        contents = [
            {"role": "model" if h["role"] == "assistant" else "user", "parts": [{"text": h["content"]}]}
            for h in history
        ]
        data = await self.api(
            "POST",
            "/models/" + quote(model.removeprefix("models/"), safe="") + ":generateContent",
            json={"contents": contents},
        )
        candidate = data["candidates"][0]
        if candidate.get("finishReason") != "STOP":
            raise AdapterError("Incomplete Gemini response")
        text = "\n".join(
            item.get("text", "") for item in candidate["content"]["parts"] if not item.get("thought")
        )
        stats = data.get("usageMetadata") or {}
        return (
            text,
            data.get("responseId"),
            {
                "input_tokens": stats.get("promptTokenCount"),
                "output_tokens": stats.get("candidatesTokenCount"),
            },
        )


async def infer(store, job, progress):
    from ..integrations import connected, failure

    task = job["task"]
    with store.tx(write=False) as tx:
        agent = tx.get("agents", task["project_id"], task["agent_id"])
    adapter = None
    try:
        adapter = await connected(store, task["project_id"], agent["connection_id"])
        if (
            adapter.record["boundary"] != agent["boundary"]
            or adapter.record["provider"] != agent["provider"]
        ):
            raise RunError("Model connection identity mismatch")
        history = conversation(job)
        text, ref, stats = await adapter.run(task["model"], history)
        if not text.strip():
            raise RunError("The provider returned no text")
    except AdapterError as exc:
        if exc.auth and adapter:
            failure(store, adapter.record, str(exc), "expired", agent["id"])
        raise RunError(str(exc)) from None
    usage = {k: stats[k] for k in ("input_tokens", "output_tokens") if stats.get(k) is not None}
    await progress("log", message="Model response received from " + adapter.name)
    return Result(
        text[:65536],
        checkpoint=finish_conversation(history, text),
        evidence=[str(ref)] if ref else ["sha256:" + digest(text)],
        usage=usage or None,
    )
