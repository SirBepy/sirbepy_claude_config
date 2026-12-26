<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=EASY, worth=7, reconfirm-count=1, content-hash=ae4b25ee -->
<!-- duplicate-checked: no other todo touches refs/conductor-mcp-constraint.md -->
# conductor-mcp-constraint ref is stale after project MCP servers

**Type:** task
**Origin:** ai
**Summary:** Update `refs/conductor-mcp-constraint.md` (and its "What works for a local server" and "What does NOT work, ever" sections) once Conductor's project MCP servers ship in a release.

## Why

Claude Conductor commits 8dadeead, 580accb7 and 9bc1ac4e (2026-11-09 and 2026-11-10) let a project list its own HTTP MCP servers in project settings, so the ref's "local servers never load" and "no restart ever surfaces one" claims are no longer true for an HTTP server listed there. A stale ref makes future sessions give up on a tool that now works.

## Goal

The ref says: a project's own HTTP server added under the project's "MCP servers" settings loads (probed, left out with a notice if dead or needing sign-in, Sign in button for OAuth); stdio servers and `.mcp.json` remain ignored; the todo 867 reasoning stays.

## Context

- Conductor side: `src-tauri/src/daemon/project_mcp.rs`, `mcp_oauth.rs`, todo pc-1667 in that repo.
- Edit only after the release carrying them is installed, so the ref stays true.

## Approach

1. Confirm the installed Claude Conductor includes 9bc1ac4e.
2. Rewrite the two sections, keep the receipts, add the rodge example (`http://localhost:5173/mcp`).

## Acceptance

- The ref names the settings row as the way in and still says `.mcp.json`/`~/.claude.json` are ignored.

## Notes

- 2026-12-26: installed Conductor 0.2.184 carries 9bc1ac4e (first tag tauri-v0.2.153). Ref rewritten: project MCP servers settings row (HTTP probed + Sign in, stdio program rows), project_mcp tool, .mcp.json/.claude.json still ignored, todo 867 reasoning kept, rodge example added; receipts re-read in spawn.rs and project_mcp.rs.

## Open questions

Written by /finish-todos on 2026-12-23. The next run opens with these.

- [ ] [TOOLING] Confirm the installed Claude Conductor includes commit 9bc1ac4e (the Conductor repo is not on the Mac, so a run here cannot check; editing earlier would make the ref false). Once confirmed, rewrite the two sections per Approach.
