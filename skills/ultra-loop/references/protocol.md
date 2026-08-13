# Protocol and recovery

## State machine

Persist each run under `.ultra-loop/runs/<run-id>/`; `runs/` is excluded from Git by default but is not encrypted or an access-control boundary. Persist each transition atomically with `scripts/run_state.py`. The helper uses a cross-platform interprocess lock, monotonically increasing ledger revisions, strict monotonic UTC timestamps, atomic replacement, and POSIX parent-directory sync. Windows atomic replacement is durable to the file flush boundary but Python 3.11 exposes no portable directory-handle flush. Write and inspect the transition artifact before changing state. Use immutable version artifacts, not the mutable `result.md` or `critic.md` pointers, as lifecycle transition evidence.

Durable schema version `1` is the only supported on-disk format. An unversioned or differently versioned manifest, status, or task ledger is rejected with `unsupported durable schema version <version>; migration required`; the helper does not guess or perform an implicit migration.

```text
INITIALIZING -> INTERROGATING -> SPECIFYING -> PLANNING
PLANNING -> CLARIFYING -> INTERROGATING -> SPECIFYING -> PLANNING
PLANNING -> EXECUTING -> CRITICIZING
CRITICIZING -> REVISING -> CRITICIZING
CRITICIZING -> INTEGRATING -> VERIFYING -> VERIFIED
any nonterminal state -> BLOCKED
```

The mandatory backward edges are `PLANNING -> CLARIFYING -> INTERROGATING` and `CRITICIZING -> REVISING -> CRITICIZING`. The planning clarification edge is exceptional after interrogation closes: use it only for a material stopper, never for an ordinary implementation choice. Do not accept an unreviewed revision or silently guess a material business, safety, or authorization decision.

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
python scripts/run_state.py repair --run-dir <run-dir>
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

## Autonomy lock and material stoppers

When `Remaining unknowns: []` is bound and the run leaves interrogation, the autonomy lock engages. The supervisor and all delegated roles continue without user interaction until final verification unless progress requires a material decision or action that only the user can supply.

Use this resolution ladder before considering a question:

1. Inspect the requirements, prior answers, repository instructions, code, tests, history, accessible configuration, and other authorized sources.
2. Infer the answer when one option is clearly implied by those sources.
3. Choose the safest reversible in-scope default when multiple choices have equivalent acceptance impact; record the assumption, rationale, affected task, and rollback path in the plan or result evidence.
4. For a fixable failure, debug, revise, decompose, reassign, change tools, or try a bounded alternative. A worker or critic may return a local blocker to the orchestrator, but the orchestrator must exhaust reasonable in-scope recovery before escalating it to the user.
5. Ask the user only if the unresolved issue meets the material-stopper test below.

An issue is a **material stopper** only when all are true:

- progress on a required acceptance gate cannot continue safely or honestly;
- authorized discovery and reasonable in-scope alternatives have been attempted or ruled out with evidence;
- guessing could cause an irreversible or high-impact outcome, violate authorization/safety/privacy, select between materially different product or business outcomes, incur unapproved cost or external commitment, or the user alone must provide access/action to an unavailable required dependency; and
- no useful independent task can continue before the answer or action arrives.

The following are not material stoppers while a safe recovery exists: naming, formatting, code organization, library choice within existing constraints, reversible implementation details, optional enhancements, worker/critic disagreement, test or lint failures, merge conflicts, transient tool failures, missing preferred tools, model-tier preferences without an explicit override, or choices already governed by project conventions.

If some tasks can continue, persist the issue as a blocked dependency, execute every independent ready task, and surface a question only when the blocked item reaches the critical path. A material-stopper packet must be decision-ready: include direct evidence, sources searched, alternatives attempted, exact impact of delay or guessing, bounded options, and the orchestrator's recommended default. Ask one consolidated question, not a stream of speculative follow-ups.

## Clarification loop

If the interrogator discovers a necessary user question before requirements are complete, write the closed JSON packet at `clarifications/<id>.json`, then use `run_state.py clarify` with origin `INTERROGATING`. This atomically binds the packet identity, canonical path, digest, origin stage, interrogator context identity when available, and a self-contained fresh-context recovery strategy in `status.json`. The lifecycle state remains `INTERROGATING`, but the durable pending record prevents forward transitions. Surface the question and wait.

When a planning dependency is unresolved, the orchestrator first applies the autonomy-lock resolution ladder. If the issue is not a material stopper, it records the autonomous decision or recovery and continues. If it is a material stopper on the critical path, the orchestrator writes `clarifications/<id>.json` using the exact Clarification Packet schema and returns it through the supervisor to the interrogator. The interrogator validates the stopper test and investigates allowed read-only sources. Only if a user decision remains necessary, the interrogator returns the question packet to the supervisor. The supervisor persists the packet by invoking `run_state.py clarify` with origin `PLANNING`; the atomic operation records the recovery fields and `PLANNING -> CLARIFYING`. It then surfaces the question to the user as one decision-ready request and waits for the user's answer while the run remains `CLARIFYING`.

