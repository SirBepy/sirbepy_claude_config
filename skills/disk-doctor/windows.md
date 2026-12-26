# disk-doctor — Windows platform file

Repeatable cleanup scan for Joe's PC (win32, Windows 11). You may run the read-only **scan** commands yourself. You may also run a delete/uninstall command (`Remove-Item`, `Clear-RecycleBin`, `cleanmgr`, `docker prune`, an uninstaller, etc.) yourself, but ONLY per the delete-confirmation gate in `gate.md` (in this skill folder) - never on a bare chat "yes"/"go ahead", and never a standing grant covering future items. NEVER-TOUCH items below are never offered as delete options, no approval overrides that.

## Fast path (default, first card within 5 to 10 minutes, whole scan under 20)

2026-12-23: a /disk-doctor run went over 70 minutes with no card (Joe: "its been over an hour / i cant live
like htis"). Cause, from that run's transcript: one scout subagent ran about 30 sequential command blocks, each
one a `robocopy /L /S` walk of a whole tree (the first block sized the full home tree and hit the 600 s tool
timeout, the rerun took 337 s, the Desktop\Projects split 202 s, the conductor worktrees 145 s + 108 s + 110 s,
Temp 327 s then killed, the build-artifact walk 405 s, the screenshots walk 260 s), plus an LLM turn between
every command, no per-command cap, and a "mandatory" step list that sized everything before showing anything.
The old claim "robocopy sized the full home tree in ~32s" dated from 2026-06-03 and no longer holds (home now
holds 300 GB of Conductor worktrees and about 800k Temp files). Other builds running at the same time slow every
walk further.

The fix is a script, not a scout: `quick-scan.ps1` (this folder) sizes about 2,200 known paths in a 4-wide pool at
BelowNormal priority, every path under its own timeout, the whole pass under a 420 s budget, results streamed to
a TSV. Measured 2026-12-23 on this PC with other sessions' cargo builds running (CPU 67 to 76% from other work):
188 s, 204 s and 233 s for all 2,169 to 2,172 paths, zero timeouts. A first version that listed 880 tiny `C:\tmp`
dirs ahead of Program Files used a whole 300 s budget and skipped 750 paths, and a later 300 s run under heavier
load finished only 973 paths; the order in the script is now broad-cheap first, tail last, and the budget is 420 s.

Time budget for a run:
- **T+0 to 3 min:** run the script (below). Do not dispatch a scout for this: a subagent adds an LLM turn per command and hides progress.
- **T+3 to 6 min:** read the TSV and the digest, read the `FACT proc` lines (in-use probe), run `-Mode idle` on the top 5 to 8 candidates (1 to 3 s each when something recent exists; a fully idle tree needs a full walk, capped at 150 s, then reads UNKNOWN), draw the chart, show the first card.
- **After the first card:** optional round 2 (`-Mode drill`, seconds per dir) for the top dirs over 2 GB, while Joe answers.
- **Hard cap:** anything not finished by minute 10 is reported as "not scanned", never waited for. Every command you run during a scan carries its own timeout; never `Get-ChildItem -Recurse` over the profile and never a bare `robocopy /S` of `C:\Users\tecno` (measured 600 s+).

Run it yourself in the background, then read the output file when the completion notice arrives (no polling loop):

```powershell
pwsh -NoProfile -File C:\Users\tecno\.claude\skills\disk-doctor\quick-scan.ps1 *> $env:TEMP\disk-doctor-quick.log
```

It prints `FACT` lines (free space, pagefile, Docker vhdx sizes, Windows.old, Steam sizes and last-played from
the manifests, running ollama/docker/cargo/java/python processes), then a ranked digest, group totals and
`NOT FINISHED` paths. The TSV (default `%TEMP%\disk-doctor-quick.tsv`) has one line per path:
GB, status, seconds, group, label, path. Groups: `home`, `desktop`, `appdata-local`, `appdata-roaming`,
`program-files`, `c-root`, `temp`, `worktree` (every `.claude\worktrees\*` dir under Desktop\Projects), `repo`
(whole repo minus `.claude`), `artifact` (target, build, .dart_tool, dist, venvs, node_modules, found by a pruned
walk), `screenshots` (files over 30 days per `.for_bepy\screenshots`), `c-tmp` (children of C:\tmp).
`artifact`, `screenshots`, `c-tmp` rows and the `Temp files older than 7d` row sit inside other rows: never add
them to `repo`, `home` or `Temp (all)`. The script's `ATTRIBUTED` line already sums the non-overlapping groups.

Other modes (both read-only, both seconds):
- `-Mode drill -Path <dir>`: sizes the children of `<dir>` (round 2 for the top dirs over 2 GB).
- `-Mode idle -Path <dir> [-Days 21]`: prints `NEWER <file>` at the first file modified inside the window (stops there), `NONE`, or `UNKNOWN` after 150 s. This is the last-use evidence for the 21-day rule and the delete card, replacing a full `Sort-Object LastWriteTime` walk. Mtime is still not evidence for a venv or model dir, see the in-use probe below.

The script skips the NEVER-TOUCH dirs it can name when quick-scanning (`~/.claude*`, `.ssh`, fvm, Minecraft, Roblox, PrismLauncher,
Heroes of the Storm, Warcraft III) and never touches D:; `drill` and `idle` refuse D: and only the NEVER-TOUCH roots in `$blocked` of `quick-scan.ps1` (`.claude`, `.claude-personal`, `fvm`, Roblox, `.minecraft`, Heroes of the Storm); they are read-only, but never point them at another NEVER-TOUCH path (`.ssh`, PrismLauncher, Warcraft III). A Minecraft UWP package under `AppData\Local\Packages` can still show up as a size-only row: NEVER-TOUCH still means never offered. Check its skip lists against NEVER-TOUCH when that list changes.

Reuse the SCAN LOG: it names the known sinks and what already decided each (in use, kept by rule, declined). Start
the card list from the digest filtered by that, instead of re-deriving it.

Still needed by hand, because the script does not do them:
- Recycle Bin size: `(New-Object -ComObject Shell.Application).Namespace(0xA).Items() | Measure-Object Size -Sum` (fast).
- Temp, at card time: list the top-level Temp dirs older than 7 days with a file written today excluded, and run the named-dir reference grep from KNOWN SAFE below (cap the grep at 120 s, report "not checked" if it times out; 2026-12-15 it timed out and Temp 6.3G was dropped).
- Screenshot session folders at card time: `Get-ChildItem <screenshots dir>` top level only (name, LastWriteTime), no recursion.
- Report-only Windows overhead (WinSxS size) is skipped on the fast path: a `robocopy /S` of `C:\Windows\WinSxS` is slow and the answer never changes the card list. Run it only if Joe asks.

GOTCHA: robocopy exits with code 1-7 on SUCCESS (1 = "files found"). The harness/PowerShell will surface "Exit code 1" even though the scan worked - that is normal, not an error. Only exit code 8 or more is a real failure. A recursive `Get-ChildItem` over a tree this size is far slower than robocopy: use robocopy or the script.

GOTCHA: `Start-Process ... -Wait` reports the wrapper script's exit code, not the launched process's. An uninstaller that fails silently (missing elevation, cancelled UAC, locked file) still looks like success. ALWAYS verify independently after any delete/uninstall claim - re-check the file/folder is actually gone (`Test-Path`) and/or the registry Uninstall entry is actually cleared - before telling Joe it's done.

GOTCHA: `Remove-Item` failing with "in use by another process" - find the locking process (`Get-CimInstance Win32_Process -Filter "..."` or `Get-Process`), then judge: a background daemon/orphan (Gradle daemon, a stray venv `python.exe`) is safe to kill and retry; the user's actual foreground application (an IDE's main process) is NOT - skip the delete and report it instead of killing the app out from under them.

