<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- duplicate-checked: no backlog todo covers a due field -->
# Add an optional `**Due:**` line to the todo format contract

**Type:** task
**Origin:** dev
**Summary:** The todo file contract gets an optional `**Due:** YYYY-MM-DD` head line so the Conductor dashboard can show what is due and missed.

## Why

Joe, 2026-11-10, in the claude_usage_in_taskbar "Chat as dashboard" chat: scheduled lots of todos for specific days and wants them visible on the project dashboard; "maybe it's something that we need to actually add into the markdown file for each to-do". He picked "Due line in the todo file" over a Schedule-panel link.

## Goal

`C:\Users\tecno\.claude\skills\close\ai-todos-format.md` documents `**Due:** YYYY-MM-DD` and the writers that ask for it can set it.

## Context

- The app side is todo pc-1674 in the `claude_usage_in_taskbar` backlog (`C:\Users\tecno\Desktop\Projects\claude_usage_in_taskbar\.claude\todos\pc-1674-...`), which parses the line in `src-tauri/src/project_dashboard/todo_read.rs` `parse_head`.
- The head block today is Type, Origin, Summary (`ai-todos-format.md`, "Backlog file: content"). Due goes after Summary, optional, absence means no due date.
- A scheduled prompt (the `schedule` MCP tool) is NOT linked to a todo and stays that way.

## Approach

1. In "Backlog file: content" add `**Due:** YYYY-MM-DD` (optional, local date, a day not a time) to the template and a bullet under the Type/Origin/Summary bullets: who sets it (only when the dev names a day; never invent one), that a malformed value is ignored by readers, and that `complete-todo.ps1` needs no change.
2. `/create-todo`: accept a due date when the dev gives one.
3. Check `hooks/todo-duplicate-guard.py` and `complete-todo.ps1` do not choke on the new line.

## Acceptance

- The contract names the field, its format and who may set it.
- `/create-todo` can write it; the duplicate guard and complete script still pass on a todo that has it.

## Notes

- Done 2026-11-10: Due line added to ai-todos-format.md and create-todo/SKILL.md.
