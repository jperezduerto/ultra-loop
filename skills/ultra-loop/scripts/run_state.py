"""Create and maintain private, durable Ultra Loop run state."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path


TERMINAL_STATES = {"VERIFIED", "BLOCKED"}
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
        {"history": [], "state": "INITIALIZING"},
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
    if to_state not in TRANSITIONS.get(current_state, set()):
        raise ValueError(f"{current_state} -> {to_state} is not an allowed transition")

    history = status.get("history")
    if not isinstance(history, list):
        raise ValueError("status has no valid transition history")
    transition: dict[str, object] = {
        "at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "from": current_state,
        "reason": reason,
        "to": to_state,
    }
    if artifact is not None:
        transition["artifact"] = artifact
    next_status = {"history": [*history, transition], "state": to_state}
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
    return errors


def _is_utc_iso8601(value: object) -> bool:
    if not isinstance(value, str) or not value.endswith("Z"):
        return False
    try:
        parsed = datetime.fromisoformat(f"{value[:-1]}+00:00")
    except ValueError:
        return False
    return parsed.utcoffset() == timezone.utc.utcoffset(parsed)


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
        errors = validate_run(args.run_dir)
        _print_json({"errors": errors})
        return 3 if errors else 0
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=os.sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
