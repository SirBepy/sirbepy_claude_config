<#
.SYNOPSIS
Proves a new test fails against pre-fix code, without touching the live working tree.

.DESCRIPTION
Replaces the hand-rolled "git stash push -- <fix paths> && test && git stash pop" dance.
Checks out HEAD into a detached worktree (same trick as /commit step 6's baseline
comparison), overlays every OTHER uncommitted change (new test files included, every
untracked file individually) on top of it, but leaves FixPaths at their committed, pre-fix
state. The test then runs against pre-fix code by construction. Never stashes, resets or
checks out anything in the live tree, so a peer session's own uncommitted work is read but
never mutated.

Verdicts (the exit code is the machine-readable form):
  RED confirmed  (exit 0)  the test ran and failed against pre-fix code.
  INCONCLUSIVE   (exit 2)  the run failed for a setup reason (a dependency that cannot
                           resolve, a missing test file, a command that does not exist, no
                           tests collected, a cargo failure with no `test result:` line).
                           That proves nothing about the fix. The test output is always
                           printed so the cause is visible.
  error          (exit 1)  the test PASSED against pre-fix code, or a FixPath is clean.

Teardown never recurses through a junction or symlink the test command (or -Junction /
-LinkNodeModules) left inside the temp worktree: on Windows it goes through
safe-remove-worktree.ps1, elsewhere it unlinks every link non-recursively first.

.PARAMETER FixPaths
Repo-relative or absolute paths that make up the fix. Each must already be dirty
(tracked-modified, staged or under an already-dirty directory) - a clean path here would
silently no-op instead of reverting anything. Called through `powershell -File` PowerShell
collapses an array into one comma-joined string, so a comma splits it back; from inside
PowerShell pass @('a','b').

.PARAMETER TestCommand
The command to run inside the pre-fix worktree, e.g. "pytest tests/test_foo.py -k bar".
It runs under Invoke-Expression, so chain steps with `;`, never cmd's `&` (which PowerShell
reads as a background-job operator: the test then runs nowhere and the failure looks red).

.PARAMETER LinkNodeModules
Repo-relative directories (use '.' for the repo root) whose node_modules the pre-fix
worktree lacks. red-check links <dir>/node_modules to the live checkout's and unlinks it
again before teardown, so callers need no hand-rolled junction.

.PARAMETER Junction
Generic form of the above: 'rel/path=target' links <worktree>/rel/path to target (an
absolute path, or one relative to the live checkout) for the test run only.

.PARAMETER Bootstrap
Repo-relative gitignored inputs the build needs and the fresh worktree lacks (a dist/
folder, a generated types file). Each is copied recursively from the live checkout. When the
repo has submodules, `git submodule update --init` also runs in the worktree.

.EXAMPLE
./red-check.ps1 -FixPaths hooks/foo.py -TestCommand "python hooks/test_foo.py"

