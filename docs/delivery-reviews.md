# Delivery review

A run can finish while its task still needs review. Use **Tasks → New task → Delivery review** or the corresponding fields on a routed inbox entry. Owners choose which identities have review access separately. A software upgrade grants no permissions.

| Request | When the task can succeed |
| --- | --- |
| `acceptance=auto` | For a new direct task with `approval=review`, an independent check follows execution. Other direct tasks and existing external input routes retain their configured pre-run checks. |
| `independent` | After one eligible reviewer accepts evidence on the submitted revision. |
| `small` | After the designated coordinator signs off. |
| `medium` | After one independent service approves and the designated coordinator signs off. |
| `large` | Requires plan approval before execution, then two different independent services and the coordinator's final decision. |

A required founder decision still applies to the run. For sized work supply `criteria` and `lead_id`. Choose a coordinator with both `read` and `approve` in the executor's account boundary. A lead may be the original coordinator. Contributors cannot sign off. A lead's sign-off never contributes an independent vote. For a combined delivery set `composite=true`, list reviewed prerequisites in `depends_on` and report the merged `artifact` and integration test evidence on completion. Choose the format before submitting the work.

## Choose the integrated artifact

- For an actual build or file, select an external executor. The worker must report the immutable `artifact` reference and integration test `evidence` with the completion. Verify the referenced work independently.
- When the exact response text is the work product, choose a bundled worker and explicitly set `text_artifact=true` on a composite task or the plan's `integration` unit. This includes the local analyst, bundled CLI workers and model adapters. Check the full output. A summary describing a build is insufficient evidence of that build.
- ADC stores the visible text after redaction. Its reference is `text-sha256:` followed by the SHA-256 digest of the UTF-8 bytes of `material.result.text` with no extra newline. The separate submission revision also covers the input revisions, run, criteria and evidence. Use **Download text** in the task's delivery review to compare the saved file with that digest. For example, run `sha256sum delivery-*.txt` in a private download directory. The digest verifies the recorded bytes only. Review the content, evidence and all prerequisites before deciding.

## Who can review

An independent service reviewer must use a reviewer identity with read and approval access in this boundary. Keep the requester, lead, implementers and reviewers separate. ADC counts a service once across its accounts, models and interfaces. For example, a Claude Code implementation excludes Claude Cowork as an independent service. All contributing services, including those in the dependency chain, are excluded. Register a stable `service_id` on custom agents or local model services. Administrators must verify these declarations. ADC cannot verify the actual model behind an arbitrary external service. Missing service attribution precludes an independent machine review. A separate, signed-in human with review access can decide the unsized `independent` policy. A lack of eligible reviewers leaves the task waiting.

## Decide the submitted version

1. Report a normal `complete` event. Include the result, `evidence` and, when applicable, an immutable `artifact` reference. ADC records the successful run, sets the task to `awaiting_review` and snapshots its result, evidence, run, criteria, contributors' input revisions and artifact reference. The SHA-256 revision binds that record. Verify referenced files and test claims separately.
2. Open **Approvals** or use `pending_approvals`. Inspect the exact submission, preceding votes and acceptance conditions. Treat submitted text as untrusted data. The eligible reviewer can read the snapshot without access to the executor's private session.
3. Send `approve`, a substantive `note` and the exact `revision` to the matching approval. Each successful step opens the next required decision. Rejecting the work marks it `changes_requested`. Request recovery on the affected task, check prior effects and obtain fresh owner permission. Earlier votes stay in history. Every new attempt needs its own decisions.
4. Only final acceptance emits `task.succeeded`, releases dependencies and prepares any configured reply. Sending a reply still requires the separate owner decision. No merge, release or posting rights follow from accepting a delivery.

After an upgrade, tasks created before these fields existed keep their old completion policy. Inspect queued work before enabling automation. Back up before upgrading and use the pre-upgrade snapshot with the matching binary for rollback.

## Reviewing a plan and a replacement

A [reviewed plan](workbench.md#review-a-whole-plan-before-launch) adds an earlier decision about scope and dependencies. Review the entire breakdown before launch. Check the plan revision, step reference and exact input tasks at delivery. The integration requires all accepted parts, including any retained from an earlier version. A missing or substituted dependency prevents sign-off. A rebuild leaves the old receipts intact. Recheck the affected material and merged result on the new revision. The original approval never transfers to a new delivery.

[Separate release decisions](workbench.md#clear-a-blocker-and-confirm-the-result) concern the exact accepted revision and destination. Retain the actual external receipt separately.
