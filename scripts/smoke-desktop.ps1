[CmdletBinding()]
param([string]$Executable, [switch]$IsolateRuntimePath)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if (-not $Executable) { $Executable = Join-Path $repo 'apps\desktop\src-tauri\target\release\open-kiln-desktop.exe' }
$Executable = (Resolve-Path -LiteralPath $Executable).Path
$existing = @(Get-Process -Name 'open-kiln-desktop' -ErrorAction SilentlyContinue)
if ($existing.Count -gt 0) { throw 'Close the existing Open Kiln window before running the isolated lifecycle check.' }
$application = $null
$engineProcesses = @()
$record = [ordered]@{
    checked_at = [DateTime]::UtcNow.ToString('o')
    executable = $Executable
    executable_sha256 = (Get-FileHash -LiteralPath $Executable -Algorithm SHA256).Hash.ToLowerInvariant()
    runtime_path_isolated = $IsolateRuntimePath.IsPresent
}
$originalRuntimePath = $env:PATH
try {
    if ($IsolateRuntimePath) { $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot" }
    $application = Start-Process -FilePath $Executable -WindowStyle Hidden -PassThru
    $record.application_pid = $application.Id
    $deadline = [DateTime]::UtcNow.AddSeconds(80)
    do {
        $application.Refresh()
        if ($application.HasExited) { throw "Desktop exited before engine readiness (exit $($application.ExitCode))." }
        $engineProcesses = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($application.Id)" | Where-Object { $_.Name -eq 'open-kiln-engine.exe' })
        if ($engineProcesses.Count -gt 0) { break }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $deadline)
    if ($engineProcesses.Count -ne 1) { throw 'Desktop did not launch exactly one bundled engine parent.' }
    $match = [regex]::Match($engineProcesses[0].CommandLine, '--port\s+([0-9]+)')
    if (-not $match.Success) { throw 'Cannot locate the engine port in its command line.' }
    $port = [int]$match.Groups[1].Value
    $record.engine_parent_pid = $engineProcesses[0].ProcessId
    $record.loopback_port = $port
    $dataMatch = [regex]::Match($engineProcesses[0].CommandLine, '--data-dir\s+(?:"([^"]+)"|(\S+))')
    if (-not $dataMatch.Success) { throw 'Engine did not receive its application data path.' }
    $dataPath = if ($dataMatch.Groups[1].Success) { $dataMatch.Groups[1].Value } else { $dataMatch.Groups[2].Value }
    $expectedDataPath = Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'com.brickbrick.openkiln'
    if ([IO.Path]::GetFullPath($dataPath) -ne [IO.Path]::GetFullPath($expectedDataPath)) { throw "Unexpected desktop data directory: $dataPath" }
    $record.engine_data_dir = $dataPath
    do {
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/v1/health" -TimeoutSec 2
            if ($health.status -eq 'ok') { break }
        } catch { Start-Sleep -Milliseconds 250 }
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $health -or $health.status -ne 'ok') { throw 'Bundled desktop engine did not become healthy.' }
    $record.health = 'ok'
    if (-not (Test-Path -LiteralPath (Join-Path $dataPath 'metadata.sqlite'))) { throw 'Desktop engine did not initialize metadata in OS app-data.' }
    try {
        $null = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/v1/workspaces" -TimeoutSec 2
        throw 'Unauthenticated desktop API access was accepted.'
    } catch {
        if (-not $_.Exception.Response -or [int]$_.Exception.Response.StatusCode -ne 401) { throw }
        $record.unauthenticated_status = 401
    }
    $descendants = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($engineProcesses[0].ProcessId)")
    $record.engine_pids = @($engineProcesses[0].ProcessId) + @($descendants | ForEach-Object { $_.ProcessId })
    $second = Start-Process -FilePath $Executable -WindowStyle Hidden -PassThru
    if (-not $second.WaitForExit(10000)) { throw 'Second launch did not return to the existing application.' }
    $record.second_launch_exit = $second.ExitCode
    if (@(Get-Process -Name 'open-kiln-desktop' -ErrorAction SilentlyContinue).Count -ne 1) { throw 'Second launch created another desktop process.' }
    $application.Refresh()
    if (-not $application.CloseMainWindow()) { throw 'Cannot close the desktop main window gracefully.' }
    if (-not $application.WaitForExit(15000)) { throw 'Desktop did not exit after closing its main window.' }
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    do {
        $remaining = @($record.engine_pids | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
        if ($remaining.Count -eq 0) { break }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $deadline)
    if ($remaining.Count -gt 0) { throw "Bundled engine processes remain after exit: $remaining" }
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($listener) { throw 'Engine listener remains after desktop exit.' }
    $record.graceful_exit = $true
    $record.engine_cleanup = $true
    $outputDirectory = Join-Path $repo 'build\desktop'
    New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
    $record | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $outputDirectory 'lifecycle.json') -Encoding utf8
    Write-Output 'Desktop lifecycle passed: engine health, bearer protection, single instance, graceful exit and engine tree cleanup.'
} finally {
    $env:PATH = $originalRuntimePath
    if ($application) {
        $application.Refresh()
        if (-not $application.HasExited) { & taskkill /PID $application.Id /T /F | Out-Null }
    }
}
