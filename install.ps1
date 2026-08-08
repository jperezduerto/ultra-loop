[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$SourceRoot,
    [string]$ClaudeConfigDir = (Join-Path $HOME ".claude"),
    [string]$CodexHome = $(if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME ".codex" }),
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-ExistingFileSystemDirectory {
    param([Parameter(Mandatory = $true)][string]$Path)
    $resolved = Resolve-Path -LiteralPath $Path -ErrorAction Stop
    if ($resolved.Provider.Name -ne "FileSystem" -or -not (Test-Path -LiteralPath $resolved.ProviderPath -PathType Container)) {
        throw "Path must resolve to a FileSystem directory: $Path"
    }
    return $resolved.ProviderPath
}

function Resolve-FileSystemTargetPath {
    param([Parameter(Mandatory = $true)][string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw "A destination path must not be empty."
    }
    $location = Get-Location
    if ($Path -match '^[^:]+::') {
        throw "Destination must use a FileSystem path: $Path"
    }
    $separator = [string][char]92
    if (($Path.StartsWith($separator) -and -not $Path.StartsWith($separator + $separator)) -or $Path.StartsWith("/")) {
        throw "Destination path is ambiguous root-relative: $Path"
    }
    if ($Path -match '^[A-Za-z]:[^\\/]') {
        throw "Destination path is ambiguous drive-relative: $Path"
    }
    $isRooted = [System.IO.Path]::IsPathRooted($Path)
    if (-not $isRooted -and $location.Provider.Name -ne "FileSystem") {
        throw "Relative destination paths require a FileSystem current location: $Path"
    }
    $candidate = if ($isRooted) { $Path } else { Join-Path $location.ProviderPath $Path }
    $candidate = [System.IO.Path]::GetFullPath($candidate)
    $tail = [System.Collections.Generic.List[string]]::new()
    $probe = $candidate
    while (-not (Test-Path -LiteralPath $probe)) {
        $leaf = Split-Path -Path $probe -Leaf
        $parent = Split-Path -Path $probe -Parent
        if ([string]::IsNullOrEmpty($leaf) -or $parent -eq $probe) {
            throw "Destination cannot be resolved as a FileSystem path: $Path"
        }
        $tail.Insert(0, $leaf)
        $probe = $parent
    }
    if (-not (Test-Path -LiteralPath $probe -PathType Container)) {
        $tail.Insert(0, (Split-Path -Path $probe -Leaf))
        $probe = Split-Path -Path $probe -Parent
    }
    $resolved = Resolve-Path -LiteralPath $probe -ErrorAction Stop
    if ($resolved.Provider.Name -ne "FileSystem") {
        throw "Destination must resolve through the FileSystem provider: $Path"
    }
    $result = $resolved.ProviderPath
    foreach ($part in $tail) {
        $result = Join-Path $result $part
    }
    return [System.IO.Path]::GetFullPath($result)
}

function Assert-SkillLayout {
    param([Parameter(Mandatory = $true)][string]$SkillPath)
    foreach ($relativePath in @("SKILL.md", "agents/openai.yaml", "scripts/model_policy.py", "scripts/run_state.py")) {
        $candidate = Join-Path $SkillPath $relativePath
        if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            throw "Required skill file is missing: $candidate"
        }
    }
}

function New-StagedDirectory {
    param([Parameter(Mandatory = $true)][string]$DestinationParent)
    $stage = Join-Path $DestinationParent (".ultra-loop.stage-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $stage | Out-Null
    return $stage
}

function Copy-SkillToStage {
    param([Parameter(Mandatory = $true)][string]$SkillSource, [Parameter(Mandatory = $true)][string]$Stage)
    Get-ChildItem -LiteralPath $SkillSource -Force | Copy-Item -Destination $Stage -Recurse -Force
    Assert-SkillLayout -SkillPath $Stage
}

function Get-BackupPath {
    param([Parameter(Mandatory = $true)][string]$Destination)
    $stamp = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssZ")
    $candidate = "$Destination.backup-$stamp"
    $counter = 1
    while (Test-Path -LiteralPath $candidate) {
        $candidate = "$Destination.backup-$stamp-$counter"
        $counter++
    }
    return $candidate
}

function Promote-StagedItem {
    param(
        [Parameter(Mandatory = $true)][string]$Stage,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][AllowEmptyCollection()][System.Collections.Generic.List[object]]$Promotions,
        [Parameter(Mandatory = $true)][System.Collections.Generic.List[string]]$Stages
    )
    $record = [pscustomobject]@{ Destination = $Destination; Backup = $null; BackupCreated = $false; Promoted = $false }
    $Promotions.Add($record)
    if (Test-Path -LiteralPath $Destination) {
        $record.Backup = Get-BackupPath -Destination $Destination
        Move-Item -LiteralPath $Destination -Destination $record.Backup
        $record.BackupCreated = $true
        Write-Host "Backed up existing item to: $($record.Backup)"
    }
    Move-Item -LiteralPath $Stage -Destination $Destination
    $record.Promoted = $true
    [void]$Stages.Remove($Stage)
}

