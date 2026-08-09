[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$SourceRoot,
    [string]$ClaudeConfigDir = (Join-Path $HOME ".claude"),
    [string]$CodexHome = $(if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME ".codex" }),
    [string]$HermesHome = "",
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw "install.ps1 is supported only on Windows; use install.sh on macOS/Linux."
}

$script:ValidatorPath = Join-Path (Join-Path $PSScriptRoot "tools") "validate_package.py"
$script:PythonExecutable = $null
$script:PythonPrefix = @()

function Initialize-Python {
    foreach ($candidate in @("python", "python3", "py")) {
        $command = Get-Command $candidate -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($command) {
            $script:PythonExecutable = $command.Source
            $script:PythonPrefix = if ($candidate -eq "py") { @("-3") } else { @() }
            $versionArguments = @($script:PythonPrefix) + @(
                "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
            )
            & $script:PythonExecutable @versionArguments | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "Python 3.11 or newer is required to validate the Ultra Loop package safely."
            }
            return
        }
    }
    throw "Python 3.11 or newer is required to validate the Ultra Loop package safely."
}

function Invoke-PackageValidator {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    $invokeArguments = @($script:PythonPrefix) + @("-B", $script:ValidatorPath) + $Arguments
    $output = & $script:PythonExecutable @invokeArguments 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw (($output | ForEach-Object { $_.ToString() }) -join [Environment]::NewLine)
    }
    return @($output | ForEach-Object { $_.ToString() })
}

function Resolve-ExistingFileSystemDirectory {
    param([Parameter(Mandatory = $true)][string]$Path, [switch]$Recursive)
    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw "Path must not be empty."
    }
    $location = Get-Location
    $candidate = if ([System.IO.Path]::IsPathRooted($Path)) {
        $Path
    } else {
        if ($location.Provider.Name -ne "FileSystem") {
            throw "Relative paths require a FileSystem current location: $Path"
        }
        Join-Path $location.ProviderPath $Path
    }
    $candidate = [System.IO.Path]::GetFullPath($candidate)
    $arguments = @("safe-path", $candidate, "--directory")
    if ($Recursive) { $arguments += "--recursive" }
    $output = Invoke-PackageValidator -Arguments $arguments
    return @($output)[-1]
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
    $output = Invoke-PackageValidator -Arguments @("safe-path", $candidate, "--allow-missing")
    return @($output)[-1]
}

function Get-PathIdentity {
    param([Parameter(Mandatory = $true)][string]$Path)
    $output = Invoke-PackageValidator -Arguments @("identity", $Path)
    return @($output)[-1]
}

function Get-PackageDigest {
    param(
        [Parameter(Mandatory = $true)][string]$SkillPath,
        [Parameter(Mandatory = $true)][string]$CommandPath
    )
    $output = Invoke-PackageValidator -Arguments @(
        "validate", "--skill-root", $SkillPath, "--command-shim", $CommandPath
    )
    $lastLine = @($output)[-1]
    if ($lastLine -notmatch '^Package is valid: (sha256:[0-9a-f]{64})$') {
        throw "Package validator did not return a canonical digest."
    }
    return $Matches[1]
}

function Assert-PackageDigest {
    param(
        [Parameter(Mandatory = $true)][string]$SkillPath,
        [Parameter(Mandatory = $true)][string]$CommandPath,
        [Parameter(Mandatory = $true)][string]$Expected,
        [Parameter(Mandatory = $true)][string]$Purpose
    )
    $actual = Get-PackageDigest -SkillPath $SkillPath -CommandPath $CommandPath
    if ($actual -ne $Expected) {
        throw "Package digest changed for $Purpose`: expected $Expected, found $actual"
    }
}

function Assert-PathIdentity {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Expected,
        [Parameter(Mandatory = $true)][string]$Purpose
    )
    $actual = Get-PathIdentity -Path $Path
    if ($actual -ne $Expected) {
        throw "Filesystem identity changed for $Purpose`: $Path"
    }
}

