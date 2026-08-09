# README Operating Model Diagram Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a GitHub-rendered Mermaid diagram that explains Ultra Loop's operating model at a glance.

**Architecture:** Insert one top-to-bottom flowchart in the existing `How the loop works` section. Keep the primary operating path visually dominant and show only the two essential feedback loops: missing information returns to interrogation, and critic revision returns to worker execution.

**Tech Stack:** GitHub Flavored Markdown, Mermaid flowchart syntax, Python `unittest`, GitHub Actions.

## Global Constraints

- Use plain-language labels instead of internal state or artifact names.
- Keep Interrogator, Orchestrator, Worker, and Critic as visibly separate roles.
- Critics return approved work to the Orchestrator; they never complete the run.
- Show `VERIFIED` and `BLOCKED` as the only terminal outcomes.
- Do not change skill protocol or runtime behavior.

---

### Task 1: Add and publish the operating model diagram

**Files:**
- Modify: `README.md`, directly after the numbered list under `## How the loop works`
- Verify: `tests/test_skill_contract.py`

**Interfaces:**
- Consumes: The approved operating-model design and the existing README role descriptions.
- Produces: One GitHub-renderable `mermaid` block in the public README.

- [ ] **Step 1: Confirm the diagram is not already present**

Run:

```powershell
rg -n 'flowchart TB|Independent critic|Final verification' README.md
```

Expected: no Mermaid operating-model block is found.

- [ ] **Step 2: Insert the minimal Mermaid flowchart**

Add this block after the four numbered operating steps:

````markdown
```mermaid
flowchart TB
    U[User task] --> I[Lead Interrogator]
    I --> R[Clear requirements]
    R --> O[Lead Orchestrator]
    O --> W[Worker executes a bounded task]
    W --> C[Fresh independent Critic]
    C -->|APPROVE| G[Orchestrator integrates approved work]
    C -->|REVISE| W
    O -->|Missing information| I
    G --> F{Final verification}
    F -->|Every gate passes| V[VERIFIED]
    F -->|A required gate cannot complete| B[BLOCKED]
```
````

- [ ] **Step 3: Verify documentation and package contracts**

Run:

```powershell
python -m unittest tests.test_skill_contract -v
python tools\validate_package.py validate --skill-root skills\ultra-loop --command-shim commands\ultra-loop.md
git diff --check
```

Expected: 24 skill-contract tests pass, package validation succeeds, and the diff check reports no error.

- [ ] **Step 4: Commit the README change**

```powershell
git add -- README.md
git commit -m "docs: explain ultra-loop with Mermaid diagram"
```

- [ ] **Step 5: Push and verify the public rendering**

```powershell
git push origin main
gh run watch --repo jperezduerto/ultra-loop --exit-status
```

Expected: public CI succeeds for the README commit. The public repository page returns HTTP 200 and its rendered README contains the Mermaid operating-model source and all role labels.
