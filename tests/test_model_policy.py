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

    def test_rejects_unavailable_override(self) -> None:
        candidates = [{"id": "sonnet", "available": True, "quality_rank": 80, "cost_rank": 30, "capabilities": ["reasoning", "coding"]}]
        with self.assertRaisesRegex(ValueError, "lead override 'opus' is unavailable"):
            select_models("claude", candidates, {"lead": "opus"})

    def test_uses_assignment_capabilities_instead_of_hard_coded_coding(self) -> None:
        candidates = [
            {"id": "researcher", "available": True, "quality_rank": 90, "cost_rank": 10, "capabilities": [" Reasoning ", "Research", "research"]},
            {"id": "coder", "available": True, "quality_rank": 80, "cost_rank": 5, "capabilities": ["reasoning", "coding"]},
        ]
        result = select_models(
            "codex",
            candidates,
            required_capabilities={
                "lead": ["reasoning", "research"],
                "worker": ["reasoning", "research"],
            },
        )
        self.assertEqual(result["lead"], "researcher")
        self.assertEqual(result["worker"], "researcher")
        self.assertEqual(result["normalized_candidates"][0]["capabilities"], ["reasoning", "research"])

    def test_rejects_override_without_assignment_capability(self) -> None:
        candidates = [{"id": "coder", "available": True, "quality_rank": 80, "cost_rank": 30, "capabilities": ["reasoning", "coding"]}]
        with self.assertRaisesRegex(ValueError, "worker override 'coder' lacks required capabilities: documentation"):
            select_models(
                "codex",
                candidates,
                {"worker": "coder"},
                {"worker": ["reasoning", "documentation"]},
            )

    def test_rejects_unknown_runtime(self) -> None:
        with self.assertRaisesRegex(ValueError, "unsupported runtime: other"):
            select_models("other", [])

    def test_rejects_invalid_inventory_identifiers_ranks_and_duplicates(self) -> None:
        cases = [
            ([{"id": " ", "available": True, "capabilities": ["reasoning"]}], "candidate 0 id must be a non-empty string"),
            ([{"id": "one", "available": "yes", "capabilities": ["reasoning"]}], "candidate one available must be a boolean"),
            ([{"id": "one", "available": True, "capabilities": ["reasoning"], "quality_rank": float("nan")}], "candidate one quality_rank must be a finite number"),
            ([{"id": "one", "available": True, "capabilities": ["reasoning"], "cost_rank": float("inf")}], "candidate one cost_rank must be a finite number"),
            ([{"id": "one", "available": True, "capabilities": ["reasoning"]}, {"id": " one ", "available": False, "capabilities": ["reasoning"]}], "duplicate candidate id: one"),
        ]
        for candidates, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                select_models("codex", candidates)

    def test_missing_rank_uses_documented_tie_policy_and_marks_only_lead_uncertain(self) -> None:
        candidates = [
            {"id": "zeta", "available": True, "cost_rank": 20, "capabilities": ["reasoning", "coding"]},
            {"id": "alpha", "available": True, "cost_rank": 10, "capabilities": ["reasoning", "coding"]},
        ]
        result = select_models("codex", candidates)
        self.assertEqual(result["lead"], "alpha")
        self.assertEqual(result["worker"], "alpha")
        self.assertTrue(result["role_uncertainty"]["lead"])
        self.assertFalse(result["role_uncertainty"]["worker"])
        self.assertIn("policy", result["lead_reason"])
        self.assertIn("lowest cost rank", result["worker_reason"])

    def test_partial_cost_rank_marks_only_worker_uncertain(self) -> None:
        candidates = [
            {"id": "zeta", "available": True, "quality_rank": 90, "cost_rank": 1, "capabilities": ["reasoning", "coding"]},
            {"id": "alpha", "available": True, "quality_rank": 80, "capabilities": ["reasoning", "coding"]},
        ]
        result = select_models("codex", candidates)
        self.assertEqual(result["lead"], "zeta")
        self.assertEqual(result["worker"], "alpha")
        self.assertFalse(result["role_uncertainty"]["lead"])
        self.assertTrue(result["role_uncertainty"]["worker"])
        self.assertIn("policy", result["worker_reason"])

    def test_deterministically_breaks_complete_rank_ties_by_normalized_identifier(self) -> None:
        candidates = [
            {"id": "zeta", "available": True, "quality_rank": 80, "cost_rank": 10, "capabilities": ["reasoning", "coding"]},
            {"id": "alpha", "available": True, "quality_rank": 80, "cost_rank": 10, "capabilities": ["reasoning", "coding"]},
        ]
        result = select_models("codex", candidates)
        self.assertEqual(result["lead"], "alpha")
        self.assertEqual(result["worker"], "alpha")
        self.assertEqual(
            result["lead_reason"],
            "alpha has the highest quality rank; model-policy-v1 lexical identifier policy broke the quality tie",
        )
        self.assertEqual(
            result["worker_reason"],
            "alpha has the lowest cost rank; quality ranks tied, so model-policy-v1 lexical identifier policy broke the tie",
        )
        self.assertFalse(result["uncertainty"])

    def test_preserves_and_compares_arbitrary_precision_integer_ranks(self) -> None:
        huge = 10**400
        candidates = [
            {"id": "quality", "available": True, "quality_rank": huge, "cost_rank": huge, "capabilities": ["reasoning", "coding"]},
            {"id": "economy", "available": True, "quality_rank": -huge, "cost_rank": -huge, "capabilities": ["reasoning", "coding"]},
        ]
        result = select_models("codex", candidates)
        self.assertEqual(result["lead"], "quality")
        self.assertEqual(result["worker"], "economy")
        self.assertEqual(result["normalized_candidates"][0]["quality_rank"], huge)
        self.assertEqual(result["normalized_candidates"][1]["cost_rank"], -huge)


