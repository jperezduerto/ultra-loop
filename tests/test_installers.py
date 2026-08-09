"""Black-box contract tests for the isolated Claude/Codex installers."""

from __future__ import annotations

import os
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]


def available_powershells() -> tuple[str, ...]:
    """Return each distinct installed PowerShell engine for installer contracts."""
    if os.name != "nt":
        return ()
    engines: list[str] = []
    for name in ("pwsh", "powershell.exe", "powershell"):
        candidate = shutil.which(name)
        if candidate and candidate.casefold() not in {item.casefold() for item in engines}:
            engines.append(candidate)
    return tuple(engines)


POWERSHELLS = available_powershells()
POWERSHELL = POWERSHELLS[0] if POWERSHELLS else None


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

    powershell_engine: str | None = None

    @property
    def active_powershell(self) -> str:
        engine = self.powershell_engine or POWERSHELL
        if engine is None:
            self.skipTest("PowerShell is unavailable")
        return engine

    def run_powershell(self, root: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        return self.run_powershell_engine(self.active_powershell, root, *extra)

    def run_powershell_engine(
        self, engine: str, root: Path, *extra: str, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                engine,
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
            cwd=cwd,
        )

    def run_powershell_without_source_root(
        self, root: Path, *extra: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                self.active_powershell,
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

    def copy_source(self, root: Path) -> Path:
        source = root / "source"
        shutil.copytree(
            REPO / "skills",
            source / "skills",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "commands", source / "commands")
        return source

    def run_powershell_source(
        self, source: Path, root: Path, *extra: str, check: bool = False
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                self.active_powershell,
                "-NoProfile",
                "-File",
                str(REPO / "install.ps1"),
                "-SourceRoot",
                str(source),
                "-ClaudeConfigDir",
                str(root / "claude"),
                "-CodexHome",
                str(root / "codex"),
                *extra,
            ],
            text=True,
            capture_output=True,
            check=check,
        )

    def run_bash_source(
        self, source: Path, root: Path, *extra: str, check: bool = False,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if BASH is None:
            self.skipTest("Bash is unavailable")
        return subprocess.run(
            [
                BASH,
                str(REPO / "install.sh"),
                "--source-root",
                str(source),
                "--claude-dir",
                str(root / "claude"),
                "--codex-dir",
                str(root / "codex"),
                *extra,
            ],
            text=True,
            capture_output=True,
            check=check,
            env=env,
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

    def test_every_available_powershell_engine_installs_and_backs_up(self) -> None:
        """An engine-specific path API must not block an otherwise valid isolated install."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / Path(self.active_powershell).stem
            self.run_powershell(root)
            command = root / "claude" / "commands" / "ultra-loop.md"
            command.write_text("old command", encoding="utf-8")
            self.run_powershell(root)
            self.assert_installed(root)
            self.assertEqual(1, len(list(command.parent.glob("ultra-loop.md.backup-*"))))

    def test_powershell_relative_destination_uses_in_process_location(self) -> None:
        """A script invoked from a changed PowerShell location must ignore process cwd."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            other = root / "other"
            other.mkdir()
            command = (
                f"Set-Location -LiteralPath '{root}'; & '{REPO / 'install.ps1'}' "
                f"-SourceRoot '{REPO}' -ClaudeConfigDir '.\\claude' -CodexHome '.\\codex'"
            )
            subprocess.run(
                [self.active_powershell, "-NoProfile", "-Command", command],
                cwd=other, text=True, capture_output=True, check=True,
            )
            self.assertTrue((root / "claude" / "skills" / "ultra-loop" / "SKILL.md").is_file())
            self.assertFalse((other / "claude").exists())

    def test_powershell_copy_failure_cleans_registered_stage(self) -> None:
        """A copy error after stage creation must not leave a partial stage behind."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runner = root / "inject-copy-failure.ps1"
            runner.write_text(
                """function Copy-Item {{ throw 'injected copy failure' }}
& '{installer}' -SourceRoot '{source}' -ClaudeConfigDir '{claude}' -CodexHome '{codex}'
exit $LASTEXITCODE
""".format(
                    installer=str(REPO / "install.ps1"), source=str(REPO),
                    claude=str(root / "claude"), codex=str(root / "codex"),
                ),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [self.active_powershell, "-NoProfile", "-File", str(runner)], text=True,
                capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertFalse(list(root.rglob(".ultra-loop.stage-*")))
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_powershell_dry_run_makes_no_changes(self) -> None:
        """A mistaken mutation in preview mode creates a temporary host directory."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root, "-DryRun")
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_powershell_output_prints_exact_invocations_in_normal_and_dry_run(self) -> None:
        """Generic Codex guidance hides the host's required native invocation syntax."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for extra in ((), ("-DryRun",)):
                with self.subTest(extra=extra):
                    completed = self.run_powershell(root, *extra)
                    self.assertIn("Invoke with Claude: /ultra-loop", completed.stdout)
                    self.assertIn("Invoke with Codex: $ultra-loop <task>", completed.stdout)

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
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(
                [
                    self.active_powershell,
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

    def test_powershell_rejects_ambiguous_root_and_drive_relative_destinations(self) -> None:
        """Root-relative and drive-relative paths have no unambiguous host-root contract."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drive_relative = f"{root.drive}relative-ultra-loop"
            for destination in ("\\ultra-loop-review", drive_relative):
                with self.subTest(destination=destination):
                    completed = subprocess.run(
                        [
                            self.active_powershell, "-NoProfile", "-File", str(REPO / "install.ps1"),
                            "-SourceRoot", str(REPO), "-ClaudeConfigDir", destination,
                            "-CodexHome", str(root / "codex"), "-DryRun",
                        ],
                        text=True, capture_output=True, check=False,
                    )
                    self.assertNotEqual(0, completed.returncode)
                    self.assertIn("ambiguous", completed.stderr + completed.stdout)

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
                [self.active_powershell, "-NoProfile", "-File", str(runner)],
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
            completed = subprocess.run(
                [
                    self.active_powershell,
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

    def test_powershell_rejects_semantically_invalid_source_without_mutation(self) -> None:
        """A malformed source must fail before host parents or backups are created."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.copy_source(root)
            (source / "skills/ultra-loop/SKILL.md").write_text(
                "not frontmatter\n", encoding="utf-8"
            )
            completed = self.run_powershell_source(source, root)
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("frontmatter", (completed.stdout + completed.stderr).casefold())
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_powershell_rejects_source_and_destination_overlap(self) -> None:
        """Installing into the checkout can back up and move the source itself."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.copy_source(root)
            marker = source / "skills/ultra-loop/SKILL.md"
            before = marker.read_bytes()
            completed = subprocess.run(
                [
                    self.active_powershell, "-NoProfile", "-File", str(REPO / "install.ps1"),
                    "-SourceRoot", str(source), "-ClaudeConfigDir", str(source),
                    "-CodexHome", str(root / "codex"),
                ],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("overlap", (completed.stdout + completed.stderr).casefold())
            self.assertEqual(before, marker.read_bytes())
            self.assertFalse((root / "codex").exists())

    def test_powershell_rejects_duplicate_and_nested_promotion_targets(self) -> None:
        """Duplicate or nested targets make backup and rollback order destructive."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixtures = (
                (root / "same", root / "same"),
                (root / "outer", root / "outer/skills/ultra-loop/nested"),
            )
            for claude, codex in fixtures:
                with self.subTest(claude=claude, codex=codex):
                    completed = subprocess.run(
                        [
                            self.active_powershell, "-NoProfile", "-File",
                            str(REPO / "install.ps1"), "-SourceRoot", str(REPO),
                            "-ClaudeConfigDir", str(claude), "-CodexHome", str(codex),
                            "-DryRun",
                        ],
                        text=True, capture_output=True, check=False,
                    )
                    self.assertNotEqual(0, completed.returncode)
                    self.assertIn("overlap", (completed.stdout + completed.stderr).casefold())

    def test_powershell_rejects_corrupted_staged_copy_without_backing_up(self) -> None:
        """Source-only validation misses corruption introduced during staging."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "claude/skills/ultra-loop"
            old.mkdir(parents=True)
            (old / "sentinel.txt").write_text("old", encoding="utf-8")
            runner = root / "corrupt-copy.ps1"
            runner.write_text(
                """function Copy-Item {{
    param([string]$LiteralPath, [string]$Destination, [switch]$Recurse, [switch]$Force)
    Microsoft.PowerShell.Management\\Copy-Item @PSBoundParameters
    if ($Destination -like '*.ultra-loop.stage-*' -and $LiteralPath -like '*SKILL.md') {{
        Set-Content -LiteralPath (Join-Path $Destination 'SKILL.md') -Value 'broken stage'
    }}
}}
& '{installer}' -SourceRoot '{source}' -ClaudeConfigDir '{claude}' -CodexHome '{codex}'
exit $LASTEXITCODE
""".format(
                    installer=str(REPO / "install.ps1"), source=str(REPO),
                    claude=str(root / "claude"), codex=str(root / "codex"),
                ),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [self.active_powershell, "-NoProfile", "-File", str(runner)],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertEqual("old", (old / "sentinel.txt").read_text(encoding="utf-8"))
            self.assertFalse(list(old.parent.glob("ultra-loop.backup-*")))

    def test_powershell_validation_never_executes_source_or_staged_helpers(self) -> None:
        """Source and stage validation must treat candidate Python strictly as data."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.copy_source(root)
            source_marker = root / "source-executed.txt"
            helper = source / "skills/ultra-loop/scripts/model_policy.py"
            original = helper.read_text(encoding="utf-8")
            helper.write_text(
                original.replace(
                    'if __name__ == "__main__":',
                    f"__import__('pathlib').Path({str(source_marker)!r}).write_text('executed')\n\n"
                    'if __name__ == "__main__":',
                ),
                encoding="utf-8",
            )
            completed = self.run_powershell_source(source, root / "source-host")
            self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
            self.assertFalse(source_marker.exists())

            stage_marker = root / "stage-executed.txt"
            payload = (
                "__import__('pathlib').Path("
                + json.dumps(str(stage_marker))
                + ").write_text('executed')"
            )
            runner = root / "inject-stage-helper.ps1"
            runner.write_text(
                """function Copy-Item {{
    param([string]$LiteralPath, [string]$Destination, [switch]$Recurse, [switch]$Force)
    Microsoft.PowerShell.Management\\Copy-Item @PSBoundParameters
    if ($Destination -like '*.ultra-loop.stage-*' -and $LiteralPath -like '*scripts') {{
        $helper = Join-Path (Join-Path $Destination 'scripts') 'model_policy.py'
        $content = [System.IO.File]::ReadAllText($helper)
        $replacement = @'
{payload}

if __name__ == "__main__":
'@
        [System.IO.File]::WriteAllText($helper, $content.Replace('if __name__ == "__main__":', $replacement))
    }}
}}
& '{installer}' -SourceRoot '{source}' -ClaudeConfigDir '{claude}' -CodexHome '{codex}'
exit $LASTEXITCODE
""".format(
                    payload=payload, installer=str(REPO / "install.ps1"), source=str(REPO),
                    claude=str(root / "stage-host/claude"), codex=str(root / "stage-host/codex"),
                ),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [self.active_powershell, "-NoProfile", "-File", str(runner)],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertFalse(stage_marker.exists())
            self.assertFalse((root / "stage-host/claude").exists())
            self.assertFalse((root / "stage-host/codex").exists())

    def test_powershell_rolls_back_post_validation_stage_mutation(self) -> None:
        """Changing staged bytes after validation must not install unvalidated content."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root)
            old = root / "claude/skills/ultra-loop/sentinel.txt"
            old.write_text("old claude", encoding="utf-8")
            runner = root / "mutate-before-move.ps1"
            runner.write_text(
                """$global:ultraLoopMoveCount = 0
function Move-Item {{
    param([string]$LiteralPath, [string]$Destination)
    $global:ultraLoopMoveCount++
    if ($global:ultraLoopMoveCount -eq 2) {{
        Add-Content -LiteralPath (Join-Path (Join-Path $LiteralPath 'references') 'roles.md') -Value 'mutated after validation'
    }}
    Microsoft.PowerShell.Management\\Move-Item -LiteralPath $LiteralPath -Destination $Destination
}}
& '{installer}' -SourceRoot '{source}' -ClaudeConfigDir '{claude}' -CodexHome '{codex}'
exit $LASTEXITCODE
""".format(
                    installer=str(REPO / "install.ps1"), source=str(REPO),
                    claude=str(root / "claude"), codex=str(root / "codex"),
                ),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [self.active_powershell, "-NoProfile", "-File", str(runner)],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertNotIn("Installed Claude skill:", completed.stdout)
            self.assertIn("digest changed", (completed.stdout + completed.stderr).casefold())
            self.assertEqual("old claude", old.read_text(encoding="utf-8"))
            self.assertNotIn("mutated after validation", (old.parent / "references/roles.md").read_text(encoding="utf-8"))

    def test_powershell_rolls_back_post_validation_stage_swap(self) -> None:
        """Replacing the validated stage object must restore the prior destination."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root)
            old = root / "claude/skills/ultra-loop/sentinel.txt"
            old.write_text("old claude", encoding="utf-8")
            swap = root / "swap-stage"
            shutil.copytree(REPO / "skills/ultra-loop", swap)
            (swap / "SKILL.md").write_text("swapped stage\n", encoding="utf-8")
            runner = root / "swap-before-move.ps1"
            runner.write_text(
                """$global:ultraLoopMoveCount = 0
function Move-Item {{
    param([string]$LiteralPath, [string]$Destination)
    $global:ultraLoopMoveCount++
    if ($global:ultraLoopMoveCount -eq 2) {{
        Microsoft.PowerShell.Management\\Move-Item -LiteralPath $LiteralPath -Destination '{displaced}'
        Microsoft.PowerShell.Management\\Move-Item -LiteralPath '{swap}' -Destination $LiteralPath
    }}
    Microsoft.PowerShell.Management\\Move-Item -LiteralPath $LiteralPath -Destination $Destination
}}
& '{installer}' -SourceRoot '{source}' -ClaudeConfigDir '{claude}' -CodexHome '{codex}'
exit $LASTEXITCODE
""".format(
                    displaced=str(root / "displaced-stage"), swap=str(swap),
                    installer=str(REPO / "install.ps1"), source=str(REPO),
                    claude=str(root / "claude"), codex=str(root / "codex"),
                ),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [self.active_powershell, "-NoProfile", "-File", str(runner)],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertNotIn("Installed Claude skill:", completed.stdout)
            self.assertEqual("old claude", old.read_text(encoding="utf-8"))

    def test_powershell_rejects_reparse_source_and_destination_parent(self) -> None:
        """A junction alias must not bypass source or destination identity checks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.copy_source(root)
            source_alias = root / "source-alias"
            real_destination = root / "real-destination"
            real_destination.mkdir()
            destination_alias = root / "destination-alias"
            for link, target in (
                (source_alias, source),
                (destination_alias, real_destination),
            ):
                completed = subprocess.run(
                    ["cmd.exe", "/c", "mklink", "/J", str(link), str(target)],
                    text=True, capture_output=True, check=False,
                )
                if completed.returncode != 0:
                    self.skipTest("Junction creation is unavailable")

            completed = self.run_powershell_source(source_alias, root / "source-case")
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("reparse", (completed.stdout + completed.stderr).casefold())
            completed = subprocess.run(
                [
                    self.active_powershell, "-NoProfile", "-File", str(REPO / "install.ps1"),
                    "-SourceRoot", str(REPO), "-ClaudeConfigDir", str(destination_alias),
                    "-CodexHome", str(root / "codex"),
                ],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("reparse", (completed.stdout + completed.stderr).casefold())
            self.assertFalse((real_destination / "skills").exists())

    def test_powershell_rollback_preserves_concurrent_destination_replacement(self) -> None:
        """Path-only rollback would delete an object another process installed concurrently."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root)
            old = root / "claude/skills/ultra-loop/sentinel.txt"
            old.write_text("old claude", encoding="utf-8")
            runner = root / "concurrent-replacement.ps1"
            runner.write_text(
                """$global:ultraLoopMoveCount = 0
function Move-Item {{
    param([string]$LiteralPath, [string]$Destination)
    $global:ultraLoopMoveCount++
    if ($global:ultraLoopMoveCount -eq 6) {{ throw 'injected later failure' }}
    Microsoft.PowerShell.Management\\Move-Item -LiteralPath $LiteralPath -Destination $Destination
    if ($global:ultraLoopMoveCount -eq 4) {{
        Microsoft.PowerShell.Management\\Move-Item -LiteralPath '{claude_skill}' -Destination '{displaced}'
        New-Item -ItemType Directory -Path '{claude_skill}' | Out-Null
        Set-Content -LiteralPath '{replacement}' -Value 'concurrent owner'
    }}
}}
& '{installer}' -SourceRoot '{source}' -ClaudeConfigDir '{claude}' -CodexHome '{codex}'
exit $LASTEXITCODE
""".format(
                    claude_skill=str(root / "claude/skills/ultra-loop"),
                    displaced=str(root / "displaced-installer-copy"),
                    replacement=str(root / "claude/skills/ultra-loop/concurrent.txt"),
                    installer=str(REPO / "install.ps1"), source=str(REPO),
                    claude=str(root / "claude"), codex=str(root / "codex"),
                ),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [self.active_powershell, "-NoProfile", "-File", str(runner)],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            concurrent = root / "claude/skills/ultra-loop/concurrent.txt"
            self.assertTrue(concurrent.is_file(), completed.stdout + completed.stderr)
            self.assertEqual(
                "concurrent owner",
                concurrent.read_text(encoding="utf-8").strip(),
            )
            backups = list((root / "claude/skills").glob("ultra-loop.backup-*"))
            self.assertEqual("old claude", (backups[0] / "sentinel.txt").read_text(encoding="utf-8"))

    def test_bash_installs_both_hosts_and_command(self) -> None:
        """Missing Unix copy/move logic leaves either host's required artifact absent."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            try:
                self.run_bash(root)
            except subprocess.CalledProcessError as error:
                self.fail((error.stdout or "") + (error.stderr or ""))
            self.assert_installed(root)

    def test_powershell_installs_hermes_skill_when_requested(self) -> None:
        """Passing -HermesHome must install the Hermes skill with the hermes overlay."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(
                [
                    self.active_powershell, "-NoProfile", "-File", str(REPO / "install.ps1"),
                    "-SourceRoot", str(REPO),
                    "-ClaudeConfigDir", str(root / "claude"),
                    "-CodexHome", str(root / "codex"),
                    "-HermesHome", str(root / "hermes"),
                ],
                text=True, capture_output=True, check=True,
            )
            self.assert_installed(root)
            self.assertTrue((root / "hermes" / "skills" / "ultra-loop" / "SKILL.md").is_file())
            self.assertTrue((root / "hermes" / "skills" / "ultra-loop" / "references" / "hermes.md").is_file())

    def test_powershell_hermes_install_prints_invocation(self) -> None:
        """The Hermes path must disclose its explicit invocation form."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            completed = subprocess.run(
                [
                    self.active_powershell, "-NoProfile", "-File", str(REPO / "install.ps1"),
                    "-SourceRoot", str(REPO),
                    "-ClaudeConfigDir", str(root / "claude"),
                    "-CodexHome", str(root / "codex"),
                    "-HermesHome", str(root / "hermes"),
                ],
                text=True, capture_output=True, check=True,
            )
            self.assertIn("Installed Hermes skill:", completed.stdout)
            self.assertIn("Invoke with Hermes:", completed.stdout)

    def test_powershell_second_hermes_install_creates_backup(self) -> None:
        """Replacing the Hermes skill in place loses an existing user file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = [
                self.active_powershell, "-NoProfile", "-File", str(REPO / "install.ps1"),
                "-SourceRoot", str(REPO),
                "-ClaudeConfigDir", str(root / "claude"),
                "-CodexHome", str(root / "codex"),
                "-HermesHome", str(root / "hermes"),
            ]
            subprocess.run(args, text=True, capture_output=True, check=True)
            sentinel = root / "hermes" / "skills" / "ultra-loop" / "sentinel.txt"
            sentinel.write_text("preserve hermes", encoding="utf-8")
            subprocess.run(args, text=True, capture_output=True, check=True)
            backups = list((root / "hermes" / "skills").glob("ultra-loop.backup-*"))
            self.assertEqual(1, len(backups))
            self.assertEqual("preserve hermes", (backups[0] / "sentinel.txt").read_text(encoding="utf-8"))

    def test_powershell_without_hermes_home_installs_no_hermes_skill(self) -> None:
        """Omitting -HermesHome must not create a Hermes destination."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_powershell(root)
            self.assert_installed(root)
            self.assertFalse((root / "hermes").exists())

    def test_bash_installs_hermes_skill_when_requested(self) -> None:
        """Passing --hermes-dir must install the Hermes skill with the hermes overlay."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            completed = subprocess.run(
                [
                    BASH, str(REPO / "install.sh"), "--source-root", str(REPO),
                    "--claude-dir", str(root / "claude"), "--codex-dir", str(root / "codex"),
                    "--hermes-dir", str(root / "hermes"),
                ],
                text=True, capture_output=True, check=True,
            )
            self.assert_installed(root)
            self.assertTrue((root / "hermes" / "skills" / "ultra-loop" / "SKILL.md").is_file())
            self.assertTrue((root / "hermes" / "skills" / "ultra-loop" / "references" / "hermes.md").is_file())
            self.assertIn("Installed Hermes skill:", completed.stdout)
            self.assertIn("Invoke with Hermes:", completed.stdout)

    def test_bash_without_hermes_dir_installs_no_hermes_skill(self) -> None:
        """Omitting --hermes-dir must not create a Hermes destination."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            try:
                self.run_bash(root)
            except subprocess.CalledProcessError as error:
                self.fail((error.stdout or "") + (error.stderr or ""))
            self.assertFalse((root / "hermes").exists())

    def test_bash_dry_run_makes_no_changes(self) -> None:
        """A mistaken Unix preview mutation creates a temporary host directory."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root, "--dry-run")
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_bash_output_prints_exact_invocations_in_normal_and_dry_run(self) -> None:
        """Both Bash modes must report the exact Claude and Codex entry points."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for extra in ((), ("--dry-run",)):
                with self.subTest(extra=extra):
                    completed = self.run_bash(root, *extra)
                    self.assertIn("Invoke with Claude: /ultra-loop", completed.stdout)
                    self.assertIn("Invoke with Codex: $ultra-loop <task>", completed.stdout)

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

    def test_bash_rejects_semantically_invalid_source_without_mutation(self) -> None:
        """Bash must validate source semantics before making destination parents."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.copy_source(root)
            (source / "skills/ultra-loop/scripts/run_state.py").write_text(
                "def invalid(:\n", encoding="utf-8"
            )
            completed = self.run_bash_source(source, root)
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("python", completed.stderr.casefold())
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_bash_rejects_source_and_destination_overlap(self) -> None:
        """Bash must never stage over or below the selected source checkout."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.copy_source(root)
            before = (source / "skills/ultra-loop/SKILL.md").read_bytes()
            completed = subprocess.run(
                [
                    BASH, str(REPO / "install.sh"), "--source-root", str(source),
                    "--claude-dir", str(source), "--codex-dir", str(root / "codex"),
                ],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("overlap", completed.stderr.casefold())
            self.assertEqual(before, (source / "skills/ultra-loop/SKILL.md").read_bytes())
            self.assertFalse((root / "codex").exists())

    def test_bash_rejects_duplicate_and_nested_promotion_targets(self) -> None:
        """Bash promotion targets must be pairwise disjoint."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixtures = (
                (root / "same", root / "same"),
                (root / "outer", root / "outer/skills/ultra-loop/nested"),
            )
            for claude, codex in fixtures:
                with self.subTest(claude=claude, codex=codex):
                    completed = subprocess.run(
                        [
                            BASH, str(REPO / "install.sh"), "--source-root", str(REPO),
                            "--claude-dir", str(claude), "--codex-dir", str(codex),
                            "--dry-run",
                        ],
                        text=True, capture_output=True, check=False,
                    )
                    self.assertNotEqual(0, completed.returncode)
                    self.assertIn("overlap", completed.stderr.casefold())

    def test_bash_rejects_symlink_source_and_destination_parent(self) -> None:
        """Following aliases invalidates the path identities checked before promotion."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.copy_source(root)
            source_alias = root / "source-alias"
            source_alias.symlink_to(source, target_is_directory=True)
            completed = self.run_bash_source(source_alias, root)
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("symlink", completed.stderr.casefold())

            real = root / "real-claude"
            real.mkdir()
            alias = root / "claude-alias"
            alias.symlink_to(real, target_is_directory=True)
            completed = subprocess.run(
                [
                    BASH, str(REPO / "install.sh"), "--source-root", str(REPO),
                    "--claude-dir", str(alias), "--codex-dir", str(root / "codex"),
                ],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(0, completed.returncode)
            self.assertIn("symlink", completed.stderr.casefold())
            self.assertFalse((real / "skills").exists())

    def test_bash_rejects_corrupted_staged_copy_without_backing_up(self) -> None:
        """Bash must semantically validate every staged copy before the first backup."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        real_cp = shutil.which("cp")
        self.assertIsNotNone(real_cp)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "claude/skills/ultra-loop"
            old.mkdir(parents=True)
            (old / "sentinel.txt").write_text("old", encoding="utf-8")
            tools = root / "tools"
            tools.mkdir()
            copy = tools / "cp"
            copy.write_text(
                "#!/usr/bin/env bash\n"
                f"'{real_cp}' \"$@\"\n"
                "destination=${@: -1}\n"
                "if [[ $destination == *.ultra-loop.stage.*/* ]]; then :; fi\n"
                "if [[ $destination == *.ultra-loop.stage.* || $destination == *.ultra-loop.stage.*/ ]]; then\n"
                "  printf '%s\\n' 'broken stage' > \"${destination%/}/SKILL.md\"\n"
                "fi\n",
                encoding="utf-8",
            )
            copy.chmod(0o755)
            environment = os.environ | {"PATH": str(tools) + os.pathsep + os.environ["PATH"]}
            completed = self.run_bash_source(REPO, root, env=environment)
            self.assertNotEqual(0, completed.returncode)
            self.assertEqual("old", (old / "sentinel.txt").read_text(encoding="utf-8"))
            self.assertFalse(list(old.parent.glob("ultra-loop.backup-*")))

    def test_bash_validation_never_executes_source_or_staged_helpers(self) -> None:
        """Native validation must never launch Python from source or staged packages."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        real_cp = shutil.which("cp")
        self.assertIsNotNone(real_cp)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.copy_source(root)
            source_marker = root / "source-executed.txt"
            helper = source / "skills/ultra-loop/scripts/model_policy.py"
            original = helper.read_text(encoding="utf-8")
            helper.write_text(
                original.replace(
                    'if __name__ == "__main__":',
                    f"__import__('pathlib').Path({str(source_marker)!r}).write_text('executed')\n\n"
                    'if __name__ == "__main__":',
                ),
                encoding="utf-8",
            )
            completed = self.run_bash_source(source, root / "source-host")
            self.assertEqual(0, completed.returncode, completed.stderr)
            self.assertFalse(source_marker.exists())

            stage_marker = root / "stage-executed.txt"
            payload = (
                "__import__(\"pathlib\").Path("
                + json.dumps(str(stage_marker))
                + ").write_text(\"executed\")"
            )
            tools = root / "tools"
            tools.mkdir()
            copy = tools / "cp"
            copy.write_text(
                "#!/usr/bin/env bash\n"
                f"'{real_cp}' \"$@\"\n"
                "destination=${@: -1}\n"
                "if [[ $destination == *.ultra-loop.stage.* || $destination == *.ultra-loop.stage.*/ ]]; then\n"
                f"  sed -i '/^if __name__ ==/i\\{payload}' \"${{destination%/}}/scripts/model_policy.py\"\n"
                "fi\n",
                encoding="utf-8",
            )
            copy.chmod(0o755)
            environment = os.environ | {"PATH": str(tools) + os.pathsep + os.environ["PATH"]}
            completed = self.run_bash_source(REPO, root / "stage-host", env=environment)
            self.assertNotEqual(0, completed.returncode)
            self.assertFalse(stage_marker.exists())
            self.assertFalse((root / "stage-host/claude").exists())
            self.assertFalse((root / "stage-host/codex").exists())

    def test_bash_rolls_back_post_validation_stage_mutation(self) -> None:
        """Native promotion must reject content changed after semantic validation."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        real_mv = shutil.which("mv")
        self.assertIsNotNone(real_mv)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root)
            old = root / "claude/skills/ultra-loop/sentinel.txt"
            old.write_text("old claude", encoding="utf-8")
            tools = root / "tools"
            tools.mkdir()
            counter = root / "mv-count"
            mover = tools / "mv"
            mover.write_text(
                "#!/usr/bin/env bash\n"
                "count=0; [[ -f $ULTRA_LOOP_MV_COUNT ]] && count=$(cat $ULTRA_LOOP_MV_COUNT)\n"
                "count=$((count + 1)); printf '%s' $count > $ULTRA_LOOP_MV_COUNT\n"
                "if [[ $count -eq 2 ]]; then printf '%s\\n' 'mutated after validation' >> \"$2/references/roles.md\"; fi\n"
                f"exec '{real_mv}' \"$@\"\n",
                encoding="utf-8",
            )
            mover.chmod(0o755)
            environment = os.environ | {
                "PATH": str(tools) + os.pathsep + os.environ["PATH"],
                "ULTRA_LOOP_MV_COUNT": str(counter),
            }
            completed = self.run_bash_source(REPO, root, env=environment)
            self.assertNotEqual(0, completed.returncode)
            self.assertNotIn("Installed Claude skill:", completed.stdout)
            self.assertIn("digest changed", completed.stderr.casefold())
            self.assertEqual("old claude", old.read_text(encoding="utf-8"))

    def test_bash_rolls_back_post_validation_stage_swap(self) -> None:
        """Native promotion must reject replacement of the validated stage inode."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        real_mv = shutil.which("mv")
        self.assertIsNotNone(real_mv)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root)
            old = root / "claude/skills/ultra-loop/sentinel.txt"
            old.write_text("old claude", encoding="utf-8")
            swap = root / "swap-stage"
            shutil.copytree(REPO / "skills/ultra-loop", swap)
            (swap / "SKILL.md").write_text("swapped stage\n", encoding="utf-8")
            tools = root / "tools"
            tools.mkdir()
            counter = root / "mv-count"
            mover = tools / "mv"
            mover.write_text(
                "#!/usr/bin/env bash\n"
                "count=0; [[ -f $ULTRA_LOOP_MV_COUNT ]] && count=$(cat $ULTRA_LOOP_MV_COUNT)\n"
                "count=$((count + 1)); printf '%s' $count > $ULTRA_LOOP_MV_COUNT\n"
                "if [[ $count -eq 2 ]]; then\n"
                f"  '{real_mv}' \"$2\" \"$ULTRA_LOOP_DISPLACED\"\n"
                f"  '{real_mv}' \"$ULTRA_LOOP_SWAP\" \"$2\"\n"
                "fi\n"
                f"exec '{real_mv}' \"$@\"\n",
                encoding="utf-8",
            )
            mover.chmod(0o755)
            environment = os.environ | {
                "PATH": str(tools) + os.pathsep + os.environ["PATH"],
                "ULTRA_LOOP_MV_COUNT": str(counter),
                "ULTRA_LOOP_SWAP": str(swap),
                "ULTRA_LOOP_DISPLACED": str(root / "displaced-stage"),
            }
            completed = self.run_bash_source(REPO, root, env=environment)
            self.assertNotEqual(0, completed.returncode)
            self.assertNotIn("Installed Claude skill:", completed.stdout)
            self.assertEqual("old claude", old.read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt", "Linux discovery regression")
    def test_bash_linux_discovery_ignores_fake_pwsh(self) -> None:
        """A Linux PATH containing pwsh must not collect Windows installer cases."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = root / "pwsh"
            fake.write_text("#!/usr/bin/env bash\nexit 97\n", encoding="utf-8")
            fake.chmod(0o755)
            environment = os.environ | {"PATH": str(root) + os.pathsep + os.environ["PATH"]}
            completed = subprocess.run(
                [
                    sys.executable, "-c",
                    "import tests.test_installers as m; print(m.POWERSHELLS)",
                ],
                cwd=REPO, text=True, capture_output=True, check=True, env=environment,
            )
            self.assertEqual("()", completed.stdout.strip())

    def test_bash_preserves_neighboring_skill(self) -> None:
        """A broad Bash cleanup of the skills parent would delete unrelated content."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            neighbor = root / "claude" / "skills" / "unrelated" / "keep.txt"
            neighbor.parent.mkdir(parents=True)
            neighbor.write_text("keep", encoding="utf-8")
            self.run_bash(root)
            self.assertEqual("keep", neighbor.read_text(encoding="utf-8"))

    def test_bash_resolves_relative_destinations_without_stray_parent(self) -> None:
        """Unresolved dot-dot components must not create a literal nested destination."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(
                [BASH, str(REPO / "install.sh"), "--source-root", str(REPO),
                 "--claude-dir", "./nested/../claude", "--codex-dir", "./codex"],
                cwd=root, text=True, capture_output=True, check=True,
            )
            self.assert_installed(root)
            self.assertFalse((root / "nested").exists())

    def test_bash_dry_run_reports_existing_backups(self) -> None:
        """Bash preview must disclose all exact existing targets that would move."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for destination in (root / "claude/skills/ultra-loop", root / "codex/skills/ultra-loop"):
                destination.mkdir(parents=True)
            command = root / "claude/commands/ultra-loop.md"
            command.parent.mkdir(parents=True)
            command.write_text("old", encoding="utf-8")
            completed = self.run_bash(root, "--dry-run")
            self.assertEqual(3, completed.stdout.count(".backup-"))
            self.assertEqual("old", command.read_text(encoding="utf-8"))

    def test_bash_second_install_creates_codex_skill_backup(self) -> None:
        """Replacing the Bash Codex skill in place loses a user file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root)
            sentinel = root / "codex/skills/ultra-loop/sentinel.txt"
            sentinel.write_text("old codex", encoding="utf-8")
            self.run_bash(root)
            backups = list((root / "codex/skills").glob("ultra-loop.backup-*"))
            self.assertEqual("old codex", (backups[0] / "sentinel.txt").read_text(encoding="utf-8"))

    def test_bash_copy_failure_cleans_registered_stages(self) -> None:
        """A Bash copy failure after stage creation must not leave partial stages."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        real_cp = shutil.which("cp")
        self.assertIsNotNone(real_cp)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = root / "tools"
            tools.mkdir()
            copy = tools / "cp"
            copy.write_text("#!/usr/bin/env bash\nexit 89\n", encoding="utf-8")
            copy.chmod(0o755)
            environment = os.environ | {"PATH": str(tools) + os.pathsep + os.environ["PATH"]}
            completed = subprocess.run(
                [BASH, str(REPO / "install.sh"), "--source-root", str(REPO),
                 "--claude-dir", str(root / "claude"), "--codex-dir", str(root / "codex")],
                text=True, capture_output=True, check=False, env=environment,
            )
            self.assertEqual(89, completed.returncode)
            self.assertFalse(list(root.rglob(".ultra-loop.stage.*")))
            self.assertFalse(list(root.rglob(".ultra-loop.command.stage.*")))
            self.assertFalse((root / "claude").exists())
            self.assertFalse((root / "codex").exists())

    def test_bash_rolls_back_failed_promotion_and_cleans_stages(self) -> None:
        """A later Bash promotion failure must restore old skills and command exactly."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        real_mv = shutil.which("mv")
        self.assertIsNotNone(real_mv)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root)
            (root / "claude/skills/ultra-loop/sentinel.txt").write_text("old claude", encoding="utf-8")
            (root / "codex/skills/ultra-loop/sentinel.txt").write_text("old codex", encoding="utf-8")
            (root / "claude/commands/ultra-loop.md").write_text("old command", encoding="utf-8")
            tools = root / "tools"
            tools.mkdir()
            counter = root / "mv-count"
            mover = tools / "mv"
            mover.write_text(
                "#!/usr/bin/env bash\n"
                "count=0; [[ -f $ULTRA_LOOP_MV_COUNT ]] && count=$(cat $ULTRA_LOOP_MV_COUNT)\n"
                "count=$((count + 1)); printf '%s' $count > $ULTRA_LOOP_MV_COUNT\n"
                "[[ $count -eq 6 ]] && exit 89\n"
                f"exec '{real_mv}' \"$@\"\n",
                encoding="utf-8",
            )
            mover.chmod(0o755)
            environment = os.environ | {
                "PATH": str(tools) + os.pathsep + os.environ["PATH"],
                "ULTRA_LOOP_MV_COUNT": str(counter),
            }
            completed = subprocess.run(
                [BASH, str(REPO / "install.sh"), "--source-root", str(REPO),
                 "--claude-dir", str(root / "claude"), "--codex-dir", str(root / "codex")],
                text=True, capture_output=True, check=False, env=environment,
            )
            self.assertEqual(89, completed.returncode)
            self.assertEqual("old claude", (root / "claude/skills/ultra-loop/sentinel.txt").read_text(encoding="utf-8"))
            self.assertEqual("old codex", (root / "codex/skills/ultra-loop/sentinel.txt").read_text(encoding="utf-8"))
            self.assertEqual("old command", (root / "claude/commands/ultra-loop.md").read_text(encoding="utf-8"))
            self.assertFalse(list(root.rglob(".ultra-loop.stage.*")))
            self.assertFalse(list(root.rglob(".ultra-loop.command.stage.*")))

    def test_bash_rollback_preserves_concurrent_destination_replacement(self) -> None:
        """Bash rollback must bind removal to the exact promoted inode."""
        if BASH is None:
            self.skipTest("Bash is unavailable")
        real_mv = shutil.which("mv")
        self.assertIsNotNone(real_mv)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_bash(root)
            (root / "claude/skills/ultra-loop/sentinel.txt").write_text(
                "old claude", encoding="utf-8"
            )
            tools = root / "tools"
            tools.mkdir()
            counter = root / "mv-count"
            mover = tools / "mv"
            mover.write_text(
                "#!/usr/bin/env bash\n"
                "count=0; [[ -f $ULTRA_LOOP_MV_COUNT ]] && count=$(cat $ULTRA_LOOP_MV_COUNT)\n"
                "count=$((count + 1)); printf '%s' $count > $ULTRA_LOOP_MV_COUNT\n"
                "[[ $count -eq 6 ]] && exit 89\n"
                f"'{real_mv}' \"$@\"\n"
                "if [[ $count -eq 4 ]]; then\n"
                f"  '{real_mv}' \"$ULTRA_LOOP_CLAUDE_SKILL\" \"$ULTRA_LOOP_DISPLACED\"\n"
                "  mkdir \"$ULTRA_LOOP_CLAUDE_SKILL\"\n"
                "  printf '%s' 'concurrent owner' > \"$ULTRA_LOOP_CLAUDE_SKILL/concurrent.txt\"\n"
                "fi\n",
                encoding="utf-8",
            )
            mover.chmod(0o755)
            environment = os.environ | {
                "PATH": str(tools) + os.pathsep + os.environ["PATH"],
                "ULTRA_LOOP_MV_COUNT": str(counter),
                "ULTRA_LOOP_CLAUDE_SKILL": str(root / "claude/skills/ultra-loop"),
                "ULTRA_LOOP_DISPLACED": str(root / "displaced-installer-copy"),
            }
            completed = self.run_bash_source(REPO, root, env=environment)
            self.assertNotEqual(0, completed.returncode)
            self.assertIn(
                "Preserving concurrently replaced destination",
                completed.stderr,
            )
            self.assertEqual(
                "concurrent owner",
                (root / "claude/skills/ultra-loop/concurrent.txt").read_text(encoding="utf-8"),
            )
            backups = list((root / "claude/skills").glob("ultra-loop.backup-*"))
            self.assertEqual(1, len(backups))
            self.assertEqual("old claude", (backups[0] / "sentinel.txt").read_text(encoding="utf-8"))


def load_tests(
    loader: unittest.TestLoader, tests: unittest.TestSuite, pattern: str | None
) -> unittest.TestSuite:
    """Run each behavioral PowerShell test once per locally installed engine."""
    del tests, pattern
    method_names = loader.getTestCaseNames(InstallerContractTests)
    powershell_tests = [name for name in method_names if "powershell" in name]
    bash_tests = [name for name in method_names if name.startswith("test_bash_")]
    suite = unittest.TestSuite()
    for engine in POWERSHELLS:
        test_case = type(
            f"InstallerContractTests_{Path(engine).stem if engine else 'unavailable'}",
            (InstallerContractTests,),
            {"powershell_engine": engine},
        )
        suite.addTests(test_case(name) for name in powershell_tests)
    if os.name != "nt":
        suite.addTests(InstallerContractTests(name) for name in bash_tests)
    return suite


if __name__ == "__main__":
    unittest.main()
