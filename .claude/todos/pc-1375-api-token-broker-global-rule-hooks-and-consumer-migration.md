<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: pc-1367 (clockify unattended key read denied by classifier) is one symptom this fixes; fold it in at G2 and close it then -->
# API token broker, global half: stop the "can't read .env" refusals, re-point guards, migrate consumers, retire .env

**Type:** task
**Origin:** dev
**Summary:** The global rules, hooks and skills switch from reading `~/.claude/.env` to Conductor's token broker, then the tokens are rotated and `.env` is deleted.

## Why

Joe, 2026-11-18: chats keep refusing with "I'm not able to read the env file", and he wants the tokens protected and out of the model's reach. Plan approved after an /iterate-it run (final 8/10).

## Goal

Ship G0-G3 from the plan doc `C:\Users\tecno\Desktop\Projects\claude_usage_in_taskbar\docs\api-broker-plan.md` ("Global ~/.claude steps"), each with Joe's OK in session.

## Context

- Measured 2026-11-18: no hook blocks reading `.env` (`hooks/sensitive-file-guard.py` covers writes only). `settings.json` denies the Read tool on `**/.env`, and every other read path is judged by the auto-mode classifier, nondeterministically. About 5 of 9 sampled refusals were chats claiming "can't" without trying, a belief copied through briefs and memories (one example: zng-app session 970a14bd, 2026-11-16).
- Inconsistent loaders today: `refs/shortcut-api.md` (Bash grep), `skills/linear/SKILL.md:17,41` (tells chats to "read ~/.claude/.env", then PowerShell `Get-Content`), `skills/_shared/figma_client.py:24-38` (Python), and about 20 consumers in total. The hooks `shortcut-mutation-guard.py:9` and `shortcut-raw-write-guard.py` read `.env` themselves.
- `outbound-verify-guard.py` and `shortcut-create-guard.py` match on the command STRING, so an `api_write` MCP call bypasses them until G1 lands.
- The Conductor half is `claude_usage_in_taskbar` todo pc-1778.

## Approach

- **G0 (now, independent of the release):** a global CLAUDE.md rule says never to read a token file, to use the `cc_conductor` api tools when they exist, and otherwise to ask Joe with the exact command. "Can't read .env" is never an answer before trying. Purge the stale "can't read .env" memories and briefs (search with recall). Fix `skills/linear/SKILL.md:17` so it stops instructing a Read.
- **G1 (after pc-1778 ships, before any migration):** re-point the guard matchers at `mcp__cc_conductor__api_write` and the `cc_api` command string, with tests. A test proves that a comment with no verifier is denied at the hook layer.
- **G2:** migrate the consumers in batches against a grep checklist (`grep -rl "claude/.env"`), ticket skill first. The old path stays working until G3. Close pc-1367 here.
- **G3:** add a tripwire hook on `~/.claude/.env` and the broker store path, log-only. After a week with zero hits: switch it to deny, rotate every token through Conductor's add/replace card, and delete `.env` last.

## Acceptance

- After G0, a fresh chat asked to read a Shortcut story either uses the broker or gives Joe the exact command. It never says "impossible".
- After G2, `grep -rl "claude/.env" ~/.claude` finds no live consumer.
- After G3, every token has been rotated and `.env` is gone. The tripwire log shows no hits for 7 days before the switch to deny.
- Must not regress: the outbound-verify 3-verifier gate, the commit-window guard and the create ground-check all still fire on broker writes.

## Progress

- **2026-11-20: G0 and G1 done, G2 and G3 remain** (Joe's in-session OK covered G0 and G1 only).
  - G0: `CLAUDE.md` rule under Shell Commands (never read a token file, use `api_read`/`api_write`/`api_card`, else `cc_api.py` or the exact command for Joe), story in `refs/incidents.md`, `skills/linear/SKILL.md` Setup check and helper now point at `api_read` with the `.env` helper kept as the labelled fallback. Memory purge: a search of every `projects/*/memory/*.md`, `refs/`, `lessons/`, `context/` and the todos found no memory or brief claiming the API-token `.env` is unreadable; the "classifier denies reading `.env.local`" memories (zng-biller, zng-admin, rodge, joes-tabs) are true facts about project env files and were left alone. Closest: revaire-mobile `project_figma_access.md:32` says the Figma token in `~/.claude/.env` cannot be read there; it is a true statement about that project's deny floor and now has the broker as its answer. Not edited (memory files were outside this job's write list).
  - G1: `hooks/_broker_calls.py` turns an `api_write` tool use or a `cc_api` command into one call (service, method, path, body). `outbound-verify-guard.py` (3-verifier gate and night window), `shortcut-create-guard.py` (ground check and night window), `linear-create-guard.py`, `linear-update-guard.py` (marker, delete ask) and `shortcut-raw-write-guard.py` (Testing ceiling) judge it like the curl twin. `api_read` and GETs are never matched. Tests: `hooks/test_broker_calls.py` (red against pre-fix code via `tools/red-check.ps1`, green after). `shortcut-mutation-guard.py` needs no change (MCP-tool only).
  - Still open for G1: the four `settings.json` matchers below. They were not edited because `settings.json` was outside this job's write list; until they land the hooks are inert for the `api_write` tool (the `cc_api` command path is live already, it rides the Bash matcher).

