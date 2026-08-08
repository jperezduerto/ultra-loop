"""Choose auditable lead and worker models from a runtime inventory."""

from __future__ import annotations

import argparse
import json
import os
from typing import TypeAlias


Candidate: TypeAlias = dict[str, object]
REQUIRED_CAPABILITIES = frozenset(("reasoning", "coding"))


def select_models(
    runtime: str,
    candidates: list[dict[str, object]],
    overrides: dict[str, str] | None = None,
) -> dict[str, object]:
    """Select the strongest lead and cheapest capable worker available."""
    eligible = [candidate for candidate in candidates if _is_eligible(candidate)]
    fallbacks: list[str] = []

    if not candidates:
        return _empty_inventory_fallback(runtime)
    if not eligible:
        return _host_default_fallback(runtime, ["no available capable model"])

    lead = _select_role("lead", eligible, overrides, fallbacks)
    worker = _select_role("worker", eligible, overrides, fallbacks)
    return {
        "lead": lead["id"],
        "worker": worker["id"],
        "lead_reason": _reason("lead", lead, overrides),
        "worker_reason": _reason("worker", worker, overrides),
        "fallbacks": fallbacks,
        "uncertainty": False,
    }


def _is_eligible(candidate: Candidate) -> bool:
    identifier = candidate.get("id")
    capabilities = candidate.get("capabilities")
    return (
        isinstance(identifier, str)
        and candidate.get("available") is True
        and isinstance(capabilities, list)
        and REQUIRED_CAPABILITIES.issubset(capabilities)
    )


def _select_role(
    role: str,
    eligible: list[Candidate],
    overrides: dict[str, str] | None,
    fallbacks: list[str],
) -> Candidate:
    override = (overrides or {}).get(role)
    if isinstance(override, str):
        for candidate in eligible:
            if candidate["id"] == override:
                return candidate
        fallbacks.append(f"{override} unavailable")

    if role == "lead":
        return max(eligible, key=lambda candidate: (_quality(candidate), candidate["id"]))
    return min(
        eligible,
        key=lambda candidate: (_cost(candidate), -_quality(candidate), candidate["id"]),
    )


def _quality(candidate: Candidate) -> float:
    rank = candidate.get("quality_rank")
    return float(rank) if isinstance(rank, (int, float)) and not isinstance(rank, bool) else 0.0


def _cost(candidate: Candidate) -> float:
    rank = candidate.get("cost_rank")
    return float(rank) if isinstance(rank, (int, float)) and not isinstance(rank, bool) else float("inf")


def _reason(role: str, candidate: Candidate, overrides: dict[str, str] | None) -> str:
    identifier = candidate["id"]
    if (overrides or {}).get(role) == identifier:
        return f"{role} override {identifier} is available and capable"
    if role == "lead":
        return f"{identifier} has the highest quality rank among available capable models"
    return f"{identifier} has the lowest cost rank among available capable models"


def _empty_inventory_fallback(runtime: str) -> dict[str, object]:
    fallbacks = ["runtime exposed no model inventory"]
    if runtime == "claude":
        return {
            "lead": "opus",
            "worker": "sonnet",
            "lead_reason": "unverified Claude rolling alias fallback",
            "worker_reason": "unverified Claude rolling alias fallback",
            "fallbacks": fallbacks,
            "uncertainty": True,
        }
    return _host_default_fallback(runtime, fallbacks)


def _host_default_fallback(runtime: str, fallbacks: list[str]) -> dict[str, object]:
    runtime_label = "Claude" if runtime == "claude" else "Codex"
    return {
        "lead": "host-default",
        "worker": "host-default",
        "lead_reason": f"unverified {runtime_label} host default fallback",
        "worker_reason": f"unverified {runtime_label} host default fallback",
        "fallbacks": fallbacks,
        "uncertainty": True,
    }


def _parse_candidates(candidates_json: str) -> list[Candidate]:
    parsed = json.loads(candidates_json)
    if not isinstance(parsed, list) or not all(isinstance(candidate, dict) for candidate in parsed):
        raise ValueError("--candidates-json must encode an array of objects")
    return parsed


def _parse_overrides(overrides_json: str | None) -> dict[str, str] | None:
    if overrides_json is None:
        return None
    parsed = json.loads(overrides_json)
    if not isinstance(parsed, dict) or not all(
        isinstance(role, str) and isinstance(identifier, str)
        for role, identifier in parsed.items()
    ):
        raise ValueError("--overrides-json must encode an object of string values")
    return parsed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    select = commands.add_parser("select", help="select lead and worker models")
    select.add_argument("--runtime", required=True, choices=("codex", "claude"))
    select.add_argument("--candidates-json", required=True)
    select.add_argument("--overrides-json")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the model-selection command-line interface."""
    args = _build_parser().parse_args(argv)
    try:
        result = select_models(
            args.runtime,
            _parse_candidates(args.candidates_json),
            _parse_overrides(args.overrides_json),
        )
        print(json.dumps(result, sort_keys=True))
        return 0
    except (TypeError, ValueError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=os.sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
