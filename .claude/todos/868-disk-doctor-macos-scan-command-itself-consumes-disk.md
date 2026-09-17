<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
# disk-doctor's macOS scan block runs a command that consumes disk

**Type:** skill-improvement
**Origin:** ai

## Goal
`/disk-doctor` on macOS must not be able to make a full disk worse. Its own scan block currently
runs a command that writes ~700MB, which is the opposite of what a cleanup advisor is for.

## Context
2026-09-18. Joe ran `/disk-doctor` with 1.7Gi free. The scan subagent worked through the command
list in `skills/disk-doctor/macos.md` and reached `xcrun simctl runtime list`. That command
printed `Install Started ... Install Succeeded` and a CoreSimulator log line:

    detected version change. Framework version (1171.7) does not match existing job version
    (1051.55). Attempting to remove the stale service in order to add the expected version.

It consumed the remaining headroom and the volume hit **zero bytes free**. Every subsequent
command in the session, including a bare `df -h /` and a no-op `true`, failed with `ENOSPC`
because the harness could not open its own output file under `/private/tmp/`. The scan could not
be completed and the main session could not run any command at all until Joe manually deleted
caches from his own Terminal.

Reproduced the same day: after Joe freed space to 4.2Gi, a second scan ran `xcrun simctl runtime
list -j` exactly once, under an explicit instruction to abort below 2.0Gi. It again printed
`Install Started`/`Install Succeeded` and free space dropped 4.2Gi -> 3.5Gi. So this is not a
one-off caused by a missing runtime; simply LISTING runtimes triggers a CoreSimulator service
reconciliation that writes to disk, and the `-j` flag does not avoid it.

The hazard is in the scan block itself, at `skills/disk-doctor/macos.md`, in the "How to run a
scan" fenced block:

    xcrun simctl runtime list    # iOS sim runtimes (use -j flag only when extracting UUIDs for delete)

Nothing in that file warns that the line writes anything. The existing comment discusses `-j` as a
noise/output concern only.

Related, same scan: the "orphaned iOS Simulator runtime asset" recorded in the 2026-09-05 SCAN LOG
entry is **falsified**. Both assets under
`/System/Library/AssetsV2/com_apple_MobileAsset_iOSSimulatorRuntime/` are referenced by installed
runtimes: `af14d04f...asset` (9.9G) via `parentMountPath` of the iOS 26.5 runtime, and
`c0d3fd05...asset` (8.5G) via `parentImagePath` of the iOS 18.5 runtime. That 18G is fully
accounted for and is not reclaimable without deleting a runtime outright.

## Approach
Make the simctl line conditional on free space, and record the hazard where a future scan will
read it before running anything.

Sketch, to be sharpened while implementing:

- Gate the simctl line behind a free-space precondition in the scan block: skip it entirely below
  some floor (3Gi looks right given the observed ~700MB cost plus margin), and say in the comment
  that the command WRITES and why.
- Consider dropping it from the default sweep altogether. What the scan actually needs from it is
  runtime ids and asset references, which only matter when a runtime is a delete candidate. A
  cheaper read of `ls`/`du` over the AssetsV2 directory gives sizes without invoking simctl, and
  simctl can be deferred to the point where Joe is already considering a runtime deletion.
- Add the ordering rule the incident actually violated: `df -h /` runs first and its result gates
  which later commands are allowed to run at all. Today `df` is listed first but nothing consumes
  its output.
- Fix the 2026-09-05 SCAN LOG entry's orphaned-asset claim rather than leaving a falsified theory
  in the file for a future session to re-chase.

## Acceptance
- `skills/disk-doctor/macos.md` no longer runs a disk-writing command unconditionally; the simctl
  invocation is either removed from the default sweep or gated on a stated free-space floor.
- The file states, in the scan block itself and not only in a log entry, that `xcrun simctl
  runtime list` writes ~700MB and has twice been observed doing so.
- The falsified orphaned-asset claim from the 2026-09-05 entry is corrected, with the evidence
  (`parentMountPath` / `parentImagePath` referencing both assets) recorded so it is not re-chased.
- A scan started below the floor degrades to a partial report that says which checks were skipped,
  instead of failing mid-sweep with ENOSPC.
