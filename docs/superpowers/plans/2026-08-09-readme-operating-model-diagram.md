# README Operating Model Diagram Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the public operating-model diagram show parallel Worker/Critic lanes and distinguish higher-cost lead roles from economical roles.

**Architecture:** Replace the single Worker/Critic path with a fan-out/fan-in flowchart containing three representative parallel lanes: `1`, `2`, and `N`. Apply labeled purple styling to higher-cost lead-model roles and labeled green styling to economical Worker/Critic roles; keep requirements and terminal outcomes neutral.

**Tech Stack:** GitHub Flavored Markdown, Mermaid flowchart syntax, Python `unittest`, GitHub Actions.

## Global Constraints

- Use plain-language labels instead of internal state or artifact names.
- Keep Interrogator, Orchestrator, Worker, and Critic as visibly separate roles.
- Show three concurrent `Worker -> Critic` lanes labeled `1`, `2`, and `N` inside a **Parallel task lanes — scale as needed** container.
- Each `REVISE` edge returns only to the Worker in the same lane; every `APPROVE` edge converges on Orchestrator integration.
- Purple plus the text `Higher-cost lead model` identifies lead-tier roles.
- Green plus the text `Economical capable model` identifies Worker and Critic roles by default.
- Critics return approved work to the Orchestrator; they never complete the run.
- Show `VERIFIED` and `BLOCKED` as the only terminal outcomes.
- Do not change skill protocol or runtime behavior.

---

### Task 1: Publish parallel lanes and model tiers

**Files:**
- Modify: `README.md`, directly after the numbered list under `## How the loop works`
- Verify: `tests/test_skill_contract.py`

**Interfaces:**
- Consumes: The approved operating-model design and the existing README role descriptions.
- Produces: One GitHub-renderable `mermaid` block with explicit parallelism and accessible model-tier styling.

- [ ] **Step 1: Confirm the current diagram lacks the requested parallel and model-tier structure**

Run:

```powershell
rg -n 'Parallel task lanes|Worker N|Critic N|classDef lead|classDef economy|Higher-cost lead model|Economical capable model' README.md
```

Expected: no parallel-lane or model-tier definition is found in the current Mermaid block.

- [ ] **Step 2: Replace the current Mermaid block**

Use this complete block after the four numbered operating steps:

````markdown
```mermaid
flowchart TB
    U[User task] --> I["Lead Interrogator<br/>Higher-cost lead model"]
    I --> R[Clear requirements]
    R --> O["Lead Orchestrator<br/>Higher-cost lead model"]

    subgraph P["Parallel task lanes — scale as needed"]
        direction LR
        W1["Worker 1<br/>Economical capable model"] --> C1["Critic 1<br/>Economical capable model"]
        W2["Worker 2<br/>Economical capable model"] --> C2["Critic 2<br/>Economical capable model"]
        WN["Worker N<br/>Economical capable model"] --> CN["Critic N<br/>Economical capable model"]
    end

    O --> W1
    O --> W2
    O --> WN
    C1 -.->|REVISE| W1
    C2 -.->|REVISE| W2
    CN -.->|REVISE| WN
    C1 -->|APPROVE| G["Lead Orchestrator integrates approved work<br/>Higher-cost lead model"]
    C2 -->|APPROVE| G
    CN -->|APPROVE| G
    O -->|Missing information| I
    G --> F{"Final verification<br/>Higher-cost lead model"}
    F -->|Every gate passes| V[VERIFIED]
    F -->|A required gate cannot complete| B[BLOCKED]

    classDef lead fill:#ede9fe,stroke:#7c3aed,stroke-width:2px,color:#3b0764
    classDef economy fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#14532d
    classDef neutral fill:#f8fafc,stroke:#64748b,stroke-width:1px,color:#0f172a
    class I,O,G,F lead
    class W1,W2,WN,C1,C2,CN economy
    class U,R,V,B neutral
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
git commit -m "docs: show parallel model tiers in diagram"
```

- [ ] **Step 5: Push and verify the public rendering**

```powershell
git push origin main
gh run watch --repo jperezduerto/ultra-loop --exit-status
```

Expected: public CI succeeds for the README commit. The public repository page returns HTTP 200 and its rendered README contains the Mermaid operating-model source and all role labels.