function Test-PathOverlap {
    param([Parameter(Mandatory = $true)][string]$First, [Parameter(Mandatory = $true)][string]$Second)
    $firstPath = [System.IO.Path]::GetFullPath($First).TrimEnd('\', '/')
    $secondPath = [System.IO.Path]::GetFullPath($Second).TrimEnd('\', '/')
    if ([string]::Equals($firstPath, $secondPath, [StringComparison]::OrdinalIgnoreCase)) {
        return $true
    }
    $firstPrefix = $firstPath + [System.IO.Path]::DirectorySeparatorChar
    $secondPrefix = $secondPath + [System.IO.Path]::DirectorySeparatorChar
    return $firstPath.StartsWith($secondPrefix, [StringComparison]::OrdinalIgnoreCase) -or
        $secondPath.StartsWith($firstPrefix, [StringComparison]::OrdinalIgnoreCase)
}

function Assert-DisjointPaths {
    param([Parameter(Mandatory = $true)][string]$Source, [Parameter(Mandatory = $true)][string[]]$Destinations)
    foreach ($destination in $Destinations) {
        if (Test-PathOverlap -First $Source -Second $destination) {
            throw "Source and destination paths overlap: $Source ; $destination"
        }
    }
    for ($left = 0; $left -lt $Destinations.Count; $left++) {
        for ($right = $left + 1; $right -lt $Destinations.Count; $right++) {
            if (Test-PathOverlap -First $Destinations[$left] -Second $Destinations[$right]) {
                throw "Promotion targets overlap: $($Destinations[$left]) ; $($Destinations[$right])"
            }
        }
    }
}

function New-TrackedDirectory {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][AllowEmptyCollection()][System.Collections.Generic.List[object]]$CreatedParents
    )
    $missing = [System.Collections.Generic.List[string]]::new()
    $probe = $Path
    while (-not (Test-Path -LiteralPath $probe)) {
        $missing.Insert(0, $probe)
        $parent = Split-Path -Path $probe -Parent
        if ([string]::IsNullOrEmpty($parent) -or $parent -eq $probe) {
            throw "Destination parent cannot be resolved: $Path"
        }
        $probe = $parent
    }
    $safe = Invoke-PackageValidator -Arguments @("safe-path", $probe, "--directory")
    $null = $safe
    foreach ($directory in $missing) {
        New-Item -ItemType Directory -Path $directory | Out-Null
        $CreatedParents.Add([pscustomobject]@{
            Path = $directory
            Identity = Get-PathIdentity -Path $directory
        })
    }
}

function Remove-CreatedParents {
    param([Parameter(Mandatory = $true)][AllowEmptyCollection()][System.Collections.Generic.List[object]]$CreatedParents)
    for ($index = $CreatedParents.Count - 1; $index -ge 0; $index--) {
        $record = $CreatedParents[$index]
        if (-not (Test-Path -LiteralPath $record.Path -PathType Container)) { continue }
        try {
            Assert-PathIdentity -Path $record.Path -Expected $record.Identity -Purpose "installer-created parent"
            [System.IO.Directory]::Delete($record.Path, $false)
        }
        catch [System.IO.IOException] {
            # Preserve non-empty parents and concurrently populated directories.
        }
        catch {
            Write-Warning "Preserving installer parent whose identity changed: $($record.Path)"
        }
    }
}

