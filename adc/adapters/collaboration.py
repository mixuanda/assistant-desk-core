"""Native thread/session routing. Verify raw bytes before interpreting the payload."""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from urllib.parse import parse_qs

from ..security import digest, json_text, now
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


def instant_ms(value):
    """Provider time is optional evidence. Never infer a local offset or substitute read time."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            delta = parsed - datetime(1970, 1, 1, tzinfo=UTC)
            return (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000
    except (ValueError, OverflowError):
        pass
    return None


class Slack(Adapter):
    name = "Slack"
    automatic_reply = "message.post"
    auth = ("oauth", "bot")
    requirements = {
        "oauth": ("client_id", "client_secret", "signing_secret"),
        "bot": ("access_token", "signing_secret"),
    }
    config_fields = ("channel", "reviewer_id", "reviewer_user", "receipt_agent")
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
        "receipt.reaction": write(
            "仅以原机器人为已签收的背景消息标记已阅",
            "event channel ts thread_ts source_user text_digest",
            "",
            "reactions:read reactions:write",
        ),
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
        if op == "receipt.reaction":
            from ..receipt_reactions import perform

            return await perform(self, p)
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

    def reply_permission(self, operation, params):
        if operation == "message.post":
            return "thread.read" if "thread_ts" in params else "messages.list"

    async def check_reply(self, action):
        params, receipt = action["params"], action["result"]
        channel, ts = params["channel"], receipt["ts"]
        root = params.get("thread_ts")
        target = {"channel": channel, **({"ts": root} if root else {})}
        self.check_operation(self.reply_permission(action["operation"], params), target)
        if not isinstance(ts, str) or not ts or receipt["channel"] != channel:
            raise AdapterError("Check the original Slack receipt")
        if await self.probe() != self.record["identity"]:
            raise AdapterError("Slack bot identity changed", auth=True)
        # A replies response may also contain the thread parent. Never accept it as the reply.
        result = await self.call(
            "conversations.replies" if root else "conversations.history",
            {**target, "oldest": ts, "latest": ts, "inclusive": "true", "limit": 2},
        )
        matches = [m for m in result["messages"] if m.get("ts") == ts]
        if len(matches) != 1:
            raise AdapterError("The exact Slack message is unavailable")
        message = matches[0]
        team, user = self.record["identity"].split(":", 1)
        return {
            "object": True,
            "target": message.get("channel", channel) == channel
            and (message.get("thread_ts") or ts) == (root or ts),
            "author": message["user"] == user
            and message.get("team", team) == team
            and receipt["author"] == self.record["identity"],
            "text": message["text"] == params["text"],
        }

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
            if self.config.get("channel", data["channel"]["id"]) != data["channel"]["id"]:
                raise AdapterError("Unexpected review channel")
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
            "message_ts": event["ts"],
            "team": team,
            "user": event["user"],
        }
        if (
            "receipt.reaction" in self.config.get("operations", [])
            and isinstance(event.get("text"), str)
            and event["text"]
            and not event.get("edited")
            and not event.get("files")
            and not event.get("attachments")
        ):
            source["text_digest"] = digest(event["text"])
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
        if len(text) > 39_000:
            raise AdapterError("Slack reply exceeds the safe length. No partial reply was prepared.")
        return "message.post", {
            "channel": source["channel"],
            "thread_ts": source["thread_ts"],
            "text": text,
        }


class Linear(Adapter):
    receipt_guard = None
    name = "Linear"
    automatic_reply = "session.response"
    activities = {
        "session.response": "response",
        "session.error": "error",
        "session.progress": "thought",
    }
    authorize_url = "https://linear.app/oauth/authorize"
    token_url = "https://api.linear.app/oauth/token"
    api_base = "https://api.linear.app/graphql"
    base_scopes = ("read", "app:mentionable", "app:assignable")
    requirements = {"oauth": ("client_id", "client_secret", "signing_secret")}
    config_fields = ("team", "author_agent", "issue_reviewer")
    inbound = True
    note = (
        "OAuth actor=app. Use the native session from a mention or delegation. Optional team ID filter."
    )
    operations = {
        "issue.read": read("Read an issue by ID", "issue"),
        "issue.search": read("Look for related issues in the selected team", "term"),
        "issue.create": write(
            "Submit a reviewed proposal through its originating app",
            "title description team issue_id search_digest draft_id revision",
            "parent parent_digest",
            "issues:create",
        ),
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

    def same_issue(self, issue, requested):
        team = self.config.get("team")
        return bool(
            issue
            and issue.get("id")
            and requested in (issue["id"], issue.get("identifier"))
            and (not team or (issue.get("team") or {}).get("id") == team)
        )

    async def find_issues(self, term):
        self.check_operation("issue.search", {"term": term})
        team = self.config.get("team")
        if not team or len(term) > 1024:
            raise AdapterError("Choose a team and use a search term up to 1024 characters")
        matches = await self.gql(
            "query($term:String!,$team:String!){searchIssues(term:$term,teamId:$team,first:50,includeArchived:true){"
            "nodes{id identifier title url team{id} updatedAt} pageInfo{hasNextPage}}}",
            {"term": term, "team": team},
        )
        if any(not self.same_issue(issue, issue.get("id")) for issue in matches["nodes"]):
            raise AdapterError("Search returned an issue outside the chosen team")
        return {
            "candidates": sorted(matches["nodes"], key=lambda issue: issue["id"]),
            "more": matches["pageInfo"]["hasNextPage"],
        }

    async def create_issue(self, p):
        if not self.config.get("team") or self.config["team"] != p["team"]:
            raise AdapterError("Draft belongs to a different team")
        if await self.probe() != self.record["identity"]:
            raise AdapterError("Linear app identity changed. Nothing submitted.", auth=True)
        current = await self.find_issues(p["title"])
        if current["more"] or digest(json_text(current)) != p["search_digest"]:
            raise AdapterError("Search results changed. Review a fresh proposal before submitting.")
        fields = {
            "id": p["issue_id"],
            "teamId": p["team"],
            "title": p["title"],
            "description": p["description"],
        }
        if p.get("parent"):
            parent = await self.perform("issue.read", {"issue": p["parent"]})
            if digest(json_text(parent)) != p.get("parent_digest"):
                raise AdapterError("Parent changed. Check the hierarchy before submitting.")
            fields["parentId"] = parent["id"]
        result = await self.gql(
            "mutation($input:IssueCreateInput!){issueCreate(input:$input){success "
            "issue{id identifier title url team{id} parent{id} creator{id}}}}",
            {"input": fields},
        )
        issue = result.get("issue") or {}
        if (
            not result.get("success")
            or issue.get("id") != p["issue_id"]
            or not issue.get("identifier")
            or not issue.get("url")
            or not self.same_issue(issue, p["issue_id"])
            or issue.get("title") != p["title"]
            or (issue.get("parent") or {}).get("id") != p.get("parent")
        ):
            raise AdapterError("Inspect the issue ID, team, parent and title at Linear.", uncertain=True)
        return self.authored(result, "issue", "creator")

    async def perform(self, op, p):
        self.check_operation(op, p)
        team = self.config.get("team")
        if op == "issue.search":
            return await self.find_issues(p["term"])
        if op == "issue.create":
            return await self.create_issue(p)
        if "issue" in p and (team or op == "issue.read"):
            issue = await self.gql(
                (
                    "query($id:String!){issue(id:$id){id identifier createdAt archivedAt creator{id} "
                    "team{id} state{type}}}"
                    if self.receipt_guard
                    else "query($id:String!){issue(id:$id){id identifier title description url "
                    "team{id} state{id name type} delegate{id name}}}"
                ),
                {"id": p["issue"]},
            )
            if not self.same_issue(issue, p["issue"]):
                raise AdapterError("Check the Linear issue and team")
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
            if self.receipt_guard:
                if (issue.get("state") or {}).get("type") not in {
                    "triage",
                    "backlog",
                    "unstarted",
                    "started",
                }:
                    raise AdapterError("Issue no longer open. No receipt sent.")
                self.receipt_guard(issue, None)
            result = await self.gql(
                "mutation($input:CommentCreateInput!){commentCreate(input:$input)"
                "{success comment{id url user{id} issue{id identifier team{id}} parent{id}}}}",
                {"input": fields},
            )
            comment = result["comment"]
            if not self.same_issue(comment.get("issue"), p["issue"]) or (
                comment.get("parent") or {}
            ).get("id") != p.get("parent"):
                raise AdapterError(
                    "Inspect the original Linear issue and comment thread.", uncertain=True
                )
            return self.authored(result, "comment")
        if op in ("issue.delegate", "issue.state"):
            fields = {"delegateId": p["delegate"]} if op == "issue.delegate" else {"stateId": p["state"]}
            result = await self.gql(
                "mutation($id:String!,$input:IssueUpdateInput!){issueUpdate(id:$id,input:$input)"
                "{success issue{id identifier url team{id} state{id} delegate{id}}}}",
                {"id": p["issue"], "input": fields},
            )
            field = "delegate" if op == "issue.delegate" else "state"
            issue = result["issue"]
            if not self.same_issue(issue, p["issue"]) or (issue.get(field) or {}).get("id") != p[field]:
                raise AdapterError("Verify the issue and its updated field in Linear.", uncertain=True)
            return result
        if op == "session.start":
            result = await self.gql(
                "mutation($input:AgentSessionCreateOnIssue!){agentSessionCreateOnIssue(input:$input)"
                "{success agentSession{id appUser{id} issue{id identifier team{id}}}}}",
                {"input": {"issueId": p["issue"]}},
            )
            if not self.same_issue(result["agentSession"].get("issue"), p["issue"]):
                raise AdapterError("Check the Linear session's original issue.", uncertain=True)
            return self.authored(result, "agentSession", "appUser")
        if op in self.activities or op == "session.read":
            session = await self.gql(
                (
                    "query($id:String!){agentSession(id:$id){id status createdAt creator{id} "
                    "appUser{id} issue{id team{id} archivedAt state{type}}}}"
                    if self.receipt_guard
                    else "query($id:String!){agentSession(id:$id){id status appUser{id} issue{id team{id}}}}"
                ),
                {"id": p["session"]},
            )
            if (
                session["id"] != p["session"]
                or session["appUser"]["id"] != self.record["identity"].split(":", 1)[1]
            ):
                raise AdapterError("Session belongs to a different Linear agent")
            if team and ((session.get("issue") or {}).get("team") or {}).get("id") != team:
                raise AdapterError("Session outside this team")
            if op == "session.read":
                return session
        kind = self.activities[op]
        if self.receipt_guard:
            if session.get("status") != "pending":
                raise AdapterError("Session is not awaiting its initial activity. No receipt sent.")
            self.receipt_guard(session.get("issue") or {}, session)
        result = await self.gql(
            "mutation($input:AgentActivityCreateInput!){agentActivityCreate(input:$input)"
            "{success agentActivity{id createdAt user{id} agentSession{id}}}}",
            {"input": {"agentSessionId": p["session"], "content": {"type": kind, "body": p["text"]}}},
        )
        if result["agentActivity"]["agentSession"]["id"] != p["session"]:
            raise AdapterError("Check the original Linear session before continuing.", uncertain=True)
        return self.authored(result, "agentActivity")

    def reply_permission(self, operation, params):
        if operation in {"issue.create", "issue.comment"}:
            return "issue.read"
        if operation in self.activities:
            return "session.read"

    async def check_reply(self, action):
        op, params, receipt = action["operation"], action["params"], action["result"]
        org, user = self.record["identity"].split(":", 1)
        if op == "issue.create":
            self.check_operation("issue.read", {"issue": params["issue_id"]})
            saved = receipt["issue"]
            if (
                params["team"] != self.config.get("team")
                or receipt["author"] != self.record["identity"]
                or await self.probe() != self.record["identity"]
            ):
                raise AdapterError("Check the original Linear app and team before reading this issue.")
            item = await self.gql(
                "query($id:String!){issue(id:$id){id identifier title description parent{id} "
                "team{id} creator{id}}}",
                {"id": params["issue_id"]},
            )
            return {
                "object": item["id"] == saved["id"] == params["issue_id"]
                and item["identifier"] == saved["identifier"],
                "target": item["team"]["id"] == params["team"]
                and (item["parent"]["id"] if item["parent"] is not None else None)
                == params.get("parent"),
                "author": item["creator"]["id"] == saved["creator"]["id"] == user,
                "text": item["title"] == params["title"]
                and item["description"] == params["description"],
            }
        if op == "issue.comment":
            self.check_operation("issue.read", {"issue": params["issue"]})
            saved = receipt["comment"]
            item = await self.gql(
                "query($id:String!){comment(id:$id){id body user{id} parent{id} "
                "issue{id identifier team{id}}}}",
                {"id": saved["id"]},
            )
            target = self.same_issue(item.get("issue"), params["issue"]) and (
                item.get("parent") or {}
            ).get("id") == params.get("parent")
            body = item["body"]
        else:
            self.check_operation("session.read", {"session": params["session"]})
            saved = receipt["agentActivity"]
            item = await self.gql(
                "query($id:String!){agentActivity(id:$id){id user{id} "
                "agentSession{id appUser{id} issue{id team{id}}} content{__typename "
                "... on AgentActivityResponseContent{body} ... on AgentActivityThoughtContent{body} "
                "... on AgentActivityErrorContent{body}}}}",
                {"id": saved["id"]},
            )
            session, content = item["agentSession"], item["content"]
            team = self.config.get("team")
            target = (
                session["id"] == params["session"] == saved["agentSession"]["id"]
                and session["appUser"]["id"] == user
                and (not team or ((session.get("issue") or {}).get("team") or {}).get("id") == team)
                and content["__typename"] == f"AgentActivity{self.activities[op].title()}Content"
            )
            body = content["body"]
        return {
            "object": item["id"] == saved["id"],
            "target": target,
            "author": item["user"]["id"] == user and receipt["author"] == org + ":" + user,
            "text": body == params["text"],
        }

    def verify(self, headers, body):
        verify_mac(self.secrets.get("signing_secret"), body, headers.get("linear-signature"))
        fresh(int(json.loads(body)["webhookTimestamp"]) // 1000, 60)

    def comment(self, data, app):
        event = data["data"]
        action = data.get("action")
        if action not in {"create", "update", "remove"}:
            return {"ignored": True}
        actor = data.get("actor") or {}
        user = event.get("userId") or (event.get("user") or {}).get("id") or actor.get("id")
        if (
            user == app
            or actor.get("id") == app
            or actor.get("type") in {"bot", "application", "integration"}
            or event.get("botActorId")
        ):
            return {"ignored": True}
        issue = event.get("issue") or {}
        issue_id = event.get("issueId") or issue.get("id")
        if issue.get("id") and issue["id"] != issue_id:
            raise AdapterError("Mismatched comment and issue")
        teams = {
            t
            for t in (issue.get("teamId"), (issue.get("team") or {}).get("id"), event.get("teamId"))
            if t
        }
        if len(teams) > 1 or (self.config.get("team") and self.config["team"] not in teams):
            return {"ignored": True}
        comment_id = event.get("id")
        if not all(
            isinstance(x, str) and x.strip() and len(x) <= 128 for x in (comment_id, issue_id, user)
        ):
            raise AdapterError("Incomplete Linear comment identity")
        text = event.get("body") if action != "remove" else "Comment removed"
        if not isinstance(text, str):
            raise AdapterError("Missing Linear comment body")
        # Retries can have a new envelope timestamp. Retain distinct edits.
        change = (event.get("updatedAt") or digest(text)) if action == "update" else None
        key = digest(json_text(["comment", comment_id, action, change]))
        return Incoming(
            key,
            "comment." + action,
            text,
            {
                "issue": issue_id,
                "comment": comment_id,
                "parent": event.get("parentId"),
                "user": user,
                "actor": actor.get("id") or user,
                "confirmed_author": actor.get("id") == user
                and (event.get("userId") or (event.get("user") or {}).get("id")) == user,
                "updated_at_provider": event.get("updatedAt"),
                "team": next(iter(teams), None),
                "url": event.get("url") or issue.get("url"),
                "occurred_at": event.get("updatedAt")
                or event.get("createdAt")
                or data.get("webhookTimestamp"),
            },
        )

    def normalize(self, headers, body):
        data = json.loads(body)
        org, app = self.record["identity"].split(":", 1)
        if data.get("organizationId") != org:
            raise AdapterError("Wrong Linear organization")
        if data.get("type") == "Comment":
            return self.comment(data, app)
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
                "team": issue.get("teamId"),
                "confirmed_author": bool(
                    s.get("creatorId")
                    and s.get("creatorId") != app
                    and (data.get("actor") or {}).get("id", s.get("creatorId")) == s.get("creatorId")
                    and str((data.get("actor") or {}).get("type", "user")).lower() == "user"
                    and not activity
                    and (not issue.get("id") or issue["id"] == s.get("issueId"))
                ),
                "event_ms": int(data["webhookTimestamp"]),
                "session_created_ms": instant_ms(s.get("createdAt")),
                "issue_state": (issue.get("state") or {}).get("type"),
                "issue_url": issue.get("url"),
                "issue": s.get("issueId") or issue.get("id"),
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
        actor = data.get("actor") or {}
        if actor.get("id") == app:
            return {"ignored": True}
        action = data.get("action", "updated")
        key = digest(json_text(["issue", issue["id"], action, issue.get("updatedAt") or issue]))
        title = issue.get("title", "Issue update")
        description = issue.get("description")
        if description is not None and not isinstance(description, str):
            raise AdapterError("Invalid issue description")
        with_body = bool(description and description.strip())
        allowed = "issue.read" in self.config.get("operations", [])
        summary = title + "\n\n" + description if with_body and allowed else title
        labels = issue.get("labelIds")
        if not isinstance(labels, list) or not all(
            isinstance(i, str) and 0 < len(i) <= 128 for i in labels
        ):
            labels = []
        return Incoming(
            key,
            "issue." + action,
            summary,
            {
                "issue": issue["id"],
                "url": issue.get("url"),
                "team": issue.get("teamId"),
                "user": actor.get("id") or issue.get("creatorId"),
                "confirmed_author": bool(
                    actor.get("id")
                    and actor.get("id") == issue.get("creatorId")
                    and str(actor.get("type", "user")).lower() == "user"
                    and not issue.get("botActorId")
                    and not issue.get("archivedAt")
                ),
                "created_ms": instant_ms(issue.get("createdAt")),
                **({"labelIds": labels} if labels else {}),
                **({"missing_scope": True} if with_body and not allowed else {}),
                "issue_state": (issue.get("state") or {}).get("type"),
                "event_ms": int(data["webhookTimestamp"]),
            },
        )

    def writeback(self, source, text):
        if len(text) > 64_000:
            raise AdapterError("Linear reply exceeds the safe length. No partial reply was prepared.")
        if source.get("session"):
            return "session.response", {"session": source["session"], "text": text}
        params = {"issue": source["issue"], "text": text}
        if source.get("comment"):
            params["parent"] = source.get("parent") or source["comment"]
        return "issue.comment", params
