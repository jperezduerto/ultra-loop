"""Black-box contracts for the portable Ultra Loop package validator."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
VALIDATOR = REPO / "tools" / "validate_package.py"


class PackageValidatorTests(unittest.TestCase):
    """Reject package defects before either installer can mutate a host home."""

    def make_source(self, root: Path) -> Path:
        source = root / "source"
        shutil.copytree(
            REPO / "skills",
            source / "skills",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "commands", source / "commands")
        return source

    def validate(self, source: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(VALIDATOR),
                "validate",
                "--skill-root",
                str(source / "skills" / "ultra-loop"),
                "--command-shim",
                str(source / "commands" / "ultra-loop.md"),
            ],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_valid_package_passes_without_creating_bytecode(self) -> None:
        """Validation that imports or compiles unsafely would mutate the package."""
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(Path(tmp))
            completed = self.validate(source)
            self.assertEqual(0, completed.returncode, completed.stderr)
            self.assertIn("Package is valid", completed.stdout)
            self.assertRegex(completed.stdout, r"sha256:[0-9a-f]{64}")
            self.assertFalse(list(source.rglob("__pycache__")))
            self.assertFalse(list(source.rglob("*.pyc")))

    def test_rejects_malformed_or_unapproved_frontmatter(self) -> None:
        """A permissive metadata parser would admit an undiscoverable or unsafe skill."""
        fixtures = {
            "missing delimiters": "name: ultra-loop\ndescription: broken\n",
            "wrong name": "---\nname: other\ndescription: broken\n---\n",
            "duplicate name": (
                "---\nname: ultra-loop\nname: ultra-loop\ndescription: broken\n---\n"
            ),
            "unknown key": (
                "---\nname: ultra-loop\ndescription: broken\ncommands: arbitrary\n---\n"
            ),
            "blank description": "---\nname: ultra-loop\ndescription: \n---\n",
            "missing description with allowed extra": (
                "---\nname: ultra-loop\nlicense: MIT\n---\n"
            ),
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for label, content in fixtures.items():
                with self.subTest(label=label):
                    source = self.make_source(root / label)
                    (source / "skills/ultra-loop/SKILL.md").write_text(
                        content, encoding="utf-8"
                    )
                    completed = self.validate(source)
                    self.assertNotEqual(0, completed.returncode)
                    self.assertIn("frontmatter", completed.stderr.casefold())
                    self.assertNotIn("traceback", completed.stderr.casefold())
                    self.assertNotIn("keyerror", completed.stderr.casefold())

    def test_rejects_missing_or_escaping_direct_markdown_reference(self) -> None:
        """A broken or package-escaping Markdown link would produce an incomplete install."""
        replacements = {
            "missing": "references/not-present.md",
            "escaping": "../../outside.md",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for label, target in replacements.items():
                with self.subTest(label=label):
                    source = self.make_source(root / label)
                    skill = source / "skills/ultra-loop/SKILL.md"
                    skill.write_text(
                        skill.read_text(encoding="utf-8").replace(
                            "references/protocol.md", target
                        ),
                        encoding="utf-8",
                    )
                    completed = self.validate(source)
                    self.assertNotEqual(0, completed.returncode)
                    self.assertIn("reference", completed.stderr.casefold())

    def test_rejects_invalid_python_and_missing_static_cli_shape(self) -> None:
        """Static validation must catch syntax and required CLI interface loss."""
        fixtures = {
            "syntax": "def broken(:\n",
            "interface": "def main():\n    return 0\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for label, content in fixtures.items():
                with self.subTest(label=label):
                    source = self.make_source(root / label)
                    (source / "skills/ultra-loop/scripts/model_policy.py").write_text(
                        content, encoding="utf-8"
                    )
                    completed = self.validate(source)
                    self.assertNotEqual(0, completed.returncode)
                    self.assertIn("python", completed.stderr.casefold())

    def test_validation_never_executes_candidate_python(self) -> None:
        """A marker-writing top-level statement must remain inert during validation."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.make_source(root)
            marker = root / "validator-executed.txt"
            helper = source / "skills/ultra-loop/scripts/model_policy.py"
            original = helper.read_text(encoding="utf-8")
            helper.write_text(
                original.replace(
                    'if __name__ == "__main__":',
                    f"__import__('pathlib').Path({str(marker)!r}).write_text('executed')\n\n"
                    'if __name__ == "__main__":',
                ),
                encoding="utf-8",
            )
            completed = self.validate(source)
            self.assertEqual(0, completed.returncode, completed.stderr)
            self.assertFalse(marker.exists())

    def test_manifest_changes_with_file_content_and_path(self) -> None:
        """A content/path manifest that ignores either change cannot bind a staged tree."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.make_source(root)
            first = self.validate(source)
            self.assertEqual(0, first.returncode, first.stderr)
            first_digest = re.search(r"sha256:[0-9a-f]{64}", first.stdout).group(0)
            reference = source / "skills/ultra-loop/references/roles.md"
            reference.write_text(reference.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            second = self.validate(source)
            self.assertEqual(0, second.returncode, second.stderr)
            second_digest = re.search(r"sha256:[0-9a-f]{64}", second.stdout).group(0)
            self.assertNotEqual(first_digest, second_digest)

            extra = source / "skills/ultra-loop/references/extra.md"
            extra.write_text("extra\n", encoding="utf-8")
            third = self.validate(source)
            self.assertEqual(0, third.returncode, third.stderr)
            third_digest = re.search(r"sha256:[0-9a-f]{64}", third.stdout).group(0)
            self.assertNotEqual(second_digest, third_digest)

            command = source / "commands/ultra-loop.md"
            command.write_text(command.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            fourth = self.validate(source)
            self.assertEqual(0, fourth.returncode, fourth.stderr)
            fourth_digest = re.search(r"sha256:[0-9a-f]{64}", fourth.stdout).group(0)
            self.assertNotEqual(third_digest, fourth_digest)

    def test_rejects_invalid_openai_metadata_and_command_shim(self) -> None:
        """Host discovery and explicit argument forwarding require semantic metadata."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.make_source(root / "metadata")
            metadata = source / "skills/ultra-loop/agents/openai.yaml"
            metadata.write_text(
                metadata.read_text(encoding="utf-8").replace("false", "true"),
                encoding="utf-8",
            )
            completed = self.validate(source)
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("implicit", completed.stderr.casefold())

            source = self.make_source(root / "command")
            (source / "commands/ultra-loop.md").write_text(
                "Load something else.\n", encoding="utf-8"
            )
            completed = self.validate(source)
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("command", completed.stderr.casefold())

    @unittest.skipIf(os.name == "nt", "POSIX symlink contract")
    def test_safe_path_rejects_symlink_components(self) -> None:
        """Resolving through a symlink would make a checked destination mutable by alias."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real"
            real.mkdir()
            alias = root / "alias"
            alias.symlink_to(real, target_is_directory=True)
            completed = subprocess.run(
                [
                    sys.executable,
                    str(VALIDATOR),
                    "safe-path",
                    str(alias / "future"),
                    "--allow-missing",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("symlink", completed.stderr.casefold())


if __name__ == "__main__":
    unittest.main()