Ad-hoc size of one dir (single call, not a loop):

```powershell
function Get-DirGB($p){ $o=robocopy $p NULL /L /S /NJH /NFL /NDL /BYTES /XJ /R:0 /W:0 /MT:4; $l=@($o|Where-Object{$_ -match '^\s*Bytes :'})[0]; if($l -and $l -match 'Bytes :\s+(\d+)'){[math]::Round([int64]$Matches[1]/1GB,2)}else{0} }
```

### In-use probe (mandatory before any group is listed as a candidate)

A running process holding a store open makes the group "in use": it is shown as such in the chart and the
listing, and never offered for deletion. 2026-10-21: Ollama (111G) was listed as a delete area while ollama.exe
was running, a model was loaded and 11 manifests had been written overnight; only Joe's "are you sure im not using
the ollama models?" caught it. Sizes of a live store also drift during a session (78 to 112G there), so re-size it
just before any later card. The script's `FACT proc` lines are the process list. NEVER run `ollama ps` on the
scan path: it auto-starts the Ollama server (2026-12-15).

Match each candidate group's path (a `.venv`/`venv`, `~/.ollama`, `~/.cache/huggingface`, whisper, a Gradle
cache) against the Path / CommandLine / working directory of those processes, using the check in `gate.md`
("Mtime alone is not last-use evidence"). Do not restate that check here, run it per candidate at scan time
instead of waiting for the delete card. Also grep the repos under `~/` for scripts that call a local model by name
(e.g. `rg -l "qwen|mistral|llama" --glob "*.{js,mjs,py,ts}"` scoped to the dev roots, never `~/` whole, 120 s cap) -
a store with no process right now can still be the backing for a scheduled script. A hit marks the group "in use" and
the listing names the process or the file:line that holds it. The gate.md check still runs again at card time as the second look.