After either kind of answer, the interrogator first writes the resulting complete requirements revision. Then write `clarifications/<id>-answer.json` with the answer, exact provenance, and resulting `requirements.md` revision/path/SHA-256 binding; invoke `run_state.py answer-clarification` with the same provenance. The operation verifies the unchanged packet and requirements digests, appends all identities and digests to clarification history, clears `pending_clarification`, and, for a planning-origin question, atomically records `CLARIFYING -> INTERROGATING`. The supervisor may reactivate the orchestrator only with that bound requirements revision. Repeat this relay until `Remaining unknowns` is empty. A surfaced question awaiting an answer is not `BLOCKED`; use terminal `BLOCKED` only when the user relay, required authority, or external dependency is concretely unavailable, and preserve diagnostic evidence.

The durable answer provenance is the audit authority. After persistence, the supervisor sends the recorded answer to the interrogator as confirmation; if that confirmation adds or corrects material detail, the interrogator versions requirements.md again and binds a corrected canonical answer before the supervisor reactivates the orchestrator. Repeat this relay until planning dependencies close.

## Criticism loop

Give the critic authoritative paths and versions, not only the worker's summary. `REVISE` returns specific gate failures to a worker and the worker emits a new immutable result/evidence version without asking the user. For every new artifact or evidence version, spawn a new fresh critic context; never continue or reuse the prior critic context. Each approval covers one exact artifact and evidence version, and any later change invalidates it. After materially equivalent failures, the orchestrator must change strategy rather than repeat the same attempt. A task-local `BLOCKED` verdict identifies the external dependency or missing authority and the smallest action that can resume work; it reaches the user only after the orchestrator applies the material-stopper test and completes all independent work.

## Per-task ledger updates

Treat `tasks/<task-id>/ledger.json` as the authoritative task record. Create it with `task-create`. Write immutable result and evidence artifacts first, bind their safe paths, exact SHA-256 and canonical evidence tree manifest with `task-result`, then refresh the atomic pointer files. Write each immutable critic record first, bind its own digest plus the exact artifact/evidence digests with `critic-verdict`, then refresh the critic pointer. A crash or pointer-write failure after the ledger commit is recoverable: an exact retry is idempotent and rolls the derived pointer forward, or `repair` deterministically rebuilds all derived pointers after validating the authoritative ledgers. A conflicting retry remains invalid. Never reuse a version, record identifier, or critic context and never replace a prior history entry.

For every task transition, update and validate `state`, assignment-bound `owner`, sequential `attempts`, `artifact_versions`, `evidence_versions`, `critic_verdict_history`, coherent `revision_history`, dependencies, non-overlapping safe ownership paths, and `authoritative_integration_status`. Ledger `revision` equals the number of committed result, critic, and integration events; task `state` is derived from those events and must be one of `ASSIGNED`, `RESULT_READY`, `APPROVED`, `REVISE`, `BLOCKED`, or `INTEGRATED`. Each verdict-history record identifies the fresh critic context and exact artifact and evidence version covered by the verdict. Integration may reference only the current `APPROVE` record named by `authoritative_integration_status`.

## Recovery

On resume:

1. Run `run_state.py validate`. If the only inconsistencies are missing or stale derived task pointers after an interrupted result or critic publication, run `run_state.py repair`, then validate again. `repair` never changes an authoritative ledger and refuses internally inconsistent or unsupported-version state.
2. If `pending_clarification` exists, verify its packet path, digest, origin stage, context identity, and recovery strategy before any other transition. Resume the named interrogator context when available. If the original interrogator context is unavailable, spawn a fresh interrogator with the recorded packet, requirements, answer artifact if present, and `fresh_context_recovery` strategy; never reconstruct the question from a summary.
3. Compare `manifest.json` with the detected runtime and recorded model policy.
4. For every task, validate `ledger.json`; its `state`, `owner`, `attempts`, `artifact_versions`, `evidence_versions`, `critic_verdict_history`, `revision_history`, `dependencies`, and `authoritative_integration_status`; every immutable path and digest; and the exact artifact and evidence version covered by each approval.
5. Validate strict UTC timestamp order, every safe transition artifact path/digest, requirements and plan pointer/digest, dependency graph, disjoint ownership, current approval coverage, integration status, and exact final-verification coverage. Identify the last transition whose artifact is complete and internally consistent.
6. Resume from that transition only. If consistency or ownership cannot be established, emit `BLOCKED` with the validation evidence.

Never infer a verified state from a prose summary or restart over unexamined partial work.

## Filesystem boundary

Run roots and artifact components that are symlinks, Windows junctions, or other reparse points are rejected. On platforms with `dir_fd` and `O_NOFOLLOW`, secure reads traverse components through pinned directory descriptors and verify handle identity. Atomic writes and all platforms re-check parent, path, and open-handle identity at open, read, and replace boundaries and fail closed on an observable swap. Python 3.11 on Windows does not expose a portable open-relative/no-follow directory-handle API, so a privileged hostile local writer that can swap a directory away and back entirely between identity checks is outside the enforceable boundary; grant write access to `.ultra-loop` only to the trusted operator. Observable swaps, persistent junctions/reparse points, and identity changes are rejected.
