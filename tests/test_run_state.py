import importlib.util
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "skills" / "ultra-loop" / "scripts" / "run_state.py"
SPEC = importlib.util.spec_from_file_location("ultra_loop_run_state", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)
create_run = MODULE.create_run
load_status = MODULE.load_status
answer_clarification = MODULE.answer_clarification
record_clarification = MODULE.record_clarification
transition_run = MODULE.transition_run
validate_run = MODULE.validate_run


def write_clarification_packet(path: Path) -> None:
    path.write_text(
        """# Clarification Packet
- Missing input or decision: Destination schema.
- Why planning cannot safely proceed without it: Field mappings are unknown.
- What was already searched or inferred: Repository schemas and fixtures.
- Affected requirements and plan items: Import mapping and acceptance tests.
- Exact answer shape needed: A versioned schema path.
- Question for the user: Which schema version should be used?
- User answer: Pending.
- Answer provenance: Pending.
- Urgency or dependency order: Blocking before execution.
- Resolution and resulting requirements revision: Pending.
""",
        encoding="utf-8",
    )


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RunStateTests(unittest.TestCase):
    def test_create_run_writes_private_durable_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = create_run(
                root,
                "Ship verified importer",
                "codex",
                {"lead": "gpt-5.6-sol", "worker": "gpt-5.6-luna"},
                now=datetime(2026, 8, 8, 12, 0, tzinfo=timezone.utc),
            )
            self.assertEqual(run.name, "20260808T120000Z-ship-verified-importer")
            self.assertEqual((root / ".ultra-loop" / ".gitignore").read_text(), "*\n!.gitignore\n")
            self.assertTrue((run / "manifest.json").is_file())
            self.assertTrue((run / "requirements.md").is_file())
            self.assertTrue((run / "plan.md").is_file())
            self.assertTrue((run / "clarifications").is_dir())
            self.assertTrue((run / "tasks").is_dir())
            self.assertEqual(load_status(run)["state"], "INITIALIZING")


class RunStateTransitionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def make_run(self) -> Path:
        root = Path(self._tmp.name)
        return create_run(root, "Transition test", "codex", {"lead": "lead", "worker": "worker"})

    def make_verified_run(self) -> Path:
        run = self.make_run()
        for state in ("INTERROGATING", "SPECIFYING", "PLANNING", "EXECUTING", "INTEGRATING", "VERIFYING", "VERIFIED"):
            transition_run(run, state, f"enter {state}")
        return run

    def make_resolved_planning_clarification(self) -> Path:
        run = self.make_run()
        for state in ("INTERROGATING", "SPECIFYING", "PLANNING"):
            transition_run(run, state, f"enter {state}")
        packet = run / "clarifications" / "q001.md"
        write_clarification_packet(packet)
        record_clarification(
            run,
            "clarifications/q001.md",
            "PLANNING",
            "interrogator-context-binding",
            "Spawn a fresh interrogator with the bound planning packet.",
        )
        answer = run / "clarifications" / "q001-answer.md"
        answer.write_text("# Clarification Answer\n\nUse schema v2.\n", encoding="utf-8")
        answer_clarification(
            run,
            "clarifications/q001-answer.md",
            "Task 7 simulated fixture",
        )
        return run

    def test_direct_clarification_transition_is_rejected_without_mutation(self) -> None:
        run = self.make_run()
        for state in ("INTERROGATING", "SPECIFYING", "PLANNING"):
            transition_run(run, state, f"enter {state}")
        status_path = run / "status.json"
        before = status_path.read_bytes()

        with self.assertRaisesRegex(ValueError, "atomic clarification commands"):
            transition_run(run, "CLARIFYING", "must use clarify")

        self.assertEqual(status_path.read_bytes(), before)

    def test_invalid_transition_preserves_previous_status(self) -> None:
        run = self.make_run()
        before = (run / "status.json").read_bytes()
        with self.assertRaisesRegex(ValueError, "INITIALIZING -> VERIFIED"):
            transition_run(run, "VERIFIED", "skip all gates")
        self.assertEqual((run / "status.json").read_bytes(), before)

    def test_terminal_state_cannot_transition(self) -> None:
        run = self.make_verified_run()
        with self.assertRaisesRegex(ValueError, "terminal"):
            transition_run(run, "REVISING", "reopen")

    def test_non_object_status_is_rejected(self) -> None:
        run = self.make_run()
        (run / "status.json").write_text("[]\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "status must be a JSON object"):
            transition_run(run, "INTERROGATING", "recover corrupt status")

    def test_malformed_scalar_pending_clarification_blocks_transition_without_mutation(self) -> None:
        run = self.make_run()
        status_path = run / "status.json"
        status = load_status(run)
        status["pending_clarification"] = "CORRUPT"
        status_path.write_text(json.dumps(status), encoding="utf-8")
        before = status_path.read_bytes()

        with self.assertRaisesRegex(ValueError, "pending clarification"):
            transition_run(run, "INTERROGATING", "must fail closed")

        self.assertEqual(status_path.read_bytes(), before)

    def test_initial_clarification_is_durable_and_blocks_forward_transition(self) -> None:
        run = self.make_run()
        transition_run(run, "INTERROGATING", "start requirements discovery")
        packet = run / "clarifications" / "q001.md"
        write_clarification_packet(packet)

        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "clarify",
                "--run-dir",
                str(run),
                "--packet",
                "clarifications/q001.md",
                "--origin-stage",
                "INTERROGATING",
                "--interrogator-context-id",
                "interrogator-context-001",
                "--fresh-context-recovery",
                "Spawn a fresh interrogator with the packet and requirements paths.",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        status = json.loads(result.stdout)
        self.assertEqual(status["state"], "INTERROGATING")
        self.assertEqual(
            status["pending_clarification"],
            {
                "clarify_transition_index": None,
                "clarification_id": "q001",
                "fresh_context_recovery": "Spawn a fresh interrogator with the packet and requirements paths.",
                "interrogator_context_id": "interrogator-context-001",
                "origin_stage": "INTERROGATING",
                "packet": "clarifications/q001.md",
                "packet_sha256": sha256(packet),
                "recorded_at": status["pending_clarification"]["recorded_at"],
            },
        )
        self.assertEqual(validate_run(run), [])
        with self.assertRaisesRegex(ValueError, "pending clarification q001"):
            transition_run(run, "SPECIFYING", "must not bypass pending answer")

    def test_planning_clarification_round_trip_records_answer_provenance(self) -> None:
        run = self.make_run()
        for state in ("INTERROGATING", "SPECIFYING", "PLANNING"):
            transition_run(run, state, f"enter {state}")
        packet = run / "clarifications" / "q-plan-001.md"
        write_clarification_packet(packet)

        clarify = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "clarify",
                "--run-dir",
                str(run),
                "--packet",
                "clarifications/q-plan-001.md",
                "--origin-stage",
                "PLANNING",
                "--interrogator-context-id",
                "interrogator-context-002",
                "--fresh-context-recovery",
                "Spawn a fresh interrogator from requirements v1 and the pending packet.",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(clarify.returncode, 0, clarify.stderr)
        self.assertEqual(json.loads(clarify.stdout)["state"], "CLARIFYING")

        answer = run / "clarifications" / "q-plan-001-answer.md"
        answer.write_text(
            "# Clarification Answer\n\nUse destination schema v2.\n",
            encoding="utf-8",
        )
        resolved = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "answer-clarification",
                "--run-dir",
                str(run),
                "--answer-artifact",
                "clarifications/q-plan-001-answer.md",
                "--answer-provenance",
                "Task 7 simulated user answer fixture",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        status = json.loads(resolved.stdout)
        self.assertEqual(status["state"], "INTERROGATING")
        self.assertIsNone(status["pending_clarification"])
        self.assertEqual(len(status["clarification_history"]), 1)
        record = status["clarification_history"][0]
        self.assertEqual(record["clarification_id"], "q-plan-001")
        self.assertEqual(record["answer_artifact"], "clarifications/q-plan-001-answer.md")
        self.assertEqual(record["answer_provenance"], "Task 7 simulated user answer fixture")
        self.assertEqual(record["answer_sha256"], sha256(answer))
        self.assertEqual(validate_run(run), [])

    def test_corrupt_pending_origin_cannot_be_answered_or_mutate_status(self) -> None:
        run = self.make_run()
        transition_run(run, "INTERROGATING", "start requirements discovery")
        packet = run / "clarifications" / "q001.md"
        write_clarification_packet(packet)
        record_clarification(
            run,
            "clarifications/q001.md",
            "INTERROGATING",
            "interrogator-context-003",
            "Spawn a fresh interrogator with the bound packet and requirements.",
        )
        answer = run / "clarifications" / "q001-answer.md"
        answer.write_text("# Clarification Answer\n\nUse schema v2.\n", encoding="utf-8")
        status_path = run / "status.json"
        status = load_status(run)
        status["pending_clarification"]["origin_stage"] = "CORRUPT"
        status_path.write_text(json.dumps(status), encoding="utf-8")
        before = status_path.read_bytes()

        with self.assertRaisesRegex(ValueError, "invalid origin stage"):
            answer_clarification(
                run,
                "clarifications/q001-answer.md",
                "Task 7 simulated fixture",
            )

        self.assertEqual(status_path.read_bytes(), before)

    def test_legal_but_incoherent_resolved_origin_blocks_transition_without_mutation(self) -> None:
        run = self.make_resolved_planning_clarification()
        status_path = run / "status.json"
        status = load_status(run)
        status["clarification_history"][0]["origin_stage"] = "INTERROGATING"
        status_path.write_text(json.dumps(status), encoding="utf-8")
        before = status_path.read_bytes()

        self.assertTrue(any("lifecycle" in error for error in validate_run(run)))
        with self.assertRaisesRegex(ValueError, "clarification"):
            transition_run(run, "SPECIFYING", "must fail closed")

        self.assertEqual(status_path.read_bytes(), before)

    def test_legal_but_incoherent_resolved_origin_blocks_record_without_mutation(self) -> None:
        run = self.make_resolved_planning_clarification()
        packet = run / "clarifications" / "q002.md"
        write_clarification_packet(packet)
        status_path = run / "status.json"
        status = load_status(run)
        status["clarification_history"][0]["origin_stage"] = "INTERROGATING"
        status_path.write_text(json.dumps(status), encoding="utf-8")
        before = status_path.read_bytes()

        with self.assertRaisesRegex(ValueError, "clarification"):
            record_clarification(
                run,
                "clarifications/q002.md",
                "INTERROGATING",
                "interrogator-context-next",
                "Spawn a fresh interrogator with the next packet.",
            )

        self.assertEqual(status_path.read_bytes(), before)

    def test_legal_but_incoherent_resolved_origin_blocks_answer_without_mutation(self) -> None:
        run = self.make_resolved_planning_clarification()
        packet = run / "clarifications" / "q002.md"
        write_clarification_packet(packet)
        record_clarification(
            run,
            "clarifications/q002.md",
            "INTERROGATING",
            "interrogator-context-next",
            "Spawn a fresh interrogator with the next packet.",
        )
        answer = run / "clarifications" / "q002-answer.md"
        answer.write_text("# Clarification Answer\n\nUse schema v3.\n", encoding="utf-8")
        status_path = run / "status.json"
        status = load_status(run)
        status["clarification_history"][0]["origin_stage"] = "INTERROGATING"
        status_path.write_text(json.dumps(status), encoding="utf-8")
        before = status_path.read_bytes()

        with self.assertRaisesRegex(ValueError, "clarification"):
            answer_clarification(
                run,
                "clarifications/q002-answer.md",
                "Task 7 simulated fixture",
            )

        self.assertEqual(status_path.read_bytes(), before)

    def test_blank_packet_identity_is_rejected_before_atomic_write(self) -> None:
        run = self.make_run()
        transition_run(run, "INTERROGATING", "start requirements discovery")
        packet = run / "clarifications" / "   .md"
        write_clarification_packet(packet)
        status_path = run / "status.json"
        before = status_path.read_bytes()

        with self.assertRaisesRegex(ValueError, "clarification id must be non-empty"):
            record_clarification(
                run,
                "clarifications/   .md",
                "INTERROGATING",
                "interrogator-context-blank",
                "Spawn a fresh interrogator with the blank-id packet.",
            )

        self.assertEqual(status_path.read_bytes(), before)


class RunStateValidationTests(unittest.TestCase):
    def make_run(self, root: Path) -> Path:
        return create_run(root, "Validate run", "codex", {"lead": "lead"})

    def test_validate_run_diagnoses_unhashable_history_sources(self) -> None:
        for source in ([], {}):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as tmp:
                run = self.make_run(Path(tmp))
                status = {
                    "history": [
                        {
                            "at": "2026-08-08T12:00:00Z",
                            "from": source,
                            "reason": "corrupt recovery fixture",
                            "to": "INTERROGATING",
                        }
                    ],
                    "state": "INTERROGATING",
                }
                (run / "status.json").write_text(
                    json.dumps(status), encoding="utf-8"
                )
                self.assertIn(
                    "history entry 0 has an invalid source state",
                    validate_run(run),
                )

    def test_validate_run_diagnoses_unhashable_current_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self.make_run(Path(tmp))
            (run / "status.json").write_text(
                '{"history": [], "state": []}\n', encoding="utf-8"
            )
            self.assertIn("status has an unknown current state", validate_run(run))

    def test_validate_run_rejects_invalid_manifest_field_shapes(self) -> None:
        cases = {
            "task": ([], "manifest task must be a non-empty string"),
            "runtime": ([], "manifest runtime must be codex or claude"),
            "models": ([], "manifest models must be a JSON object"),
            "created_at": ([], "manifest created_at must be a UTC ISO-8601 string"),
        }
        for field, (value, expected) in cases.items():
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                run = self.make_run(Path(tmp))
                manifest_path = run / "manifest.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest[field] = value
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                self.assertIn(expected, validate_run(run))

    def test_validate_run_rejects_non_object_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self.make_run(Path(tmp))
            (run / "manifest.json").write_text("[]\n", encoding="utf-8")
            self.assertEqual(validate_run(run), ["manifest is not a JSON object"])

    def test_validate_run_reports_missing_required_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self.make_run(Path(tmp))
            (run / "plan.md").unlink()
            self.assertEqual(validate_run(run), ["missing required artifact: plan.md"])

    def test_validate_run_rejects_unsafe_or_malformed_pending_packet(self) -> None:
        cases = (
            (
                "../outside.md",
                "pending clarification packet must be a safe run-relative path",
            ),
            (
                "clarifications/q001.md",
                "pending clarification packet is not a valid Clarification Packet",
            ),
        )
        for packet_path, expected in cases:
            with self.subTest(packet_path=packet_path), tempfile.TemporaryDirectory() as tmp:
                run = self.make_run(Path(tmp))
                transition_run(run, "INTERROGATING", "start interrogation")
                malformed = run / "clarifications" / "q001.md"
                malformed.write_text("# Not a packet\n", encoding="utf-8")
                status = load_status(run)
                status["pending_clarification"] = {
                    "clarification_id": "q001",
                    "fresh_context_recovery": "Spawn a replacement interrogator.",
                    "interrogator_context_id": None,
                    "origin_stage": "INTERROGATING",
                    "packet": packet_path,
                    "packet_sha256": sha256(malformed),
                    "recorded_at": "2026-08-08T12:00:00Z",
                }
                (run / "status.json").write_text(json.dumps(status), encoding="utf-8")
                self.assertIn(expected, validate_run(run))

    def test_validate_run_rejects_pending_packet_digest_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self.make_run(Path(tmp))
            transition_run(run, "INTERROGATING", "start interrogation")
            packet = run / "clarifications" / "q001.md"
            write_clarification_packet(packet)
            status = load_status(run)
            status["pending_clarification"] = {
                "clarification_id": "q001",
                "fresh_context_recovery": "Spawn a replacement interrogator.",
                "interrogator_context_id": None,
                "origin_stage": "INTERROGATING",
                "packet": "clarifications/q001.md",
                "packet_sha256": "0" * 64,
                "recorded_at": "2026-08-08T12:00:00Z",
            }
            (run / "status.json").write_text(json.dumps(status), encoding="utf-8")
            self.assertIn(
                "pending clarification packet digest does not match",
                validate_run(run),
            )

    def test_validate_run_rejects_every_corrupt_resolved_clarification_field(self) -> None:
        corruptions = {
            "clarification_id": ("", "clarification id must be non-empty"),
            "origin_stage": ([], "invalid origin stage"),
            "interrogator_context_id": ([], "invalid interrogator context id"),
            "fresh_context_recovery": ("", "fresh-context recovery strategy"),
            "packet": ("../outside.md", "safe run-relative path"),
            "packet_sha256": ("0" * 64, "clarification packet digest does not match"),
            "answer_artifact": ("../answer.md", "safe run-relative path"),
            "answer_sha256": ("0" * 64, "clarification answer artifact digest does not match"),
            "answer_provenance": ("", "no answer provenance"),
            "recorded_at": ("not-a-timestamp", "invalid recorded_at"),
            "resolved_at": ("not-a-timestamp", "invalid resolved_at"),
        }
        for field, (value, expected) in corruptions.items():
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                run = self.make_run(Path(tmp))
                for state in ("INTERROGATING", "SPECIFYING", "PLANNING"):
                    transition_run(run, state, f"enter {state}")
                packet = run / "clarifications" / "q001.md"
                write_clarification_packet(packet)
                record_clarification(
                    run,
                    "clarifications/q001.md",
                    "PLANNING",
                    "interrogator-context-004",
                    "Spawn a fresh interrogator with the bound planning packet.",
                )
                answer = run / "clarifications" / "q001-answer.md"
                answer.write_text(
                    "# Clarification Answer\n\nUse schema v2.\n", encoding="utf-8"
                )
                answer_clarification(
                    run,
                    "clarifications/q001-answer.md",
                    "Task 7 simulated fixture",
                )
                status_path = run / "status.json"
                status = load_status(run)
                status["clarification_history"][0][field] = value
                status_path.write_text(json.dumps(status), encoding="utf-8")
                before = status_path.read_bytes()

                self.assertTrue(
                    any(expected in error for error in validate_run(run)),
                    validate_run(run),
                )
                with self.assertRaisesRegex(ValueError, "clarification history"):
                    transition_run(run, "SPECIFYING", "must fail closed")
                self.assertEqual(status_path.read_bytes(), before)

    def test_resolved_clarification_binds_artifacts_timestamps_and_order_to_history(self) -> None:
        corruptions = {
            "planning-edge-artifact": lambda status: status["history"][3].update(
                artifact="clarifications/wrong.md"
            ),
            "planning-edge-timestamp": lambda status: status["history"][3].update(
                at="2026-01-01T00:00:00Z"
            ),
            "record-time-after-resolution": lambda status: status[
                "clarification_history"
            ][0].update(recorded_at="2099-01-01T00:00:00Z"),
        }
        for name, corrupt in corruptions.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                run = self.make_run(Path(tmp))
                for state in ("INTERROGATING", "SPECIFYING", "PLANNING"):
                    transition_run(run, state, f"enter {state}")
                packet = run / "clarifications" / "q001.md"
                write_clarification_packet(packet)
                record_clarification(
                    run,
                    "clarifications/q001.md",
                    "PLANNING",
                    "interrogator-context-order",
                    "Spawn a fresh interrogator with the planning packet.",
                )
                answer = run / "clarifications" / "q001-answer.md"
                answer.write_text(
                    "# Clarification Answer\n\nUse schema v2.\n", encoding="utf-8"
                )
                answer_clarification(
                    run,
                    "clarifications/q001-answer.md",
                    "Task 7 simulated fixture",
                )
                status_path = run / "status.json"
                status = load_status(run)
                corrupt(status)
                status_path.write_text(json.dumps(status), encoding="utf-8")
                before = status_path.read_bytes()

                self.assertTrue(any("clarification" in error for error in validate_run(run)))
                with self.assertRaisesRegex(ValueError, "clarification"):
                    transition_run(run, "SPECIFYING", "must fail closed")
                self.assertEqual(status_path.read_bytes(), before)

    def test_cli_returns_json_and_documented_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "init",
                    "--project-root",
                    str(root),
                    "--task",
                    "CLI run",
                    "--runtime",
                    "codex",
                    "--models-json",
                    '{"lead": "lead"}',
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(init.returncode, 0, init.stderr)
            run_dir = Path(json.loads(init.stdout)["run_dir"])

            valid = subprocess.run(
                [sys.executable, str(SCRIPT), "validate", "--run-dir", str(run_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(valid.returncode, 0, valid.stderr)
            self.assertEqual(json.loads(valid.stdout), {"errors": []})

            invalid = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "init",
                    "--project-root",
                    str(root),
                    "--task",
                    "bad JSON",
                    "--runtime",
                    "codex",
                    "--models-json",
                    "not-json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(invalid.returncode, 2)

            (run_dir / "plan.md").unlink()
            inconsistent = subprocess.run(
                [sys.executable, str(SCRIPT), "validate", "--run-dir", str(run_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(inconsistent.returncode, 3)
            self.assertEqual(
                json.loads(inconsistent.stdout),
                {"errors": ["missing required artifact: plan.md"]},
            )
