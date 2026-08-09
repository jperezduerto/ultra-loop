"""Choose auditable lead and worker models from a runtime inventory."""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
from typing import TypeAlias


Candidate: TypeAlias = dict[str, object]
POLICY_VERSION = "1.0"
POLICY_NAME = "model-policy-v1"
ROLES = ("lead", "worker")
DEFAULT_REQUIRED_CAPABILITIES = {
    "lead": ("reasoning", "coding"),
    "worker": ("reasoning", "coding"),
}


def select_models(
    runtime: str,
    candidates: list[Candidate],
    overrides: dict[str, str] | None = None,
    required_capabilities: dict[str, list[str]] | None = None,
) -> dict[str, object]:
    """Select models per role, recording uncertainty where metadata is incomplete.

    ``model-policy-v1`` uses complete quality ranks for leads and complete cost
    ranks for workers.  When the metadata needed by a role is incomplete, it
    selects the lexically smallest normalized identifier and records that the
    decision is uncertain rather than inventing a rank-based rationale.
    """
    if runtime not in {"codex", "claude", "hermes"}:
        raise ValueError(f"unsupported runtime: {runtime}")
    if not isinstance(candidates, list):
        raise ValueError("candidates must be an array of objects")

    normalized = _normalize_candidates(candidates)
    requirements = _normalize_requirements(required_capabilities)
    requested_overrides = _normalize_overrides(overrides)
    raw_inventory = copy.deepcopy(candidates)
    selections: dict[str, Candidate] = {}
    reasons: dict[str, str] = {}
    role_uncertainty: dict[str, bool] = {}
    fallbacks: list[str] = ["runtime exposed no model inventory"] if not normalized else []

    for role in ROLES:
        required = requirements[role]
        eligible = [
            candidate
            for candidate in normalized
            if candidate["available"] is True
            and set(required).issubset(candidate["capabilities"])
        ]
        override = requested_overrides.get(role)
        if override is not None:
            selected = _validate_override(role, override, normalized, required)
            selections[role] = selected
            reasons[role] = f"{role} override {selected['id']} is available and capable"
            role_uncertainty[role] = False
        elif eligible:
            selected, uncertain, reason = _select_ranked(role, eligible)
            selections[role] = selected
            reasons[role] = reason
            role_uncertainty[role] = uncertain
        else:
            fallback, reason = _role_fallback(runtime, role, not normalized)
            selections[role] = {"id": fallback}
            reasons[role] = reason
            role_uncertainty[role] = True
            if normalized and "no available capable model" not in fallbacks:
                fallbacks.append("no available capable model")
            fallbacks.append(
                f"{role}: no available capable model for required capabilities: {', '.join(required)}"
            )

    return {
        "lead": selections["lead"]["id"],
        "worker": selections["worker"]["id"],
        "lead_reason": reasons["lead"],
        "worker_reason": reasons["worker"],
        "fallbacks": fallbacks,
        "uncertainty": any(role_uncertainty.values()),
        "role_uncertainty": role_uncertainty,
        "policy_version": POLICY_VERSION,
        "required_capabilities": {role: list(requirements[role]) for role in ROLES},
        "raw_inventory": raw_inventory,
        "normalized_candidates": normalized,
    }


def _normalize_candidates(candidates: list[Candidate]) -> list[Candidate]:
    normalized: list[Candidate] = []
    identifiers: set[str] = set()
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            raise ValueError(f"candidate {index} must be an object")
        identifier = candidate.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError(f"candidate {index} id must be a non-empty string")
        identifier = identifier.strip()
        if identifier in identifiers:
            raise ValueError(f"duplicate candidate id: {identifier}")
        identifiers.add(identifier)
        available = candidate.get("available")
        if not isinstance(available, bool):
            raise ValueError(f"candidate {identifier} available must be a boolean")
        capabilities = _normalize_capability_list(
            candidate.get("capabilities"), f"candidate {identifier} capabilities"
        )
        normalized.append(
            {
                "id": identifier,
                "available": available,
                "capabilities": capabilities,
                "quality_rank": _normalize_rank(candidate, identifier, "quality_rank"),
                "cost_rank": _normalize_rank(candidate, identifier, "cost_rank"),
            }
        )
    return normalized


def _normalize_rank(candidate: Candidate, identifier: str, field: str) -> int | float | None:
    value = candidate.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"candidate {identifier} {field} must be a finite number")
    if isinstance(value, int):
        return value
    if not math.isfinite(value):
        raise ValueError(f"candidate {identifier} {field} must be a finite number")
    return value


def _normalize_requirements(
    required_capabilities: dict[str, list[str]] | None,
) -> dict[str, tuple[str, ...]]:
    requirements = dict(DEFAULT_REQUIRED_CAPABILITIES)
    if required_capabilities is None:
        return requirements
    if not isinstance(required_capabilities, dict):
        raise ValueError("required_capabilities must be an object keyed by role")
    unknown_roles = set(required_capabilities).difference(ROLES)
    if unknown_roles:
        raise ValueError(f"unknown required capability role: {sorted(unknown_roles)[0]}")
    for role, capabilities in required_capabilities.items():
        requirements[role] = tuple(
            _normalize_capability_list(capabilities, f"{role} required capabilities")
        )
    return requirements


