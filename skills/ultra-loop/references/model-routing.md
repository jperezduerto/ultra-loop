# Model routing

Select models from runtime evidence and record the truth. Model names in documentation are examples, never proof that a runtime exposes them.

## Selection precedence

1. Honor an explicit per-run role override only when that exact model is exposed, available, and capable of that role's assigned work. Reject an unavailable or incapable override instead of silently selecting a different model.
2. Prefer models and metadata exposed by the current runtime's agent tools.
3. Use documented rolling runtime aliases only when the host permits them and inventory is opaque.
4. Otherwise use the host default and mark the model identity as unverified.

Favor the strongest available reasoning/task-performance model for lead roles. Favor the lowest-cost available model that satisfies known task capabilities for worker and critic roles. Promote a task to the lead tier when risk, complexity, or repeated failure requires it, and record why.

## Hermes model tiers

Hermes is provider-agnostic and exposes a configurable model inventory rather than fixed host models. On the `hermes` runtime, resolve two explicit tiers and present them as the lead/worker choice:

- The **lead tier** maps to the `lead` role and is the high-reasoning, higher-cost model for the interrogator, orchestrator, integration, and final verification.
- The **worker tier** maps to the `worker` role and is the economical, lower-cost capable model for workers and critics.

Build candidates from the models the current Hermes configuration exposes (the active default model, any delegation override, and the configured provider's exposed model list) and run the selector with `--runtime hermes`. Offer the user concrete tier options from that inventory instead of assuming a single model. When inventory is absent, the Hermes fallback is the delegation default with `uncertainty: true`; Hermes has no rolling alias fallback.


## Capability and rank policy

Capabilities are selected per assignment and role, never from a universal coding-only list. The default requirement remains `reasoning` plus `coding` for both lead and worker roles; a research, documentation, security, data-analysis, or administration assignment supplies its own requirements for the affected role. Capability names are trimmed, case-normalized, and deduplicated before comparison.

`model-policy-v1` validates non-empty unique model IDs, boolean availability, non-empty capability arrays, and finite numeric ranks. JSON integer ranks retain arbitrary precision; floating-point ranks must be finite. Duplicate IDs (including whitespace-normalized duplicates), malformed availability/capabilities, and `NaN` or infinite ranks are errors. An explicit override must name an available inventory model with every required capability.

The policy is deterministic. A lead uses `quality_rank` only when every eligible lead candidate has it, and otherwise chooses the lexically smallest normalized identifier. A worker uses the lowest `cost_rank` only when every eligible worker candidate has cost metadata; a cost tie uses the highest `quality_rank` only when every tied cheapest model has it. Any remaining complete-rank tie uses the lexically smallest normalized identifier, and the rationale names that deterministic tie-break rather than attributing the result to tied ranks. A policy fallback marks only that affected role uncertain and its reason says that metadata was incomplete; it never claims a missing rank was highest or lowest.

## Selector contract

Call:

```text
python scripts/model_policy.py select --runtime <codex|claude> --candidates-json <json-array> [--overrides-json <json-object>] [--required-capabilities-json <json-object>]
```

Candidate fields are `id`, `available`, `quality_rank`, `cost_rank`, and `capabilities`. `quality_rank` and `cost_rank` are optional only when their resulting policy uncertainty is acceptable. `--required-capabilities-json` is an object keyed by `lead` and/or `worker`, for example `{"worker":["reasoning","research"]}`. Omitted roles retain the default `reasoning` and `coding` requirements.

The selector returns `lead`, `worker`, their reasons, fallbacks, aggregate `uncertainty`, per-role `role_uncertainty`, `policy_version`, `required_capabilities`, the unmodified `raw_inventory`, and normalized candidate metadata. Persist the whole result, including the raw inventory, in the run manifest.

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
