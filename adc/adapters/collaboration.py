"""Native thread/session routing. Verify raw bytes before interpreting the payload."""

import hashlib
import hmac
import json
from urllib.parse import parse_qs

from ..security import digest, now
from .base import Adapter, AdapterError, Incoming, read, write


def verify_mac(secret, content, signature):
    if (
        not secret
        or not signature
        or not hmac.compare_digest(
            hmac.new(secret.encode(), content, hashlib.sha256).hexdigest(), signature
        )
    ):
        raise AdapterError("Invalid callback signature")


def fresh(timestamp, window=300):
    if abs(now() - int(timestamp)) > window:
        raise AdapterError("Stale callback")


class Slack(Adapter):
    name = "Slack"
    automatic_reply = "message.post"
    auth = ("oauth", "bot")
    requirements = {
        "oauth": ("client_id", "client_secret", "signing_secret"),
        "bot": ("access_token", "signing_secret"),
    }
    config_fields = ("channel", "reviewer_id", "reviewer_user")
    authorize_url = "https://slack.com/oauth/v2/authorize"
    token_url = "https://slack.com/api/oauth.v2.access"
    pkce = False
    api_base = "https://slack.com/api/"
    base_scopes = ("app_mentions:read",)
    inbound = True
    note = "One Slack bot per identity. Set a channel ID to limit reads, messages and incoming events."
    operations = {
        "channels.list": read("List public channels", "", "cursor", "channels:read"),
        "thread.read": read("Read channel replies", "channel ts", "cursor", "channels:history"),
        "messages.list": read("Read public channel history", "channel", "cursor", "channels:history"),
        "message.post": write("Post as this bot", "channel text", "thread_ts", "chat:write"),
        "review.notify": write(
            "Send interactive review buttons", "channel approval_id", "thread_ts text", "chat:write"
        ),
    }

    async def call(self, method, data=None, post=False):
        response = await self.api(
            "POST" if post else "GET", method, **({"json": data} if post else {"params": data})
        )
        if not response.get("ok"):
            reason = response.get("error")
            safe = (
                reason
                if reason
                in {
                    "missing_scope",
                    "not_in_channel",
                    "channel_not_found",
                    "invalid_auth",
                    "token_revoked",
                    "token_expired",
                    "account_inactive",
                    "not_allowed_token_type",
                }
                else "request rejected"
            )
            raise AdapterError(
                "Slack: " + safe, auth=reason in ("invalid_auth", "token_revoked", "token_expired")
            )
        return response

    def oauth_data(self, data):
        if data.get("token_type") != "bot":
            raise AdapterError("Only Slack bot identities are supported")
        return super().oauth_data(data)

    async def probe(self):
        data = await self.call("auth.test")
        if not data.get("bot_id"):
            raise AdapterError("Expected a bot token", auth=True)
        return data["team_id"] + ":" + data["user_id"]

    def check_operation(self, op, p):
        result = super().check_operation(op, p)
        if "channel" in p and self.config.get("channel", p["channel"]) != p["channel"]:
            raise AdapterError("Channel outside this connection")
        if op == "review.notify" and not (
            self.config.get("reviewer_id") and self.config.get("reviewer_user")
        ):
            raise AdapterError("Map a Slack reviewer to an ADC reviewer first")
        return result

    async def perform(self, op, p):
        self.check_operation(op, p)
        if op in ("message.post", "review.notify"):
            data = {k: v for k, v in p.items() if k != "approval_id"}
            data.update(unfurl_links=False, unfurl_media=False)
            if op == "review.notify":
                data["blocks"] = [
                    {"type": "section", "text": {"type": "plain_text", "text": p["text"][:2900]}},
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "action_id": "adc_" + name,
                                "text": {"type": "plain_text", "text": name.capitalize()},
                                "value": p["approval_id"],
                            }
                            for name in ("approve", "reject")
                        ],
                    },
                ]
            result = await self.call("chat.postMessage", data, True)
            message = result.get("message") or {}
            team, expected = self.record["identity"].split(":", 1)
            if (
                result.get("channel") != p["channel"]
                or message.get("user") != expected
                or (p.get("thread_ts") and message.get("thread_ts") != p["thread_ts"])
            ):
                raise AdapterError(
                    "Verify Slack message author, channel and thread in the workspace.", uncertain=True
                )
            return {
                "channel": result["channel"],
                "ts": result["ts"],
                "author": team + ":" + message["user"],
                "thread_ts": message.get("thread_ts"),
            }
        method = {
            "channels.list": "conversations.list",
            "thread.read": "conversations.replies",
            "messages.list": "conversations.history",
        }[op]
        data = await self.call(method, {**p, "limit": 30})
        if op == "channels.list" and self.config.get("channel"):
            data["channels"] = [c for c in data.get("channels", []) if c["id"] == self.config["channel"]]
        return data

    def verify(self, headers, body):
        timestamp = headers["x-slack-request-timestamp"]
        fresh(timestamp)
        sig = headers.get("x-slack-signature", "")
        if not sig.startswith("v0="):
            raise AdapterError("Invalid signature format")
        verify_mac(
            self.secrets.get("signing_secret"), b"v0:" + timestamp.encode() + b":" + body, sig[3:]
        )

    def normalize(self, headers, body):
        interactive = headers.get("content-type", "").startswith("application/x-www-form-urlencoded")
        data = json.loads(parse_qs(body.decode())["payload"][0]) if interactive else json.loads(body)
        if data.get("type") == "url_verification":
            return {"challenge": data["challenge"]}
        team, user = self.record["identity"].split(":", 1)
        if (data["team"]["id"] if interactive else data["team_id"]) != team:
            raise AdapterError("Unexpected team")
        if interactive:
            action = data["actions"][0]
            if action["action_id"] not in ("adc_approve", "adc_reject") or data["user"][
                "id"
            ] != self.config.get("reviewer_id"):
                raise AdapterError("Unexpected reviewer")
            return Incoming(
                digest(body),
                "review",
                action["action_id"],
                {
                    "approval_id": action["value"],
                    "user": data["user"]["id"],
                    "channel": data["channel"]["id"],
                    "message_ts": data["message"]["ts"],
                    "decision": action["action_id"] == "adc_approve",
                },
            )
        event = data["event"]
        if (
            event.get("type") not in ("app_mention", "message")
            or event.get("bot_id")
            or (event.get("subtype") or not event.get("user") or event["user"] == user)
        ):
            return {"ignored": True}
        if self.config.get("channel", event["channel"]) != event["channel"]:
            return {"ignored": True}
        source = {
            "channel": event["channel"],
            "thread_ts": event.get("thread_ts") or event["ts"],
            "user": event["user"],
        }
        # Events API can deliver both message and app_mention for the same Slack message.
        mentioned = f"<@{user}>" in event.get("text", "") or event["type"] == "app_mention"
        return Incoming(
            f"{team}:{event['channel']}:{event['ts']}",
            "mention" if mentioned else "message",
            event.get("text", ""),
            source,
            mentioned,
        )

    def writeback(self, source, text):
        return "message.post", {
            "channel": source["channel"],
            "thread_ts": source["thread_ts"],
            "text": text[:39000],
        }


