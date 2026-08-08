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
        self.assertIn("Copyright (c) 2026 duolahypercho", notices)
        self.assertIn("MIT License", notices)

    def test_ci_checks_both_supported_platforms_and_native_installers(self) -> None:
        """A one-platform workflow cannot catch a broken public installer or shell contract."""
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        for fragment in (
            "windows-latest",
            "ubuntu-latest",
            "3.11",
            "python -m unittest discover -s tests -v",
            "python skills/ultra-loop/scripts/run_state.py --help",
            "python skills/ultra-loop/scripts/model_policy.py --help",
            "bash -n install.sh",
            "install.sh --source-root",
            "[scriptblock]::Create",
            "tests.test_installers",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, workflow)

    def test_skill_is_explicit_only(self) -> None:
        data = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("allow_implicit_invocation: false", data)

    def test_protocol_contains_required_backward_edges(self) -> None:
        data = (SKILL / "references" / "protocol.md").read_text(encoding="utf-8")
        self.assertIn("PLANNING -> CLARIFYING -> INTERROGATING", data)
        self.assertIn("CRITICIZING -> REVISING -> CRITICIZING", data)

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
        command = (ROOT / "commands" / "ultra-loop.md").read_text(encoding="utf-8")

        self.assertIn("explicit `$ultra-loop` or `/ultra-loop` invocation", skill)
        self.assertIn("`$ultra-loop <task>`", codex)
        self.assertIn("Do not advertise or synthesize `/ultra-loop` in Codex", codex)
        self.assertIn("`/ultra-loop <task>`", claude)
        self.assertIn("~/.claude/skills/ultra-loop/SKILL.md", command)
        self.assertIn("$ARGUMENTS", command)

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
        self.assertIn("Keep run artifacts private under `.ultra-loop/`", skill)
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
        self.assertIn("Treat `host-default` as an instruction to omit", routing)
        self.assertIn("Never report an alias or host default as a confirmed", routing)
        self.assertIn("fallbacks", routing)
        self.assertIn("uncertainty", routing)
        self.assertIn("Pass a model override only when its exact identifier is listed", codex)
        self.assertIn("record `uncertainty: true`", codex)
        self.assertIn("rolling `opus` alias", claude)
        self.assertIn("rolling `sonnet` alias", claude)
        self.assertIn("record the aliases, fallback rationale, and `uncertainty: true`", claude)

    def test_host_safety_policy_applies_to_shared_and_runtime_contracts(self) -> None:
        for relative_path in (
            "SKILL.md",
            "references/codex.md",
            "references/claude.md",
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
