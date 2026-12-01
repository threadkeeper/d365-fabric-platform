<#
.SYNOPSIS
    Start, stop, inspect, or clean up the on-demand D365 / Dataverse Delta Generator Job.

.DESCRIPTION
    Manages the background Python delta generator (`src/data-generator/delta_generator_job.py`)
    that emits all 7 Dataverse delta patterns (INSERT, UPDATE endorsement, child-only event,
    NULL/empty-string toggle, <=90d grace expiry, >90d archive-eligible expiry, and transient
    hard DELETE) using strictly isolated `POL-DELTA-*` / `EVT-POL-DELTA-*` synthetic records.

    Safe by default: runs in DRY_RUN simulation unless `-Execute` is explicitly passed.

.EXAMPLE
    .\scripts\delta-job.ps1 start
    .\scripts\delta-job.ps1 start -Execute -IntervalSeconds 30
    .\scripts\delta-job.ps1 status
    .\scripts\delta-job.ps1 logs -Tail 20
    .\scripts\delta-job.ps1 stop
    .\scripts\delta-job.ps1 once -Execute
    .\scripts\delta-job.ps1 cleanup -Execute
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateSet("start", "stop", "status", "once", "logs", "cleanup")]
    [string]$Action,

    [switch]$Execute,
    [int]$IntervalSeconds = 60,
    [int]$ThrottleMs = 50,
    [int]$MaxCycles = 0,
    [int]$Tail = 20,
    [string]$OrgUrl = "",
    [string]$ManifestPath = (Join-Path (Split-Path -Parent $PSScriptRoot) "env-manifest.json")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$scriptPath = Join-Path $repoRoot "src\data-generator\delta_generator_job.py"
$stateDir = Join-Path $repoRoot "data\delta_job"
$pidFile = Join-Path $stateDir "delta_job.pid"
$stopFile = Join-Path $stateDir "stop.signal"
$stateFile = Join-Path $stateDir "delta_job_state.json"
$eventsLog = Join-Path $stateDir "delta_events_log.jsonl"
$stdoutLog = Join-Path $stateDir "delta_job.stdout.log"
$stderrLog = Join-Path $stateDir "delta_job.stderr.log"

function Resolve-PythonExecutable {
    foreach ($candidate in @("python", "python3")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($cmd) {
            try {
                $ver = (& $cmd.Source --version 2>&1) -join " "
                if ($ver -match "Python\s+3\.\d+") {
                    return $cmd.Source
                }
            } catch { }
        }
    }
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        $found = (& $uvCmd.Source python find --no-project 2>$null | Select-Object -First 1)
        if ($found -and (Test-Path $found)) {
            return $found.Trim()
        }
    }
    throw "Python 3.10+ not found on PATH or via uv. Install Python 3.10+ before running delta-job.ps1."
}

