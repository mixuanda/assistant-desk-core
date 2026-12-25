export type Item = { id: string; name: string };
export type Policy = {
  automation: boolean;
  approve_all: boolean;
  approve_cli: boolean;
  approve_api: boolean;
  max_timeout: number;
};
export type Project = Item & {
  role: string;
  pilots_only?: boolean;
  organization_contacts?: Record<string, string>;
  automation: boolean;
  policy: Policy;
};
export type Account = Item & {
  projects: Project[];
  origin: string;
  mcp_origin: string;
  personal_clients: string[];
  private_mcp: boolean;
  worker_origin: string;
  admin: boolean;
  local_worker: boolean;
  maintenance?: {
    backup_hours: number;
    retain: number;
    upgrade_channel: string;
  };
};
export type ClientAccess = {
  oauth_modes: ("shared" | "dedicated" | "contact")[];
  state:
    | "registered"
    | "awaiting_contact"
    | "needs_refresh"
    | "seen"
    | "idle"
    | "disconnected"
    | "disabled";
  last_contact_at: number | null;
  can_dispatch: boolean;
  can_coordinate: boolean;
  can_acknowledge: boolean;
  can_execute: boolean;
  can_review: boolean;
};
export type AgentRole = "coordinator" | "executor" | "reviewer";
export type Agent = Item & {
  service_id?: string;
  provider: string;
  role: AgentRole;
  boundary: string;
  adapter: string;
  account: string;
  models: string[];
  capabilities: string[];
  permissions: string[];
  worker_id?: string;
  connection_id?: string;
  availability: string;
  client_access?: ClientAccess;
  gemini_gateway?: {
    executor_id: string;
    available: boolean;
    bound_at: number;
    key_expires_at: number;
  };
  enabled: boolean;
  last_seen?: number;
};
export type Worker = Item & {
  kind: string;
  availability: string;
  labels: string[];
  capacity: number;
  busy: number;
  enabled: boolean;
  resources: {
    platform?: string;
    architecture?: string;
    version?: string;
    cpu_count?: number;
    free_disk_bytes?: number;
    memory_bytes?: number;
    local_model?: string;
    cli_login?: Record<string, boolean> | null;
    cli_checked_at?: number;
  };
  adapters: string[];
  heartbeat?: number;
  credential_expires_at?: number | null;
  code?: string;
};
export type Session = {
  id: string;
  worker_id?: string;
  agent_id: string;
  external_id?: string;
  status: string;
  link?: string;
  checkpoint?: object;
  updated_at: number;
  tasks?: Task[];
};
export type Budget = {
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
};
export type Slot = {
  id: string;
  worker_id?: string;
  availability: string;
  capacity: number;
  active: number;
  available: number;
  queued: number;
  quota?: {
    remaining?: number;
    consumed?: number;
    unit: string;
    observed_at: number;
    expires_at: number;
    reference: string;
    expired: boolean;
  };
  usage?: Budget & { runs: number; reported: number; priced_runs: number };
};
export type Task = {
  due_at?: number;
  eta_at?: number;
  goal?: string;
  scope?: string;
  estimate?: Budget;
  plan_version?: number;
  superseded_by?: string;
  review_level?: string;
  criteria?: string;
  revision?: string;
  lead_id?: string;
  composite?: boolean;
  submissions?: {
    id: string;
    artifact: string;
    material: object;
    created_at: number;
  }[];
  id: string;
  title: string;
  agent_id: string;
  priority: number;
  session_id: string;
  status: string;
  worker_id?: string;
  updated_at: number;
  created_at: number;
  model?: string;
  reason?: string;
  prompt?: string;
  result?: { text: string; reported_by?: string; agent_id?: string };
  evidence?: string[];
  current_run?: string;
  session?: Session;
  runs?: Run[];
  dependencies?: Task[];
  approvals?: Approval[];
  writeback?: boolean;
  writebacks?: Action[];
  stage?: number;
  workflow_id?: string;
  source_json?: object;
  ownership: string;
  cursor: number;
  requester: string;
};
export type Run = {
  id: string;
  session_id: string;
  actor: string;
  status: string;
  attempt: number;
  dispatched_at: number;
  accepted_at?: number;
  started_at?: number;
  ended_at?: number;
  deadline: number;
  lease_until: number;
  evidence: string[];
  usage?: object;
  reason?: string;
};
export type AuditEvent = {
  seq: number;
  id: string;
  type: string;
  at: number;
  source: string;
  task_id?: string;
  session_id?: string;
  data: Record<string, unknown>;
  recipients: string[];
  received_at?: number;
};
export type Log = {
  seq: number;
  at: number;
  message: string;
  level: string;
  run_id: string;
};
export type Approval = {
  can_decide?: boolean;
  revision?: string;
  submission?: object;
  reviews?: object[];
  service?: string;
  id: string;
  task_id?: string;
  action_id?: string;
  status: string;
  kind: string;
  reason: string;
  title?: string;
  params?: object;
  created_at: number;
  decision?: string;
  decided_by?: string;
  operation?: string;
};
export type Usage = {
  agent_id: string;
  runs: number;
  reported: number;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
  priced_runs: number;
};
export type Overview = {
  checks: { connected: boolean; receipt: boolean; completed: boolean };
  as_of: number;
  tasks: Record<string, number>;
  counts: Record<string, number>;
  workers: Worker[];
  agents: Agent[];
  activity: AuditEvent[];
  recent: Task[];
  usage: Usage[];
  by_day: { day: string; created: number; succeeded: number }[];
  last_backup?: { file: string; at: number };
};
export type Operation = {
  description: string;
  write: boolean;
  required: string[];
  optional: string[];
  scopes: string[];
};
export type Spec = {
  name: string;
  auth: string[];
  protocol: string;
  status: string;
  requirements: Record<string, string[]>;
  operations: Record<string, Operation>;
  config_fields: string[];
  note: string;
  inbound: boolean;
  automatic_reply?: string;
  base_scopes: string[];
  library_scopes?: Record<string, string>;
};
export type Catalog = {
  agents: Record<
    string,
    {
      name: string;
      adapter: string;
      status: string;
      note: string;
      external_client: boolean;
      suggested_role?: AgentRole;
    }
  >;
  connections: Record<string, Spec>;
  oauth_callback: string;
  mcp_events: boolean;
};
export type Connection = Item & {
  identity?: string;
  provider: string;
  status: string;
  boundary: string;
  auth: string;
  config: {
    operations?: string[];
    channel?: string;
    route_agent?: string;
    reviewed_route?: { agent_id: string; lead_id: string; criteria: string };
    author_agent?: string;
    team?: string;
    issue_reviewer?: string;
    writeback?: boolean;
    domain?: string;
    file_access?: "selected" | "existing";
    oauth_use?: "interactive" | "agent";
    expected_identity?: string;
  };
  scopes: string[];
  diagnostic?: string;
  tested_at?: number;
  expires_at?: number;
  callback?: string;
};
export type ReplyReport = {
  action_id: string;
  connection_id: string;
  operation: string;
  at: number;
  state: "matched" | "different" | "unavailable";
  checks: Partial<Record<"object" | "target" | "author" | "text", boolean>>;
  detail?: string;
};
export type Action = {
  id: string;
  read_only?: boolean;
  grant_id?: string;
  task_id?: string;
  connection_id: string;
  status: string;
  operation: string;
  result?: object;
  error?: string;
  created_at: number;
  params?: object;
  reply_check?: {
    available: boolean;
    permission: string;
    reason?: string;
    last?: ReplyReport;
  };
};
export type Incoming = {
  decision?: string;
  decision_note?: string;
  decided_by?: string;
  first_action?: string;
  first_action_status?: string;
  first_action_check?: {
    state: string;
    first_activity?: {
      elapsed_to_check_ms?: number | null;
      session_to_activity_ms?: number | null;
      webhook_to_activity_ms?: number | null;
      approval_wait_seconds?: number | null;
    };
  };
  reply_action?: string;
  draft_reply?: string;
  reply_action_status?: string;
  reply_action_check?: { state: string };
  id: string;
  connection_id: string;
  task_id?: string;
  kind: string;
  source_json: object;
  summary: string;
  status: string;
  at: number;
};
export type Subscription = {
  id: string;
  protocol: "adc-events-v1" | "mcp-events";
  alert_provider?: string;
  task_filter?: string;
  verified_at?: number;
  url: string;
  agent_id: string;
  expires_at: number;
  status: string;
  last_success?: number;
  last_error?: string;
  types: string[];
};
export type Delivery = {
  id: string;
  subscription_id: string;
  event_id: string;
  task_id?: string;
  status: string;
  type: string;
  attempts: number;
  last_error?: string;
  delivered_at?: number;
  next_at: number;
};
export type Credential = {
  id: string;
  kind: string;
  label: string;
  subject: string;
  alternate_subject?: string | null;
  expires_at: number;
  last_used?: number;
  revoked_at?: number;
  scopes: string[];
};
