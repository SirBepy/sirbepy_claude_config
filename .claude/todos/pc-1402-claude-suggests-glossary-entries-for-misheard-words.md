<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
# Claude suggests SirSay glossary entries when a dictated word makes no sense

**Type:** feature
**Origin:** dev
**Summary:** When Joe dictates a word Claude cannot make sense of, Claude asks "did you mean X?" and a yes adds the entry to the SirSay glossary file.

## Why

Joe, 2026-12-15 (SirSay main chat): "it could be very handy if claude suggests improvements for my glossary like if he can say 'btw, i see you said xyz' did you myb mean 'abc' and i can tell him yes or no cuz sometimes claude will genuinely be confused about who the fuck 'neo' is but i tried to say 'mijo'". Asked who asks (SirSay app, Claude, or both): Joe picked "Claude asks".

## Context

- The glossary is built in the SirSay repos (`C:\Users\tecno\Desktop\Projects\sirsay` phone, `C:\Users\tecno\Desktop\Projects\handy` desktop). Run plan "Glossary and corrections" (2026-12-15). Entry format: `{write, heard[], source: learned|manual}` in one JSON file, `glossary.json`.
- This todo is the Claude-side half and lives in global config (a rule in `CLAUDE.md` or a small skill, plus an ask on the question card with yes/no). Do NOT start it from a project session unless Joe says so there.
- BLOCKED until the SirSay glossary file has a fixed path that Claude can write on this PC (the synced `glossary.json` step, folder not chosen yet, tracked in the sirsay repo todo pc-0007). Check that todo first.
- Open design points: when Claude may suspect a mishearing (a word that fits nothing in the conversation or project), asking at most once per word per day, never blocking the actual task, writing only after Joe's yes, a blocklist for a "no", and a lock or merge so the app and Claude do not overwrite each other.

## Acceptance

Joe dictates "neo" meaning "mijo", Claude asks once, Joe says yes, and the next dictation of that word comes out right in SirSay on the app he uses.