function New-StagedDirectory {
    param([Parameter(Mandatory = $true)][string]$DestinationParent)
    $path = Join-Path $DestinationParent (".ultra-loop.stage-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $path | Out-Null
    return [pscustomobject]@{ Path = $path; Identity = Get-PathIdentity -Path $path; Digest = $null }
}

function New-StagedFile {
    param([Parameter(Mandatory = $true)][string]$DestinationParent)
    $path = Join-Path $DestinationParent (".ultra-loop.command.stage-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType File -Path $path | Out-Null
    return [pscustomobject]@{ Path = $path; Identity = Get-PathIdentity -Path $path; Digest = $null }
}

function Copy-SkillToStage {
    param([Parameter(Mandatory = $true)][string]$SkillSource, [Parameter(Mandatory = $true)][object]$Stage)
    foreach ($item in Get-ChildItem -LiteralPath $SkillSource -Force) {
        Copy-Item -LiteralPath $item.FullName -Destination $Stage.Path -Recurse -Force
    }
    $Stage.Identity = Get-PathIdentity -Path $Stage.Path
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
        [Parameter(Mandatory = $true)][object]$Stage,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][object]$ParentRecord,
        [Parameter(Mandatory = $true)][string]$SourcePath,
        [Parameter(Mandatory = $true)][string]$SourceIdentity,
        [Parameter(Mandatory = $true)][AllowEmptyCollection()][System.Collections.Generic.List[object]]$Promotions,
        [Parameter(Mandatory = $true)][System.Collections.Generic.List[object]]$Stages
    )
    Assert-PathIdentity -Path $SourcePath -Expected $SourceIdentity -Purpose "source root"
    Assert-PathIdentity -Path $ParentRecord.Path -Expected $ParentRecord.Identity -Purpose "destination parent"
    Assert-PathIdentity -Path $Stage.Path -Expected $Stage.Identity -Purpose "staged item"
    $record = [pscustomobject]@{
        Destination = $Destination
        Backup = $null
        BackupCreated = $false
        BackupIdentity = $null
        Promoted = $false
        PromotedIdentity = $null
    }
    $Promotions.Add($record)
    if (Test-Path -LiteralPath $Destination) {
        $safe = Invoke-PackageValidator -Arguments @("safe-path", $Destination)
        $null = $safe
        $destinationIdentity = Get-PathIdentity -Path $Destination
        $record.Backup = Get-BackupPath -Destination $Destination
        Assert-PathIdentity -Path $Destination -Expected $destinationIdentity -Purpose "existing destination"
        Move-Item -LiteralPath $Destination -Destination $record.Backup
        $record.BackupCreated = $true
        $record.BackupIdentity = $destinationIdentity
        Write-Host "Backed up existing item to: $($record.Backup)"
    }
    Assert-PathIdentity -Path $SourcePath -Expected $SourceIdentity -Purpose "source root"
    Assert-PathIdentity -Path $ParentRecord.Path -Expected $ParentRecord.Identity -Purpose "destination parent"
    Assert-PathIdentity -Path $Stage.Path -Expected $Stage.Identity -Purpose "staged item"
    if (Test-Path -LiteralPath $Destination) {
        throw "Destination appeared concurrently before promotion: $Destination"
    }
    Move-Item -LiteralPath $Stage.Path -Destination $Destination
    $record.Promoted = $true
    $record.PromotedIdentity = Get-PathIdentity -Path $Destination
    [void]$Stages.Remove($Stage)
    Assert-PathIdentity -Path $Destination -Expected $Stage.Identity -Purpose "promoted item"
}

function Restore-Promotions {
    param([Parameter(Mandatory = $true)][AllowEmptyCollection()][System.Collections.Generic.List[object]]$Promotions)
    for ($index = $Promotions.Count - 1; $index -ge 0; $index--) {
        $record = $Promotions[$index]
        if ($record.Promoted -and (Test-Path -LiteralPath $record.Destination)) {
            $currentIdentity = $null
            try { $currentIdentity = Get-PathIdentity -Path $record.Destination } catch { }
            if ($currentIdentity -eq $record.PromotedIdentity) {
                Remove-Item -LiteralPath $record.Destination -Recurse -Force
            } else {
                Write-Warning "Preserving concurrently replaced destination: $($record.Destination)"
            }
        }
        if ($record.BackupCreated -and -not (Test-Path -LiteralPath $record.Destination) -and (Test-Path -LiteralPath $record.Backup)) {
            try {
                Assert-PathIdentity -Path $record.Backup -Expected $record.BackupIdentity -Purpose "backup"
                Move-Item -LiteralPath $record.Backup -Destination $record.Destination
            } catch {
                Write-Warning "Could not safely restore backup $($record.Backup): $($_.Exception.Message)"
            }
        }
    }
}

Initialize-Python
if (-not (Test-Path -LiteralPath $script:ValidatorPath -PathType Leaf)) {
    throw "Packaged validator is missing: $script:ValidatorPath"
}
if ([string]::IsNullOrWhiteSpace($SourceRoot)) {
    $SourceRoot = $PSScriptRoot
}
$sourceRootPath = Resolve-ExistingFileSystemDirectory -Path $SourceRoot -Recursive
$sourceIdentity = Get-PathIdentity -Path $sourceRootPath
$skillSource = Join-Path (Join-Path $sourceRootPath "skills") "ultra-loop"
$commandSource = Join-Path (Join-Path $sourceRootPath "commands") "ultra-loop.md"
$sourceDigest = Get-PackageDigest -SkillPath $skillSource -CommandPath $commandSource

