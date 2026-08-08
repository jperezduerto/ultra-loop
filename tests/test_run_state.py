import importlib.util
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
transition_run = MODULE.transition_run
validate_run = MODULE.validate_run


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

    def test_clarification_returns_to_interrogation(self) -> None:
        run = self.make_run()
        for state in ("INTERROGATING", "SPECIFYING", "PLANNING", "CLARIFYING"):
            transition_run(run, state, f"enter {state}")
        result = transition_run(run, "INTERROGATING", "clarification requested")
        self.assertEqual(result["state"], "INTERROGATING")
        self.assertEqual(len(result["history"]), 5)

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
