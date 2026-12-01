$ErrorActionPreference = 'Stop'
$geoWorkspace = Split-Path -Parent $PSScriptRoot
$geoCurrent = (Get-Location).ProviderPath
$geoPrefix = $geoWorkspace.TrimEnd('\') + '\'
if ($geoCurrent -ne $geoWorkspace -and -not $geoCurrent.StartsWith($geoPrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Run GEO Query from its installation workspace.'
}
if ($args -match '^--workspace(?:=|$)') {
    throw 'The installed GEO Query entry uses its own workspace.'
}
$geoInstallFile = Join-Path $PSScriptRoot 'install.json'
$geoInstall = Get-Content -LiteralPath $geoInstallFile -Raw -Encoding UTF8 | ConvertFrom-Json
$geoProgram = Join-Path $PSScriptRoot $geoInstall.executable
if (-not (Test-Path -LiteralPath $geoProgram -PathType Leaf)) {
    throw 'GEO Query executable is missing. Run the workspace installer again.'
}
& $geoProgram --workspace $geoWorkspace @args
exit $LASTEXITCODE
