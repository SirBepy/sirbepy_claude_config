<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
# Sentry triage: store dispositions and keep the baseline of a failed project

**Type:** task
**Origin:** ai
**Summary:** A Sentry issue judged not worth fixing stays dismissed, and one failed project fetch no longer erases its event-count history.

## Why

Joe, 2026-12-03: "Going forward, let's make sure that we also check Sentry every time we do ZNG kickoff." Two gaps in the scripts surfaced while adding that to `skills/zng-kickoff/SKILL.md`.

## Goal

Every kickoff reports only Sentry issues that still need a decision, with reliable deltas.

## Context

- `scripts/Invoke-SentryTriage.ps1` snapshot save (end of file) stores only issue id to event count. No file stores a disposition, and `skills/sentry/SKILL.md` ("Carry disposition across runs") names no storage, so the kickoff reader can only find dispositions written in todos or project memory.
- The same script `break`s out of a project on a fetch error (`WARN:` line) and then overwrites the whole snapshot with what it fetched, so that project's baselines are lost and the next run shows all its issues as `new`.

## Approach

- Keep the previous snapshot entries for any project that printed `WARN:` or matched no slug.
- Add a small disposition store (issue id, disposition, count at the time) that the kickoff reader reads and writes, in the style of `ticket-dismiss` in `skills/zng-kickoff/scripts/kickoff.py`.

## Acceptance

- A run with one failing project leaves that project's snapshot entries unchanged.
- An issue dismissed in one kickoff is not reported by the next one unless its count jumped or it regressed.
