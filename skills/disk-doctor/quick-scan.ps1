# disk-doctor quick scan (Windows). READ-ONLY: sizes and lists, deletes nothing.
#
# Why this exists: the 2026-12-23 run drove about 30 sequential robocopy blocks through an LLM scout
# and was still going after 70 minutes with no card. Here a pool sizes every known spot in parallel,
# each task has its own timeout, one global budget stops the whole pass, and results stream to a TSV
# so the first card can be built from partial output. Gentle by design: BelowNormal priority,
# 4 tasks at a time, robocopy /MT:4 each.
#
# Usage (PowerShell 7):
#   pwsh -NoProfile -File quick-scan.ps1                          # quick pass, budget 420 s
#   pwsh -NoProfile -File quick-scan.ps1 -Mode drill -Path <dir>  # size the children of <dir>
#   pwsh -NoProfile -File quick-scan.ps1 -Mode idle -Path <dir> [-Days 21]
#       prints the first file newer than -Days (stops at the first hit), or NONE = idle
#
# Output: -OutFile (default %TEMP%\disk-doctor-quick.tsv), one line per finished task:
#   GB, status, seconds, group, label, path (tab separated)
# status: ok | timeout or error (size UNKNOWN, 0 is a placeholder) | skipped (budget ran out first)
# robocopy exits 1-7 on success, that is normal.
[CmdletBinding()]
param(
  [ValidateSet('quick','drill','idle')][string]$Mode = 'quick',
  [string]$Path,
  [int]$Days = 21,
  [int]$Budget = 420,
  [int]$PerTask = 150,
  [int]$Throttle = 4,
  [string]$OutFile = (Join-Path $env:TEMP 'disk-doctor-quick.tsv')
)
$ErrorActionPreference = 'SilentlyContinue'
(Get-Process -Id $PID).PriorityClass = 'BelowNormal'
$t0 = Get-Date
$tab = [string][char]9

# Dirs on windows.md's NEVER-TOUCH list are never sized or listed (config trees, toolchains, Minecraft, Roblox, Heroes of the Storm).
$skipHome = @('.claude','.claude-personal','fvm','.minecraft','OneDrive','.ssh')
$skipLocal = @('Roblox','sirbepys-minecraft-server','Temp')
$skipRepo = @('sirbepys-minecraft-server','mc_plugins_tag')
$skipRoaming = @('.minecraft','PrismLauncher','ModrinthApp')
$skipPF = @('Heroes of the Storm','WindowsApps','Windows Defender','Windows Kits','dotnet','Common Files','Microsoft Update Health Tools','Windows NT')

