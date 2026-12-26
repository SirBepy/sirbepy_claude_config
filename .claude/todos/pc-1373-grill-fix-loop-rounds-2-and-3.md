<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=5, reconfirm-count=1, content-hash=7b5ebc0f -->
# /grill fix loop: run rounds 2 and 3 (judge scored round 1 at 6/10)

**Type:** skill-improvement
**Origin:** dev
**Summary:** Keep improving the /grill skill with fix-then-judge rounds until a fresh judge scores it 8/10, at most two more rounds.

## Why

Joe, 2026-11-13: "lets keep iterating until we are happy with our solution". He set the stop rule on a card: judge 8/10 or 3 rounds, whichever comes first. Round 1 ended at 6/10. On 2026-11-17 he chose "File a todo for rounds 2-3, then close", so the loop continues from here.

## Goal

Two more rounds at most. Each round: a fix pass on `skills/grill/`, then a FRESH judge (not the fixer) re-runs /grill read-only on claude_usage_in_taskbar and rodge and scores it. Stop at a judge score of 8/10 or after round 3.

## Context

- The skill: `C:\Users\tecno\.claude\skills\grill\` (SKILL.md, suspect.md, grill_dump.py, tests). Built in commits 52d27d8 (feat), e589d5f (stub), 102fe1e (round 1 fix). The original spec is `C:\tmp\grill\design.md` (it lives in C:\tmp, so it may be gone).
- Round 0 judge (5/10): `C:\tmp\grill\runs\NOTES.md`.
- Round 1 judge (6/10): `C:\tmp\grill\runs-r1\NOTES.md`. Read it first; it has the pipeline table, survivors, refuted rows, and the baseline comparison. The judge's full ranked list (15 findings: 13 safe to auto-fix, 2 that need Joe) is in its transcript: `C:\Users\tecno\.claude-personal\projects\C--Users-tecno--claude\64f12729-764e-4b82-acf4-a9cf1a00bf9d.jsonl` (its show_preview call holds the report).
- Joe's settled decisions, do not reopen: his own card answers are the main input; calls of all ages are kept ("even 1/4 days old is fine"), fresh ones labelled and judged on reasoning; free scouts may measure logs, code and decision docs; wide candidate hunt (high cap, 50-100) with an adversarial refute pass; subagents Sonnet only.
- Main weaknesses in round 1 per runs-r1/NOTES.md: the decision lane gave 1 of 10 survivors; 6 of 10 L2 CHANGE rows had already been undone or re-scoped elsewhere because there is no supersession check before the devils/ruling; fresh calls produced 0 real finds since card logs only start 2026-11-08; `basis_hint` says "outcome" on 43 rows but only 3 had one; 2 of 7 survivors restate existing todos (no dedupe against the backlog); the code scout returns constants, not observations; DOC_GLOBS and --logs are per-repo hand lists; the regex heuristics have no recall check; `later_fix_count` counts FEAT-to-FIX pairs while SKILL.md calls it "FEATs fixed within 21 days".

## Approach

1. Read runs-r1/NOTES.md and the round 1 judge's report from its transcript. Apply the 13 safe fixes. Put the 2 that need Joe on one question card BEFORE editing.
2. Tests red-then-green (`tools/red-check.ps1`), `/test` green, commit via `/commit`.
3. Spawn a fresh judge (separate chat or subagent that did not do the fix) with the same brief as round 1: run on both repos read-only, outputs to `C:\tmp\grill\runs-r2\<repo>\`, check each round 1 finding, `/rate-it 3 strict`, then score.
4. Below 8/10: repeat once more as round 3, then stop and report regardless.

## Acceptance

- A fresh judge scores 8/10 or higher, or round 3 has run and its score is reported to Joe.
- The round 1 wins still hold: 40 of 40 taskbar slots from Joe's card answers, free scouts find log issues with verified receipts, no fresh call ranked as a failure.
- Neither target repo gets written to during judging.

## Notes

- Round 1 cost was about 3.6M main input-equiv plus 1.13M Sonnet for two scopes. Expect similar per judge round.
- One open question from Joe's pilot: writer-slot waits could not be measured because daemon.log has no slot events. That is a Conductor logging gap, not a /grill bug.
- 2026-12-23: Joe decided to run one round; it asks him the two judgment findings first.
- 2026-12-26: round 2 ran and scored **5/10** (judge 5, panel 5, 4, 5; round 1 was 6/10). Joe answered findings 3 and 4 (top 10 kept calls only; no change until ticks), and the other 13 were fixed in `grill_dump.py`, `SKILL.md` and `suspect.md` (tests 47/47). The judge replayed round 1's window plus a fresh 30 days on both repos, read-only. Its notes are in `C:\tmp\grill\runs-r2\NOTES.md`.
  - Fixes that hold: complaints in card answers, scout sources (the design doc, rodge app logs), who-decided marks, the secondhand label, `other` split by start, open todos in the dump. The 40 of 40 taskbar card-answer slots hold too, and the log scouts again found real issues (1952 stt-sidecar errors, 653 refused tunnel streams, 24027 rodge `gate.held` events, all recounted).
  - Fixes that fall short: `later_entries` ranks by raw shared words, so long unrelated cards top it and round 1's D86 undo is still missed. `basis_hint` marks 31 of 40 fresh taskbar calls `outcome`, and all 8 sampled complaint links are unrelated. The logistics filter caught about 2 of the roughly 9 operational asks in slots 26-40. The goal pick chose a feature spec for rodge, and the code scout read docs instead of code.
  - Devils, ruling, gate and refuters were not re-run, so no survivor count. Round 3 would:
    - rank `later_entries` by length-normalised overlap, tested on D86 and the long-card case;
    - link a complaint only when it shares the call's subject, and stop counting a build commit as an outcome;
    - honour `--now` in later_entries and goal;
    - tune the logistics kinds on replay slots 26-40;
    - prefer plan and next-steps docs for the goal;
    - make the code scout report from code;
    - document the two-path `--scope` after a repo rename (taskbar is now `claude_conductor`);
    - make a `superseded` gate row prove an undo (undo wording on the cited line, or a cap on SUPERSEDED's share of the rows), since today any attached later entry waives the 10% CHANGE floor;
    - cite a card's `Answer:` line when the undo is there (`text_line` is always the `Question:` or `Decided:` line).
  - After the judge run, a fresh review found 8 bugs in the round 2 code, and they were fixed (55 tests): only fix and revert commits count as an outcome, later entries carry file and line and stay in the call's repo, and only the deciding sub's own finish is skipped. A KEEP row can also carry `superseded` now.
  - Left open: Acceptance (8/10, or round 3 run) is unmet, and only Joe can approve round 3.

## Decided

- 2026-12-23 (Joe, /finish-todos card): run one round; the run asks the two judgment findings first, before acting.