$claudeRoot = Resolve-FileSystemTargetPath -Path $ClaudeConfigDir
$codexRoot = Resolve-FileSystemTargetPath -Path $CodexHome
$claudeSkillParent = Join-Path $claudeRoot "skills"
$codexSkillParent = Join-Path $codexRoot "skills"
$claudeCommandParent = Join-Path $claudeRoot "commands"
$claudeSkillDestination = Join-Path $claudeSkillParent "ultra-loop"
$codexSkillDestination = Join-Path $codexSkillParent "ultra-loop"
$commandDestination = Join-Path $claudeCommandParent "ultra-loop.md"
$hermesRoot = $null
$hermesSkillParent = $null
$hermesSkillDestination = $null
$installHermes = -not [string]::IsNullOrWhiteSpace($HermesHome)
if ($installHermes) {
    $hermesRoot = Resolve-FileSystemTargetPath -Path $HermesHome
    $hermesSkillParent = Join-Path $hermesRoot "skills"
    $hermesSkillDestination = Join-Path $hermesSkillParent "ultra-loop"
}
$destinations = @($claudeSkillDestination, $codexSkillDestination, $commandDestination)
if ($installHermes) {
    $destinations += $hermesSkillDestination
}
Assert-DisjointPaths -Source $sourceRootPath -Destinations $destinations

if ($DryRun) {
    Write-Host "Dry run: source package passed semantic validation."
    Write-Host "Dry run: would install $skillSource to $claudeSkillDestination and $codexSkillDestination"
    Write-Host "Dry run: would promote staged command to $commandDestination"
    if ($installHermes) {
        Write-Host "Dry run: would install $skillSource to $hermesSkillDestination"
    }
    foreach ($destination in $destinations) {
        if (Test-Path -LiteralPath $destination) {
            Write-Host "Dry run: would back up $destination to $(Get-BackupPath -Destination $destination)"
        }
    }
    Write-Host 'Invoke with Claude: /ultra-loop'
    Write-Host 'Invoke with Codex: $ultra-loop <task>'
    if ($installHermes) {
        Write-Host 'Invoke with Hermes: ask for ultra-loop by name (explicit invocation)'
    }
    return
}

if (-not $PSCmdlet.ShouldProcess($sourceRootPath, "Install ultra-loop for Claude and Codex")) {
    return
}