function Get-RunningJobProcess {
    if (-not (Test-Path $pidFile)) { return $null }
    $rawPid = (Get-Content -Path $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if (-not $rawPid -or $rawPid -notmatch '^\d+$') { return $null }
    $proc = Get-Process -Id ([int]$rawPid) -ErrorAction SilentlyContinue
    if ($null -eq $proc) {
        Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
        return $null
    }
    return $proc
}

function Build-CommonArgs {
    $argsList = @(
        $scriptPath,
        "--manifest", $ManifestPath,
        "--state-dir", $stateDir,
        "--interval-seconds", "$IntervalSeconds",
        "--throttle-ms", "$ThrottleMs"
    )
    if ($OrgUrl) { $argsList += @("--org-url", $OrgUrl) }
    if ($MaxCycles -gt 0) { $argsList += @("--max-cycles", "$MaxCycles") }
    if ($Execute) { $argsList += "--execute" }
    return $argsList
}

New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

switch ($Action) {
    "start" {
        $existing = Get-RunningJobProcess
        if ($existing) {
            Write-Host "Delta generator job is ALREADY RUNNING (PID $($existing.Id)). Stop it first with: .\scripts\delta-job.ps1 stop" -ForegroundColor Yellow
            exit 0
        }
        if (Test-Path $stopFile) { Remove-Item -Path $stopFile -Force -ErrorAction SilentlyContinue }

        $pythonExe = Resolve-PythonExecutable
        $argList = Build-CommonArgs
        $modeLabel = if ($Execute) { "LIVE_EXECUTE" } else { "DRY_RUN (add -Execute for live Dataverse writes)" }

        $proc = Start-Process -FilePath $pythonExe `
            -ArgumentList $argList `
            -WorkingDirectory $repoRoot `
            -RedirectStandardOutput $stdoutLog `
            -RedirectStandardError $stderrLog `
            -WindowStyle Hidden `
            -PassThru

        Set-Content -Path $pidFile -Value $proc.Id -Encoding ASCII
        Start-Sleep -Milliseconds 1200

        $check = Get-Process -Id $proc.Id -ErrorAction SilentlyContinue
        if ($null -eq $check) {
            Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
            Write-Host "Delta generator job exited immediately. Stderr log:" -ForegroundColor Red
            if (Test-Path $stderrLog) { Get-Content -Path $stderrLog -Tail 30 }
            exit 1
        }

        Write-Host "Delta generator job STARTED." -ForegroundColor Green
        Write-Host "  PID:      $($proc.Id)"
        Write-Host "  Mode:     $modeLabel"
        Write-Host "  Interval: ${IntervalSeconds}s"
        Write-Host "  Logs:     $eventsLog"
        Write-Host "  Stop cmd: .\scripts\delta-job.ps1 stop"
    }

    "stop" {
        $existing = Get-RunningJobProcess
        if (-not $existing) {
            Write-Host "Delta generator job is not currently running." -ForegroundColor Yellow
            if (Test-Path $stopFile) { Remove-Item -Path $stopFile -Force -ErrorAction SilentlyContinue }
            exit 0
        }

        Write-Host "Signaling delta generator job (PID $($existing.Id)) to stop gracefully..." -ForegroundColor Cyan
        Set-Content -Path $stopFile -Value (Get-Date -Format "o") -Encoding ASCII

        $waited = 0
        while ($waited -lt 10) {
            Start-Sleep -Milliseconds 500
            $waited += 0.5
            if ($null -eq (Get-Process -Id $existing.Id -ErrorAction SilentlyContinue)) { break }
        }

        $stillAlive = Get-Process -Id $existing.Id -ErrorAction SilentlyContinue
        if ($stillAlive) {
            Stop-Process -Id $existing.Id -Force -ErrorAction SilentlyContinue
            Write-Host "Force-stopped PID $($existing.Id)." -ForegroundColor Yellow
        } else {
            Write-Host "Delta generator job (PID $($existing.Id)) stopped cleanly." -ForegroundColor Green
        }
        Remove-Item -Path $pidFile, $stopFile -Force -ErrorAction SilentlyContinue
    }

    "status" {
        $existing = Get-RunningJobProcess
        if ($existing) {
            Write-Host "Status: RUNNING (PID $($existing.Id))" -ForegroundColor Green
        } else {
            Write-Host "Status: STOPPED" -ForegroundColor Yellow
        }

        if (Test-Path $stateFile) {
            $st = Get-Content -Path $stateFile -Raw | ConvertFrom-Json
            Write-Host "  Mode:                 $($st.mode)"
            Write-Host "  Cycles Completed:     $($st.cycle_count)"
            Write-Host "  Last Cycle (UTC):     $($st.last_cycle_utc)"
            Write-Host "  Active POL-DELTA-*:   $(($st.active_policies | Get-Member -MemberType NoteProperty).Count)"
            Write-Host "  Expired <=90d Grace:  $($st.expired_within_90d.Count)"
            Write-Host "  Expired >90d Archive: $($st.expired_over_90d.Count)"
            Write-Host "  Hard-Deleted Demos:   $($st.deleted_policies.Count)"
            Write-Host "`n  Cumulative Cycles by Delta Type:" -ForegroundColor Cyan
            foreach ($prop in ($st.counts_by_delta_type | Get-Member -MemberType NoteProperty)) {
                $val = $st.counts_by_delta_type.($prop.Name)
                Write-Host ("    {0,-34} {1}" -f $prop.Name, $val)
            }
        } else {
            Write-Host "  No state recorded yet. Run '.\scripts\delta-job.ps1 once' or 'start'."
        }
    }

    "once" {
        $pythonExe = Resolve-PythonExecutable
        $argList = (Build-CommonArgs) + @("--once")
        & $pythonExe @argList
        exit $LASTEXITCODE
    }

    "logs" {
        if (-not (Test-Path $eventsLog)) {
            Write-Host "No delta event log found yet at $eventsLog" -ForegroundColor Yellow
            exit 0
        }
        Write-Host "=== Last $Tail Emitted D365 Delta Events ===" -ForegroundColor Cyan
        Get-Content -Path $eventsLog -Tail $Tail | ForEach-Object {
            $e = $_ | ConvertFrom-Json
            Write-Host ("[{0}] C{1:000} {2,-10} {3,-32} {4,-24} HTTP={5} | {6}" -f `
                $e.timestamp_utc, $e.cycle, $e.mode, $e.delta_type, $e.key, $e.http_status, $e.summary)
        }
    }

    "cleanup" {
        $existing = Get-RunningJobProcess
        if ($existing) {
            Write-Host "Stop the running delta job first with: .\scripts\delta-job.ps1 stop" -ForegroundColor Red
            exit 1
        }
        $pythonExe = Resolve-PythonExecutable
        $argList = @(
            $scriptPath,
            "--manifest", $ManifestPath,
            "--state-dir", $stateDir,
            "--cleanup"
        )
        if ($OrgUrl) { $argList += @("--org-url", $OrgUrl) }
        if ($Execute) { $argList += "--execute" }
        & $pythonExe @argList
        exit $LASTEXITCODE
    }
}
