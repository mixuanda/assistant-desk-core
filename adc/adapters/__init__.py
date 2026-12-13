"""The built-in communication adapter registry."""

import json

from ..security import digest
from .base import Adapter, AdapterError, Incoming
from .collaboration import Linear, Slack, fresh, verify_mac
from .github import GitHub
from .inference import Anthropic, Gemini, OpenAI
from .office import Google, Microsoft


class Webhook(Adapter):
    name = "Signed inbound webhook"
    auth = ("hmac",)
    requirements = {"hmac": ("signing_secret",)}
    inbound = True
    status = "bundled"
    note = "Configuration check only. Send a signed probe to demonstrate delivery."

    def validate(self):
        super().validate()
        if len(self.secrets["signing_secret"]) < 32:
            raise AdapterError("Use a unique secret of at least 32 characters")

    async def probe(self):
        self.validate()
        return "hmac:" + digest(self.secrets["signing_secret"])[:12]

    def verify(self, headers, body):
        timestamp = headers["x-adc-timestamp"]
        fresh(timestamp)
        sig = headers["x-adc-signature"]
        if not sig.startswith("v1="):
            raise AdapterError("Invalid signature format")
        verify_mac(self.secrets.get("signing_secret"), timestamp.encode() + b"." + body, sig[3:])

    def normalize(self, headers, body):
        data = json.loads(body)
        if data.get("version") != 1:
            raise AdapterError("Unsupported version")
        event = data["event"]
        return Incoming(
            event["id"],
            event["type"],
            event.get("summary") or event["type"],
            {"user": event.get("source")},
            event["type"] == "task.requested",
        )


ADAPTERS = {
    "linear": Linear,
    "slack": Slack,
    "google": Google,
    "github": GitHub,
    "microsoft": Microsoft,
    "openai": OpenAI,
    "anthropic": Anthropic,
    "google-ai": Gemini,
    "webhook": Webhook,
}
