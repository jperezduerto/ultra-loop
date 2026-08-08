# Artifact schemas

Use these positive templates verbatim as the output shape. Add detail beneath fields without renaming or dropping them.

## Contents

- Requirements Specification
- Clarification Packet
- Implementation Plan
- Worker Result
- Critic Verdict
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
- Urgency or dependency order:
- Resolution and resulting requirements revision:
```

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
