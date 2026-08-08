# Ultra Loop Design Specification

Date: 2026-08-08  
Status: Approved design baseline  
Owner: jperezduerto

## 1. Purpose

Ultra Loop is an explicitly invoked, cross-runtime agent skill for complex tasks that require deep intent discovery, detailed planning, parallel execution, independent criticism, durable state, and evidence-backed completion.

The skill supports Claude Code and Codex. It adapts to the host runtime, assigns the strongest available model to lead roles, assigns the best economical capable model to worker roles, and records what it actually selected. It never claims to have used a model that the runtime did not expose or confirm.

Ultra Loop ends only when every explicit requirement and acceptance gate passes, all worker deliverables have independent critic approval, and the lead orchestrator completes final integration verification. If completion is impossible, the run ends as `BLOCKED` with concrete evidence rather than as a partial success.

## 2. Invocation and scope

Ultra Loop is opt-in only.

- Claude Code invocation: `/ultra-loop <task>`
- Codex invocation: `$ultra-loop <task>`

Codex uses native skill syntax rather than advertising a custom slash command it does not provide. The product and repository remain named `ultra-loop`.

Ultra Loop may be used for software development, research, documentation, security work within authorization, data analysis, system administration, or other complex work. Host safety policies, permissions, and authorization boundaries always take precedence.

Ultra Loop does not:

- Activate implicitly.
- Bypass approval, authorization, sandbox, or permission controls.
- Treat partial work as complete.
- Let a worker approve its own work.
- Let a critic declare the entire run complete.
- Silently replace unavailable models while claiming the preferred model was used.
- Degrade to one agent simulating multiple independent roles when the host lacks multi-agent support.

## 3. Architecture

Ultra Loop uses a stateful skill protocol. The host remains responsible for creating and communicating with agents; deterministic helper scripts only create, validate, and transition durable run state.

The primary control flow is:

```text
Supervisor
  -> detect runtime and select models
  -> spawn Lead Interrogator
  -> requirements specification
  -> spawn Lead Orchestrator
  -> dependency and plan validation
  -> fan out Worker assignments
  -> pair every Worker result with an independent Critic
  -> integrate critic-approved results
  -> final end-to-end verification
  -> VERIFIED or BLOCKED
```

Planning includes a mandatory backward path:

```text
Orchestrator finds missing input
  -> writes clarification packet
  -> requests Interrogator follow-up
  -> Interrogator investigates or asks the user
  -> Interrogator versions the requirements specification
  -> Orchestrator revalidates and replans
```

This clarification cycle repeats until the orchestrator determines that all planning dependencies are satisfied.

## 4. Roles and authority

### 4.1 Supervisor

The current host agent acts as the protocol supervisor. It:

- Detects Claude Code or Codex.
- Inspects the model and sub-agent capabilities exposed by that runtime.
- Selects and records lead and worker models.
- Creates the run directory.
- Spawns the interrogator and orchestrator as separate lead agents.
- Preserves role separation and agent independence.
- Maintains lifecycle and concurrency limits.
- Surfaces permission requests and irreducible blockers to the user.

The supervisor does not replace the interrogator, orchestrator, worker, or critic merely to save time or agent slots.

### 4.2 Lead Interrogator

The interrogator uses the selected lead model. Its purpose is to establish:

- **What** the user wants delivered.
- **Why** the user wants it and what outcome matters.
- **How** the user expects it to be delivered, constrained, verified, and handed off.

The interrogator first performs broad, read-only context discovery. It may inspect the current conversation, runtime-provided memory, relevant workspaces, repository history, project instructions, accessible configuration, and other local context that can reasonably clarify the task.

It must not collect or reproduce credentials, private keys, tokens, browser profiles, credential-manager data, or unrelated personal data. It must not mutate the workspace during interrogation. If a necessary material fact cannot be inferred, it asks the user and continues until the requirements contract is complete.

The interrogator writes a versioned requirements specification using the schema in section 6.1.

### 4.3 Lead Orchestrator

The orchestrator uses the selected lead model and has final delivery authority. It:

- Audits the requirements for ambiguity, contradictions, missing dependencies, authorization gaps, and unverifiable success criteria.
- Sends clarification packets back to the interrogator whenever planning exposes missing input.
- Produces an end-to-end implementation plan and task dependency graph.
- Determines the number of workers needed within host concurrency limits.
- Assigns explicit ownership and prevents overlapping writes.
- Defines acceptance gates and evidence requirements for every task.
- Selects independent critics.
- Replans, decomposes, reassigns, or escalates stalled tasks.
- Integrates critic-approved outputs.
- Performs the final end-to-end verification.
- Emits only `VERIFIED` or `BLOCKED` as the terminal run verdict.

The orchestrator may not accept a worker result that lacks a critic verdict and supporting evidence.

### 4.4 Worker

Workers use the selected economical capable model. Each worker receives one bounded assignment containing:

- Task identifier and objective.
- Requirements and plan references.
- Exact ownership boundaries.
- Dependencies and allowed inputs.
- Deliverables.
- Acceptance gates.
- Required verification evidence.
- Safety and authorization limits.

