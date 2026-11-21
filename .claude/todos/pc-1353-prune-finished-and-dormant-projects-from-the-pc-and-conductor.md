<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=5, reconfirm-count=1, content-hash=67710a94 -->
<!-- duplicate-checked: grepped the backlog and done/ for retire/abandon/stale/prune/inactive project and repo; no hit -->
# Prune finished and dormant projects from the PC and from Claude Conductor

**Type:** task
**Origin:** dev
**Summary:** Delete local repos that have no open todos and have not been worked on for a long time, and remove Conductor projects that are only leftover temp folders, after Joe approves the list.

## Why

Joe, 2026-11-10, finishing the last todos of `no_sleep`: "we should start deleting some of these projects that I know I won't be using anymore", and "I'm going to spawn a chat that deletes all repos that have no to-dos and haven't been worked on for a while. Maybe, ideally, it also deletes any projects in Claude Conductor that haven't been active. There are a lot of these weird folders that were created as a project, but they aren't really projects. They're just temporary folders or something that Claude created."

## Goal

Joe's project list on disk and in Claude Conductor holds only things he still works on: dormant, todo-free repos are gone from the PC, and Conductor no longer lists throwaway folders that were never real projects.

## Context

- Trigger: `no_sleep` (`C:\Users\tecno\Desktop\Projects\no_sleep`) was finished on 2026-11-10 with an empty backlog (pc-0001 to pc-0006 all in `done/`), everything pushed to `origin/master` (0 ahead, clean tree) and Joe chose to keep the local copy for now. It is the first candidate once the rules below pass. Only `.for_bepy/` (12 MB of screenshots and a local-only preview build script), `.claude/todos/done/` and the project's Auto Memory folder exist solely on the PC.
- `sv.ps1 ls` on 2026-11-10 listed roughly 115 supervisor entries, nearly all `stopped`, many numbered duplicates such as `zng-app:flutter-run-10` and `backend:python-2`. That list is a second, separate pile of leftovers (server_supervisor, not Conductor projects).
- UNVERIFIED: where Conductor stores its project list and whether a project can be removed without touching the folder. Check the Conductor repo (`C:\Users\tecno\Desktop\Projects\claude_usage_in_taskbar`) and its MCP tools (`create_project` exists; look for a remove/archive equivalent) before planning any deletion there.
- Existing helpers to reuse, not rewrite: `/disk-doctor` (cleanup scan, deletes only approved items), `/delete` (picks the right delete tool per platform), `skills/close/safe-remove-worktree.ps1` (never `rm -rf` through a junction).

## Approach

1. **Inventory (read-only, one sonnet subagent per few repos).** For each folder under `C:\Users\tecno\Desktop\Projects\` (and any other root Conductor or the supervisor knows, from `projects.json` and the Conductor project list): last commit date, last file mtime, open todos in `.claude/todos/` (excluding `done/`), `git status`, commits ahead of upstream, stashes, whether a remote exists, whether the folder is a git repo at all.
2. **Candidate rule, all must hold:** no open todo; no commit and no edit for a long dormancy window (propose 90 days, let Joe set it); clean tree; 0 commits ahead of a reachable remote; no stash; origin not in `refs/client-repos.txt` (a client repo is never auto-listed, ask separately); no active Conductor chat or running supervisor entry. A folder that is not a git repo, or has no remote, is never a candidate: its only copy is local.
3. **Local-only data report.** For each candidate list what exists nowhere else: gitignored files (`.env*`, `.for_bepy/`, local DBs, `node_modules` excluded), `.claude/todos/done/`, and the Auto Memory folder under `C:\Users\tecno\.claude-personal\projects\`. Ask Joe per repo whether any of it must be kept.
4. **Throwaway folders.** Separately list Conductor projects and folders under the projects root that are not real repos (temp dirs, Claude-created scratch, empty or single-file folders, `C:\tmp` leftovers); propose each for removal with its evidence.
5. **Approval gate.** One question card with the full list (name, dormancy, local-only data), multi-select. Delete only what Joe ticks. Never delete a repo on the rule alone.
6. **Delete** approved folders via `/delete` or `safe-remove-worktree.ps1` (junction-safe), then remove the matching Conductor project entry, stopped supervisor entries (`sv.ps1 rm`) and the project's Auto Memory folder if Joe agreed. Check `list_peers` first and skip anything a live session uses.
7. Report what was deleted, what was kept and why, and the disk space freed.

## Acceptance

- Joe approved the exact deletion list before anything was removed.
- No repo with an open todo, unpushed commits, a dirty tree, no remote or a client-repo origin was deleted.
- Conductor's project list and `sv.ps1 ls` no longer show the removed projects or the leftover temp entries Joe approved.
- The run's report names every deleted path and the space freed.

## Notes

- Joe has not named a dormancy window; 90 days is a proposal.
- Deleting a folder does not touch the GitHub repo or a deployed Pages site, which is the recovery path (re-clone).
