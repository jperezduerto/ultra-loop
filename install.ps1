[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory = $true)]
    [string]$SourceRoot,
    [string]$ClaudeConfigDir = (Join-Path $HOME ".claude"),
    [string]$CodexHome = $(if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME ".codex" }),
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-AbsolutePath {
    param([Parameter(Mandatory = $true)][string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw "A destination path must not be empty."
    }
    return [System.IO.Path]::GetFullPath($Path)
}

function Assert-SkillLayout {
    param([Parameter(Mandatory = $true)][string]$SkillPath)
    $required = @(
        "SKILL.md",
        "agents/openai.yaml",
        "scripts/model_policy.py",
        "scripts/run_state.py"
    )
    foreach ($relativePath in $required) {
        $candidate = Join-Path $SkillPath $relativePath
        if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            throw "Required skill file is missing: $candidate"
        }
    }
}

function New-StagedSkill {
    param(
        [Parameter(Mandatory = $true)][string]$SkillSource,
        [Parameter(Mandatory = $true)][string]$DestinationParent
    )
    $stage = Join-Path $DestinationParent (".ultra-loop.stage-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $stage | Out-Null
    Get-ChildItem -LiteralPath $SkillSource -Force | Copy-Item -Destination $stage -Recurse -Force
    Assert-SkillLayout -SkillPath $stage
    return $stage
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

$sourceRootPath = (Resolve-Path -LiteralPath $SourceRoot -ErrorAction Stop).Path
$skillSource = Join-Path $sourceRootPath "skills/ultra-loop"
$commandSource = Join-Path $sourceRootPath "commands/ultra-loop.md"
Assert-SkillLayout -SkillPath $skillSource
if (-not (Test-Path -LiteralPath $commandSource -PathType Leaf)) {
    throw "Required command shim is missing: $commandSource"
}

$claudeRoot = Get-AbsolutePath -Path $ClaudeConfigDir
$codexRoot = Get-AbsolutePath -Path $CodexHome
$claudeSkillParent = Join-Path $claudeRoot "skills"
$codexSkillParent = Join-Path $codexRoot "skills"
$claudeCommandParent = Join-Path $claudeRoot "commands"
$claudeSkillDestination = Join-Path $claudeSkillParent "ultra-loop"
$codexSkillDestination = Join-Path $codexSkillParent "ultra-loop"
$commandDestination = Join-Path $claudeCommandParent "ultra-loop.md"

if ($DryRun) {
    Write-Host "Dry run: would install $skillSource to $claudeSkillDestination and $codexSkillDestination"
    Write-Host "Dry run: would copy $commandSource to $commandDestination"
    return
}

if (-not $PSCmdlet.ShouldProcess($sourceRootPath, "Install ultra-loop for Claude and Codex")) {
    return
}

$stages = [System.Collections.Generic.List[string]]::new()
$commandStage = $null
try {
    foreach ($parent in @($claudeSkillParent, $codexSkillParent, $claudeCommandParent)) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }

    $claudeStage = New-StagedSkill -SkillSource $skillSource -DestinationParent $claudeSkillParent
    $stages.Add($claudeStage)
    $codexStage = New-StagedSkill -SkillSource $skillSource -DestinationParent $codexSkillParent
    $stages.Add($codexStage)
    $commandStage = Join-Path $claudeCommandParent (".ultra-loop.command.stage-" + [guid]::NewGuid().ToString("N"))
    Copy-Item -LiteralPath $commandSource -Destination $commandStage -Force
    if (-not (Test-Path -LiteralPath $commandStage -PathType Leaf)) {
        throw "Failed to stage command shim: $commandStage"
    }

    foreach ($pair in @(
            @{ Stage = $claudeStage; Destination = $claudeSkillDestination },
            @{ Stage = $codexStage; Destination = $codexSkillDestination }
        )) {
        if (Test-Path -LiteralPath $pair.Destination) {
            $backup = Get-BackupPath -Destination $pair.Destination
            Move-Item -LiteralPath $pair.Destination -Destination $backup
            Write-Host "Backed up existing skill to: $backup"
        }
        Move-Item -LiteralPath $pair.Stage -Destination $pair.Destination
        [void]$stages.Remove($pair.Stage)
    }
    Copy-Item -LiteralPath $commandStage -Destination $commandDestination -Force
    Remove-Item -LiteralPath $commandStage -Force
    $commandStage = $null
}
finally {
    foreach ($stage in @($stages)) {
        if ($stage -and (Test-Path -LiteralPath $stage)) {
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
    }
    if ($commandStage -and (Test-Path -LiteralPath $commandStage)) {
        Remove-Item -LiteralPath $commandStage -Force
    }
}

Write-Host "Installed Claude skill: $claudeSkillDestination"
Write-Host "Installed Claude command: $commandDestination"
Write-Host "Installed Codex skill: $codexSkillDestination"
Write-Host "Invoke with Claude: /ultra-loop"
Write-Host "Invoke with Codex: use the ultra-loop skill from `$CODEX_HOME/skills."
