# README Operating Model Diagram Design

## Purpose

Add one simple Mermaid diagram to the README that lets a new user understand Ultra Loop's operating model before reading its detailed prose.

## Chosen presentation

Use a top-to-bottom flowchart immediately after the numbered list in **How the loop works**. A vertical layout remains readable in GitHub's desktop and mobile README views and keeps feedback paths from crossing the primary flow.

The primary path is:

`User task -> Interrogator -> Requirements -> Orchestrator -> Workers -> Independent critics -> Integration -> Final verification -> VERIFIED or BLOCKED`

The diagram includes two feedback paths:

1. When the orchestrator finds missing information, it returns a clarification request to the interrogator.
2. When a critic returns `REVISE`, the assignment returns to a worker and must later receive a fresh critic review.

## Visual rules

- Use plain-language node labels rather than internal artifact or state names.
- Make role separation visible: interrogator, orchestrator, worker, and critic remain distinct nodes.
- Show that critic approval returns to the orchestrator for integration; critics never complete the whole run.
- Show `VERIFIED` and `BLOCKED` as the only terminal outcomes.
- Keep the chart small enough to understand without zooming or consulting a legend.
- Follow the diagram with the existing prose, which remains the detailed explanation.

## Validation

- Render-compatible Mermaid syntax using a fenced `mermaid` block.
- Existing README contract tests continue to pass.
- GitHub's public repository page renders the updated README and exposes the diagram source.
- No changes to the skill protocol or runtime behavior.
