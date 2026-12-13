# Working with the project desk

Open **Workbench** in a project. Its queue, plans, follow-ups, daily view and capacity records refer to that project. Opening a view reads ADC's local evidence. It does not contact a provider, submit a task or send a message.

## Check the queue

- **Running** requires a recorded start, a live attempt and a valid lease before the attempt deadline. Check the bound session separately. A client can report a start before supplying a checkpoint or provider session. A running label on an upstream issue alone cannot establish a start.
- **Attention** combines overdue open tasks and open tasks at priority 10. A task in both categories appears once. Inspect prerequisites, the latest log, attempt and result from its row.
- **Watching** and **Changes** use the signed-in user's own cursor. Marking changes read leaves event acknowledgments untouched. If a delivery is replaced, the original watch receives a link to the new task. Choose whether to watch that task separately.
- **Capacity** shows queue depth, live slots, recorded use and optional observations of remaining allowance or consumption. Multiple executors on one worker share its slots. Do not add the same worker's capacity twice. A worker must report a current login for a CLI slot. Activity from an external client is evidence of contact only. A manual sample records the unit, reference, observation and expiry. It is neither a provider feed nor an enforced spending limit. Leave missing data unknown.

For a Linear task, inspect the original issue and most recent evidence. An interactive owner can bind a successful `issue.read` from the same project and account boundary to an unlinked task. An owner can also use a successful `issue.create` action after a matching [creation check](integrations/linear.md#review-a-proposed-issue). Keep the original grant active. If the approved draft named a task, link its creation only there. ADC preserves the issue and connection. A creation check verifies the contents at the recorded time. For current state, use a separate authorized issue read or a signed status update. An old observation (one hour), missing upstream coverage or an unbound session needs another check. An upstream change never starts a worker by itself.

## Compare the goal and plan the work

When the intended outcome is known, enter a goal and scope. Compare current tasks in the same account boundary. ADC checks normalized goal equality and exact titles with SQLite's case-insensitive comparison. It does not infer semantic similarity. Use an existing task where appropriate. To proceed with distinct work, identify every match in `distinct_tasks` and explain the difference in `overlap_note`. The comparison runs again in the dispatch transaction. A continuation can exclude its own session. Direct requests without a goal retain the previous behavior.

Keep the formal due date (`due_at`) separate from the forecast (`eta_at`) and the execution timeout. Dates are Unix seconds. An optional `estimate` can include `input_tokens`, `output_tokens` and `cost_usd`. To reschedule an open task, send the current `plan_version`, a note and just the fields to change. An explicit null clears the field. Refresh after a conflict.

## Review a whole plan before launch

1. From **Plans**, provide a goal, scope, title, a separate review coordinator and 2–20 parts. Give each part its own reference, title, executor, instructions and acceptance criteria. A part can depend only on earlier references. Reserve `integration` for the complete result. It depends on **all** parts and has its own executor and acceptance criteria.
2. The appointed coordinator inspects the entire proposal with a private credential carrying `read` and `approve`. Compare the scope, account, dependencies, per-part evidence and integration check. Only that coordinator can decide the `work_plan` gate on its exact revision. The proposer and implementers cannot fill that role.
3. Approval leaves zero tasks. The original proposer launches the accepted revision explicitly. ADC rechecks assignments and goal overlap, then creates all steps in one transaction. Replaying launch returns the same steps. If circumstances changed, withdraw the unlaunched plan and submit a new version.
4. Each task still has its own pre-run policy and [delivery review](delivery-reviews.md). Check every input and the merged artifact. A returned submission keeps dependent work blocked. Service independence includes services used by prerequisite tasks.
5. If integration fails or is returned, select the affected part (or integration alone), explain the defect and propose a rebuild. ADC retains unaffected accepted inputs, replaces the affected part and its downstream steps, and always integrates again. A new plan decision and explicit launch are required. Each replacement needs owner authorization before starting. Reconcile side effects, outside dependencies, active blockers and outstanding release permissions first. History and usage retain previous attempts. Only current versions count toward current work.

### Example request

Replace the illustrative agent IDs with eligible identities in a disposable project. This example requires an external integration executor able to report an actual build reference. For a text deliverable such as a reviewed report, select a bundled integration worker and [choose the final text](delivery-reviews.md#choose-the-integrated-artifact) explicitly in the plan. On the API, include `"text_artifact": true` inside `integration`. Submit to `POST /plans` under the [project prefix](api.md#project-routes). Use a stable request ID for retries.

```json
{
  "request_id": "resume-01",
  "title": "Continue a saved exercise",
  "goal": "Open the last saved question after signing in again",
  "scope": "Practice dataset only",
  "lead_id": "agent_lead",
  "parts": [
    {
      "ref": "store", "title": "Save progress", "agent_id": "agent_a",
      "prompt": "Save the current question for one sample user.",
      "criteria": "Read back question 3 for that user."
    },
    {
      "ref": "screen", "title": "Restore the view", "agent_id": "agent_b",
      "requires": ["store"],
      "prompt": "Reopen the saved exercise.",
      "criteria": "Show question 3 and preserve its earlier answers."
    }
  ],
  "integration": {
    "agent_id": "agent_b",
    "prompt": "Check a complete sign-out and return.",
    "criteria": "Verify both steps on the same build and confirm that a second sample user sees no saved answers.",
    "acceptance": "large"
  }
}
```

For large integration, arrange two eligible independent services and a final coordinator review before starting. The plan does not create reviewer credentials. Use `GET /plans/{id}` to inspect steps and their `retained` and `superseded_by` fields.

## Keep a complex reply on its original thread

For a routed Slack, Linear or GitHub request with writeback enabled, opt in **before the first claim**. An interactive owner prepares the understanding, then the plan (responsibilities, dependencies and next step). Each write requires separate approval and [readback](reply-verification.md) on the original object with the original identity. The task waits until both match. An unsent generic first activity may be replaced where eligible. Reconcile an uncertain write before doing anything else.

After successful delivery, prepare the final reply against the current run and applicable revision. Include the review outcome and any remaining work. Approve and read back this reply separately. The first two messages do not confirm delivery. This procedure does not guarantee a response time. Measure the provider-visible time, including time spent waiting for permission, in an authorized sandbox.

## Plan an existing request

1. In **Connections → Inbox** review a signed request, its sender and intent. Route it manually to the intended integration executor, select **Request a reply on the original thread** and provide your understanding. Approve that specific response and verify it against the original object. For simple questions, use a direct reply instead.
2. If you need a tracking issue, resolve candidates, have the author submit the approved proposal, then check and link its receipt before proposing a plan. Issue creation is optional and never automatic.
3. Choose **Plan this request** on the task. The request must be unstarted with its own session, no workflow or dependencies and no second reply yet. Keep the original executor, model, review commitments and acceptance criteria. Describe each part, the integration and the exact proposed second reply. An eligible coordinator reviews the plan revision independently.
4. Launch once. The original task becomes the integration step and keeps its session. The reviewed instructions replace its execution prompt. The initial message remains in the inbox. Previous pending execution decisions are withdrawn. Inspect each new owner gate, approve the plan reply and verify it. A claim still requires its own decision, the root decision, verified understanding and plan, and all applicable dependencies.
5. Check every required delivery review, then send and verify the final response on the same thread. A returned integration can use a revised plan with fresh decisions and a new plan reply. It retains the first acknowledgment. Inspect the link from the previous integration to its replacement before confirming the result.

A source stop or authorized cancellation withdraws pending proposals and stops open parts on the current linked plan. Wait for active workers to confirm. Previously completed work and already sent messages are historical evidence. An uncertain external action requires reconciliation.

## Clear a blocker and confirm the result

- Record the reason, impact, prior attempt, resolver, entry point and clearance condition. Designate an eligible coordinator. An internal hold pauses new claims or recovery requests. An existing attempt may still be running. Use the normal cancellation flow to stop it.
- Supply clearance evidence. The designated lead examines the latest observed attempt and session and verifies the current observation. An owner override is an explicit, recorded choice. A changed observation requires a fresh check. Verification never retries work. If recovery is needed, use the normal owner-approved recovery path once.
- Check the original requester's receipt for the current success event or the matching final provider readback. Close the item after verification. An unrelated event, progress reply or earlier attempt cannot confirm the delivery.
- An owner can create a private access action or a review reminder for a specific delivery. Close or withdraw it explicitly. Priority and lateness never create these personal items. A reminder grants no permissions.

An interactive owner can separately allow, deny or revoke a **merge**, **publication** or **send** for an accepted revision and exact target. Include the last decision ID when changing it. These are audit records. They run no command, enforce no external repository policy and never authorize connector writes. Use the appropriate external controls and verify effects separately.

## Preview the local day

Choose an IANA time zone. Each category counts tasks once, even with retries. A task may be in several categories. Compare planned work, actual starts, successful runs, accepted deliveries, late or risky commitments, unconfirmed results, outstanding reviews, active blockers and tomorrow's work including carryover. Inspect each day's attempts before escalating.

An optional channel report requires a verified Slack identity pinned to a project channel with `message.post` and `messages.list`. Preview the exact channel and text. The report includes only counts for that connection's account boundary, date and zone. Titles, logs, task bodies and private reminders stay local. Submitting the fingerprint requests a separate owner decision. The approved text is a snapshot. Check the readback and any existing receipt before considering another request. There is no automatic daily send.

See [independent checks](acceptance.md#workbench-checks), [REST routes](api.md#project-routes) and [MCP tools](mcp.md#tool-reference).
