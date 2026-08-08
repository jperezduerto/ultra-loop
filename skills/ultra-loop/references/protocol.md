# Protocol and recovery

## State machine

Persist each transition atomically with `scripts/run_state.py`. Write and inspect the transition artifact before changing state.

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
python scripts/run_state.py validate --run-dir <run-dir>
```

## Lifecycle gates

| From | Advance only when |
|---|---|
| `INTERROGATING` | Broad read-only discovery is complete or a precise user question is necessary. |
| `SPECIFYING` | The requirements version records What, Why, How, sources, acceptance evidence, and no remaining unknowns. |
| `PLANNING` | Dependencies, authority, ownership, critics, integration order, and verifiable gates are complete. |
| `EXECUTING` | Each bounded assignment has an owner, allowed inputs, deliverables, gates, evidence, and safety limits. |
| `CRITICIZING` | A fresh-context critic directly inspected the brief, artifact/diff/result, and raw evidence. |
| `INTEGRATING` | Every included artifact has a current `APPROVE` verdict. |
| `VERIFYING` | Integration is complete and every final gate can be run or proven. |

A critic approval is bound to the reviewed artifact and evidence version. Any change to either invalidates the approval; return the new version to an independent critic before integration.

## Clarification loop

When a planning dependency is unresolved, write `clarifications/<id>.md` using the Clarification Packet schema. The orchestrator sends it to the interrogator. The interrogator investigates read-only sources or asks the smallest necessary user question, versions `requirements.md`, and returns the answer source. The orchestrator re-audits the entire requirements version and replans. Continue only when `Remaining unknowns` is empty.

## Criticism loop

Give the critic authoritative paths and versions, not only the worker's summary. `REVISE` returns specific gate failures to a worker; the revised artifact receives a new version and a new independent inspection. After materially equivalent failures, the orchestrator must change strategy rather than repeat the same attempt. `BLOCKED` identifies the external dependency or missing authority and the smallest action that can resume work.

## Recovery

On resume:

1. Run `run_state.py validate`.
2. Compare `manifest.json` with the detected runtime and recorded model policy.
3. Verify required artifacts, referenced versions, critic evidence, integration state, and active ownership.
4. Identify the last transition whose artifact is complete and internally consistent.
5. Resume from that transition only. If consistency or ownership cannot be established, emit `BLOCKED` with the validation evidence.

Never infer a verified state from a prose summary or restart over unexamined partial work.