# drill and idle take a caller path: refuse D: and the protected dirs so a typo cannot walk them.
if ($Mode -ne 'quick') {
  # A trailing backslash would escape robocopy's closing quote.
  if ($Path.Length -gt 3) { $Path = $Path.TrimEnd('\') }
  $full = try { [IO.Path]::GetFullPath($Path) } catch { '' }
  $blocked = @('D:\',(Join-Path $env:USERPROFILE '.claude'), (Join-Path $env:USERPROFILE '.claude-personal'), (Join-Path $env:USERPROFILE 'fvm'), (Join-Path $env:LOCALAPPDATA 'Roblox'), (Join-Path $env:APPDATA '.minecraft'), 'C:\Program Files (x86)\Heroes of the Storm')
  if (-not $full -or ($blocked | Where-Object { $full -like ($_.TrimEnd('\') + '*') })) { "ERR refused path (D: or NEVER-TOUCH): $Path"; return }
  if (-not (Test-Path -LiteralPath $Path)) { "ERR no such path: $Path"; return }
}

if ($Mode -eq 'idle') {
  if (-not $Path -or -not (Test-Path -LiteralPath $Path)) { 'ERR no such path'; return }
  # /MAXAGE:n lists only files modified within n days, so the first line printed is the answer: kill robocopy there.
  $psi = [Diagnostics.ProcessStartInfo]::new('robocopy', "`"$Path`" NULL /L /S /NJH /NJS /NDL /FP /TS /XJ /R:0 /W:0 /MAXAGE:$Days /MT:2")
  $psi.RedirectStandardOutput = $true; $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
  $p = [Diagnostics.Process]::Start($psi); $p.PriorityClass = 'BelowNormal'
  $hit = $null
  $rd = $p.StandardOutput.ReadLineAsync()
  while ($true) {
    if ($rd.Wait(2000)) {
      $line = $rd.Result
      if ($null -eq $line) { break }
      # A file row carries the /TS timestamp; robocopy's two-line errors ("... ERROR 5 ..." then "Access is denied.") do not qualify.
      if ($line -match '\d{4}/\d\d/\d\d \d\d:\d\d:\d\d' -and $line -notmatch '\bERROR \d+ \(0x') { $hit = $line.Trim(); break }
      $rd = $p.StandardOutput.ReadLineAsync()
    }
    if (((Get-Date) - $t0).TotalSeconds -gt $PerTask) { $hit = 'TIMEOUT'; break }
  }
  if (-not $p.HasExited) { $p.Kill() }
  if ($hit -eq 'TIMEOUT') { "UNKNOWN (no answer within $PerTask s; a big idle tree needs a full walk, treat as not checked)" } elseif ($hit) { "NEWER $hit" } else { "NONE (nothing modified in the last $Days days)" }
  return
}

function New-Task($group,$label,$path,$extra='') { [pscustomobject]@{ Group=$group; Label=$label; Path=$path; Extra=$extra } }
function Get-Dirs($p) { Get-ChildItem -LiteralPath $p -Directory -Force | Where-Object { -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) } }

$tasks = [Collections.Generic.List[object]]::new()
$facts = [Collections.Generic.List[string]]::new()

if ($Mode -eq 'drill') {
  foreach ($d in Get-Dirs $Path) { $tasks.Add((New-Task 'drill' $d.Name $d.FullName)) }
  $loose = (Get-ChildItem -LiteralPath $Path -File -Force | Measure-Object Length -Sum).Sum
  $facts.Add("drill: loose files at top level of $Path = " + [math]::Round($loose/1GB,2) + ' GB')
} else {
  # ---- instant facts, no walking ----
  $v = Get-Volume C
  $facts.Add('C free GB ' + [math]::Round($v.SizeRemaining/1GB,1) + ' of ' + [math]::Round($v.Size/1GB,1))
  foreach ($f in 'C:\hiberfil.sys','C:\pagefile.sys','C:\swapfile.sys') { if (Test-Path $f) { $facts.Add("sysfile $f GB " + [math]::Round((Get-Item $f -Force).Length/1GB,2)) } }
  Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Docker\wsl') -Recurse -Filter *.vhdx -Force | ForEach-Object { $facts.Add('docker vhdx GB ' + [math]::Round($_.Length/1GB,2) + ' ' + $_.FullName) }
  $facts.Add('Windows.old exists: ' + (Test-Path 'C:\Windows.old'))
  # In-use probe from the process list only (never `ollama ps`: it auto-starts the server).
  Get-CimInstance Win32_Process -Filter "Name='ollama.exe' OR Name='docker.exe' OR Name='cargo.exe' OR Name='rustc.exe' OR Name='java.exe' OR Name='python.exe' OR Name='pythonw.exe'" | ForEach-Object {
    $cl = "$($_.CommandLine)" -replace '\s+',' '
    $facts.Add("proc $($_.Name) pid $($_.ProcessId) :: " + $cl.Substring(0, [math]::Min(160, $cl.Length)))
  }
  # Steam: SizeOnDisk and LastPlayed come from the manifests, no walk. D: libraries are never scanned (NEVER-TOUCH).
  $vdf = 'C:\Program Files (x86)\Steam\steamapps\libraryfolders.vdf'
  if (Test-Path $vdf) {
    (Get-Content $vdf | Select-String '"path"\s+"([^"]+)"').Matches | ForEach-Object { $_.Groups[1].Value -replace '\\\\','\' } | Where-Object { $_ -like 'C:*' } | ForEach-Object {
      Get-ChildItem (Join-Path $_ 'steamapps') -Filter 'appmanifest_*.acf' -Force | ForEach-Object {
        $txt = Get-Content $_.FullName -Raw
        $gn = if ($txt -match '"name"\s+"([^"]+)"') { $Matches[1] }
        $sz = if ($txt -match '"SizeOnDisk"\s+"(\d+)"') { [int64]$Matches[1] } else { 0 }
        $lp = if ($txt -match '"LastPlayed"\s+"(\d+)"') { [int64]$Matches[1] } else { 0 }
        $played = if ($lp -gt 0) { [DateTimeOffset]::FromUnixTimeSeconds($lp).ToString('yyyy-MM-dd') } else { 'never' }
        $facts.Add("steam $gn GB " + [math]::Round($sz/1GB,2) + " lastplayed $played")
      }
    }
  }

  # ---- sizing tasks, heaviest-known first so they start while the pool is empty ----
  $tasks.Add((New-Task 'temp' 'Temp (all)' $env:TEMP))
  $tasks.Add((New-Task 'temp' 'Temp files older than 7d' $env:TEMP '/MINAGE:7'))
  $proj = Join-Path $env:USERPROFILE 'Desktop\Projects'
  # One pruned walk of the dev root finds build output, screenshot dirs and Conductor worktrees without descending into them.
  $names = @('target','build','.dart_tool','dist','.venv','venv','node_modules','.next')
  $art = [Collections.Generic.List[object]]::new()
  $opt = [IO.EnumerationOptions]::new(); $opt.IgnoreInaccessible = $true; $opt.AttributesToSkip = [IO.FileAttributes]::ReparsePoint
  function Walk($dir,$depth) {
    if ($depth -gt 4) { return }
    foreach ($s in ([IO.DirectoryInfo]$dir).EnumerateDirectories('*',$opt)) {
      $n = $s.Name
      if ($n -in $names) { $art.Add((New-Task 'artifact' ($s.FullName.Substring($proj.Length+1)) $s.FullName)); continue }
      if ($n -eq '.git') { continue }
      if ($n -eq '.claude') {
        $wt = Join-Path $s.FullName 'worktrees'
        if (Test-Path $wt) { foreach ($w in Get-Dirs $wt) { $art.Add((New-Task 'worktree' ($w.FullName.Substring($proj.Length+1)) $w.FullName)) } }
        continue
      }
      if ($n -eq 'screenshots' -and $dir -like '*\.for_bepy') { $art.Add((New-Task 'screenshots' ($s.FullName.Substring($proj.Length+1) + ' (files over 30d)') $s.FullName '/MINAGE:30')); continue }
      Walk $s.FullName ($depth+1)
    }
  }
  if (Test-Path $proj) { Walk $proj 0 }
  $facts.Add('walk found ' + $art.Count + ' artifact/worktree/screenshot dirs in ' + [math]::Round(((Get-Date)-$t0).TotalSeconds,1) + ' s')
  # Order = payoff per second. Broad cheap spots (home, AppData, Program Files) finish in about 2 minutes and carry most of the
  # chart; Conductor worktrees (the 2026-12-23 sink, 300 GB over 460 dirs) come next; build dirs, then the long tail of C:\tmp
  # children last, so a spent budget starves the tail and not the headline numbers. The first run of this script put 880 tiny
  # C:\tmp dirs ahead of Program Files and starved it.
  # Home children: Desktop is split (Projects handled below), AppData is split into Local and Roaming children.
  foreach ($d in Get-Dirs $env:USERPROFILE) {
    if ($d.Name -in $skipHome) { continue }
    if ($d.Name -eq 'AppData') {
      foreach ($c in Get-Dirs $d.FullName) {
        if ($c.Name -in 'Local','Roaming') {
          foreach ($g in Get-Dirs $c.FullName) {
            if (($c.Name -eq 'Local' -and $g.Name -in $skipLocal) -or ($c.Name -eq 'Roaming' -and $g.Name -in $skipRoaming)) { continue }
            $tasks.Add((New-Task "appdata-$($c.Name.ToLower())" $g.Name $g.FullName))
          }
        }
      }
    } elseif ($d.Name -eq 'Desktop') {
      foreach ($c in Get-Dirs $d.FullName) { if ($c.Name -ne 'Projects' -and $c.Name -notlike 'Warcraft III*') { $tasks.Add((New-Task 'desktop' $c.Name $c.FullName)) } }
    } else { $tasks.Add((New-Task 'home' $d.Name $d.FullName)) }
  }
  $tasks.Add((New-Task 'c-root' 'ProgramData' 'C:\ProgramData'))
  $tasks.Add((New-Task 'c-root' 'C:\tmp (whole)' 'C:\tmp'))
  foreach ($base in 'C:\Program Files','C:\Program Files (x86)') { foreach ($c in Get-Dirs $base) { if ($c.Name -notin $skipPF) { $tasks.Add((New-Task 'program-files' "$base\$($c.Name)" $c.FullName)) } } }
  foreach ($c in Get-Dirs 'C:\') { if ($c.Name -notin 'Windows','Users','Program Files','Program Files (x86)','ProgramData','tmp','$Recycle.Bin','System Volume Information','Recovery','PerfLogs','Documents and Settings') { $tasks.Add((New-Task 'c-root' $c.FullName $c.FullName)) } }
  $art | Where-Object Group -eq 'worktree' | Sort-Object Label | ForEach-Object { $tasks.Add($_) }
  # Whole repo dirs for repo-level totals, minus .claude (worktrees are counted above, and one repo's 240 GB of them timed out the first run).
  # Build dirs inside a repo are still counted twice (repo total and artifact row): never add those two groups.
  if (Test-Path $proj) { foreach ($d in Get-Dirs $proj) { if ($d.Name -in $skipRepo) { continue }; $tasks.Add((New-Task 'repo' $d.Name $d.FullName '/XD .claude')) } }
  $art | Where-Object Group -ne 'worktree' | Sort-Object Label | ForEach-Object { $tasks.Add($_) }
  if (Test-Path 'C:\tmp') { foreach ($c in Get-Dirs 'C:\tmp') { if ($c.Name -eq 'mc_plugins_tag') { continue }; $tasks.Add((New-Task 'c-tmp' $c.Name $c.FullName)) } }
}

# ---- parallel sizing ----
$deadline = $t0.AddSeconds($Budget)
[IO.File]::WriteAllText($OutFile, '')
"tasks: $($tasks.Count), budget ${Budget}s, per task ${PerTask}s, throttle $Throttle, out $OutFile"
$facts | ForEach-Object { "FACT $_" }
$done = 0
$tasks | ForEach-Object -ThrottleLimit $Throttle -Parallel {
  $t = $_; $dl = $using:deadline; $per = $using:PerTask
  $left = [int](($dl - (Get-Date)).TotalSeconds)
  if ($left -le 2) { return [pscustomobject]@{ GB = 0; Status = 'skipped'; Sec = 0; T = $t } }
  $limit = [math]::Min($per, $left)
  $sw = [Diagnostics.Stopwatch]::StartNew()
  $a = "`"$($t.Path)`" NULL /L /S /NJH /NFL /NDL /BYTES /XJ /R:0 /W:0 /MT:4 $($t.Extra)"
  $psi = [Diagnostics.ProcessStartInfo]::new('robocopy', $a); $psi.RedirectStandardOutput = $true; $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
  $p = [Diagnostics.Process]::Start($psi)
  try { $p.PriorityClass = 'BelowNormal' } catch {}
  $out = $p.StandardOutput.ReadToEndAsync()
  if (-not $p.WaitForExit($limit * 1000)) { try { $p.Kill($true) } catch {}; return [pscustomobject]@{ GB = 0; Status = 'timeout'; Sec = [int]$sw.Elapsed.TotalSeconds; T = $t } }
  $m = [regex]::Match($out.Result, 'Bytes :\s+\d+\s+(\d+)')   # 2nd column = Copied: honours /MINAGE, the 1st (Total) does not
  # Exit 8+ also happens on a readable tree with a few access-denied subdirs (Temp does it): keep the size, fail only when no Bytes line came back.
  [pscustomobject]@{ GB = $(if ($m.Success) { [math]::Round([int64]$m.Groups[1].Value / 1GB, 2) } else { 0 }); Status = $(if ($m.Success) { 'ok' } else { 'error' }); Sec = [int]$sw.Elapsed.TotalSeconds; T = $t }
} | ForEach-Object {
  $line = (@($_.GB, $_.Status, $_.Sec, $_.T.Group, $_.T.Label, $_.T.Path) -join $tab)
  [IO.File]::AppendAllText($OutFile, $line + "`n")
  $done++
}
$el = [math]::Round(((Get-Date) - $t0).TotalSeconds, 0)
"finished $done of $($tasks.Count) tasks in ${el}s"
# Ranked digest: the 40 biggest finished entries, then everything that did not finish.
$rows = Get-Content $OutFile | ForEach-Object { $c = $_ -split $tab; if ($c.Count -ge 6) { [pscustomobject]@{ GB=[double]$c[0]; Status=$c[1]; Sec=[int]$c[2]; Group=$c[3]; Label=$c[4]; Path=$c[5] } } }
$rows | Where-Object Status -eq 'ok' | Sort-Object GB -Descending | Select-Object -First 40 | Format-Table GB, Sec, Group, Label -AutoSize | Out-String -Width 200
# Non-overlapping totals for the chart: artifact, screenshots, c-tmp children and the Temp older-than-7d row sit INSIDE other rows, so they are left out.
$ok = @($rows | Where-Object Status -eq 'ok')
$sum = { param($f) [math]::Round((($ok | Where-Object $f | Measure-Object GB -Sum).Sum), 1) }
if ($Mode -eq 'quick') {
$attr = & $sum { $_.Group -in 'appdata-local','appdata-roaming','home','desktop','repo','worktree','program-files','c-root' -or $_.Label -eq 'Temp (all)' }
"GROUP TOTALS (GB): " + (($ok | Group-Object Group | ForEach-Object { "$($_.Name)=" + [math]::Round(($_.Group | Measure-Object GB -Sum).Sum,1) }) -join ', ')
"ATTRIBUTED non-overlapping GB: $attr (robocopy counts hardlinks and sparse files in full, so this can exceed C: used; Windows, pagefile and skipped NEVER-TOUCH dirs are not in it)"
}
$bad = @($rows | Where-Object Status -ne 'ok')
if ($bad.Count) { "NOT FINISHED ($($bad.Count)): " + (($bad | Select-Object -First 25 | ForEach-Object { "$($_.Status):$($_.Label)" }) -join '; ') }
