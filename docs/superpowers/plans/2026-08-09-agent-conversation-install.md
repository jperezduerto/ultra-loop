# Agent Conversation Installation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a universal copy-paste prompt to the public README for installing Ultra Loop globally for both Codex and Claude Code from either agent conversation.

**Architecture:** Add one documentation contract test, then insert one host-neutral installation section before the existing manual platform sections. The prompt delegates operating-system detection to the current agent while binding it to the repository's validated dry-run and installer workflow.

**Tech Stack:** GitHub Flavored Markdown, Python `unittest`, existing PowerShell and Bash installers, GitHub Actions.

## Global Constraints

- Install the Claude command and skill plus the Codex skill using the existing installer.
- Require Git and Python 3.11 or newer.
- Clone only from `https://github.com/jperezduerto/ultra-loop` into a temporary directory.
- Inspect the README and installer, then run the platform-appropriate dry run before installation.
- Verify installed artifacts and report locations, backup paths, and exact host invocations.
- Do not pipe remote scripts into a shell, bypass validation, bypass permissions, or make unrelated configuration changes.
- Stop and explain dependency, validation, permission, or platform failures.
- Remove only the exact temporary checkout created for the installation, and only after successful verification.
- Preserve the existing manual Windows and macOS/Linux installation instructions.
- Do not change installers, the skill protocol, or runtime behavior.

---

### Task 1: Document installation from an agent conversation

**Files:**
- Modify: `tests/test_skill_contract.py`
- Modify: `README.md`, immediately before `## Install on Windows`

**Interfaces:**
- Consumes: The public repository URL and the existing `install.ps1` / `install.sh` dry-run and installation interfaces.
- Produces: A durable README contract and one universal prompt that can be pasted into either Codex or Claude Code.

- [ ] **Step 1: Add the failing README contract test**

Add this method to `SkillContractTests` after `test_public_package_documents_supported_hosts_and_safety_contracts`:

```python
    def test_readme_documents_safe_install_from_agent_conversation(self) -> None:
        """Agent-driven installation must retain validation and permission boundaries."""
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        section = re.search(
            r"## Install directly from an agent conversation\n(?P<body>.*?)"
            r"\n## Install on Windows",
            readme,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(section)
        body = section.group("body")
        for fragment in (
            "Codex or Claude Code",
            "https://github.com/jperezduerto/ultra-loop",
            "temporary directory",
            "Python 3.11",
            "dry run",
            "both Codex and Claude Code",
            "Do not pipe",
            "Do not bypass",
            "Verify",
            "backups",
            "/ultra-loop <task>",
            "$ultra-loop <task>",
            "Stop and explain",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, body)
```

- [ ] **Step 2: Run the focused test and verify RED**

Run:

```powershell
python -m unittest tests.test_skill_contract.SkillContractTests.test_readme_documents_safe_install_from_agent_conversation -v
```

Expected: FAIL because the README does not yet contain `## Install directly from an agent conversation`.

- [ ] **Step 3: Add the universal prompt to README**

Insert this section immediately before `## Install on Windows`:

````markdown
## Install directly from an agent conversation

Paste the following request into either Codex or Claude Code. It installs Ultra Loop globally for both Codex and Claude Code using the repository's validated installer:

```text
Install Ultra Loop globally for both Codex and Claude Code from
https://github.com/jperezduerto/ultra-loop.

Confirm Git and Python 3.11 or newer are available. Clone the repository into
a new temporary directory, read its README, and inspect the platform-appropriate
installer before running it. Do not pipe a remote script into a shell.

Run the documented dry run first. If and only if validation succeeds, run the
installer with its default global destinations. Do not bypass validation,
permission boundaries, or make unrelated configuration changes.

Verify the installed Claude command and skill and the installed Codex skill.
Report their exact locations, any backups created, and these invocation forms:
/ultra-loop <task> for Claude Code and $ultra-loop <task> for Codex.

Stop and explain any dependency, validation, permission, or platform failure.
After successful verification, remove only the temporary checkout created for
this installation. If either host does not discover the new skill immediately,
tell me to restart it or open a new session.
```

The request authorizes only the documented installation and its temporary checkout cleanup. Review the agent's dry-run output before it proceeds if you want to inspect the destination paths yourself.
````

- [ ] **Step 4: Run focused and package checks**

Run:

```powershell
python -m unittest tests.test_skill_contract -v
python tools\validate_package.py validate --skill-root skills\ultra-loop --command-shim commands\ultra-loop.md
git diff --check
```

Expected: 25 skill-contract tests pass, package validation succeeds, and the diff check reports no error.

- [ ] **Step 5: Commit the README and contract test**

```powershell
git add -- README.md tests/test_skill_contract.py
git commit -m "docs: explain installation from agent conversations"
```

- [ ] **Step 6: Run the full suite, publish, and verify the public page**

Run:

```powershell
python -m unittest discover -s tests -v
git push origin main
gh run watch --repo jperezduerto/ultra-loop --exit-status
```

Expected: 126 tests pass apart from the existing expected platform-specific skip, all four GitHub Actions jobs succeed, and the public repository README renders the new heading and universal prompt.
