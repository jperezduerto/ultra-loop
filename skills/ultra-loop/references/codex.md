# Codex runtime overlay

Invoke this skill as `$ultra-loop <task>`. Do not advertise or synthesize `/ultra-loop` in Codex.

## Capability discovery

Inspect the collaboration tools and model overrides exposed in the current Codex runtime. Use only exposed collaboration operations. Typical current operations may include `spawn_agent`, `send_message`, `followup_task`, `wait_agent`, `interrupt_agent`, and `list_agents`; treat the live tool definitions as authoritative.

Build model candidates only from model identifiers explicitly listed by the current spawn-tool metadata. Pass a model override only when its exact identifier is listed. If inventory is absent or insufficient, omit the override, use the Codex host default, and record `uncertainty: true`; do not infer a model name from documentation.

## Dispatch and independence

- Keep the current Codex agent as supervisor.
- Preserve one supervisor slot: the number of concurrently active spawned agents must not exceed the exposed concurrency limit minus one.
- Spawn lead interrogator, lead orchestrator, workers, and critics as distinct agents. End or wait for roles as needed to stay within capacity.
- Use `fork_turns: "none"` or the smallest available context fork for workers and critics. Supply self-contained prompts with artifact paths and versions. A critic must not inherit the worker's private reasoning or act in the worker's context.
- Use the live messaging and waiting operations to route clarification packets, assignments, revisions, and verdicts. Do not busy-poll or exceed host wait limits.
- If the runtime cannot create an independent critic while retaining supervision, stop `BLOCKED` with the capability evidence.

## Clarification relay

The Codex supervisor persists each packet with `run_state.py clarify`, surfaces the question, waits for the user's answer, records answer provenance with `run_state.py answer-clarification`, continues the interrogator, and reactivates the orchestrator only after receiving the new requirements version. The pending record includes the interrogator agent identity plus a self-contained fresh-agent recovery prompt. An interrogator-stage question remains `INTERROGATING`; a planning-stage question records `PLANNING -> CLARIFYING`. Continue the named interrogator through an exposed messaging operation, or spawn a fresh interrogator from the recorded recovery bundle if that agent is unavailable. Spawned Codex agents never attempt to ask the user directly, and the supervisor does not terminally block a run merely because a surfaced answer is pending.

Respect Codex filesystem scope, sandbox, permission and approval policy, authorization boundary, and any repository instructions. Surface a required approval or authority expansion to the user; never route around it through another agent.
