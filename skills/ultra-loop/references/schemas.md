# Artifact schemas

These are executable contracts enforced by `scripts/run_state.py`. Markdown fields are ordered, occur exactly once, and have non-empty single-line values. JSON objects are closed: unknown or missing fields are invalid. All paths are canonical safe run-relative paths; all digests are lowercase SHA-256 over exact persisted bytes. Durable JSON uses `schema_version: 1`; legacy, unversioned, and other versions require an explicit external migration and are never interpreted as version 1.

## Requirements Specification

```text
# Requirements Specification
- Requirements revision: req-001
- Task identity and requested outcome:
- User context and motivation:
- What must be delivered:
- Why each deliverable matters:
- Expected implementation or delivery approach:
- In-scope and out-of-scope boundaries:
- Constraints and prohibited actions:
- Authorization and permission boundaries:
- Dependencies and environmental assumptions:
- Acceptance criteria and completion evidence:
- Risks and mitigations:
- Resolved questions and source of each answer:
- Remaining unknowns: []
- Revision history:
```

`Remaining unknowns` must equal `[]` before `PLANNING`. Change the revision identifier for every material change.

## Clarification Packet and Answer

Clarifications are machine-readable JSON, not free-form Markdown. A packet must be exactly `clarifications/<clarification-id>.json`:

```json
{
  "schema_version": 1,
  "clarification_id": "q001",
  "missing_input": "<non-empty>",
  "why_blocked": "<non-empty>",
  "searched": ["<source>"],
  "affected_requirements": ["<requirements item>"],
  "affected_plan_items": ["<plan item>"],
  "answer_shape": "<non-empty exact answer shape>",
  "question": "<non-empty question>",
  "urgency": "<non-empty dependency order>",
  "resolution": null,
  "resulting_requirements": null
}
```

After the interrogator writes a complete new requirements revision, the answer at `clarifications/<clarification-id>-answer.json` binds that exact revision, path, and digest:

```json
{
  "schema_version": 1,
  "clarification_id": "q001",
  "answer": "<non-empty answer>",
  "provenance": "<exact value passed to answer-clarification>",
  "requirements": {
    "revision": "req-002",
    "path": "requirements.md",
    "sha256": "<sha256>"
  }
}
```

For planning-origin packets, `missing_input` must identify the material decision or user-only action; `why_blocked` must state why the issue passes the material-stopper test and the impact of guessing or delay; `searched` must include both sources inspected and attempted alternatives with outcomes; and `answer_shape` must present bounded options, consequences, and the recommended default. This makes the existing schema decision-ready without breaking durable schema version 1. Interrogation-origin packets may have no attempted alternative, but must still explain why the answer is material. Blank values, extra fields, wrong directories, packet-as-answer substitutions, duplicate/spoofed fields, and stale requirements bindings are invalid.

## Durable clarification state

`status.json` has `schema_version`, monotonic `revision`, `state`, `history`, `pending_clarification`, and `clarification_history`. A pending record binds packet path/digest, origin, context, recovery strategy, timestamp, and the exact lifecycle index. A resolved record additionally binds the canonical answer path/digest/provenance and resulting requirements revision/path/digest. Planning cannot resume until that requirements binding validates.

The exact durable field names include `clarification_id`, `packet_sha256`, `origin_stage`, `interrogator_context_id`, `fresh_context_recovery`, and, after resolution, `answer_provenance`.

## Implementation Plan

```text
# Implementation Plan
- Plan revision: plan-001
- End-to-end strategy:
- Task dependency graph:
- Worker count and concurrency schedule:
- Ownership map:
- Per-task briefs and critic assignments:
- Integration order:
- Validation strategy:
- Rollback, recovery, and cleanup strategy where relevant:
- Final verification gates:
```

## Task Brief

```text
# Task Brief
- Task identifier:
- Owner:
- Worker context ID:
- Objective:
- Requirements and plan references:
- Exact ownership boundaries:
- Dependencies and allowed inputs:
- Deliverables:
- Acceptance gates:
- Required verification evidence:
- Safety and authorization limits:
```

Create the executable assignment with `run_state.py task-create --task-json <closed-json-object>`. The JSON supplies `schema_version`, `task_id`, `owner`, `worker_context_id`, canonical `brief`, `requirements_revision`, `plan_revision`, `dependencies`, `ownership`, `acceptance_gates`, `evidence_requirements`, and `safety_limits`.

## Worker Result

```text
# Worker Result
- Task identifier:
- State: READY_FOR_CRITIC
- Owner:
- Worker context ID:
- Attempt:
- Requirements revision:
- Plan revision:
- Produced deliverables:
- Acceptance gate results:
- Known limitations:
- Deviations:
- Dependencies discovered:
- Integration notes:
```

Record it with `task-result`. The immutable version artifacts live at `tasks/<task-id>/results/<result-version>.md`. Immutable evidence directories live at `tasks/<task-id>/evidence/<evidence-version>/`; each ledger record contains the canonical sorted file manifest plus its tree SHA-256. Never overwrite a version artifact or evidence file after recording it.

## Critic Verdict

```text
# Critic Verdict
- Critic record ID:
- Critic context ID:
- Task identifier:
- Requirements revision:
- Plan revision:
- Artifact version:
- Artifact SHA-256:
- Evidence version:
- Evidence tree SHA-256:
- Direct artifact and evidence inspection performed: yes
- Findings by acceptance gate:
- Verdict: APPROVE | REVISE | BLOCKED
- Required revisions or blocker:
```

