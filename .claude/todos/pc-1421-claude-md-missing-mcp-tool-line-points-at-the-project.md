<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: None of the hits (pc-1154 lessons sweep, pc-0002 auto-commit hook, pc-0027 askuserquestion, pc-0034 clockify audit, pc-0037 dispatch carveout) is about the MCP-tool line; they only share common words. -->
# CLAUDE.md missing-MCP-tool line points at the project MCP servers settings row

**Type:** task
**Origin:** ai
**Summary:** The global CLAUDE.md line about a missing MCP tool agrees with refs/conductor-mcp-constraint.md, which now names the project MCP servers settings row as the fix.

## Goal

The Communication bullet in `CLAUDE.md` that says a missing MCP tool is the exception ("no restart or respawn ever fixes it inside a Conductor chat") no longer reads as if nothing fixes it, and points at the settings row that does.

## Context

Found by the push-gate correctness review of 9dbf557 (2026-12-26): that commit changed `refs/conductor-mcp-constraint.md` to say listing a server in the project's MCP servers settings gives a chat its own servers, while `CLAUDE.md` still states only that restart and respawn never fix it. The two are partly in conflict. CLAUDE.md headroom sits near 0 (memory feedback_check_claude_md_budget_before_proposing_wording), so the reword must stay the same length or shorter.

## Approach

Reword the clause to something like "a MISSING MCP tool is the exception: restart and respawn never fix it, the project's MCP servers settings row does, see `refs/conductor-mcp-constraint.md`", keeping the character count at or below today's.

## Acceptance

- `CLAUDE.md` and `refs/conductor-mcp-constraint.md` agree on what fixes a missing MCP tool.
- The CLAUDE.md budget check in `python ci/run_all.py` passes.
