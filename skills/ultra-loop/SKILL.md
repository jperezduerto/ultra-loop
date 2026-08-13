---
name: ultra-loop
description: Use when the user explicitly invokes Ultra Loop for a complex task requiring exhaustive intent discovery, coordinated multi-agent execution, independent criticism, durable resumption, and evidence-backed completion.
---

# Ultra Loop

Run a durable multi-agent protocol. Preserve distinct authorities, require direct evidence, and close only with `VERIFIED` or `BLOCKED`.

## Preconditions

- Activate only through explicit `$ultra-loop` or `/ultra-loop` invocation.
- Obey the host's authorization, permission, sandbox, and approval policy.
- Confirm that the host supports multiple agents and a critic context independent from its worker. If either capability is absent, hard stop and emit `BLOCKED` with a setup diagnostic; never simulate the roles in one context.
- `.ultra-loop` state is excluded from Git by default, not encrypted or access-controlled; never store secrets.

## Required workflow

Follow these steps in order:

1. Detect the host and read its runtime overlay: [Codex](references/codex.md), [Claude](references/claude.md), or [Hermes](references/hermes.md).
2. Apply [model routing](references/model-routing.md). On Hermes, resolve the lead tier (high-reasoning, higher-cost) and worker tier (economical, lower-cost). Honor explicit user overrides; otherwise select autonomously from exposed inventory instead of interrupting the run for a model preference. Record an auditable manifest payload containing exposed choices, requests, selections, rationales, fallbacks, and uncertainty.
3. Create durable state with the [run-state helper](scripts/run_state.py), passing the model payload. Record every later transition only after its artifact exists.
4. Spawn the lead interrogator in a separate context. Require the [role contract](references/roles.md) and the `Requirements Specification` in [schemas](references/schemas.md). The interrogation phase is the normal and preferred place for all user questions: investigate first, ask only material questions, and consolidate related unknowns into the fewest useful rounds. If it returns a machine-readable question packet, record it with `run_state.py clarify` before surfacing it; this keeps lifecycle state `INTERROGATING` while durably binding the packet, context, and fresh-context recovery strategy. After the answer, the interrogator writes the resulting requirements revision and canonical answer JSON; use `run_state.py answer-clarification` to bind both before planning can resume. A question the supervisor can relay to the user is pending clarification, not a terminal blocker.
5. After the requirements are versioned and `Remaining unknowns` is empty, spawn the lead orchestrator. Require an `Implementation Plan` or a `Clarification Packet`, never an invented dependency.
6. Once complete requirements enter planning, engage the **autonomy lock**: continue through planning, execution, criticism, revision, integration, and verification without asking for preferences, confirmations, or routine implementation decisions. Resolve later uncertainty by inspecting authoritative sources, applying requirements and repository conventions, choosing the safest reversible reasonable default, and recording the decision and rationale. Replan fixable defects and try bounded alternatives autonomously. Reopen user clarification only for a [material stopper](references/protocol.md#autonomy-lock-and-material-stoppers). If one exists, use the supervisor relay and durable clarification flow; ask one decision-ready question containing the evidence, attempted alternatives, impact, options, and recommended default. Do not terminally block merely because an answer is pending.
7. Create executable assignments with `task-create`, then execute the dependency graph with bounded workers and fresh-context independent critics. Record each immutable result/evidence tree with `task-result` and each exact digest-bound verdict with `critic-verdict`. Enforce disjoint ownership, serialize shared writes, and follow the [protocol](references/protocol.md). For every new artifact or evidence version, spawn a new fresh critic context; never continue or reuse the prior critic context.
8. Integrate only artifacts with a current `APPROVE` verdict by using `task-integrate`. An approval covers one exact artifact and evidence version plus both content digests; any change invalidates it and requires a newly spawned critic.
9. Verify every requirement, acceptance gate, integrated artifact, cleanup obligation, and evidence record end to end. An unavailable required check is an incomplete gate or blocker, not an approval-like state.
10. Emit a `Final Verification` whose terminal verdict is exactly `VERIFIED` or `BLOCKED`, with raw evidence or concrete blocker evidence.

## Operating rules

- After interrogation closes, silence is the default: make progress until `VERIFIED` or a material stopper requires user action. Status updates may report progress but must not request confirmation or transfer ordinary decisions back to the user.
- Do not convert critic `REVISE`, worker failure, test failure, merge conflict, tool error, or an implementation preference into a user question while a safe in-scope recovery path remains.
- Use the [model-policy helper](scripts/model_policy.py); never claim an unavailable or unobservable model.
- Give each agent a self-contained prompt containing its role, authoritative artifact paths and versions, acceptance gates, ownership, evidence requirements, and safety boundaries.
- Treat summaries as navigation, not proof. Workers and critics must inspect the relevant artifacts and raw evidence directly.
- Change strategy after materially equivalent repeated failures: decompose, reassign, alter the approach, promote a model tier, or close `BLOCKED`.
- Resume only after validating the manifest, required artifacts, status history, pending clarification identity and recovery strategy, ownership, and the last complete transition.

## Direct references

- [Protocol and recovery](references/protocol.md)
- [Role and prompt contracts](references/roles.md)
- [Artifact schemas](references/schemas.md)
- [Model routing](references/model-routing.md)
- [Codex overlay](references/codex.md)
- [Claude overlay](references/claude.md)
- [Hermes overlay](references/hermes.md)
