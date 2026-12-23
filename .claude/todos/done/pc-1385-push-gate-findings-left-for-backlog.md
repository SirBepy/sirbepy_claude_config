<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: pc-1374 covers the 2026-11-17 range and pc-1343 earlier leftovers; these findings are from the 2026-11-26 range (785cc77..a13c612 and earlier unpushed commits) and name different code -->
# Push-gate review findings left for the backlog (2026-11-26)

**Type:** task
**Origin:** ai
**Summary:** Non-blocking correctness and structure findings from the 35-commit pre-push gate, each small and independent.

## Goal

Work through the findings below that the 2026-11-26 pre-push gate (review-unpushed plus /code-check over `@{u}..HEAD` at `a13c612`) judged real but not worth blocking the push for. They can be split into separate todos if one turns out large.

## Context

/finish-todos (`skills/finish-todos/SKILL.md`):
- `:118-119` says the `--plan-only` result keeps the baseline section, but `:151-152` skips Phase 0 under `--plan-only`, and Phase 0 is what records the baseline. The two contradict.
- `:36-41` resume rule: Phase 5 (closing question round, second pass) leaves no marker, so a crash there resumes at Phase 4 and can re-ask the closing card. The rule also runs before flag parsing, so `--plan-only` with an unfinished run folder resumes that run instead.
- `templates.md:13-14` says the scout reads "the tree at <START_SHA>", but Phase 1's cleanup merges land before Phase 2.
- The skill names "Joe" about 18 times, which breaks `skills/bepy-skill-creator/SKILL.md`'s FAIL rule "No hardcoded user names". The same rule is broken in `skills/commit/SKILL.md` (Fast path), `skills/shop-search/SKILL.md:65` and `skills/respawn/SKILL.md`.

Other skills and refs:
- `skills/commit/SKILL.md` Fast path lets a worktree sub skip `read_messages`, while step 7a calls it mandatory every commit (`list_peers` has returned a false empty list). The fast-path claim has no receipt. Decide whether the exemption stands.
- `skills/cleanup-todos/SKILL.md`: "same dedupe criteria as ever" lost its pointer when `/batch-todos` was retired. Name the criteria, or point at `refs/todo-run-contract.md`.
- `skills/shop-search/SKILL.md:6-8`: the heading is `# shop-search`, with no slash and no `> one-liner` (bepy-skill-creator FAIL rule).

zng-kickoff (`skills/zng-kickoff/scripts/kickoff.py`):
- `bounced_at` counts any non-done destination after Testing as a bounce, including a release-ready state. It can only over-flag. Check the workflow's real state list against `DONE_STATE_IDS`.
- `cmd_eligible` calls `/stories/<id>/history` once per eligible row with no cap or pacing.
- `ELIGIBLE_STATES` (`:619`) repeats `UNSTARTED_STATES` (`:65`). Decide whether they may diverge.
- At 1121 lines, `kickoff.py` should be split at its section banners (drafts and leftovers, writes plus the stale guard). `test_kickoff.py` (1162 lines) should be split to match.
- It still reads `~/.claude/.env` itself (pc-1375 G2 covers the move to the broker).

shop-search scripts:
- `score.py:38`: the `nas` set duplicates `classify.CMR_LINES` element for element. Decide whether to couple them.
- `probe_shop.py`: `fingerprint()` and `probe()` have no test. PoliteFetcher already takes a fake opener.
- `history.py` `snapshot` returns the last price-change time as `scraped_at`, and `show` prints it as last-seen.
- `build_deals_page.py` `cell`: `c["tag"]` goes unescaped into a class attribute, and hrefs have no scheme check (`javascript:`). The input is agent-written, so severity is low.

Hooks and CI:
- `hooks/shortcut-raw-write-guard.py`: the broker path now ceilings `/api/v3/stories/bulk`, but the curl path still does not (`STORY_ID_RE` needs a numeric id), so a curl bulk PUT to Ready for deploy or Complete passes.
- `hooks/_broker_calls.py`, after the 2026-11-26 parser round:
  - A false deny remains: `MSG="please run cc_api.py ... -X PUT -d @b.json"` (no comma) reads as an env prefix plus a runner, so it is parsed as a write.
  - A quoted string passed to a script (`python wrapper.py "cc_api.py ... -X PUT"`) is never scanned. That is a gap if the wrapper executes its argument, in the same class as the accepted `bash -c` holes.
  - PowerShell `Write-Output "..." | Set-Variable c; iex $c` is still not parsed.
- `hooks/_hooklib.py` `split_command_segments` drops a PowerShell here-string body (`@'...'@ | iex`, `$s = @'...'@; iex $s`), so a cc_api write inside one is never parsed as a call.
- `ci/check_vendored_overrides.py:4-5`: one 160-character docstring line left after a reflow. Cosmetic.

## Approach

Fix each finding in its own commit, with a test where behaviour changes. Turn the judgment items (CMR coupling, the ELIGIBLE_STATES intent, the commit fast-path exemption) into a question card first.

## Acceptance

Each finding is fixed, or recorded in `.claude/todos/dropped-findings.log` with its reason.

## Notes

- Fixed or dropped each finding; leftovers parked as pc-1415.

## Decided

Decided by /finish-todos on 2026-12-23.

- [x] [ARCH] Couple score.py `nas` to `classify.CMR_LINES`? - decided **couple**, because the two sets were element-for-element equal and one list cannot drift.
- [x] [ARCH] Does the commit fast path keep skipping `read_messages`? - decided **no, mandatory**, because `list_peers` has returned a false empty list and the exemption had no receipt; only `list_peers` stays skipped.
- [x] [ARCH] May `ELIGIBLE_STATES` and `UNSTARTED_STATES` diverge? - decided **no**, because `eligible` searches `is:unstarted`, so `ELIGIBLE_STATES` is now the same tuple.

Fixed in pc-1385: commit fast path, cleanup-todos dedupe wording, shop-search heading and one-liner, `check_vendored_overrides.py` docstring, shop-search (`nas` coupling, `probe_shop` tests, `history.py` last-seen, `build_deals_page.py` scheme and tag checks), kickoff.py (Ready for deploy is not a bounce, history cap and pacing, shared eligible states), `shortcut-raw-write-guard.py` curl bulk ceiling, `_broker_calls.py` (prose assignment, `Set-Variable` plus `iex`, run here-strings).
Dropped (see `dropped-findings.log`): hardcoded "Joe", script-argument scanning, kickoff `.env` read (pc-1375).
Parked as pc-1415: the three `/finish-todos` text contradictions (another lane owns that skill) and the kickoff.py and test split.
