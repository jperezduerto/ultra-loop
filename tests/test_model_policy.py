import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "skills" / "ultra-loop" / "scripts" / "model_policy.py"
SPEC = importlib.util.spec_from_file_location("ultra_loop_model_policy", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)
select_models = MODULE.select_models


class ModelPolicyTests(unittest.TestCase):
    def test_selects_strongest_lead_and_cheapest_capable_worker(self) -> None:
        candidates = [
            {"id": "gpt-5.6-sol", "available": True, "quality_rank": 100, "cost_rank": 100, "capabilities": ["reasoning", "coding"]},
            {"id": "gpt-5.6-luna", "available": True, "quality_rank": 82, "cost_rank": 20, "capabilities": ["reasoning", "coding"]},
            {"id": "tiny", "available": True, "quality_rank": 20, "cost_rank": 1, "capabilities": ["text"]},
        ]
        result = select_models("codex", candidates)
        self.assertEqual(result["lead"], "gpt-5.6-sol")
        self.assertEqual(result["worker"], "gpt-5.6-luna")

    def test_never_selects_unavailable_override(self) -> None:
        candidates = [{"id": "sonnet", "available": True, "quality_rank": 80, "cost_rank": 30, "capabilities": ["reasoning", "coding"]}]
        result = select_models("claude", candidates, {"lead": "opus"})
        self.assertEqual(result["lead"], "sonnet")
        self.assertIn("opus unavailable", result["fallbacks"])


class ModelPolicyFallbackTests(unittest.TestCase):
    def test_claude_alias_policy_marks_unverified_inventory(self) -> None:
        result = select_models("claude", [])
        self.assertEqual(result["lead"], "opus")
        self.assertEqual(result["worker"], "sonnet")
        self.assertIs(result["uncertainty"], True)

    def test_codex_empty_inventory_uses_host_default_without_inventing_id(self) -> None:
        result = select_models("codex", [])
        self.assertEqual(result["lead"], "host-default")
        self.assertEqual(result["worker"], "host-default")
        self.assertIn("runtime exposed no model inventory", result["fallbacks"])

    def test_falls_back_when_inventory_has_no_available_capable_model(self) -> None:
        result = select_models(
            "codex",
            [{"id": "text-only", "available": True, "capabilities": ["text"]}],
        )
        self.assertEqual(result["lead"], "host-default")
        self.assertIn("no available capable model", result["fallbacks"])

    def test_claude_known_ineligible_inventory_uses_host_default(self) -> None:
        result = select_models(
            "claude",
            [{"id": "text-only", "available": True, "capabilities": ["text"]}],
        )
        self.assertEqual(result["lead"], "host-default")
        self.assertEqual(result["worker"], "host-default")
        self.assertIs(result["uncertainty"], True)
        self.assertIn("no available capable model", result["fallbacks"])
        self.assertEqual(
            result["lead_reason"], "unverified Claude host default fallback"
        )
        self.assertEqual(
            result["worker_reason"], "unverified Claude host default fallback"
        )


class ModelPolicyCliTests(unittest.TestCase):
    def test_select_command_prints_selection_as_json(self) -> None:
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "select",
                "--runtime",
                "codex",
                "--candidates-json",
                '[{"id": "lead", "available": true, "quality_rank": 90, "cost_rank": 40, "capabilities": ["reasoning", "coding"]}, {"id": "worker", "available": true, "quality_rank": 70, "cost_rank": 10, "capabilities": ["reasoning", "coding"]}]',
                "--overrides-json",
                '{"worker": "lead"}',
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            json.loads(completed.stdout),
            {
                "fallbacks": [],
                "lead": "lead",
                "lead_reason": "lead has the highest quality rank among available capable models",
                "uncertainty": False,
                "worker": "lead",
                "worker_reason": "worker override lead is available and capable",
            },
        )
