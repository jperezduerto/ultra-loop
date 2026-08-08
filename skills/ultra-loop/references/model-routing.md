# Model routing

Select models from runtime evidence and record the truth. Model names in documentation are examples, never proof that a runtime exposes them.

## Selection precedence

1. Honor an explicit per-run role override only when that exact model is exposed, available, and capable.
2. Prefer models and metadata exposed by the current runtime's agent tools.
3. Use documented rolling runtime aliases only when the host permits them and inventory is opaque.
4. Otherwise use the host default and mark the model identity as unverified.

Favor the strongest available reasoning/task-performance model for lead roles. Favor the lowest-cost available model that satisfies known task capabilities for worker and critic roles. Promote a task to the lead tier when risk, complexity, or repeated failure requires it, and record why.

## Selector contract

Call:

```text
python scripts/model_policy.py select --runtime <codex|claude> --candidates-json <json-array> [--overrides-json <json-object>]
```

Candidate fields are `id`, `available`, `quality_rank`, `cost_rank`, and `capabilities`. Required general capabilities are `reasoning` and `coding`. The selector returns `lead`, `worker`, `lead_reason`, `worker_reason`, `fallbacks`, and `uncertainty`.

Treat `host-default` as an instruction to omit an explicit model override, not as a model identifier. Never pass a model name that the runtime's current tool metadata does not list. Never report an alias or host default as a confirmed underlying model.

## Manifest record

Record these fields before spawning roles:

```text
- Runtime and runtime version when observable
- Available or exposed model choices
- Requested lead and worker models
- Selected lead and worker models
- Selection rationale
- Fallbacks and uncertainty
- Multi-agent capability and concurrency limit
```

Persist both the raw runtime inventory and selector output in the `models` object passed to `run_state.py init`. If inventory, cost, capability, runtime version, or actual host-default identity is opaque, name that uncertainty explicitly. A truthful uncertain fallback is valid; an invented model claim is not.