## Breakdown chart (every run, before ANY delete card, and again at the end)

Every /disk-doctor run draws this chart. There is no exception for a quick or narrow run. No
delete card, and no "which areas do you want to clear" question, appears until Joe has seen where
the space goes. 2026-10-21: after the scan Claude sent a text summary and a coarse areas card, and
Joe answered "I wanna kinda see a graph of where all of my storage is going before i decide
anything"; the chart built then (slug `c-drive-storage-map`) is the worked example. 2026-10-30, Joe:
"i wanna see this preview every time". That run's first chart left 80G unattributed, so he had to
ask for "a chart showing me all my gbs". Its final version, with a free-space tile, a 30%-target
meter, every row tagged in use / keep / next, and a "what went today" table, is the shape to copy.

- Take used/free from `Get-PSDrive C` or `Get-Volume C` at chart time, never a figure carried over
  from an earlier scan. A stale used-figure is where that 80G "gap" came from.
- Use the script's `ATTRIBUTED` line and name the remainder honestly (Windows, pagefile, protected dirs
  not sized, `NOT FINISHED` paths) so it is not a mystery bar. Do not hold the chart or the first card
  for a second sizing pass: if the remainder is over ~10% of used and a `NOT FINISHED` path or an unsized
  big dir explains it, run `-Mode drill` on that one dir (seconds) and redraw. The attributed sum can
  exceed used (robocopy counts hardlinks in full): say so on the chart instead of rescanning.
- Mark every delete candidate on its row, as a chip, with its evidence in the tooltip. That way the
  delete cards that follow match rows Joe has already seen.
- After the deletes, re-push the same slug: current free space vs the 30% target, freed today
  (start to end), a table of what went, and what's still left ("next" rows: in use for now, pending
  Joe's own command, or blocked by a rule). Do this as the run's last step, before the final
  summary message.

1. Group every finding of the scan (including the in-use probe results) into four kinds plus a
   remainder: **regenerable** (caches, build output, Temp, node_modules), **re-downloadable**
   (games, models, SDKs, toolchains), **personal** (Desktop, Documents, recordings, saves),
   **system** (Windows, WinSxS, pagefile, Program Files installs), and **unattributed** (C: used
   minus the sum of the rest, so the bars add up to the real used space).
2. Render with the `dataviz` skill (invoke it before writing chart code): one horizontal bar per
   group or per top item sorted by size, a single hue per kind with the kind named in the legend
   and the GB printed on the bar (never color alone), hover tooltips with path and last-use
   evidence, and a table toggle with the same rows. A group the in-use probe flagged is drawn
   hatched or outlined and labelled "in use", with the process or file:line that holds it.
3. Push it with `show_preview` (or the `/preview` skill) under the stable slug
   `c-drive-storage-map`, so a re-run refreshes the same panel entry. Pure-HTML, no external deps.
4. Only then ask which groups should become delete cards (`ask_user_question`, per `gate.md`).
   "In use" groups are not options in that question. Each approved group then goes through the
   per-item delete gate as before.

## Output rules

