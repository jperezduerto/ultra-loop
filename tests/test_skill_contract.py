import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
SKILL = ROOT / "skills" / "ultra-loop"
SKILL_MD = SKILL / "SKILL.md"


def _read(relative_path: str) -> str:
    return (SKILL / relative_path).read_text(encoding="utf-8")


def _assert_contains_in_order(
    case: unittest.TestCase, text: str, fragments: tuple[str, ...]
) -> None:
    cursor = 0
    normalized = text.lower()
    for fragment in fragments:
        position = normalized.find(fragment.lower(), cursor)
        case.assertNotEqual(position, -1, f"missing ordered fragment: {fragment}")
        cursor = position + len(fragment)


def _task_ledger_template() -> dict[str, object]:
    schemas = _read("references/schemas.md")
    match = re.search(
        r"## Per-task durable ledger.*?```json\s*(.*?)\s*```",
        schemas,
        flags=re.DOTALL,
    )
    if not match:
        raise AssertionError("schemas.md must contain a JSON per-task ledger template")
    return json.loads(match.group(1))


def _frontmatter(text: str) -> tuple[dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise AssertionError("SKILL.md must start with YAML frontmatter")
    try:
        closing = lines.index("---", 1)
    except ValueError as error:
        raise AssertionError("SKILL.md frontmatter is not closed") from error

    fields: dict[str, str] = {}
    for line in lines[1:closing]:
        key, separator, value = line.partition(":")
        if not separator:
            raise AssertionError(f"invalid frontmatter line: {line!r}")
        fields[key.strip()] = value.strip()
    return fields, "\n".join(lines[closing + 1 :])


def _workflow_job_steps(workflow: str, job_name: str) -> dict[str, str]:
    """Return named step blocks scoped to one workflow job."""
    job = re.search(
        rf"(?ms)^  {re.escape(job_name)}:\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)",
        workflow,
    )
    if not job:
        raise AssertionError(f"workflow must define a {job_name} job")
    lines = job.group("body").splitlines()
    steps: dict[str, list[str]] = {}
    current_name: str | None = None
    for line in lines:
        match = re.fullmatch(r"      - name: (.+)", line)
        if match:
            current_name = match.group(1)
            steps[current_name] = [line]
        elif current_name is not None:
            steps[current_name].append(line)
    return {name: "\n".join(block) for name, block in steps.items()}


class SkillContractTests(unittest.TestCase):
    def test_public_package_documents_supported_hosts_and_safety_contracts(self) -> None:
        """Removing an advertised host, privacy guard, or terminal verdict misleads users."""
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        _assert_contains_in_order(
            self,
            readme,
            (
                "Ultra Loop",
                "Why it exists",
                "How the loop works",
                "Install on Windows",
                "Install on macOS/Linux",
                "Use on Claude Code",
                "Use on Codex",
                "Model selection",
                "Durable runs and resumption",
                "Privacy and safety",
                "Limitations",
                "Development and tests",
                "Credits and license",
            ),
        )
        for fragment in (
            "/ultra-loop",
            "$ultra-loop",
            "install.ps1",
            "install.sh",
            ".ultra-loop/runs/",
            "Interrogator",
            "Orchestrator",
            "Critic",
            "VERIFIED",
            "BLOCKED",
            "Privacy",
            "Limitations",
            "--dry-run",
            "credentials",
            "tokens",
            "private keys",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, readme)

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

    def test_public_license_and_upstream_notice_preserve_required_attribution(self) -> None:
        """A missing MIT term or upstream attribution creates a public-package legal defect."""
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(license_text.startswith("MIT License"))
        self.assertIn("Copyright (c) 2026 jperezduerto", license_text)
        for clause in (
            "Permission is hereby granted, free of charge",
            "THE SOFTWARE IS PROVIDED \"AS IS\"",
            "IN NO EVENT SHALL THE",
            "AUTHORS OR COPYRIGHT HOLDERS BE LIABLE",
        ):
            with self.subTest(clause=clause):
                self.assertIn(clause, license_text)

        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertIn("duolahypercho/gauntlet-loop", notices)
        self.assertIn("https://github.com/duolahypercho/gauntlet-loop", notices)
        upstream_mit_notice = """MIT License

Copyright (c) 2026 duolahypercho

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the \"Software\"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE."""
        self.assertIn(upstream_mit_notice, notices)

    def test_readme_distinguishes_truthful_model_fallbacks_from_capability_blocks(self) -> None:
        """Opaque inventory must not turn a documented safe fallback into a false block."""
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for statement in (
            "exact exposed identifiers",
            "rolling `opus` alias for lead roles",
            "rolling `sonnet` alias for worker and critic roles",
            "Codex host default",
            "`host-default` is not a model identifier",
            "`uncertainty: true`",
            "A truthful uncertain fallback is valid",
            "genuinely insufficient",
            "known inventory has no available capable model",
        ):
            with self.subTest(statement=statement):
                self.assertIn(statement, readme)

    def test_ci_checks_both_supported_platforms_and_native_installers(self) -> None:
        """A one-platform workflow cannot catch a broken public installer or shell contract."""
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        lines = workflow.splitlines()
        for trigger in ("  push:", "  pull_request:", "  workflow_dispatch:"):
            with self.subTest(trigger=trigger):
                self.assertIn(trigger, lines)
        self.assertIn("  core-tests:", lines)
        self.assertIn("  windows-installer:", lines)
        self.assertIn("  bash-installer:", lines)
        self.assertIn("        os: [windows-latest, ubuntu-latest]", lines)
        self.assertIn("        python-version: ['3.11']", lines)

        core = _workflow_job_steps(workflow, "core-tests")
        core_contracts = core["Run platform-independent contracts"]
        for module in (
            "tests.test_model_policy",
            "tests.test_run_state",
            "tests.test_skill_contract",
            "tests.test_package_validator",
        ):
            with self.subTest(module=module):
                self.assertIn(module, core_contracts)
        helpers = core["Check helper command interfaces"]
        self.assertIn("python skills/ultra-loop/scripts/run_state.py --help", helpers)
        self.assertIn("python skills/ultra-loop/scripts/model_policy.py --help", helpers)

        windows = _workflow_job_steps(workflow, "windows-installer")
        powershell_parse = windows["Parse Windows PowerShell installer"]
        self.assertIn("shell: pwsh", powershell_parse)
        self.assertIn("[scriptblock]::Create", powershell_parse)
        windows_installer = windows["Execute Windows-only installer contracts"]
        self.assertIn("python -m unittest tests.test_installers -v", windows_installer)

        bash = _workflow_job_steps(workflow, "bash-installer")
        bash_parse = bash["Parse Bash installer"]
        self.assertIn("shell: bash", bash_parse)
        self.assertIn("bash -n install.sh", bash_parse)
        bash_installer = bash["Execute Bash-only installer contracts"]
        self.assertIn("python -m unittest tests.test_installers -v", bash_installer)

    def test_skill_is_explicit_only(self) -> None:
        data = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("allow_implicit_invocation: false", data)

    def test_protocol_contains_required_backward_edges(self) -> None:
        data = (SKILL / "references" / "protocol.md").read_text(encoding="utf-8")
        self.assertIn("PLANNING -> CLARIFYING -> INTERROGATING", data)
        self.assertIn("CRITICIZING -> REVISING -> CRITICIZING", data)

    def test_post_interrogation_autonomy_is_the_default(self) -> None:
        """Routine implementation choices and recoverable failures must not interrupt the user."""
        skill = SKILL_MD.read_text(encoding="utf-8")
        protocol = _read("references/protocol.md")
        roles = _read("references/roles.md")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        for text in (skill, protocol, readme):
            self.assertIn("autonomy lock", text.lower())
            self.assertIn("material stopper", text.lower())
        self.assertIn("silence is the default", skill)
        self.assertIn("resolution ladder", protocol)
        self.assertIn("every independent ready task", protocol)
        self.assertIn("Workers never ask the user", roles)
        self.assertIn("without asking the user", protocol)

    def test_planning_clarification_is_decision_ready_and_exceptional(self) -> None:
        """Late questions require evidence, attempted alternatives, impact, and a recommendation."""
        schemas = _read("references/schemas.md")
        protocol = _read("references/protocol.md")
        for phrase in (
            "material-stopper test",
            "impact of guessing or delay",
            "attempted alternatives with outcomes",
            "bounded options, consequences, and the recommended default",
            "without breaking durable schema version 1",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, schemas)
        self.assertIn("one decision-ready request", protocol)
        self.assertIn("not a material stopper", protocol)

    def test_worker_cannot_self_approve(self) -> None:
        data = (SKILL / "references" / "roles.md").read_text(encoding="utf-8")
        self.assertIn("A worker cannot approve its own assignment", data)

    def test_terminal_verdicts_are_closed(self) -> None:
        data = (SKILL / "references" / "schemas.md").read_text(encoding="utf-8")
        self.assertIn("Terminal verdict: `VERIFIED` or `BLOCKED`", data)

    def test_skill_stays_below_progressive_disclosure_limit(self) -> None:
        lines = SKILL_MD.read_text(encoding="utf-8").splitlines()
        self.assertLess(len(lines), 500)

    def test_frontmatter_contains_only_name_and_description(self) -> None:
        fields, _ = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        self.assertEqual(list(fields), ["name", "description"])
        self.assertEqual(fields["name"], "ultra-loop")

    def test_description_is_a_trigger_not_a_workflow_summary(self) -> None:
        fields, _ = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        description = fields["description"]
        self.assertTrue(description.startswith("Use when"))
        for sequence_word in (" first ", " then ", " followed by ", " after that "):
            with self.subTest(sequence_word=sequence_word):
                self.assertNotIn(sequence_word, description.lower())

    def test_every_direct_markdown_reference_exists(self) -> None:
        _, body = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        targets = re.findall(r"\[[^\]]+\]\(([^)]+)\)", body)
        local_targets = [
            target.split("#", 1)[0]
            for target in targets
            if target and not target.startswith(("#", "http://", "https://"))
        ]
        self.assertTrue(local_targets, "SKILL.md must directly link its references")
        for target in local_targets:
            with self.subTest(target=target):
                self.assertTrue((SKILL / target).is_file(), target)

    def test_invocation_syntax_and_shims_are_runtime_specific(self) -> None:
        skill = SKILL_MD.read_text(encoding="utf-8")
        codex = _read("references/codex.md")
        claude = _read("references/claude.md")
        hermes = _read("references/hermes.md")
        command = (ROOT / "commands" / "ultra-loop.md").read_text(encoding="utf-8")

        self.assertIn("explicit `$ultra-loop` or `/ultra-loop` invocation", skill)
        self.assertIn("`$ultra-loop <task>`", codex)
        self.assertIn("Do not advertise or synthesize `/ultra-loop` in Codex", codex)
        self.assertIn("`/ultra-loop <task>`", claude)
        self.assertIn("~/.claude/skills/ultra-loop/SKILL.md", command)
        self.assertIn("$ARGUMENTS", command)
        self.assertIn("ultra-loop", hermes.lower())
        self.assertIn("explicit invocation", hermes)

    def test_hermes_overlay_documents_delegation_and_independence(self) -> None:
        """The Hermes overlay must keep the supervisor/critic independence contract."""
        hermes = _read("references/hermes.md")
        self.assertIn("delegate_task", hermes)
        self.assertIn("supervisor", hermes.lower())
        self.assertIn("never simulate the roles in one context", hermes)
        self.assertIn("never continue or reuse a prior critic context", hermes)
        self.assertIn("`BLOCKED`", hermes)

    def test_hermes_overlay_documents_model_tiers(self) -> None:
        """The Hermes overlay must offer a low-cost worker tier and a high-reasoning lead tier."""
        hermes = _read("references/hermes.md")
        self.assertIn("## Model tiers and selection", hermes)
        self.assertIn("**lead tier**", hermes)
        self.assertIn("**worker tier**", hermes)
        self.assertIn("high-reasoning", hermes)
        self.assertIn("economical", hermes)
        self.assertIn("`uncertainty: true`", hermes)
        self.assertIn("`host-default` is not a model identifier", hermes)

    def test_hermes_overlay_has_clarification_relay(self) -> None:
        hermes = _read("references/hermes.md")
        self.assertIn("## Clarification relay", hermes)
        _assert_contains_in_order(
            self,
            hermes,
            (
                "supervisor",
                "persists",
                "surfaces",
                "waits",
                "answer provenance",
                "interrogator",
                "reactivates the orchestrator",
            ),
        )

    def test_roles_remain_separate_and_cannot_be_simulated(self) -> None:
        roles = _read("references/roles.md")
        for heading in (
            "## Supervisor",
            "## Lead Interrogator",
            "## Lead Orchestrator",
            "## Worker",
            "## Critic",
            "## Integration and final-verification authorities",
        ):
            with self.subTest(heading=heading):
                self.assertIn(heading, roles)
        self.assertIn("must not simulate another role in its own context", roles)
        self.assertIn("A worker cannot approve its own assignment", roles)
        self.assertIn("A critic cannot declare the whole run complete", roles)

    def test_clarification_relay_is_supervisor_mediated_across_runtimes(self) -> None:
        protocol = _read("references/protocol.md")
        roles = _read("references/roles.md")
        _assert_contains_in_order(
            self,
            protocol,
            (
                "interrogator returns the question packet to the supervisor",
                "supervisor persists",
                "CLARIFYING",
                "surfaces the question to the user",
                "waits for the user's answer",
                "answer provenance",
                "sends the recorded answer to the interrogator",
                "interrogator versions requirements.md",
                "reactivates the orchestrator",
                "repeat this relay",
            ),
        )
        self.assertIn("Spawned agents do not ask the user directly", roles)
        for overlay in ("references/codex.md", "references/claude.md"):
            with self.subTest(overlay=overlay):
                data = _read(overlay)
                self.assertIn("## Clarification relay", data)
                _assert_contains_in_order(
                    self,
                    data,
                    (
                        "supervisor",
                        "persists",
                        "surfaces",
                        "waits",
                        "answer provenance",
                        "interrogator",
                        "reactivates the orchestrator",
                    ),
                )

    def test_pending_clarification_is_durable_and_recoverable(self) -> None:
        protocol = _read("references/protocol.md")
        schemas = _read("references/schemas.md")
        helper = (SKILL / "scripts" / "run_state.py").read_text(encoding="utf-8")
        for field in (
            "pending_clarification",
            "clarification_id",
            "packet_sha256",
            "origin_stage",
            "interrogator_context_id",
            "fresh_context_recovery",
            "answer_provenance",
        ):
            with self.subTest(field=field):
                self.assertIn(field, schemas)
                self.assertIn(field, helper)
        self.assertIn("run_state.py clarify", protocol)
        self.assertIn("run_state.py answer-clarification", protocol)
        self.assertIn("original interrogator context is unavailable", protocol)

    def test_every_revised_result_spawns_a_new_fresh_critic(self) -> None:
        required = (
            "For every new artifact or evidence version, spawn a new fresh critic context",
            "never continue or reuse the prior critic context",
        )
        for relative_path in (
            "SKILL.md",
            "references/roles.md",
            "references/protocol.md",
        ):
            with self.subTest(relative_path=relative_path):
                data = _read(relative_path)
                for phrase in required:
                    self.assertIn(phrase, data)

    def test_approval_is_version_bound_and_invalidated_by_change(self) -> None:
        for relative_path in (
            "SKILL.md",
            "references/roles.md",
            "references/protocol.md",
        ):
            with self.subTest(relative_path=relative_path):
                data = _read(relative_path).lower()
                self.assertIn("artifact and evidence version", data)
                self.assertIn("invalidates", data)
        ledger = _task_ledger_template()
        verdict = ledger["critic_verdict_history"][0]
        self.assertIn("artifact_version", verdict)
        self.assertIn("evidence_version", verdict)

    def test_private_state_and_secret_exclusions_are_required(self) -> None:
        skill = SKILL_MD.read_text(encoding="utf-8")
        roles = _read("references/roles.md")
        protocol = _read("references/protocol.md")
        self.assertIn("`.ultra-loop` state is excluded from Git by default", skill)
        self.assertIn("not encrypted or access-controlled", skill)
        self.assertIn("never store secrets", skill)
        self.assertIn("`.ultra-loop/runs/<run-id>/`", protocol)
        for excluded in (
            "credentials",
            "tokens",
            "private keys",
            "browser profiles",
            "credential-manager data",
            "unrelated personal data",
        ):
            with self.subTest(excluded=excluded):
                self.assertIn(excluded, roles)

    def test_model_routing_is_truthful_and_uncertainty_is_recorded(self) -> None:
        routing = _read("references/model-routing.md")
        codex = _read("references/codex.md")
        claude = _read("references/claude.md")
        hermes = _read("references/hermes.md")
        self.assertIn("Treat `host-default` as an instruction to omit", routing)
        self.assertIn("Never report an alias or host default as a confirmed", routing)
        self.assertIn("fallbacks", routing)
        self.assertIn("uncertainty", routing)
        self.assertIn("## Hermes model tiers", routing)
        self.assertIn("--runtime hermes", routing)
        self.assertIn("Pass a model override only when its exact identifier is listed", codex)
        self.assertIn("record `uncertainty: true`", codex)
        self.assertIn("rolling `opus` alias", claude)
        self.assertIn("rolling `sonnet` alias", claude)
        self.assertIn("record the aliases, fallback rationale, and `uncertainty: true`", claude)
        self.assertIn("no rolling alias fallback", hermes)

    def test_host_safety_policy_applies_to_shared_and_runtime_contracts(self) -> None:
        for relative_path in (
            "SKILL.md",
            "references/codex.md",
            "references/claude.md",
            "references/hermes.md",
        ):
            with self.subTest(relative_path=relative_path):
                data = _read(relative_path).lower()
                self.assertIn("permission", data)
                self.assertIn("sandbox", data)
                self.assertIn("authorization", data)
                self.assertIn("never", data)

    def test_task_ledger_schema_has_exact_recovery_fields(self) -> None:
        ledger = _task_ledger_template()
        self.assertEqual(
            set(ledger),
            {
                "task_id",
                "state",
                "owner",
                "attempts",
                "artifact_versions",
                "evidence_versions",
                "critic_verdict_history",
                "revision_history",
                "dependencies",
                "authoritative_integration_status",
            },
        )
        self.assertEqual(
            set(ledger["critic_verdict_history"][0]),
            {
                "critic_record_id",
                "critic_context_id",
                "artifact_version",
                "evidence_version",
                "verdict",
            },
        )
        self.assertEqual(
            set(ledger["authoritative_integration_status"]),
            {
                "status",
                "artifact_version",
                "evidence_version",
                "approval_record_id",
            },
        )

    def test_task_artifacts_use_unambiguous_versioned_paths(self) -> None:
        schemas = _read("references/schemas.md")
        for path in (
            "`tasks/<task-id>/ledger.json`",
            "`tasks/<task-id>/results/<result-version>.md`",
            "`tasks/<task-id>/evidence/<evidence-version>/`",
            "`tasks/<task-id>/critics/<critic-record-id>.md`",
            "`tasks/<task-id>/result.md`",
            "`tasks/<task-id>/critic.md`",
        ):
            with self.subTest(path=path):
                self.assertIn(path, schemas)
        self.assertIn("immutable version artifacts", schemas)
        self.assertIn("atomic pointer files", schemas)
        self.assertIn("Never overwrite a version artifact", schemas)

    def test_recovery_validates_task_ledger_and_approval_coverage(self) -> None:
        protocol = _read("references/protocol.md")
        for field in (
            "state",
            "owner",
            "attempts",
            "artifact_versions",
            "evidence_versions",
            "critic_verdict_history",
            "revision_history",
            "dependencies",
            "authoritative_integration_status",
        ):
            with self.subTest(field=field):
                self.assertIn(f"`{field}`", protocol)
        self.assertIn("exact artifact and evidence version covered by each approval", protocol)


if __name__ == "__main__":
    unittest.main()
