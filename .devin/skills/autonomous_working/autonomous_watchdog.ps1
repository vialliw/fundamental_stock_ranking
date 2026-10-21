# autonomous_watchdog.ps1 — dead-man's switch for /autonomous_working sessions.
#
# A repeating scheduled task fires `-Action check` every N minutes. If the
# driving session has stalled (token/usage limit, crash, app closed) — i.e.
# sessions.last_activity_at is stale AND not inside a busy/defer window —
# the watchdog kicks `devin -r <sid> -p "<resume prompt>"`, which lands as a
# fresh turn in the same session and resumes from docs/PROJECT_STATUS.md.
#
# Actions (called by the driving agent, except `check` which the task calls):
#   arm      [-SessionId <id>] [-IntervalMinutes 30]   create state + register task
#   heartbeat                                          touch last_heartbeat
#   busy     -Minutes <n>                              set busy_until = utcnow+n
#   defer    -RetryAfterMinutes <n> [-Reason <s>]      set retry_after (limit observed)
#   check                                              stall detector + resume kick
#   disarm                                             delete task + mark disarmed
#
# State:  <repo>\.devin\autonomous_run.json   (gitignored runtime state)
# Log:    <repo>\.devin\autonomous_watchdog.log
# Task:   DevinAutoResume-<repo leaf>         (current-user, every IntervalMinutes)

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('arm', 'heartbeat', 'busy', 'defer', 'check', 'disarm')]
    [string]$Action,
    [string]$SessionId,
    [int]$IntervalMinutes = 30,
    [int]$Minutes = 0,
    [int]$RetryAfterMinutes = 120,
    [string]$Reason = '',
    [int]$StallMinutes = 35,
    [int]$MaxFailedKicks = 8
)

$ErrorActionPreference = 'Stop'

$RepoRoot  = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$StateFile = Join-Path $RepoRoot '.devin\autonomous_run.json'
$LogFile   = Join-Path $RepoRoot '.devin\autonomous_watchdog.log'
$TaskName  = 'DevinAutoResume-' + (Split-Path -Leaf $RepoRoot)
$SessionsDb = Join-Path $env:APPDATA 'devin\cli\sessions.db'
$NotifyPs1 = 'C:\Users\user\.devin\scripts\notify_done.ps1'

function Write-Log([string]$msg) {
    $line = '{0}  [{1}]  {2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Action, $msg
    Add-Content -Encoding utf8 -Path $LogFile -Value $line
}

function Read-State {
    if (-not (Test-Path $StateFile)) { return $null }
    Get-Content $StateFile -Raw -Encoding utf8 | ConvertFrom-Json
}

function Save-State($s) {
    $s | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 -Path $StateFile
}

