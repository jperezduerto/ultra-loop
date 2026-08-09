"""Create and maintain private, durable Ultra Loop run state."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path


TERMINAL_STATES = {"VERIFIED", "BLOCKED"}
CLARIFICATION_PACKET_FIELDS = (
    "Missing input or decision",
    "Why planning cannot safely proceed without it",
    "What was already searched or inferred",
    "Affected requirements and plan items",
    "Exact answer shape needed",
    "Question for the user",
    "User answer",
    "Answer provenance",
    "Urgency or dependency order",
    "Resolution and resulting requirements revision",
)
PENDING_CLARIFICATION_FIELDS = {
    "clarify_transition_index",
    "clarification_id",
    "fresh_context_recovery",
    "interrogator_context_id",
    "origin_stage",
    "packet",
    "packet_sha256",
    "recorded_at",
}
RESOLVED_CLARIFICATION_FIELDS = PENDING_CLARIFICATION_FIELDS | {
    "answer_artifact",
    "answer_provenance",
    "answer_sha256",
    "answer_transition_index",
    "resolved_at",
}
TRANSITIONS = {
    "INITIALIZING": {"INTERROGATING", "BLOCKED"},
    "INTERROGATING": {"SPECIFYING", "BLOCKED"},
    "SPECIFYING": {"PLANNING", "INTERROGATING", "BLOCKED"},
    "PLANNING": {"CLARIFYING", "EXECUTING", "BLOCKED"},
    "CLARIFYING": {"INTERROGATING", "BLOCKED"},
    "EXECUTING": {"CRITICIZING", "INTEGRATING", "BLOCKED"},
    "CRITICIZING": {"REVISING", "INTEGRATING", "BLOCKED"},
    "REVISING": {"CRITICIZING", "EXECUTING", "BLOCKED"},
    "INTEGRATING": {"VERIFYING", "REVISING", "BLOCKED"},
    "VERIFYING": {"VERIFIED", "REVISING", "BLOCKED"},
    "VERIFIED": set(),
    "BLOCKED": set(),
}


def slugify_task(task: str) -> str:
    """Return a filesystem-safe, deterministic task label."""
    normalized = unicodedata.normalize("NFKD", task).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    return slug or "task"


def _write_json_atomic(path: Path, data: dict[str, object]) -> None:
    """Atomically replace *path* with durable JSON data."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as temporary:
            json.dump(data, temporary, indent=2, sort_keys=True)
            temporary.write("\n")
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, path)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _resolve_run_artifact(run_dir: Path, relative: str, label: str) -> tuple[str, Path]:
    if not isinstance(relative, str) or not relative.strip():
        raise ValueError(f"{label} must be a safe run-relative path")
    relative_path = Path(relative)
    if relative_path.is_absolute() or relative_path.drive or ".." in relative_path.parts:
        raise ValueError(f"{label} must be a safe run-relative path")
    resolved_run = run_dir.resolve()
    resolved_path = (run_dir / relative_path).resolve()
    if resolved_run != resolved_path and resolved_run not in resolved_path.parents:
        raise ValueError(f"{label} must be a safe run-relative path")
    if not resolved_path.is_file():
        raise ValueError(f"{label} does not exist")
    return relative_path.as_posix(), resolved_path


