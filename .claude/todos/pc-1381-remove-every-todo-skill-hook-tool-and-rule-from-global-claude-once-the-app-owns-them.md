<!-- Claim before executing: .claims/ per refs/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=6, reconfirm-count=1, content-hash=3f0854e9 -->
<!-- duplicate-checked: grepped todos for conductor owns todos, remove todo skills; none cover deleting the global todo workflow -->
# Remove every todo skill, hook, tool and rule from global ~/.claude once the Conductor app owns them

**Type:** task
**Origin:** dev
**Summary:** Joe wants no todo skills and no todo mentions in `~/.claude`: the todo workflow, and in the long run the todo storage, should live inside Claude Conductor so any user, PC or Mac gets the same behaviour.

## Context

- Joe, 2026-11-20: "we shouldnt even have any skills or any mentions to do with any todos in my global claude folder, i think everything should be self contained in the app", and for the long run: todos "only saved in the app itself, and the app has a server where it saves all of these things", so every PC and Mac sees the same todos.
- The build work is filed in the Conductor repo (`C:\Users\tecno\Desktop\Projects\claude_usage_in_taskbar`, remote SirBepy/claude_conductor): Backlog views, a Finish button, shipped prompts and spec, todo ops as app tools, a migration-by-replacement master plan, and a server-store design with open questions. This todo is only the global-side deletion that follows each of those.
- Todo pieces in `~/.claude` today (UNVERIFIED as a complete list, re-run `git grep -n -i 'todo'` over skills, hooks, tools, ci and refs when starting): skills `finish-todos`, `cleanup-todos`, `create-todo`, `pickup`, the todo parts of `code-check`, `commit` push.md todo sweep, `grill`, the save step; refs `ai-todos-format.md`, `todo-run-contract.md` (created by the retirement round of 2026-11-20); tools `claim-todo.ps1`, `complete-todo.ps1`, `reserve-todo-id.ps1`, `safe-*`; hooks `agent-todo-write-guard.py`, `todo-duplicate-guard.py`, the todo-id hooks and their tests; the "AI todos + plan" section of global `CLAUDE.md`.

## Approach

1. Wait for the Conductor master-plan todo: each global piece is deleted only after its replacement ships and has run a real backlog, never a day with neither.
2. Per replaced piece: delete it, repoint or drop every mention, add the command name to `ci/check_removed_names.py`, run the suites.
3. Last: delete the `CLAUDE.md` section and `refs/ai-todos-format.md` once nothing reads them.

## Acceptance

`git grep -n -i 'todo' -- skills hooks tools ci refs CLAUDE.md` finds only history files, and a fresh Conductor chat can file, claim, complete and list todos with no `~/.claude` file involved.
