"""Version 1 wire types."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=96)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{1,128}$")]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Names = Annotated[list[Name], Field(max_length=32)]
Boundary = Literal["personal", "organization"]
Role = Literal["owner", "operator", "reviewer", "viewer"]
AgentScope = Literal["read", "dispatch", "execute", "inbox", "approve", "tools"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class DeploymentPlan(Model):
    network_mode: Literal["local", "tailscale", "hybrid", "cloudflare", "reverse-proxy"]
    origin: str = Field(min_length=1, max_length=300)
    mcp_origin: str = Field("", max_length=300)
    events_origin: str = Field("", max_length=300)
    worker_origin: str = Field("", max_length=300)


class Login(Model):
    name: Name
    password: str = Field(min_length=1, max_length=512)


class Setup(Login):
    code: str = Field(min_length=16, max_length=256)
    password: str = Field(min_length=12, max_length=512)
    project: Name


class Project(Model):
    name: Name


class Policy(Model):
    automation: bool = False
    approve_all: bool = False
    approve_cli: bool = True
    approve_api: bool = True
    max_timeout: int = Field(86400, ge=10, le=604800)


class Maintenance(Model):
    backup_hours: int = Field(0, ge=0, le=720)
    retain: int = Field(7, ge=1, le=100)
    upgrade_channel: Literal["stable", "preview", "manual"] = "manual"


class Member(Model):
    name: Name
    role: Role
    password: str | None = Field(None, min_length=12, max_length=512)


class Password(Model):
    current: str = Field(max_length=512)
    password: str = Field(min_length=12, max_length=512)


class Credential(Model):
    agent_id: Identifier | None = None
    label: Name
    permissions: Names
    days: int = Field(30, ge=1, le=365)


class Worker(Model):
    name: Name
    kind: Literal["managed", "local", "vps", "oracle", "gcp", "cloud", "custom"] = "local"
    labels: Names = []
    capacity: int = Field(1, ge=1, le=32)


class Enable(Model):
    enabled: bool


class Enroll(Model):
    code: str = Field(max_length=256)
    protocol: Literal[1] = 1


class Resources(Model):
    platform: Name
    architecture: Name
    cpu_count: int | None = Field(None, ge=1, le=1048576)
    free_disk_bytes: int | None = Field(None, ge=0, le=2**63 - 1)
    memory_bytes: int | None = Field(None, ge=0, le=2**63 - 1)
    local_model: Name | None = None
    cli_login: dict[Literal["codex", "claude-code", "agy"], bool] | None = None
    cli_checked_at: int | None = Field(None, ge=0, le=2**53 - 1)
    version: Name


class Heartbeat(Model):
    resources: Resources
    adapters: list[Identifier] = Field(max_length=64)
    running: list[Identifier] = Field(default=[], max_length=32)


class Agent(Model):
    name: Name
    service_id: Identifier | None = None
    provider: Identifier
    role: Literal["coordinator", "executor", "reviewer"] = "executor"
    boundary: Boundary = "personal"
    account: Name
    capabilities: Names = []
    models: Names = []
    adapter: Identifier = "external"
    worker_id: Identifier | None = None
    connection_id: Identifier | None = None
    permissions: list[AgentScope] = Field(default=["read", "execute", "inbox"], max_length=6)

    @model_validator(mode="after")
    def apply_role_defaults(self):
        if "permissions" not in self.model_fields_set:
            if self.role == "reviewer":
                self.permissions = ["read", "approve"]
            elif self.role == "coordinator":
                self.permissions = ["read", "dispatch", "inbox"]
        return self


class Grants(Model):
    permissions: list[AgentScope] = Field(max_length=6)


class AlertRoute(Model):
    enabled: bool = Field(strict=True)
    peers: bool = Field(False, strict=True)
    decisions: bool = Field(False, strict=True)
    blockers: bool = Field(False, strict=True)
    completions: bool = Field(False, strict=True)
    push: bool = Field(False, strict=True)


class Message(Model):
    request_id: Identifier
    recipient_id: Identifier
    text: Note


class AlertCheck(Model):
    event_id: Identifier | None = None
    after: int = Field(0, ge=0, le=2**63 - 1)
    limit: int = Field(10, ge=1, le=25)


class DeliveryPolicy(Model):
    acceptance: Literal["auto", "independent", "small", "medium", "large"] = "auto"
    criteria: Note | None = None
    lead_id: Identifier | None = None
    composite: bool = False


class Usage(Model):
    input_tokens: int | None = Field(None, ge=0, le=10**12)
    output_tokens: int | None = Field(None, ge=0, le=10**12)
    cost_usd: float | None = Field(None, ge=0, le=10**9)


Timestamp = Annotated[int, Field(ge=1, le=253402300799)]


class Plan(Model):
    due_at: Timestamp | None = None
    eta_at: Timestamp | None = None
    estimate: Usage | None = None


class PlanChange(Plan):
    plan_version: int = Field(ge=1)
    note: Note


class QuotaSample(Model):
    observed_at: Timestamp
    expires_at: Timestamp
    unit: Literal["requests", "tokens", "credits", "usd"]
    remaining: float | None = Field(None, ge=0, le=10**15)
    consumed: float | None = Field(None, ge=0, le=10**15)
    reference: Note


class Watch(Model):
    watching: bool
    through: int | None = Field(None, ge=0, le=2**63 - 1)


class SourceLink(Model):
    action_id: Identifier


class MatchGoal(Model):
    goal: Note
    title: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None
    ) = None
    session_id: Identifier | None = None
    boundary: Boundary | None = None


# Keep default requests byte-compatible with signed plans and stored idempotency keys.
TextArtifact = Annotated[bool, Field(strict=True, exclude_if=lambda enabled: not enabled)]


class Task(DeliveryPolicy, Plan):
    text_artifact: TextArtifact = False
    goal: Note | None = None
    scope: Note | None = None
    distinct_tasks: list[Identifier] = Field(default=[], max_length=50)
    overlap_note: Note | None = None
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=65536)]
    agent_id: Identifier | None = None
    capability: Name | None = None
    worker_id: Identifier | None = None
    boundary: Boundary | None = None
    model: Name | None = None
    priority: int = Field(0, ge=-10, le=10)
    depends_on: list[Identifier] = Field(default=[], max_length=50)
    session_id: Identifier | None = None
    timeout: int = Field(900, ge=5, le=604800)
    approval: Literal["none", "review", "founder"] = "none"
    reason: Note | None = None


class Workflow(Model):
    stages: list[Task] = Field(min_length=2, max_length=20)


class IssueDraft(Model):
    request_id: Identifier
    connection_id: Identifier
    search_id: Identifier
    parent_read_id: Identifier | None = None
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]
    criteria: Note
    source_task: Identifier | None = None


class IssueRef(Model):
    draft_id: Identifier


class Decision(Model):
    distinct_from: list[Identifier] = Field(default=[], max_length=50)
    existing_issue: Identifier | None = None
    revision: Identifier | None = None
    approve: bool
    note: Note


class Recover(Model):
    mode: Literal["retry", "resume"]
    reason: Note
    confirmed_stopped: bool = False


class Progress(Model):
    event_id: Identifier
    kind: Literal["accept", "start", "heartbeat", "log", "checkpoint", "complete", "fail", "cancel"]
    message: str | None = Field(None, max_length=65536)
    artifact: Name | None = None
    level: Literal["info", "warning", "error"] = "info"
    external_session: str | None = Field(None, min_length=1, max_length=512)
    link: str | None = Field(None, max_length=2048)
    checkpoint: dict[str, Any] | None = None
    evidence: list[Note] = Field(default=[], max_length=32)
    usage: Usage | None = None

    @field_validator("link")
    @classmethod
    def valid_link(cls, v):
        from urllib.parse import urlsplit

        if v is not None:
            u = urlsplit(v)
            if (
                u.scheme != "https"
                or not u.hostname
                or u.username
                or u.password
                or u.query
                or u.fragment
            ):
                raise ValueError("Provide a permanent HTTPS URL without credentials or query parameters")
        return v


class Subscription(Model):
    agent_id: Identifier
    url: str = Field(min_length=10, max_length=2048)
    types: Names = []
    days: int = Field(30, ge=1, le=365)


class Renewal(Model):
    days: int = Field(30, ge=1, le=365)


class Connection(Model):
    name: Name
    provider: Identifier
    auth: Identifier
    boundary: Boundary
    config: dict[str, Any] = {}
    secrets: dict[str, str] = {}


class WorkspaceConsent(Model):
    operations: list[Identifier] = Field(min_length=1, max_length=32)
    file_access: Literal["existing", "selected"]


class WorkspaceSelection(Model):
    operations: list[Identifier] = Field(max_length=32)
    file_access: Literal["existing", "selected"] = "selected"


class WorkspaceReview(Model):
    review: str = Field(min_length=16, max_length=256)


class WorkspaceCheck(Model):
    file_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,511}$")
    document_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,511}$")
    spreadsheet_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,511}$")


class ToolGrant(Model):
    operations: list[Identifier] = Field(max_length=64)


class Action(Model):
    operation: Identifier
    params: dict[str, Any]


class ReceiptSource(Model):
    kind: Literal["session.created", "issue.create"]
    app: Name
    team: Identifier
    author: Identifier
    issue: Identifier | None = None


class ReceiptWindow(ReceiptSource):
    seconds: int = Field(strict=True, ge=30, le=28800)
    max_receipts: int = Field(strict=True, ge=2, le=20)
    confirmation: Literal["仅在本时段限量发送固定收件回执"]


class ReceiptPermission(ReceiptSource):
    seconds: int = Field(strict=True, ge=30, le=900)
    confirmation: Literal["仅允许一条固定收件回执"]


class ReviewedRoute(Model):
    agent_id: Identifier
    lead_id: Identifier
    criteria: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]


class Routing(Model):
    route_agent: Identifier | None = None
    writeback: bool = False
    reviewed_route: ReviewedRoute | None = None
    close_reviewed_route: bool = Field(False, strict=True)

    @model_validator(mode="after")
    def unique_route(self):
        if self.reviewed_route and self.route_agent:
            raise ValueError("Choose a single executor")
        if self.close_reviewed_route and (self.writeback or self.reviewed_route or self.route_agent):
            raise ValueError("Return reviewed intake to the inbox before changing mode")
        return self


class Route(DeliveryPolicy):
    understanding: Note | None = None
    agent_id: Identifier
    writeback: bool = False
    approval: Literal["review", "founder", "none"] = "review"


class InboxReply(Model):
    text: Note


class InboxDecision(Model):
    decision: Literal["context", "question", "handoff", "clarify"]
    note: Note


class InboxReview(Model):
    reviewed: bool


class Reconciliation(Model):
    outcome: Literal["confirmed", "not_applied"]
    evidence: Note


class AgentProfile(Model):
    role: Literal["coordinator", "executor", "reviewer"]
    capabilities: Names
    models: Names


class CapabilityRecord(Model):
    capability: Literal[
        "mcp", "execution", "continuation", "native_wakeup", "subscription_renewal", "webhook"
    ]
    finding: Literal["observed", "unavailable", "unsupported", "experimental", "unknown"]
    client_version: Name
    evidence: Note


class WorkerProfile(Model):
    capacity: int = Field(ge=1, le=32)
    labels: Names


class Followup(Model):
    kind: Literal["internal", "owner_action", "owner_review"]
    lead_id: Identifier | None = None
    revision: Identifier | None = None
    reason: Note
    impact: Note
    attempted: Note
    resolver: Name
    entry: Note
    clear_when: Note


class FollowupStep(Model):
    step: Literal["evidence", "verify", "close", "withdraw"]
    version: int = Field(ge=1)
    note: Note
    observation: Identifier | None = None
    owner_override: bool = False


class ReleaseDecision(Model):
    purpose: Literal["merge", "publish", "send"]
    target: Note
    revision: Identifier
    decision: Literal["allow", "deny", "revoke"]
    note: Note
    previous: Identifier | None = None


class ChannelReport(Model):
    connection_id: Identifier
    zone: str = Field(max_length=120)
    fingerprint: Identifier
    previous: Identifier | None = None


class Understanding(Model):
    phase: Literal["understanding"]
    understanding: Note


class Assignment(Model):
    phase: Literal["plan"]
    responsibilities: Note
    dependencies: Note
    next_step: Note


class DeliveryMessage(Model):
    phase: Literal["delivery"]
    run_id: Identifier
    revision: Identifier | None = None
    review: Note
    remaining: Note


ThreadMessage = Annotated[Understanding | Assignment | DeliveryMessage, Field(discriminator="phase")]


class WorkUnit(Plan):
    agent_id: Identifier
    model: Name | None = None
    priority: int = Field(0, ge=-10, le=10)
    timeout: int = Field(900, ge=5, le=604800)
    prompt: Note
    criteria: Note
    acceptance: Literal["small", "medium", "large"] = "small"
    approval: Literal["none", "review", "founder"] = "none"


class IntegrationUnit(WorkUnit):
    text_artifact: TextArtifact = False


class WorkPart(WorkUnit):
    ref: Identifier
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    requires: list[Identifier] = Field(default=[], max_length=19)


class WorkSpec(Model):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    goal: Note
    scope: Note
    lead_id: Identifier
    parts: list[WorkPart] = Field(min_length=2, max_length=20)
    integration: IntegrationUnit
    distinct_tasks: list[Identifier] = Field(default=[], max_length=50)
    overlap_note: Note | None = None


class PlanProposal(WorkSpec):
    request_id: Identifier


class ThreadPlan(PlanProposal):
    reply: Assignment


class PlanReference(Model):
    plan_id: Identifier


class PlanLaunch(PlanReference):
    revision: Identifier


class Rebuild(PlanLaunch):
    request_id: Identifier
    reply: Assignment | None = None
    ref: Identifier
    note: Note


class PlanWithdrawal(PlanReference):
    note: Note
