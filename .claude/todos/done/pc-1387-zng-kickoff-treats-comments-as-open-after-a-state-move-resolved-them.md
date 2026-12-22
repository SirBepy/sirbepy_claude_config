<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
# zng-kickoff treats comments as open after a later state move resolved them

<!-- duplicate-checked: pc-1356 covers letting chats move tickets and undismiss; pc-1384 covers reply threading; none covers stale UNANSWERED or eligible blocked tickets -->

**Type:** skill-improvement
**Origin:** dev
**Summary:** Make /zng-kickoff stop surfacing comments as open work when the ticket's state moved forward after them, and stop listing blocked tickets as eligible.

## Why

Joe, 2026-11-30, after the audit: "you made a mistake... and it makes me scared you might have made it in other places".

## Goal

- `kickoff.py` feed/UNANSWERED treats a teammate comment as resolved when the ticket's state moved forward after it (moved by the commenter or by Joe), and says so in the `checked` text.
- `eligible` flags a ticket whose latest comments say it is blocked.
- SKILL.md: work-chat briefs must not move a ticket to In Progress before confirming it is buildable.
- SKILL.md: never chain unrelated subs with `after`; a predecessor that ends blocked puts a "start anyway or drop" card in front of Joe (2026-11-30, Joe: "wtf is this man").

## Context

Receipts are from the 2026-11-30 audit sub in the zng-app hub (not re-verified here).

- Script: C:\Users\tecno\.claude-personal\skills\zng-kickoff\scripts\kickoff.py. UNVERIFIED whether this is the same tree as C:\Users\tecno\.claude\skills\zng-kickoff (both paths exist). Check LinkType or compare hashes before editing, so only one copy is edited.
- It decides UNANSWERED / needs-Joe by comparing a teammate's comment only with Joe's later comments. State moves are printed but never compared.
- Result on 2026-11-30: 9 of the day's items were stale: sc-54462, 56846, 56739, 54465, 54770, 54215, 54409, 56680, 55558. Example sc-54462: Lenar commented 11-24, Joe moved it to Testing 11-26, Lenar moved it to Ready for deploy 11-27, yet kickoff surfaced the comment as open work.
- `eligible` listed sc-53888 although its June comments say no early payoff screen exists (blocked), and sc-54297, 54457, 54454 although no remove-payment-method UI or BE delete exists. Subs then moved all 4 to In Progress needlessly.
- Related, not duplicate: pc-1356 (chats move tickets themselves, undismiss) is where the In Progress at pickup rule comes from; this todo adds the "only after confirming buildable" condition to it. Coordinate edits to the same SKILL.md bullets.

## Approach

1. In the feed/UNANSWERED logic, take each ticket's state-move history (already fetched and printed) and drop a comment from UNANSWERED when a forward state move is dated after it. Print the reason in the `checked` text (e.g. "resolved by move to Testing on 11-26").
2. In `eligible`, scan the latest comments for blocked signals ("no screen exists", "blocked", "waiting on") and flag the ticket instead of listing it clean. Heuristic flag only, never silent exclusion.
3. Edit SKILL.md: the work-chat brief confirms the ticket is buildable first, then moves it to In Progress; independent items are not chained with `after`.
4. Add a test with a fixture ticket shaped like sc-54462 if kickoff.py has tests.

## Acceptance

- A fixture shaped like sc-54462 (comment, then forward state moves) is not UNANSWERED and the `checked` text says why.
- A ticket whose latest comments say blocked is flagged in `eligible`.
- SKILL.md no longer tells a work chat to move to In Progress before checking buildability.
- A genuinely unanswered comment with no later state move still surfaces.

## Notes

- 2026-12-01: done in 8715a13 on sub/e7163189. feed hides a comment settled by a later state move (dev move, or the commenter's non-reopen move), recorded as a handled mark; eligible flags MAYBE BLOCKED; SKILL.md strike card never asks if Joe answered outside Shortcut, In Progress only after buildable check, no unrelated after chains. 113 tests pass.