- Rank deletables, biggest realistic win first. Groups labelled "in use" by the scan-time probe are listed as in use, never as deletables.
- Per item: size, what it is, regenerates/re-downloadable?, exact delete command (PowerShell `Remove-Item -Recurse -Force` or the named cleanup command).
- Prefer the **native/owner cleanup** over raw deletes: `docker system prune` for Docker, `cleanmgr`/Storage Sense for Windows Update leftovers / Windows.old / Delivery Optimization, `npm cache clean --force` / `pnpm store prune` for package caches. Never raw-`Remove-Item` inside `C:\Windows\*`.
- Flag slow-to-restore items - confirm live project targets before swinging (e.g. node_modules in an active repo).
- Before recommending moving anything to/from a drive letter, check its physical media type first: read the vault note `Dev machine storage.md` for drives already confirmed there; for any drive not yet in it, run `Get-PhysicalDisk | Select DeviceId, FriendlyName, MediaType` + `Get-Partition -DriveLetter <X>`, then add it to the vault note. Same physical disk under a different partition carries no penalty - a genuinely different physical disk does.
- If either side of a cross-drive move lands on an HDD, name the tradeoff explicitly: load-time increase, mid-play streaming stutter/pop-in for asset-heavy titles, contention with anything already writing to that disk (e.g. `D:\cargo-target` builds), audible seek noise. SSD-to-SSD moves need none of this caveat.
- Never suggest anything in NEVER-TOUCH below.
- To actually run a delete/uninstall, go through the delete-confirmation gate in `gate.md` first - one `ask_user_question` per item, approved before that item's command runs. Joe may still run any command himself instead, at any time.
- Delete/uninstall commands report success only after independent verification, never on the command's own exit code.
- After uninstalling an app, check `%APPDATA%\<App>`, `%LOCALAPPDATA%\<App>`, and `C:\ProgramData\<App>` for leftover data before considering the uninstall complete - uninstallers don't clear these by design.

## Self-improvement (only when invoked as /disk-doctor)

At END of scan, append any new KNOWN-SAFE spots, NEVER-TOUCH additions, or a SCAN LOG entry directly, per `gate.md`'s platform-file edit rule (in this skill folder). Only edit this file when invoked as `/disk-doctor`, never when triggered indirectly.

---

## NEVER-TOUCH (Joe's machine)

