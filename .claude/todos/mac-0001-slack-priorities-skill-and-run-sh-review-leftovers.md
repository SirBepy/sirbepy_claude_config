<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: 876 is about catchup-skill fallbacks when Slack search fails, this is style/rule breaches in the slack-priorities SKILL.md plus run.sh nits -->
# slack-priorities skill and run.sh review leftovers

**Type:** task
**Origin:** ai
**Summary:** Fix the bepy-skill-creator FAIL/WARN breaches in skills/slack-priorities/SKILL.md and three small comment/guard nits found by the push-gate code-check of the Mac commits.

## Goal
Clear the findings a fresh reviewer raised over the Mac commits pushed 2026-12-24 (none block CI).

## Context
- `skills/slack-priorities/SKILL.md` says "Joe" about 10 times (lines 10, 14, 24, 66, 74, 97, 103, 112, 118); bepy-skill-creator FAIL rule: no hardcoded user names. `refs/slack-api.md` already says "the dev".
- Second line is a long multi-sentence blockquote (rule wants a one-liner under 80 chars); description is far over the ~25 word budget and does not start with "Triggers on /slack-priorities only".
- Step 4 dispatch never names a staging line `hooks/dispatch-preamble-guard.py` accepts.
- Line 31 and "What this skill never does" restate the token/cookie rules; "Why this skill exists" repeats the opening blockquote.
- It depends on `/shortcut-priorities` (lines 10, 110-112) and `refs/slack-api.md:7` cites it, but `skills/shortcut-priorities` does not exist in the repo.
- Open question: both files tell agents to read the Slack token from `~/.claude/.env`; the global rule names Shortcut, Linear, Trello, Figma, Clockify, Hubstaff but not Slack. Decide whether Slack goes through the broker.
- `hooks/_hooklib.py:23` comment reads as a hazard rather than the reason for `from __future__ import annotations`; reword to "deferred so `str | None` annotations import on Python 3.9".
- `hooks/run.sh`: the `type python` branch in the `.py` case is redundant (`command -v` already finds functions); a typo'd hook path silently exits 0, disabling that guard.
- `ci/check_skill_frontmatter.py` census header still says "all 83 SKILL.md files, taken 2026-08-20".
- UNVERIFIED: the exported `python()` function does not reach `.py` hooks that shell out to `python` on macOS.

## Approach
Edit the files above; for run.sh and _hooklib.py keep behavior identical (comment/redundancy only).

## Acceptance
`python3 ci/check_skill_frontmatter.py` passes; a re-run of /code-check over these files reports none of the items above.
