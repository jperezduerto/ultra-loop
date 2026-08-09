import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "skills" / "ultra-loop" / "scripts" / "run_state.py"
SPEC = importlib.util.spec_from_file_location("ultra_loop_run_state", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_requirements(run: Path, revision: str = "req-001") -> None:
    (run / "requirements.md").write_text(
        f"""# Requirements Specification
- Requirements revision: {revision}
- Task identity and requested outcome: Ship a verified importer.
- User context and motivation: Reliable imports are required.
- What must be delivered: One deterministic importer result.
- Why each deliverable matters: It proves the requested outcome.
- Expected implementation or delivery approach: Use a bounded worker task.
- In-scope and out-of-scope boundaries: Importer only; no deployment.
- Constraints and prohibited actions: Standard library; no secrets.
- Authorization and permission boundaries: Temporary fixture only.
- Dependencies and environmental assumptions: Python 3.11.
- Acceptance criteria and completion evidence: Tests and critic approval.
- Risks and mitigations: Isolated temporary directory.
- Resolved questions and source of each answer: None; complete initial brief.
- Remaining unknowns: []
- Revision history: {revision} initial complete version.
""",
        encoding="utf-8",
    )


def write_plan(run: Path, revision: str = "plan-001") -> None:
    (run / "plan.md").write_text(
        f"""# Implementation Plan
- Plan revision: {revision}
- End-to-end strategy: Execute one bounded task and verify it.
- Task dependency graph: task-1 has no dependencies.
- Worker count and concurrency schedule: One worker, then one critic.
- Ownership map: task-1 owns output.txt.
- Per-task briefs and critic assignments: task-1 uses a fresh critic.
- Integration order: task-1 only.
- Validation strategy: Inspect artifact and raw evidence.
- Rollback, recovery, and cleanup strategy where relevant: Delete fixture.
- Final verification gates: All requirements, approval, and evidence pass.
""",
        encoding="utf-8",
    )


def write_brief(
    path: Path,
    *,
    task_id: str = "task-1",
    owner: str = "worker-1",
    worker_context: str = "worker-context-1",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""# Task Brief
- Task identifier: {task_id}
- Owner: {owner}
- Worker context ID: {worker_context}
- Objective: Produce output.txt.
- Requirements and plan references: req-001 and plan-001.
- Exact ownership boundaries: output.txt.
- Dependencies and allowed inputs: None; requirements and plan.
- Deliverables: A versioned Worker Result.
- Acceptance gates: Evidence says PASS.
- Required verification evidence: Raw test output.
- Safety and authorization limits: Temporary fixture only.
""",
        encoding="utf-8",
    )


def write_result(
    path: Path,
    content: str = "first result",
    *,
    attempt: int = 1,
    acceptance: str = "PASS",
    worker_context: str = "worker-context-1",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""# Worker Result
- Task identifier: task-1
- State: READY_FOR_CRITIC
- Owner: worker-1
- Worker context ID: {worker_context}
- Attempt: {attempt}
- Requirements revision: req-001
- Plan revision: plan-001
- Produced deliverables: output.txt containing {content}.
- Acceptance gate results: {acceptance}.
- Known limitations: None.
- Deviations: None.
- Dependencies discovered: None.
- Integration notes: Safe to integrate after approval.
""",
        encoding="utf-8",
    )


def write_evidence(path: Path, content: str = "PASS\n") -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "test-output.txt").write_text(content, encoding="utf-8")