The worker returns the deliverable, raw verification evidence, known limitations, and any deviations. A worker cannot approve its own task.

### 4.5 Critic

Critics are independent agents that normally use the economical model. A critic receives the requirement references, task brief, produced artifact, diff or result, and raw evidence in a fresh context. It does not rely only on the worker's persuasive summary.

The critic must return exactly one verdict:

- `APPROVE`: every task gate passes with sufficient evidence.
- `REVISE`: one or more fixable gates fail; findings must be specific and actionable.
- `BLOCKED`: verification cannot proceed because of an external dependency, missing authority, unavailable environment, or other concrete blocker.

The orchestrator may promote a critic or replacement worker to the lead tier when task risk, complexity, or repeated failure justifies the additional cost. The promotion and reason are recorded.

## 5. Model selection

Model selection is capability-first and auditable.

Selection precedence is:

1. Explicit per-run role override supplied by the user.
2. Models and model metadata exposed by the current runtime's agent tools.
3. Runtime aliases that represent the current model families.
4. The host default, marked as an unverified fallback when the actual model cannot be observed.

Lead selection favors the strongest available reasoning and task-performance model. Worker selection favors the lowest-cost model that remains capable of the assigned work. Cost alone never overrides a known capability requirement.

Current examples are documentation examples, not permanent hard-coded truth:

- Codex lead: `gpt-5.6-sol`; worker: `gpt-5.6-luna` when exposed by the runtime.
- Claude lead: `opus`; worker: `sonnet`.

If a preferred model is absent, Ultra Loop selects the next suitable exposed model and records the fallback. If the runtime does not expose enough information to distinguish model capability or cost, the adapter applies its versioned preference policy and labels the decision accordingly.

Every run manifest records:

- Runtime and runtime version when observable.
- Available or exposed model choices.
- Requested lead and worker models.
- Selected lead and worker models.
- Selection rationale.
- Fallbacks and uncertainty.
- Multi-agent capability and concurrency limit.

## 6. Durable artifacts and schemas

Every run is stored under:

```text
.ultra-loop/runs/<utc-timestamp>-<task-slug>/
```

The default layout is:

```text
manifest.json
requirements.md
plan.md
status.json
clarifications/
tasks/<task-id>/brief.md
tasks/<task-id>/result.md
tasks/<task-id>/critic.md
tasks/<task-id>/evidence/
final-verification.md
```

Sensitive evidence is private by default. Ultra Loop creates a local ignore rule under `.ultra-loop/` so run artifacts are not accidentally committed. A user may intentionally publish selected derived artifacts after reviewing them.

### 6.1 Requirements specification

The standardized requirements document contains:

1. Task identity and requested outcome.
2. User context and motivation.
3. What must be delivered.
4. Why each deliverable matters.
5. Expected implementation or delivery approach.
6. In-scope and out-of-scope boundaries.
7. Constraints and prohibited actions.
8. Authorization and permission boundaries.
9. Dependencies and environmental assumptions.
10. Acceptance criteria and completion evidence.
11. Risks and mitigations.
12. Resolved questions and source of each answer.
13. Remaining unknowns, which must be empty before execution.
14. Revision history.

### 6.2 Clarification packet

Each orchestrator clarification packet contains:

1. Missing input or decision.
2. Why planning cannot safely proceed without it.
3. What was already searched or inferred.
4. Affected requirements and plan items.
5. Exact answer shape needed.
6. Urgency or dependency order.
7. Resolution and resulting requirements revision.

### 6.3 Implementation plan

The orchestrator plan contains:

1. End-to-end strategy.
2. Task dependency graph.
3. Worker count and concurrency schedule.
4. Ownership map.
5. Per-task briefs and critic assignments.
6. Integration order.
7. Validation strategy.
8. Rollback, recovery, and cleanup strategy where relevant.
9. Final verification gates.

### 6.4 Task and critic records

Every task records its state, owner, attempts, evidence, critic verdicts, revisions, dependencies, and integration status. Critic records identify the reviewed artifact and evidence version so an approval cannot be reused after the artifact changes.

## 7. State transitions and recovery

The run state machine supports:

```text
INITIALIZING
  -> INTERROGATING
  -> SPECIFYING
  -> PLANNING
  -> CLARIFYING -> INTERROGATING -> SPECIFYING -> PLANNING
  -> EXECUTING
  -> CRITICIZING -> REVISING -> CRITICIZING
  -> INTEGRATING
  -> VERIFYING
  -> VERIFIED | BLOCKED
```

Helper scripts perform atomic status writes and reject invalid transitions. A resumed run reads the manifest, validates artifact consistency, checks active ownership, and continues from the last complete transition rather than restarting or guessing.

After materially equivalent critic failures, the orchestrator must change the strategy rather than repeat the same attempt. Valid responses include decomposing the task, reassigning it, changing the implementation approach, promoting the model tier, or determining that the run is blocked.

## 8. Concurrency and ownership

Ultra Loop uses the host's safe available concurrency. It reserves the capacity required for supervision and lead orchestration, then schedules independent tasks in parallel. Critics run independently from the worker they review and may run after the corresponding worker completes.