- **2026-12-26: G1 matchers confirmed, G2 batch 2 done.**
  - The four `settings.json` matchers had already landed on 2026-11-20. Gap (c) is closed by a wiring check in `hooks/test_broker_calls.py`: each of the five guards' matchers fires for the broker write tool and still for `Bash`.
  - New `skills/_shared/cc_broker.py` loads the Conductor repo's `cc_api.py` (the `CC_API_PY` env var overrides its path) and returns the upstream status and body; a broker refusal raises. Routed through it: `skills/zirtue-release-backfill/scripts/rb_lib.py` (with scan.py, apply.py), `add_release_values.py`, `skills/ticket/scripts/shortcut_triage.py` and `freshness.py`. Tests updated; the new broker cases were red-checked against pre-fix code.
  - G2 batch 3, still on the file: the zng-kickoff scripts (`kickoff_core.py` and its callers kickoff_feed, kickoff_story, kickoff_tickets, kickoff_writes; their tests mock `urlopen`, and the writes need broker policy rows for comments, story PUT, story POST and story-links), `skills/_shared/figma_client.py`, the Hubstaff script in `skills/clockify-reconciliator/scripts/` plus `hubstaff.md`, the docs of dashboard-card, figma-pixel-diff and figma-tiles, and the two hooks `shortcut-mutation-guard.py` and `shortcut-raw-write-guard.py` (requester lookup, which also reads the owner id from the file). Slack (`skills/slack-priorities/SKILL.md`, `refs/slack-api.md`) has no broker service, so it waits until the broker adds one.
  - G3 untouched: rotating credentials and deleting the file stay Joe's.

## Decided

- 2026-12-23 (Joe, /finish-todos card): apply the 4-string `settings.json` matcher edit (G1) and autopilot G2 batch 2. G3 (rotate tokens, delete `.env`) stays Joe's: it is a credential Hard Stop, never autopilot.

## Notes

- 2026-12-23: the matcher question below is answered yes (Joe approved); the matcher text is kept for the builder.

## Open questions

- (answered 2026-12-23, yes, see Decided) Apply the `settings.json` matcher change (an edit of four strings, no code), in `hooks.PreToolUse`:
  - `"^(mcp__shortcut__stories-create|Bash|PowerShell)$"` becomes `"^(mcp__shortcut__stories-create|mcp__cc_conductor__api_write|Bash|PowerShell)$"`
  - `"^(Bash|PowerShell|mcp__.*[Ll]inear.*)$"` becomes `"^(Bash|PowerShell|mcp__.*[Ll]inear.*|mcp__cc_conductor__api_write)$"`
  - `"^(Bash|PowerShell|mcp__shortcut__.*|mcp__.*[Ll]inear.*|mcp__.*[Gg]it[Hh]ub.*)$"` gets `|mcp__cc_conductor__api_write` before the closing `)$`
  - the `"Bash|PowerShell"` matcher on the `shortcut-raw-write-guard.py` entry becomes `"Bash|PowerShell|mcp__cc_conductor__api_write"`
- G2 note: `shortcut-mutation-guard.py` and `shortcut-raw-write-guard.py` (requester lookup) still read `~/.claude/.env` themselves; they must move to the broker (or keep the file) before G3 deletes it. The broker's own `require_owner` policy rows cover the requester rule for broker writes.
- Known gaps left in G1 (found by the fresh review, 2026-11-20): (a) a Shortcut text rewrite (PUT or PATCH of `name` or `description`) whose body sits behind a shell expansion (`-d "$B"`) passes, exactly like its curl twin; the `@file` form is denied. Decide whether the broker path should be stricter than curl. (b) The Linear create and update guards read a relative `-d @file` against the hook's cwd, not the payload cwd; outbound-verify-guard still denies an unreadable file, so only the create marker or delete ask could be skipped. (c) Nothing tests that a `settings.json` matcher fires for `api_write`; add a wiring test when the four matchers land.
- **2026-11-26: G2 batch 1 done (prompt-audit follow-up, Joe's in-session OK).** These instruction files now route through the broker (`api_read`/`api_write`, else `cc_api.py`, else the exact command for Joe) and no longer tell Claude to read `.env`: `refs/shortcut-api.md` (new "Calling the API" section), `skills/ticket/SKILL.md`, `skills/ticket/shortcut.md`, `skills/ticket/linear.md`, `skills/zirtue-release-backfill/SKILL.md` + `reference.md`, `skills/shortcut-done-audit/SKILL.md`, `skills/linear/SKILL.md` (the `Invoke-Linear` `.env` helper is deleted) + `queries.md`, `skills/work-recap/zirtue/weekly.md`, `refs/outbound-ground-check.md`. Still open in G2: scripts that read `.env` themselves (`skills/ticket/scripts/shortcut_triage.py`, `skills/zirtue-release-backfill/scripts/add_release_values.py`, `skills/zng-kickoff/scripts/kickoff.py`, `skills/_shared/figma_client.py`, `skills/invoice-cinnamon/invoice.py`), the Clockify/Hubstaff key checks in `skills/clockify-reconciliator/SKILL.md:25-27,619` + `hubstaff.md`, and the two hooks above. UNVERIFIED and marked in place: whether the broker covers `media.app.shortcut.com` attachment downloads (`skills/ticket/shortcut.md`), the JSON wrapper `cc_api` prints around a story (`skills/ticket/SKILL.md` one-ticket recipe), and whether `-o C:/tmp/...` passes the broker's `out_file` confinement.
