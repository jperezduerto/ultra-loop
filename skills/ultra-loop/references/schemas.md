# Artifact schemas

Use these positive templates verbatim as the output shape. Add detail beneath fields without renaming or dropping them.

## Contents

- Requirements Specification
- Clarification Packet
- Durable clarification state
- Implementation Plan
- Worker Result
- Critic Verdict
- Per-task durable ledger
- Final Verification

## Requirements Specification

```text
# Requirements Specification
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

`Remaining unknowns` must be empty before execution. Version every material change.

## Clarification Packet

```text
# Clarification Packet
- Missing input or decision:
- Why planning cannot safely proceed without it:
- What was already searched or inferred:
- Affected requirements and plan items:
- Exact answer shape needed:
- Question for the user:
- User answer:
- Answer provenance:
- Urgency or dependency order:
- Resolution and resulting requirements revision:
```

## Durable clarification state

`status.json` records at most one authoritative pending question. The packet and answer paths are safe run-relative paths, and their SHA-256 digests bind the ledger to immutable contents.

```json
{
  "pending_clarification": {
    "clarification_id": "q001",
    "clarify_transition_index": "<zero-based history index for PLANNING, null for INTERROGATING>",
    "packet": "clarifications/q001.md",
    "packet_sha256": "<sha256>",
    "origin_stage": "INTERROGATING | PLANNING",
    "interrogator_context_id": "<context-id-or-null>",
    "fresh_context_recovery": "<self-contained replacement-interrogator strategy>",
    "recorded_at": "<UTC ISO-8601>"
  },
  "clarification_history": [
    {
      "clarification_id": "q001",
      "clarify_transition_index": "<zero-based history index for PLANNING, null for INTERROGATING>",
      "packet": "clarifications/q001.md",
      "packet_sha256": "<sha256>",
      "origin_stage": "PLANNING",
      "interrogator_context_id": "<context-id-or-null>",
      "fresh_context_recovery": "<self-contained replacement-interrogator strategy>",
      "recorded_at": "<UTC ISO-8601>",
      "answer_artifact": "clarifications/q001-answer.md",
      "answer_sha256": "<sha256>",
      "answer_provenance": "<source and whether simulated>",
      "answer_transition_index": "<zero-based history index for PLANNING, null for INTERROGATING>",
      "resolved_at": "<UTC ISO-8601>"
    }
  ]
}
```

While unanswered, `pending_clarification` prevents forward lifecycle transitions. Planning-origin indices bind the record to the exact packet and answer transitions in `history`; their artifacts and timestamps must match and be consecutive. Interrogation-origin indices are `null` because that clarification never changes lifecycle state. Unbound, duplicated, reordered, or mismatched clarification edges are corrupt. `answer-clarification` atomically appends the bound packet, answer, and provenance to `clarification_history`, clears `pending_clarification`, and returns a planning-origin question from `CLARIFYING` to `INTERROGATING`. An interrogation-origin question remains in `INTERROGATING` throughout.

## Implementation Plan

```text
# Implementation Plan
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

Each task brief records its task identifier and objective, requirements and plan references, exact ownership boundaries, dependencies and allowed inputs, deliverables, acceptance gates, required verification evidence, and safety and authorization limits.

## Worker Result

```text
# Worker Result
- Task identifier:
- State:
- Owner:
- Attempt:
- Requirements and plan versions:
- Produced deliverables and artifact versions:
- Raw verification evidence:
- Acceptance gate results:
- Known limitations:
- Deviations:
- Dependencies discovered:
- Integration notes:
```

Do not use `complete`, `implementation-complete`, or another approval-like state without the evidence and critic gate that authorizes it.

## Critic Verdict

```text
# Critic Verdict
- Critic identifier:
- Task identifier:
- Requirements and plan versions:
- Reviewed artifact and evidence version:
- Direct artifact and evidence inspection performed:
- Findings by acceptance gate:
- Verdict: APPROVE | REVISE | BLOCKED
- Required revisions or blocker:
```

Record exactly one verdict. `APPROVE` is valid only for the named artifact and evidence version.

## Per-task durable ledger

Use these paths inside the run directory:

- Authoritative ledger: `tasks/<task-id>/ledger.json`
- immutable version artifacts: `tasks/<task-id>/results/<result-version>.md`
- Immutable evidence directories: `tasks/<task-id>/evidence/<evidence-version>/`
- Immutable critic records: `tasks/<task-id>/critics/<critic-record-id>.md`
- Current-result pointer: `tasks/<task-id>/result.md`
- Current-critic pointer: `tasks/<task-id>/critic.md`

Treat `result.md` and `critic.md` as atomic pointer files containing only the selected version identifier, relative immutable path, and digest. Never overwrite a version artifact. Write the immutable artifact first, atomically append its record to `ledger.json`, then atomically refresh the corresponding pointer. The ledger is authoritative when a pointer, summary, or agent message disagrees.

```json
{
  "task_id": "<task-id>",
  "state": "<state>",
  "owner": "<agent-id>",
  "attempts": [
    {
      "attempt": 1,
      "worker_context_id": "<context-id>",
      "result_version": "r001",
      "evidence_version": "e001"
    }
  ],
  "artifact_versions": ["r001"],
  "evidence_versions": ["e001"],
  "critic_verdict_history": [
    {
      "critic_record_id": "c001",
      "critic_context_id": "<fresh-context-id>",
      "artifact_version": "r001",
      "evidence_version": "e001",
      "verdict": "APPROVE"
    }
  ],
  "revision_history": [
    {
      "from": null,
      "to": "r001",
      "reason": "initial result"
    }
  ],
  "dependencies": [],
  "authoritative_integration_status": {
    "status": "APPROVED_NOT_INTEGRATED",
    "artifact_version": "r001",
    "evidence_version": "e001",
    "approval_record_id": "c001"
  }
}
```

For every revised result or evidence version, append a new attempt or revision, spawn a new critic context, append a new critic verdict record, and update integration status only after that verdict. Preserve all prior versions and histories.

## Final Verification

```text
# Final Verification
- Requirements version:
- Manifest and model-selection record:
- Integrated artifact versions:
- Current independent critic approvals:
- Acceptance criteria and final gate results:
- Raw verification evidence:
- Cleanup and recovery status:
- Completed work:
- Incomplete gates:
- Exact blockers and evidence:
- Smallest action needed to resume:
- Terminal verdict: VERIFIED | BLOCKED
```

Terminal verdict: `VERIFIED` or `BLOCKED`. Use `VERIFIED` only when every explicit requirement and acceptance gate passes. Use `BLOCKED` with concrete evidence whenever required verification or authority remains unavailable.
