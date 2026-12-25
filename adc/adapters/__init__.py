"""The built-in communication adapter registry."""

import json

from ..security import digest, now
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


OFFICE = {"google": "Google", "microsoft": "Microsoft"}


def allows_operation_source(connection, *, delegated):
    """An office OAuth client is dedicated to owner operations or approved agent tools."""
    if connection["provider"] not in OFFICE:
        return True
    return connection["config"].get("oauth_use", "interactive") == (
        "agent" if delegated else "interactive"
    )


def read_action(tx, action):
    """Only classify a known, explicitly read-only operation as safe to request again."""
    conn = tx.one(
        "SELECT provider FROM connections WHERE project_id=? AND id=?",
        action["project_id"],
        action["connection_id"],
    )
    provider = ADAPTERS.get(conn["provider"]) if conn else None
    spec = provider.operations.get(action["operation"]) if provider else None
    return bool(spec and not spec.write)


def interrupt_actions(tx, *, restore=False):
    if restore:
        items = tx.all("SELECT * FROM actions WHERE status IN ('sending','queued','receipt_ready')")
        message = "Restored snapshot. Verify upstream before replay."
    else:
        items = tx.all("SELECT * FROM actions WHERE status='sending' AND updated_at<?", now() - 300)
        message = "Lost confirmation. Reconcile with the provider before retrying."
    for item in items:
        read = read_action(tx, item)
        tx.edit(
            "actions",
            item["id"],
            status="failed" if read else "uncertain",
            error="Read interrupted. Review and request a fresh read." if read else message,
            updated_at=now(),
        )
    if restore:
        from ..intake_receipts import invalidate

        invalidate(tx)