Immutable critic records live at `tasks/<task-id>/critics/<critic-record-id>.md`. The critic context must differ from every worker context and every earlier critic context. `APPROVE` is valid only for the exact artifact digest and evidence-tree digest named in the record.

## Per-task durable ledger

The authoritative ledger is `tasks/<task-id>/ledger.json`. The following compatibility projection names the design's original recovery fields; it is a field map for protocol readers, not a valid closed executable ledger by itself:

```json
{
  "task_id": "task-1",
  "state": "APPROVED",
  "owner": "worker-1",
  "attempts": [{"attempt": 1, "worker_context_id": "worker-context-1", "result_version": "r001", "evidence_version": "e001"}],
  "artifact_versions": ["r001"],
  "evidence_versions": ["e001"],
  "critic_verdict_history": [{"critic_record_id": "c001", "critic_context_id": "critic-context-1", "artifact_version": "r001", "evidence_version": "e001", "verdict": "APPROVE"}],
  "revision_history": [{"from": null, "to": "r001", "reason": "initial result"}],
  "dependencies": [],
  "authoritative_integration_status": {"status": "APPROVED_NOT_INTEGRATED", "artifact_version": "r001", "evidence_version": "e001", "approval_record_id": "c001"}
}
```

### Executable closed ledger

The helper requires the expanded digest-bearing object below. `tasks/<task-id>/result.md` and `tasks/<task-id>/critic.md` are derived atomic pointer files containing a closed JSON object with the selected version or record identifier, canonical immutable path, and SHA-256. The ledger is authoritative when a pointer, summary, or message disagrees. If pointer publication is interrupted after the ledger commit, an exact command retry or `run_state.py repair` reconstructs the pointer without adding another event; conflicting content is rejected.

```json
{
  "schema_version": 1,
  "revision": 2,
  "task_id": "task-1",
  "state": "APPROVED",
  "owner": "worker-1",
  "worker_context_id": "worker-context-1",
  "brief": {"path": "tasks/task-1/brief.md", "sha256": "<sha256>"},
  "requirements": {"revision": "req-001", "path": "requirements.md", "sha256": "<sha256>"},
  "plan": {"revision": "plan-001", "path": "plan.md", "sha256": "<sha256>"},
  "dependencies": [],
  "ownership": ["output.txt"],
  "acceptance_gates": ["tests pass"],
  "evidence_requirements": ["raw test output"],
  "safety_limits": ["authorized fixture only"],
  "attempts": [{"attempt": 1, "worker_context_id": "worker-context-1", "result_version": "r001", "evidence_version": "e001", "recorded_at": "<UTC>"}],
  "artifact_versions": [{"version": "r001", "path": "tasks/task-1/results/r001.md", "sha256": "<sha256>", "recorded_at": "<UTC>"}],
  "evidence_versions": [{"version": "e001", "path": "tasks/task-1/evidence/e001", "tree_sha256": "<sha256>", "files": [{"path": "test-output.txt", "sha256": "<sha256>", "size": 5}], "recorded_at": "<UTC>"}],
  "critic_verdict_history": [{"record_id": "c001", "path": "tasks/task-1/critics/c001.md", "sha256": "<sha256>", "critic_context_id": "critic-context-1", "artifact_version": "r001", "artifact_sha256": "<sha256>", "evidence_version": "e001", "evidence_tree_sha256": "<sha256>", "verdict": "APPROVE", "recorded_at": "<UTC>"}],
  "revision_history": [{"from": null, "to": null, "reason": "assignment created", "at": "<UTC>"}, {"from": null, "to": "r001", "reason": "initial result", "at": "<UTC>"}],
  "authoritative_integration_status": {"status": "APPROVED_NOT_INTEGRATED", "artifact_version": "r001", "evidence_version": "e001", "approval_record_id": "c001"}
}
```

Every new result/evidence pair invalidates integration authority. A new fresh critic record must approve the new exact digests before `task-integrate` can set status to `INTEGRATED`.

The task state is derived, not free-form: no result is `ASSIGNED`; a current result without a current verdict is `RESULT_READY`; the current verdict derives `APPROVED`, `REVISE`, or `BLOCKED`; and a valid integration event derives `INTEGRATED`. Revision is exactly the count of result, critic, and integration events. The assignment owner/context in the brief, every result owner/context/attempt, immutable version sequence, revision history, and integration binding must all agree.

## Final Verification

```text
# Final Verification
- Requirements revision:
- Requirements path: requirements.md
- Requirements SHA-256:
- Plan revision:
- Plan path: plan.md
- Plan SHA-256:
- Integrated task records: <canonical JSON object keyed by task id>
- Acceptance criteria and final gate results: PASS
- Raw verification evidence:
- Cleanup and recovery status: PASS
- Completed work:
- Incomplete gates: []
- Exact blockers and evidence: []
- Smallest action needed to resume: none
- Terminal verdict: VERIFIED | BLOCKED
```

For `VERIFIED`, integrated task records must exactly cover every task's current artifact, evidence tree, approval record, and critic-record digests; every task must be `INTEGRATED`; all gates must be `PASS`; incomplete gates and blockers must be `[]`. For `BLOCKED`, incomplete gates and concrete blocker evidence must both be non-empty. Terminal verdict: `VERIFIED` or `BLOCKED`.
