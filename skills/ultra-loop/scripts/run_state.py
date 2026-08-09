"""Create, mutate, and validate private durable Ultra Loop run state."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Iterator


SCHEMA_VERSION = 1
TERMINAL_STATES = {"VERIFIED", "BLOCKED"}
TRANSITIONS = {
    "INITIALIZING": {"INTERROGATING", "BLOCKED"},
    "INTERROGATING": {"SPECIFYING", "BLOCKED"},
    "SPECIFYING": {"PLANNING", "INTERROGATING", "BLOCKED"},
    "PLANNING": {"CLARIFYING", "EXECUTING", "BLOCKED"},
    "CLARIFYING": {"INTERROGATING", "BLOCKED"},
    "EXECUTING": {"CRITICIZING", "BLOCKED"},
    "CRITICIZING": {"REVISING", "INTEGRATING", "BLOCKED"},
    "REVISING": {"CRITICIZING", "BLOCKED"},
    "INTEGRATING": {"VERIFYING", "REVISING", "BLOCKED"},
    "VERIFYING": {"VERIFIED", "REVISING", "BLOCKED"},
    "VERIFIED": set(),
    "BLOCKED": set(),
}

STATUS_FIELDS = {
    "schema_version",
    "revision",
    "state",
    "history",
    "pending_clarification",
    "clarification_history",
}
MANIFEST_FIELDS = {
    "schema_version",
    "created_at",
    "models",
    "run_id",
    "runtime",
    "task",
}
PACKET_FIELDS = {
    "schema_version",
    "clarification_id",
    "missing_input",
    "why_blocked",
    "searched",
    "affected_requirements",
    "affected_plan_items",
    "answer_shape",
    "question",
    "urgency",
    "resolution",
    "resulting_requirements",
}
ANSWER_FIELDS = {
    "schema_version",
    "clarification_id",
    "answer",
    "provenance",
    "requirements",
}
PENDING_CLARIFICATION_FIELDS = {
    "schema_version",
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
    "requirements_revision",
    "requirements_path",
    "requirements_sha256",
    "resolved_at",
}
TASK_SPEC_FIELDS = {
    "schema_version",
    "task_id",
    "owner",
    "worker_context_id",
    "brief",
    "requirements_revision",
    "plan_revision",
    "dependencies",
    "ownership",
    "acceptance_gates",
    "evidence_requirements",
    "safety_limits",
}
TASK_LEDGER_FIELDS = {
    "schema_version",
    "revision",
    "task_id",
    "state",
    "owner",
    "worker_context_id",
    "brief",
    "requirements",
    "plan",
    "dependencies",
    "ownership",
    "acceptance_gates",
    "evidence_requirements",
    "safety_limits",
    "attempts",
    "artifact_versions",
    "evidence_versions",
    "critic_verdict_history",
    "revision_history",
    "authoritative_integration_status",
}
REQUIREMENTS_FIELDS = (
    "Requirements revision",
    "Task identity and requested outcome",
    "User context and motivation",
    "What must be delivered",
    "Why each deliverable matters",
    "Expected implementation or delivery approach",
    "In-scope and out-of-scope boundaries",
    "Constraints and prohibited actions",
    "Authorization and permission boundaries",
    "Dependencies and environmental assumptions",
    "Acceptance criteria and completion evidence",
    "Risks and mitigations",
    "Resolved questions and source of each answer",
    "Remaining unknowns",
    "Revision history",
)
PLAN_FIELDS = (
    "Plan revision",
    "End-to-end strategy",
    "Task dependency graph",
    "Worker count and concurrency schedule",
    "Ownership map",
    "Per-task briefs and critic assignments",
    "Integration order",
    "Validation strategy",
    "Rollback, recovery, and cleanup strategy where relevant",
    "Final verification gates",
)
BRIEF_FIELDS = (
    "Task identifier",
    "Owner",
    "Worker context ID",
    "Objective",
    "Requirements and plan references",
    "Exact ownership boundaries",
    "Dependencies and allowed inputs",
    "Deliverables",
    "Acceptance gates",
    "Required verification evidence",
    "Safety and authorization limits",
)
RESULT_FIELDS = (
    "Task identifier",
    "State",
    "Owner",
    "Worker context ID",
    "Attempt",
    "Requirements revision",
    "Plan revision",
    "Produced deliverables",
    "Acceptance gate results",
    "Known limitations",
    "Deviations",
    "Dependencies discovered",
    "Integration notes",
)
CRITIC_FIELDS = (
    "Critic record ID",
    "Critic context ID",
    "Task identifier",
    "Requirements revision",
    "Plan revision",
    "Artifact version",
    "Artifact SHA-256",
    "Evidence version",
    "Evidence tree SHA-256",
    "Direct artifact and evidence inspection performed",
    "Findings by acceptance gate",
    "Verdict",
    "Required revisions or blocker",
)
FINAL_FIELDS = (
    "Requirements revision",
    "Requirements path",
    "Requirements SHA-256",
    "Plan revision",
    "Plan path",
    "Plan SHA-256",
    "Integrated task records",
    "Acceptance criteria and final gate results",
    "Raw verification evidence",
    "Cleanup and recovery status",
    "Completed work",
    "Incomplete gates",
    "Exact blockers and evidence",
    "Smallest action needed to resume",
    "Terminal verdict",
)
IDENTIFIER = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
UTC_TIMESTAMP = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$"
)
REPARSE_ATTRIBUTE = 0x400


class RevisionConflict(ValueError):
    """Raised when another writer changed a ledger during a transaction."""


def _require_supported_schema(data: dict[str, object]) -> None:
    version = data.get("schema_version", 0)
    if version != SCHEMA_VERSION:
        raise ValueError(
            f"unsupported durable schema version {version}; migration required"
        )


def slugify_task(task: str) -> str:
    """Return a bounded filesystem-safe task label."""
    normalized = unicodedata.normalize("NFKD", task).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    return (slug or "task")[:48].rstrip("-") or "task"


def _is_reparse(path: Path) -> bool:
    try:
        metadata = os.lstat(path)
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(metadata.st_mode) or bool(
        getattr(metadata, "st_file_attributes", 0) & REPARSE_ATTRIBUTE
    )


def _reject_reparse(path: Path, label: str) -> None:
    if _is_reparse(path):
        raise ValueError(f"{label} must not be a symlink, junction, or reparse point")


def _identity(metadata: os.stat_result) -> tuple[int, int, int]:
    return (metadata.st_dev, metadata.st_ino, stat.S_IFMT(metadata.st_mode))


def _stable_file_fingerprint(metadata: os.stat_result) -> tuple[int, ...]:
    return (
        *_identity(metadata),
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


def _containing_run(path: Path) -> Path | None:
    """Return the lexical run root without resolving attacker-controlled names."""
    absolute = path.absolute()
    for candidate in (absolute, *absolute.parents):
        if candidate.parent.name == "runs" and candidate.parent.parent.name == ".ultra-loop":
            return candidate
    return None


def _check_lexical_chain(run: Path, path: Path, label: str) -> None:
    try:
        relative = path.absolute().relative_to(run.absolute())
    except ValueError as error:
        raise ValueError(f"{label} is outside the run root") from error
    _secure_run_dir(run)
    current = run
    for part in relative.parts:
        current = current / part
        _reject_reparse(current, label)


@contextlib.contextmanager
def _secure_read_descriptor(path: Path, label: str) -> Iterator[tuple[int, os.stat_result]]:
    """Open a regular file without following names and detect observable swaps."""
    path = path.absolute()
    run = _containing_run(path)
    if run is not None:
        _check_lexical_chain(run, path, label)
    _reject_reparse(path.parent, f"parent of {label}")
    _reject_reparse(path, label)
    parent_before = os.lstat(path.parent)
    path_before = os.lstat(path)
    descriptor: int | None = None
    opened_directories: list[int] = []
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        supports_dir_fd = os.name != "nt" and os.open in os.supports_dir_fd
        if run is not None and supports_dir_fd:
            directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
            directory = os.open(run, directory_flags)
            opened_directories.append(directory)
            if _identity(os.fstat(directory)) != _identity(os.lstat(run)):
                raise ValueError(f"{label} run-root identity changed during secure open")
            parts = path.relative_to(run).parts
            for part in parts[:-1]:
                directory = os.open(part, directory_flags, dir_fd=directory)
                opened_directories.append(directory)
            descriptor = os.open(parts[-1], flags, dir_fd=directory)
        else:
            descriptor = os.open(path, flags)
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError(f"{label} must be a regular file")
        if _identity(opened) != _identity(path_before):
            raise ValueError(f"{label} identity changed during secure open")
        yield descriptor, opened
        after_descriptor = os.fstat(descriptor)
        if _stable_file_fingerprint(after_descriptor) != _stable_file_fingerprint(opened):
            raise ValueError(f"{label} changed during secure read")
    finally:
        if descriptor is not None:
            os.close(descriptor)
        for directory in reversed(opened_directories):
            os.close(directory)
    if run is not None:
        _check_lexical_chain(run, path, label)
    _reject_reparse(path.parent, f"parent of {label}")
    _reject_reparse(path, label)
    if _identity(os.lstat(path.parent)) != _identity(parent_before):
        raise ValueError(f"parent of {label} identity changed during secure read")
    if _stable_file_fingerprint(os.lstat(path)) != _stable_file_fingerprint(path_before):
        raise ValueError(f"{label} identity changed during secure read")


def _chmod_private(path: Path, mode: int) -> None:
    try:
        path.chmod(mode)
    except OSError:
        # Windows ACLs remain inherited; chmod is only a best-effort owner-only hint.
        pass


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_bytes_atomic(path: Path, content: bytes) -> None:
    _reject_reparse(path.parent, f"parent of {path.name}")
    parent_before = os.lstat(path.parent)
    if not stat.S_ISDIR(parent_before.st_mode):
        raise ValueError(f"parent of {path.name} is not a directory")
    if path.exists() or _is_reparse(path):
        _reject_reparse(path, path.name)
    parent_descriptor: int | None = None
    replace_relative = os.name != "nt" and os.replace in os.supports_dir_fd
    if replace_relative:
        parent_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        parent_descriptor = os.open(path.parent, parent_flags)
        if _identity(os.fstat(parent_descriptor)) != _identity(parent_before):
            os.close(parent_descriptor)
            raise ValueError(f"parent of {path.name} identity changed before temp creation")
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
    except BaseException:
        if parent_descriptor is not None:
            os.close(parent_descriptor)
        raise
    try:
        _chmod_private(Path(temporary_name), 0o600)
        with os.fdopen(descriptor, "wb") as temporary:
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
        _reject_reparse(path.parent, f"parent of {path.name}")
        if _identity(os.lstat(path.parent)) != _identity(parent_before):
            raise ValueError(f"parent of {path.name} identity changed before replace")
        if path.exists() or _is_reparse(path):
            _reject_reparse(path, path.name)
        if parent_descriptor is not None:
            os.replace(
                Path(temporary_name).name,
                path.name,
                src_dir_fd=parent_descriptor,
                dst_dir_fd=parent_descriptor,
            )
        else:
            os.replace(temporary_name, path)
        _reject_reparse(path.parent, f"parent of {path.name}")
        if _identity(os.lstat(path.parent)) != _identity(parent_before):
            raise ValueError(f"parent of {path.name} identity changed during replace")
        _reject_reparse(path, path.name)
        _fsync_directory(path.parent)
    except BaseException:
        try:
            if parent_descriptor is not None:
                os.unlink(Path(temporary_name).name, dir_fd=parent_descriptor)
            # Never follow a lexical temp name after a Windows parent swap; it
            # may now designate attacker-controlled content elsewhere.
            elif (
                not _is_reparse(path.parent)
                and _identity(os.lstat(path.parent)) == _identity(parent_before)
            ):
                os.unlink(temporary_name)
        except (FileNotFoundError, OSError):
            pass
        raise
    finally:
        if parent_descriptor is not None:
            os.close(parent_descriptor)


def _write_json_atomic(path: Path, data: dict[str, object]) -> None:
    encoded = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _write_bytes_atomic(path, encoded)


@contextlib.contextmanager
def _exclusive_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    _reject_reparse(path.parent, "lock directory")
    _reject_reparse(path, "lock file")
    with path.open("a+b") as lock_file:
        _chmod_private(path, 0o600)
        lock_file.seek(0, os.SEEK_END)
        if lock_file.tell() == 0:
            lock_file.write(b"\0")
            lock_file.flush()
            os.fsync(lock_file.fileno())
        lock_file.seek(0)
        if os.name == "nt":
            import msvcrt

            deadline = time.monotonic() + 30
            while True:
                try:
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"timed out acquiring lock {path}")
                    time.sleep(0.02)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _secure_run_dir(run_dir: Path) -> Path:
    run = Path(run_dir)
    if run.name in {"", ".", ".."} or run.parent.name != "runs":
        raise ValueError("run directory must be an exact .ultra-loop/runs child")
    runs = run.parent
    private = runs.parent
    if private.name != ".ultra-loop":
        raise ValueError("run directory must be an exact .ultra-loop/runs child")
    for path, label in ((private, ".ultra-loop"), (runs, "runs"), (run, "run root")):
        _reject_reparse(path, label)
        if not path.is_dir():
            raise ValueError(f"{label} is not a directory")
    resolved_private = private.resolve()
    resolved_runs = runs.resolve()
    resolved_run = run.resolve()
    if resolved_runs.parent != resolved_private or resolved_run.parent != resolved_runs:
        raise ValueError("run root resolves outside its exact private parent")
    return run


@contextlib.contextmanager
def _run_lock(run_dir: Path) -> Iterator[Path]:
    run = _secure_run_dir(run_dir)
    with _exclusive_lock(run / ".run.lock"):
        _secure_run_dir(run)
        yield run


def _safe_relative(relative: object, label: str) -> str:
    if not isinstance(relative, str) or not relative or relative != relative.strip():
        raise ValueError(f"{label} must be a safe run-relative path")
    if "\\" in relative or "//" in relative:
        raise ValueError(f"{label} must be a safe run-relative path")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        raise ValueError(f"{label} must be a safe run-relative path")
    if pure.as_posix() != relative:
        raise ValueError(f"{label} must be a safe run-relative path")
    return relative


def _paths_overlap(first: str, second: str) -> bool:
    first_parts = PurePosixPath(first).parts
    second_parts = PurePosixPath(second).parts
    common = min(len(first_parts), len(second_parts))
    return first_parts[:common] == second_parts[:common]


def _secure_artifact(
    run_dir: Path, relative: object, label: str, *, directory: bool = False
) -> tuple[str, Path]:
    relative_text = _safe_relative(relative, label)
    run = _secure_run_dir(run_dir)
    current = run
    for part in PurePosixPath(relative_text).parts:
        current = current / part
        _reject_reparse(current, label)
    expected = current.is_dir() if directory else current.is_file()
    if not expected:
        noun = "directory" if directory else "file"
        raise ValueError(f"{label} {noun} does not exist")
    if current.resolve() != run.resolve().joinpath(*PurePosixPath(relative_text).parts):
        raise ValueError(f"{label} resolves outside the run root")
    return relative_text, current


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with _secure_read_descriptor(path, "artifact") as (descriptor, _):
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _tree_manifest(path: Path) -> tuple[list[dict[str, object]], str]:
    _reject_reparse(path, "evidence directory")
    directory_before = os.lstat(path)
    if not stat.S_ISDIR(directory_before.st_mode):
        raise ValueError("evidence directory must be a directory")
    records: list[dict[str, object]] = []
    for item in sorted(path.rglob("*"), key=lambda candidate: candidate.as_posix()):
        _reject_reparse(item, "evidence artifact")
        if item.is_dir():
            continue
        if not item.is_file():
            raise ValueError("evidence tree contains a non-regular file")
        digest = _sha256(item)
        metadata = os.lstat(item)
        records.append(
            {
                "path": item.relative_to(path).as_posix(),
                "sha256": digest,
                "size": metadata.st_size,
            }
        )
    if not records:
        raise ValueError("evidence directory must contain at least one file")
    _reject_reparse(path, "evidence directory")
    if _identity(os.lstat(path)) != _identity(directory_before):
        raise ValueError("evidence directory identity changed during manifesting")
    canonical = json.dumps(records, separators=(",", ":"), sort_keys=True).encode()
    return records, hashlib.sha256(canonical).hexdigest()


def _read_bytes_secure(path: Path, label: str) -> bytes:
    chunks: list[bytes] = []
    with _secure_read_descriptor(path, label) as (descriptor, _):
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks)


def _load_json(path: Path, label: str) -> object:
    try:
        return json.loads(_read_bytes_secure(path, label).decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid JSON artifact: {label}") from error


def _parse_markdown(
    path: Path, heading: str, fields: tuple[str, ...], label: str
) -> dict[str, str]:
    return _parse_markdown_bound(path, heading, fields, label)[0]


def _parse_markdown_bound(
    path: Path, heading: str, fields: tuple[str, ...], label: str
) -> tuple[dict[str, str], str]:
    try:
        content = _read_bytes_secure(path, label)
        lines = content.decode("utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"{label} is not readable UTF-8") from error
    if not lines or lines[0] != f"# {heading}":
        raise ValueError(f"{label} must begin with # {heading}")
    body = [line for line in lines[1:] if line != ""]
    if len(body) != len(fields):
        raise ValueError(f"{label} must contain each exact field once")
    parsed: dict[str, str] = {}
    for line, expected in zip(body, fields):
        prefix = f"- {expected}:"
        if not line.startswith(prefix):
            raise ValueError(f"{label} has invalid or out-of-order field {expected}")
        value = line[len(prefix) :].strip()
        if not value:
            raise ValueError(f"{label} field {expected} must be non-empty")
        if expected in parsed:
            raise ValueError(f"{label} duplicates field {expected}")
        parsed[expected] = value
    return parsed, hashlib.sha256(content).hexdigest()


def _requirements(run: Path) -> tuple[dict[str, str], str]:
    _, path = _secure_artifact(run, "requirements.md", "requirements")
    values, digest = _parse_markdown_bound(
        path, "Requirements Specification", REQUIREMENTS_FIELDS, "Requirements Specification"
    )
    if values["Remaining unknowns"] != "[]":
        raise ValueError("Requirements Specification Remaining unknowns must be []")
    if not IDENTIFIER.fullmatch(values["Requirements revision"]):
        raise ValueError("Requirements Specification has invalid revision")
    return values, digest


def _plan(run: Path) -> tuple[dict[str, str], str]:
    _, path = _secure_artifact(run, "plan.md", "plan")
    values, digest = _parse_markdown_bound(
        path, "Implementation Plan", PLAN_FIELDS, "Implementation Plan"
    )
    if not IDENTIFIER.fullmatch(values["Plan revision"]):
        raise ValueError("Implementation Plan has invalid revision")
    return values, digest


def _parse_utc(value: object) -> datetime | None:
    if not isinstance(value, str) or not UTC_TIMESTAMP.fullmatch(value):
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        return None
    return parsed


def _format_utc(value: datetime) -> str:
    utc = value.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.isoformat(timespec="microseconds").replace("+00:00", "Z")
    return utc.isoformat(timespec="seconds").replace("+00:00", "Z")


def _next_timestamp(status: dict[str, object], *additional_records: object) -> str:
    latest: datetime | None = None
    candidates: list[object] = []
    for entry in status.get("history", []):
        if isinstance(entry, dict):
            candidates.append(entry.get("at"))
    pending = status.get("pending_clarification")
    if isinstance(pending, dict):
        candidates.append(pending.get("recorded_at"))
    for entry in status.get("clarification_history", []):
        if isinstance(entry, dict):
            candidates.extend((entry.get("recorded_at"), entry.get("resolved_at")))
    def collect(value: object) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"at", "recorded_at", "resolved_at"}:
                    candidates.append(item)
                else:
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    for record in additional_records:
        collect(record)
    for candidate in candidates:
        parsed = _parse_utc(candidate)
        if parsed is not None and (latest is None or parsed > latest):
            latest = parsed
    now = datetime.now(timezone.utc)
    if latest is not None and now <= latest:
        now = latest + timedelta(microseconds=1)
    return _format_utc(now)


def _read_status_unlocked(run: Path) -> dict[str, object]:
    _, path = _secure_artifact(run, "status.json", "status")
    status = _load_json(path, "status.json")
    if not isinstance(status, dict):
        raise ValueError("status must be a JSON object")
    _require_supported_schema(status)
    return status


def load_status(run_dir: Path) -> dict[str, object]:
    """Read the atomically published status ledger."""
    run = _secure_run_dir(run_dir)
    return _read_status_unlocked(run)


def _write_status(run: Path, status: dict[str, object], expected_revision: int) -> None:
    current = _read_status_unlocked(run)
    if current.get("revision") != expected_revision:
        raise RevisionConflict("status revision changed during transaction")
    status["revision"] = expected_revision + 1
    _write_json_atomic(run / "status.json", status)


def _read_ledger(run: Path, task_id: str) -> dict[str, object]:
    _valid_identifier(task_id, "task id")
    _, path = _secure_artifact(run, f"tasks/{task_id}/ledger.json", "task ledger")
    ledger = _load_json(path, f"tasks/{task_id}/ledger.json")
    if not isinstance(ledger, dict):
        raise ValueError(f"task {task_id} ledger is not an object")
    _require_supported_schema(ledger)
    return ledger


def _write_ledger(
    run: Path, task_id: str, ledger: dict[str, object], expected_revision: int
) -> None:
    current = _read_ledger(run, task_id)
    if current.get("revision") != expected_revision:
        raise RevisionConflict(f"task {task_id} ledger revision changed during transaction")
    ledger["revision"] = expected_revision + 1
    _write_json_atomic(run / f"tasks/{task_id}/ledger.json", ledger)


def _repair_task_pointers_unlocked(
    run: Path, task_id: str, ledger: dict[str, object]
) -> None:
    """Roll authoritative ledger pointers forward after an interrupted publish."""
    errors = _task_errors(run, task_id, ledger, check_pointers=False)
    if errors:
        raise ValueError("cannot repair task pointers: " + "; ".join(errors))
    artifacts = ledger.get("artifact_versions", [])
    if artifacts:
        current = artifacts[-1]
        _write_json_atomic(
            run / f"tasks/{task_id}/result.md",
            {
                "schema_version": SCHEMA_VERSION,
                "version": current["version"],
                "path": current["path"],
                "sha256": current["sha256"],
            },
        )
    critics = ledger.get("critic_verdict_history", [])
    if critics:
        current = critics[-1]
        _write_json_atomic(
            run / f"tasks/{task_id}/critic.md",
            {
                "schema_version": SCHEMA_VERSION,
                "record_id": current["record_id"],
                "path": current["path"],
                "sha256": current["sha256"],
            },
        )


def _valid_identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label} must be a safe non-empty identifier")
    return value


def _nonempty(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be non-empty")
    return value.strip()


def _string_list(value: object, label: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise ValueError(f"{label} must be {'a' if allow_empty else 'a non-empty'} string array")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f"{label} must contain only non-empty strings")
    if len(set(value)) != len(value):
        raise ValueError(f"{label} must not contain duplicates")
    return list(value)


def _packet(run: Path, relative: object, expected_id: str | None = None) -> tuple[dict[str, object], str, Path]:
    relative_text = _safe_relative(relative, "clarification packet")
    if not re.fullmatch(r"clarifications/[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}\.json", relative_text):
        raise ValueError("clarification packet must use its canonical clarification path")
    _, path = _secure_artifact(run, relative_text, "clarification packet")
    packet = _load_json(path, "clarification packet")
    if not isinstance(packet, dict) or set(packet) != PACKET_FIELDS:
        raise ValueError("clarification packet has invalid fields")
    if packet.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("clarification packet has invalid schema version")
    identifier = _valid_identifier(packet.get("clarification_id"), "clarification id")
    if identifier != path.stem or (expected_id is not None and identifier != expected_id):
        raise ValueError("clarification id does not match canonical clarification path")
    for field in ("missing_input", "why_blocked", "answer_shape", "question", "urgency"):
        _nonempty(packet.get(field), f"clarification packet {field}")
    for field in ("searched", "affected_requirements", "affected_plan_items"):
        _string_list(packet.get(field), f"clarification packet {field}")
    if packet.get("resolution") is not None or packet.get("resulting_requirements") is not None:
        raise ValueError("pending clarification packet resolution fields must be null")
    return packet, relative_text, path


def _answer(
    run: Path, relative: object, clarification_id: str, provenance: str
) -> tuple[dict[str, object], str, Path]:
    relative_text = _safe_relative(relative, "clarification answer")
    expected = f"clarifications/{clarification_id}-answer.json"
    if relative_text != expected:
        raise ValueError("clarification answer must use its canonical clarification path")
    _, path = _secure_artifact(run, relative_text, "clarification answer")
    answer = _load_json(path, "clarification answer")
    if not isinstance(answer, dict) or set(answer) != ANSWER_FIELDS:
        raise ValueError("clarification answer has invalid fields")
    if answer.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("clarification answer has invalid schema version")
    if answer.get("clarification_id") != clarification_id:
        raise ValueError("clarification answer id does not match pending clarification")
    _nonempty(answer.get("answer"), "clarification answer")
    if answer.get("provenance") != provenance:
        raise ValueError("clarification answer provenance does not match command provenance")
    requirements = answer.get("requirements")
    if not isinstance(requirements, dict) or set(requirements) != {"revision", "path", "sha256"}:
        raise ValueError("clarification answer has invalid requirements binding")
    revision = _valid_identifier(requirements.get("revision"), "requirements revision")
    if requirements.get("path") != "requirements.md":
        raise ValueError("clarification answer requirements path must be requirements.md")
    values, digest = _requirements(run)
    if values["Requirements revision"] != revision:
        raise ValueError("clarification answer requirements revision does not match")
    if requirements.get("sha256") != digest:
        raise ValueError("clarification answer requirements digest does not match")
    return answer, relative_text, path


def create_run(
    project_root: Path,
    task: str,
    runtime: str,
    models: dict[str, object],
    now: datetime | None = None,
) -> Path:
    """Create a staged, collision-resistant private run directory."""
    root = Path(project_root)
    if not root.is_dir():
        raise ValueError("project root must be an existing directory")
    _reject_reparse(root, "project root")
    root = root.resolve()
    if not isinstance(task, str) or not task.strip():
        raise ValueError("task must be non-empty")
    if runtime not in {"codex", "claude", "hermes"}:
        raise ValueError("runtime must be codex, claude, or hermes")
    if not isinstance(models, dict):
        raise ValueError("models must be a JSON object")
    timestamp = now or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("run timestamp must be timezone-aware")
    timestamp = timestamp.astimezone(timezone.utc)
    private = root / ".ultra-loop"
    if private.exists() or _is_reparse(private):
        _reject_reparse(private, ".ultra-loop")
        if not private.is_dir() or private.resolve().parent != root:
            raise ValueError(".ultra-loop must be the exact private project child")
    else:
        private.mkdir(mode=0o700)
        _fsync_directory(root)
    _chmod_private(private, 0o700)
    runs = private / "runs"
    if runs.exists() or _is_reparse(runs):
        _reject_reparse(runs, "runs")
        if not runs.is_dir() or runs.resolve().parent != private.resolve():
            raise ValueError("runs must be the exact private-state child")
    else:
        runs.mkdir(mode=0o700)
        _fsync_directory(private)
    _chmod_private(runs, 0o700)

    with _exclusive_lock(private / ".init.lock"):
        ignore = private / ".gitignore"
        _reject_reparse(ignore, ".gitignore")
        try:
            existing = (
                _read_bytes_secure(ignore, ".gitignore").decode("utf-8")
                if ignore.exists()
                else ""
            )
        except UnicodeDecodeError as error:
            raise ValueError(".gitignore is not readable UTF-8") from error
        lines = existing.splitlines()
        if "runs/" not in lines:
            merged = existing
            if merged and not merged.endswith("\n"):
                merged += "\n"
            merged += "runs/\n"
            _write_bytes_atomic(ignore, merged.encode("utf-8"))

        stamp = timestamp.strftime("%Y%m%dT%H%M%S%fZ")
        for _ in range(16):
            run_id = f"{stamp}-{slugify_task(task)}-{secrets.token_hex(6)}"
            run = runs / run_id
            if not run.exists():
                break
        else:
            raise FileExistsError("could not allocate a unique run id")
        stage = Path(tempfile.mkdtemp(dir=runs, prefix=f".{run_id}.stage-"))
        _chmod_private(stage, 0o700)
        try:
            for name in ("clarifications", "tasks"):
                (stage / name).mkdir(mode=0o700)
            _write_bytes_atomic(
                stage / "requirements.md", b"# Requirements Specification\n"
            )
            _write_bytes_atomic(stage / "plan.md", b"# Implementation Plan\n")
            _write_json_atomic(
                stage / "manifest.json",
                {
                    "schema_version": SCHEMA_VERSION,
                    "created_at": _format_utc(timestamp),
                    "models": models,
                    "run_id": run_id,
                    "runtime": runtime,
                    "task": task,
                },
            )
            _write_json_atomic(
                stage / "status.json",
                {
                    "schema_version": SCHEMA_VERSION,
                    "revision": 0,
                    "clarification_history": [],
                    "history": [],
                    "pending_clarification": None,
                    "state": "INITIALIZING",
                },
            )
            _fsync_directory(stage)
            os.replace(stage, run)
            _fsync_directory(runs)
        except BaseException:
            # Stage contains only files created above and is never a broad/unresolved path.
            if stage.exists():
                for child in sorted(stage.rglob("*"), reverse=True):
                    if child.is_file():
                        child.unlink()
                    elif child.is_dir():
                        child.rmdir()
                stage.rmdir()
            raise
    return run


def create_task(run_dir: Path, task_spec: dict[str, object]) -> dict[str, object]:
    """Create one executable task assignment and authoritative ledger."""
    with _run_lock(run_dir) as run:
        status = _read_status_unlocked(run)
        if status.get("state") != "PLANNING":
            raise ValueError("tasks may be created only while PLANNING")
        if not isinstance(task_spec, dict) or set(task_spec) != TASK_SPEC_FIELDS:
            raise ValueError("task specification has invalid fields")
        if task_spec.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("task specification has invalid schema version")
        task_id = _valid_identifier(task_spec.get("task_id"), "task id")
        owner = _nonempty(task_spec.get("owner"), "task owner")
        worker_context = _nonempty(
            task_spec.get("worker_context_id"), "worker context id"
        )
        dependencies = _string_list(
            task_spec.get("dependencies"), "task dependencies", allow_empty=True
        )
        for dependency in dependencies:
            _valid_identifier(dependency, "dependency id")
        ownership = _string_list(task_spec.get("ownership"), "task ownership")
        gates = _string_list(task_spec.get("acceptance_gates"), "acceptance gates")
        evidence = _string_list(
            task_spec.get("evidence_requirements"), "evidence requirements"
        )
        safety = _string_list(task_spec.get("safety_limits"), "safety limits")
        requirements, requirements_digest = _requirements(run)
        plan, plan_digest = _plan(run)
        if task_spec.get("requirements_revision") != requirements["Requirements revision"]:
            raise ValueError("task requirements revision does not match requirements")
        if task_spec.get("plan_revision") != plan["Plan revision"]:
            raise ValueError("task plan revision does not match plan")
        brief_relative, brief_path = _secure_artifact(
            run, task_spec.get("brief"), "task brief"
        )
        if brief_relative != f"tasks/{task_id}/brief.md":
            raise ValueError("task brief must use its canonical task path")
        brief, brief_digest = _parse_markdown_bound(
            brief_path, "Task Brief", BRIEF_FIELDS, "Task Brief"
        )
        if brief["Task identifier"] != task_id:
            raise ValueError("Task Brief task identifier does not match")
        if brief["Owner"] != owner:
            raise ValueError("Task Brief owner does not match assignment")
        if brief["Worker context ID"] != worker_context:
            raise ValueError("Task Brief worker context does not match assignment")
        ledger_path = run / f"tasks/{task_id}/ledger.json"
        if ledger_path.exists() or _is_reparse(ledger_path):
            raise ValueError(f"task {task_id} already exists")
        now = _next_timestamp(status)
        ledger: dict[str, object] = {
            "schema_version": SCHEMA_VERSION,
            "revision": 0,
            "task_id": task_id,
            "state": "ASSIGNED",
            "owner": owner,
            "worker_context_id": worker_context,
            "brief": {"path": brief_relative, "sha256": brief_digest},
            "requirements": {
                "revision": requirements["Requirements revision"],
                "path": "requirements.md",
                "sha256": requirements_digest,
            },
            "plan": {
                "revision": plan["Plan revision"],
                "path": "plan.md",
                "sha256": plan_digest,
            },
            "dependencies": dependencies,
            "ownership": ownership,
            "acceptance_gates": gates,
            "evidence_requirements": evidence,
            "safety_limits": safety,
            "attempts": [],
            "artifact_versions": [],
            "evidence_versions": [],
            "critic_verdict_history": [],
            "revision_history": [
                {"from": None, "to": None, "reason": "assignment created", "at": now}
            ],
            "authoritative_integration_status": {
                "status": "INVALIDATED",
                "artifact_version": None,
                "evidence_version": None,
                "approval_record_id": None,
            },
        }
        _write_json_atomic(ledger_path, ledger)
        return ledger


def append_task_result(
    run_dir: Path,
    task_id: str,
    result_version: str,
    result_path: str,
    evidence_version: str,
    evidence_path: str,
    worker_context_id: str,
    reason: str,
) -> dict[str, object]:
    """Bind a new immutable worker artifact and evidence tree to a task ledger."""
    with _run_lock(run_dir) as run:
        status = _read_status_unlocked(run)
        if status.get("state") not in {"EXECUTING", "REVISING"}:
            raise ValueError("task results may be recorded only while EXECUTING or REVISING")
        ledger = _read_ledger(run, task_id)
        expected_revision = ledger.get("revision")
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            raise ValueError("task ledger has invalid revision")
        _valid_identifier(result_version, "result version")
        _valid_identifier(evidence_version, "evidence version")
        worker_context = _nonempty(worker_context_id, "worker context id")
        reason_text = _nonempty(reason, "result revision reason")
        artifact_relative, artifact_path = _secure_artifact(
            run, result_path, "worker result artifact"
        )
        expected_result = f"tasks/{task_id}/results/{result_version}.md"
        if artifact_relative != expected_result:
            raise ValueError("worker result must use its canonical immutable path")
        evidence_relative, evidence_dir = _secure_artifact(
            run, evidence_path, "worker evidence", directory=True
        )
        expected_evidence = f"tasks/{task_id}/evidence/{evidence_version}"
        if evidence_relative != expected_evidence:
            raise ValueError("worker evidence must use its canonical immutable path")
        result, artifact_digest = _parse_markdown_bound(
            artifact_path, "Worker Result", RESULT_FIELDS, "Worker Result"
        )
        if result["Task identifier"] != task_id:
            raise ValueError("Worker Result task identifier does not match")
        if result["Worker context ID"] != worker_context:
            raise ValueError("Worker Result context does not match")
        if result["Owner"] != ledger.get("owner"):
            raise ValueError("Worker Result owner does not match assignment")
        if result["State"] != "READY_FOR_CRITIC":
            raise ValueError("Worker Result state must be READY_FOR_CRITIC")
        requirements = ledger.get("requirements", {})
        plan = ledger.get("plan", {})
        if result["Requirements revision"] != requirements.get("revision"):
            raise ValueError("Worker Result requirements revision does not match")
        if result["Plan revision"] != plan.get("revision"):
            raise ValueError("Worker Result plan revision does not match")
        files, tree_digest = _tree_manifest(evidence_dir)
        existing_artifact = next(
            (
                record
                for record in ledger.get("artifact_versions", [])
                if record.get("version") == result_version
            ),
            None,
        )
        existing_evidence = next(
            (
                record
                for record in ledger.get("evidence_versions", [])
                if record.get("version") == evidence_version
            ),
            None,
        )
        if existing_artifact is not None or existing_evidence is not None:
            attempts = ledger.get("attempts", [])
            revisions = ledger.get("revision_history", [])
            current_attempt = attempts[-1] if attempts else None
            current_revision = revisions[-1] if revisions else None
            retry_matches = (
                existing_artifact is not None
                and existing_evidence is not None
                and existing_artifact.get("path") == artifact_relative
                and existing_artifact.get("sha256") == artifact_digest
                and existing_evidence.get("path") == evidence_relative
                and existing_evidence.get("tree_sha256") == tree_digest
                and existing_evidence.get("files") == files
                and ledger.get("artifact_versions", [])[-1] == existing_artifact
                and ledger.get("evidence_versions", [])[-1] == existing_evidence
                and isinstance(current_attempt, dict)
                and current_attempt.get("worker_context_id") == worker_context
                and current_attempt.get("result_version") == result_version
                and current_attempt.get("evidence_version") == evidence_version
                and isinstance(current_revision, dict)
                and current_revision.get("reason") == reason_text
                and current_revision.get("to") == result_version
            )
            if not retry_matches:
                raise ValueError("result or evidence version already exists with different content")
            _repair_task_pointers_unlocked(run, task_id, ledger)
            return ledger
        recorded_at = _next_timestamp(status, ledger)
        attempt_number = len(ledger.get("attempts", [])) + 1
        if result["Attempt"] != str(attempt_number):
            raise ValueError("Worker Result attempt does not match ledger sequence")
        previous = None
        artifacts = ledger.get("artifact_versions", [])
        if artifacts:
            previous = artifacts[-1].get("version")
        next_ledger = {
            **ledger,
            "state": "RESULT_READY",
            "worker_context_id": worker_context,
            "attempts": [
                *ledger.get("attempts", []),
                {
                    "attempt": attempt_number,
                    "worker_context_id": worker_context,
                    "result_version": result_version,
                    "evidence_version": evidence_version,
                    "recorded_at": recorded_at,
                },
            ],
            "artifact_versions": [
                *artifacts,
                {
                    "version": result_version,
                    "path": artifact_relative,
                    "sha256": artifact_digest,
                    "recorded_at": recorded_at,
                },
            ],
            "evidence_versions": [
                *ledger.get("evidence_versions", []),
                {
                    "version": evidence_version,
                    "path": evidence_relative,
                    "tree_sha256": tree_digest,
                    "files": files,
                    "recorded_at": recorded_at,
                },
            ],
            "revision_history": [
                *ledger.get("revision_history", []),
                {"from": previous, "to": result_version, "reason": reason_text, "at": recorded_at},
            ],
            "authoritative_integration_status": {
                "status": "INVALIDATED",
                "artifact_version": result_version,
                "evidence_version": evidence_version,
                "approval_record_id": None,
            },
        }
        _write_ledger(run, task_id, next_ledger, expected_revision)
        _write_json_atomic(
            run / f"tasks/{task_id}/result.md",
            {
                "schema_version": SCHEMA_VERSION,
                "version": result_version,
                "path": artifact_relative,
                "sha256": artifact_digest,
            },
        )
        return next_ledger


def record_critic_verdict(
    run_dir: Path,
    task_id: str,
    critic_record_id: str,
    critic_path: str,
    critic_context_id: str,
    artifact_version: str,
    evidence_version: str,
    verdict: str,
) -> dict[str, object]:
    """Record a digest-bound fresh independent critic verdict."""
    with _run_lock(run_dir) as run:
        status = _read_status_unlocked(run)
        if status.get("state") != "CRITICIZING":
            raise ValueError("critic verdicts may be recorded only while CRITICIZING")
        ledger = _read_ledger(run, task_id)
        expected_revision = ledger.get("revision")
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            raise ValueError("task ledger has invalid revision")
        record_id = _valid_identifier(critic_record_id, "critic record id")
        context_id = _nonempty(critic_context_id, "critic context id")
        _valid_identifier(artifact_version, "artifact version")
        _valid_identifier(evidence_version, "evidence version")
        if verdict not in {"APPROVE", "REVISE", "BLOCKED"}:
            raise ValueError("critic verdict must be APPROVE, REVISE, or BLOCKED")
        existing_record = next(
            (
                record
                for record in ledger.get("critic_verdict_history", [])
                if isinstance(record, dict) and record.get("record_id") == record_id
            ),
            None,
        )
        if existing_record is not None:
            expected_path = f"tasks/{task_id}/critics/{record_id}.md"
            _, existing_path = _secure_artifact(run, critic_path, "critic record")
            retry_matches = (
                critic_path == expected_path
                and existing_record.get("path") == expected_path
                and existing_record.get("critic_context_id") == context_id
                and existing_record.get("artifact_version") == artifact_version
                and existing_record.get("evidence_version") == evidence_version
                and existing_record.get("verdict") == verdict
                and existing_record.get("sha256") == _sha256(existing_path)
                and ledger.get("critic_verdict_history", [])[-1] == existing_record
            )
            if not retry_matches:
                raise ValueError("critic record id already exists with different content")
            _repair_task_pointers_unlocked(run, task_id, ledger)
            return ledger
        if context_id == ledger.get("worker_context_id") or any(
            context_id == attempt.get("worker_context_id")
            for attempt in ledger.get("attempts", [])
            if isinstance(attempt, dict)
        ):
            raise ValueError("critic context must be independent from every worker context")
        if any(
            context_id == record.get("critic_context_id")
            for record in ledger.get("critic_verdict_history", [])
            if isinstance(record, dict)
        ):
            raise ValueError("each critic verdict requires a fresh distinct context")
        artifacts = ledger.get("artifact_versions", [])
        evidence_records = ledger.get("evidence_versions", [])
        if not artifacts or artifacts[-1].get("version") != artifact_version:
            raise ValueError("critic artifact version is not the current immutable artifact")
        if not evidence_records or evidence_records[-1].get("version") != evidence_version:
            raise ValueError("critic evidence version is not the current immutable evidence")
        artifact = artifacts[-1]
        evidence = evidence_records[-1]
        _, live_artifact = _secure_artifact(run, artifact.get("path"), "critic artifact")
        if _sha256(live_artifact) != artifact.get("sha256"):
            raise ValueError("task artifact digest does not match before criticism")
        _, live_evidence = _secure_artifact(
            run, evidence.get("path"), "critic evidence", directory=True
        )
        _, live_tree = _tree_manifest(live_evidence)
        if live_tree != evidence.get("tree_sha256"):
            raise ValueError("task evidence tree digest does not match before criticism")
        critic_relative, critic_file = _secure_artifact(run, critic_path, "critic record")
        if critic_relative != f"tasks/{task_id}/critics/{record_id}.md":
            raise ValueError("critic record must use its canonical immutable path")
        critic, critic_digest = _parse_markdown_bound(
            critic_file, "Critic Verdict", CRITIC_FIELDS, "Critic Verdict"
        )
        expected_values = {
            "Critic record ID": record_id,
            "Critic context ID": context_id,
            "Task identifier": task_id,
            "Requirements revision": ledger["requirements"]["revision"],
            "Plan revision": ledger["plan"]["revision"],
            "Artifact version": artifact_version,
            "Artifact SHA-256": artifact["sha256"],
            "Evidence version": evidence_version,
            "Evidence tree SHA-256": evidence["tree_sha256"],
            "Verdict": verdict,
        }
        for field, expected in expected_values.items():
            if critic[field] != expected:
                raise ValueError(f"Critic Verdict {field} does not match bound ledger data")
        if critic["Direct artifact and evidence inspection performed"].lower() != "yes":
            raise ValueError("Critic Verdict must confirm direct artifact and evidence inspection")
        recorded_at = _next_timestamp(status, ledger)
        record = {
            "record_id": record_id,
            "path": critic_relative,
            "sha256": critic_digest,
            "critic_context_id": context_id,
            "artifact_version": artifact_version,
            "artifact_sha256": artifact["sha256"],
            "evidence_version": evidence_version,
            "evidence_tree_sha256": evidence["tree_sha256"],
            "verdict": verdict,
            "recorded_at": recorded_at,
        }
        integration_status = {
            "status": "APPROVED_NOT_INTEGRATED" if verdict == "APPROVE" else "INVALIDATED",
            "artifact_version": artifact_version,
            "evidence_version": evidence_version,
            "approval_record_id": record_id if verdict == "APPROVE" else None,
        }
        next_ledger = {
            **ledger,
            "state": "APPROVED" if verdict == "APPROVE" else verdict,
            "critic_verdict_history": [
                *ledger.get("critic_verdict_history", []), record
            ],
            "authoritative_integration_status": integration_status,
        }
        _write_ledger(run, task_id, next_ledger, expected_revision)
        _write_json_atomic(
            run / f"tasks/{task_id}/critic.md",
            {
                "schema_version": SCHEMA_VERSION,
                "record_id": record_id,
                "path": critic_relative,
                "sha256": record["sha256"],
            },
        )
        return next_ledger


def integrate_task(run_dir: Path, task_id: str) -> dict[str, object]:
    """Mark the exact current approved task version as integrated."""
    with _run_lock(run_dir) as run:
        status = _read_status_unlocked(run)
        if status.get("state") != "INTEGRATING":
            raise ValueError("tasks may be integrated only while INTEGRATING")
        ledger = _read_ledger(run, task_id)
        expected_revision = ledger.get("revision")
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            raise ValueError("task ledger has invalid revision")
        integration = ledger.get("authoritative_integration_status")
        if not isinstance(integration, dict) or integration.get("status") != "APPROVED_NOT_INTEGRATED":
            raise ValueError("task has no current independent approval to integrate")
        errors = _task_errors(run, task_id, ledger)
        if errors:
            raise ValueError("; ".join(errors))
        next_ledger = {
            **ledger,
            "state": "INTEGRATED",
            "authoritative_integration_status": {**integration, "status": "INTEGRATED"},
        }
        _write_ledger(run, task_id, next_ledger, expected_revision)
        return next_ledger


def _task_directories(run: Path) -> list[Path]:
    _, tasks = _secure_artifact(run, "tasks", "tasks root", directory=True)
    directories: list[Path] = []
    for child in sorted(tasks.iterdir(), key=lambda item: item.name):
        _reject_reparse(child, "task directory")
        if not child.is_dir():
            raise ValueError(f"unexpected non-directory in tasks: {child.name}")
        _valid_identifier(child.name, "task id")
        directories.append(child)
    return directories


def _pointer_errors(
    run: Path, task_id: str, name: str, expected: dict[str, object]
) -> list[str]:
    errors: list[str] = []
    try:
        _, pointer_path = _secure_artifact(run, f"tasks/{task_id}/{name}.md", f"task {task_id} {name} pointer")
        pointer = _load_json(pointer_path, f"task {task_id} {name} pointer")
    except ValueError as error:
        return [str(error)]
    fields = {"schema_version", "version", "path", "sha256"} if name == "result" else {"schema_version", "record_id", "path", "sha256"}
    if not isinstance(pointer, dict) or set(pointer) != fields:
        return [f"task {task_id} {name} pointer has invalid fields"]
    for field in fields:
        if pointer.get(field) != expected.get(field):
            errors.append(f"task {task_id} {name} pointer {field} does not match ledger")
    return errors


def _task_errors(
    run: Path, task_id: str, ledger: object, *, check_pointers: bool = True
) -> list[str]:
    label = f"task {task_id}"
    errors: list[str] = []
    if not isinstance(ledger, dict):
        return [f"{label} ledger is not an object"]
    if set(ledger) != TASK_LEDGER_FIELDS:
        errors.append(f"{label} ledger has invalid fields")
    if ledger.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"{label} ledger has invalid schema version")
    if ledger.get("task_id") != task_id:
        errors.append(f"{label} ledger task id does not match directory")
    revision = ledger.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        errors.append(f"{label} ledger has invalid revision")
    for field in ("owner", "worker_context_id"):
        try:
            _nonempty(ledger.get(field), f"{label} {field}")
        except ValueError as error:
            errors.append(str(error))
    for field in ("dependencies", "ownership", "acceptance_gates", "evidence_requirements", "safety_limits"):
        try:
            _string_list(ledger.get(field), f"{label} {field}", allow_empty=field == "dependencies")
        except ValueError as error:
            errors.append(str(error))
    ownership = ledger.get("ownership")
    if isinstance(ownership, list):
        safe_ownership: list[str] = []
        for boundary in ownership:
            try:
                safe_ownership.append(_safe_relative(boundary, f"{label} ownership boundary"))
            except ValueError as error:
                errors.append(str(error))
        for index, first in enumerate(safe_ownership):
            for second in safe_ownership[index + 1 :]:
                if _paths_overlap(first, second):
                    errors.append(f"{label} has overlap ownership {first} and {second}")
    brief = ledger.get("brief")
    if not isinstance(brief, dict) or set(brief) != {"path", "sha256"}:
        errors.append(f"{label} brief binding is invalid")
    else:
        try:
            _, brief_path = _secure_artifact(run, brief.get("path"), f"{label} brief")
            parsed, brief_digest = _parse_markdown_bound(
                brief_path, "Task Brief", BRIEF_FIELDS, f"{label} Task Brief"
            )
            if parsed["Task identifier"] != task_id:
                errors.append(f"{label} Task Brief identifier does not match")
            if parsed["Owner"] != ledger.get("owner"):
                errors.append(f"{label} Task Brief owner does not match ledger")
            if parsed["Worker context ID"] != ledger.get("worker_context_id"):
                errors.append(f"{label} Task Brief worker context does not match ledger")
            if brief_digest != brief.get("sha256"):
                errors.append(f"{label} brief digest does not match")
        except ValueError as error:
            errors.append(str(error))
    for field, parser, expected_path, revision_field in (
        ("requirements", _requirements, "requirements.md", "Requirements revision"),
        ("plan", _plan, "plan.md", "Plan revision"),
    ):
        binding = ledger.get(field)
        if not isinstance(binding, dict) or set(binding) != {"revision", "path", "sha256"}:
            errors.append(f"{label} {field} binding is invalid")
            continue
        if binding.get("path") != expected_path:
            errors.append(f"{label} {field} path is invalid")
            continue
        try:
            values, digest = parser(run)
        except ValueError as error:
            errors.append(str(error))
        else:
            if binding.get("revision") != values[revision_field]:
                errors.append(f"{label} {field} revision does not match")
            if binding.get("sha256") != digest:
                errors.append(f"{label} {field} digest does not match")
    artifacts = ledger.get("artifact_versions")
    evidence_versions = ledger.get("evidence_versions")
    attempts = ledger.get("attempts")
    critics = ledger.get("critic_verdict_history")
    revisions = ledger.get("revision_history")
    requirements_binding = (
        ledger.get("requirements") if isinstance(ledger.get("requirements"), dict) else {}
    )
    plan_binding = ledger.get("plan") if isinstance(ledger.get("plan"), dict) else {}
    if not isinstance(artifacts, list):
        errors.append(f"{label} artifact versions is not an array")
        artifacts = []
    if not isinstance(evidence_versions, list):
        errors.append(f"{label} evidence versions is not an array")
        evidence_versions = []
    if not isinstance(attempts, list):
        errors.append(f"{label} attempts is not an array")
        attempts = []
    if not isinstance(critics, list):
        errors.append(f"{label} critic history is not an array")
        critics = []
    if not isinstance(revisions, list) or not revisions:
        errors.append(f"{label} revision history is empty or invalid")
    artifact_by_version: dict[str, dict[str, object]] = {}
    artifact_times: list[datetime] = []
    for index, record in enumerate(artifacts):
        if not isinstance(record, dict) or set(record) != {"version", "path", "sha256", "recorded_at"}:
            errors.append(f"{label} artifact record {index} has invalid fields")
            continue
        version = record.get("version")
        if not isinstance(version, str) or version in artifact_by_version:
            errors.append(f"{label} artifact record {index} reuses an invalid version")
            continue
        artifact_by_version[version] = record
        try:
            _, artifact_path = _secure_artifact(run, record.get("path"), f"{label} artifact {version}")
            if record.get("path") != f"tasks/{task_id}/results/{version}.md":
                errors.append(f"{label} artifact {version} path is not canonical")
            result, artifact_digest = _parse_markdown_bound(
                artifact_path,
                "Worker Result",
                RESULT_FIELDS,
                f"{label} Worker Result {version}",
            )
            if artifact_digest != record.get("sha256"):
                errors.append(f"{label} artifact digest does not match for {version}")
            if result["Task identifier"] != task_id:
                errors.append(f"{label} Worker Result {version} task id does not match")
            if result["State"] != "READY_FOR_CRITIC":
                errors.append(f"{label} Worker Result {version} state is invalid")
            if result["Owner"] != ledger.get("owner"):
                errors.append(f"{label} Worker Result {version} owner does not match ledger")
            if result["Requirements revision"] != requirements_binding.get("revision"):
                errors.append(f"{label} Worker Result {version} requirements revision is stale")
            if result["Plan revision"] != plan_binding.get("revision"):
                errors.append(f"{label} Worker Result {version} plan revision is stale")
        except ValueError as error:
            errors.append(str(error))
            try:
                if _sha256(artifact_path) != record.get("sha256"):
                    errors.append(f"{label} artifact digest does not match for {version}")
            except (OSError, ValueError):
                pass
        artifact_time = _parse_utc(record.get("recorded_at"))
        if artifact_time is None:
            errors.append(f"{label} artifact record {version} has invalid timestamp")
        else:
            artifact_times.append(artifact_time)
    evidence_by_version: dict[str, dict[str, object]] = {}
    evidence_times: list[datetime] = []
    for index, record in enumerate(evidence_versions):
        if not isinstance(record, dict) or set(record) != {"version", "path", "tree_sha256", "files", "recorded_at"}:
            errors.append(f"{label} evidence record {index} has invalid fields")
            continue
        version = record.get("version")
        if not isinstance(version, str) or version in evidence_by_version:
            errors.append(f"{label} evidence record {index} reuses an invalid version")
            continue
        evidence_by_version[version] = record
        try:
            _, evidence_path = _secure_artifact(run, record.get("path"), f"{label} evidence {version}", directory=True)
            if record.get("path") != f"tasks/{task_id}/evidence/{version}":
                errors.append(f"{label} evidence {version} path is not canonical")
            files, digest = _tree_manifest(evidence_path)
            if files != record.get("files") or digest != record.get("tree_sha256"):
                errors.append(f"{label} evidence tree digest does not match for {version}")
        except ValueError as error:
            errors.append(str(error))
        evidence_time = _parse_utc(record.get("recorded_at"))
        if evidence_time is None:
            errors.append(f"{label} evidence record {version} has invalid timestamp")
        else:
            evidence_times.append(evidence_time)
    if len(attempts) != len(artifacts) or len(attempts) != len(evidence_versions):
        errors.append(f"{label} attempt and immutable version counts do not match")
    attempt_times: list[datetime] = []
    for index, attempt in enumerate(attempts):
        expected = {"attempt", "worker_context_id", "result_version", "evidence_version", "recorded_at"}
        if not isinstance(attempt, dict) or set(attempt) != expected:
            errors.append(f"{label} attempt {index} has invalid fields")
            continue
        if attempt.get("attempt") != index + 1:
            errors.append(f"{label} attempt {index} has invalid sequence")
        if attempt.get("result_version") not in artifact_by_version or attempt.get("evidence_version") not in evidence_by_version:
            errors.append(f"{label} attempt {index} references unknown immutable versions")
        artifact_record = artifact_by_version.get(attempt.get("result_version"))
        if artifact_record is not None:
            try:
                _, result_path = _secure_artifact(
                    run, artifact_record.get("path"), f"{label} attempt result"
                )
                result_values, result_digest = _parse_markdown_bound(
                    result_path,
                    "Worker Result",
                    RESULT_FIELDS,
                    f"{label} attempt Worker Result",
                )
                if result_digest != artifact_record.get("sha256"):
                    errors.append(f"{label} attempt {index} result digest does not match")
                if result_values["Worker context ID"] != attempt.get("worker_context_id"):
                    errors.append(f"{label} attempt {index} worker context does not match result")
                if result_values["Attempt"] != str(index + 1):
                    errors.append(f"{label} attempt {index} number does not match result")
            except ValueError as error:
                errors.append(str(error))
        attempt_time = _parse_utc(attempt.get("recorded_at"))
        if attempt_time is None:
            errors.append(f"{label} attempt {index} has invalid timestamp")
        else:
            attempt_times.append(attempt_time)
    critic_by_id: dict[str, dict[str, object]] = {}
    contexts: set[str] = set()
    critic_times: list[datetime] = []
    worker_contexts = {
        attempt.get("worker_context_id") for attempt in attempts if isinstance(attempt, dict)
    } | {ledger.get("worker_context_id")}
    for index, record in enumerate(critics):
        expected = {
            "record_id", "path", "sha256", "critic_context_id", "artifact_version",
            "artifact_sha256", "evidence_version", "evidence_tree_sha256", "verdict", "recorded_at",
        }
        if not isinstance(record, dict) or set(record) != expected:
            errors.append(f"{label} critic record {index} has invalid fields")
            continue
        record_id = record.get("record_id")
        context_id = record.get("critic_context_id")
        if not isinstance(record_id, str) or record_id in critic_by_id:
            errors.append(f"{label} critic record {index} reuses an invalid id")
            continue
        critic_by_id[record_id] = record
        if not isinstance(context_id, str) or context_id in contexts or context_id in worker_contexts:
            errors.append(f"{label} critic record {record_id} is not a fresh independent context")
        else:
            contexts.add(context_id)
        artifact = artifact_by_version.get(record.get("artifact_version"))
        evidence = evidence_by_version.get(record.get("evidence_version"))
        if artifact is None or record.get("artifact_sha256") != artifact.get("sha256"):
            errors.append(f"{label} critic record {record_id} artifact binding is stale")
        if evidence is None or record.get("evidence_tree_sha256") != evidence.get("tree_sha256"):
            errors.append(f"{label} critic record {record_id} evidence binding is stale")
        try:
            _, critic_path = _secure_artifact(run, record.get("path"), f"{label} critic record {record_id}")
            if record.get("path") != f"tasks/{task_id}/critics/{record_id}.md":
                errors.append(f"{label} critic record {record_id} path is not canonical")
            critic, critic_digest = _parse_markdown_bound(
                critic_path,
                "Critic Verdict",
                CRITIC_FIELDS,
                f"{label} Critic Verdict {record_id}",
            )
            if critic_digest != record.get("sha256"):
                errors.append(f"{label} critic record {record_id} digest does not match")
            critic_expected = {
                "Critic record ID": record_id,
                "Critic context ID": context_id,
                "Task identifier": task_id,
                "Requirements revision": requirements_binding.get("revision"),
                "Plan revision": plan_binding.get("revision"),
                "Artifact version": record.get("artifact_version"),
                "Artifact SHA-256": record.get("artifact_sha256"),
                "Evidence version": record.get("evidence_version"),
                "Evidence tree SHA-256": record.get("evidence_tree_sha256"),
                "Verdict": record.get("verdict"),
            }
            for field, expected_value in critic_expected.items():
                if critic[field] != expected_value:
                    errors.append(
                        f"{label} Critic Verdict {record_id} {field} does not match ledger"
                    )
            if critic["Direct artifact and evidence inspection performed"].lower() != "yes":
                errors.append(
                    f"{label} Critic Verdict {record_id} lacks direct inspection"
                )
        except ValueError as error:
            errors.append(str(error))
        if record.get("verdict") not in {"APPROVE", "REVISE", "BLOCKED"}:
            errors.append(f"{label} critic record {record_id} has invalid verdict")
        critic_time = _parse_utc(record.get("recorded_at"))
        if critic_time is None:
            errors.append(f"{label} critic record {record_id} has invalid timestamp")
        else:
            critic_times.append(critic_time)

    def check_strict_times(values: list[datetime], sequence: str) -> None:
        if any(current <= previous for previous, current in zip(values, values[1:])):
            errors.append(f"{label} {sequence} timestamps are not strictly monotonic")

    check_strict_times(attempt_times, "attempt")
    check_strict_times(artifact_times, "artifact")
    check_strict_times(evidence_times, "evidence")
    check_strict_times(critic_times, "critic")
    if isinstance(revisions, list):
        revision_times: list[datetime] = []
        if len(revisions) != len(artifacts) + 1:
            errors.append(f"{label} revision history length does not match result events")
        for index, entry in enumerate(revisions):
            if not isinstance(entry, dict) or set(entry) != {"from", "to", "reason", "at"}:
                errors.append(f"{label} revision history entry {index} has invalid fields")
                continue
            if index == 0:
                if entry.get("from") is not None or entry.get("to") is not None:
                    errors.append(f"{label} revision history assignment entry is invalid")
            elif index <= len(artifacts):
                expected_from = artifacts[index - 2].get("version") if index > 1 else None
                expected_to = artifacts[index - 1].get("version")
                if entry.get("from") != expected_from or entry.get("to") != expected_to:
                    errors.append(
                        f"{label} revision history entry {index} does not match immutable versions"
                    )
                if entry.get("at") != artifacts[index - 1].get("recorded_at"):
                    errors.append(
                        f"{label} revision history entry {index} timestamp does not match result event"
                    )
            if not isinstance(entry.get("reason"), str) or not entry.get("reason", "").strip():
                errors.append(f"{label} revision history entry {index} has no reason")
            parsed_time = _parse_utc(entry.get("at"))
            if parsed_time is None:
                errors.append(f"{label} revision history entry {index} has invalid timestamp")
            else:
                revision_times.append(parsed_time)
        check_strict_times(revision_times, "revision history")
    if artifacts and check_pointers:
        current = artifacts[-1]
        expected = {
            "schema_version": SCHEMA_VERSION,
            "version": current.get("version"),
            "path": current.get("path"),
            "sha256": current.get("sha256"),
        }
        errors.extend(_pointer_errors(run, task_id, "result", expected))
    if critics and check_pointers:
        current_critic = critics[-1]
        expected = {
            "schema_version": SCHEMA_VERSION,
            "record_id": current_critic.get("record_id"),
            "path": current_critic.get("path"),
            "sha256": current_critic.get("sha256"),
        }
        errors.extend(_pointer_errors(run, task_id, "critic", expected))
    integration = ledger.get("authoritative_integration_status")
    if not isinstance(integration, dict) or set(integration) != {"status", "artifact_version", "evidence_version", "approval_record_id"}:
        errors.append(f"{label} integration status has invalid fields")
    else:
        if integration.get("status") not in {"INVALIDATED", "APPROVED_NOT_INTEGRATED", "INTEGRATED"}:
            errors.append(f"{label} integration status is invalid")
        if integration.get("status") in {"APPROVED_NOT_INTEGRATED", "INTEGRATED"}:
            approval = critic_by_id.get(integration.get("approval_record_id"))
            current_artifact = artifacts[-1] if artifacts else None
            current_evidence = evidence_versions[-1] if evidence_versions else None
            if (
                approval is None
                or approval.get("verdict") != "APPROVE"
                or current_artifact is None
                or current_evidence is None
                or approval.get("artifact_version") != current_artifact.get("version")
                or approval.get("artifact_sha256") != current_artifact.get("sha256")
                or approval.get("evidence_version") != current_evidence.get("version")
                or approval.get("evidence_tree_sha256") != current_evidence.get("tree_sha256")
                or integration.get("artifact_version") != current_artifact.get("version")
                or integration.get("evidence_version") != current_evidence.get("version")
            ):
                errors.append(f"{label} current approval coverage is stale or incomplete")
    expected_revision = len(attempts) + len(critics)
    if isinstance(integration, dict) and integration.get("status") == "INTEGRATED":
        expected_revision += 1
    if ledger.get("revision") != expected_revision:
        errors.append(
            f"{label} revision {ledger.get('revision')} does not match committed event count {expected_revision}"
        )
    expected_state = "ASSIGNED"
    if artifacts:
        expected_state = "RESULT_READY"
    if critics and artifacts and evidence_versions:
        current_critic = critics[-1]
        if (
            current_critic.get("artifact_version") == artifacts[-1].get("version")
            and current_critic.get("evidence_version") == evidence_versions[-1].get("version")
        ):
            verdict = current_critic.get("verdict")
            expected_state = {
                "APPROVE": "APPROVED",
                "REVISE": "REVISE",
                "BLOCKED": "BLOCKED",
            }.get(verdict, expected_state)
    if isinstance(integration, dict) and integration.get("status") == "INTEGRATED":
        expected_state = "INTEGRATED"
    if ledger.get("state") != expected_state:
        errors.append(
            f"{label} state {ledger.get('state')} does not match derived state {expected_state}"
        )
    return errors


def _all_tasks(run: Path) -> tuple[dict[str, dict[str, object]], list[str]]:
    ledgers: dict[str, dict[str, object]] = {}
    errors: list[str] = []
    try:
        task_dirs = _task_directories(run)
    except ValueError as error:
        return {}, [str(error)]
    for task_dir in task_dirs:
        task_id = task_dir.name
        ledger_path = task_dir / "ledger.json"
        if not ledger_path.is_file() or _is_reparse(ledger_path):
            errors.append(f"task {task_id} is missing a regular authoritative ledger")
            continue
        try:
            ledger = _load_json(ledger_path, f"tasks/{task_id}/ledger.json")
        except ValueError as error:
            errors.append(str(error))
            continue
        if isinstance(ledger, dict):
            try:
                _require_supported_schema(ledger)
            except ValueError as error:
                errors.append(f"task {task_id}: {error}")
                continue
            ledgers[task_id] = ledger
        errors.extend(_task_errors(run, task_id, ledger))
    all_ownership: list[tuple[str, str]] = []
    for task_id, ledger in ledgers.items():
        dependencies = ledger.get("dependencies", [])
        if isinstance(dependencies, list):
            for dependency in dependencies:
                if dependency == task_id:
                    errors.append(f"task {task_id} depends on itself")
                elif dependency not in ledgers:
                    errors.append(f"task {task_id} has unknown dependency {dependency}")
        ownership = ledger.get("ownership", [])
        if isinstance(ownership, list):
            for boundary in ownership:
                if not isinstance(boundary, str):
                    continue
                try:
                    safe_boundary = _safe_relative(boundary, f"task {task_id} ownership boundary")
                except ValueError:
                    continue
                for prior_boundary, prior_task in all_ownership:
                    if prior_task != task_id and _paths_overlap(prior_boundary, safe_boundary):
                        errors.append(
                            f"tasks {prior_task} and {task_id} overlap ownership "
                            f"{prior_boundary} and {safe_boundary}"
                        )
                all_ownership.append((safe_boundary, task_id))
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(task_id: str) -> None:
        if task_id in visiting:
            errors.append(f"task dependency graph contains a cycle at {task_id}")
            return
        if task_id in visited:
            return
        visiting.add(task_id)
        dependencies = ledgers[task_id].get("dependencies", [])
        if isinstance(dependencies, list):
            for dependency in dependencies:
                if isinstance(dependency, str) and dependency in ledgers:
                    visit(dependency)
        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in ledgers:
        visit(task_id)
    return ledgers, errors


def _clarification_errors(run: Path, status: dict[str, object]) -> list[str]:
    errors: list[str] = []
    pending = status.get("pending_clarification")
    clarification_history = status.get("clarification_history")
    lifecycle = status.get("history")
    if not isinstance(clarification_history, list):
        return ["clarification history is not an array"]
    if not isinstance(lifecycle, list):
        return ["status history is not an array"]

    def validate_record(record: object, label: str, resolved: bool) -> None:
        required = RESOLVED_CLARIFICATION_FIELDS if resolved else PENDING_CLARIFICATION_FIELDS
        if not isinstance(record, dict) or set(record) != required:
            errors.append(f"{label} has invalid fields")
            return
        if record.get("schema_version") != SCHEMA_VERSION:
            errors.append(f"{label} has invalid schema version")
        identifier = record.get("clarification_id")
        try:
            _valid_identifier(identifier, f"{label} clarification id")
            _, packet_relative, packet_path = _packet(run, record.get("packet"), identifier)
            if packet_relative != record.get("packet") or _sha256(packet_path) != record.get("packet_sha256"):
                errors.append(f"{label} clarification packet digest does not match")
        except ValueError as error:
            errors.append(str(error))
        if record.get("origin_stage") not in {"INTERROGATING", "PLANNING"}:
            errors.append(f"{label} has invalid origin stage")
        context = record.get("interrogator_context_id")
        if context is not None and (not isinstance(context, str) or not context.strip()):
            errors.append(f"{label} has invalid interrogator context id")
        if not isinstance(record.get("fresh_context_recovery"), str) or not record.get("fresh_context_recovery", "").strip():
            errors.append(f"{label} needs a fresh-context recovery strategy")
        recorded_at = _parse_utc(record.get("recorded_at"))
        if recorded_at is None:
            errors.append(f"{label} has invalid recorded_at timestamp")
        origin = record.get("origin_stage")
        clarify_index = record.get("clarify_transition_index")
        if origin == "PLANNING":
            if not isinstance(clarify_index, int) or isinstance(clarify_index, bool) or not 0 <= clarify_index < len(lifecycle):
                errors.append(f"{label} has invalid clarify transition index")
            else:
                edge = lifecycle[clarify_index]
                if not isinstance(edge, dict) or edge.get("from") != "PLANNING" or edge.get("to") != "CLARIFYING" or edge.get("artifact") != record.get("packet") or edge.get("artifact_sha256") != record.get("packet_sha256") or edge.get("at") != record.get("recorded_at"):
                    errors.append(f"{label} clarification lifecycle edge does not match")
        elif clarify_index is not None:
            errors.append(f"{label} interrogation clarification index must be null")
        if resolved:
            resolved_at = _parse_utc(record.get("resolved_at"))
            if resolved_at is None or (recorded_at is not None and resolved_at <= recorded_at):
                errors.append(f"{label} has invalid or non-monotonic resolved_at timestamp")
            expected_answer = f"clarifications/{identifier}-answer.json"
            try:
                answer_relative, answer_path = _secure_artifact(run, record.get("answer_artifact"), f"{label} answer")
                if answer_relative != expected_answer:
                    errors.append(f"{label} answer path is not canonical")
                if _sha256(answer_path) != record.get("answer_sha256"):
                    errors.append(f"{label} answer digest does not match")
            except ValueError as error:
                errors.append(str(error))
            if record.get("requirements_path") != "requirements.md":
                errors.append(f"{label} requirements path is invalid")
            else:
                try:
                    values, digest = _requirements(run)
                    if values["Requirements revision"] != record.get("requirements_revision") or digest != record.get("requirements_sha256"):
                        errors.append(f"{label} requirements binding is stale")
                except ValueError as error:
                    errors.append(str(error))
            answer_index = record.get("answer_transition_index")
            if origin == "PLANNING":
                if not isinstance(answer_index, int) or isinstance(answer_index, bool) or answer_index != clarify_index + 1 or not 0 <= answer_index < len(lifecycle):
                    errors.append(f"{label} has invalid answer transition index")
                else:
                    edge = lifecycle[answer_index]
                    if not isinstance(edge, dict) or edge.get("from") != "CLARIFYING" or edge.get("to") != "INTERROGATING" or edge.get("artifact") != record.get("answer_artifact") or edge.get("artifact_sha256") != record.get("answer_sha256") or edge.get("at") != record.get("resolved_at"):
                        errors.append(f"{label} answer lifecycle edge does not match")
            elif answer_index is not None:
                errors.append(f"{label} interrogation answer index must be null")

    for index, record in enumerate(clarification_history):
        validate_record(record, f"clarification history entry {index}", True)
    if pending is not None:
        validate_record(pending, "pending clarification", False)
        if isinstance(pending, dict):
            expected_state = "CLARIFYING" if pending.get("origin_stage") == "PLANNING" else "INTERROGATING"
            if status.get("state") != expected_state:
                errors.append("pending clarification state does not match its origin")
    bound: list[int] = []
    for record in [*clarification_history, pending]:
        if isinstance(record, dict):
            for field in ("clarify_transition_index", "answer_transition_index"):
                value = record.get(field)
                if isinstance(value, int) and not isinstance(value, bool):
                    bound.append(value)
    if len(bound) != len(set(bound)):
        errors.append("clarification lifecycle index is bound more than once")
    for index, edge in enumerate(lifecycle):
        if isinstance(edge, dict) and (
            (edge.get("from"), edge.get("to")) == ("PLANNING", "CLARIFYING")
            or (edge.get("from"), edge.get("to")) == ("CLARIFYING", "INTERROGATING")
        ) and index not in set(bound):
            errors.append(f"history entry {index} has an unbound clarification edge")
    return errors


def _final_errors(run: Path, verdict: str) -> list[str]:
    errors: list[str] = []
    try:
        _, path = _secure_artifact(run, "final-verification.md", "Final Verification")
        final = _parse_markdown(path, "Final Verification", FINAL_FIELDS, "Final Verification")
    except ValueError as error:
        return [str(error)]
    if final["Terminal verdict"] != verdict:
        errors.append("Final Verification terminal verdict does not match transition")
    if verdict == "VERIFIED":
        try:
            requirements, requirements_digest = _requirements(run)
            plan, plan_digest = _plan(run)
        except ValueError as error:
            return [*errors, str(error)]
        requirements_revision = requirements["Requirements revision"]
        plan_revision = plan["Plan revision"]
    else:
        # An early setup/authority blocker can occur before either document is
        # complete. It must still bind the exact placeholder bytes rather than
        # inventing completed requirements or a plan.
        _, requirements_path = _secure_artifact(
            run, "requirements.md", "requirements"
        )
        _, plan_path = _secure_artifact(run, "plan.md", "plan")
        requirements_digest = _sha256(requirements_path)
        plan_digest = _sha256(plan_path)
        try:
            requirements_revision = _requirements(run)[0]["Requirements revision"]
        except ValueError:
            requirements_revision = "unavailable"
        try:
            plan_revision = _plan(run)[0]["Plan revision"]
        except ValueError:
            plan_revision = "unavailable"
    expected = {
        "Requirements revision": requirements_revision,
        "Requirements path": "requirements.md",
        "Requirements SHA-256": requirements_digest,
        "Plan revision": plan_revision,
        "Plan path": "plan.md",
        "Plan SHA-256": plan_digest,
    }
    for field, value in expected.items():
        if final[field] != value:
            errors.append(f"Final Verification {field} does not match authoritative artifact")
    try:
        coverage = json.loads(final["Integrated task records"])
    except json.JSONDecodeError:
        errors.append("Final Verification Integrated task records must be a JSON object")
        coverage = None
    ledgers, task_errors = _all_tasks(run)
    errors.extend(task_errors)
    expected_coverage: dict[str, object] = {}
    for task_id, ledger in ledgers.items():
        integration = ledger.get("authoritative_integration_status", {})
        critics = ledger.get("critic_verdict_history", [])
        artifacts = ledger.get("artifact_versions", [])
        evidence = ledger.get("evidence_versions", [])
        approval = next(
            (
                record
                for record in critics
                if isinstance(record, dict)
                and record.get("record_id") == integration.get("approval_record_id")
            ),
            None,
        )
        if not artifacts or not evidence or approval is None:
            continue
        expected_coverage[task_id] = {
            "approval_record_id": approval["record_id"],
            "artifact_sha256": artifacts[-1]["sha256"],
            "artifact_version": artifacts[-1]["version"],
            "critic_record_sha256": approval["sha256"],
            "evidence_tree_sha256": evidence[-1]["tree_sha256"],
            "evidence_version": evidence[-1]["version"],
        }
    if verdict == "VERIFIED":
        if any(
            ledger.get("authoritative_integration_status", {}).get("status") != "INTEGRATED"
            for ledger in ledgers.values()
        ):
            errors.append("Final Verification cannot verify unintegrated tasks")
        if not ledgers:
            errors.append("Final Verification cannot verify an empty task graph")
        if coverage != expected_coverage:
            errors.append("Final Verification integrated task coverage does not match")
        if final["Acceptance criteria and final gate results"] != "PASS":
            errors.append("Final Verification acceptance gates must be PASS")
        if final["Cleanup and recovery status"] != "PASS":
            errors.append("Final Verification cleanup and recovery status must be PASS")
        if final["Incomplete gates"] != "[]" or final["Exact blockers and evidence"] != "[]":
            errors.append("Final Verification VERIFIED verdict cannot retain incomplete gates or blockers")
    else:
        if final["Incomplete gates"] == "[]" or final["Exact blockers and evidence"] == "[]":
            errors.append("Final Verification BLOCKED verdict requires incomplete gates and blocker evidence")
    return errors


def _validate_unlocked(
    run: Path, *, allow_pending_requirements_update: bool = False
) -> list[str]:
    errors: list[str] = []
    for name in ("manifest.json", "requirements.md", "plan.md", "status.json"):
        try:
            _secure_artifact(run, name, name)
        except ValueError as error:
            errors.append(str(error))
    for name in ("clarifications", "tasks"):
        try:
            _secure_artifact(run, name, name, directory=True)
        except ValueError as error:
            errors.append(str(error))
    if errors:
        return errors
    try:
        manifest = _load_json(run / "manifest.json", "manifest.json")
    except ValueError as error:
        errors.append(str(error))
        manifest = None
    if not isinstance(manifest, dict):
        errors.append("manifest is not a JSON object")
    else:
        try:
            _require_supported_schema(manifest)
        except ValueError as error:
            errors.append(str(error))
        if set(manifest) != MANIFEST_FIELDS:
            errors.append("manifest has invalid fields")
        if manifest.get("run_id") != run.name:
            errors.append("manifest run_id does not match run directory")
        if not isinstance(manifest.get("task"), str) or not manifest.get("task", "").strip():
            errors.append("manifest task must be a non-empty string")
        if manifest.get("runtime") not in {"codex", "claude", "hermes"}:
            errors.append("manifest runtime must be codex, claude, or hermes")
        if not isinstance(manifest.get("models"), dict):
            errors.append("manifest models must be a JSON object")
        if _parse_utc(manifest.get("created_at")) is None:
            errors.append("manifest created_at must be a strict UTC ISO-8601 string")
    try:
        status = _read_status_unlocked(run)
    except ValueError as error:
        errors.append(str(error))
        return errors
    if set(status) != STATUS_FIELDS:
        errors.append("status has invalid fields")
    if status.get("schema_version") != SCHEMA_VERSION:
        errors.append("status has invalid schema version")
    revision = status.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        errors.append("status has invalid revision")
    state = status.get("state")
    history = status.get("history")
    if not isinstance(state, str) or state not in TRANSITIONS:
        errors.append("status has an unknown current state")
    if not isinstance(history, list):
        errors.append("status has no valid transition history")
        return errors
    previous_state = "INITIALIZING"
    previous_time: datetime | None = None
    for index, entry in enumerate(history):
        label = f"history entry {index}"
        if not isinstance(entry, dict):
            errors.append(f"{label} is not an object")
            continue
        expected_fields = {"at", "from", "reason", "to"}
        if "artifact" in entry or "artifact_sha256" in entry:
            expected_fields |= {"artifact", "artifact_sha256"}
        if set(entry) != expected_fields:
            errors.append(f"{label} has invalid fields")
        source = entry.get("from")
        destination = entry.get("to")
        if not isinstance(source, str) or source not in TRANSITIONS:
            errors.append(f"{label} has an invalid source state")
        elif source != previous_state:
            errors.append(f"{label} does not continue from {previous_state}")
        if not isinstance(destination, str) or not isinstance(source, str) or source not in TRANSITIONS or destination not in TRANSITIONS[source]:
            errors.append(f"{label} has an invalid transition")
        if not isinstance(entry.get("reason"), str) or not entry.get("reason", "").strip():
            errors.append(f"{label} has no reason")
        timestamp = _parse_utc(entry.get("at"))
        if timestamp is None:
            errors.append(f"{label} has an invalid UTC timestamp")
        elif previous_time is not None and timestamp <= previous_time:
            errors.append(f"{label} timestamp is not strictly monotonic")
        else:
            previous_time = timestamp
        if "artifact" in entry:
            try:
                _, artifact = _secure_artifact(run, entry.get("artifact"), f"{label} artifact")
                live_digest = _sha256(artifact)
                if live_digest != entry.get("artifact_sha256"):
                    requirements_revision_authorized = False
                    if entry.get("artifact") == "requirements.md":
                        for clarification in status.get("clarification_history", []):
                            if (
                                isinstance(clarification, dict)
                                and clarification.get("requirements_sha256") == live_digest
                                and isinstance(
                                    clarification.get("clarify_transition_index"), int
                                )
                                and clarification["clarify_transition_index"] > index
                            ):
                                requirements_revision_authorized = True
                        pending = status.get("pending_clarification")
                        if (
                            allow_pending_requirements_update
                            and isinstance(pending, dict)
                            and pending.get("origin_stage") == "PLANNING"
                        ):
                            requirements_revision_authorized = True
                    if not requirements_revision_authorized:
                        errors.append(f"{label} artifact digest does not match")
            except ValueError as error:
                errors.append(str(error))
        if isinstance(destination, str):
            previous_state = destination
    if isinstance(state, str) and state != previous_state:
        errors.append("status state does not match final history transition")
    errors.extend(_clarification_errors(run, status))
    planning_seen = any(
        isinstance(entry, dict) and entry.get("to") == "PLANNING" for entry in history
    )
    executing_seen = any(
        isinstance(entry, dict) and entry.get("to") == "EXECUTING" for entry in history
    )
    if planning_seen:
        try:
            _requirements(run)
        except ValueError as error:
            errors.append(str(error))
    if executing_seen:
        try:
            _plan(run)
        except ValueError as error:
            errors.append(str(error))
    ledgers, task_errors = _all_tasks(run)
    errors.extend(task_errors)
    if executing_seen and not ledgers:
        errors.append("executing run has an empty task graph")
    if state == "VERIFIED":
        errors.extend(_final_errors(run, "VERIFIED"))
    if state == "BLOCKED":
        errors.extend(_final_errors(run, "BLOCKED"))
    return errors


def validate_run(run_dir: Path) -> list[str]:
    """Return every deterministic recovery inconsistency."""
    try:
        with _run_lock(run_dir) as run:
            return _validate_unlocked(run)
    except ValueError as error:
        return [str(error)]


def repair_run(run_dir: Path) -> list[str]:
    """Rebuild derived task pointers from authoritative, validated ledgers."""
    try:
        with _run_lock(run_dir) as run:
            manifest = _load_json(run / "manifest.json", "manifest.json")
            if not isinstance(manifest, dict):
                return ["manifest is not a JSON object"]
            _require_supported_schema(manifest)
            _read_status_unlocked(run)
            ledgers: dict[str, dict[str, object]] = {}
            errors: list[str] = []
            for task_dir in _task_directories(run):
                task_id = task_dir.name
                try:
                    ledger = _read_ledger(run, task_id)
                except ValueError as error:
                    errors.append(str(error))
                    continue
                ledgers[task_id] = ledger
                errors.extend(_task_errors(run, task_id, ledger, check_pointers=False))
            if errors:
                return errors
            for task_id, ledger in ledgers.items():
                _repair_task_pointers_unlocked(run, task_id, ledger)
            return _validate_unlocked(run)
    except ValueError as error:
        return [str(error)]


def _gate_errors(run: Path, current: str, target: str) -> list[str]:
    ledgers, errors = _all_tasks(run)
    if target == "EXECUTING":
        if not ledgers:
            errors.append("execution requires at least one validated task ledger")
    if target == "CRITICIZING":
        if not ledgers or any(not ledger.get("artifact_versions") for ledger in ledgers.values()):
            errors.append("criticism requires a current worker artifact and evidence for every task")
    if target == "REVISING":
        if not any(
            ledger.get("critic_verdict_history")
            and ledger["critic_verdict_history"][-1].get("verdict") == "REVISE"
            for ledger in ledgers.values()
        ):
            errors.append("revision requires a current REVISE critic verdict")
    if target == "INTEGRATING":
        if not ledgers:
            errors.append("integration requires a non-empty task graph")
        for task_id, ledger in ledgers.items():
            if ledger.get("authoritative_integration_status", {}).get("status") != "APPROVED_NOT_INTEGRATED":
                errors.append(f"task {task_id} lacks a current independent approval")
    if target == "VERIFYING":
        if not ledgers:
            errors.append("verification requires a non-empty task graph")
        for task_id, ledger in ledgers.items():
            if ledger.get("authoritative_integration_status", {}).get("status") != "INTEGRATED":
                errors.append(f"task {task_id} is not integrated")
    return errors


def transition_run(
    run_dir: Path, to_state: str, reason: str, artifact: str | None = None
) -> dict[str, object]:
    """Validate all current and target gates, then atomically transition."""
    with _run_lock(run_dir) as run:
        status = _read_status_unlocked(run)
        errors = _validate_unlocked(run)
        if errors:
            raise ValueError("run is inconsistent: " + "; ".join(errors))
        expected_revision = status.get("revision")
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            raise ValueError("status has invalid revision")
        current = status.get("state")
        if not isinstance(current, str):
            raise ValueError("status has no valid current state")
        if current in TERMINAL_STATES:
            raise ValueError(f"terminal state {current} cannot transition")
        if status.get("pending_clarification") is not None:
            pending = status["pending_clarification"]
            identifier = pending.get("clarification_id") if isinstance(pending, dict) else "invalid"
            raise ValueError(f"pending clarification {identifier} must be answered before transition")
        if current == "CLARIFYING" or to_state == "CLARIFYING":
            raise ValueError("CLARIFYING lifecycle edges require atomic clarification commands")
        if to_state not in TRANSITIONS.get(current, set()):
            raise ValueError(f"{current} -> {to_state} is not an allowed transition")
        reason_text = _nonempty(reason, "transition reason")
        material = to_state in {
            "PLANNING", "EXECUTING", "CRITICIZING", "REVISING", "INTEGRATING",
            "VERIFYING", "VERIFIED", "BLOCKED",
        }
        artifact_relative: str | None = None
        artifact_digest: str | None = None
        if material:
            artifact_relative, artifact_path = _secure_artifact(run, artifact, "transition artifact")
            artifact_digest = _sha256(artifact_path)
        elif artifact is not None:
            artifact_relative, artifact_path = _secure_artifact(run, artifact, "transition artifact")
            artifact_digest = _sha256(artifact_path)
        if to_state == "PLANNING":
            if artifact_relative != "requirements.md":
                raise ValueError("PLANNING requires requirements.md as its transition artifact")
            requirements, _ = _requirements(run)
            history = status.get("clarification_history", [])
            if history:
                latest = history[-1]
                if isinstance(latest, dict) and (
                    latest.get("requirements_revision") != requirements["Requirements revision"]
                    or latest.get("requirements_sha256") != artifact_digest
                ):
                    raise ValueError("planning requirements do not match the answered clarification binding")
        if to_state == "EXECUTING":
            if artifact_relative != "plan.md":
                raise ValueError("EXECUTING requires plan.md as its transition artifact")
            _plan(run)
        if to_state in {"VERIFIED", "BLOCKED"}:
            if artifact_relative != "final-verification.md":
                raise ValueError(f"{to_state} requires final-verification.md")
            final_errors = _final_errors(run, to_state)
            if final_errors:
                raise ValueError("; ".join(final_errors))
        gate_errors = _gate_errors(run, current, to_state)
        if gate_errors:
            raise ValueError("; ".join(gate_errors))
        transition: dict[str, object] = {
            "at": _next_timestamp(status),
            "from": current,
            "reason": reason_text,
            "to": to_state,
        }
        if artifact_relative is not None:
            transition["artifact"] = artifact_relative
            transition["artifact_sha256"] = artifact_digest
        next_status = {
            **status,
            "history": [*status.get("history", []), transition],
            "state": to_state,
        }
        _write_status(run, next_status, expected_revision)
        return next_status


def record_clarification(
    run_dir: Path,
    packet: str,
    origin_stage: str,
    interrogator_context_id: str | None,
    fresh_context_recovery: str,
) -> dict[str, object]:
    """Atomically bind one exact machine-readable pending clarification."""
    with _run_lock(run_dir) as run:
        status = _read_status_unlocked(run)
        errors = _validate_unlocked(run)
        if errors:
            raise ValueError("run is inconsistent: " + "; ".join(errors))
        expected_revision = status.get("revision")
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            raise ValueError("status has invalid revision")
        if status.get("pending_clarification") is not None:
            raise ValueError("a clarification is already pending")
        if origin_stage not in {"INTERROGATING", "PLANNING"}:
            raise ValueError("origin stage must be INTERROGATING or PLANNING")
        if status.get("state") != origin_stage:
            raise ValueError(f"clarification origin {origin_stage} does not match current state {status.get('state')}")
        if interrogator_context_id is not None:
            _nonempty(interrogator_context_id, "interrogator context id")
        recovery = _nonempty(fresh_context_recovery, "fresh-context recovery strategy")
        packet_data, packet_relative, packet_path = _packet(run, packet)
        identifier = packet_data["clarification_id"]
        recorded_at = _next_timestamp(status)
        packet_digest = _sha256(packet_path)
        history = list(status.get("history", []))
        clarify_index: int | None = None
        next_state = origin_stage
        if origin_stage == "PLANNING":
            clarify_index = len(history)
            history.append(
                {
                    "artifact": packet_relative,
                    "artifact_sha256": packet_digest,
                    "at": recorded_at,
                    "from": "PLANNING",
                    "reason": "Planning returned a persisted clarification packet.",
                    "to": "CLARIFYING",
                }
            )
            next_state = "CLARIFYING"
        pending = {
            "schema_version": SCHEMA_VERSION,
            "clarify_transition_index": clarify_index,
            "clarification_id": identifier,
            "fresh_context_recovery": recovery,
            "interrogator_context_id": interrogator_context_id.strip() if interrogator_context_id else None,
            "origin_stage": origin_stage,
            "packet": packet_relative,
            "packet_sha256": packet_digest,
            "recorded_at": recorded_at,
        }
        next_status = {
            **status,
            "history": history,
            "pending_clarification": pending,
            "state": next_state,
        }
        clarification_errors = _clarification_errors(run, next_status)
        if clarification_errors:
            raise ValueError("invalid clarification: " + "; ".join(clarification_errors))
        _write_status(run, next_status, expected_revision)
        return next_status


def answer_clarification(
    run_dir: Path, answer_artifact: str, answer_provenance: str
) -> dict[str, object]:
    """Resolve a pending clarification only after binding the new requirements digest."""
    with _run_lock(run_dir) as run:
        status = _read_status_unlocked(run)
        errors = _validate_unlocked(run, allow_pending_requirements_update=True)
        if errors:
            raise ValueError("run is inconsistent: " + "; ".join(errors))
        expected_revision = status.get("revision")
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            raise ValueError("status has invalid revision")
        pending = status.get("pending_clarification")
        if not isinstance(pending, dict):
            raise ValueError("no clarification is pending")
        provenance = _nonempty(answer_provenance, "answer provenance")
        identifier = pending["clarification_id"]
        answer, answer_relative, answer_path = _answer(
            run, answer_artifact, identifier, provenance
        )
        requirements = answer["requirements"]
        resolved_at = _next_timestamp(status)
        answer_digest = _sha256(answer_path)
        history = list(status.get("history", []))
        answer_index: int | None = None
        if pending["origin_stage"] == "PLANNING":
            answer_index = len(history)
            history.append(
                {
                    "artifact": answer_relative,
                    "artifact_sha256": answer_digest,
                    "at": resolved_at,
                    "from": "CLARIFYING",
                    "reason": "Clarification answer and requirements revision were persisted.",
                    "to": "INTERROGATING",
                }
            )
        resolution = {
            **pending,
            "answer_artifact": answer_relative,
            "answer_provenance": provenance,
            "answer_sha256": answer_digest,
            "answer_transition_index": answer_index,
            "requirements_revision": requirements["revision"],
            "requirements_path": requirements["path"],
            "requirements_sha256": requirements["sha256"],
            "resolved_at": resolved_at,
        }
        next_status = {
            **status,
            "clarification_history": [*status.get("clarification_history", []), resolution],
            "history": history,
            "pending_clarification": None,
            "state": "INTERROGATING",
        }
        clarification_errors = _clarification_errors(run, next_status)
        if clarification_errors:
            raise ValueError("invalid clarification resolution: " + "; ".join(clarification_errors))
        _write_status(run, next_status, expected_revision)
        return next_status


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
    init.add_argument("--runtime", required=True, choices=("codex", "claude", "hermes"))
    init.add_argument("--models-json", required=True)
    transition = commands.add_parser("transition", help="record a gated lifecycle transition")
    transition.add_argument("--run-dir", required=True, type=Path)
    transition.add_argument("--to", required=True)
    transition.add_argument("--reason", required=True)
    transition.add_argument("--artifact")
    clarify = commands.add_parser("clarify", help="record a pending clarification")
    clarify.add_argument("--run-dir", required=True, type=Path)
    clarify.add_argument("--packet", required=True)
    clarify.add_argument("--origin-stage", required=True, choices=("INTERROGATING", "PLANNING"))
    clarify.add_argument("--interrogator-context-id")
    clarify.add_argument("--fresh-context-recovery", required=True)
    answer = commands.add_parser("answer-clarification", help="bind an answer and requirements revision")
    answer.add_argument("--run-dir", required=True, type=Path)
    answer.add_argument("--answer-artifact", required=True)
    answer.add_argument("--answer-provenance", required=True)
    task_create = commands.add_parser("task-create", help="create an executable task ledger")
    task_create.add_argument("--run-dir", required=True, type=Path)
    task_create.add_argument("--task-json", required=True)
    task_result = commands.add_parser("task-result", help="append immutable task result and evidence")
    task_result.add_argument("--run-dir", required=True, type=Path)
    task_result.add_argument("--task-id", required=True)
    task_result.add_argument("--result-version", required=True)
    task_result.add_argument("--result-path", required=True)
    task_result.add_argument("--evidence-version", required=True)
    task_result.add_argument("--evidence-path", required=True)
    task_result.add_argument("--worker-context-id", required=True)
    task_result.add_argument("--reason", required=True)
    critic = commands.add_parser("critic-verdict", help="record a bound critic verdict")
    critic.add_argument("--run-dir", required=True, type=Path)
    critic.add_argument("--task-id", required=True)
    critic.add_argument("--critic-record-id", required=True)
    critic.add_argument("--critic-path", required=True)
    critic.add_argument("--critic-context-id", required=True)
    critic.add_argument("--artifact-version", required=True)
    critic.add_argument("--evidence-version", required=True)
    critic.add_argument("--verdict", required=True, choices=("APPROVE", "REVISE", "BLOCKED"))
    integrate = commands.add_parser("task-integrate", help="integrate a current approved task")
    integrate.add_argument("--run-dir", required=True, type=Path)
    integrate.add_argument("--task-id", required=True)
    validate = commands.add_parser("validate", help="check a run for recovery consistency")
    validate.add_argument("--run-dir", required=True, type=Path)
    repair = commands.add_parser("repair", help="rebuild derived task pointers from ledgers")
    repair.add_argument("--run-dir", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the durable-state command-line interface."""
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "init":
            run = create_run(args.project_root, args.task, args.runtime, _parse_models(args.models_json))
            _print_json({"run_dir": str(run)})
            return 0
        if args.command == "transition":
            _print_json(transition_run(args.run_dir, args.to, args.reason, args.artifact))
        elif args.command == "clarify":
            _print_json(record_clarification(args.run_dir, args.packet, args.origin_stage, args.interrogator_context_id, args.fresh_context_recovery))
        elif args.command == "answer-clarification":
            _print_json(answer_clarification(args.run_dir, args.answer_artifact, args.answer_provenance))
        elif args.command == "task-create":
            task_spec = json.loads(args.task_json)
            if not isinstance(task_spec, dict):
                raise ValueError("--task-json must encode an object")
            _print_json(create_task(args.run_dir, task_spec))
        elif args.command == "task-result":
            _print_json(append_task_result(args.run_dir, args.task_id, args.result_version, args.result_path, args.evidence_version, args.evidence_path, args.worker_context_id, args.reason))
        elif args.command == "critic-verdict":
            _print_json(record_critic_verdict(args.run_dir, args.task_id, args.critic_record_id, args.critic_path, args.critic_context_id, args.artifact_version, args.evidence_version, args.verdict))
        elif args.command == "task-integrate":
            _print_json(integrate_task(args.run_dir, args.task_id))
        elif args.command == "validate":
            errors = validate_run(args.run_dir)
            _print_json({"errors": errors})
            return 3 if errors else 0
        else:
            errors = repair_run(args.run_dir)
            _print_json({"errors": errors})
            return 3 if errors else 0
        return 0
    except (OSError, TypeError, ValueError, TimeoutError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=os.sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
