<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=5, reconfirm-count=1, content-hash=e3b0c442 -->
<!-- duplicate-checked: pc-1265 (done) built find-assets itself; nothing covers a local-library lookup -->
# find-assets skill: check Joe's local Asset Vault before searching the web

**Type:** task
**Origin:** dev
**Summary:** Once Asset Vault's MCP server exists, `skills/find-assets` should first query it (`search_assets`, prefer assets Joe rated "like", skip "dislike") and only fall back to the web search when nothing local fits.

## Why

Joe, 2026-11-14, asset-vault brainstorm: approved filing this rather than editing `~/.claude` from the project session. He owns ~94k CC0 assets (Kenney complete kit, KayKit and Tiny Treats packs) and wants agents in his game projects to use them first.

## Open questions

Written by /finish-todos on 2026-12-23. The next run opens with these.

- [ ] [TOOLING] Has the Asset Vault MCP server shipped (asset-vault phase P6)? No asset-vault checkout, no `search_assets` reference and no registered server was found on the Mac, so the skill cannot be edited against a real API. Needs: the project path and the real tool names (the planned `search_assets`, `get_asset`, `list_packs` are unconfirmed).

## Context

- Project: `C:\Users\tecno\Desktop\Projects\asset-vault` (Tauri 2 app). Planned agent interface: a Rust MCP stdio binary reading the SQLite index read-only, tools `search_assets(query, filters)`, `get_asset(id)` (absolute path, format variants, license, tags, rating, notes), `list_packs`; registered at user scope.
- Blocked until that MCP server ships (asset-vault phase P6). Check its real tool names before editing the skill; the list above is the plan, not the shipped API.


## Notes

- 2026-12-26: Asset Vault MCP shipped (crates/asset-vault-mcp, tools search_assets/get_asset/list_packs read from server.rs). find-assets gained step 2: query it first (likes first, dislikes left out), HTTP API fallback, setup hint when neither is present. Not registered at user scope on this PC yet (no asset-vault entry in ~/.claude.json).