Each task has explicit file, module, data, or responsibility ownership. Workers are told they are not alone in the workspace, must preserve unrelated changes, and must accommodate concurrent edits. The orchestrator serializes tasks that share write ownership.

If the runtime lacks multi-agent support or cannot provide an independent critic, Ultra Loop stops with a setup diagnostic. It does not simulate independence in a single context.

## 9. Error and blocker handling

Ultra Loop distinguishes fixable failures from blockers.

- A failed acceptance gate returns to the worker as `REVISE`.
- Repeated equivalent failures trigger orchestrator replanning or reassignment.
- A missing planning input returns to the interrogator through a clarification packet.
- A missing permission, credential, authority, required external system, or unavailable runtime capability produces `BLOCKED` when it cannot be resolved within the task's existing authorization.
- A crash or interruption resumes from durable state after validation.
- Conflicting workspace ownership is serialized or replanned.
- Ambiguous model selection is recorded rather than hidden.

The final `BLOCKED` report identifies completed work, incomplete gates, the exact blocker, evidence, and the smallest user or environmental action needed to resume.

## 10. Repository and installation

The public repository is:

```text
https://github.com/jperezduerto/ultra-loop
```

The authoritative local checkout is:

```text
<repo-root>
```

The planned repository layout is:

```text
README.md
LICENSE
THIRD_PARTY_NOTICES.md
install.ps1
install.sh
commands/ultra-loop.md
skills/ultra-loop/SKILL.md
skills/ultra-loop/agents/openai.yaml
skills/ultra-loop/references/*.md
skills/ultra-loop/scripts/run_state.py
tests/
.github/workflows/ci.yml
```

The primary Windows installer stages and validates the skill before replacing exact destinations. It preserves an existing installation as a timestamped backup. It installs:

- `%USERPROFILE%\.claude\skills\ultra-loop`
- `%USERPROFILE%\.claude\commands\ultra-loop.md`
- `%USERPROFILE%\.codex\skills\ultra-loop`

The Unix installer provides equivalent paths under `$HOME`. Both installers support a dry run and isolated destination overrides for testing.

## 11. Testing strategy

Skill development follows RED-GREEN-REFACTOR.

### 11.1 Baseline tests

Before writing the operative skill instructions, fresh agents without Ultra Loop receive pressure scenarios covering:

- A vague task that requires intent discovery.
- A plan that reveals a missing dependency after initial interrogation.
- A worker that claims completion without sufficient evidence.
- A critic tempted to rubber-stamp plausible work.
- An unavailable preferred model.
- Parallel tasks with overlapping file ownership.
- An interrupted run that must resume.

Observed failures and rationalizations become explicit protocol requirements.

### 11.2 Skill-enabled forward tests

The same scenarios run with Ultra Loop in fresh contexts. Success requires correct role separation, clarification routing, durable artifacts, critic behavior, model transparency, and terminal verdict semantics.

Forward tests cover Codex and Claude-compatible execution paths. Tests use temporary workspaces and avoid production systems.

### 11.3 Automated tests

Automated checks cover:

- Skill metadata and directory validation.
- Requirements, clarification, plan, task, critic, and final-verification schemas.
- Allowed and rejected state transitions.
- Atomic writes and interrupted-run recovery.
- Model-routing fixtures for available, unavailable, and ambiguous models.
- Installer dry runs and isolated installation roots on Windows and Linux.
- Documentation links and examples.
- Public continuous integration.

## 12. Completion and publication gates

Implementation is complete only when:

1. Baseline failures have been observed and documented.
2. Skill-enabled scenarios correct those failures.
3. Automated tests pass on supported platforms.
4. The skill validator passes.
5. Codex and Claude global installations are discoverable.
6. A clean clone can install successfully.
7. The GitHub repository is public under `jperezduerto/ultra-loop`.
8. Public CI passes.
9. The rendered public README accurately documents installation, invocation, architecture, privacy, limitations, model selection, and attribution.

## 13. Licensing and attribution

Ultra Loop is released under the MIT License with copyright owned by `jperezduerto`. The project contains no unrelated organization branding or attribution.

Ultra Loop is conceptually inspired by `duolahypercho/gauntlet-loop`. If implementation reuses or substantially adapts Gauntlet Loop wording, the upstream MIT copyright and license notice are preserved in `THIRD_PARTY_NOTICES.md`, and the README credits the source. Original Ultra Loop protocol text remains under the project's MIT license.

## 14. Approved design decisions

- Terminal behavior: verified completion, not an endless human-brake loop.
- Model behavior: capability-first fallback with recorded rationale.
- Activation: explicit invocation only.
- Context discovery: broad read-only local discovery with secret exclusions.
- User gate: no mandatory approval after requirements; proceed when the interrogator and orchestrator agree the specification is complete.
- State: durable project-local `.ultra-loop/runs/<run-id>/` artifacts.
- Architecture: stateful skill protocol, not a pure prompt and not an external API runner.
- Clarification: orchestrator may always return missing planning inputs to the interrogator.
- Licensing: MIT under `jperezduerto`.
