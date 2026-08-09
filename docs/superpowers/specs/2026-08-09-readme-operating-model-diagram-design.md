# README Operating Model Diagram Design

## Purpose

Add one simple Mermaid diagram to the README that lets a new user understand Ultra Loop's operating model before reading its detailed prose.

## Chosen presentation

Use a top-to-bottom flowchart immediately after the numbered list in **How the loop works**. A vertical layout remains readable in GitHub's desktop and mobile README views and keeps feedback paths from crossing the primary flow.

The primary path is:

`User task -> Interrogator -> Requirements -> Orchestrator -> parallel Worker/Critic lanes -> Integration -> Final verification -> VERIFIED or BLOCKED`

## Parallel execution

The orchestrator visibly fans work out into three representative lanes inside a container labeled **Parallel task lanes — scale as needed**:

- `Worker 1 -> Critic 1`
- `Worker 2 -> Critic 2`
- `Worker N -> Critic N`

The numbered examples make concurrent execution concrete while `N` communicates that the orchestrator may create as many disjoint task lanes as the runtime and plan require. Each critic's `REVISE` path returns only to its corresponding worker. Each `APPROVE` path converges on the lead orchestrator for integration. Critics never integrate the full run or issue its terminal verdict.

## Model tiers

Use color and text together so the distinction remains understandable without relying on color perception:

- Purple nodes are labeled as the **strongest available lead model**. They cover the Interrogator, Orchestrator, integration, and final verification.
- Green nodes are labeled as the **economical capable model**. They cover Workers and Critics by default.
- Neutral nodes represent the user task, requirements, and terminal outcomes.

The diagram describes the default routing policy. Ultra Loop may promote a critic or replacement worker when risk or repeated failure justifies the higher-cost tier, and the runtime records that exception; the overview does not add exception branches that would obscure the normal operating model.

The diagram includes two feedback paths:

1. When the orchestrator finds missing information, it returns a clarification request to the interrogator.
2. When a critic returns `REVISE`, the assignment returns to a worker and must later receive a fresh critic review.

## Visual rules

- Use plain-language node labels rather than internal artifact or state names.
- Make role separation visible: interrogator, orchestrator, worker, and critic remain distinct nodes.
- Make concurrency visible through fan-out from the orchestrator, separate worker/critic lanes, and fan-in to integration.
- Show that critic approval returns to the orchestrator for integration; critics never complete the whole run.
- Show `VERIFIED` and `BLOCKED` as the only terminal outcomes.
- Apply accessible lead/economical model-tier labels in addition to purple/green styling.
- Keep the chart small enough to understand without zooming or consulting a legend.
- Follow the diagram with the existing prose, which remains the detailed explanation.

## Validation

- Render-compatible Mermaid syntax using a fenced `mermaid` block.
- Existing README contract tests continue to pass.
- GitHub's public repository page renders the updated README and exposes the diagram source.
- No changes to the skill protocol or runtime behavior.
