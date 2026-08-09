#!/usr/bin/env python3
"""Portable semantic and filesystem identity checks for Ultra Loop installers."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from urllib.parse import unquote


ALLOWED_FRONTMATTER = {"name", "description", "license", "allowed-tools", "metadata"}
REQUIRED_FILES = {
    "SKILL.md",
    "agents/openai.yaml",
    "references/claude.md",
    "references/codex.md",
    "references/hermes.md",
    "references/model-routing.md",
    "references/protocol.md",
    "references/roles.md",
    "references/schemas.md",
    "scripts/model_policy.py",
    "scripts/run_state.py",
}
REQUIRED_SKILL_REFERENCES = {
    "references/claude.md",
    "references/codex.md",
    "references/hermes.md",
    "references/model-routing.md",
    "references/protocol.md",
    "references/roles.md",
    "references/schemas.md",
    "scripts/model_policy.py",
    "scripts/run_state.py",
}
MARKDOWN_LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
REPARSE_POINT = 0x400


class ValidationError(ValueError):
    """A package or filesystem path violates the installer contract."""


def _is_reparse(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & REPARSE_POINT
    )


def safe_path(
    raw_path: str, *, allow_missing: bool, directory: bool, recursive: bool
) -> Path:
    """Return a lexical absolute path after rejecting symlink/reparse traversal."""
    if not raw_path or not raw_path.strip():
        raise ValidationError("Path must not be empty")
    path = Path(os.path.abspath(os.path.normpath(raw_path)))
    anchor = Path(path.anchor)
    current = anchor
    parts = path.parts[1:] if path.anchor else path.parts
    for part in parts:
        current /= part
        if not os.path.lexists(current):
            break
        if _is_reparse(current):
            raise ValidationError(f"Path contains a symlink or reparse point: {current}")

    exists = os.path.lexists(path)
    if not exists and not allow_missing:
        raise ValidationError(f"Path does not exist: {path}")
    if exists and directory and not path.is_dir():
        raise ValidationError(f"Path must be a directory: {path}")
    if recursive and exists:
        if not path.is_dir():
            raise ValidationError(f"Recursive safety check requires a directory: {path}")
        for walk_root, directories, files in os.walk(path, followlinks=False):
            root = Path(walk_root)
            for name in directories + files:
                child = root / name
                if _is_reparse(child):
                    raise ValidationError(
                        f"Source contains a symlink or reparse point: {child}"
                    )
    return path


def path_identity(raw_path: str) -> str:
    """Return an identity stable across a same-volume rename."""
    path = safe_path(
        raw_path, allow_missing=False, directory=False, recursive=False
    )
    info = path.lstat()
    return f"{info.st_dev}:{info.st_ino}:{stat.S_IFMT(info.st_mode)}"


def _scalar(value: str, context: str) -> object:
    value = value.strip()
    if not value:
        raise ValidationError(f"{context} must not be blank")
    if value[0] in "\"'":
        try:
            parsed = ast.literal_eval(value)
        except (SyntaxError, ValueError) as error:
            raise ValidationError(f"{context} has invalid quoting") from error
        if not isinstance(parsed, str):
            raise ValidationError(f"{context} must be a string")
        return parsed
    lowered = value.casefold()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if value.startswith(("[", "{", "&", "*", "!", "|", ">")):
        raise ValidationError(f"{context} uses unsupported YAML syntax")
    return value


def parse_frontmatter(skill_md: Path) -> dict[str, object]:
    text = skill_md.read_text(encoding="utf-8").replace("\r\n", "\n")
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise ValidationError("Invalid frontmatter: opening delimiter is missing")
    try:
        end = lines.index("---", 1)
    except ValueError as error:
        raise ValidationError("Invalid frontmatter: closing delimiter is missing") from error
    if end == 1:
        raise ValidationError("Invalid frontmatter: mapping must not be empty")

    result: dict[str, object] = {}
    index = 1
    while index < end:
        line = lines[index]
        if not line or line.startswith((" ", "\t", "#")) or ":" not in line:
            raise ValidationError(f"Invalid frontmatter line: {line!r}")
        key, raw_value = line.split(":", 1)
        if not KEY.fullmatch(key) or key not in ALLOWED_FRONTMATTER:
            raise ValidationError(f"Invalid frontmatter key: {key!r}")
        if key in result:
            raise ValidationError(f"Invalid frontmatter duplicate key: {key}")
        if key == "metadata" and not raw_value.strip():
            metadata: dict[str, object] = {}
            index += 1
            while index < end and lines[index].startswith("  "):
                child = lines[index][2:]
                if not child or child.startswith((" ", "\t", "#")) or ":" not in child:
                    raise ValidationError(f"Invalid frontmatter metadata line: {lines[index]!r}")
                child_key, child_value = child.split(":", 1)
                if not KEY.fullmatch(child_key) or child_key in metadata:
                    raise ValidationError(
                        f"Invalid frontmatter metadata key: {child_key!r}"
                    )
                metadata[child_key] = _scalar(
                    child_value, f"frontmatter metadata {child_key}"
                )
                index += 1
            if not metadata:
                raise ValidationError("Invalid frontmatter metadata must not be empty")
            result[key] = metadata
            continue
        result[key] = _scalar(raw_value, f"frontmatter {key}")
        index += 1

    if not {"name", "description"} <= set(result):
        missing = sorted({"name", "description"} - set(result))
        raise ValidationError(f"Invalid frontmatter missing: {', '.join(missing)}")
    name = result["name"]
    description = result["description"]
    if not isinstance(name, str) or not NAME.fullmatch(name) or len(name) > 64:
        raise ValidationError("Invalid frontmatter name")
    if name != "ultra-loop":
        raise ValidationError("Invalid frontmatter name must be ultra-loop")
    if not isinstance(description, str) or not description.strip():
        raise ValidationError("Invalid frontmatter description must not be blank")
    if len(description) > 1024 or "<" in description or ">" in description:
        raise ValidationError("Invalid frontmatter description")
    return result


def _markdown_targets(markdown: Path) -> list[str]:
    text = markdown.read_text(encoding="utf-8")
    targets: list[str] = []
    for match in MARKDOWN_LINK.finditer(text):
        value = match.group(1).strip()
        if value.startswith("<") and ">" in value:
            value = value[1 : value.index(">")]
        else:
            value = value.split(maxsplit=1)[0]
        if not value or value.startswith(("#", "http://", "https://", "mailto:")):
            continue
        targets.append(unquote(value.split("#", 1)[0].split("?", 1)[0]))
    return targets


def validate_markdown_references(skill_root: Path) -> None:
    required_seen: set[str] = set()
    root_text = skill_root / "SKILL.md"
    for markdown in sorted(skill_root.rglob("*.md")):
        for target in _markdown_targets(markdown):
            candidate = Path(target)
            if candidate.is_absolute() or re.match(r"^[A-Za-z]:", target):
                raise ValidationError(
                    f"Direct Markdown reference must be package-relative: {target}"
                )
            resolved = Path(os.path.abspath(markdown.parent / candidate))
            try:
                relative = resolved.relative_to(skill_root)
            except ValueError as error:
                raise ValidationError(
                    f"Direct Markdown reference escapes the package: {target}"
                ) from error
            if not resolved.is_file():
                raise ValidationError(
                    f"Direct Markdown reference is missing: {markdown.name} -> {target}"
                )
            if markdown == root_text:
                required_seen.add(relative.as_posix())
    missing = sorted(REQUIRED_SKILL_REFERENCES - required_seen)
    if missing:
        raise ValidationError(
            f"SKILL.md is missing required direct reference(s): {', '.join(missing)}"
        )


def parse_openai_yaml(path: Path) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    current: str | None = None
    for line in path.read_text(encoding="utf-8").replace("\r\n", "\n").splitlines():
        if not line or line.startswith("#"):
            continue
        if "\t" in line or ":" not in line:
            raise ValidationError(f"OpenAI YAML has invalid syntax: {line!r}")
        if not line.startswith(" "):
            key, value = line.split(":", 1)
            if value.strip() or not KEY.fullmatch(key) or key in result:
                raise ValidationError(f"OpenAI YAML has invalid top-level key: {line!r}")
            result[key] = {}
            current = key
            continue
        if not line.startswith("  ") or line.startswith("   ") or current is None:
            raise ValidationError(f"OpenAI YAML has invalid indentation: {line!r}")
        key, value = line[2:].split(":", 1)
        if not KEY.fullmatch(key) or key in result[current]:
            raise ValidationError(f"OpenAI YAML has invalid or duplicate key: {key!r}")
        result[current][key] = _scalar(value, f"OpenAI YAML {current}.{key}")
    return result


def validate_openai_yaml(path: Path) -> None:
    data = parse_openai_yaml(path)
    if set(data) != {"interface", "policy"}:
        raise ValidationError("OpenAI YAML must contain only interface and policy")
    interface = data["interface"]
    policy = data["policy"]
    if set(interface) != {"display_name", "short_description", "default_prompt"}:
        raise ValidationError("OpenAI YAML interface shape is invalid")
    if set(policy) != {"allow_implicit_invocation"}:
        raise ValidationError("OpenAI YAML policy shape is invalid")
    if interface["display_name"] != "Ultra Loop":
        raise ValidationError("OpenAI YAML display name must be Ultra Loop")
    if not isinstance(interface["short_description"], str) or not interface[
        "short_description"
    ].strip():
        raise ValidationError("OpenAI YAML short description must not be blank")
    prompt = interface["default_prompt"]
    if not isinstance(prompt, str) or "$ultra-loop" not in prompt:
        raise ValidationError("OpenAI YAML default prompt must invoke $ultra-loop")
    if policy["allow_implicit_invocation"] is not False:
        raise ValidationError("OpenAI YAML must disable implicit invocation")


def validate_command_shim(path: Path) -> None:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if "`~/.claude/skills/ultra-loop/SKILL.md`" not in text:
        raise ValidationError("Claude command shim must load the installed SKILL.md")
    if "explicitly invoked Ultra Loop run" not in text:
        raise ValidationError("Claude command shim must require explicit invocation")
    if text.splitlines().count("$ARGUMENTS") != 1:
        raise ValidationError("Claude command shim must forward $ARGUMENTS exactly once")


def _has_main_guard(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
            continue
        comparison = node.test
        if (
            isinstance(comparison.left, ast.Name)
            and comparison.left.id == "__name__"
            and len(comparison.ops) == 1
            and isinstance(comparison.ops[0], ast.Eq)
            and len(comparison.comparators) == 1
            and isinstance(comparison.comparators[0], ast.Constant)
            and comparison.comparators[0].value == "__main__"
        ):
            return True
    return False


def _static_cli_commands(tree: ast.AST) -> set[str]:
    commands: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "add_parser" or not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            commands.add(first.value)
    return commands


def validate_python(skill_root: Path) -> None:
    scripts = sorted((skill_root / "scripts").rglob("*.py"))
    if not scripts:
        raise ValidationError("Python helper scripts are missing")
    trees: dict[str, ast.AST] = {}
    for script in scripts:
        source = script.read_text(encoding="utf-8")
        try:
            trees[script.relative_to(skill_root).as_posix()] = compile(
                source, str(script), "exec", ast.PyCF_ONLY_AST
            )
        except (SyntaxError, ValueError) as error:
            raise ValidationError(f"Python helper does not compile: {script}: {error}") from error

    required_commands = {
        "scripts/model_policy.py": {"select"},
        "scripts/run_state.py": {
            "init",
            "transition",
            "clarify",
            "answer-clarification",
            "task-create",
            "task-result",
            "critic-verdict",
            "task-integrate",
            "validate",
            "repair",
        },
    }
    for relative, expected_commands in required_commands.items():
        tree = trees[relative]
        functions = {
            node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        has_argument_parser = any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "ArgumentParser"
            for node in ast.walk(tree)
        )
        commands = _static_cli_commands(tree)
        missing_commands = sorted(expected_commands - commands)
        if (
            "_build_parser" not in functions
            or "main" not in functions
            or not has_argument_parser
            or not _has_main_guard(tree)
            or missing_commands
        ):
            detail = f"; missing commands: {', '.join(missing_commands)}" if missing_commands else ""
            raise ValidationError(f"Python helper CLI shape is invalid: {relative}{detail}")


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def package_digest(skill_root: Path, command_shim: Path) -> str:
    """Hash a canonical manifest of every package path, type, size, and file byte digest."""
    records: list[dict[str, object]] = []
    for path in sorted(skill_root.rglob("*"), key=lambda item: item.relative_to(skill_root).as_posix()):
        relative = path.relative_to(skill_root).as_posix()
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            records.append({"path": relative, "type": "directory"})
        elif stat.S_ISREG(info.st_mode):
            records.append(
                {
                    "path": relative,
                    "type": "file",
                    "size": info.st_size,
                    "sha256": _file_sha256(path),
                }
            )
        else:
            raise ValidationError(f"Package contains an unsupported object type: {path}")
    command_info = command_shim.lstat()
    if not stat.S_ISREG(command_info.st_mode):
        raise ValidationError(f"Command shim is not a regular file: {command_shim}")
    records.append(
        {
            "path": "@command-shim/ultra-loop.md",
            "type": "file",
            "size": command_info.st_size,
            "sha256": _file_sha256(command_shim),
        }
    )
    manifest = json.dumps(records, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return "sha256:" + hashlib.sha256(manifest.encode("utf-8")).hexdigest()


def validate_package(skill_root_raw: str, command_shim_raw: str) -> str:
    lexical_skill_root = Path(os.path.abspath(os.path.normpath(skill_root_raw)))
    if not lexical_skill_root.is_dir():
        raise ValidationError(
            f"Required skill file is missing: {lexical_skill_root / 'SKILL.md'}"
        )
    skill_root = safe_path(
        skill_root_raw, allow_missing=False, directory=True, recursive=True
    )
    command_shim = safe_path(
        command_shim_raw, allow_missing=False, directory=False, recursive=False
    )
    if not command_shim.is_file():
        raise ValidationError(f"Required command shim is missing: {command_shim}")
    for relative in sorted(REQUIRED_FILES):
        candidate = skill_root / relative
        if not candidate.is_file():
            raise ValidationError(f"Required skill file is missing: {candidate}")
    parse_frontmatter(skill_root / "SKILL.md")
    validate_markdown_references(skill_root)
    validate_openai_yaml(skill_root / "agents/openai.yaml")
    validate_command_shim(command_shim)
    validate_python(skill_root)
    return package_digest(skill_root, command_shim)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate = subparsers.add_parser("validate", help="validate an Ultra Loop package")
    validate.add_argument("--skill-root", required=True)
    validate.add_argument("--command-shim", required=True)
    identity = subparsers.add_parser("identity", help="print a filesystem object identity")
    identity.add_argument("path")
    path = subparsers.add_parser("safe-path", help="validate path aliases and print its absolute form")
    path.add_argument("path")
    path.add_argument("--allow-missing", action="store_true")
    path.add_argument("--directory", action="store_true")
    path.add_argument("--recursive", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        if arguments.command == "validate":
            digest = validate_package(arguments.skill_root, arguments.command_shim)
            print(f"Package is valid: {digest}")
        elif arguments.command == "identity":
            print(path_identity(arguments.path))
        else:
            print(
                safe_path(
                    arguments.path,
                    allow_missing=arguments.allow_missing,
                    directory=arguments.directory,
                    recursive=arguments.recursive,
                )
            )
    except (OSError, UnicodeError, ValidationError) as error:
        print(f"Validation error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
