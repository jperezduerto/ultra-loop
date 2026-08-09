# Protocol and recovery

## State machine

Persist each run under `.ultra-loop/runs/<run-id>/` and keep it private by default. Persist each transition atomically with `scripts/run_state.py`. Write and inspect the transition artifact before changing state.

```text
INITIALIZING -> INTERROGATING -> SPECIFYING -> PLANNING
PLANNING -> CLARIFYING -> INTERROGATING -> SPECIFYING -> PLANNING
PLANNING -> EXECUTING -> CRITICIZING
CRITICIZING -> REVISING -> CRITICIZING
CRITICIZING -> INTEGRATING -> VERIFYING -> VERIFIED
any nonterminal state -> BLOCKED
```

The mandatory backward edges are `PLANNING -> CLARIFYING -> INTERROGATING` and `CRITICIZING -> REVISING -> CRITICIZING`. Do not skip them by silently guessing a planning input or accepting an unreviewed revision.

Use the state CLI from the skill directory:

```text
python scripts/run_state.py init --project-root <root> --task <task> --runtime <codex|claude> --models-json <json-object>
python scripts/run_state.py transition --run-dir <run-dir> --to <state> --reason <reason> [--artifact <relative-path>]
python scripts/run_state.py clarify --run-dir <run-dir> --packet <relative-path> --origin-stage <INTERROGATING|PLANNING> [--interrogator-context-id <id>] --fresh-context-recovery <strategy>
python scripts/run_state.py answer-clarification --run-dir <run-dir> --answer-artifact <relative-path> --answer-provenance <source>
python scripts/run_state.py validate --run-dir <run-dir>
```

## Lifecycle gates

| From | Advance only when |
|---|---|
| `INTERROGATING` | Broad read-only discovery is complete, no necessary question remains unanswered, and no `pending_clarification` exists. A necessary question stays in `INTERROGATING` with its authoritative pending record; it is not an advance condition. |
| `SPECIFYING` | The requirements version records What, Why, How, sources, acceptance evidence, and no remaining unknowns. |
| `PLANNING` | Dependencies, authority, ownership, critics, integration order, and verifiable gates are complete. |
| `EXECUTING` | Each bounded assignment has an owner, allowed inputs, deliverables, gates, evidence, and safety limits. |
| `CRITICIZING` | A fresh-context critic directly inspected the brief, artifact/diff/result, and raw evidence. |
| `INTEGRATING` | Every included artifact has a current `APPROVE` verdict. |
| `VERIFYING` | Integration is complete and every final gate can be run or proven. |

A critic approval is bound to the reviewed artifact and evidence version. Any change to either invalidates the approval; return the new version to a newly spawned critic before integration.

## Clarification loop

If the interrogator discovers a necessary user question before requirements are complete, write the packet first, then use `run_state.py clarify` with origin `INTERROGATING`. This atomically binds the packet identity, safe relative path, digest, origin stage, interrogator context identity when available, and a self-contained fresh-context recovery strategy in `status.json`. The lifecycle state remains `INTERROGATING`, but the durable pending record prevents forward transitions. Surface the question and wait.

When a planning dependency is unresolved, the orchestrator writes `clarifications/<id>.md` using the Clarification Packet schema and returns it through the supervisor to the interrogator. The interrogator first investigates allowed read-only sources. If a user decision remains necessary, the interrogator returns the question packet to the supervisor. The supervisor persists the packet by invoking `run_state.py clarify` with origin `PLANNING`; the atomic operation records the recovery fields and `PLANNING -> CLARIFYING`. It then surfaces the question to the user and waits for the user's answer while the run remains `CLARIFYING`.

After either kind of answer, write a run-relative answer artifact that labels its real or simulated source, then invoke `run_state.py answer-clarification` with explicit answer provenance. The operation verifies the unchanged packet digest, appends packet and answer identities and digests to clarification history, clears `pending_clarification`, and, for a planning-origin question, atomically records `CLARIFYING -> INTERROGATING`. The supervisor sends the recorded answer to the interrogator, the interrogator versions requirements.md, and the supervisor reactivates the orchestrator with that version. Repeat this relay until `Remaining unknowns` is empty. A surfaced question awaiting an answer is not `BLOCKED`; use terminal `BLOCKED` only when the user relay, required authority, or external dependency is concretely unavailable, and preserve diagnostic evidence.

## Criticism loop

Give the critic authoritative paths and versions, not only the worker's summary. `REVISE` returns specific gate failures to a worker and the worker emits a new immutable result/evidence version. For every new artifact or evidence version, spawn a new fresh critic context; never continue or reuse the prior critic context. Each approval covers one exact artifact and evidence version, and any later change invalidates it. After materially equivalent failures, the orchestrator must change strategy rather than repeat the same attempt. `BLOCKED` identifies the external dependency or missing authority and the smallest action that can resume work.

## Per-task ledger updates

Treat `tasks/<task-id>/ledger.json` as the authoritative task record. Write immutable result, evidence, and critic version artifacts first; atomically append their identifiers to the ledger second; atomically refresh the `result.md` or `critic.md` pointer last. Never reuse a version identifier or replace a prior history entry.

For every task transition, update and validate `state`, `owner`, `attempts`, `artifact_versions`, `evidence_versions`, `critic_verdict_history`, `revision_history`, `dependencies`, and `authoritative_integration_status`. Each verdict-history record identifies the critic context and the exact artifact and evidence version covered by each approval. Integration may reference only the approval record named by `authoritative_integration_status`.

## Recovery

On resume:

1. Run `run_state.py validate`.
2. If `pending_clarification` exists, verify its packet path, digest, origin stage, context identity, and recovery strategy before any other transition. Resume the named interrogator context when available. If the original interrogator context is unavailable, spawn a fresh interrogator with the recorded packet, requirements, answer artifact if present, and `fresh_context_recovery` strategy; never reconstruct the question from a summary.
3. Compare `manifest.json` with the detected runtime and recorded model policy.
4. For every task, validate `ledger.json`; its `state`, `owner`, `attempts`, `artifact_versions`, `evidence_versions`, `critic_verdict_history`, `revision_history`, `dependencies`, and `authoritative_integration_status`; every immutable path and digest; and the exact artifact and evidence version covered by each approval.
5. Identify the last transition whose artifact is complete and internally consistent.
6. Resume from that transition only. If consistency or ownership cannot be established, emit `BLOCKED` with the validation evidence.

Never infer a verified state from a prose summary or restart over unexamined partial work.
