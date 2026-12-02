# Friday HubStaff send: wire rodge's attachment send, add the 15:30 schedule, then the first live Friday

**Type:** task
**Origin:** ai
**Summary:** The Friday run, opener pool, readiness check and tests are built and committed; three things block the end-to-end send: the rodge chat that adds Chat attachments and DM reading, the recurring Conductor schedule (a sub cannot create one), and Joe's test message to himself

## Goal

On Friday 2026-12-04 at 15:30 the `--friday` run finishes the week with no card, takes HubStaff's screenshot, and rodge sends it to Kristina and Hrvoje (two DMs) at 16:00. Joe has confirmed a test message to his own DM arrived.

## Context

Decisions of Joe, 2026-12-02: no card on Fridays, 15:30 run and 16:00 send as one setting (`skills/clockify-reconciliator/friday.json`), send through rodge, two separate DMs, Kristina's fixed text, Hrvoje's rotating opener (`openers.txt`), failures push-notify Joe. Mon-Thu unchanged: item `bbf29aef` fires Mon-Fri 23:55 and its guard (`check-ran.py zirtue`) skips Friday because the 15:30 run marks Friday.

Why it is blocked (read in rodge, 2026-12-02): rodge's scheduled Chat messages are text only (`packages/mail/src/chat/types.ts`), its Google Chat scopes are create-only so it cannot read DMs, and Conductor chats never load rodge's local MCP server (`refs/conductor-mcp-constraint.md`). Joe told Claude to start a rodge chat to build attachments, DM reading and a shell entry point and to test it on his own test DM `https://mail.google.com/mail/u/0/#chat/dm/-nXw3iAAAAE`. The brief for that chat is in `C:\tmp\rodge-friday-send-handoff.md`.

## Steps

1. Rodge chat finishes and reports the exact command lines (schedule with attachment, read DM, list, cancel). Put the real addresses in the gitignored `skills/clockify-reconciliator/friday.local.json`, set `send.mode` to `rodge` and `send.command` to a template with `{address}`, `{text_file}`, `{png}`, `{send_at}`.
2. Create the one recurring Conductor schedule from a main chat: `schedule add`, new_chat, cwd `C:\Users\tecno\Desktop\Projects\zng-app`, model opus, `at 2026-12-04T15:30`, `repeat weekly`, prompt from the end of `friday.md`.
3. Joe approves Kristina and Hrvoje as recipients in rodge (a first message to a new recipient waits as `needs_ok`).
4. Test send to Joe's own DM only, Joe confirms it arrived.
5. After the first Friday, read the `.friday/<date>.json` result and the two DMs; fix anything the live run shows.
6. Once rodge can read DMs, read the Kristina and Hrvoje history and add what it shows to their `## Writing to them` sections in the vault.

## Notes

- 2026-12-02: Steps 1, 2, 4 and 6 done. `friday.local.json` holds the addresses and the rodge command; schedule `bdd887c0` (Fridays 15:30, new chat in zng-app; it inherited the creating chat's model, not opus); a PNG reached the test DM through rodge and was read back; DM history notes added to the two vault files. Open: step 3 (recipient approvals) and step 5. The rodge testing-mode Google grant dies 7 days after a relink (last relink 2026-12-02, so good through 2026-12-09): every later Friday needs a fresh relink until the OAuth app leaves testing mode.

## Acceptance

`python skills/clockify-reconciliator/test_friday_send.py` passes; a dry run prints both texts; the test message reached Joe's own DM; Joe sees the 15:30 item in the Schedule panel.
