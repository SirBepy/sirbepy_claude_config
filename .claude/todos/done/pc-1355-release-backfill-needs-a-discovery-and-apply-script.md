<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=5, reconfirm-count=1, content-hash=adcfa7cc -->
<!-- duplicate-checked: pc-0203 added bundled-id discovery and the all-SHAs-tagged rule as prose; no done todo adds scan/apply scripts. Other hits share only release/backfill vocabulary. -->
# release-backfill needs a scripted discovery and apply pass

**Type:** skill-improvement
**Origin:** ai
**Summary:** Give the release-backfill skill a ready script for its ticket scan and its Shortcut updates, so each run stops hand-writing them.

## Goal

Add `skills/zirtue-release-backfill/scripts/scan.py` (steps 3-4 and 4b) and `scripts/apply.py` (step 10) so a run calls two scripts instead of re-deriving the curl/git loops.

## Context

- On 2026-11-10 Claude hand-wrote `C:/tmp/rb_scan.py` and `C:/tmp/rb_apply.py` for this skill and ran the scan twice. The skill only ships `scripts/add_release_values.py`.
- Bugs hit while hand-writing them that a tested script would prevent:
  - a TLS handshake timeout on the first run, with no retry logic;
  - a PowerShell token read that hit the BOM-in-command guard;
  - a debug print that truncated field ids to 8 chars, merging Skill Set and Technical Area (both start `6216069e`).
- Shortcut `/search/stories?query=owner:josipmui state:"Ready for deploy"` still returned 8 hits after 7 of them had been moved to Complete minutes earlier. The search index lags, so the scan must re-GET each story for its live state. That is what the hand-written scan did.

## Approach

- `scan.py --repos zng-app[,zng-admin,zng-biller]`:
  - id discovery from the author log;
  - story GETs with retry/backoff on 429 and timeouts, cached to `C:/tmp/sc_story_<id>.json`;
  - the history-based rejection check;
  - per-SHA newest version tag;
  - the Ready for deploy owner search;
  - JSON output grouped into the step 8 buckets.
- `apply.py --plan plan.json`:
  - re-GET each story;
  - Gate D only if it is still Ready for deploy, Gate E only if it is still Backlog / To Do / In Progress;
  - merge the full custom_fields array, fill an estimate only when empty;
  - verify no field was lost after the PUT.
- Token read in Python with `encoding='utf-8-sig'`, never written to disk.
- A `test_*.py` covering the rejection check and the state guards, with fixture JSON.

## Acceptance

- One run of the skill uses only the scripts plus `add_release_values.py`, with no ad-hoc Python.
- Tests cover: a Testing ticket is never moved; a ticket no longer in Ready for deploy at apply time is skipped; custom_fields are never partially PUT.

## Notes

- Done 2026-12-23: scripts/rb_lib.py (retrying client, rejection check, field merge), scan.py (steps 3-4, 4b, 6-8 buckets, scope rule) and apply.py (step 10 state guards, full-array PUT, post-PUT verify); 38 tests in test_scan_apply.py, mutation-checked. Token read stays in Python (utf-8-sig) per the todo, not via the broker (open question parked below).

## Open questions

Written by the G10 lane on 2026-12-23.

- [ ] [TOOLING] The scripts read the token from `~/.claude/.env` in Python (as the todo and `add_release_values.py` do), while global rules say Shortcut calls go through the Conductor broker (`cc_api`). Options: keep the direct read / add a `--transport cc_api` path in `rb_lib.Shortcut` (the transport is already injectable) / drop the direct read entirely.
- [ ] [TOOLING] `add_release_values.py` fails to import on Python 3.9 (`dict | None` annotation); a `from __future__ import annotations` line fixes it, left untouched as out of scope.
