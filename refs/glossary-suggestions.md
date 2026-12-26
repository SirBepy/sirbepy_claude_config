# Glossary suggestions for dictated words (SirSay)

Claude-side half of todo pc-1402 (Joe, 2026-12-15: "if claude suggests improvements for my glossary... 'did you myb mean abc'"). Smallest version: Claude asks, a yes writes one entry. Dormant until the glossary path exists.

## Switch: the path file

`~/.claude/glossary-path` (untracked, one line, absolute path to SirSay's synced `glossary.json`). Missing or pointing at a missing file: this whole ref is OFF, ask nothing (an ask Claude cannot save is noise). As of 2026-12-26 the path is not chosen (the sirsay repo's own todo pc-0007 decides it), so this is off everywhere until someone writes that file.

## When to ask

A word in Joe's dictated message that fits nothing in the conversation, the repo or the open task, and that is one plausible mishearing away from a word that does (the "neo" vs "mijo" case). All of:

- At most once per word per day, and never a word in the blocklist below.
- Never blocking: do the task first, put the question on a card (`ask_user_question` in Conductor, else `AskUserQuestion`) at the end of the turn, options "Yes, remember it" / "No, never ask again" / "Not a mishearing". Name both words: "You wrote 'neo'. Did you mean 'mijo'?"
- A word Claude is merely unsure about is not a mishearing; only ask when a concrete candidate exists.

## What a yes writes

Entry shape: `{"write": "<intended>", "heard": ["<what came out>"], "source": "learned"}`. Read the file immediately before writing, merge into an existing entry with the same `write` (append to `heard`, no duplicates) instead of adding a second, and replace the file atomically (write a temp file beside it, rename). The SirSay apps write the same file, so never hold a stale copy across a card.

## State: asked and blocked words

`~/.claude/glossary-state.json` (untracked): `{"asked": {"<heard>": "YYYY-MM-DD"}, "blocked": ["<heard>"]}`. Record every ask in `asked`; a "No, never ask again" adds to `blocked`. "Not a mishearing" only records the ask.
