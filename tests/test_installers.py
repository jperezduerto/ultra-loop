"""Black-box contract tests for the isolated Claude/Codex installers."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")


def available_bash() -> str | None:
    """Return a usable POSIX Bash, not an unavailable Windows WSL shim."""
    if os.name == "nt":
        return None
    candidate = shutil.which("bash")
    if candidate is None:
        return None
    try:
        subprocess.run([candidate, "-lc", "exit 0"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return candidate


BASH = available_bash()


class InstallerContractTests(unittest.TestCase):
    """Exercise both installers only against temporary host homes."""

    def run_powershell(self, root: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        if POWERSHELL is None:
            self.skipTest("PowerShell is unavailable")
        return subprocess.run(
            [
                POWERSHELL,
                "-NoProfile",
                "-File",
                str(REPO / "install.ps1"),
                "-SourceRoot",
                str(REPO),
                "-ClaudeConfigDir",
                str(root / "claude"),
                "-CodexHome",
                str(root / "codex"),
                *extra,
            ],
            text=True,
            capture_output=True,
            check=True,
        )

    def run_powershell_without_source_root(
        self, root: Path, *extra: str
    ) -> subprocess.CompletedProcess[str]:
        if POWERSHELL is None:
            self.skipTest("PowerShell is unavailable")
        return subprocess.run(
            [
                POWERSHELL,
                "-NoProfile",
                "-File",
                str(REPO / "install.ps1"),
                "-ClaudeConfigDir",
                str(root / "claude"),
                "-CodexHome",
                str(root / "codex"),
                *extra,
            ],
            text=True,
            capture_output=True,
            check=True,
        )

    def run_bash(self, root: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        if BASH is None:
            self.skipTest("Bash is unavailable")
        return subprocess.run(
            [
                BASH,
                str(REPO / "install.sh"),
                "--source-root",
                str(REPO),
                "--claude-dir",
                str(root / "claude"),
                "--codex-dir",
                str(root / "codex"),
                *extra,
            ],
            text=True,
            capture_output=True,
            check=True,
        )

    def assert_installed(self, root: Path) -> None:
        self.assertTrue((root / "claude" / "skills" / "ultra-loop" / "SKILL.md").is_file())
        self.assertTrue((root / "claude" / "commands" / "ultra-loop.md").is_file())
        self.assertTrue((root / "codex" / "skills" / "ultra-loop" / "SKILL.md").is_file())

    def assert_backup_preserves_sentinel(self, root: Path) -> None:
        sentinel = root / "claude" / "skills" / "ultra-loop" / "sentinel.txt"
        sentinel.write_text("preserve me", encoding="utf-8")
        self.run_powershell(root)
        backups = list((root / "claude" / "skills").glob("ultra-loop.backup-*"))
        self.assertEqual(1, len(backups))
        self.assertEqual("preserve me", (backups[0] / "sentinel.txt").read_text(encoding="utf-8"))

    def test_powershell_installs_both_hosts_and_command(self) -> None:
        """Missing copy/move logic leaves either host's required artifact absent."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root)
            self.assert_installed(root)

    def test_powershell_dry_run_makes_no_changes(self) -> None:
        """A mistaken mutation in preview mode creates a temporary host directory."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root, "-DryRun")
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_powershell_defaults_source_root_to_installer_directory(self) -> None:
        """Requiring an explicit source root breaks the documented direct invocation."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell_without_source_root(root)
            self.assert_installed(root)

    def test_powershell_dry_run_reports_planned_backups(self) -> None:
        """Preview output must disclose every existing exact target that would be moved."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for destination in (
                root / "claude" / "skills" / "ultra-loop",
                root / "codex" / "skills" / "ultra-loop",
            ):
                destination.mkdir(parents=True)
            command = root / "claude" / "commands" / "ultra-loop.md"
            command.parent.mkdir(parents=True)
            command.write_text("old command", encoding="utf-8")
            completed = self.run_powershell(root, "-DryRun")
            self.assertEqual(3, completed.stdout.count(".backup-"))
            self.assertEqual("old command", command.read_text(encoding="utf-8"))

    def test_powershell_second_install_creates_exact_skill_backup(self) -> None:
        """Replacing a skill in place loses an existing user file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root)
            self.assert_backup_preserves_sentinel(root)

    def test_powershell_second_install_creates_codex_skill_backup(self) -> None:
        """Replacing the Codex skill in place loses an existing user file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root)
            sentinel = root / "codex" / "skills" / "ultra-loop" / "sentinel.txt"
            sentinel.write_text("preserve codex", encoding="utf-8")
            self.run_powershell(root)
            backups = list((root / "codex" / "skills").glob("ultra-loop.backup-*"))
            self.assertEqual("preserve codex", (backups[0] / "sentinel.txt").read_text(encoding="utf-8"))

    def test_powershell_second_install_creates_command_backup(self) -> None:
        """Replacing a command shim in place loses the user's prior command file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root)
            command = root / "claude" / "commands" / "ultra-loop.md"
            command.write_text("preserve command", encoding="utf-8")
            self.run_powershell(root)
            backups = list((root / "claude" / "commands").glob("ultra-loop.md.backup-*"))
            self.assertEqual(1, len(backups))
            self.assertEqual("preserve command", backups[0].read_text(encoding="utf-8"))

    def test_powershell_backs_up_command_directory_before_atomic_promotion(self) -> None:
        """Copying onto a command directory can falsely report a successful replacement."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            command = root / "claude" / "commands" / "ultra-loop.md"
            command.mkdir(parents=True)
            (command / "sentinel.txt").write_text("preserve directory", encoding="utf-8")
            self.run_powershell(root)
            self.assertTrue(command.is_file())
            backups = list((root / "claude" / "commands").glob("ultra-loop.md.backup-*"))
            self.assertEqual("preserve directory", (backups[0] / "sentinel.txt").read_text(encoding="utf-8"))

    def test_powershell_resolves_relative_destination_overrides(self) -> None:
        """Relative destinations must resolve from the caller's FileSystem location."""
        if POWERSHELL is None:
            self.skipTest("PowerShell is unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(
                [
                    POWERSHELL,
                    "-NoProfile",
                    "-File",
                    str(REPO / "install.ps1"),
                    "-SourceRoot",
                    str(REPO),
                    "-ClaudeConfigDir",
                    ".\\nested\\..\\claude",
                    "-CodexHome",
                    ".\\codex",
                ],
                cwd=root,
                text=True,
                capture_output=True,
                check=True,
            )
            self.assert_installed(root)

    def test_powershell_preserves_neighboring_skill(self) -> None:
        """A broad cleanup of the skills directory would delete an unrelated skill."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            neighbor = root / "claude" / "skills" / "unrelated" / "keep.txt"
            neighbor.parent.mkdir(parents=True)
            neighbor.write_text("keep", encoding="utf-8")
            self.run_powershell(root)
            self.assertEqual("keep", neighbor.read_text(encoding="utf-8"))

    def test_powershell_whatif_makes_no_changes(self) -> None:
        """WhatIf must not create host roots while it describes the install action."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root, "-WhatIf")
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_powershell_rolls_back_failed_promotion_and_cleans_stages(self) -> None:
        """A promotion failure after backups must restore all old targets and leave no stages."""
        if POWERSHELL is None:
            self.skipTest("PowerShell is unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root)
            claude_skill = root / "claude" / "skills" / "ultra-loop" / "sentinel.txt"
            codex_skill = root / "codex" / "skills" / "ultra-loop" / "sentinel.txt"
            command = root / "claude" / "commands" / "ultra-loop.md"
            claude_skill.write_text("old claude", encoding="utf-8")
            codex_skill.write_text("old codex", encoding="utf-8")
            command.write_text("old command", encoding="utf-8")
            runner = root / "inject-failure.ps1"
            runner.write_text(
                """$script:moveCount = 0
function Move-Item {{
    param([string]$LiteralPath, [string]$Destination)
    $script:moveCount++
    if ($script:moveCount -eq 6) {{ throw 'injected promotion failure' }}
    Microsoft.PowerShell.Management\\Move-Item -LiteralPath $LiteralPath -Destination $Destination
}}
& '{installer}' -SourceRoot '{source}' -ClaudeConfigDir '{claude}' -CodexHome '{codex}'
exit $LASTEXITCODE
""".format(
                    installer=str(REPO / "install.ps1"),
                    source=str(REPO),
                    claude=str(root / "claude"),
                    codex=str(root / "codex"),
                ),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [POWERSHELL, "-NoProfile", "-File", str(runner)],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertEqual("old claude", claude_skill.read_text(encoding="utf-8"))
            self.assertEqual("old codex", codex_skill.read_text(encoding="utf-8"))
            self.assertEqual("old command", command.read_text(encoding="utf-8"))
            self.assertFalse(list(root.rglob(".ultra-loop.stage-*")))
            self.assertFalse(list(root.rglob(".ultra-loop.command.stage-*")))

    def test_powershell_rejects_incomplete_source(self) -> None:
        """A source missing the required skill files must not produce an installation."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            if POWERSHELL is None:
                self.skipTest("PowerShell is unavailable")
            completed = subprocess.run(
                [
                    POWERSHELL,
                    "-NoProfile",
                    "-File",
                    str(REPO / "install.ps1"),
                    "-SourceRoot",
                    str(source),
                    "-ClaudeConfigDir",
                    str(root / "claude"),
                    "-CodexHome",
                    str(root / "codex"),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("SKILL.md", completed.stderr + completed.stdout)
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_bash_installs_both_hosts_and_command(self) -> None:
        """Missing Unix copy/move logic leaves either host's required artifact absent."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root)
            self.assert_installed(root)

    def test_bash_dry_run_makes_no_changes(self) -> None:
        """A mistaken Unix preview mutation creates a temporary host directory."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root, "--dry-run")
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_bash_second_install_creates_exact_skill_backup(self) -> None:
        """Replacing a Unix skill in place loses an existing user file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root)
            sentinel = root / "claude" / "skills" / "ultra-loop" / "sentinel.txt"
            sentinel.write_text("preserve me", encoding="utf-8")
            self.run_bash(root)
            backups = list((root / "claude" / "skills").glob("ultra-loop.backup-*"))
            self.assertEqual(1, len(backups))
            self.assertEqual("preserve me", (backups[0] / "sentinel.txt").read_text(encoding="utf-8"))

    def test_bash_second_install_creates_command_backup(self) -> None:
        """Replacing a Bash command shim in place loses the user's prior command file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root)
            command = root / "claude" / "commands" / "ultra-loop.md"
            command.write_text("preserve command", encoding="utf-8")
            self.run_bash(root)
            backups = list((root / "claude" / "commands").glob("ultra-loop.md.backup-*"))
            self.assertEqual("preserve command", backups[0].read_text(encoding="utf-8"))

    def test_bash_backs_up_command_directory_before_atomic_promotion(self) -> None:
        """Copying onto a Bash command directory can falsely report success."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            command = root / "claude" / "commands" / "ultra-loop.md"
            command.mkdir(parents=True)
            (command / "sentinel.txt").write_text("preserve directory", encoding="utf-8")
            self.run_bash(root)
            self.assertTrue(command.is_file())
            backups = list((root / "claude" / "commands").glob("ultra-loop.md.backup-*"))
            self.assertEqual("preserve directory", (backups[0] / "sentinel.txt").read_text(encoding="utf-8"))

    def test_bash_rejects_incomplete_source(self) -> None:
        """A missing Bash source artifact must fail before creating either host root."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            completed = subprocess.run(
                [BASH, str(REPO / "install.sh"), "--source-root", str(source),
                 "--claude-dir", str(root / "claude"), "--codex-dir", str(root / "codex")],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("SKILL.md", completed.stderr)
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_bash_preserves_neighboring_skill(self) -> None:
        """A broad Bash cleanup of the skills parent would delete unrelated content."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            neighbor = root / "claude" / "skills" / "unrelated" / "keep.txt"
            neighbor.parent.mkdir(parents=True)
            neighbor.write_text("keep", encoding="utf-8")
            self.run_bash(root)
            self.assertEqual("keep", neighbor.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