class Linear(Adapter):
    name = "Linear"
    automatic_reply = "session.response"
    authorize_url = "https://linear.app/oauth/authorize"
    token_url = "https://api.linear.app/oauth/token"
    api_base = "https://api.linear.app/graphql"
    base_scopes = ("read", "app:mentionable", "app:assignable")
    requirements = {"oauth": ("client_id", "client_secret", "signing_secret")}
    config_fields = ("team",)
    inbound = True
    note = (
        "OAuth actor=app. Use the native session from a mention or delegation. Optional team ID filter."
    )
    operations = {
        "issue.read": read("Read an issue by ID", "issue"),
        "project.read": read("Read a project", "project"),
        "session.read": read("Inspect an Agent Session", "session"),
        "issue.comment": write("Reply on an issue", "issue text", "parent", "comments:create"),
        "issue.delegate": write("Change the delegate", "issue delegate", "", "write"),
        "issue.state": write("Change workflow state", "issue state", "", "write"),
        "session.start": write("Start an agent session", "issue", "", "write"),
        "session.progress": write("Report progress in an existing session", "session text", "", "write"),
        "session.response": write("Respond in an existing session", "session text", "", "write"),
        "session.error": write("Report a failure in an existing session", "session text", "", "write"),
    }

    def authorization(self):
        return {"actor": "app", "prompt": "consent"}

    async def gql(self, query, variables=None):
        result = await self.api("POST", "", json={"query": query, "variables": variables or {}})
        if result.get("errors") or not result.get("data"):
            raise AdapterError(
                "Linear rejected the request. Check actor, scopes, team and IDs.",
                uncertain=bool(result.get("data")),
            )
        data = next(iter(result["data"].values()))
        if not data or data.get("success") is False:
            raise AdapterError("Linear object unavailable or mutation rejected")
        return data

    async def probe(self):
        data = await self.gql("query { viewer { id organization { id } } }")
        return data["organization"]["id"] + ":" + data["id"]

    def authored(self, response, field, user_key="user"):
        author = (response.get(field, {}).get(user_key) or {}).get("id")
        org, expected = self.record["identity"].split(":", 1)
        if not author or author != expected:
            raise AdapterError("Check the actual Linear author before continuing.", uncertain=True)
        return {**response, "author": org + ":" + author}

    async def perform(self, op, p):
        self.check_operation(op, p)
        team = self.config.get("team")
        if "issue" in p and (team or op == "issue.read"):
            issue = await self.gql(
                "query($id:String!){issue(id:$id){id identifier title description url "
                "team{id} state{id name} delegate{id name}}}",
                {"id": p["issue"]},
            )
            if team and issue["team"]["id"] != team:
                raise AdapterError("Issue outside this team")
            if op == "issue.read":
                return issue
            p = {**p, "issue": issue["id"]}
        if op == "project.read":
            project = await self.gql(
                "query($id:String!){project(id:$id){id name description url teams{nodes{id}}}}",
                {"id": p["project"]},
            )
            if team and team not in [t["id"] for t in project["teams"]["nodes"]]:
                raise AdapterError("Project outside this team")
            return project
        if op == "issue.comment":
            fields = {"issueId": p["issue"], "body": p["text"]}
            if p.get("parent"):
                fields["parentId"] = p["parent"]
            result = await self.gql(
                "mutation($input:CommentCreateInput!){commentCreate(input:$input)"
                "{success comment{id url user{id}}}}",
                {"input": fields},
            )
            return self.authored(result, "comment")
        if op in ("issue.delegate", "issue.state"):
            fields = {"delegateId": p["delegate"]} if op == "issue.delegate" else {"stateId": p["state"]}
            return await self.gql(
                "mutation($id:String!,$input:IssueUpdateInput!){issueUpdate(id:$id,input:$input)"
                "{success issue{id url}}}",
                {"id": p["issue"], "input": fields},
            )
        if op == "session.start":
            result = await self.gql(
                "mutation($input:AgentSessionCreateOnIssue!){agentSessionCreateOnIssue(input:$input)"
                "{success agentSession{id appUser{id}}}}",
                {"input": {"issueId": p["issue"]}},
            )
            return self.authored(result, "agentSession", "appUser")
        if team or op == "session.read":
            session = await self.gql(
                "query($id:String!){agentSession(id:$id){id status issue{id team{id}}}}",
                {"id": p["session"]},
            )
            if team and ((session.get("issue") or {}).get("team") or {}).get("id") != team:
                raise AdapterError("Session outside this team")
            if op == "session.read":
                return session
        kind = {"session.response": "response", "session.error": "error", "session.progress": "thought"}[
            op
        ]
        result = await self.gql(
            "mutation($input:AgentActivityCreateInput!){agentActivityCreate(input:$input)"
            "{success agentActivity{id user{id} agentSession{id}}}}",
            {"input": {"agentSessionId": p["session"], "content": {"type": kind, "body": p["text"]}}},
        )
        if result["agentActivity"]["agentSession"]["id"] != p["session"]:
            raise AdapterError("Check the original Linear session before continuing.", uncertain=True)
        return self.authored(result, "agentActivity")

    def verify(self, headers, body):
        verify_mac(self.secrets.get("signing_secret"), body, headers.get("linear-signature"))
        fresh(int(json.loads(body)["webhookTimestamp"]) // 1000, 60)

    def normalize(self, headers, body):
        data = json.loads(body)
        org, app = self.record["identity"].split(":", 1)
        if data.get("organizationId") != org:
            raise AdapterError("Wrong Linear organization")
        if data.get("type") == "AgentSessionEvent":
            s = data["agentSession"]
            if (
                data["appUserId"] != app
                or data.get("oauthClientId") != self.secrets["client_id"]
                or s.get("appUserId", app) != app
                or s.get("organizationId", org) != org
            ):
                raise AdapterError("Wrong Linear agent")
            if data["action"] not in ("created", "prompted"):
                return {"ignored": True}
            activity = data.get("agentActivity") or {}
            if activity and activity.get("agentSessionId") != s["id"]:
                raise AdapterError("Unexpected activity session")
            issue = s.get("issue") or {}
            if self.config.get("team") and issue.get("teamId") != self.config["team"]:
                return {"ignored": True}
            source = {
                "session": s["id"],
                "issue": s.get("issueId"),
                "comment": s.get("commentId"),
                "user": activity.get("userId") or s.get("creatorId"),
                "url": s.get("url"),
            }
            text = (
                data.get("promptContext")
                or (activity.get("content") or {}).get("body")
                or issue.get("title")
            )
            kind = "stop" if activity.get("signal") == "stop" else "session." + data["action"]
            return Incoming(
                s["id"] + ":" + str(activity.get("id") or data["action"]),
                kind,
                text or kind,
                source,
                kind != "stop",
            )
        issue = data.get("data") or {}
        if data.get("type") != "Issue" or (
            self.config.get("team") and issue.get("teamId") != self.config["team"]
        ):
            return {"ignored": True}
        return Incoming(
            digest(body),
            "issue." + data.get("action", "updated"),
            issue.get("title", "Issue update"),
            {"issue": issue["id"], "url": issue.get("url")},
        )

    def writeback(self, source, text):
        if source.get("session"):
            return "session.response", {"session": source["session"], "text": text[:64000]}
        return "issue.comment", {"issue": source["issue"], "text": text[:64000]}