def evidence_tree(path: Path) -> str:
    files = [
        {
            "path": item.relative_to(path).as_posix(),
            "sha256": sha256(item),
            "size": item.stat().st_size,
        }
        for item in sorted(path.rglob("*"))
        if item.is_file()
    ]
    encoded = json.dumps(files, separators=(",", ":"), sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def write_critic(
    path: Path,
    result: Path,
    evidence: Path,
    *,
    critic_context: str = "critic-context-1",
    verdict: str = "APPROVE",
    record_id: str = "c001",
    artifact_version: str = "r001",
    evidence_version: str = "e001",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""# Critic Verdict
- Critic record ID: {record_id}
- Critic context ID: {critic_context}
- Task identifier: task-1
- Requirements revision: req-001
- Plan revision: plan-001
- Artifact version: {artifact_version}
- Artifact SHA-256: {sha256(result)}
- Evidence version: {evidence_version}
- Evidence tree SHA-256: {evidence_tree(evidence)}
- Direct artifact and evidence inspection performed: yes
- Findings by acceptance gate: All gates pass.
- Verdict: {verdict}
- Required revisions or blocker: None.
""",
        encoding="utf-8",
    )


def write_packet(path: Path, clarification_id: str = "q001") -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "clarification_id": clarification_id,
                "missing_input": "Destination schema",
                "why_blocked": "Mappings cannot be planned safely",
                "searched": ["repository schemas", "fixtures"],
                "affected_requirements": ["delivery approach"],
                "affected_plan_items": ["task dependency graph"],
                "answer_shape": "A non-empty schema version",
                "question": "Which schema version should be used?",
                "urgency": "blocking before execution",
                "resolution": None,
                "resulting_requirements": None,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def write_answer(path: Path, run: Path, clarification_id: str = "q001") -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "clarification_id": clarification_id,
                "answer": "Use schema v2",
                "provenance": "simulated fixture",
                "requirements": {
                    "revision": "req-002",
                    "path": "requirements.md",
                    "sha256": sha256(run / "requirements.md"),
                },
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


class Fixture:
    def __init__(self, root: Path):
        self.root = root
        self.run = MODULE.create_run(
            root,
            "Verified importer " + ("x" * 200),
            "codex",
            {"lead": "lead", "worker": "worker"},
            now=datetime(2026, 8, 8, 12, 0, tzinfo=timezone.utc),
        )

    def to_planning(self) -> None:
        MODULE.transition_run(self.run, "INTERROGATING", "start interrogation")
        MODULE.transition_run(self.run, "SPECIFYING", "write requirements")
        write_requirements(self.run)
        MODULE.transition_run(
            self.run, "PLANNING", "requirements complete", "requirements.md"
        )

    def to_executing(self) -> None:
        self.to_planning()
        write_plan(self.run)
        write_brief(self.run / "tasks/task-1/brief.md")
        MODULE.create_task(
            self.run,
            {
                "schema_version": 1,
                "task_id": "task-1",
                "owner": "worker-1",
                "worker_context_id": "worker-context-1",
                "brief": "tasks/task-1/brief.md",
                "requirements_revision": "req-001",
                "plan_revision": "plan-001",
                "dependencies": [],
                "ownership": ["output.txt"],
                "acceptance_gates": ["Evidence says PASS"],
                "evidence_requirements": ["Raw test output"],
                "safety_limits": ["Temporary fixture only"],
            },
        )
        MODULE.transition_run(self.run, "EXECUTING", "plan complete", "plan.md")

    def add_result(self) -> tuple[Path, Path]:
        result = self.run / "tasks/task-1/results/r001.md"
        evidence = self.run / "tasks/task-1/evidence/e001"
        write_result(result)
        write_evidence(evidence)
        MODULE.append_task_result(
            self.run,
            "task-1",
            "r001",
            "tasks/task-1/results/r001.md",
            "e001",
            "tasks/task-1/evidence/e001",
            "worker-context-1",
            "initial result",
        )
        return result, evidence

    def approve(self, result: Path, evidence: Path) -> Path:
        critic = self.run / "tasks/task-1/critics/c001.md"
        write_critic(critic, result, evidence)
        MODULE.record_critic_verdict(
            self.run,
            "task-1",
            "c001",
            "tasks/task-1/critics/c001.md",
            "critic-context-1",
            "r001",
            "e001",
            "APPROVE",
        )
        return critic


class RunCreationSecurityTests(unittest.TestCase):
    def test_create_is_private_bounded_collision_resistant_and_preserves_ignore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            private = root / ".ultra-loop"
            private.mkdir()
            (private / ".gitignore").write_text("!reviewed.md\n", encoding="utf-8")
            first = Fixture(root).run
            second = Fixture(root).run
            self.assertNotEqual(first.name, second.name)
            self.assertLessEqual(len(first.name), 96)
            self.assertEqual(
                (private / ".gitignore").read_text(encoding="utf-8"),
                "!reviewed.md\nruns/\n",
            )
            self.assertEqual(MODULE.load_status(first)["revision"], 0)

    def test_create_rejects_symlinked_private_root(self) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            outside = Path(tmp) / "outside"
            root.mkdir()
            outside.mkdir()
            try:
                os.symlink(outside, root / ".ultra-loop", target_is_directory=True)
            except OSError as error:
                self.skipTest(f"symlink unavailable: {error}")
            with self.assertRaisesRegex(ValueError, "reparse|symlink"):
                MODULE.create_run(root, "unsafe", "codex", {"lead": "lead"})
            self.assertEqual(list(outside.iterdir()), [])


class GateAndLedgerTests(unittest.TestCase):
    def test_empty_run_cannot_reach_planning_or_verified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            MODULE.transition_run(fixture.run, "INTERROGATING", "start")
            MODULE.transition_run(fixture.run, "SPECIFYING", "draft")
            before = (fixture.run / "status.json").read_bytes()
            with self.assertRaisesRegex(ValueError, "Requirements Specification"):
                MODULE.transition_run(
                    fixture.run, "PLANNING", "forge", "requirements.md"
                )
            self.assertEqual((fixture.run / "status.json").read_bytes(), before)

    def test_positive_bound_worker_critic_integration_reaches_verified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            deliverable = fixture.run / "output.txt"
            deliverable.write_text("wrong output\n", encoding="utf-8")
            failing = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "from pathlib import Path; assert Path('output.txt').read_text() == 'verified importer\\n'",
                ],
                cwd=fixture.run,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(failing.returncode, 0)
            result = fixture.run / "tasks/task-1/results/r001.md"
            evidence = fixture.run / "tasks/task-1/evidence/e001"
            write_result(result, "wrong output", acceptance="FAIL")
            write_evidence(
                evidence,
                f"exit_code={failing.returncode}\nstdout={failing.stdout}\nstderr={failing.stderr}\n",
            )
            MODULE.append_task_result(
                fixture.run,
                "task-1",
                "r001",
                "tasks/task-1/results/r001.md",
                "e001",
                "tasks/task-1/evidence/e001",
                "worker-context-1",
                "initial failing result",
            )
            MODULE.transition_run(
                fixture.run,
                "CRITICIZING",
                "worker result ready",
                "tasks/task-1/results/r001.md",
            )
            first_critic = fixture.run / "tasks/task-1/critics/c001.md"
            write_critic(first_critic, result, evidence, verdict="REVISE")
            MODULE.record_critic_verdict(
                fixture.run,
                "task-1",
                "c001",
                "tasks/task-1/critics/c001.md",
                "critic-context-1",
                "r001",
                "e001",
                "REVISE",
            )
            with self.assertRaisesRegex(ValueError, "current independent approval"):
                MODULE.transition_run(
                    fixture.run,
                    "INTEGRATING",
                    "cannot reuse revise verdict",
                    "tasks/task-1/critic.md",
                )
            MODULE.transition_run(
                fixture.run,
                "REVISING",
                "critic required a correction",
                "tasks/task-1/critics/c001.md",
            )

            deliverable.write_text("verified importer\n", encoding="utf-8")
            passing = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "from pathlib import Path; assert Path('output.txt').read_text() == 'verified importer\\n'; print('PASS')",
                ],
                cwd=fixture.run,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(passing.returncode, 0, passing.stderr)
            revised_result = fixture.run / "tasks/task-1/results/r002.md"
            revised_evidence = fixture.run / "tasks/task-1/evidence/e002"
            write_result(revised_result, "verified importer", attempt=2)
            write_evidence(
                revised_evidence,
                f"exit_code={passing.returncode}\nstdout={passing.stdout}\nstderr={passing.stderr}\n",
            )
            MODULE.append_task_result(
                fixture.run,
                "task-1",
                "r002",
                "tasks/task-1/results/r002.md",
                "e002",
                "tasks/task-1/evidence/e002",
                "worker-context-1",
                "corrected deliverable and passing evidence",
            )
            with self.assertRaisesRegex(ValueError, "not an allowed transition|approval"):
                MODULE.transition_run(
                    fixture.run,
                    "INTEGRATING",
                    "stale prior verdict",
                    "tasks/task-1/critic.md",
                )
            MODULE.transition_run(
                fixture.run,
                "CRITICIZING",
                "revised result ready",
                "tasks/task-1/results/r002.md",
            )
            critic = fixture.run / "tasks/task-1/critics/c002.md"
            write_critic(
                critic,
                revised_result,
                revised_evidence,
                critic_context="critic-context-1",
                record_id="c002",
                artifact_version="r002",
                evidence_version="e002",
            )
            with self.assertRaisesRegex(ValueError, "fresh distinct context"):
                MODULE.record_critic_verdict(
                    fixture.run,
                    "task-1",
                    "c002",
                    "tasks/task-1/critics/c002.md",
                    "critic-context-1",
                    "r002",
                    "e002",
                    "APPROVE",
                )
            write_critic(
                critic,
                revised_result,
                revised_evidence,
                critic_context="critic-context-2",
                record_id="c002",
                artifact_version="r002",
                evidence_version="e002",
            )
            MODULE.record_critic_verdict(
                fixture.run,
                "task-1",
                "c002",
                "tasks/task-1/critics/c002.md",
                "critic-context-2",
                "r002",
                "e002",
                "APPROVE",
            )
            MODULE.transition_run(
                fixture.run,
                "INTEGRATING",
                "corrected result approved",
                "tasks/task-1/critic.md",
            )
            MODULE.integrate_task(fixture.run, "task-1")
            MODULE.transition_run(
                fixture.run,
                "VERIFYING",
                "integration complete",
                "tasks/task-1/result.md",
            )
            ledger = json.loads(
                (fixture.run / "tasks/task-1/ledger.json").read_text(encoding="utf-8")
            )
            final = fixture.run / "final-verification.md"
            coverage = {
                "task-1": {
                    "approval_record_id": "c002",
                    "artifact_sha256": sha256(revised_result),
                    "artifact_version": "r002",
                    "critic_record_sha256": sha256(critic),
                    "evidence_tree_sha256": evidence_tree(revised_evidence),
                    "evidence_version": "e002",
                }
            }
            final.write_text(
                f"""# Final Verification
- Requirements revision: req-001
- Requirements path: requirements.md
- Requirements SHA-256: {sha256(fixture.run / 'requirements.md')}
- Plan revision: plan-001
- Plan path: plan.md
- Plan SHA-256: {sha256(fixture.run / 'plan.md')}
- Integrated task records: {json.dumps(coverage, separators=(',', ':'), sort_keys=True)}
- Acceptance criteria and final gate results: PASS
- Raw verification evidence: tasks/task-1/evidence/e001 and tasks/task-1/evidence/e002
- Cleanup and recovery status: PASS
- Completed work: task-1
- Incomplete gates: []
- Exact blockers and evidence: []
- Smallest action needed to resume: none
- Terminal verdict: VERIFIED
""",
                encoding="utf-8",
            )
            status = MODULE.transition_run(
                fixture.run, "VERIFIED", "all final gates pass", "final-verification.md"
            )
            self.assertEqual(status["state"], "VERIFIED")
            self.assertEqual(validate_errors := MODULE.validate_run(fixture.run), [])
            self.assertEqual(
                ledger["authoritative_integration_status"]["status"], "INTEGRATED"
            )

    def test_self_critic_and_same_version_tampering_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            result, evidence = fixture.add_result()
            MODULE.transition_run(
                fixture.run, "CRITICIZING", "ready", "tasks/task-1/result.md"
            )
            critic = fixture.run / "tasks/task-1/critics/c001.md"
            write_critic(
                critic, result, evidence, critic_context="worker-context-1"
            )
            with self.assertRaisesRegex(ValueError, "independent"):
                MODULE.record_critic_verdict(
                    fixture.run,
                    "task-1",
                    "c001",
                    "tasks/task-1/critics/c001.md",
                    "worker-context-1",
                    "r001",
                    "e001",
                    "APPROVE",
                )
            write_critic(critic, result, evidence)
            fixture.approve(result, evidence)
            result.write_text("tampered in place\n", encoding="utf-8")
            errors = MODULE.validate_run(fixture.run)
            self.assertTrue(any("artifact digest" in error for error in errors), errors)
            with self.assertRaisesRegex(ValueError, "artifact digest"):
                MODULE.transition_run(
                    fixture.run,
                    "INTEGRATING",
                    "stale approval",
                    "tasks/task-1/critic.md",
                )

    def test_same_version_evidence_tampering_invalidates_current_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            result, evidence = fixture.add_result()
            MODULE.transition_run(
                fixture.run, "CRITICIZING", "ready", "tasks/task-1/result.md"
            )
            fixture.approve(result, evidence)
            (evidence / "test-output.txt").write_text("FORGED PASS\n", encoding="utf-8")
            errors = MODULE.validate_run(fixture.run)
            self.assertTrue(any("evidence tree digest" in error for error in errors), errors)
            with self.assertRaisesRegex(ValueError, "evidence tree digest"):
                MODULE.transition_run(
                    fixture.run,
                    "INTEGRATING",
                    "stale evidence approval",
                    "tasks/task-1/critic.md",
                )

    def test_forged_verified_and_dependency_or_integration_edits_fail_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            status_path = fixture.run / "status.json"
            status = MODULE.load_status(fixture.run)
            status["history"].extend(
                [
                    {"at": "2099-01-01T00:00:00Z", "from": "EXECUTING", "reason": "forged", "to": "CRITICIZING"},
                    {"at": "2099-01-01T00:00:01Z", "from": "CRITICIZING", "reason": "forged", "to": "INTEGRATING"},
                    {"at": "2099-01-01T00:00:02Z", "from": "INTEGRATING", "reason": "forged", "to": "VERIFYING"},
                    {"at": "2099-01-01T00:00:03Z", "from": "VERIFYING", "reason": "forged", "to": "VERIFIED"},
                ]
            )
            status["state"] = "VERIFIED"
            status_path.write_text(json.dumps(status), encoding="utf-8")
            errors = MODULE.validate_run(fixture.run)
            self.assertTrue(any("Final Verification" in error for error in errors), errors)

        for field, value, expected in (
            ("dependencies", ["missing-task"], "unknown dependency"),
            (
                "authoritative_integration_status",
                {
                    "status": "INTEGRATED",
                    "artifact_version": None,
                    "evidence_version": None,
                    "approval_record_id": None,
                },
                "approval coverage",
            ),
        ):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                fixture = Fixture(Path(tmp))
                fixture.to_executing()
                ledger_path = fixture.run / "tasks/task-1/ledger.json"
                ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
                ledger[field] = value
                ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
                errors = MODULE.validate_run(fixture.run)
                self.assertTrue(any(expected in error for error in errors), errors)

    def test_early_blocked_requires_and_binds_final_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            final = fixture.run / "final-verification.md"
            final.write_text(
                f"""# Final Verification
- Requirements revision: unavailable
- Requirements path: requirements.md
- Requirements SHA-256: {sha256(fixture.run / 'requirements.md')}
- Plan revision: unavailable
- Plan path: plan.md
- Plan SHA-256: {sha256(fixture.run / 'plan.md')}
- Integrated task records: {{}}
- Acceptance criteria and final gate results: BLOCKED
- Raw verification evidence: setup diagnostic
- Cleanup and recovery status: BLOCKED
- Completed work: none
- Incomplete gates: ["multi-agent support"]
- Exact blockers and evidence: ["independent critic unavailable"]
- Smallest action needed to resume: provide multi-agent support
- Terminal verdict: BLOCKED
""",
                encoding="utf-8",
            )
            status = MODULE.transition_run(
                fixture.run, "BLOCKED", "independent critic unavailable", "final-verification.md"
            )
            self.assertEqual(status["state"], "BLOCKED")
            self.assertEqual(MODULE.validate_run(fixture.run), [])

    def test_malformed_ledger_pointer_dependencies_and_ownership_are_rejected(self) -> None:
        corruptions = {
            "ledger": lambda run: (run / "tasks/task-1/ledger.json").write_text(
                "{", encoding="utf-8"
            ),
            "pointer": lambda run: (run / "tasks/task-1/result.md").write_text(
                "{}\n", encoding="utf-8"
            ),
        }
        for name, corrupt in corruptions.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                fixture = Fixture(Path(tmp))
                fixture.to_executing()
                fixture.add_result()
                corrupt(fixture.run)
                self.assertTrue(MODULE.validate_run(fixture.run))

    def test_invalid_and_out_of_order_timestamps_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_planning()
            status_path = fixture.run / "status.json"
            status = MODULE.load_status(fixture.run)
            status["history"][0]["at"] = "not-a-time"
            status["history"][1]["at"] = "2000-01-01T00:00:00Z"
            status_path.write_text(json.dumps(status), encoding="utf-8")
            errors = MODULE.validate_run(fixture.run)
            self.assertTrue(any("timestamp" in error for error in errors), errors)

    def test_forged_task_state_owner_revision_and_noncanonical_paths_fail(self) -> None:
        corruptions = (
            ("state", "FORGED", "state"),
            ("owner", "forged-owner", "owner"),
            ("revision", 999, "revision"),
        )
        for field, value, expected in corruptions:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                fixture = Fixture(Path(tmp))
                fixture.to_executing()
                fixture.add_result()
                ledger_path = fixture.run / "tasks/task-1/ledger.json"
                ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
                ledger[field] = value
                ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
                errors = MODULE.validate_run(fixture.run)
                self.assertTrue(any(expected in error for error in errors), errors)

        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            fixture.add_result()
            ledger_path = fixture.run / "tasks/task-1/ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            ledger["revision_history"][-1]["from"] = "forged-version"
            ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
            errors = MODULE.validate_run(fixture.run)
            self.assertTrue(any("revision history" in error for error in errors), errors)

        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            fixture.add_result()
            ledger_path = fixture.run / "tasks/task-1/ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            ledger["artifact_versions"][0]["path"] = "tasks/task-1/results/alias.md"
            alias = fixture.run / "tasks/task-1/results/alias.md"
            alias.write_bytes((fixture.run / "tasks/task-1/results/r001.md").read_bytes())
            ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
            self.assertTrue(
                any("canonical" in error for error in MODULE.validate_run(fixture.run))
            )

    def test_nested_ownership_boundaries_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            ledger_path = fixture.run / "tasks/task-1/ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            ledger["ownership"] = ["output.txt", "output.txt/generated"]
            ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
            errors = MODULE.validate_run(fixture.run)
            self.assertTrue(any("overlap ownership" in error for error in errors), errors)


class TransactionalPublicationTests(unittest.TestCase):
    def test_result_pointer_failure_is_idempotently_retriable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            result = fixture.run / "tasks/task-1/results/r001.md"
            evidence = fixture.run / "tasks/task-1/evidence/e001"
            write_result(result)
            write_evidence(evidence)
            original = MODULE._write_json_atomic
            failed = False

            def fail_pointer_once(path: Path, data: dict[str, object]) -> None:
                nonlocal failed
                if path.name == "result.md" and not failed:
                    failed = True
                    raise OSError("injected result pointer failure")
                original(path, data)

            with mock.patch.object(MODULE, "_write_json_atomic", fail_pointer_once):
                with self.assertRaisesRegex(OSError, "injected result pointer"):
                    MODULE.append_task_result(
                        fixture.run,
                        "task-1",
                        "r001",
                        "tasks/task-1/results/r001.md",
                        "e001",
                        "tasks/task-1/evidence/e001",
                        "worker-context-1",
                        "initial result",
                    )
            self.assertFalse((fixture.run / "tasks/task-1/result.md").exists())
            ledger = MODULE.append_task_result(
                fixture.run,
                "task-1",
                "r001",
                "tasks/task-1/results/r001.md",
                "e001",
                "tasks/task-1/evidence/e001",
                "worker-context-1",
                "initial result",
            )
            self.assertEqual(ledger["revision"], 1)
            self.assertEqual(MODULE.validate_run(fixture.run), [])
            with self.assertRaisesRegex(ValueError, "different content"):
                MODULE.append_task_result(
                    fixture.run,
                    "task-1",
                    "r001",
                    "tasks/task-1/results/r001.md",
                    "e001",
                    "tasks/task-1/evidence/e001",
                    "worker-context-1",
                    "conflicting retry reason",
                )

    def test_critic_pointer_failure_is_repairable_from_authoritative_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            result, evidence = fixture.add_result()
            MODULE.transition_run(
                fixture.run, "CRITICIZING", "ready", "tasks/task-1/result.md"
            )
            critic = fixture.run / "tasks/task-1/critics/c001.md"
            write_critic(critic, result, evidence)
            original = MODULE._write_json_atomic
            failed = False

            def fail_pointer_once(path: Path, data: dict[str, object]) -> None:
                nonlocal failed
                if path.name == "critic.md" and not failed:
                    failed = True
                    raise OSError("injected critic pointer failure")
                original(path, data)

            with mock.patch.object(MODULE, "_write_json_atomic", fail_pointer_once):
                with self.assertRaisesRegex(OSError, "injected critic pointer"):
                    MODULE.record_critic_verdict(
                        fixture.run,
                        "task-1",
                        "c001",
                        "tasks/task-1/critics/c001.md",
                        "critic-context-1",
                        "r001",
                        "e001",
                        "APPROVE",
                    )
            self.assertFalse((fixture.run / "tasks/task-1/critic.md").exists())
            self.assertTrue(MODULE.validate_run(fixture.run))
            ledger = MODULE.record_critic_verdict(
                fixture.run,
                "task-1",
                "c001",
                "tasks/task-1/critics/c001.md",
                "critic-context-1",
                "r001",
                "e001",
                "APPROVE",
            )
            self.assertEqual(ledger["revision"], 2)
            self.assertEqual(MODULE.validate_run(fixture.run), [])
            (fixture.run / "tasks/task-1/critic.md").unlink()
            self.assertEqual(MODULE.repair_run(fixture.run), [])
            self.assertEqual(MODULE.validate_run(fixture.run), [])


class SchemaCompatibilityTests(unittest.TestCase):
    def test_unversioned_legacy_run_requires_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            for name in ("manifest.json", "status.json"):
                path = fixture.run / name
                data = json.loads(path.read_text(encoding="utf-8"))
                data.pop("schema_version")
                path.write_text(json.dumps(data), encoding="utf-8")
            errors = MODULE.validate_run(fixture.run)
            self.assertIn(
                "unsupported durable schema version 0; migration required",
                errors,
            )

        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            ledger_path = fixture.run / "tasks/task-1/ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            ledger.pop("schema_version")
            ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
            errors = MODULE.validate_run(fixture.run)
            self.assertTrue(
                any(
                    "unsupported durable schema version 0; migration required" in error
                    for error in errors
                ),
                errors,
            )


class ClarificationSchemaTests(unittest.TestCase):
    def test_planning_clarification_accepts_only_the_bound_new_requirements_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_planning()
            packet = fixture.run / "clarifications/q-plan.json"
            write_packet(packet, "q-plan")
            MODULE.record_clarification(
                fixture.run,
                "clarifications/q-plan.json",
                "PLANNING",
                "interrogator-plan",
                "Spawn a fresh interrogator with the exact packet and requirements.",
            )
            write_requirements(fixture.run, "req-002")
            answer = fixture.run / "clarifications/q-plan-answer.json"
            write_answer(answer, fixture.run, "q-plan")
            status = MODULE.answer_clarification(
                fixture.run,
                "clarifications/q-plan-answer.json",
                "simulated fixture",
            )
            self.assertEqual(status["state"], "INTERROGATING")
            self.assertEqual(MODULE.validate_run(fixture.run), [])
            MODULE.transition_run(fixture.run, "SPECIFYING", "bind revision")
            MODULE.transition_run(
                fixture.run, "PLANNING", "replan", "requirements.md"
            )
            requirements = fixture.run / "requirements.md"
            requirements.write_text(
                requirements.read_text(encoding="utf-8").replace(
                    "Reliable imports", "Dependable imports"
                ),
                encoding="utf-8",
            )
            self.assertTrue(
                any("artifact digest" in error for error in MODULE.validate_run(fixture.run))
            )

    def test_wrong_path_spoofed_fields_and_wrong_answer_binding_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            MODULE.transition_run(fixture.run, "INTERROGATING", "start")
            packet = fixture.run / "clarifications/q001.json"
            write_packet(packet)
            outside_class = fixture.run / "q001.json"
            outside_class.write_bytes(packet.read_bytes())
            with self.assertRaisesRegex(ValueError, "canonical clarification path"):
                MODULE.record_clarification(
                    fixture.run,
                    "q001.json",
                    "INTERROGATING",
                    "interrogator-1",
                    "Spawn a fresh interrogator from the packet.",
                )
            spoofed = json.loads(packet.read_text(encoding="utf-8"))
            spoofed["question"] = ""
            spoofed["Question for the user"] = "spoofed duplicate"
            packet.write_text(json.dumps(spoofed), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid fields|non-empty"):
                MODULE.record_clarification(
                    fixture.run,
                    "clarifications/q001.json",
                    "INTERROGATING",
                    "interrogator-1",
                    "Spawn a fresh interrogator from the packet.",
                )

    def test_answer_binds_requirements_revision_path_and_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            MODULE.transition_run(fixture.run, "INTERROGATING", "start")
            packet = fixture.run / "clarifications/q001.json"
            write_packet(packet)
            MODULE.record_clarification(
                fixture.run,
                "clarifications/q001.json",
                "INTERROGATING",
                "interrogator-1",
                "Spawn a fresh interrogator from the packet.",
            )
            write_requirements(fixture.run, "req-002")
            answer = fixture.run / "clarifications/q001-answer.json"
            write_answer(answer, fixture.run)
            data = json.loads(answer.read_text(encoding="utf-8"))
            data["requirements"]["path"] = "plan.md"
            answer.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "requirements path"):
                MODULE.answer_clarification(
                    fixture.run,
                    "clarifications/q001-answer.json",
                    "simulated fixture",
                )


class ConcurrencyTests(unittest.TestCase):
    def run_pair(self, first: list[str], second: list[str]) -> list[subprocess.CompletedProcess[str]]:
        processes = [
            subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for command in (first, second)
        ]
        results = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=20)
            results.append(subprocess.CompletedProcess([], process.returncode, stdout, stderr))
        return results

    def test_two_process_transition_clarify_and_answer_races_acknowledge_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_planning()
            write_plan(fixture.run)
            write_brief(fixture.run / "tasks/task-1/brief.md")
            MODULE.create_task(
                fixture.run,
                {
                    "schema_version": 1,
                    "task_id": "task-1",
                    "owner": "worker-1",
                    "worker_context_id": "worker-context-1",
                    "brief": "tasks/task-1/brief.md",
                    "requirements_revision": "req-001",
                    "plan_revision": "plan-001",
                    "dependencies": [],
                    "ownership": ["output.txt"],
                    "acceptance_gates": ["pass"],
                    "evidence_requirements": ["raw output"],
                    "safety_limits": ["fixture"],
                },
            )
            command = [
                sys.executable,
                str(SCRIPT),
                "transition",
                "--run-dir",
                str(fixture.run),
                "--to",
                "EXECUTING",
                "--reason",
                "race",
                "--artifact",
                "plan.md",
            ]
            results = self.run_pair(command, command)
            self.assertEqual(sorted(item.returncode for item in results), [0, 2])
            self.assertEqual(MODULE.load_status(fixture.run)["state"], "EXECUTING")

        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            MODULE.transition_run(fixture.run, "INTERROGATING", "start")
            for identifier in ("q001", "q002"):
                write_packet(fixture.run / f"clarifications/{identifier}.json", identifier)
            base = [sys.executable, str(SCRIPT), "clarify", "--run-dir", str(fixture.run)]
            first = base + [
                "--packet", "clarifications/q001.json", "--origin-stage", "INTERROGATING",
                "--interrogator-context-id", "i1", "--fresh-context-recovery", "fresh i1",
            ]
            second = base + [
                "--packet", "clarifications/q002.json", "--origin-stage", "INTERROGATING",
                "--interrogator-context-id", "i2", "--fresh-context-recovery", "fresh i2",
            ]
            results = self.run_pair(first, second)
            self.assertEqual(sorted(item.returncode for item in results), [0, 2])

            pending = MODULE.load_status(fixture.run)["pending_clarification"]
            clarification_id = pending["clarification_id"]
            write_requirements(fixture.run, "req-002")
            for suffix in ("a", "b"):
                answer = fixture.run / f"clarifications/{clarification_id}-answer-{suffix}.json"
                write_answer(answer, fixture.run, clarification_id)
            # Only the canonical answer path may be accepted, so race the same answer twice.
            canonical = fixture.run / f"clarifications/{clarification_id}-answer.json"
            write_answer(canonical, fixture.run, clarification_id)
            answer_command = [
                sys.executable,
                str(SCRIPT),
                "answer-clarification",
                "--run-dir",
                str(fixture.run),
                "--answer-artifact",
                f"clarifications/{clarification_id}-answer.json",
                "--answer-provenance",
                "simulated fixture",
            ]
            results = self.run_pair(answer_command, answer_command)
            self.assertEqual(sorted(item.returncode for item in results), [0, 2])
            self.assertIsNone(MODULE.load_status(fixture.run)["pending_clarification"])


class RecoverySecurityTests(unittest.TestCase):
    def test_parent_swap_before_atomic_replace_cannot_write_outside_parent(self) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            parent = base / "parent"
            retained = base / "parent-retained"
            outside = base / "outside"
            parent.mkdir()
            outside.mkdir()
            target = parent / "pointer.json"
            original_reject = MODULE._reject_reparse
            parent_checks = 0

            def swap_before_replace(path: Path, label: str) -> None:
                nonlocal parent_checks
                if path == parent:
                    parent_checks += 1
                    if parent_checks == 2:
                        parent.rename(retained)
                        os.symlink(outside, parent, target_is_directory=True)
                original_reject(path, label)

            with mock.patch.object(MODULE, "_reject_reparse", swap_before_replace):
                with self.assertRaisesRegex(ValueError, "reparse|identity"):
                    MODULE._write_bytes_atomic(target, b"trusted")
            self.assertFalse((outside / target.name).exists())

    def test_parent_swap_between_validation_and_open_fails_closed(self) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            result = fixture.run / "tasks/task-1/results/r001.md"
            write_result(result)
            _, validated_path = MODULE._secure_artifact(
                fixture.run,
                "tasks/task-1/results/r001.md",
                "swap probe",
            )
            results_dir = result.parent
            retained = results_dir.with_name("results-retained")
            results_dir.rename(retained)
            outside = Path(tmp) / "outside-results"
            outside.mkdir()
            (outside / "r001.md").write_text("outside bytes\n", encoding="utf-8")
            try:
                os.symlink(outside, results_dir, target_is_directory=True)
            except OSError as error:
                retained.rename(results_dir)
                self.skipTest(f"symlink unavailable: {error}")
            with self.assertRaisesRegex(ValueError, "reparse|symlink|identity"):
                MODULE._sha256(validated_path)

    def test_symlink_artifact_escape_is_rejected(self) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            fixture.to_executing()
            outside = Path(tmp) / "outside.md"
            outside.write_text("outside", encoding="utf-8")
            result = fixture.run / "tasks/task-1/results/r001.md"
            result.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.symlink(outside, result)
            except OSError as error:
                self.skipTest(f"symlink unavailable: {error}")
            evidence = fixture.run / "tasks/task-1/evidence/e001"
            write_evidence(evidence)
            with self.assertRaisesRegex(ValueError, "reparse|symlink"):
                MODULE.append_task_result(
                    fixture.run,
                    "task-1",
                    "r001",
                    "tasks/task-1/results/r001.md",
                    "e001",
                    "tasks/task-1/evidence/e001",
                    "worker-context-1",
                    "unsafe",
                )

    def test_cli_validate_reports_closed_schema_corruption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            status = MODULE.load_status(fixture.run)
            status["forged"] = True
            (fixture.run / "status.json").write_text(json.dumps(status), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "validate", "--run-dir", str(fixture.run)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 3)
            self.assertTrue(json.loads(result.stdout)["errors"])


if __name__ == "__main__":
    unittest.main()
