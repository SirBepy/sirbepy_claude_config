# Snapshot and disposition helpers for Invoke-SentryTriage.ps1, dot-sourced so
# tools/test_sentry_state.py can exercise them without a Sentry token.

# Snapshot entries are @{ count; project }. A legacy snapshot stored a bare int,
# which has no project, so it loads with project = $null.
function Read-SentrySnapshot([string]$Path) {
    $snap = @{}
    if (-not (Test-Path $Path)) { return $snap }
    $raw = Get-Content $Path -Raw | ConvertFrom-Json
    foreach ($p in $raw.PSObject.Properties) {
        if ($p.Value -is [int] -or $p.Value -is [long] -or $p.Value -is [double]) {
            $snap[$p.Name] = @{ count = [int]$p.Value; project = $null }
        } else {
            $snap[$p.Name] = @{ count = [int]$p.Value.count; project = $p.Value.project }
        }
    }
    return $snap
}

# New snapshot = fresh entries for every issue fetched, plus the previous entry
# of any issue whose project was not fetched in full (fetch error, partial
# pages, slug not matched). Otherwise one failed project would erase its
# baselines and the next run would report all its issues as `new`.
# A legacy entry has no project, so it is kept whenever any project failed.
function Merge-SentrySnapshot($Previous, $Issues, [string[]]$FetchedOk, [bool]$AnyFailed) {
    $merged = @{}
    foreach ($id in $Previous.Keys) {
        $e = $Previous[$id]
        $keep = if ($e.project) { $FetchedOk -notcontains $e.project } else { $AnyFailed }
        if ($keep) { $merged[$id] = $e }
    }
    foreach ($iss in $Issues) {
        $merged[$iss.id] = @{ count = $iss.events; project = $iss.project }
    }
    return $merged
}

# The page or issue cap ends a project's fetch with a next page still pending. That is a partial
# fetch like an error: without this its earlier baselines would be dropped and show as `new` next run.
function Test-SentryFetchTruncated($NextUrl, [bool]$Failed) {
    return ((-not $Failed) -and [bool]$NextUrl)
}

# Dispositions live beside the kickoff state so kickoff.py (sentry-disposition)
# and this script share one file: { "<issue id>": { disposition, count, reason, at } }.
function Get-SentryDispositionPath {
    $dir = if ($env:ZNG_KICKOFF_STATE_DIR) { $env:ZNG_KICKOFF_STATE_DIR } else { Join-Path $HOME '.claude/state/zng-kickoff' }
    return Join-Path $dir 'sentry.json'
}

function Read-SentryDispositions([string]$Path) {
    $d = @{}
    if (-not (Test-Path $Path)) { return $d }
    $raw = Get-Content $Path -Raw | ConvertFrom-Json
    foreach ($p in $raw.PSObject.Properties) { $d[$p.Name] = $p.Value }
    return $d
}

# A dispositioned issue stays hidden until it regresses or its count jumps by
# max(10, half the count recorded with the disposition).
function Test-SentryResurfaced($Disposition, [int]$Events, [bool]$IsRegression) {
    if ($IsRegression) { return $true }
    $base = [int]$Disposition.count
    $jump = [Math]::Max(10, [Math]::Ceiling($base / 2))
    return (($Events - $base) -ge $jump)
}
