<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: no existing todo about the log-conductor-todo target path -->
# log-conductor-todo names a Conductor folder that no longer exists

**Type:** bug
**Origin:** dev
**Summary:** The skill pins `C:\Users\tecno\Desktop\Projects\claude_usage_in_taskbar`, which is gone.

## Goal
`skills/log-conductor-todo/SKILL.md` points at the real Conductor repo folder.

## Context
2026-12-10: the folder is now `C:\Users\tecno\Desktop\Projects\claude_conductor` (origin `https://github.com/SirBepy/claude_conductor.git`, verified). `spawn_chat` failed with "cwd does not exist". The skill says to stop when the path is missing, so a literal run would have filed nothing.

## Approach
Replace the path in the skill (target repo section) and keep the origin check as the real condition.