function Restore-Promotions {
    param([Parameter(Mandatory = $true)][AllowEmptyCollection()][System.Collections.Generic.List[object]]$Promotions)
    for ($index = $Promotions.Count - 1; $index -ge 0; $index--) {
        $record = $Promotions[$index]
        if ($record.Promoted -and (Test-Path -LiteralPath $record.Destination)) {
            Remove-Item -LiteralPath $record.Destination -Recurse -Force
        }
        if ($record.BackupCreated -and -not (Test-Path -LiteralPath $record.Destination) -and (Test-Path -LiteralPath $record.Backup)) {
            Move-Item -LiteralPath $record.Backup -Destination $record.Destination
        }
    }
}

if ([string]::IsNullOrWhiteSpace($SourceRoot)) {
    $SourceRoot = $PSScriptRoot
}
$sourceRootPath = Resolve-ExistingFileSystemDirectory -Path $SourceRoot
$skillSource = Join-Path $sourceRootPath "skills/ultra-loop"
$commandSource = Join-Path $sourceRootPath "commands/ultra-loop.md"
Assert-SkillLayout -SkillPath $skillSource
if (-not (Test-Path -LiteralPath $commandSource -PathType Leaf)) {
    throw "Required command shim is missing: $commandSource"
}

$claudeRoot = Resolve-FileSystemTargetPath -Path $ClaudeConfigDir
$codexRoot = Resolve-FileSystemTargetPath -Path $CodexHome
$claudeSkillParent = Join-Path $claudeRoot "skills"
$codexSkillParent = Join-Path $codexRoot "skills"
$claudeCommandParent = Join-Path $claudeRoot "commands"
$claudeSkillDestination = Join-Path $claudeSkillParent "ultra-loop"
$codexSkillDestination = Join-Path $codexSkillParent "ultra-loop"
$commandDestination = Join-Path $claudeCommandParent "ultra-loop.md"

if ($DryRun) {
    Write-Host "Dry run: would install $skillSource to $claudeSkillDestination and $codexSkillDestination"
    Write-Host "Dry run: would promote staged command to $commandDestination"
    foreach ($destination in @($claudeSkillDestination, $codexSkillDestination, $commandDestination)) {
        if (Test-Path -LiteralPath $destination) {
            Write-Host "Dry run: would back up $destination to $(Get-BackupPath -Destination $destination)"
        }
    }
    return
}

if (-not $PSCmdlet.ShouldProcess($sourceRootPath, "Install ultra-loop for Claude and Codex")) {
    return
}

$stages = [System.Collections.Generic.List[string]]::new()
$promotions = [System.Collections.Generic.List[object]]::new()
$claudeStage = $null
$codexStage = $null
$commandStage = $null
try {
    foreach ($parent in @($claudeSkillParent, $codexSkillParent, $claudeCommandParent)) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    $claudeStage = New-StagedDirectory -DestinationParent $claudeSkillParent
    $stages.Add($claudeStage)
    Copy-SkillToStage -SkillSource $skillSource -Stage $claudeStage
    $codexStage = New-StagedDirectory -DestinationParent $codexSkillParent
    $stages.Add($codexStage)
    Copy-SkillToStage -SkillSource $skillSource -Stage $codexStage
    $commandStage = Join-Path $claudeCommandParent (".ultra-loop.command.stage-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType File -Path $commandStage | Out-Null
    $stages.Add($commandStage)
    Copy-Item -LiteralPath $commandSource -Destination $commandStage -Force
    if (-not (Test-Path -LiteralPath $commandStage -PathType Leaf)) {
        throw "Failed to stage command shim: $commandStage"
    }

    Promote-StagedItem -Stage $claudeStage -Destination $claudeSkillDestination -Promotions $promotions -Stages $stages
    Promote-StagedItem -Stage $codexStage -Destination $codexSkillDestination -Promotions $promotions -Stages $stages
    Promote-StagedItem -Stage $commandStage -Destination $commandDestination -Promotions $promotions -Stages $stages
}
catch {
    Restore-Promotions -Promotions $promotions
    throw
}
finally {
    foreach ($stage in @($stages)) {
        if ($stage -and (Test-Path -LiteralPath $stage)) {
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
    }
}

Write-Host "Installed Claude skill: $claudeSkillDestination"
Write-Host "Installed Claude command: $commandDestination"
Write-Host "Installed Codex skill: $codexSkillDestination"
Write-Host "Invoke with Claude: /ultra-loop"
Write-Host "Invoke with Codex: use the ultra-loop skill from `$CODEX_HOME/skills."
