<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=EASY, worth=7, reconfirm-count=1, content-hash=287f17fc -->
<!-- duplicate-checked: pc-1276 (done, cb4a880) built the IDLE-ON-CARD detection; this is a bug in it found 2026-11-09. pc-1210 and pc-0491 share vocabulary only. -->
# other_folders.cjs flags IDLE-ON-CARD while sibling chats in the same folder are working

**Type:** skill-improvement
**Origin:** ai
**Summary:** Make the clockify-reconciliator chat-window scan report a stretch as idle only when every chat in the folder is idle, not when one chat waits on a card while others commit.

## Goal

`node scripts/other_folders.cjs --only-configured` prints `IDLE-ON-CARD` only for stretches where no chat in the configured repo's folder was doing work, so the reconciliator does not get told to drop real agent time.

## Context

Follow-up to pc-1276 (done, cb4a880), which added the `--only-configured` mode and the card-wait detection.

Zirtue run of 2026-11-09 (window `today`). The scan printed `IDLE-ON-CARD 13:23-13:38`, `14:29-15:07` and `18:56-19:08` for the zng-app folder. Both step 7a reviewers (more-time and less-time, read-only sonnet) independently found all three wrong by reading the transcripts:
- 14:29-15:07: only chat `58542fbd` waited on a card (14:30:23-15:07:04). Builders `093d2fbd`, `51194dfb` and `97751606` worked through it and committed 25fec56c 14:47, c5e20722/1c6d5696/22be5899 14:58-14:59 and a9482740 15:09 in zng-app.
- 18:56-19:08: push-gate chat `23e017d3` was running tests and e2e and committed 2f724ab5 at 19:05:51.
- 13:23-13:38: 118 events in the 13:30 bucket, verify and supervised-run skills ran 13:31-13:32.

Had the run trusted the flags, it would have cut about 1h of real Zirtue time. UNVERIFIED mechanism: the script appears to compute idle per chat and print it at folder level without intersecting across chats; check where `IDLE-ON-CARD` is emitted in `C:\Users\tecno\.claude\skills\clockify-reconciliator\scripts\other_folders.cjs`.

## Approach

Compute idle stretches per chat, then emit only the intersection across all chats active in that folder at the time (a stretch counts as idle only if every chat active then was waiting on a card or silent). Add a case to `scripts/test_other_folders.cjs`: two chats, one on a card 10:00-10:30, the other writing events 10:05-10:25, expecting no `IDLE-ON-CARD` line for 10:05-10:25.

## Acceptance

- The new test passes, and the existing ones in `test_other_folders.cjs` still pass.
- Re-running the scan for `--range 2026-11-09..2026-11-09` on the zng-app repo no longer flags 14:29-15:07 or 18:56-19:08.

## Notes

- 2026-12-26: other_folders.cjs now subtracts every other transcript's activity windows from each card wait and merges the rest across chats; test_other_folders.cjs gained the sibling-builder and two-waiter cases (red-checked). Rerun of --range 2026-11-09 on C:\Users\tecno\Desktop\Projects\zng-app: old flagged 13:23-13:38, 14:29-15:07, 18:56-19:08; new flags none of them (16:33-16:44 and 23:24-23:31 remain).
