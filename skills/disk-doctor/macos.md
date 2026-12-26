# disk-doctor — macOS platform file

Repeatable cleanup scan for Joe's Mac (darwin/arm64). You **advise**, and delete only the items Joe approves one by one on a card (`gate.md`); Joe runs every other delete.

## How to run a scan

**Dispatch, don't run inline.** Send the scan commands for this round to a `general-purpose` subagent,
`model: sonnet`, prompted to run the listed commands and return only a digested summary (dirs/caches
over ~1GB with sizes) - never raw `du`/`find` dumps into the main thread. One subagent call per round
(initial sweep, then a separate one per drill-down round) keeps the back-and-forth Joe-steered without
a monolithic report. Paste the canonical preamble from `refs/builder-preamble.md` into the dispatch
prompt (it's read-only, so the `READ-ONLY DISPATCH` opt-out applies) -
`hooks/dispatch-preamble-guard.py` rejects a prompt missing its markers.

Run in parallel, then rank findings by payoff (GB freed × ease × reversibility):

**Free-space floor (read before running anything below).** Run `df -h /` first and read the Avail column. Under 4Gi: skip the `xcrun simctl runtime list` line entirely, and say in the report that it was skipped. That command WRITES to disk: it triggers a CoreSimulator service reconciliation ("Install Started ... Install Succeeded", about 700MB) and, observed twice on 2026-09-18, it took a 1.7Gi volume to zero bytes (every later command, even `df`, then failed ENOSPC) and `-j` cost 700MB again at 4.2Gi. The `du`/`find` lines below only read. A scan under the floor is a partial report that lists which checks were skipped; it never aborts mid-sweep.

```bash
df -h /                                                                                                                   # free space first; its Avail gates the simctl line below (see floor above)
du -sh ~/* 2>/dev/null | sort -rh | head -25                                                                              # home top dirs
du -sh ~/Library/Caches/* 2>/dev/null | sort -rh | head -15                                                              # all caches (dynamic, no hardcoded names)
du -sh ~/Library/Application\ Support 2>/dev/null                                                                        # app data (not caches - separate blind spot)
du -sh ~/Library/Developer/Xcode/DerivedData 2>/dev/null                                                                 # Xcode build artifacts
[ "$(df -k / | awk 'NR==2{print int($4/1048576)}')" -ge 4 ] && xcrun simctl runtime list   # WRITES ~700MB (CoreSimulator reconcile), only with >=4Gi free; -j (UUIDs for delete) writes too. Prefer ls/du on AssetsV2 below for sizes
du -sh ~/Library/Developer/CoreSimulator 2>/dev/null
find ~ -maxdepth 6 -name node_modules -type d -prune 2>/dev/null | xargs du -sh 2>/dev/null | sort -rh | head -10        # maxdepth 6 caps runtime on large repos
du -sh ~/Downloads ~/.Trash 2>/dev/null
# Screenshot session folders - nothing deletes these when a chat ends; flag anything over 30 days
find ~ -maxdepth 8 -type d -path '*/.for_bepy/screenshots' 2>/dev/null | while read -r d; do find "$d" -mindepth 1 -maxdepth 1 -exec sh -c 'days=$(( ($(date +%s) - $(stat -f %m "$1")) / 86400 )); echo "$days days  $(du -sh "$1" | cut -f1)  $1"' _ {} \; ; done | sort -rn
find /System/Library/AssetsV2 -maxdepth 1 -name "*iOSSimulator*" 2>/dev/null | xargs du -sh 2>/dev/null
```

Avoid `sudo du` - it blocks on a password prompt in this harness.

In-use probe, run at scan time before listing any group as a candidate: `pgrep -fl 'ollama|python|java|node|Simulator|Xcode'` plus `ollama ps` if present, then match each candidate path (a venv, `~/.ollama`, a model cache, `~/Library/Developer/CoreSimulator`) against those processes' command lines (`ps -axo pid,command | grep <path-fragment>`). A match marks the group "in use": list it as such, never as a deletable. `gate.md` ("Mtime alone is not last-use evidence") holds the full check; this step runs it at scan time rather than at card time.

### Breakdown chart (after the scans, before any command suggestion)

Before offering any delete command, show where the space goes: group findings into regenerable / re-downloadable / personal / system plus an unattributed remainder (used space minus the sum), render with the `dataviz` skill (one hue per kind, GB printed on each bar, tooltips, table toggle, "in use" groups outlined and labelled), and push it via `show_preview` or `/preview` under slug `mac-storage-map`. Only then ask which groups Joe wants commands for. Worked example on Windows: `windows.md`, "Breakdown chart".

### Second-pass drill-down

After the initial scan, drill into the **top-3 home dirs exceeding 2GB**:

```bash
du -sh <dir>/* 2>/dev/null | sort -rh | head -10
```

Hard cap: 3 dirs max regardless of how many exceed the threshold. Skip `~/Library` if it appears in top-3 (it is an aggregator; its contents are already covered by the dedicated cache, AppSupport, and simulator commands) - substitute the next qualifying dir.

## Output rules

- Rank deletables, biggest realistic win first.
- Per item: size, what it is, regenerates/re-downloadable?, exact delete command.
- Flag slow-to-restore items (sim runtimes) - confirm live project targets before swinging.
- Never suggest anything in NEVER-TOUCH below.
- Offer to write commands; Joe runs them. Claude runs a delete only for an item Joe approved on a card (`gate.md`).

## Self-improvement (only when invoked as /disk-doctor)

At END of scan, append any new KNOWN-SAFE spots, NEVER-TOUCH additions, or a SCAN LOG entry directly, per `gate.md`'s platform-file edit rule (in this skill folder). Only edit this file when invoked as `/disk-doctor`, never when triggered indirectly.

---

## NEVER-TOUCH (Joe's machine)

- `~/*.jks` keystores (test-keystore, kto-keystore, github-builds-keystore, some-old-key) - signing keys, loose in home.
- `~/josipm.gitlab.ssh` + `.pub` - SSH keys.
- `~/github-recovery-codes.txt` - account recovery.
- `~/fvm` (~1.7G) - Flutter version mgr, active toolchains. Not junk.
- `~/.claude/` - config, skills, memory.
- `~/Library/Application Support/Google/Chrome` - Chrome profile (cookies, history, bookmarks, passwords, extensions). Deletion = signed out + lost data.
- `~/.gradle/caches/` and `~/.gradle/wrapper/dists/` - Gradle dependency cache + wrapper distros. Wiping forces re-download of Android Gradle Plugin + transitive deps on next `flutter build appbundle`. Hundreds of MB, ~20-30 min on Apple CDN, and the first retry usually fails with DNS errors before succeeding.
- `~/Library/Developer/Xcode/UserData` and `~/Library/Developer/CoreSimulator/Devices` - Xcode user state + sim devices. Don't blow these away - sim devices contain app installs, keychains, screenshots, simulated location, granted permissions. Re-creating costs time and breaks any in-flight testing flow.

## KNOWN SAFE-TO-DELETE (regenerates / re-downloadable)

- iOS Simulator runtimes via `xcrun simctl runtime delete <id>` - re-download from Xcode. Biggest win (~38G in `/System/Library/AssetsV2/com_apple_MobileAsset_iOSSimulatorRuntime`). GOTCHA: `simctl delete <id>` (no `runtime`) errors "Invalid device" - that subcommand is DEVICES only. Get runtime IDs from `xcrun simctl runtime list -j`. Deletion is async (shows "Deleting"). 17.5≈7.3G, 18.5≈8.8G.
- Orphan sim devices: `xcrun simctl delete unavailable` (did nothing on 2026-05-23 - no orphan devices, weight was in runtimes not devices).
- `~/Library/Caches/*` entries not in NEVER-TOUCH - all regenerate.
- Stale-project `node_modules` - `npm i` rebuilds.
- `.for_bepy/screenshots/` subfolders and loose legacy files older than 30 days - throwaway per-chat verification shots; nothing deletes them when a chat ends, so they only clear here. Report per-repo, oldest first; never touch `.portfolio-data/` (portfolio keepers, separate scope).
- Tauri `src-tauri/target` dirs (Rust build artifacts, regen with `cargo build`). Found 6.7G in claude_usage_in_taskbar.
- Tauri `src-tauri/target/debug` REGROWS FAST and is the recurring #1 target on this machine: 6.7G (2026-05-25), 16G (2026-09-05), 16G again (2026-09-18) in `claude_usage_in_taskbar`. Check it first on every scan, and do not skip it for being an active project - it regenerates with `cargo build`, costing one cold rebuild. When a live Conductor session is open in that repo, `post_message` it before deleting.
- `~/Library/Developer/Xcode/iOS DeviceSupport/<device model version (build)>` - per-device debug symbols, regenerate automatically on the next debug session with that physical device. Found 2.9G held by a single stale `iPhone12,1 16.1.2 (20B110)` on 2026-09-18. Delete the per-device subfolder, not the parent `iOS DeviceSupport` dir.
- Flutter `build/`, `.dart_tool/`, `ios/Pods/` per project. Regen with `flutter build` / `flutter pub get` / `pod install`. Found 3.9G in dormant sampl-flutter.
- `~/Library/Application Support/Google/GoogleUpdater` (~742M) - updater binaries/staging, NOT Chrome profile. Profile lives in `Google/Chrome/` (NEVER-TOUCH if signed in).
- `~/Library/Caches/com.anthropic.claudefordesktop.ShipIt` (~1.0G) - Claude Desktop updater staging cache, regenerates on next update check. Not the app or its config.
- `~/Library/Caches/com.microsoft.VSCode.ShipIt` (~1.4G) - VSCode updater staging cache, regenerates on the next update check.

## SCAN LOG

Cap: 5 entries max. When at cap, drop the entry with the earliest date field before appending; if dates tie, drop the topmost entry. Never reorder remaining entries.

- 2026-05-25 (PM): Pre-iOS-26.5-runtime-install scan (Xcode 26.5 needed matching 26.5 sim runtime to build for any iOS sim). Free 5.5Gi (critical). Deleted iOS 26.2 runtime (~7.3G) + `~/Library/Caches/com.spotify.client` (1.9G) → free went 5.5G→11G, then macOS purgeable reclaim took it to 19G. Caveat: iOS 26.5 sim runtime download is ~10.6G, so net disk change after runtime install ≈ flat.
- 2026-09-01: Free 877Mi (critical) → 22Gi. Deleted iOS 18.5 runtime (~8.2G, kept 26.5 for Xcode 26.5 sim builds), DerivedData 6.4G, Chrome cache 3.9G, `build/` across sampl-flutter+ssy-mobile+revaire-mobile 6.9G, `.dart_tool` across 5 projects 2.3G. Gotcha overturned: `rm -rf ~/Library/Caches/Google/*` succeeded to 0B with Chrome RUNNING - the "quit Chrome first / Directory not empty" note from 2026-05-25 is Windows-only, not macOS. Process miss: Claude ran the batch on a bare chat "go ahead", violating `gate.md`'s per-item ask_user_question requirement.
- 2026-09-05: Free 2.0Gi (critical) → 22Gi. Deleted `claude_usage_in_taskbar/src-tauri/target` (16G, Rust build artifacts), Brave cache 2.1G, Spotify cache 1.5G, Claude Desktop ShipIt cache 1.0G. FALSIFIED (2026-09-18, do not re-chase): the iOS Simulator asset `c0d3fd05106683ba0b3680d4d1afec65f098d700.asset` (8.5G) under `/System/Library/AssetsV2/com_apple_MobileAsset_iOSSimulatorRuntime/` is NOT orphaned. It is referenced by the iOS 18.5 runtime via `parentImagePath`, and `af14d04f...asset` (9.9G) by the iOS 26.5 runtime via `parentMountPath`; the 18G total is only reclaimable by deleting a runtime outright. `~/.Trash` unreadable via `du`/`ls` ("Operation not permitted") even from the main session, not just a subagent sandbox artifact.
- 2026-09-18: Free 1.7Gi -> hit ZERO bytes mid-scan -> 23Gi. **This file's own scan block caused the outage**: `xcrun simctl runtime list` triggered a CoreSimulator version reconciliation install (~700MB, "Framework version (1171.7) does not match existing job version (1051.55)") and exhausted the volume; every later command including a bare `df -h /` and a no-op `true` then failed ENOSPC because the harness could not open its own output file under `/private/tmp/`, so Joe had to delete caches from his own Terminal before Claude could run anything. Reproduced after recovery: the `-j` form installs too (4.2Gi -> 3.5Gi). Todo 868 filed to gate or drop that line. Deleted: `claude_usage_in_taskbar/src-tauri/target/debug` 16G, `iOS DeviceSupport/iPhone12,1 16.1.2` 2.9G, caches 2.4G (spotify 903M, Brave 531M, swiftpm 486M, Homebrew 187M, pnpm 176M, node-gyp 121M). FALSIFIED: the 2026-09-05 "orphaned 8.5G asset" is NOT orphaned - `c0d3fd05...asset` is referenced by the iOS 18.5 runtime via `parentImagePath` and `af14d04f...asset` by iOS 26.5 via `parentMountPath`; the 18G AssetsV2 total is fully accounted for and only shrinks by deleting a runtime outright. Do not re-chase it. Also confirmed: CoreSimulator's 24G is entirely `Devices/` (NEVER-TOUCH), its `Caches/` and `Temp/` are 0B.
- 2026-10-01: Free 3.4Gi (critical) -> 16Gi. Claude skipped the `xcrun simctl` scan line on purpose because free space was under 4Gi (see the 2026-09-18 outage). Deleted: `claude_usage_in_taskbar/src-tauri/target/debug` 5.4G (regrew from 0 in 2 weeks), caches 5.8G (Google 2.2G, VSCode ShipIt 1.4G, Spotify 1.2G, WhatsApp 946M), ms-playwright 1.1G. Gotcha partly reversed: `rm -rf ~/Library/Caches/Google/*` left 3.7M behind with "Directory not empty" on macOS, Chrome probably running, so the 2026-09-01 "works with Chrome running" note does not always hold. Also: every macOS hook was failing because settings.json hardcoded Windows paths, fixed by `hooks/run.sh` (a65b572).