def _normalize_capability_list(value: object, label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a non-empty array of strings")
    normalized: list[str] = []
    for capability in value:
        if not isinstance(capability, str) or not capability.strip():
            raise ValueError(f"{label} must be a non-empty array of strings")
        normalized_capability = capability.strip().casefold()
        if normalized_capability not in normalized:
            normalized.append(normalized_capability)
    return normalized


def _normalize_overrides(overrides: dict[str, str] | None) -> dict[str, str]:
    if overrides is None:
        return {}
    if not isinstance(overrides, dict):
        raise ValueError("overrides must be an object of string values")
    normalized: dict[str, str] = {}
    for role, identifier in overrides.items():
        if role not in ROLES:
            raise ValueError(f"unknown override role: {role}")
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError(f"{role} override must be a non-empty string")
        normalized[role] = identifier.strip()
    return normalized


def _validate_override(
    role: str,
    identifier: str,
    candidates: list[Candidate],
    required: tuple[str, ...],
) -> Candidate:
    candidate = next((candidate for candidate in candidates if candidate["id"] == identifier), None)
    if candidate is None or candidate["available"] is not True:
        raise ValueError(f"{role} override '{identifier}' is unavailable")
    missing = sorted(set(required).difference(candidate["capabilities"]))
    if missing:
        raise ValueError(
            f"{role} override '{identifier}' lacks required capabilities: {', '.join(missing)}"
        )
    return candidate


def _select_ranked(role: str, eligible: list[Candidate]) -> tuple[Candidate, bool, str]:
    if role == "lead":
        if all(candidate["quality_rank"] is not None for candidate in eligible):
            best_quality = max(candidate["quality_rank"] for candidate in eligible)
            strongest = [
                candidate for candidate in eligible if candidate["quality_rank"] == best_quality
            ]
            selected = min(strongest, key=lambda candidate: candidate["id"])
            if len(strongest) == 1:
                return selected, False, f"{selected['id']} has the highest quality rank among available capable models"
            return (
                selected,
                False,
                f"{selected['id']} has the highest quality rank; {POLICY_NAME} lexical identifier policy broke the quality tie",
            )
        selected = min(eligible, key=lambda candidate: candidate["id"])
        return (
            selected,
            True,
            f"{selected['id']} selected by {POLICY_NAME} lexical identifier policy because quality_rank metadata is incomplete",
        )

    if all(candidate["cost_rank"] is not None for candidate in eligible):
        cheapest_cost = min(candidate["cost_rank"] for candidate in eligible)
        cheapest = [candidate for candidate in eligible if candidate["cost_rank"] == cheapest_cost]
        if len(cheapest) == 1:
            selected = cheapest[0]
            return selected, False, f"{selected['id']} has the lowest cost rank among available capable models"
        if all(candidate["quality_rank"] is not None for candidate in cheapest):
            best_quality = max(candidate["quality_rank"] for candidate in cheapest)
            strongest = [
                candidate for candidate in cheapest if candidate["quality_rank"] == best_quality
            ]
            selected = min(strongest, key=lambda candidate: candidate["id"])
            if len(strongest) == 1:
                return selected, False, f"{selected['id']} has the lowest cost rank; highest quality rank broke the cost tie"
            return (
                selected,
                False,
                f"{selected['id']} has the lowest cost rank; quality ranks tied, so {POLICY_NAME} lexical identifier policy broke the tie",
            )
        selected = min(cheapest, key=lambda candidate: candidate["id"])
        return (
            selected,
            True,
            f"{selected['id']} selected by {POLICY_NAME} lexical identifier policy because quality_rank metadata is incomplete for the lowest-cost tie",
        )

    selected = min(eligible, key=lambda candidate: candidate["id"])
    return (
        selected,
        True,
        f"{selected['id']} selected by {POLICY_NAME} lexical identifier policy because cost_rank metadata is incomplete",
    )


def _role_fallback(runtime: str, role: str, inventory_is_empty: bool) -> tuple[str, str]:
    if runtime == "claude" and inventory_is_empty:
        alias = "opus" if role == "lead" else "sonnet"
        return alias, "unverified Claude rolling alias fallback"
    if runtime == "hermes" and inventory_is_empty:
        return "host-default", "unverified Hermes delegation default fallback"
    runtime_label = "Claude" if runtime == "claude" else "Codex"
    return "host-default", f"unverified {runtime_label} host default fallback"


def _parse_candidates(candidates_json: str) -> list[Candidate]:
    parsed = json.loads(candidates_json)
    if not isinstance(parsed, list) or not all(isinstance(candidate, dict) for candidate in parsed):
        raise ValueError("--candidates-json must encode an array of objects")
    return parsed


def _parse_overrides(overrides_json: str | None) -> dict[str, str] | None:
    if overrides_json is None:
        return None
    parsed = json.loads(overrides_json)
    if not isinstance(parsed, dict):
        raise ValueError("--overrides-json must encode an object of string values")
    return parsed


def _parse_requirements(required_capabilities_json: str | None) -> dict[str, list[str]] | None:
    if required_capabilities_json is None:
        return None
    parsed = json.loads(required_capabilities_json)
    if not isinstance(parsed, dict):
        raise ValueError("--required-capabilities-json must encode an object keyed by role")
    return parsed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    select = commands.add_parser("select", help="select lead and worker models")
    select.add_argument("--runtime", required=True, choices=("codex", "claude", "hermes"))
    select.add_argument("--candidates-json", required=True)
    select.add_argument("--overrides-json")
    select.add_argument("--required-capabilities-json")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the model-selection command-line interface."""
    args = _build_parser().parse_args(argv)
    try:
        result = select_models(
            args.runtime,
            _parse_candidates(args.candidates_json),
            _parse_overrides(args.overrides_json),
            _parse_requirements(args.required_capabilities_json),
        )
        print(json.dumps(result, sort_keys=True))
        return 0
    except (TypeError, ValueError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=os.sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
