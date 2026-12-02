param(
    [string]$Python,
    [string]$OutputDirectory
)

$ErrorActionPreference = 'Stop'
$geoRoot = Split-Path -Parent $PSScriptRoot
if (-not $Python) {
    $Python = Join-Path $geoRoot '.venv\Scripts\python.exe'
}
if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path $geoRoot '.work'
}
$geoPlatform = & $Python -c "import sysconfig; print(sysconfig.get_platform())"
if ($LASTEXITCODE -ne 0 -or $geoPlatform -ne 'win-amd64') {
    throw 'Use a Windows x64 Python environment to build the GEO Query release.'
}

$geoBuildDirectory = Join-Path $geoRoot ('.work\build-' + [guid]::NewGuid().ToString('N'))
$geoBinaryDirectory = Join-Path $geoBuildDirectory 'dist'
$geoPackageDirectory = Join-Path $geoBuildDirectory 'package'
$geoSourceDirectory = Join-Path $geoRoot 'src'
$geoWebDirectory = Join-Path $geoSourceDirectory 'geo_query\web'
$geoReportsDirectory = Join-Path $geoSourceDirectory 'geo_query\reports'
New-Item -ItemType Directory -Path $geoPackageDirectory -Force | Out-Null
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null

$geoInstallerArgs = @(
    '-m', 'PyInstaller',
    '--noconfirm', '--onedir', '--console', '--name', 'geo-query',
    '--paths', $geoSourceDirectory,
    '--distpath', $geoBinaryDirectory,
    '--workpath', (Join-Path $geoBuildDirectory 'work'),
    '--specpath', $geoBuildDirectory,
    '--add-data', "$($geoWebDirectory):geo_query/web",
    '--add-data', "$($geoReportsDirectory):geo_query/reports",
    '--collect-data', 'tldextract',
    '--collect-data', 'tzdata',
    '--hidden-import', 'win32timezone',
    (Join-Path $geoSourceDirectory 'geo_query\__main__.py')
)
& $Python @geoInstallerArgs
if ($LASTEXITCODE -ne 0) {
    throw 'The GEO Query executable could not be built.'
}

$geoProgramDirectory = Join-Path $geoBinaryDirectory 'geo-query'
& (Join-Path $geoProgramDirectory 'geo-query.exe') --workspace $geoRoot status
if ($LASTEXITCODE -ne 0) {
    throw 'The packaged executable failed its startup check.'
}

Copy-Item -LiteralPath $geoProgramDirectory -Destination (Join-Path $geoPackageDirectory 'bin') -Recurse
Copy-Item -LiteralPath (Join-Path $geoRoot 'skills') -Destination $geoPackageDirectory -Recurse
Copy-Item -LiteralPath (Join-Path $geoRoot 'scripts\run.ps1') -Destination $geoPackageDirectory

$geoPackage = Join-Path $OutputDirectory 'geo-query-windows-x64.zip'
$geoFiles = Get-ChildItem -LiteralPath $geoPackageDirectory | Select-Object -ExpandProperty FullName
Compress-Archive -LiteralPath $geoFiles -DestinationPath $geoPackage -Force
$geoDigest = (Get-FileHash -LiteralPath $geoPackage -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -LiteralPath "$geoPackage.sha256" -Value "$geoDigest  geo-query-windows-x64.zip" -Encoding Ascii
Write-Output $geoPackage
