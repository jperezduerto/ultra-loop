# Claude runtime overlay

Invoke this skill as `/ultra-loop <task>` through the installed command shim.

## Capability discovery and models

Use the Agent/Task capabilities and concurrency controls exposed by the current Claude host. Treat current tool inventory as authoritative. When exact model inventory is visible, select only exposed identifiers. When inventory is opaque, prefer the rolling `opus` alias for lead roles and the rolling `sonnet` alias for worker and critic roles, then record the aliases, fallback rationale, and `uncertainty: true`. Do not claim an underlying dated model that the host did not reveal.

## Dispatch and independence

- Keep the current Claude session as supervisor and reserve capacity for it within the reported concurrency limit.
- Create the interrogator, orchestrator, each worker, and each critic through separate Agent/Task contexts.
- Give agents self-contained prompts with authoritative artifact paths, versions, ownership, gates, evidence, and role limits. Pass resolved facts rather than another agent's hidden reasoning.
- Give each critic a fresh context and require direct inspection of the task brief, artifact/diff/result, and raw evidence. Never use the worker agent to review itself.
- Use the host's Agent/Task continuation mechanism only to continue the same role; use a new context when independence is required.
- If independent contexts are unavailable, stop `BLOCKED` with a setup diagnostic.

## Clarification relay

For an interrogator-stage question, the Claude supervisor persists and surfaces the packet while the run remains `INTERROGATING`, waits for the user's answer, records answer provenance, and continues that interrogator through the host's Agent/Task continuation capability. For a planning-stage question, it records `PLANNING -> CLARIFYING`, surfaces and waits, then records the answer and `CLARIFYING -> INTERROGATING` before continuing the interrogator. The supervisor reactivates the orchestrator only after receiving the new requirements version. Spawned Claude agents never attempt to ask the user directly, and the supervisor does not terminally block a run merely because a surfaced answer is pending.

Respect Claude's permission mode, tool allowlists, sandbox, repository instructions, and authorization boundaries. Ask for required permission or expanded authority through the host workflow; never bypass it in a subagent.