function Get-NowIso { (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ') }

function Find-Devin {
    $p = "$env:LOCALAPPDATA\Programs\Devin\resources\app\extensions\windsurf\devin\bin\devin.exe"
    if (Test-Path $p) { return $p }
    $c = Get-Command devin -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    return $null
}

function Resolve-ThisSession {
    if ($SessionId) { return $SessionId }
    # stash_prompt hook writes %TEMP%\devin-turn\<session_id>.txt per prompt
    $stash = Join-Path $env:TEMP 'devin-turn'
    if (Test-Path $stash) {
        $f = Get-ChildItem $stash -Filter '*.txt' | Sort-Object LastWriteTime -Desc | Select-Object -First 1
        if ($f) { return $f.BaseName }
    }
    # fallback: most recent session for this workspace per devin list
    $devin = Find-Devin
    if ($devin) {
        try {
            Push-Location -LiteralPath $RepoRoot
            $list = & $devin list --format json 2>$null | ConvertFrom-Json
            Pop-Location
            if ($list) {
                $sorted = $list | Sort-Object { $_.last_activity_at } -Desc
                return ($sorted | Select-Object -First 1).id
            }
        } catch { try { Pop-Location -ErrorAction SilentlyContinue } catch { } }
    }
    return $null
}

function Get-SessionActivityMs([string]$sid) {
    # sessions.last_activity_at is epoch ms; DB is read-only-queried (never written)
    if (-not (Test-Path $SessionsDb)) { return $null }
    $py = 'import sqlite3,sys; r=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True).execute("SELECT last_activity_at FROM sessions WHERE id=?",(sys.argv[2],)).fetchone(); print(r[0] if r else "")'
    try {
        $out = & python -X utf8 -c $py $SessionsDb $sid 2>$null
        if ($out -match '^\d+$') { return [int64]$out }
    } catch { }
    return $null
}

function Register-WatchdogTask {
    $tr = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -Action check' -f $PSCommandPath
    & schtasks /Create /F /TN $TaskName /SC MINUTE /MO $IntervalMinutes /TR $tr | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "schtasks /Create failed (exit $LASTEXITCODE)" }
}

function Remove-WatchdogTask {
    & schtasks /Delete /F /TN $TaskName 2>$null | Out-Null
}

function Send-Toast([string]$msg) {
    if (Test-Path $NotifyPs1) {
        & powershell -NoProfile -File $NotifyPs1 -Message $msg 2>$null
    }
}

try {
    switch ($Action) {

        'arm' {
            $sid = Resolve-ThisSession
            if (-not $sid) { throw 'could not resolve session id (pass -SessionId)' }
            $s = Read-State
            if (-not $s -or $s.session_id -ne $sid) {
                $s = [pscustomobject]@{
                    session_id = $sid; status = 'running'; armed_at = Get-NowIso
                    last_heartbeat = $null; busy_until = $null; retry_after = $null
                    defer_reason = ''; defer_count = 0
                    kick_count = 0; failed_kicks = 0; last_kick_at_ms = 0
                }
            }
            $s.status = 'running'; $s.last_heartbeat = Get-NowIso; $s.retry_after = $null
            Save-State $s
            Register-WatchdogTask
            Write-Log "armed sid=$sid interval=${IntervalMinutes}m task=$TaskName"
            Write-Output "armed: $TaskName every ${IntervalMinutes}m, session $sid"
        }

        'heartbeat' {
            $s = Read-State; if (-not $s) { throw 'no state file — arm first' }
            $s.last_heartbeat = Get-NowIso; Save-State $s
            Write-Output 'heartbeat ok'
        }

        'busy' {
            $s = Read-State; if (-not $s) { throw 'no state file — arm first' }
            $s.busy_until = (Get-Date).ToUniversalTime().AddMinutes($Minutes).ToString('yyyy-MM-ddTHH:mm:ssZ')
            $s.last_heartbeat = Get-NowIso; Save-State $s
            Write-Log "busy_until=$($s.busy_until)"
            Write-Output "busy_until=$($s.busy_until)"
        }

        'defer' {
            $s = Read-State; if (-not $s) { throw 'no state file — arm first' }
            $s.retry_after  = (Get-Date).ToUniversalTime().AddMinutes($RetryAfterMinutes).ToString('yyyy-MM-ddTHH:mm:ssZ')
            $s.defer_reason = $Reason; $s.defer_count = [int]$s.defer_count + 1
            $s.last_heartbeat = Get-NowIso; Save-State $s
            Write-Log "deferred retry_after=$($s.retry_after) reason=$Reason (defer_count=$($s.defer_count))"
            Write-Output "deferred until $($s.retry_after) (count $($s.defer_count))"
        }

        'check' {
            $s = Read-State
            if (-not $s) { Write-Log 'no state file — nothing armed'; exit 0 }
            if ($s.status -in @('done', 'blocked', 'disarmed')) {
                Remove-WatchdogTask
                Write-Log "terminal status=$($s.status) — task deleted"
                exit 0
            }
            $now = Get-Date
            foreach ($k in @('retry_after', 'busy_until')) {
                if ($s.$k -and ([datetime]::Parse($s.$k).ToUniversalTime() -gt $now.ToUniversalTime())) {
                    Write-Log "waiting: $k=$($s.$k)"; exit 0
                }
            }
            $actMs = Get-SessionActivityMs $s.session_id
            $refMs = $actMs
            if (-not $refMs -and $s.last_heartbeat) {
                $refMs = [int64](([datetime]::Parse($s.last_heartbeat).ToUniversalTime() - [datetime]'1970-01-01').TotalMilliseconds)
            }
            $stale = (-not $refMs) -or (([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() - $refMs) -gt $StallMinutes * 60000)
            if (-not $stale) {
                $s.last_heartbeat = Get-NowIso; Save-State $s
                Write-Log 'session alive — no action'; exit 0
            }
            # stalled — did the last kick produce activity?
            if ($s.last_kick_at_ms -and $actMs -and $actMs -gt [int64]$s.last_kick_at_ms) {
                $s.failed_kicks = 0   # progress since last kick
            } elseif ($s.last_kick_at_ms) {
                $s.failed_kicks = [int]$s.failed_kicks + 1
            }
            if ([int]$s.failed_kicks -ge $MaxFailedKicks) {
                $s.status = 'blocked'; Save-State $s
                Remove-WatchdogTask
                Write-Log "BLOCKED: $MaxFailedKicks kicks produced no activity — giving up"
                Send-Toast "autonomous_working BLOCKED: usage-limit retries exhausted ($TaskName deleted). Resume manually."
                exit 0
            }
            $devin = Find-Devin
            if (-not $devin) { Write-Log 'devin.exe not found — cannot kick'; exit 1 }
            $prompt = 'autonomous_working resume: read docs/PROJECT_STATUS.md, run spec-status, and continue the pending phase. Auto-resumed by watchdog after a stall (possible token/usage limit).'
            $outLog = Join-Path $RepoRoot '.devin\watchdog_kick_stdout.log'
            $errLog = Join-Path $RepoRoot '.devin\watchdog_kick_stderr.log'
            Start-Process -FilePath $devin -WorkingDirectory $RepoRoot -WindowStyle Hidden `
                -ArgumentList @('-r', $s.session_id, '-p', "`"$prompt`"", '--respect-workspace-trust', 'false') `
                -RedirectStandardOutput $outLog -RedirectStandardError $errLog
            $s.last_kick_at_ms = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
            $s.kick_count = [int]$s.kick_count + 1
            Save-State $s
            Write-Log "stalled — kicked resume #$($s.kick_count) (failed_kicks=$($s.failed_kicks)) sid=$($s.session_id)"
        }

        'disarm' {
            Remove-WatchdogTask
            $s = Read-State
            if ($s) { $s.status = 'disarmed'; Save-State $s }
            Write-Log 'disarmed — task deleted'
            Write-Output "disarmed: $TaskName deleted"
        }
    }
} catch {
    Write-Log "ERROR: $_"
    Write-Error $_
    exit 1
}