.EXAMPLE
# Node repo: one parameter for node_modules; steps chained with ';' (not '&').
./red-check.ps1 -FixPaths src/foo.ts -LinkNodeModules frontend2 `
    -TestCommand "Push-Location frontend2; npx vitest run foo.test.ts; Pop-Location"
#>
param(
    [Parameter(Mandatory)][string[]]$FixPaths,
    [Parameter(Mandatory)][string]$TestCommand,
    [string[]]$LinkNodeModules = @(),
    [string[]]$Junction = @(),
    [string[]]$Bootstrap = @()
)

$ErrorActionPreference = 'Stop'

# $IsWindows does not exist on Windows PowerShell 5.1 (always Windows there).
$onWindows = ($PSVersionTable.PSEdition -eq 'Desktop') -or [bool](Get-Variable -Name IsWindows -ValueOnly -ErrorAction SilentlyContinue)

function ConvertTo-RepoRelative([string]$Path, [string]$RepoRoot) {
    $resolved = Resolve-Path -LiteralPath $Path -ErrorAction SilentlyContinue
    $abs = if ($resolved) { $resolved.Path } elseif ([System.IO.Path]::IsPathRooted($Path)) { $Path } else { Join-Path (Get-Location) $Path }
    $abs = $abs -replace '\\', '/'
    $root = $RepoRoot.TrimEnd('/')
    if (-not $abs.StartsWith("$root/")) { throw "Path '$Path' is outside the repo root '$root'." }
    return $abs.Substring($root.Length + 1)
}

function Test-UnderFixPath([string]$DirtyPath, [string[]]$FixRel) {
    foreach ($fp in $FixRel) {
        if ($DirtyPath -eq $fp -or $DirtyPath.StartsWith("$fp/")) { return $true }
    }
    return $false
}

# Returns a reason string when the run failed for a setup reason (so its non-zero exit says
# nothing about the fix), else $null. Deliberately conservative: a missing symbol the new
# test imports, or a rustc `error[E...]`, is a legitimate red and must not match.
function Get-InconclusiveReason([string]$Output, [int]$ExitCode) {
    $checks = @(
        @{ Re = '(?im)^\s*Failed to load\b.*(Does not exist|No such file)';           Why = 'a test file the command names does not exist in the pre-fix worktree (Failed to load ... Does not exist)' },
        @{ Re = '(?im)file or directory not found:';                                  Why = 'pytest could not find a test path in the pre-fix worktree' },
        @{ Re = '(?im)\bno tests ran\b|\bcollected 0 items\b|\b0 selected\b';     Why = 'no tests ran' },
        @{ Re = '(?im)failed to get .+ as a dependency|failed to load manifest|failed to select a version|no matching package named|failed to read `[^`]*Cargo\.toml'; Why = 'cargo could not resolve a dependency (uninitialised submodule or missing bootstrap input?)' },
        @{ Re = '(?im)is not recognized as (the|a) name of a cmdlet|CommandNotFoundException|^(?:-?(?:ba|z|da|k)?sh: )?(?:\d+: )?[^\r\n]*\bcommand not found\s*$|^(?:-?(?:ba|da|k)?sh: )\d+: [^\r\n]*: not found\s*$'; Why = 'a command in TestCommand does not exist (a cmd-style `&` chain also lands here: use `;`)' }
    )
    foreach ($c in $checks) {
        if ($Output -match $c.Re) { return $c.Why }
    }
    # cargo exits 101 for a failing test AND for a failure before any test ran; only the
    # `test result:` summary line tells them apart. rustc errors in the test itself are a
    # legitimate red (the test cannot compile against pre-fix code).
    if ($ExitCode -eq 101 -and $Output -notmatch '(?m)^test result:' -and $Output -notmatch '(?m)^(?:\S+ : )?error\[E\d+\]') {
        return 'exit 101 with no `test result:` line: cargo failed before running a test'
    }
    return $null
}

# Removes ONE symlink/junction without following it: the link itself goes, the target is
# never touched. Directory.Delete is non-recursive on a link; File.Delete covers a file link.
function Remove-Link([string]$Path) {
    # A test command (npm ci, say) may have replaced our link with a real directory: that is
    # not a link, so leave it for the worktree removal rather than failing the teardown.
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if (-not $item -or -not ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) { return }
    try { [System.IO.Directory]::Delete($Path) } catch {
        try { [System.IO.File]::Delete($Path) } catch { }
    }
    if (Test-Path -LiteralPath $Path) { throw "Link '$Path' survived unlinking - refusing to continue, removal could follow it into the target." }
}

# Unlinks every symlink/junction under $Root. Mirrors safe-remove-worktree.ps1 for hosts
# where that script (cmd.exe based) cannot run. The walk never descends into a link: Windows
# PowerShell 5.1's `Get-ChildItem -Recurse` follows junctions, which would list (and then
# unlink) reparse points inside the live checkout.
function Find-ReparsePoints([string]$Dir) {
    foreach ($child in @(Get-ChildItem -LiteralPath $Dir -Force -ErrorAction SilentlyContinue)) {
        if ($child.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { $child.FullName }
        elseif ($child.PSIsContainer) { Find-ReparsePoints $child.FullName }
    }
}

function Remove-ReparsePoints([string]$Root) {
    if (-not (Test-Path -LiteralPath $Root)) { return }
    foreach ($l in @(Find-ReparsePoints $Root)) { Remove-Link $l }
}

function Remove-RedCheckWorktree([string]$RepoRoot, [string]$Tmp) {
    $safe = Join-Path $PSScriptRoot 'safe-remove-worktree.ps1'
    if ($onWindows -and (Test-Path -LiteralPath $safe)) {
        try {
            & $safe -WorktreePath $Tmp -RepoRoot $RepoRoot | Out-Null
            return
        } catch {
            Write-Warning "safe-remove-worktree.ps1 failed ($($_.Exception.Message)); falling back to unlink-then-remove."
        }
    }
    Remove-ReparsePoints $Tmp
    # Windows PowerShell 5.1 turns the first native stderr line into a terminating error
    # under 'Stop'; the remove's result is checked by the worktree being gone, not by that.
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { git -C $RepoRoot worktree remove $Tmp --force 2>&1 | Out-Null } finally { $ErrorActionPreference = $prevEAP }
}

function New-WorktreeLink([string]$LinkPath, [string]$Target) {
    New-Item -ItemType Directory -Force -Path (Split-Path $LinkPath -Parent) | Out-Null
    if (Test-Path -LiteralPath $LinkPath) { throw "Cannot link '$LinkPath': something already exists there in the pre-fix worktree." }
    # A junction needs no elevation on Windows; a symlink is the Unix equivalent.
    $type = if ($onWindows) { 'Junction' } else { 'SymbolicLink' }
    New-Item -ItemType $type -Path $LinkPath -Target $Target | Out-Null
}

$repoRoot = (git rev-parse --show-toplevel).Trim()
if (-not $repoRoot) { throw "Not inside a git repository." }

# `powershell -File` hands an array parameter over as one comma-joined string.
$FixPaths = @($FixPaths | ForEach-Object { $_ -split ',' } | Where-Object { $_ })
$fixRel = $FixPaths | ForEach-Object { ConvertTo-RepoRelative $_ $repoRoot }

# Dirty set = index + worktree + untracked, relative paths only (rename lines keep the new
# side). --untracked-files=all lists every untracked FILE: the default collapses a wholly
# untracked directory into one `?? dir/` line, which a non-recursive copy turned into an
# empty folder.
$dirty = @()
foreach ($line in (git -C $repoRoot -c core.quotepath=off status --porcelain --untracked-files=all)) {
    if ($line.Length -lt 4) { continue }
    $p = $line.Substring(3).Trim()
    if ($p -match '^(.+) -> (.+)$') { $p = $Matches[2] }
    if ($p.Length -ge 2 -and $p.StartsWith('"') -and $p.EndsWith('"')) { $p = $p.Substring(1, $p.Length - 2) }
    $dirty += $p
}

foreach ($fp in $fixRel) {
    $covered = $dirty | Where-Object { $_ -eq $fp -or $_.StartsWith("$fp/") }
    if (-not $covered) {
        throw "FixPath '$fp' has no uncommitted changes - refusing to run (see todo 887: a red-check must only revert paths the caller actually touched)."
    }
}

# Links to make inside the worktree: rel path -> target.
$links = [ordered]@{}
foreach ($d in $LinkNodeModules) {
    $rel = (($d -replace '\\', '/').Trim('/') -replace '^\.$', '')
    $nm = if ($rel) { "$rel/node_modules" } else { 'node_modules' }
    $links[$nm] = Join-Path $repoRoot $nm
}
foreach ($j in $Junction) {
    $idx = $j.IndexOf('=')
    if ($idx -lt 1) { throw "-Junction '$j' must look like 'rel/path=target'." }
    $rel = ($j.Substring(0, $idx) -replace '\\', '/').Trim('/')
    $target = $j.Substring($idx + 1)
    if (-not [System.IO.Path]::IsPathRooted($target)) { $target = Join-Path $repoRoot $target }
    $links[$rel] = $target
}
foreach ($k in $links.Keys) {
    if (-not (Test-Path -LiteralPath $links[$k])) { throw "Link target '$($links[$k])' (for '$k') does not exist." }
}

$tmp = Join-Path ([System.IO.Path]::GetTempPath()) "red-check-$([guid]::NewGuid().ToString('N'))"
$worktreeCreated = $false
$verdict = 'RED'
$verdictDetail = ''
$exitCode = 0
$madeLinks = @()
try {
    git -C $repoRoot worktree add --detach $tmp HEAD | Out-Null
    $worktreeCreated = $true

    # Overlay every dirty file except the fix itself - new test files ride along,
    # the fix paths stay at their committed (pre-fix) content.
    foreach ($p in $dirty) {
        if (Test-UnderFixPath $p $fixRel) { continue }
        $src = Join-Path $repoRoot $p
        if (-not (Test-Path -LiteralPath $src)) { continue }
        $dest = Join-Path $tmp $p
        New-Item -ItemType Directory -Force -Path (Split-Path $dest -Parent) | Out-Null
        # -Recurse: a gitlink or nested repo is listed as a directory even under
        # --untracked-files=all, and a non-recursive copy would leave it empty.
        Copy-Item -LiteralPath $src -Destination $dest -Force -Recurse
    }

    if (Test-Path -LiteralPath (Join-Path $tmp '.gitmodules')) {
        Push-Location $tmp
        $prevEAP = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try { git submodule update --init --recursive 2>&1 | Out-Null; $subExit = $LASTEXITCODE } finally { $ErrorActionPreference = $prevEAP; Pop-Location }
        if ($subExit -ne 0) { Write-Warning "git submodule update --init failed in the pre-fix worktree; the run may be INCONCLUSIVE." }
    }
    foreach ($b in $Bootstrap) {
        $rel = ($b -replace '\\', '/').Trim('/')
        $src = Join-Path $repoRoot $rel
        if (-not (Test-Path -LiteralPath $src)) { Write-Warning "Bootstrap path '$rel' does not exist in the live checkout; skipped."; continue }
        $dest = Join-Path $tmp $rel
        New-Item -ItemType Directory -Force -Path (Split-Path $dest -Parent) | Out-Null
        Copy-Item -LiteralPath $src -Destination $dest -Force -Recurse
    }

    foreach ($k in $links.Keys) {
        $linkPath = Join-Path $tmp $k
        New-WorktreeLink $linkPath $links[$k]
        $madeLinks += $linkPath
    }

    # Native stderr under $ErrorActionPreference='Stop' turns a non-zero exit into a
    # terminating exception before $LASTEXITCODE is even read - relax it for this call only.
    Push-Location $tmp
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $global:LASTEXITCODE = 0
        # The scriptblock wrapper matters: `Invoke-Expression ... 2>&1` drops a native
        # command's stderr on PowerShell 7, and an unknown command throws instead of
        # setting an exit code.
        $output = & {
            try { Invoke-Expression $TestCommand } catch { Write-Output $_.Exception.Message; $global:LASTEXITCODE = 127 }
        } 2>&1 | Out-String
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEAP
        Pop-Location
    }

    Write-Output $output
    if ($exitCode -eq 0) {
        throw "Test PASSED against pre-fix code - not a valid regression guard. Fix paths: $($fixRel -join ', ')"
    }
    $why = Get-InconclusiveReason $output $exitCode
    if ($why) {
        $verdict = 'INCONCLUSIVE'
        $verdictDetail = "INCONCLUSIVE (exit $exitCode): $why. The failure above is a setup problem in the pre-fix worktree, not proof the test fails because of the missing fix."
    } else {
        $verdictDetail = "RED confirmed: test failed against pre-fix code (exit $exitCode)."
    }
} finally {
    if ($worktreeCreated) {
        # Unlink our own links first, then tear down through the reparse-safe path: a bare
        # `git worktree remove --force` followed a node_modules junction into the live
        # checkout and deleted files there (2026-11-13).
        foreach ($l in $madeLinks) {
            if (Test-Path -LiteralPath $l) { Remove-Link $l }
        }
        Remove-RedCheckWorktree $repoRoot $tmp
    }
}

Write-Output $verdictDetail
if ($verdict -eq 'INCONCLUSIVE') { exit 2 }