$stages = [System.Collections.Generic.List[object]]::new()
$promotions = [System.Collections.Generic.List[object]]::new()
$createdParents = [System.Collections.Generic.List[object]]::new()
$parentRecords = @{}
$succeeded = $false
try {
    $parents = @($claudeSkillParent, $codexSkillParent, $claudeCommandParent)
    if ($installHermes) {
        $parents += $hermesSkillParent
    }
    foreach ($parent in $parents) {
        if (-not $parentRecords.ContainsKey($parent)) {
            New-TrackedDirectory -Path $parent -CreatedParents $createdParents
            $parentRecords[$parent] = [pscustomobject]@{
                Path = $parent
                Identity = Get-PathIdentity -Path $parent
            }
        }
    }
    $claudeStage = New-StagedDirectory -DestinationParent $claudeSkillParent
    $stages.Add($claudeStage)
    Copy-SkillToStage -SkillSource $skillSource -Stage $claudeStage
    $codexStage = New-StagedDirectory -DestinationParent $codexSkillParent
    $stages.Add($codexStage)
    Copy-SkillToStage -SkillSource $skillSource -Stage $codexStage
    $commandStage = New-StagedFile -DestinationParent $claudeCommandParent
    $stages.Add($commandStage)
    Copy-Item -LiteralPath $commandSource -Destination $commandStage.Path -Force
    $commandStage.Identity = Get-PathIdentity -Path $commandStage.Path
    $hermesStage = $null
    if ($installHermes) {
        $hermesStage = New-StagedDirectory -DestinationParent $hermesSkillParent
        $stages.Add($hermesStage)
        Copy-SkillToStage -SkillSource $skillSource -Stage $hermesStage
    }

    $claudeStage.Digest = Get-PackageDigest -SkillPath $claudeStage.Path -CommandPath $commandStage.Path
    $codexStage.Digest = Get-PackageDigest -SkillPath $codexStage.Path -CommandPath $commandStage.Path
    if ($claudeStage.Digest -ne $sourceDigest -or $codexStage.Digest -ne $sourceDigest) {
        throw "A staged package digest does not match the validated source package."
    }
    if ($installHermes) {
        $hermesStage.Digest = Get-PackageDigest -SkillPath $hermesStage.Path -CommandPath $commandStage.Path
        if ($hermesStage.Digest -ne $sourceDigest) {
            throw "A staged package digest does not match the validated source package."
        }
    }

    Assert-PackageDigest -SkillPath $claudeStage.Path -CommandPath $commandStage.Path -Expected $claudeStage.Digest -Purpose "Claude staged package before promotion"
    Promote-StagedItem -Stage $claudeStage -Destination $claudeSkillDestination -ParentRecord $parentRecords[$claudeSkillParent] -SourcePath $sourceRootPath -SourceIdentity $sourceIdentity -Promotions $promotions -Stages $stages
    Assert-PackageDigest -SkillPath $claudeSkillDestination -CommandPath $commandStage.Path -Expected $claudeStage.Digest -Purpose "installed Claude skill after promotion"

    Assert-PackageDigest -SkillPath $codexStage.Path -CommandPath $commandStage.Path -Expected $codexStage.Digest -Purpose "Codex staged package before promotion"
    Promote-StagedItem -Stage $codexStage -Destination $codexSkillDestination -ParentRecord $parentRecords[$codexSkillParent] -SourcePath $sourceRootPath -SourceIdentity $sourceIdentity -Promotions $promotions -Stages $stages
    Assert-PackageDigest -SkillPath $codexSkillDestination -CommandPath $commandStage.Path -Expected $codexStage.Digest -Purpose "installed Codex skill after promotion"

    if ($installHermes) {
        Assert-PackageDigest -SkillPath $hermesStage.Path -CommandPath $commandStage.Path -Expected $hermesStage.Digest -Purpose "Hermes staged package before promotion"
        Promote-StagedItem -Stage $hermesStage -Destination $hermesSkillDestination -ParentRecord $parentRecords[$hermesSkillParent] -SourcePath $sourceRootPath -SourceIdentity $sourceIdentity -Promotions $promotions -Stages $stages
        Assert-PackageDigest -SkillPath $hermesSkillDestination -CommandPath $commandStage.Path -Expected $hermesStage.Digest -Purpose "installed Hermes skill after promotion"
    }

    Assert-PackageDigest -SkillPath $claudeSkillDestination -CommandPath $commandStage.Path -Expected $claudeStage.Digest -Purpose "Claude package before command promotion"
    Assert-PackageDigest -SkillPath $codexSkillDestination -CommandPath $commandStage.Path -Expected $codexStage.Digest -Purpose "Codex package before command promotion"
    if ($installHermes) {
        Assert-PackageDigest -SkillPath $hermesSkillDestination -CommandPath $commandStage.Path -Expected $hermesStage.Digest -Purpose "Hermes package before command promotion"
    }
    Promote-StagedItem -Stage $commandStage -Destination $commandDestination -ParentRecord $parentRecords[$claudeCommandParent] -SourcePath $sourceRootPath -SourceIdentity $sourceIdentity -Promotions $promotions -Stages $stages
    Assert-PackageDigest -SkillPath $claudeSkillDestination -CommandPath $commandDestination -Expected $claudeStage.Digest -Purpose "final installed Claude package"
    Assert-PackageDigest -SkillPath $codexSkillDestination -CommandPath $commandDestination -Expected $codexStage.Digest -Purpose "final installed Codex package"
    if ($installHermes) {
        Assert-PackageDigest -SkillPath $hermesSkillDestination -CommandPath $commandDestination -Expected $hermesStage.Digest -Purpose "final installed Hermes package"
    }
    $succeeded = $true
}
catch {
    Restore-Promotions -Promotions $promotions
    throw
}
finally {
    foreach ($stage in @($stages)) {
        if ($stage -and (Test-Path -LiteralPath $stage.Path)) {
            $currentIdentity = $null
            try { $currentIdentity = Get-PathIdentity -Path $stage.Path } catch { }
            if ($currentIdentity -eq $stage.Identity) {
                Remove-Item -LiteralPath $stage.Path -Recurse -Force
            } else {
                Write-Warning "Preserving stage whose identity changed: $($stage.Path)"
            }
        }
    }
    if (-not $succeeded) {
        Remove-CreatedParents -CreatedParents $createdParents
    }
}

Write-Host "Installed Claude skill: $claudeSkillDestination"
Write-Host "Installed Claude command: $commandDestination"
Write-Host "Installed Codex skill: $codexSkillDestination"
if ($installHermes) {
    Write-Host "Installed Hermes skill: $hermesSkillDestination"
}
Write-Host 'Invoke with Claude: /ultra-loop'
Write-Host 'Invoke with Codex: $ultra-loop <task>'
if ($installHermes) {
    Write-Host 'Invoke with Hermes: ask for ultra-loop by name (explicit invocation)'
}
