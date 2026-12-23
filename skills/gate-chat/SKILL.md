---
name: gate-chat
description: Hands a push's gate (code-check, e2e, push) to a fresh self-closing chat. Called by /commit and /release.
---

# /gate-chat

> The gate is the heaviest part of a push. A fresh chat runs it on an empty context, with its one job being to ship and then close itself. Called from `/commit`'s Push pipeline step 1c, for an attended push or `/release` from a chat that has used 30% or more of its context, or from any chat in Subchats mode (see step 2).

Runs after step 1 (and 1b and 1d under `/release`), once `git rev-list --count '@{u}..HEAD'` says there is something to push. If `@{u}` does not resolve (a branch with no upstream), say so, offer `git push -u origin <branch>` instead, and stop: there is no range to hand over. It does not apply to:

- **A chat under 30% context used, with Subchats mode off**: a Subchats-mode chat (step 2) always hands off, whatever its context level, because the gate then runs as a hidden sub and costs the main chat nothing. Otherwise run `node ~/.claude/skills/context-left/context-left.mjs`, which prints `context left: <n> / <window> (<pct>%)`. 70% or more left means stop here and return: the pipeline continues in this chat. Joe set this threshold on 2026-10-27 ("only when context is heavy, over 30% used"); a 2026-10-29 "Gate chat, always" answer was about `/release` as a runner, not a new threshold.
- **Unattended runs** (`/autopilot`, a `/finish-todos` sub): nobody would answer the gate chat's cards, so the gate stays in place.
- **A chat that is itself a gate chat** (its first message quotes a hand-off): it already holds the fresh context, so it skips step 1c and runs the gate where it stands. Without this a gate chat would spawn another forever.

## Procedure

1. Run the **Pre-push transcript check** (`skills/commit/SKILL.md`) now. It reads THIS session's transcript, which a gate chat cannot see, so it never moves. An unaddressed dev turn stops the push here, before any spawn.
2. `spawn_chat`, with **`gate: true` added when this chat is in Subchats mode**: its system prompt says "Subchats mode is ON for this chat" and carries no later "Subchats mode is now OFF" note. Without `gate: true`, a mode-on chat's `spawn_chat` is refused unless it carries `task`, `goal`, `done_when` and `writes`. `gate: true` skips that brief check, requires `prompt` (the sub's first message, word for word), defaults to Sonnet at high effort and refuses a second gate for the same parent while one runs. With `gate: true` also pass `feature` with the exact words used on the subs of the job being pushed, so the gate shares their Plan line (a gate given neither `feature` nor an `after` set of subs sharing one gets its own line); leave `feature` out when the push covers several jobs or none has a label. With the mode off, or in a plain terminal, leave `gate` out and everything below is as before. In both cases the call takes `cwd` = the repo root, `name` = `Gate: <repo> <push|release>`, `model` = `sonnet` and `effort` = `high` (Joe's standing choice for every push and release gate; omitting them makes the child inherit the parent's model, which put a gate on Fable). High, not medium: the gate's code-check judges the final pushed range, and a miss there ships. The prompt carries everything, since the new chat cannot see this one:
   - Joe's push request, quoted verbatim, and the mode (`push`, or `/release` with its resolved `release` mode).
   - Repo path, branch, `git rev-parse HEAD` and `git log --format='%h %s' '@{u}..HEAD'` (the no-upstream case already stopped above, so `@{u}` resolves).
   - "The transcript check ran in the parent chat and passed; skip step 3." Plus any in-session client commit-window OK Joe gave here, quoted.
   - The instruction, worded exactly "Run `/commit`'s Push pipeline from step 2" (`hooks/push-gate.py mark` reads that phrase in the sub's first message to know it is a gate and not ask it for `/test`; a paraphrase such as "the push pipeline section" is only a fallback): run `/commit`'s Push pipeline from step 2 (4a and 4b only under `/release`: tell the child to read `skills/release/SKILL.md` sections 4a and 4b, which have the `release.py pre-bump` and `release.py bump` exit-code handling and the `--reason "version bump after gate"` mark; it does not load `/release` itself), skipping step 1c. On a red gate or any question, ask Joe in that chat.
   - "Read `snippets/auto-commit.md` before the push." `hooks/push-read-gate.py` denies a session's first `git push` until the file was read in that session, and a fresh gate chat has read nothing, so the pre-read costs one call instead of a denied push and a retry.
   - As the prompt's last sentence: "Call the `close_session` tool once the gate is finished: the push landed, or Joe answered a red check and nothing is left to do. While a red gate is waiting on Joe, do not end the chat." The chat then closes only once the work is pushed or Joe has settled a red check, so a red gate never closes behind Joe's back. A hidden gate sub (Subchats mode) does not act on that sentence: the app's gate prompt voids it, `close_session` is refused for a sub, and the sub ends with `finish_subchat`.
3. Tell Joe the gate moved, and stop. In Subchats mode the gate runs as a hidden sub: its questions show in this chat and its card says whether it pushed. Otherwise it moved to the new chat. This chat does not push and makes no further commits in that repo until the gate chat reports pushed (its HEAD guard would refuse anyway).

A gate chat spawned this way carries the parent's push ask, per `snippets/auto-commit.md`.
