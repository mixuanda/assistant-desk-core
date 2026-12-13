# First run

Start with a disposable project. This path requires no external account, domain, cloud vendor, or MCP client.

## Start and register

1. Use [Docker or the native installation](installation.md). Read the setup code from the server's private data directory.
2. Open the configured origin. Enter the code, local administrator name, a unique password of at least 12 characters and a project name. The setup file is consumed on success. The first user owns the first project and administers this installation.
3. If your host [prepared executors](configuration.md#prepare-workers-before-the-first-sign-in), verify the existing worker and agent before adding anything. Otherwise open **Setup guide**. Add a worker named `Local worker`, select **Managed by this server** and keep one concurrent slot. Wait for **Online** and inspect its system, CPU and storage report.
4. Register an agent named `Text analyst` with provider **Local text analyst**, account label `local`, personal boundary, role `executor`, the worker from step 3 and capability `text-analysis`. Keep read, inbox and execute enabled.
5. Skip the optional tools step. Choose **Run a check**. Inspect the task result and the four timestamps. The managed worker must actually return the result. An external agent instead receives an inbox probe that requires acknowledgment.

## Dispatch and resume

1. Choose **New task**. Assign the text analyst, use `Count a sample` as the title and `blue blue sky` as instructions. Leave approval on project policy.
2. The completed result should report three words, two instances of `blue` and a SHA-256 digest. Check the task ID, worker, agent and session. A cost of **Unknown** is expected for this adapter.
3. Select **Continue** on that task. Submit `again`. Confirm the same session ID, a new task ID, turn 2 and a cumulative count of four words.
4. Select **Handoff** and choose another agent in the same boundary. Alternatively add a dependent stage to a new task. The next executor receives the preceding result as untrusted input only after the dependency succeeds.
5. Try **Founder decision** on a new local task. Inspect the request in **Approvals**, record a reason and approve or reject. No execution should start before approval.
6. Turn on automation in **Settings → Edit policy** only after inspecting routes and grants. For automatic dispatch, provide a capability and boundary. Explicit manual assignment remains available.

## Connect the first real agent

- For self-hosted inference, [connect a local model server](local-model.md) to a paired node.
- For a local vendor CLI, [pair a dedicated worker](workers.md). Start with a disposable, read-only workspace.
- For an existing client that will delegate work, [add a coordinator](agents.md#add-a-coordinator), then use [MCP](mcp.md) or [REST](api.md). An external executor can register separately with execute permission.
- For an office integration, start with one read operation. Verify the **actual account** before adding any write permission. Use [compatibility](compatibility.md) to select a guide.

## Stop and return

`docker compose stop` retains the named volume. Use `docker compose start` to return. For a native service, stop with Ctrl+C and restart with the same `ADC_HOME` and key. Never run two control planes on the same state directory. [Back up](backup.md) before an upgrade.
