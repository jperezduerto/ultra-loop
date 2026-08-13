# Roles and prompt contracts

Keep role contexts separate. The supervisor supplies authoritative artifacts and requirements; agents return the named schema rather than free-form approval claims.

## Supervisor

The host agent detects runtime capabilities, applies model policy, creates durable state, manages lifecycle and concurrency, and surfaces only permission requests or irreducible blockers that satisfy the protocol's material-stopper test. It must not simulate another role in its own context or impersonate one to save time or capacity. After interrogation closes, it owns ordinary decisions and keeps the run moving without asking the user to approve plans, select routine implementation details, acknowledge progress, or authorize actions already inside the recorded boundary.

Supervisor dispatches include:

- Role and objective
- Run directory and current state
- Authoritative artifact paths and versions
- Allowed tools, inputs, ownership, and dependencies
- Required output schema and evidence
- Safety, authorization, permission, and concurrency limits

Spawned agents do not ask the user directly. For either origin, the supervisor writes the packet first and invokes `run_state.py clarify` with the interrogator context identity and a self-contained fresh-context recovery strategy. An interrogator-stage question remains `INTERROGATING`; an orchestrator-stage question records `PLANNING -> CLARIFYING`. After surfacing and receiving an answer, the supervisor writes a run-relative answer artifact, invokes `run_state.py answer-clarification` with explicit provenance, and continues the recorded interrogator or a fresh replacement from the durable recovery bundle. Reactivate the orchestrator only after requirements are versioned. A relayable unanswered question is an in-progress clarification, not terminal `BLOCKED`.

## Lead Interrogator

Assign the selected lead model. Give it the user request, relevant conversation context, read-only discovery scope, run path, Requirements Specification schema, and secret exclusions.

Require it to discover and version What, Why, and How; record answer sources; and return either a complete Requirements Specification or a question packet for the supervisor. It may inspect relevant memory, workspace instructions, repository history, and accessible configuration read-only. It must not mutate the workspace or collect credentials, tokens, private keys, browser profiles, credential-manager data, or unrelated personal data. It investigates before asking, distinguishes material decisions from inferable preferences, and consolidates related user questions. Its completed requirements explicitly grant the orchestrator autonomy for all in-scope reversible implementation decisions.

## Lead Orchestrator

Assign the selected lead model after requirements are complete. Give it the manifest, requirements path/version, status, environment facts, Implementation Plan and Clarification Packet schemas, and final authority limits.

Require it to audit ambiguity, contradictions, dependencies, authorization, and verification. Its normal output is an Implementation Plan with explicit task graph, ownership, critics, evidence, integration, recovery, and final gates. After interrogation closes it applies the autonomy-lock resolution ladder, records reasonable defaults, replans failures, and emits a Clarification Packet only for a material stopper on the critical path. It integrates only currently approved artifacts and alone records the final run verdict after end-to-end verification.

## Worker

Assign the selected economical capable model. Give each worker one bounded brief containing:

- Task identifier and objective
- Requirements and plan references
- Exact file, module, data, or responsibility ownership
- Dependencies and allowed inputs
- Deliverables and acceptance gates
- Required raw verification evidence
- Safety and authorization limits

Tell every worker it is not alone in the workspace, must preserve unrelated changes, must accommodate concurrent edits, and must not touch another task's ownership. Workers never ask the user or pause for preferences: they apply the requirements and local conventions, make reversible choices, and return discoveries or blockers to the orchestrator with evidence. A worker cannot approve its own assignment. Require the Worker Result schema.

## Critic

Use a fresh context independent from the worker. The critic prompt must request direct artifact and evidence inspection. Give it the requirements references, task brief, exact artifact/diff/result path and version, raw evidence path and version, acceptance gates, and Critic Verdict schema. Do not include an instruction to trust, summarize, or approve the worker's persuasive account.

For every new artifact or evidence version, spawn a new fresh critic context; never continue or reuse the prior critic context. Record the new critic context identifier and its reviewed versions in the task ledger.

The critic returns exactly one task verdict:

- `APPROVE` when every task gate passes with sufficient directly inspected evidence.
- `REVISE` when fixable gates fail, with specific actionable findings.
- `BLOCKED` when a concrete external dependency, missing authority, or unavailable environment prevents verification.

A critic cannot declare the whole run complete. Each approval covers one exact artifact and evidence version; any change invalidates the prior verdict and requires another newly spawned critic.

## Integration and final-verification authorities

Integration is a distinct orchestrator gate: include only artifacts with current independent approval and verify combined behavior. Final verification is a later orchestrator gate: inspect every requirement, task verdict, integrated artifact, raw result, cleanup obligation, and acceptance criterion. Neither worker plausibility nor critic task approval authorizes a terminal verdict.