class ModelPolicyFallbackTests(unittest.TestCase):
    def test_claude_alias_policy_marks_unverified_inventory(self) -> None:
        result = select_models("claude", [])
        self.assertEqual(result["lead"], "opus")
        self.assertEqual(result["worker"], "sonnet")
        self.assertIs(result["uncertainty"], True)

    def test_hermes_empty_inventory_uses_delegation_default_without_alias(self) -> None:
        """Hermes has no rolling alias; an opaque inventory falls back to the delegation default."""
        result = select_models("hermes", [])
        self.assertEqual(result["lead"], "host-default")
        self.assertEqual(result["worker"], "host-default")
        self.assertIs(result["uncertainty"], True)
        self.assertIn("runtime exposed no model inventory", result["fallbacks"])
        self.assertEqual(result["lead_reason"], "unverified Hermes delegation default fallback")
        self.assertEqual(result["worker_reason"], "unverified Hermes delegation default fallback")

    def test_hermes_selects_distinct_lead_and_worker_tiers(self) -> None:
        """On Hermes the lead tier favors quality and the worker tier favors low cost."""
        candidates = [
            {"id": "deepseek-v4-flash", "available": True, "quality_rank": 70, "cost_rank": 5, "capabilities": ["reasoning", "coding"]},
            {"id": "gpt-5.6", "available": True, "quality_rank": 100, "cost_rank": 90, "capabilities": ["reasoning", "coding"]},
            {"id": "qwen3-coder", "available": True, "quality_rank": 60, "cost_rank": 2, "capabilities": ["reasoning", "coding"]},
        ]
        result = select_models("hermes", candidates)
        self.assertEqual(result["lead"], "gpt-5.6")
        self.assertEqual(result["worker"], "qwen3-coder")
        self.assertFalse(result["uncertainty"])

    def test_hermes_rejects_unknown_override(self) -> None:
        candidates = [{"id": "lead-model", "available": True, "quality_rank": 90, "cost_rank": 50, "capabilities": ["reasoning", "coding"]}]
        with self.assertRaisesRegex(ValueError, "lead override 'nonexistent' is unavailable"):
            select_models("hermes", candidates, {"lead": "nonexistent"})

    def test_hermes_known_ineligible_inventory_uses_host_default(self) -> None:
        result = select_models(
            "hermes",
            [{"id": "text-only", "available": True, "capabilities": ["text"]}],
        )
        self.assertEqual(result["lead"], "host-default")
        self.assertEqual(result["worker"], "host-default")
        self.assertIs(result["uncertainty"], True)
        self.assertIn("no available capable model", result["fallbacks"])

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
                "normalized_candidates": [
                    {"available": True, "capabilities": ["reasoning", "coding"], "cost_rank": 40.0, "id": "lead", "quality_rank": 90.0},
                    {"available": True, "capabilities": ["reasoning", "coding"], "cost_rank": 10.0, "id": "worker", "quality_rank": 70.0},
                ],
                "policy_version": "1.0",
                "raw_inventory": [
                    {"id": "lead", "available": True, "quality_rank": 90, "cost_rank": 40, "capabilities": ["reasoning", "coding"]},
                    {"id": "worker", "available": True, "quality_rank": 70, "cost_rank": 10, "capabilities": ["reasoning", "coding"]},
                ],
                "required_capabilities": {"lead": ["reasoning", "coding"], "worker": ["reasoning", "coding"]},
                "role_uncertainty": {"lead": False, "worker": False},
                "uncertainty": False,
                "worker": "lead",
                "worker_reason": "worker override lead is available and capable",
            },
        )

    def test_select_command_handles_arbitrary_precision_integer_ranks_without_traceback(self) -> None:
        huge = 10**400
        candidates = json.dumps(
            [
                {
                    "id": "wide",
                    "available": True,
                    "quality_rank": huge,
                    "cost_rank": -huge,
                    "capabilities": ["reasoning", "coding"],
                }
            ]
        )
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "select",
                "--runtime",
                "codex",
                "--candidates-json",
                candidates,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        result = json.loads(completed.stdout)
        self.assertEqual(result["lead"], "wide")
        self.assertEqual(result["worker"], "wide")
        self.assertEqual(result["normalized_candidates"][0]["quality_rank"], huge)
        self.assertEqual(result["normalized_candidates"][0]["cost_rank"], -huge)
