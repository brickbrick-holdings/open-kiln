[CmdletBinding()]
param([int]$Port = 8000, [int]$WebPort = 5173, [string]$DataDir)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Create .venv and install packages/engine first. See README.md.' }
$arguments = @((Join-Path $PSScriptRoot 'dev.py'), '--port', "$Port", '--web-port', "$WebPort")
if ($DataDir) { $arguments += @('--data-dir', $DataDir) }
Push-Location $repo
try {
    & $python @arguments
    if ($LASTEXITCODE -ne 0) { throw "Development runner exited with code $LASTEXITCODE" }
} finally { Pop-Location }
