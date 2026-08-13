# Hermes runtime overlay

Invoke this skill in Hermes by asking for Ultra Loop by name in an explicit instruction, for example `use ultra-loop for <task>` or `run ultra-loop on <task>`. Hermes loads skills from `$HERMES_HOME/skills/ultra-loop/` (`~/.hermes/skills/ultra-loop/` when `HERMES_HOME` is unset) and activates on explicit invocation only; `allow_implicit_invocation` remains `false`.

## Capability discovery

The Hermes host is the supervisor. Confirm the delegation toolset is available: the live `delegate_task` tool is the authoritative multi-agent primitive, and `clarify` is the authoritative user-relay tool. Treat the current tool inventory as authoritative. If `delegate_task` cannot create a worker context plus a critic context independent from that worker while the supervisor retains control, stop `BLOCKED` with a setup diagnostic; never simulate the roles in one context.

## Model tiers and selection

Hermes is provider-agnostic and can run any model. Ultra Loop on Hermes therefore resolves two explicit tiers from the configured inventory rather than assuming one fixed model:

- The **lead tier** is the high-reasoning, higher-cost model. It runs the lead interrogator, lead orchestrator, integration, and final verification.
- The **worker tier** is the economical, lower-cost capable model. It runs workers and critics.

Build candidates from the models the current Hermes configuration exposes: the active `model.default`, any `delegation.model` / `delegation.provider` override, and the configured provider's available model list when the host surfaces it. Honor an explicit per-run lead or worker override only when that exact model is exposed, available, and capable of the role; reject an unavailable or incapable override instead of silently substituting. Without an explicit override, select both tiers deterministically and continue without a user preference prompt. Pass each selected model to its spawned agent through the host's per-agent model mechanism. When the inventory is absent or insufficient, omit the override, use the Hermes delegation default, and record `uncertainty: true`; do not infer a model name from documentation. `host-default` is not a model identifier and is never passed as an override. Hermes has no rolling alias fallback: an opaque inventory falls back to the delegation default, never to an `opus`/`sonnet`-style alias.

## Dispatch and independence

- Keep the current Hermes session as supervisor.
- Spawn the lead interrogator, lead orchestrator, each worker, and each critic as distinct delegated subagents. Give every agent a self-contained prompt with its role, authoritative artifact paths and versions, acceptance gates, ownership, evidence requirements, and safety limits. Pass resolved facts, not another agent's hidden reasoning.
- Use the smallest practical context for workers and critics. A critic must not inherit the worker's private reasoning or act in the worker's context; spawn each critic as a new fresh context for every new artifact or evidence version, and never continue or reuse a prior critic context.
- Respect the host concurrency limit and keep capacity for the supervisor. Delegate independent workers in parallel where the graph allows; do not exceed the host's spawned-agent capacity.
- Use `role="leaf"` for workers and critics so they cannot re-delegate; reserve orchestrator capability for the supervisor.
- If independent contexts are unavailable, stop `BLOCKED` with a setup diagnostic.

## Clarification relay

The Hermes supervisor persists each packet with `run_state.py clarify`, surfaces the question to the user through the host's user-relay mechanism (the `clarify` tool when present), waits for the user's answer, records answer provenance with `run_state.py answer-clarification`, continues the interrogator, and reactivates the orchestrator only after receiving the new requirements version. The pending record includes the interrogator agent identity plus a self-contained fresh-agent recovery prompt. An interrogator-stage question remains `INTERROGATING`; a planning-stage question records `PLANNING -> CLARIFYING`. Continue the named interrogator when its context is available, or spawn a fresh interrogator from the recorded recovery bundle if it is not. Spawned Hermes agents never attempt to ask the user directly, and the supervisor does not terminally block a run merely because a surfaced answer is pending.

Respect Hermes filesystem scope, sandbox, permission and approval policy, authorization boundary, and any repository instructions. Surface a required approval or authority expansion to the user; never route around it through another agent.
