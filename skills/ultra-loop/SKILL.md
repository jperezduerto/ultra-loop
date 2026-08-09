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
- Keep run artifacts private under `.ultra-loop/` unless the user explicitly approves publishing derived material.

## Required workflow

Follow these steps in order:

1. Detect the host and read its runtime overlay: [Codex](references/codex.md) or [Claude](references/claude.md).
2. Apply [model routing](references/model-routing.md). Run model selection and record an auditable manifest payload containing exposed choices, requests, selections, rationales, fallbacks, and uncertainty.
3. Create durable state with the [run-state helper](scripts/run_state.py), passing the model payload. Record every later transition only after its artifact exists.
4. Spawn the lead interrogator in a separate context. Require the [role contract](references/roles.md) and the `Requirements Specification` in [schemas](references/schemas.md). If it returns a question packet, record it with `run_state.py clarify` before surfacing it; this keeps lifecycle state `INTERROGATING` while durably binding the packet, context, and fresh-context recovery strategy. After the answer, use `run_state.py answer-clarification`, then continue that interrogator before versioning complete requirements. A question the supervisor can relay to the user is pending clarification, not a terminal blocker.
5. After the requirements are versioned and `Remaining unknowns` is empty, spawn the lead orchestrator. Require an `Implementation Plan` or a `Clarification Packet`, never an invented dependency.
6. Whenever planning exposes missing input, use the supervisor relay to return the clarification packet to the interrogator. If a user answer is needed, `run_state.py clarify` atomically persists the packet and records `PLANNING -> CLARIFYING`; leave the run there while waiting. Write the answer and its real or simulated provenance, then use `run_state.py answer-clarification` to clear pending state and record `CLARIFYING -> INTERROGATING`. Return the bound answer to the interrogator and reactivate the orchestrator only after requirements are versioned. Do not emit `Final Verification` or terminal `BLOCKED` merely because the surfaced answer has not arrived; repeat until resolved or the relay itself is concretely unavailable.
7. Execute the dependency graph with bounded workers and fresh-context independent critics. Enforce disjoint ownership, serialize shared writes, and follow the [protocol](references/protocol.md). For every new artifact or evidence version, spawn a new fresh critic context; never continue or reuse the prior critic context.
8. Integrate only artifacts with a current `APPROVE` verdict. An approval covers one exact artifact and evidence version; any change invalidates it and requires a newly spawned critic.
9. Verify every requirement, acceptance gate, integrated artifact, cleanup obligation, and evidence record end to end. An unavailable required check is an incomplete gate or blocker, not an approval-like state.
10. Emit a `Final Verification` whose terminal verdict is exactly `VERIFIED` or `BLOCKED`, with raw evidence or concrete blocker evidence.

## Operating rules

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