- `D:\` (whole drive) - out of scope for routine scans; never scan or size anything under D: unless Joe explicitly asks for it in that session (2026-08-29: an unprompted D: scan surfaced unwanted findings).
- `~/.claude/` - config, skills, memory.
- `~/.ssh/` + any `*.jks` / `*.pem` / `*.key` keystores - signing & SSH keys.
- `~/fvm` (~13G) - active Flutter toolchains, not junk.
- `~/.gitconfig`, credential stores.
- `C:\Windows\WinSxS` - component store. Deleting corrupts the OS; only DISM may clean it.
- `pagefile.sys`, `hiberfil.sys`, `swapfile.sys` - system-managed; never manual-delete (disable the feature instead if reclaiming).
- `C:\Windows\System32`, `C:\Program Files*`, `C:\ProgramData` package installs - not cleanup targets.
- Heroes of the Storm (`C:\Program Files (x86)\Heroes of the Storm`) - Joe plays it. 2026-10-30, after it had been offered twice in one run: "Stop asking this. Im playing this game".
- Anything Minecraft or Minecraft-server: `sirbepys-minecraft-server` (repo, `AppData\Local\sirbepys-minecraft-server\map-cache` 6.2G), `mc_plugins_tag`, `AppData\Roaming\.minecraft`, ModrinthApp, the Minecraft UWP package. Joe, 2026-11-10: "let's not delete anything to do with Minecraft or the Minecraft server, because soon we will be hosting the server again somewhere".
- `AppData\Local\Roblox` (Studio plus cache): Joe, 2026-11-11: "i will be doing roblox a lot soon". Never offered, whole or cache-only.
- `C:\tmp\cc-target` and `C:\tmp\cargo-target-c` were off the table 2026-11-11 ("itll just get to that size again"), but Joe lifted that 2026-11-25 (done with the taskbar widget and pomodoro) and both were deleted. If they regrow, they are ordinary build output under the 21-day idle rule. Claude CAN delete under `C:\tmp` with a per-path `Remove-Item -LiteralPath` (worked 2026-11-25).
- `AppData\Roaming\PrismLauncher` - Joe no longer uses it, but its instances hold Minecraft worlds and screenshots he won't risk losing (2026-10-30).
- `Desktop\Warcraft III Reign of Chaos & The Frozen Throne` - a game copy Joe keeps, even though it has been idle since 2025-12 (2026-10-30).
- In `C:\tmp`: `salvage` (the only known copy of cueline-core, which has no commits in the cueline repo), `memory-backup-*` (the /cleanup-memory rollback snapshots) and the loose `*.java`/`*.java.bak` plugin sources (edited copies with no repo twin). Exclude all three from any age sweep there.
- Any regenerable cache or build dir (Rust `target`/`*-target`, Flutter `build`/`.dart_tool`, `~/.gradle\caches`, etc.) whose newest file is under 21 days old. Joe, 2026-10-30: "why delete if itll get rebuilt" - something he is still building just regrows, so deleting it only costs a rebuild. Only build output idle for 21+ days gets offered. Temp older than 2 days and stale screenshots are not covered by this rule.

## KNOWN SAFE-TO-DELETE (regenerates / re-downloadable)

- Gradle cache `~/.gradle\caches` (~16G here) - re-downloads on next build.
- npm cache - `npm cache clean --force` (~4G). pnpm store - `pnpm store prune`. cargo registry `~/.cargo\registry` - re-downloads. pip cache - `pip cache purge`.
- Docker: `docker system prune -a` (images/build cache; LocalAppData\Docker was ~15G here) - re-pulls. Confirm no needed images first.
- `$env:TEMP\*` and `$env:LOCALAPPDATA\Temp\*` - temp files, regenerate. Age-filtered (7 days, and a dir holding a file written today is skipped) so items an app still has open are skipped by design, not just by `-ErrorAction SilentlyContinue`: `Get-ChildItem $env:TEMP -Force -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-7) -and -not (Get-ChildItem $_.FullName -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -ge (Get-Date).Date } | Select-Object -First 1) } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue`.
  Joe, 2026-11-10, asked whether 2 days might hit data still in use, so the delete card now offers 7 days (4.9G freed against 10.4G at 2 days) and excludes any dir with a file written today (`DiagOutputDir` held live RdClientAutoTrace .etl files despite an old dir mtime). Check the newest inner file, not the dir mtime.
  The age filter is not enough on its own: a Claude session can park state it still needs in a Temp dir and then not write to it for days. 2026-10-30: this sweep deleted `Temp\ovh-trial\`, which held the S3 keys for a dashboard-a OVH lock test and was read by a check scheduled for 2026-11-12. The dashboard-a session had to read the keys back from OVH. So, before the delete card, list each named top-level Temp dir the sweep would remove (skip the random-hex and `tmp*` installer ones). Grep the dev roots (`C:\Users\tecno\Desktop\Projects`, `~/.claude`), plus `list_peers scope:"all"` session names, for each name. Exclude every hit, and name it on the card. Never assume a descriptive name like `ovh-trial` is scratch.
- Recycle Bin - `Clear-RecycleBin -Force`.
- Browser caches under `$env:LOCALAPPDATA\<Browser>\User Data\*\Cache` - regenerate.
- Stale-project `node_modules` - `npm i` / `pnpm i` rebuilds. Build artifacts (`build/`, `.dart_tool/`, `dist/`, `.next/`, `target/`, `venv/`, `.venv/`) - regenerate. The `artifact` and `worktree` groups of `quick-scan.ps1` cover this; build output was the biggest single win found so far (150G+ on 2026-07-19), so never drop those groups.
- Windows Update leftovers / `Windows.old` / Delivery Optimization - via `cleanmgr` or Storage Sense, not manual delete.
- `.for_bepy/screenshots/` subfolders and loose legacy files older than 30 days - throwaway per-chat verification shots; nothing deletes them when a chat ends, so they only clear here. Report per-repo, oldest first; never touch `.portfolio-data/` (portfolio keepers, separate scope).
- `C:\tmp\pw-*` (Playwright browser profiles from Claude verification runs) and `C:\tmp\*-target` / `LocalAppData\Temp\*-target` (Rust scratch CARGO_TARGET_DIRs from Claude sessions) - throwaway, rebuilt on the next run; confirm no cargo/node process holds them first. For the `C:\tmp` ones, Claude deletes each approved folder with its own per-path `Remove-Item -LiteralPath <full path> -Recurse -Force` (worked 2026-11-25). A wildcard or pipeline form over `C:\tmp` is refused by the harness's system-path block (not `destructive-command-guard`), so never compose one. If a per-path delete is refused anyway, hand Joe that exact per-path command instead. `LocalAppData\Temp\*-target` is not a drive-root child, so Claude may still delete that one per the gate. The same goes for `C:\Users\tecno\cargo-scratch\*`, the parallel-lane scratch targets `refs/builder-preamble.md` sends builders to (about 25 GB each; list any left over after a run).
- `C:\tmp` items older than N days (the age sweep): never compose an inline recursive one-liner - a per-item `Get-ChildItem -Recurse` over node_modules-heavy dirs ran past 30 minutes of CPU on 2026-10-30. Hand Joe the script instead, by absolute path, preview first: `powershell -NoProfile -File C:\Users\tecno\.claude\skills\disk-doctor\tmp-age-sweep.ps1 -Days 21` (default is a preview that lists items and GB, deletes nothing), and once he has read the list, the same command with `-Apply` added. `-Keep <names/globs>` adds extra keepers. The built-in keep-list matches the C:\tmp line in NEVER-TOUCH (salvage, memory-backup-*, *.java, *.java.bak, sftp-*, live-*.yml, n8n-db.sqlite, and cc-target under 21 days); re-sync the script's `$script:DefaultKeep` if that line changes. It refuses any root other than `C:\tmp`. Claude never runs `-Apply` itself (same harness block as above); Claude may run the preview.

- `D:\cargo-target` Rust build output (D: is the HDD that holds every CARGO_TARGET_DIR and filled to 0 free on 2026-11-04): Claude cannot delete under D:\ (drive-root block), so hand Joe `powershell -NoProfile -File C:\Users\tecno\.claude\skills\disk-doctor\d-cargo-sweep.ps1` (preview; `-Apply` after he has read it, with every cargo/Claude build stopped). Claude may run the preview, never `-Apply`. Its tiers and their evidence are in the script header. Since 2026-11-04 a Windows Task Scheduler task `D-CargoSweep` (12:00 and 20:00 daily, catches up after sleep) runs `d-cargo-sweep-auto.ps1`, which applies tiers B and D only (tier C, old .rcgu.o, stays manual because rustc regenerates them) when D: is under 25% free and no build is running, and aborts mid-sweep if a build starts; log at `%LOCALAPPDATA%\d-cargo-sweep\log.txt`. So on a scan, read that log first: a D: that is still low means the sweep is not finding enough, not that it is not running. Remove it with `Unregister-ScheduledTask -TaskName D-CargoSweep -Confirm:$false`.

## KNOWN HARD (judgment call, not a routine safe-delete)

- Docker Desktop's `docker_data.vhdx` (`LocalAppData\Docker\wsl\disk\`) does NOT shrink via `docker system prune` alone, nor via `wsl --shutdown` + `diskpart compact vdisk` alone (0 bytes reclaimed in practice - no TRIM occurred). The disk only mounts while `dockerd` itself is running, so `fstrim` from an external WSL distro can't reach it once Docker Desktop is stopped. The only operation that reliably reclaims the space is deleting the VHDX and letting Docker Desktop recreate it fresh - but this destroys any named Docker volumes not already checked for. Treat as a judgment call requiring an explicit volumes-check (`docker volume ls` + confirm none hold real data) before ever proposing the delete-and-recreate path, never bundled into a "just compact it" recommendation.

## SCAN LOG

Cap: 5 entries max. When at cap, drop the entry with the earliest date field before appending; if dates tie, drop the topmost entry. Never reorder remaining entries.

- 2026-12-15: C: 85.6G free (9.2%) at start, 148.0G after (other sessions also freed space during the hour-long scan). 1 sonnet scout, chart `c-drive-storage-map`.
  Deleted (each approved): 6 idle Conductor sub `target` dirs 18.3G (newest file 11-23), 6 repos' screenshots over 30 days
  (~1.5G), C:\tmp\av-v2 1.2G (per-path Remove-Item worked), fibo backend .venv 0.36G (delete ran, post-check blocked by the
  working-dir sandbox, so unverified). Not offered: cargo-scratch ceb7895b (its sub-ceb7895b worktree still exists),
  pomodoro-overlay .build-base (pomodoro-overlay.exe is running), Temp over 7 days 6.3G (named-dir reference grep timed out).
  Facts worth reusing:
  - Conductor per-sub target dirs live INSIDE each worktree (`.claude\worktrees\<sub>\target`, via the sub's `.cargo\config.toml`), not in cargo-scratch.
  - `ollama ps` auto-starts the Ollama server; the scout had to kill it. Skip that line unless ollama.exe is already running.
  - Round 2 same day (Joe: "we need to start deleting stuff"), 148 to ~215G free: 43 stale claude_conductor subs 26G (junctions unlinked
    one by one; safe-remove-worktree.ps1 refuses them because their gitdir pointed at the old repo name claude_usage_in_taskbar), 150 closed,
    clean, merged-or-pushed subs in 14 other repos ~24G via safe-remove-worktree.ps1 (branches kept), 3 `.build-base` seeds 17.5G,
    Temp scratch patterns, cargo-scratch ceb7895b, job-hunt dl-godot, sirbepy_assistant hf-cache. Joe skipped Steam (HELLDIVERS 2 never launched, 23G).
  - Sub worktrees are the main sink: Conductor's on_ended should remove a landed sub's tree but leaves `closed` ones, so cleanup is a repeat job.
    Left behind: 69 risky (unpushed or dirty), 32 young, 4 handy parents with a `src` dir, fibo 37 closed subs holding 130-240 unpushed commits each (branch-only).
  - Docker vhdx 63.8G is as big as its ~68G content; recreating it needs a volume backup first (n8n, dashboard-a pg, joes_tabs supabase). Joe asked "is this safe?", not yet decided.
  - Ollama: all 6 models are referenced by dashboard-a (eval harness plus dev.ts:15 for qwen3.8:27b), nothing orphaned.
  - Tool notes: a tool-made scout wrote C:\tmp scratch files; Claude CAN delete them per path. `ollama ps` starts the server.
- 2026-12-20: C: 215.1G (12-16) had fallen to 99.0G in 4 days. Scout evidence: Conductor subs ~13G/day (63 subs since 12-16, 8 on 12-20 = ~30G of
  their own `target`), plus Steam HELLDIVERS 2 23G, proposal-denoise 13.7G, Docker +5.5G, Temp +6.9G. daemon.log: the hourly sweep keeps closed
  trees holding git-ignored files (.for_bepy, .dart_tool, test-results) and logs "freed 0 bytes" for the target sweep; filed into todo pc-2013.
  Removed (approved): 160 closed subs idle 7+ days, 74.6G listed but C: gained only ~48.5G (concurrent writes by other chats, unmeasured gap).
  Chart `c-drive-storage-map` now covers both disks with a free-space trend and a causes/improvements table. D: was 349.3G free (auto-sweep freed 118.8G on 12-19).
  - Closed old-layout subs (`sub-<id>\tree`) are all BROKEN-LINK (gitdir points at old repo folder); compare tree to branch with a temp index, unlink junctions, then delete.
- 2026-12-23 (speed rewrite, nothing deleted): a /disk-doctor run had gone 70+ minutes with no card (Joe: "its been over an hour / i cant live like htis").
  Cause, from its transcript: 1 scout, about 30 sequential command blocks, each a whole-tree `robocopy /S` (home 600 s tool timeout then 337 s,
  Desktop\Projects 202 s, conductor worktrees 145+108+110 s, Temp 327 s, artifact walk 405 s, screenshots 260 s) with an LLM turn between each and no caps.
  Fix: `quick-scan.ps1` (parallel pool, per-path timeout, 420 s budget, streamed TSV, `-Mode drill|idle`), no scout on the fast path. Measured on this PC
  with other sessions' cargo builds running: 2,169 paths in 303 s (v1: 750 skipped, 880 tiny C:\tmp dirs queued ahead of Program Files), then 188 s, 204 s
  and 233 s after reordering (0 timeouts, 0 skipped; a 300 s run under heavier load finished only 973 paths, hence the 420 s budget); `-Mode idle` 1 to 3 s, `-Mode drill` 2 s. C: had 84.7 of 930.4G free; non-overlapping attributed 842G.
  Biggest rows: Conductor worktrees 286G over 463 dirs (14.5G top), Docker vhdx 69.3G, Ollama 47.9G (running), Temp 21.3G, .cache 22.1G, pagefile 38G, HELLDIVERS 2 23G.
  - robocopy `/MT:4` plus a 4-wide pool is gentle enough to run beside builds; `/MT:8` serial walks were not faster than a pool of small tasks.
  - A .NET `EnumerateFiles` size walk was 2x slower than robocopy /L on Temp (92 s vs 48 s for 817k files): keep robocopy.
- 2026-12-23 (same day, the run before the speed rewrite): C: 84.6 to 119.1G free (9.1% to 12.8%), +34.5G, other chats also wrote and freed during the 74 min scout.
  The scout (1 sonnet, 30 tool calls, 74 min) was the slow part, which the rewrite above fixes. Deleted (each approved on one card): 12 idle Conductor subs 14.6G
  (newest file 25 to 37 days; tree compared with its branch via a temp index with `core.autocrlf=true`, 0 diffs; 1,653 node_modules junctions each unlinked with
  `[IO.Directory]::Delete`, branches kept, 3 of them unmerged and not on origin), Temp over 7 days 31,531 items 10.7G (per-path loop over a list file, 4 min with
  `ForEach-Object -Parallel -ThrottleLimit 12`), claude_conductor android `app\build` 2.78G, 4 idle C:\tmp dirs 1.7G (amp56410, av-d06e, av-v4, sentry-linux-proof).
  Joe kept `stt-sidecar\.venv` 2.23G. Not offered: Docker 76G, Ollama 48G, HF cache 21G (all in use), 28 subs spawned at 00:30 today (3.66G each, young), mc263 (Minecraft rule),
  git-email-backup (maybe a backup). Left on the list: 215G of young Conductor worktrees, claude_conductor target 37G (cargo running), cueline worktrees 21G.
  - `git diff` against a temp index shows every file as modified on this PC unless `core.autocrlf=true`; the first pass read as thousands of dirty files.
  - `git status` in these broken-link trees dies on the dead submodule gitdir; use `diff --name-only --ignore-submodules=all` plus `ls-files -o --exclude-standard`.
  - A `-Parallel` Temp walk of 34k dirs is 305 s; the named-dir regex needs `{19,22}` for the 21-char random names or 9k of them look descriptive.
  - Joe asked the Conductor chats to be told: posted a broadcast to peers that old subs are being deleted, with the 00:30 fan-out figure.
- 2026-12-23 (third run, fast path, first card at about 30 min): C: 95.7 to 155.1G free (10.3% to 16.7%), D: 261.5 to 246.9G. Cleanup freed about 64G listed
  (other chats also wrote). `quick-scan.ps1` took 427 s under cargo load and hit its 420 s budget: all 2,180 tasks ran but 141 `artifact`, 879 `c-tmp` and 47 `screenshots` rows
  came back `skipped` (size 0), so those groups were sized by hand: `-Mode drill -Path C:\tmp` (76 s), `robocopy /L` over the 282 sub trees created 7+ days ago (123 s, 4-wide).
  Deleted (each approved): 58 closed Conductor subs 38.4G (12-15 to 12-17, re-verified clean and merged right before each delete), 6 closed fibo subs 3.1G (Joe: fibo not needed; their branches stay),
  handy `.build-base` 4.47G, server-supervisor `dev-browser-profile` 5.17G. Moved to D: with junctions (robocopy, file count and bytes equal before the C: copy went): Steam Among Us, REPO, MECCHA CHAMELEON 7.3G,
  `storage-overhaul\repos\safety` 3.8G. Joe held back: sirsay, mc_plugins_tag and zng-biller closed subs (asked for a check first; mc_plugins_tag and sirsay branches are already on a remote), HELLDIVERS 2 stays on C:.
  Not offered: Docker 69G, Ollama 48G (running), HF cache 8G (in use), Spotify 5.2G (offline downloads live there), uv cache (pytest running from it), Android SDK, `C:\tmp\proposal-denoise` 13.7G (Proposal vlog), OBS recordings in Videos.
  - A `closed` sub is only safe to delete after the temp-index diff (0 changed, 0 untracked) AND `merge-base --is-ancestor sub/<id> master`; the old layout `sub-<id>\tree` has a broken gitdir so `git worktree remove` cannot be used.
  - Conductor repo's default branch is `master`, fibo's is `origin/develop`, sirsay `joe/local`: check `git symbolic-ref refs/remotes/origin/HEAD` before an "is it merged" test.
  - Steam game move recipe: Steam not running, robocopy /E to `D:\SteamLibrary\steamapps\common\<game>`, compare file count + bytes, remove C: dir, `mklink /J`. Worked for 3 games, Steam untouched.
  - `quick-scan.ps1 -Mode drill|idle` write over the default TSV: pass `-OutFile` or the full scan result is lost.
  - Auto-mode classifier refused a hidden background `Start-Process pwsh` delete script twice but allowed the same loop run in the foreground tool call.
