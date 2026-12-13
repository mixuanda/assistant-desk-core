"""GitHub App installation access restricted to one repository, without branch writes."""

import base64
import json
import re

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from ..security import digest, json_text, now
from .base import Adapter, AdapterError, Incoming, component, read, request, write
from .collaboration import verify_mac


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class GitHub(Adapter):
    name = "GitHub App"
    automatic_reply = "issue.comment"
    auth = ("installation",)
    requirements = {"installation": ("app_id", "installation_id", "private_key", "signing_secret")}
    config_fields = ("repository", "mention")
    inbound = True
    note = "Install the app only on selected repositories. Branch policies remain in GitHub."
    api_base = "https://api.github.com"
    operations = {
        "repository.read": read("Read repository metadata"),
        "issue.read": read("Read an issue", "number", "", "issues:read"),
        "pull.read": read("Read a pull request", "number", "", "pull_requests:read"),
        "checks.list": read("List check runs for a commit", "sha", "", "checks:read"),
        "runs.list": read("List recent workflow runs", "", "", "actions:read"),
        "issue.comment": write(
            "Comment on the original issue or pull request", "number text", "", "issues:write"
        ),
    }

    def validate(self):
        super().validate()
        if len(self.config.get("repository", "").split("/")) != 2:
            raise AdapterError("Specify repository as owner/name")
        for part in self.config["repository"].split("/"):
            component(part)
        if not all(self.secrets[k].isdigit() for k in ("app_id", "installation_id")):
            raise AdapterError("Use numeric app and installation IDs")
        self.jwt()

    def jwt(self):
        header = b64(b'{"alg":"RS256","typ":"JWT"}')
        payload = b64(
            json_text({"iat": now() - 60, "exp": now() + 500, "iss": self.secrets["app_id"]}).encode()
        )
        message = (header + "." + payload).encode()
        try:
            key = serialization.load_pem_private_key(self.secrets["private_key"].encode(), password=None)
            sig = key.sign(message, padding.PKCS1v15(), hashes.SHA256())
        except (ValueError, TypeError, AttributeError):
            raise AdapterError("Enter the GitHub App RSA private key in PEM format") from None
        return message.decode() + "." + b64(sig)

    async def installation(self, scopes=None):
        headers = {"Authorization": "Bearer " + self.jwt(), "Accept": "application/vnd.github+json"}
        repo = self.config["repository"]
        app = await request("GET", self.api_base + "/app", headers=headers)
        if str(app["id"]) != self.secrets["app_id"]:
            raise AdapterError("GitHub App mismatch", auth=True)
        installed = await request("GET", self.api_base + f"/repos/{repo}/installation", headers=headers)
        if str(installed["id"]) != self.secrets["installation_id"]:
            raise AdapterError("Installation mismatch", auth=True)
        perms = {"metadata": "read"}
        for scope in self.scopes() if scopes is None else scopes:
            name, level = scope.split(":")
            if perms.get(name) != "write":
                perms[name] = level
        data = await request(
            "POST",
            self.api_base + f"/app/installations/{installed['id']}/access_tokens",
            headers=headers,
            json={"repositories": [repo.split("/")[1]], "permissions": perms},
        )
        self.secrets["access_token"] = data["token"]
        return app["slug"] + "[bot]"

    async def probe(self):
        identity = await self.installation()
        data = await self.api("GET", "/repos/" + self.config["repository"])
        if data["full_name"].lower() != self.config["repository"].lower():
            raise AdapterError("Repository mismatch", auth=True)
        return identity

    async def authorize_operation(self, op):
        if await self.installation(self.operations[op].scopes) != self.record["identity"]:
            raise AdapterError("GitHub App identity changed", auth=True)

    def check_operation(self, op, p):
        spec = super().check_operation(op, p)
        if "number" in p and not re.fullmatch(r"[1-9][0-9]{0,18}", p["number"]):
            raise AdapterError("Expected a positive issue or PR number")
        return spec

    async def perform(self, op, p):
        self.check_operation(op, p)
        await self.authorize_operation(op)
        path = "/repos/" + self.config["repository"]
        number = p.get("number", "1")
        if op == "issue.comment":
            data = await self.api("POST", path + f"/issues/{number}/comments", json={"body": p["text"]})
            if (
                data["user"]["login"] != self.record["identity"]
                or data["issue_url"].casefold()
                != (self.api_base + path + f"/issues/{number}").casefold()
            ):
                raise AdapterError("Inspect the GitHub comment author and target.", uncertain=True)
            return {"id": data["id"], "url": data["html_url"], "author": data["user"]["login"]}
        suffix = {
            "repository.read": "",
            "issue.read": f"/issues/{number}",
            "pull.read": f"/pulls/{number}",
            "checks.list": "/commits/" + component(p.get("sha", "HEAD")) + "/check-runs",
            "runs.list": "/actions/runs",
        }[op]
        return await self.api("GET", path + suffix, params={"per_page": 15})

    def reply_permission(self, operation, params):
        return "issue.read" if operation == "issue.comment" else None

    async def check_reply(self, action):
        params, receipt = action["params"], action["result"]
        number = params["number"]
        self.check_operation("issue.read", {"number": number})
        comment_id = str(receipt["id"])
        if not re.fullmatch(r"[1-9][0-9]{0,19}", comment_id):
            raise AdapterError("Invalid GitHub comment ID")
        await self.authorize_operation("issue.read")
        path = "/repos/" + self.config["repository"]
        comment = await self.api("GET", path + "/issues/comments/" + comment_id)
        expected = self.api_base + path + "/issues/" + number
        return {
            "object": str(comment["id"]) == comment_id,
            "target": comment["issue_url"].casefold() == expected.casefold(),
            "author": comment["user"]["login"] == receipt["author"] == self.record["identity"],
            "text": comment["body"] == params["text"],
        }

    def verify(self, headers, body):
        sig = headers.get("x-hub-signature-256", "")
        if not sig.startswith("sha256="):
            raise AdapterError("Invalid signature format")
        verify_mac(self.secrets.get("signing_secret"), body, sig[7:])

    def normalize(self, headers, body):
        e = json.loads(body)
        event = headers["x-github-event"]
        if event == "ping":
            return {"ok": True}
        if (
            str(e["installation"]["id"]) != self.secrets["installation_id"]
            or e["repository"]["full_name"].lower() != self.config["repository"].lower()
        ):
            raise AdapterError("Wrong installation or repository")
        if event not in {"issues", "issue_comment", "pull_request", "workflow_run", "check_run"}:
            return {"ignored": True}
        if event not in {"workflow_run", "check_run"} and e["sender"]["type"] == "Bot":
            return {"ignored": True}
        item = e["issue"] if event in {"issues", "issue_comment"} else e[event]
        comment = e["comment"] if event == "issue_comment" else {}
        description = comment.get("body") or item.get("title") or item.get("name") or event
        source = {
            "repository": self.config["repository"],
            "delivery": headers["x-github-delivery"],
            "object_id": item.get("id"),
            "head_sha": item.get("head_sha") or (item.get("head") or {}).get("sha"),
            "number": item.get("number"),
            "url": item.get("html_url"),
            "user": e["sender"]["login"],
            "user_id": e["sender"].get("id"),
            "conclusion": item.get("conclusion"),
        }
        if comment:
            source.update(comment_id=comment["id"], comment_url=comment.get("html_url"))
        mention = self.config.get("mention")
        dispatch = bool(
            mention
            and event == "issue_comment"
            and e["action"] == "created"
            and e["sender"]["type"] == "User"
            and (comment.get("user") or {}).get("login") == e["sender"]["login"]
            and re.search(r"(?<![\w@-])" + re.escape(mention) + r"(?![\w-])", comment.get("body") or "")
        )
        # The body is signed. Delivery headers are retained as evidence, never as replay keys.
        return Incoming(digest(body), event + "." + e["action"], description, source, dispatch)

    def writeback(self, source, text):
        if not source.get("number"):
            raise AdapterError("No issue or pull request to reply to")
        return "issue.comment", {"number": str(source["number"]), "text": text[:64000]}
