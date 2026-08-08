# Roles and prompt contracts

Keep role contexts separate. The supervisor supplies authoritative artifacts and requirements; agents return the named schema rather than free-form approval claims.

## Supervisor

The host agent detects runtime capabilities, applies model policy, creates durable state, manages lifecycle and concurrency, and surfaces permission requests or irreducible blockers. It does not impersonate another role to save time or capacity.

Supervisor dispatches include:

- Role and objective
- Run directory and current state
- Authoritative artifact paths and versions
- Allowed tools, inputs, ownership, and dependencies
- Required output schema and evidence
- Safety, authorization, permission, and concurrency limits

## Lead Interrogator

Assign the selected lead model. Give it the user request, relevant conversation context, read-only discovery scope, run path, Requirements Specification schema, and secret exclusions.

Require it to discover and version What, Why, and How; record answer sources; and return either a complete Requirements Specification or the smallest necessary user question. It may inspect relevant memory, workspace instructions, repository history, and accessible configuration read-only. It must not mutate the workspace or collect credentials, tokens, private keys, browser profiles, credential-manager data, or unrelated personal data.

## Lead Orchestrator

Assign the selected lead model after requirements are complete. Give it the manifest, requirements path/version, status, environment facts, Implementation Plan and Clarification Packet schemas, and final authority limits.

Require it to audit ambiguity, contradictions, dependencies, authorization, and verification. Its output is either an Implementation Plan with explicit task graph, ownership, critics, evidence, integration, recovery, and final gates, or a Clarification Packet returned to the interrogator. It integrates only currently approved artifacts and alone records the final run verdict after end-to-end verification.

## Worker

Assign the selected economical capable model. Give each worker one bounded brief containing:

- Task identifier and objective
- Requirements and plan references
- Exact file, module, data, or responsibility ownership
- Dependencies and allowed inputs
- Deliverables and acceptance gates
- Required raw verification evidence
- Safety and authorization limits

Tell every worker it is not alone in the workspace, must preserve unrelated changes, must accommodate concurrent edits, and must not touch another task's ownership. A worker cannot approve its own assignment. Require the Worker Result schema.

## Critic

Use a fresh context independent from the worker. The critic prompt must request direct artifact and evidence inspection. Give it the requirements references, task brief, exact artifact/diff/result path and version, raw evidence path and version, acceptance gates, and Critic Verdict schema. Do not include an instruction to trust, summarize, or approve the worker's persuasive account.

The critic returns exactly one task verdict:

- `APPROVE` when every task gate passes with sufficient directly inspected evidence.
- `REVISE` when fixable gates fail, with specific actionable findings.
- `BLOCKED` when a concrete external dependency, missing authority, or unavailable environment prevents verification.

A critic cannot declare the whole run complete. A changed artifact or evidence version voids its prior verdict.

## Integration and final-verification authorities

Integration is a distinct orchestrator gate: include only artifacts with current independent approval and verify combined behavior. Final verification is a later orchestrator gate: inspect every requirement, task verdict, integrated artifact, raw result, cleanup obligation, and acceptance criterion. Neither worker plausibility nor critic task approval authorizes a terminal verdict.