def _is_clarification_packet(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    return text.startswith("# Clarification Packet\n") and all(
        f"- {field}:" in text for field in CLARIFICATION_PACKET_FIELDS
    )


def _clarification_record_errors(
    run_dir: Path,
    record: object,
    label: str,
    *,
    resolved: bool,
    lifecycle_history: object,
    expected_state: object | None = None,
) -> list[str]:
    """Return every structural and artifact error for one clarification record."""
    errors: list[str] = []
    if not isinstance(record, dict):
        return [f"{label} is not an object"]

    required = (
        RESOLVED_CLARIFICATION_FIELDS if resolved else PENDING_CLARIFICATION_FIELDS
    )
    if set(record) != required:
        errors.append(f"{label} has invalid fields")

    identifier = record.get("clarification_id")
    if not isinstance(identifier, str) or not identifier.strip():
        errors.append(f"{label} clarification id must be non-empty")

    origin = record.get("origin_stage")
    if not isinstance(origin, str) or origin not in {"INTERROGATING", "PLANNING"}:
        errors.append(f"{label} has an invalid origin stage")
    elif expected_state is not None:
        required_state = "CLARIFYING" if origin == "PLANNING" else "INTERROGATING"
        if expected_state != required_state:
            errors.append(f"{label} state does not match its origin stage")

    context_id = record.get("interrogator_context_id")
    if context_id is not None and (
        not isinstance(context_id, str) or not context_id.strip()
    ):
        errors.append(f"{label} has an invalid interrogator context id")
    recovery = record.get("fresh_context_recovery")
    if not isinstance(recovery, str) or not recovery.strip():
        errors.append(f"{label} needs a fresh-context recovery strategy")
    if not _is_utc_iso8601(record.get("recorded_at")):
        errors.append(f"{label} has an invalid recorded_at")

    packet_relative: str | None = None
    packet_path: Path | None = None
    packet_label = (
        "pending clarification packet"
        if label == "pending clarification"
        else f"{label} clarification packet"
    )
    try:
        packet_relative, packet_path = _resolve_run_artifact(
            run_dir, record.get("packet"), packet_label
        )
    except ValueError as error:
        errors.append(str(error))
    else:
        if not _is_clarification_packet(packet_path):
            errors.append(f"{packet_label} is not a valid Clarification Packet")
        if _sha256(packet_path) != record.get("packet_sha256"):
            errors.append(f"{packet_label} digest does not match")
        if isinstance(identifier, str) and identifier.strip():
            if identifier != Path(packet_relative).stem:
                errors.append(f"{label} clarification id does not match packet path")

    if resolved:
        provenance = record.get("answer_provenance")
        if not isinstance(provenance, str) or not provenance.strip():
            errors.append(f"{label} has no answer provenance")
        if not _is_utc_iso8601(record.get("resolved_at")):
            errors.append(f"{label} has an invalid resolved_at")
        try:
            _, answer_path = _resolve_run_artifact(
                run_dir,
                record.get("answer_artifact"),
                f"{label} clarification answer artifact",
            )
        except ValueError as error:
            errors.append(str(error))
        else:
            if _sha256(answer_path) != record.get("answer_sha256"):
                errors.append(
                    f"{label} clarification answer artifact digest does not match"
                )

    recorded_at = _parse_utc_iso8601(record.get("recorded_at"))
    resolved_at = _parse_utc_iso8601(record.get("resolved_at")) if resolved else None
    if recorded_at is not None and resolved_at is not None and recorded_at > resolved_at:
        errors.append(f"{label} clarification timestamps are out of order")

    clarify_index = record.get("clarify_transition_index")
    answer_index = record.get("answer_transition_index") if resolved else None
    if origin == "PLANNING":
        errors.extend(
            _clarification_transition_errors(
                lifecycle_history,
                clarify_index,
                label,
                edge="clarify",
                source="PLANNING",
                destination="CLARIFYING",
                artifact=record.get("packet"),
                timestamp=record.get("recorded_at"),
            )
        )
        if resolved:
            errors.extend(
                _clarification_transition_errors(
                    lifecycle_history,
                    answer_index,
                    label,
                    edge="answer",
                    source="CLARIFYING",
                    destination="INTERROGATING",
                    artifact=record.get("answer_artifact"),
                    timestamp=record.get("resolved_at"),
                )
            )
            if (
                isinstance(clarify_index, int)
                and not isinstance(clarify_index, bool)
                and isinstance(answer_index, int)
                and not isinstance(answer_index, bool)
                and answer_index != clarify_index + 1
            ):
                errors.append(
                    f"{label} clarification lifecycle transitions are out of order"
                )
    elif origin == "INTERROGATING":
        if clarify_index is not None or (resolved and answer_index is not None):
            errors.append(
                f"{label} initial clarification must not bind lifecycle transitions"
            )
    return errors


def _clarification_transition_errors(
    lifecycle_history: object,
    index: object,
    label: str,
    *,
    edge: str,
    source: str,
    destination: str,
    artifact: object,
    timestamp: object,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(index, int) or isinstance(index, bool):
        return [f"{label} has an invalid {edge} clarification lifecycle index"]
    if not isinstance(lifecycle_history, list) or not 0 <= index < len(lifecycle_history):
        return [f"{label} {edge} clarification lifecycle index is out of range"]
    transition = lifecycle_history[index]
    if not isinstance(transition, dict):
        return [f"{label} {edge} clarification lifecycle entry is not an object"]
    if transition.get("from") != source or transition.get("to") != destination:
        errors.append(f"{label} {edge} clarification lifecycle edge does not match")
    if transition.get("artifact") != artifact:
        errors.append(f"{label} {edge} clarification lifecycle artifact does not match")
    if transition.get("at") != timestamp:
        errors.append(f"{label} {edge} clarification lifecycle timestamp does not match")
    return errors


def _clarification_state_errors(
    run_dir: Path,
    pending: object,
    clarification_history: object,
    lifecycle_history: object,
    state: object,
) -> list[str]:
    if not isinstance(clarification_history, list):
        return ["clarification history is not an array"]
    errors: list[str] = []
    bound_indices: list[int] = []
    previous_resolution: datetime | None = None
    for index, entry in enumerate(clarification_history):
        errors.extend(
            _clarification_record_errors(
                run_dir,
                entry,
                f"clarification history entry {index}",
                resolved=True,
                lifecycle_history=lifecycle_history,
            )
        )
        if isinstance(entry, dict):
            for field in ("clarify_transition_index", "answer_transition_index"):
                value = entry.get(field)
                if isinstance(value, int) and not isinstance(value, bool):
                    bound_indices.append(value)
            recorded_at = _parse_utc_iso8601(entry.get("recorded_at"))
            resolved_at = _parse_utc_iso8601(entry.get("resolved_at"))
            if (
                previous_resolution is not None
                and recorded_at is not None
                and recorded_at < previous_resolution
            ):
                errors.append(
                    f"clarification history entry {index} overlaps the prior resolution"
                )
            if resolved_at is not None:
                previous_resolution = resolved_at

    if pending is not None:
        errors.extend(
            _clarification_record_errors(
                run_dir,
                pending,
                "pending clarification",
                resolved=False,
                lifecycle_history=lifecycle_history,
                expected_state=state,
            )
        )
        if isinstance(pending, dict):
            value = pending.get("clarify_transition_index")
            if isinstance(value, int) and not isinstance(value, bool):
                bound_indices.append(value)
            pending_at = _parse_utc_iso8601(pending.get("recorded_at"))
            if (
                previous_resolution is not None
                and pending_at is not None
                and pending_at < previous_resolution
            ):
                errors.append("pending clarification overlaps the prior resolution")

    duplicates = {index for index in bound_indices if bound_indices.count(index) > 1}
    for index in sorted(duplicates):
        errors.append(f"clarification lifecycle index {index} is bound more than once")
    if isinstance(lifecycle_history, list):
        bound = set(bound_indices)
        for index, transition in enumerate(lifecycle_history):
            if not isinstance(transition, dict):
                continue
            source = transition.get("from")
            destination = transition.get("to")
            is_clarification_edge = (
                source == "PLANNING" and destination == "CLARIFYING"
            ) or (source == "CLARIFYING" and destination == "INTERROGATING")
            if is_clarification_edge and index not in bound:
                errors.append(
                    f"history entry {index} has an unbound clarification lifecycle transition"
                )
    return errors


def create_run(
    project_root: Path,
    task: str,
    runtime: str,
    models: dict[str, object],
    now: datetime | None = None,
) -> Path:
    """Create a private run directory with deterministic initial artifacts."""
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    run_id = f"{timestamp:%Y%m%dT%H%M%SZ}-{slugify_task(task)}"
    private_root = project_root / ".ultra-loop"
    run_dir = private_root / "runs" / run_id

    private_root.mkdir(parents=True, exist_ok=True)
    (private_root / ".gitignore").write_text("*\n!.gitignore\n", encoding="utf-8")
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "clarifications").mkdir()
    (run_dir / "tasks").mkdir()
    (run_dir / "requirements.md").write_text("# Requirements\n", encoding="utf-8")
    (run_dir / "plan.md").write_text("# Plan\n", encoding="utf-8")

    _write_json_atomic(
        run_dir / "manifest.json",
        {
            "created_at": timestamp.isoformat().replace("+00:00", "Z"),
            "models": models,
            "run_id": run_id,
            "runtime": runtime,
            "task": task,
        },
    )
    _write_json_atomic(
        run_dir / "status.json",
        {
            "clarification_history": [],
            "history": [],
            "pending_clarification": None,
            "state": "INITIALIZING",
        },
    )
    return run_dir


def load_status(run_dir: Path) -> dict[str, object]:
    """Load the current status ledger for a run."""
    with (run_dir / "status.json").open(encoding="utf-8") as status_file:
        return json.load(status_file)


def transition_run(
    run_dir: Path, to_state: str, reason: str, artifact: str | None = None
) -> dict[str, object]:
    """Validate and atomically record one permitted lifecycle transition."""
    status = load_status(run_dir)
    if not isinstance(status, dict):
        raise ValueError("status must be a JSON object")
    current_state = status.get("state")
    if not isinstance(current_state, str):
        raise ValueError("status has no valid current state")
    if current_state in TERMINAL_STATES:
        raise ValueError(f"terminal state {current_state} cannot transition")
    history = status.get("history")
    if not isinstance(history, list):
        raise ValueError("status has no valid transition history")
    pending = status.get("pending_clarification")
    clarification_errors = _clarification_state_errors(
        run_dir,
        pending,
        status.get("clarification_history", []),
        history,
        current_state,
    )
    if pending is not None:
        if clarification_errors:
            raise ValueError(
                "pending clarification is invalid: " + "; ".join(clarification_errors)
            )
        raise ValueError(
            f"pending clarification {pending['clarification_id']} must be answered before transition"
        )
    if clarification_errors:
        raise ValueError(
            "invalid clarification history: " + "; ".join(clarification_errors)
        )
    if current_state == "CLARIFYING" or to_state == "CLARIFYING":
        raise ValueError(
            "CLARIFYING lifecycle edges require the atomic clarification commands"
        )
    if to_state not in TRANSITIONS.get(current_state, set()):
        raise ValueError(f"{current_state} -> {to_state} is not an allowed transition")

    transition: dict[str, object] = {
        "at": _utc_now(),
        "from": current_state,
        "reason": reason,
        "to": to_state,
    }
    if artifact is not None:
        transition["artifact"] = artifact
    next_status = {**status, "history": [*history, transition], "state": to_state}
    _write_json_atomic(run_dir / "status.json", next_status)
    return next_status


def record_clarification(
    run_dir: Path,
    packet: str,
    origin_stage: str,
    interrogator_context_id: str | None,
    fresh_context_recovery: str,
) -> dict[str, object]:
    """Atomically record one pending clarification and any legal state change."""
    status = load_status(run_dir)
    if not isinstance(status, dict):
        raise ValueError("status must be a JSON object")
    if status.get("pending_clarification") is not None:
        raise ValueError("a clarification is already pending")
    if origin_stage not in {"INTERROGATING", "PLANNING"}:
        raise ValueError("origin stage must be INTERROGATING or PLANNING")
    if status.get("state") != origin_stage:
        raise ValueError(
            f"clarification origin {origin_stage} does not match current state {status.get('state')}"
        )
    if interrogator_context_id is not None and (
        not isinstance(interrogator_context_id, str) or not interrogator_context_id.strip()
    ):
        raise ValueError("interrogator context id must be non-empty when supplied")
    if not isinstance(fresh_context_recovery, str) or not fresh_context_recovery.strip():
        raise ValueError("fresh-context recovery strategy must be non-empty")

    relative_packet, packet_path = _resolve_run_artifact(
        run_dir, packet, "pending clarification packet"
    )
    if not _is_clarification_packet(packet_path):
        raise ValueError("pending clarification packet is not a valid Clarification Packet")

    history = status.get("history")
    if not isinstance(history, list):
        raise ValueError("status has no valid transition history")
    clarification_history = status.get("clarification_history", [])
    history_errors = _clarification_state_errors(
        run_dir,
        None,
        clarification_history,
        history,
        status.get("state"),
    )
    if history_errors:
        raise ValueError("invalid clarification history: " + "; ".join(history_errors))
    next_history = list(history)
    next_state = origin_stage
    recorded_at = _utc_now()
    clarify_transition_index: int | None = None
    if origin_stage == "PLANNING":
        clarify_transition_index = len(next_history)
        next_history.append(
            {
                "artifact": relative_packet,
                "at": recorded_at,
                "from": "PLANNING",
                "reason": "Planning returned a persisted clarification packet.",
                "to": "CLARIFYING",
            }
        )
        next_state = "CLARIFYING"

    pending = {
        "clarify_transition_index": clarify_transition_index,
        "clarification_id": packet_path.stem,
        "fresh_context_recovery": fresh_context_recovery.strip(),
        "interrogator_context_id": (
            interrogator_context_id.strip() if interrogator_context_id else None
        ),
        "origin_stage": origin_stage,
        "packet": relative_packet,
        "packet_sha256": _sha256(packet_path),
        "recorded_at": recorded_at,
    }
    next_status = {
        **status,
        "clarification_history": clarification_history,
        "history": next_history,
        "pending_clarification": pending,
        "state": next_state,
    }
    pending_errors = _clarification_state_errors(
        run_dir,
        pending,
        clarification_history,
        next_history,
        next_state,
    )
    if pending_errors:
        raise ValueError("invalid constructed clarification: " + "; ".join(pending_errors))
    _write_json_atomic(run_dir / "status.json", next_status)
    return next_status


def answer_clarification(
    run_dir: Path, answer_artifact: str, answer_provenance: str
) -> dict[str, object]:
    """Atomically resolve the pending clarification and retain provenance."""
    status = load_status(run_dir)
    if not isinstance(status, dict):
        raise ValueError("status must be a JSON object")
    pending = status.get("pending_clarification")
    if pending is None:
        raise ValueError("no clarification is pending")
    if not isinstance(answer_provenance, str) or not answer_provenance.strip():
        raise ValueError("answer provenance must be non-empty")

    history = status.get("history")
    if not isinstance(history, list):
        raise ValueError("status has invalid transition history")
    clarification_history = status.get("clarification_history", [])
    pending_errors = _clarification_state_errors(
        run_dir,
        pending,
        clarification_history,
        history,
        status.get("state"),
    )
    if pending_errors:
        raise ValueError("invalid pending clarification: " + "; ".join(pending_errors))

    packet_relative = pending.get("packet")
    packet_digest = pending.get("packet_sha256")
    relative_packet, packet_path = _resolve_run_artifact(
        run_dir, packet_relative, "pending clarification packet"
    )
    if _sha256(packet_path) != packet_digest:
        raise ValueError("pending clarification packet digest does not match")
    relative_answer, answer_path = _resolve_run_artifact(
        run_dir, answer_artifact, "clarification answer artifact"
    )

    origin_stage = pending["origin_stage"]
    next_history = list(history)
    resolved_at = _utc_now()
    answer_transition_index: int | None = None
    if origin_stage == "PLANNING":
        answer_transition_index = len(next_history)
        next_history.append(
            {
                "artifact": relative_answer,
                "at": resolved_at,
                "from": "CLARIFYING",
                "reason": "Clarification answer and provenance were persisted.",
                "to": "INTERROGATING",
            }
        )
    resolution = {
        **pending,
        "answer_artifact": relative_answer,
        "answer_provenance": answer_provenance.strip(),
        "answer_sha256": _sha256(answer_path),
        "answer_transition_index": answer_transition_index,
        "packet": relative_packet,
        "resolved_at": resolved_at,
    }
    next_status = {
        **status,
        "clarification_history": [*clarification_history, resolution],
        "history": next_history,
        "pending_clarification": None,
        "state": "INTERROGATING",
    }
    resolution_errors = _clarification_state_errors(
        run_dir,
        None,
        next_status["clarification_history"],
        next_history,
        "INTERROGATING",
    )
    if resolution_errors:
        raise ValueError(
            "invalid constructed clarification resolution: "
            + "; ".join(resolution_errors)
        )
    _write_json_atomic(run_dir / "status.json", next_status)
    return next_status


def validate_run(run_dir: Path) -> list[str]:
    """Return all durable-layout and status-ledger inconsistencies in a run."""
    errors: list[str] = []
    required_files = ("manifest.json", "requirements.md", "plan.md", "status.json")
    required_directories = ("clarifications", "tasks")
    for name in required_files:
        if not (run_dir / name).is_file():
            errors.append(f"missing required artifact: {name}")
    for name in required_directories:
        if not (run_dir / name).is_dir():
            errors.append(f"missing required artifact: {name}")
    if errors:
        return errors

    manifest = _load_json_for_validation(run_dir / "manifest.json", "manifest", errors)
    if isinstance(manifest, dict):
        if manifest.get("run_id") != run_dir.name:
            errors.append("manifest run_id does not match run directory")
        for field in ("task", "runtime", "models", "created_at"):
            if field not in manifest:
                errors.append(f"manifest missing required field: {field}")
        if "task" in manifest and (
            not isinstance(manifest["task"], str) or not manifest["task"].strip()
        ):
            errors.append("manifest task must be a non-empty string")
        if "runtime" in manifest and (
            not isinstance(manifest["runtime"], str)
            or manifest["runtime"] not in {"codex", "claude"}
        ):
            errors.append("manifest runtime must be codex or claude")
        if "models" in manifest and not isinstance(manifest["models"], dict):
            errors.append("manifest models must be a JSON object")
        if "created_at" in manifest and not _is_utc_iso8601(manifest["created_at"]):
            errors.append("manifest created_at must be a UTC ISO-8601 string")
    elif manifest is not None:
        errors.append("manifest is not a JSON object")

    status = _load_json_for_validation(run_dir / "status.json", "status", errors)
    if not isinstance(status, dict):
        if status is not None:
            errors.append("status is not a JSON object")
        return errors
    state = status.get("state")
    history = status.get("history")
    if not isinstance(state, str) or state not in TRANSITIONS:
        errors.append("status has an unknown current state")
    if not isinstance(history, list):
        errors.append("status has no valid transition history")
        return errors

    previous = "INITIALIZING"
    for index, entry in enumerate(history):
        label = f"history entry {index}"
        if not isinstance(entry, dict):
            errors.append(f"{label} is not an object")
            continue
        source = entry.get("from")
        destination = entry.get("to")
        valid_source = isinstance(source, str) and source in TRANSITIONS
        if not valid_source:
            errors.append(f"{label} has an invalid source state")
        elif source != previous:
            errors.append(f"{label} does not continue from {previous}")
        if (
            not isinstance(destination, str)
            or not valid_source
            or destination not in TRANSITIONS[source]
        ):
            errors.append(f"{label} has an invalid transition")
        if not isinstance(entry.get("reason"), str) or not entry["reason"]:
            errors.append(f"{label} has no reason")
        if "artifact" in entry and not isinstance(entry["artifact"], str):
            errors.append(f"{label} has an invalid artifact")
        if not isinstance(entry.get("at"), str):
            errors.append(f"{label} has no timestamp")
        if isinstance(destination, str):
            previous = destination
    if isinstance(state, str) and state != previous:
        errors.append("status state does not match the final history transition")
    _validate_clarification_state(run_dir, status, errors)
    return errors


def _validate_clarification_state(
    run_dir: Path, status: dict[str, object], errors: list[str]
) -> None:
    errors.extend(
        _clarification_state_errors(
            run_dir,
            status.get("pending_clarification"),
            status.get("clarification_history", []),
            status.get("history"),
            status.get("state"),
        )
    )


def _parse_utc_iso8601(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.endswith("Z"):
        return None
    try:
        parsed = datetime.fromisoformat(f"{value[:-1]}+00:00")
    except ValueError:
        return None
    if parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        return None
    return parsed


def _is_utc_iso8601(value: object) -> bool:
    return _parse_utc_iso8601(value) is not None


def _load_json_for_validation(
    path: Path, label: str, errors: list[str]
) -> object | None:
    try:
        with path.open(encoding="utf-8") as data_file:
            return json.load(data_file)
    except (OSError, json.JSONDecodeError):
        errors.append(f"invalid JSON artifact: {label}.json")
        return None


def _parse_models(models_json: str) -> dict[str, object]:
    parsed = json.loads(models_json)
    if not isinstance(parsed, dict):
        raise ValueError("--models-json must encode an object")
    return parsed


def _print_json(data: dict[str, object]) -> None:
    print(json.dumps(data, sort_keys=True))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create a durable run")
    init.add_argument("--project-root", required=True, type=Path)
    init.add_argument("--task", required=True)
    init.add_argument("--runtime", required=True, choices=("codex", "claude"))
    init.add_argument("--models-json", required=True)

    transition = commands.add_parser("transition", help="record a lifecycle transition")
    transition.add_argument("--run-dir", required=True, type=Path)
    transition.add_argument("--to", required=True)
    transition.add_argument("--reason", required=True)
    transition.add_argument("--artifact")

    clarify = commands.add_parser(
        "clarify", help="atomically record one pending clarification"
    )
    clarify.add_argument("--run-dir", required=True, type=Path)
    clarify.add_argument("--packet", required=True)
    clarify.add_argument(
        "--origin-stage", required=True, choices=("INTERROGATING", "PLANNING")
    )
    clarify.add_argument("--interrogator-context-id")
    clarify.add_argument("--fresh-context-recovery", required=True)

    answer = commands.add_parser(
        "answer-clarification", help="record a clarification answer and provenance"
    )
    answer.add_argument("--run-dir", required=True, type=Path)
    answer.add_argument("--answer-artifact", required=True)
    answer.add_argument("--answer-provenance", required=True)

    validate = commands.add_parser("validate", help="check a run for recovery consistency")
    validate.add_argument("--run-dir", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the durable state command-line interface."""
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "init":
            run_dir = create_run(
                args.project_root,
                args.task,
                args.runtime,
                _parse_models(args.models_json),
            )
            _print_json({"run_dir": str(run_dir)})
            return 0
        if not args.run_dir.is_dir():
            raise ValueError(f"run directory does not exist: {args.run_dir}")
        if args.command == "transition":
            _print_json(transition_run(args.run_dir, args.to, args.reason, args.artifact))
            return 0
        if args.command == "clarify":
            _print_json(
                record_clarification(
                    args.run_dir,
                    args.packet,
                    args.origin_stage,
                    args.interrogator_context_id,
                    args.fresh_context_recovery,
                )
            )
            return 0
        if args.command == "answer-clarification":
            _print_json(
                answer_clarification(
                    args.run_dir, args.answer_artifact, args.answer_provenance
                )
            )
            return 0
        errors = validate_run(args.run_dir)
        _print_json({"errors": errors})
        return 3 if errors else 0
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=os.sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
