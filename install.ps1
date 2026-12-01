param(
    [Parameter(Mandatory)]
    [ValidateSet('Codex', 'WorkBuddy', 'Doubao')]
    [string]$Client,
    [string]$Workspace = (Get-Location).Path,
    [string]$PackagePath,
    [string]$RepositoryUrl,
    [string]$ProjectSkillPath
)

$ErrorActionPreference = 'Stop'
$geoWorkspace = (Get-Item -LiteralPath $Workspace -Force).FullName
if (-not (Test-Path -LiteralPath $geoWorkspace -PathType Container)) {
    throw 'Select the Windows workspace that should contain the GEO Query skills.'
}
$geoWorkspacePrefix = $geoWorkspace.TrimEnd('\') + '\'

function Workspace-Path([string]$relative) {
    if ([IO.Path]::IsPathRooted($relative)) {
        throw 'Skill paths must be relative to the workspace.'
    }
    $target = [IO.Path]::GetFullPath((Join-Path $geoWorkspace $relative))
    if (-not $target.StartsWith($geoWorkspacePrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'The install target must be inside the workspace.'
    }
    for ($parent = $target; $parent.StartsWith($geoWorkspacePrefix, [StringComparison]::OrdinalIgnoreCase); $parent = Split-Path -Parent $parent) {
        if (Test-Path -LiteralPath $parent) {
            $entry = Get-Item -LiteralPath $parent -Force
            if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "The install target may not use a junction or symlink: $parent"
            }
        }
    }
    return $target
}

if (-not $ProjectSkillPath) {
    $ProjectSkillPath = switch ($Client) {
        'Codex' { '.agents\skills' }
        'WorkBuddy' { '.codebuddy\skills' }
        'Doubao' { throw 'Specify the workspace-only skill path verified for this Doubao Work version using -ProjectSkillPath.' }
    }
}
$geoTarget = Workspace-Path $ProjectSkillPath
$geoLocal = Workspace-Path '.geo-query'
New-Item -ItemType Directory -Path $geoLocal -Force | Out-Null
$geoInstallFile = Join-Path $geoLocal 'install.json'
$geoLockPath = Join-Path $geoLocal 'install.lock'
$geoInstallLock = [IO.File]::Open($geoLockPath, 'OpenOrCreate', 'ReadWrite', 'None')
$geoStagingDir = Join-Path $geoLocal ('staging-' + [guid]::NewGuid().ToString('N'))

try {
    New-Item -ItemType Directory -Path $geoStagingDir | Out-Null
    $geoAsset = 'geo-query-windows-x64.zip'
    if (-not $PackagePath) {
        $geoBuiltPackage = Join-Path $PSScriptRoot ('.work\' + $geoAsset)
        if (Test-Path -LiteralPath $geoBuiltPackage -PathType Leaf) {
            $PackagePath = $geoBuiltPackage
        } else {
            if (-not $RepositoryUrl) {
                $RepositoryUrl = & git -C $PSScriptRoot config --get remote.origin.url
            }
            if ($RepositoryUrl -notmatch '^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$') {
                throw 'Specify the public HTTPS GitHub repository URL or a local release zip.'
            }
            $geoRelease = 'https://github.com/' + $Matches[1] + '/' + $Matches[2] + '/releases/latest/download/'
            $PackagePath = Join-Path $geoStagingDir $geoAsset
            Invoke-WebRequest -UseBasicParsing -Uri ($geoRelease + $geoAsset) -OutFile $PackagePath
            Invoke-WebRequest -UseBasicParsing -Uri ($geoRelease + $geoAsset + '.sha256') -OutFile "$PackagePath.sha256"
        }
    }

    $geoPackage = (Get-Item -LiteralPath $PackagePath).FullName
    $geoHash = (Get-FileHash -LiteralPath $geoPackage -Algorithm SHA256).Hash.ToLowerInvariant()
    $geoExpected = ((Get-Content -LiteralPath "$geoPackage.sha256" -Raw).Trim() -split '\s+')[0]
    if ($geoExpected -ne $geoHash) {
        throw 'The release archive SHA-256 checksum does not match.'
    }
    Expand-Archive -LiteralPath $geoPackage -DestinationPath $geoStagingDir

    $geoSkillNames = @('geo-query', 'geo-query-config', 'geo-query-report')
    $geoVersionRelative = Join-Path 'versions' $geoHash
    $geoBinRelative = Join-Path $geoVersionRelative 'bin\geo-query.exe'
    $geoVersionDirectory = Workspace-Path (Join-Path '.geo-query' $geoVersionRelative)
    $geoManagedMarker = '.geo-query-installed'
    $geoSkillTargets = @($geoTarget)
    if (Test-Path -LiteralPath $geoInstallFile -PathType Leaf) {
        $geoPrevious = Get-Content -LiteralPath $geoInstallFile -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($geoRelative in $geoPrevious.skill_paths) {
            $geoPath = Workspace-Path $geoRelative
            if ($geoPath -notin $geoSkillTargets) {
                $geoSkillTargets += $geoPath
            }
        }
    }
    foreach ($geoSkillName in $geoSkillNames) {
        $geoBundledSkill = Join-Path $geoStagingDir "skills\$geoSkillName\SKILL.md"
        if (-not (Test-Path -LiteralPath $geoBundledSkill -PathType Leaf)) {
            throw "The release archive is missing $geoSkillName."
        }
        foreach ($geoSkillTarget in $geoSkillTargets) {
            $geoRelative = (Join-Path $geoSkillTarget $geoSkillName).Substring($geoWorkspacePrefix.Length)
            $geoDestination = Workspace-Path $geoRelative
            if ((Test-Path -LiteralPath $geoDestination) -and
                -not (Test-Path -LiteralPath (Join-Path $geoDestination $geoManagedMarker) -PathType Leaf)) {
                throw "An existing skill with this name is already present: $geoDestination"
            }
        }
    }

    $geoDone = Join-Path $geoVersionDirectory 'ready'
    if (-not (Test-Path -LiteralPath $geoDone -PathType Leaf)) {
        New-Item -ItemType Directory -Path $geoVersionDirectory -Force | Out-Null
        Copy-Item -LiteralPath (Join-Path $geoStagingDir 'bin') -Destination $geoVersionDirectory -Recurse -Force
        if (-not (Test-Path -LiteralPath (Join-Path $geoLocal $geoBinRelative) -PathType Leaf)) {
            throw 'The release archive is missing the Windows executable.'
        }
        New-Item -ItemType File -Path $geoDone | Out-Null
    }
    Copy-Item -LiteralPath (Join-Path $geoStagingDir 'run.ps1') -Destination (Join-Path $geoLocal 'run.ps1') -Force
    foreach ($geoSkillTarget in $geoSkillTargets) {
        foreach ($geoSkillName in $geoSkillNames) {
            $geoDestination = Join-Path $geoSkillTarget $geoSkillName
            New-Item -ItemType Directory -Path $geoDestination -Force | Out-Null
            New-Item -ItemType File -Path (Join-Path $geoDestination $geoManagedMarker) -Force | Out-Null
            foreach ($geoItem in (Get-ChildItem -LiteralPath (Join-Path $geoStagingDir "skills\$geoSkillName"))) {
                Copy-Item -LiteralPath $geoItem.FullName -Destination $geoDestination -Recurse -Force
            }
        }
    }

    $geoManifest = @{
        executable = $geoBinRelative
        sha256 = $geoHash
        skill_paths = @($geoSkillTargets | ForEach-Object { $_.Substring($geoWorkspacePrefix.Length) })
    } | ConvertTo-Json -Depth 3
    $geoNewManifest = Join-Path $geoStagingDir 'install.json'
    [IO.File]::WriteAllText($geoNewManifest, $geoManifest, [Text.UTF8Encoding]::new($false))
    if (Test-Path -LiteralPath $geoInstallFile -PathType Leaf) {
        [IO.File]::Replace($geoNewManifest, $geoInstallFile, (Join-Path $geoStagingDir 'previous-install.json'))
    } else {
        [IO.File]::Move($geoNewManifest, $geoInstallFile)
    }
    Write-Output "Installed GEO Query for $Client in $geoWorkspace"
    Write-Output (Join-Path $geoLocal 'run.ps1')
} finally {
    $geoInstallLock.Dispose()
    $geoExpectedStaging = Join-Path $geoLocal 'staging-'
    if ($geoStagingDir.StartsWith($geoExpectedStaging, [StringComparison]::OrdinalIgnoreCase) -and
        (Test-Path -LiteralPath $geoStagingDir -PathType Container)) {
        Remove-Item -LiteralPath $geoStagingDir -Recurse -Force
    }
}
