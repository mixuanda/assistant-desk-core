# Assistant Desk Core

**Connect the AI agents you already use. Build and operate your AI-native company.**

Assistant Desk Core (ADC) is a self-hosted control plane for solo founders, AI-native startups and small teams. Register independent agents, assign work, review sensitive actions and follow a result back to the worker and session that produced it. Run it on one Linux machine or connect additional outbound-only workers.

This branch contains the **0.15.0rc4** preview. Read the [changelog](CHANGELOG.md) and [receipt policy](docs/initial-receipts.md) before testing in a separate installation.

**[0.14.0](https://github.com/mixuanda/assistant-desk-core/tree/v0.14.0)** runs on a single private Linux control plane. The dashboard, local analysis worker, remote worker protocol, REST API and MCP gateway run without a vendor account. Start with [Docker](#start-locally) or [install the wheel](docs/installation.md#install-a-prebuilt-wheel). Check the [compatibility matrix](docs/compatibility.md) for the exact platform and provider evidence.

![ADC dashboard with two agents, an online worker and a pending approval](docs/images/overview.png)

*Dashboard from an isolated installation with synthetic work.*

## Start locally

With Docker and the Compose plugin, run these commands from the repository root.

```sh
docker compose up --build -d
docker compose exec adc cat /var/lib/adc/setup-code
```

Open [http://127.0.0.1:8787](http://127.0.0.1:8787) on the same machine. Use the code once to create a local administrator and a project. Do not paste it into chat, a ticket or a log.

1. Select **Add a worker** and create a managed worker.
2. Select **Register an agent** and register the local text analyst.
3. Dispatch a short text sample. Inspect the result, input digest, task history and execution receipts.
4. Choose **Continue** to process another sample with the same session. The turn count and cumulative word count should advance.

The text analyst is an offline reference executor. To use your own Codex CLI, Claude Code or Antigravity profile, pair a [dedicated signed-in worker](docs/workers.md#cli-clients). For AI inference, use a [self-hosted model](docs/local-model.md) or an independently authorized API, CLI, MCP or REST client. A personal subscription grants only the capabilities made available by that client.

To delegate from an existing client, choose **Agents → Add coordinator**. Register [Dot, Duet, Work or Gemini](docs/agents.md#add-a-coordinator) separately from the executors. Use [one personal MCP endpoint](docs/personal-mcp.md) for ChatGPT, Dot, Claude Cowork and Duet. Keep the dashboard private. Choose a separate grant for each coordinator or explicitly approve a pair on a shared vendor connection. Confirm each client's actual access, send a targeted probe and trace a delegated task through the executor's result and the coordinator's acknowledgment.

To [send Dot or Duet a note](docs/alerts.md), open **Agent alerts** as owner. Choose who receives personal approvals, blockers and completions. Each app can check its own pending alerts. Supported clients can subscribe to signed hints. Confirm background access and notifications in the original app.

Connect [Gemini Agent on Gemini Team](docs/gemini.md) through its own organization gateway. Bind one offline text executor and enable owner notes and task reminders in **Agent alerts**. Verify scheduled checks and phone notifications in Gemini Team.

Connect [Google Workspace](docs/integrations/google.md) under **Connections → Workspace**. Authorize Gmail, Drive, Calendar, Docs and Sheets operations per account. Keep personal AI sign-in and organization access separate. Use a standard Google web client for owner actions and a dedicated AI client for approved agent tools. Check a test tenant before enabling any workflow. [Microsoft Graph](docs/integrations/microsoft.md) support is experimental.

[Quick start](docs/quick-start.md) · [Installation](docs/installation.md) · [Choose a network layout](docs/networking.md) · [Configuration](docs/configuration.md) · [Operator guide for AI assistants](docs/ai-setup.md)

## Organization deployments

Use **[Enterprise](docs/enterprise.md)** to inspect organization connections and evidence, prepare disabled roles and check independent review coverage. Review operation and scope changes on a verified Google Workspace or Microsoft 365 owner connection before granting fresh consent. Pilot projects block writes. A standard project requires a separate owner approval for each write.

Run a private, isolated pilot project to compare source records without queuing work. Begin with one explicitly released, new read-only request. Verify its original coordinator, pre-run owner gate, reviewed delivery, receipt and durable return before expanding the scope. The source-specific adapter and credentials stay with the operator.

## How work moves

- A local owner creates a project, grants project roles and binds agents to accounts and execution methods.
- Manual tasks and staged workflows share one durable queue. Automatic routing is off by default.
- Use the [Workbench](docs/workbench.md) to compare goals, review a plan before launching its parts, track the integrated delivery and follow unresolved work through to receipt.
- A worker or external agent reserves a task, acknowledges it, starts execution, renews a lease and reports evidence. An open terminal or webhook response cannot complete a task.
- Execution, event receipts and third-party replies have separate records. External writes require an owner decision in the dashboard.
- A transactional event ledger backs live inbox notifications, polling, [MCP Events](docs/mcp-events.md) and signed outbound subscriptions. Restore into an isolated directory before resuming execution.

## Before relying on a deployment

Open **Settings → Maintenance**, choose **Back up now**, then **Verify restore**. ADC checks a disposable, fenced copy without starting another scheduler. Review worker sign-ins, pairing expirations, active runs and pending decisions there or run `adc status` as the service user. Keep [an encrypted off-host snapshot and a separate recovery key](docs/backup.md).

## Documentation

| Goal | Guides |
| --- | --- |
| Deploy and administer | [Install on Docker, a host or VPS](docs/installation.md) · [Configure the instance](docs/configuration.md) · [Tailscale and public endpoints](docs/networking.md) · [Workers and CLI adapters](docs/workers.md) |
| Connect clients | [Agent-by-agent setup](docs/agents.md) · [Local model server](docs/local-model.md) · [Personal MCP](docs/personal-mcp.md) · [Organization pairing](docs/organization-mcp.md) · [Gemini Team](docs/gemini.md) · [MCP setup and reference](docs/mcp.md) · [Optional Cloudflare Tunnel and Access](docs/cloudflare.md) |
| Grant tool access | [Delegate exact operations to agents](docs/tools.md) |
| Connect work tools | [Verify original replies](docs/reply-verification.md) · [Slack](docs/integrations/slack.md) · [Linear](docs/integrations/linear.md) · [Google Workspace](docs/integrations/google.md) · [GitHub](docs/integrations/github.md) · [Microsoft](docs/integrations/microsoft.md) |
| Build extensions | [Architecture](docs/architecture.md) · [Delivery reviews](docs/delivery-reviews.md) · [REST reference](docs/api.md) · [Events and bidirectional delivery](docs/events.md) · [Adapter developer guide](docs/adapters.md) |
| Operate safely | [Security](SECURITY.md) · [Troubleshooting](docs/troubleshooting.md) · [Backup and restore](docs/backup.md) · [Upgrade and migration](docs/migration.md) |
| Evaluate readiness | [Compatibility](docs/compatibility.md) · [Acceptance](docs/acceptance.md) · [Migration coverage](docs/coverage.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) |

## Development

The modular Python service uses FastAPI, SQLite in WAL mode and encrypted connector credentials. A React and TypeScript dashboard ships as local static files. Install Python 3.12, uv, and Node.js 24 with npm.

```sh
uv sync --locked
npm --prefix dashboard ci --ignore-scripts
npm --prefix dashboard run build
uv run adc serve
```

Read [Contributing](CONTRIBUTING.md) for the focused checks, synthetic fixture policy and release review. Repository documentation, code comments and contributions use English.

## License

Assistant Desk Core is released under the [MIT License](LICENSE). Third-party software retains its [own licenses](docs/dependencies.md).
