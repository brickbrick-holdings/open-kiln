[CmdletBinding()]
param(
    [switch]$SkipInstall,
    [switch]$SidecarOnly,
    [switch]$ReuseSidecar,
    [switch]$Dev,
    [string]$Bundles
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python -ErrorAction Stop).Source }
$arguments = @((Join-Path $PSScriptRoot 'build_desktop.py'))
if ($SkipInstall) { $arguments += '--skip-install' }
if ($SidecarOnly) { $arguments += '--sidecar-only' }
if ($ReuseSidecar) { $arguments += '--reuse-sidecar' }
if ($Dev) { $arguments += '--dev' }
if ($Bundles) { $arguments += @('--bundles', $Bundles) }
Push-Location $repo
try {
    & $python @arguments
    if ($LASTEXITCODE -ne 0) { throw "Desktop build exited with code $LASTEXITCODE" }
} finally { Pop-Location }
