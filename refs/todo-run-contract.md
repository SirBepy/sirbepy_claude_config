# Todo run contract

The rules `/finish-todos` and `/cleanup-todos` share for deciding what a backlog todo needs from
Joe, how an unattended run writes that down, and how a todo is scored EASY / HARD / PRODUCT. Backlog
format, claims and `done/` live in `refs/ai-todos-format.md`; this file does not restate them.

## Precedence

An unattended run (a `/finish-todos` sub, any caller that cannot block on a card) SUPERSEDES the
global "front-load all questions before starting" rule and every nested skill's `AskUserQuestion`
step: it never stops mid-run to ask. `/finish-todos`'s one opening card is the run's compliance with
that rule. Everything else stays in force: CLAUDE.md, `/commit` only (never raw `git commit`), and
every Hard Stop and the 3-strike runaway guard in `/autopilot`.

## Triage: AUTO or DEV

Per todo, a bucket:

- **AUTO** - no dev decision is genuinely required. This INCLUDES real design and architecture
  judgment calls, which a bounded `/iterate-it` converges on its own. The bar for AUTO is not
  "obvious", it is "a competent agent can reach a defensible answer without the dev".
- **DEV** - a genuine fork only the dev can settle: personal taste with no defensible default (unit
  preference, which of three equally-valid interaction models he wants), a hard stop from
  `/autopilot`'s list (credentials, destructive or irreversible, physical action), or a decision
  whose blast radius is large and hard to reverse.
- If **DEV**: the exact question(s), each tagged `[UX]`/`[ARCH]`/`[SEC]`/`[DATA]`/`[TOOLING]`, with
  2-4 concrete options and a recommendation where one exists.

**Lean AUTO, not DEV.** Defaulting to DEV when in doubt ended up refusing to touch most of the
backlog. Mark DEV only when you can name why a defensible answer is impossible without the dev:
"it's a design decision" is not a reason, that is what `/iterate-it` is for.

Also scan every todo for an existing `## Open questions` block written by a previous run. Those are
pre-crystallized DEV questions and feed the card directly, no re-derivation.

## Recommendation gate

Applied to every question before it can reach Joe, including one carried in from a previous run's
`## Open questions` block. Test: can the run write a `Recommended: **(x)**` line for it? If yes it
fails the gate by construction: it is a decision, not a question. Decide it, note the one-line
reason, and write it into the todo's `## Decided` block. Only a question with no defensible
recommendation passes the gate and is asked.

## Parking what is left

Edit the todo file to carry these sections, placed after `## Acceptance` (`## Open questions` after
`## Decided` when both exist).

**`## Decided`** - everything the gate disqualified because it carried a defensible `Recommended:`
line:

```md
## Decided

Decided by /finish-todos on <YYYY-MM-DD>.

- [x] [UX] <question> - decided **<x>**, because <one-line reason>.
```

**`## Open questions`** - the genuine residue only: a hard-stop blocker needing the dev's physical
action (credential, hardware, destructive op), a fact only the dev holds (no options to weigh), or
taste with no argument either way (a real tie, not caution). Anything that would carry a
`Recommended:` line belongs in `## Decided` instead:

```md
## Open questions

Written by /finish-todos on <YYYY-MM-DD>. The next run opens with these.

- [ ] [UX] <question> - options: <a> / <b> / <c>.
- [ ] [SEC] <fact only the dev holds>.
- [ ] [TOOLING] <physical action the dev has to take>.
```

Rules:

- One checkbox per item in each section, domain-tagged when the item is a choice or a decision.
- A blocker needing the dev's physical action is phrased as what he has to do, not as a choice, and
  never carries a `Recommended:` line: there is nothing to recommend.
- Refresh an existing block of either kind rather than stacking a second one; drop an item from
  `## Open questions` once it moves to `## Decided` or gets answered.
- `## Open questions` is greppable on purpose: triage and the opening card read it back on the next
  run. `## Decided` is a record, not a trigger.
- `## Deferred questions` and its `loop-skip` comment are `/finish-todos`'s own state, not part of
  this contract.
- Never write git instructions into a todo, per the format contract's off-limits rule.

## Unattended cleanup semantics

`/cleanup-todos` run unattended still prints its full report. Its origin rule then applies
unchanged: `ai`/absent-origin todos that are dead, duplicate or not worth doing ARE archived, with no
confirm gate (that gate never existed for them). `dev`-origin candidates are carried, not acted on,
and go to the opening card as drop or merge questions.

## Scoring: PRODUCT, EASY, HARD

Check PRODUCT first: it overrides EASY/HARD when it applies.

| Label | Criteria |
|-------|----------|
| PRODUCT | Adds, removes, or alters user-facing functionality or behavior, OR the file carries a `Type: product-change` header (authoritative when present, don't re-litigate) |
| EASY | Self-contained: single file or tightly scoped, no open design questions, no external service calls, no new decisions required, acceptance criteria is clear |
| HARD | Anything else: multi-file, open design question, external service, requires dev input before starting |

When in doubt between EASY and HARD, label HARD. A PRODUCT todo is never auto-executed: it is
only offered when Joe explicitly says he is doing product work.
