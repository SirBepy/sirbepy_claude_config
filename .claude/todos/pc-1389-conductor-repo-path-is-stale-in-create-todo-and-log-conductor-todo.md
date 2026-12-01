<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: pc-1379 is the underscore naming rule, not the stale path; no other todo names it -->
# Conductor repo path is stale in /create-todo and /log-conductor-todo

**Type:** skill-improvement
**Origin:** ai
**Summary:** Point /create-todo and /log-conductor-todo at the Conductor repo's real folder, claude_conductor, so filing a Conductor todo from another project works again.

## Goal

Both skills resolve the Claude Conductor repo at `C:\Users\tecno\Desktop\Projects\claude_conductor`, and a cross-repo Conductor filing reaches its backlog without a manual workaround.

## Context

- `skills/log-conductor-todo/SKILL.md:17` and `skills/create-todo/SKILL.md:85` name `C:\Users\tecno\Desktop\Projects\claude_usage_in_taskbar` as the Conductor repo.
- 2026-12-01: `Test-Path C:\Users\tecno\Desktop\Projects\claude_usage_in_taskbar` printed `False`; `git -C C:\Users\tecno\Desktop\Projects\claude_conductor remote get-url origin` printed `https://github.com/SirBepy/claude_conductor.git`. The folder was renamed after Joe's 2026-11-19 ask (see pc-1379).
- `log-conductor-todo` says to stop when that path is missing, so it now always stops. A job-hunt session filed Conductor todo pc-1865 by hand on 2026-12-01 because of this.
- Other references to the old folder name probably exist (a grep of `.claude/todos` alone hit many files). UNVERIFIED for skills, refs and hooks: run `grep -rn claude_usage_in_taskbar skills refs hooks tools CLAUDE.md` to list them.

## Approach

1. Grep `skills/`, `refs/`, `hooks/`, `tools/` and `CLAUDE.md` for `claude_usage_in_taskbar` used as a folder path.
2. Replace the path with `C:\Users\tecno\Desktop\Projects\claude_conductor`, and drop "the folder name predates the rename" where it no longer applies. Leave historical mentions in done todos and incident notes alone.
3. Run `python ci/run_all.py`.

## Acceptance

- `/log-conductor-todo` run from a non-Conductor project files into `claude_conductor\.claude\todos\` without stopping.
- No live skill, ref, hook or tool points at the missing folder.
