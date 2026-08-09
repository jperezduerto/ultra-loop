# Protocol and recovery

## State machine

Persist each run under `.ultra-loop/runs/<run-id>/`; `runs/` is excluded from Git by default but is not encrypted or an access-control boundary. Persist each transition atomically with `scripts/run_state.py`. The helper uses a cross-platform interprocess lock, monotonically increasing ledger revisions, strict monotonic UTC timestamps, atomic replacement, and POSIX parent-directory sync. Windows atomic replacement is durable to the file flush boundary but Python 3.11 exposes no portable directory-handle flush. Write and inspect the transition artifact before changing state.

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
python scripts/run_state.py task-create --run-dir <run-dir> --task-json <closed-json-object>
python scripts/run_state.py task-result --run-dir <run-dir> --task-id <id> --result-version <id> --result-path <path> --evidence-version <id> --evidence-path <path> --worker-context-id <id> --reason <reason>
python scripts/run_state.py critic-verdict --run-dir <run-dir> --task-id <id> --critic-record-id <id> --critic-path <path> --critic-context-id <id> --artifact-version <id> --evidence-version <id> --verdict <APPROVE|REVISE|BLOCKED>
python scripts/run_state.py task-integrate --run-dir <run-dir> --task-id <id>
python scripts/run_state.py validate --run-dir <run-dir>
```

## Lifecycle gates

| From | Advance only when |
|---|---|
| `INTERROGATING` | Broad read-only discovery is complete, no necessary question remains unanswered, and no `pending_clarification` exists. A necessary question stays in `INTERROGATING` with its authoritative pending record; it is not an advance condition. |
| `SPECIFYING` | The exact `requirements.md` transition artifact validates as a complete Requirements Specification with What, Why, How, sources, acceptance evidence, a revision identifier, and `Remaining unknowns: []`. |
| `PLANNING` | The exact `plan.md` transition artifact validates; dependencies, authority, disjoint ownership, critics, integration order, verifiable gates, and at least one executable task ledger are complete. |
| `EXECUTING` | Every task ledger binds its brief, requirements, plan, owner/context, dependencies, ownership, gates, evidence requirements, and safety limits; every task has a current immutable result and evidence-tree record before criticism. |
| `CRITICIZING` | A fresh context distinct from all worker and prior critic contexts directly inspected the exact artifact digest and evidence-tree digest. Every current task must have `APPROVE` before integration. |
| `INTEGRATING` | `task-integrate` binds every included task to its current exact approval; all tasks must be `INTEGRATED` before verification. |
| `VERIFYING` | `final-verification.md` exactly covers requirements, plan, each integrated artifact/evidence pair, approval record, critic record digest, final gates, evidence, and cleanup before `VERIFIED`. |

A critic approval is bound to the reviewed artifact and evidence version. Any change to either invalidates the approval; return the new version to a newly spawned critic before integration.

## Clarification loop

If the interrogator discovers a necessary user question before requirements are complete, write the closed JSON packet at `clarifications/<id>.json`, then use `run_state.py clarify` with origin `INTERROGATING`. This atomically binds the packet identity, canonical path, digest, origin stage, interrogator context identity when available, and a self-contained fresh-context recovery strategy in `status.json`. The lifecycle state remains `INTERROGATING`, but the durable pending record prevents forward transitions. Surface the question and wait.

When a planning dependency is unresolved, the orchestrator writes `clarifications/<id>.json` using the exact Clarification Packet schema and returns it through the supervisor to the interrogator. The interrogator first investigates allowed read-only sources. If a user decision remains necessary, the interrogator returns the question packet to the supervisor. The supervisor persists the packet by invoking `run_state.py clarify` with origin `PLANNING`; the atomic operation records the recovery fields and `PLANNING -> CLARIFYING`. It then surfaces the question to the user and waits for the user's answer while the run remains `CLARIFYING`.

After either kind of answer, the interrogator first writes the resulting complete requirements revision. Then write `clarifications/<id>-answer.json` with the answer, exact provenance, and resulting `requirements.md` revision/path/SHA-256 binding; invoke `run_state.py answer-clarification` with the same provenance. The operation verifies the unchanged packet and requirements digests, appends all identities and digests to clarification history, clears `pending_clarification`, and, for a planning-origin question, atomically records `CLARIFYING -> INTERROGATING`. The supervisor may reactivate the orchestrator only with that bound requirements revision. Repeat this relay until `Remaining unknowns` is empty. A surfaced question awaiting an answer is not `BLOCKED`; use terminal `BLOCKED` only when the user relay, required authority, or external dependency is concretely unavailable, and preserve diagnostic evidence.

The durable answer provenance is the audit authority. After persistence, the supervisor sends the recorded answer to the interrogator as confirmation; if that confirmation adds or corrects material detail, the interrogator versions requirements.md again and binds a corrected canonical answer before the supervisor reactivates the orchestrator. Repeat this relay until planning dependencies close.

## Criticism loop

Give the critic authoritative paths and versions, not only the worker's summary. `REVISE` returns specific gate failures to a worker and the worker emits a new immutable result/evidence version. For every new artifact or evidence version, spawn a new fresh critic context; never continue or reuse the prior critic context. Each approval covers one exact artifact and evidence version, and any later change invalidates it. After materially equivalent failures, the orchestrator must change strategy rather than repeat the same attempt. `BLOCKED` identifies the external dependency or missing authority and the smallest action that can resume work.

## Per-task ledger updates

Treat `tasks/<task-id>/ledger.json` as the authoritative task record. Create it with `task-create`. Write immutable result and evidence artifacts first, bind their safe paths, exact SHA-256 and canonical evidence tree manifest with `task-result`, then refresh the atomic pointer files. Write each immutable critic record first, bind its own digest plus the exact artifact/evidence digests with `critic-verdict`, then refresh the critic pointer. Never reuse a version, record identifier, or critic context and never replace a prior history entry.

For every task transition, update and validate `state`, `owner`, `attempts`, `artifact_versions`, `evidence_versions`, `critic_verdict_history`, `revision_history`, `dependencies`, and `authoritative_integration_status`. Each verdict-history record identifies the critic context and the exact artifact and evidence version covered by each approval. Integration may reference only the approval record named by `authoritative_integration_status`.

## Recovery

On resume:

1. Run `run_state.py validate`.
2. If `pending_clarification` exists, verify its packet path, digest, origin stage, context identity, and recovery strategy before any other transition. Resume the named interrogator context when available. If the original interrogator context is unavailable, spawn a fresh interrogator with the recorded packet, requirements, answer artifact if present, and `fresh_context_recovery` strategy; never reconstruct the question from a summary.
3. Compare `manifest.json` with the detected runtime and recorded model policy.
4. For every task, validate `ledger.json`; its `state`, `owner`, `attempts`, `artifact_versions`, `evidence_versions`, `critic_verdict_history`, `revision_history`, `dependencies`, and `authoritative_integration_status`; every immutable path and digest; and the exact artifact and evidence version covered by each approval.
5. Validate strict UTC timestamp order, every safe transition artifact path/digest, requirements and plan pointer/digest, dependency graph, disjoint ownership, current approval coverage, integration status, and exact final-verification coverage. Identify the last transition whose artifact is complete and internally consistent.
6. Resume from that transition only. If consistency or ownership cannot be established, emit `BLOCKED` with the validation evidence.

Never infer a verified state from a prose summary or restart over unexamined partial work.
