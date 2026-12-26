# Conductor chats load only the generated MCP config: a project's own servers go in its settings, never `.mcp.json`

Read this when an MCP tool you expect (Roblox Studio, figma, mobbin, rodge, a project's own
`.mcp.json` server, anything not prefixed `mcp__cc_conductor__` or `mcp__claude_ai_`) is missing
from a Claude Conductor-hosted chat's tool list. Restarting, respawning, or editing `.mcp.json` will
not fix it. Listing the server in the project's **MCP servers** settings will.

## The mechanism

Conductor spawns every chat with `--mcp-config <generated-path> --strict-mcp-config`
(`C:\Users\tecno\Desktop\Projects\claude_conductor\src-tauri\src\daemon\lifecycle\spawn.rs:336-340`,
re-read 2026-12-26). `--strict-mcp-config` makes that one generated file the **exclusive** MCP
source for the session. Ignored as a result, always: project `.mcp.json`, project
`.claude/settings.json` (`enabledMcpjsonServers`), and machine-local `C:\Users\tecno\.claude.json`
(both its per-project block and its top-level `mcpServers`).

Conductor writes three kinds of server into the generated file: its own `cc_conductor`, the
project's own listed servers, and (when the project flag is on) claude.ai account connectors.

## A project's own servers: the "MCP servers" settings row

A project lists its servers under **MCP servers** in its Conductor project settings (a repo group's
defaults count too: a repo with no own list uses its group's). Each row is an HTTP URL or a local
program (command plus arguments). Before every turn's spawn the daemon resolves the list
(`spawn.rs:216-223`, `src-tauri\src\daemon\project_mcp.rs:39-81`, re-read 2026-12-26):

- **HTTP**: probed first (2 s timeout, cached 30 s). An unreachable server is left out, because
  one that accepts the connection and never answers delayed a turn's start by about 26 s
  (`project_mcp.rs:1-9`). A server answering 401 with no stored sign-in is left out as "needs
  sign-in"; the row's **Sign in** button runs its OAuth, after which the chat reaches it through a
  daemon loopback proxy that adds the bearer per request.
- **Local program (stdio)**: written in when the command exists on PATH, left out with "command not
  found" otherwise. Roblox Studio's `mcp.bat` is the case this was built for.
- A server left out shows Joe a muted `Project MCP: <name>: <reason>` line in the chat, once per
  reason (`project_mcp.rs:83-116`). The model is not told, so a missing tool with that line above it
  is a dead or signed-out server, not a config problem.
- The name `cc_conductor` is reserved and can never be replaced by a project entry.

Example: rodge's MCP is the HTTP row `http://localhost:5173/mcp`; it loads only while rodge's dev
server is up and signed in.

A chat can manage the list itself with the `mcp__cc_conductor__project_mcp` tool (list, add,
remove). An add always raises an approval card showing the exact URL or command and saves nothing
until Joe allows it, even in an auto-accept chat. A list change reaches the chat on its next turn,
since every turn spawns a fresh process.

Shipped in Conductor `tauri-v0.2.152` (stdio rows, the `project_mcp` tool) and `tauri-v0.2.153`
(HTTP rows with Sign in, commit `9bc1ac4e`); repo-group defaults in `tauri-v0.2.166`. Installed
build checked 2026-12-26: 0.2.184.

## claude.ai account connectors

Google Drive, Claude Docs, Amplitude, ... Strict mode drops them too, so Conductor re-adds them
itself: when the project's `claude_ai_connectors` flag is on, it lists the account's connectors
from the Anthropic API and writes them into the generated file as `claudeai-proxy` entries
(`src-tauri\src\daemon\claude_ai_connectors.rs`; call site `spawn.rs:208-210`). The list is cached
10 minutes, so a connector Joe connects mid-session shows up on a later turn, not instantly.

Receipt: 2026-10-27, zng-app hub chat "ZNG daily kickoff" (session 9dee5a6f). Joe connected
Amplitude, and `mcp__claude_ai_Amplitude__*`, `mcp__claude_ai_Google_Drive__*` and
`mcp__claude_ai_Claude_Docs__*` appeared mid-session and worked.

When one is missing: check the project's `claude_ai_connectors` flag (off means none load), check
the connector is connected on the claude.ai account the chat runs under, and allow a turn or two
for the cache.

## Why the strict flag stays

An unauthenticated connector (mobbin, figma) once took MCP init down and left the turn with no
`approval_prompt` tool at all (`claude_usage_in_taskbar` todo 867, DONE 2026-09-03, commit
`1ac56b80`). That is why `--strict-mcp-config` exists, why connectors are flag-gated per project,
and why a project's own HTTP servers are probed and left out rather than trusted to fail fast.

## What does NOT work, ever, inside a Conductor chat

Restart, respawn, `/mcp` re-approval, editing `.mcp.json` or `.claude.json` - none of these can
surface a server that is not in the project's MCP servers settings. Don't spend a respawn cycle on
it. Outside Conductor, a plain terminal `claude` run loads a project `.mcp.json` normally (verified
2026-09-05 with `claude mcp list` from a repo root).
