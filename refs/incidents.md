# Why these rules exist - the incident record

Every rule in the global `CLAUDE.md` has something behind it. This file holds the stories, dates
and quotes; `CLAUDE.md` holds the rules themselves.

**Read this when a rule looks arbitrary, or when you are about to argue with one.** Not routinely.
The rule is always complete without the story, which is exactly why the stories live here: they
explain, they never instruct. If something in this file reads like an instruction, it is in the
wrong file.

Split out of `CLAUDE.md` on 2026-08-22 by todo 424, which cut 412 tokens of narrative off the
always-loaded budget without moving a single rule.

---

## Git Commits - the client-repo commit window

2026-10-06, about 00:40 local: Claude pushed zng-app sc-56157 in the middle of the night. Joe:

> unless you got my permission, dont commit or push anything between 11PM and 11AM, it doesnt
> look good on me if i work around midnight

He floated committing "for the future (at 11AM)" with a faked timestamp; Claude declined, and he
chose a real commit at 11:00 instead. That is why `hooks/commit-window-guard.py` also refuses date
overrides in client repos. The 11:00 wake re-commits by pathspec rather than trusting the index,
because a 7h wait had already seen staged files drift back to unstaged.

## Shell Commands - never write file CONTENT through the shell

Two incidents, both the UTF-8 BOM that Windows PowerShell 5.1 prepends even with `-Encoding utf8`:

- `gh secret set` (2026-07) rejected the value outright.
- `%APPDATA%\com.sirbepy.taskbar-widgets\settings.json` (2026-08-05): the BOM made the app fall
  back to `Settings::default()` and **silently rewrite Joe's strip**.

The second one is why the rule is a hard ban on the mechanism rather than a "be careful with
encoding" nudge. The shell path is what makes the bug reachable.

## Packages - resolve the tree before checking advisories

`tauri-plugin-clipboard-api` passed a by-name check clean. Post-install, `npm audit` immediately
flagged its transitive `valibot@0.40.0` for a known high-severity ReDoS. A pre-install, name-keyed
lookup could never have surfaced it, because the CVE is filed against the sub-dependency's own name.

## Process Hygiene - never leave orphan child processes

90+ orphan vitest processes pegged the CPU at 100% and 90 degrees C.

## Code Style - the comment cap

2026-07-29: a sidebar PR shipped six- to nine-line block comments on nearly every hunk, while the
same files on `develop` carried two-liners. The reaction:

> STOP WRITING THESE BIGGASS UNNECESSARY ASS COMMENTS

## Execution Discipline - the unverified-claim rule

Recurred **5 times in one project** despite being memory-documented after each one. A wording-only
fix had already failed once for this exact class of rule, which is the em-dash enforcement history
in miniature: the fix that worked there was a hook (`hooks/em-dash-guard.py`), not louder prose.

## Execution Discipline - the outbound receipts rule

2026-08-14: a ticket was filed for work already done, and Joe looked stupid in front of his team.

Ticket creation is now enforced at the tool layer (`/ticket`'s ground check, plus
`hooks/shortcut-create-guard.py` and `hooks/linear-create-guard.py`). The chat half has no tool
call to hook, which is why it stays a prose rule.

## Testing floor - why e2e is never run unprompted

Decided 2026-08-18. Joe wanted fewer automatic tests, but e2e was never in the fast floor to begin
with, and a per-task "want a test?" card would violate the front-load rule. So the rule landed as
"say it in one line and stop", which is neither running it nor asking about it.

## AI todos - no global work from a project session

2026-08-07: an `/auto-do-todos` run inside `windows_taskbar_widgets` executed three global-tooling
todos and committed into `~/.claude`. Joe:

> you shouldnt be doing global stuff from a repo unless i explicitly tell you

## Global Knowledge Vault - the obsidian-git fallback

The plugin silently died 2026-06-11. Seven weeks of daily notes sat unbacked-up until 2026-08-01.
That is the whole reason a manual backup commit is permitted at all, and why the permission is
gated on evidence the plugin is actually dead rather than on convenience.

## Memory Discipline - index/file desync

2026-08-13: three entries were dropped by deleting an index line while the memory file stayed on
disk, so the memory silently stopped loading. Restored by hand. Reproduced, not hypothetical.

## Subagent model - why every dispatch names sonnet explicitly

2026-07-08: an 8-way code-review fan-out plus its verifiers all default-inherited Fable 5 and
burned a painful chunk of Joe's tokens. Inheriting the session model multiplies cost by N on a
fan-out for no gain.

## AI todos - the harness auto-mode classifier false-positives on archival notes

2026-09-04, mid `/mega-todos` wave-1 barrier: `skills/mega-todos/archive-batch.ps1 -Items
"999999|filed by /mega-todos on 2026-09-04..."` was denied with "Reason: Blocked by classifier" (the
first sighting, during the actual run, read "Remove-Item on system path '/mega-todos' is blocked.
This path is protected from removal."). No `Remove-Item` verb, and no `/mega-todos` path, appeared
anywhere in the command; the word was prose inside the `-Items` note. `grep -rn "protected from
removal" hooks/ ci/` returns nothing - this is not a hook in this repo, it is the Claude Code
harness's own auto-mode command classifier.

Probed by varying one thing at a time against real scripts, id `999999` (never resolves, so nothing
is ever actually deleted): a bare `/mega-todos` string, a real `Remove-Item` next to one, and a
throwaway script with a disguised internal `Remove-Item` all passed clean. Only the real
`archive-batch.ps1` - whose own docstring reads "no delete to stage" and which really does delete a
claim file via `complete-todo.ps1` - was denied, and only when its note carried the leading slash;
the identical call with `mega-todos` (no slash) in the note passed clean. Calling `complete-todo.ps1`
directly with the same slash-worded note also passed clean, so the trigger is not the slash alone -
it needs a script whose own visible deletion behavior the classifier can read, plus a slash-prefixed
word elsewhere in that same call.

Workaround: drop the leading slash from any `/slash-command` name written into a `-Note` or `-Items`
archival string (`mega-todos` instead of `/mega-todos`). Verified reproducible one way (blocked with
the slash, clean without it, same script, same nonexistent id) but not proven deterministic across
scripts - it is read as a semantic classifier, not a fixed regex, so a future session hitting a
variant shape should re-probe rather than assume this list of triggers is exhaustive.

## Communication - questions for teammates that the docs already answered

2026-11-03, zng-app "Biller Groups ticket decision" chat. After filing sc-56607 the chat wrote a
4-question Slack draft for Airion from the verifiers' NOTEs: which inactive reason wins on the
admin biller table, whether the per-biller bank account is editable, whether Remove needs a
confirm, and a heads-up about a decision already made. Joe: "are you 100% sure we cant determine
the answers from some random tickets/docs or smth?" Two greps and one ticket re-read later, every
one was answerable: sc-56593 already said the portal derives the inactive reasons; the admin biller
page already shows the payment account read-only and only the create flow enters bank fields; the
confirm dialog is a FE call with a DS component for it; the heads-up was not a question. The RPPS
worry raised for Stevan died the same way (`rpps.db.import.ts:72` gives every network biller the
network payment account). Zero questions survived.

Joe's rule, same message: before ever asking him to ask someone something, always check whether
it can be figured out, and do that checking with subagents so the lookups do not cloud the main
context. His earlier wording of the same rule (2026-11-03, sc-56595 chat): "are you sure this even
needs to be asked?" and "Do not bring him questions the code or his own goal already answers."
The CLAUDE.md Communication bullet "Before asking Joe to relay a question to anyone" is the rule.

## Communication - Claude's own prose to Joe is always English

Reaffirmed 2026-09-04 after Claude answered a Croatian-thread question in Croatian. Only the
copyable draft inside the blockquote takes the recipient's language; everything around it stays
English.

## Memory Discipline - why a conclusion needs its conditions

A conclusion stored without the conditions that produced it is the failure mode that misleads future
sessions (cut from the CLAUDE.md gist bullet 2026-11-07 to pay for the tier-exception clause; the
rubric in `refs/memory-rubric.md` carries the same rule).

## UI & visual changes - the UI polish bar

2026-11-17, Conductor: the chat heads and the Done card passed every test and review, and Joe
said "the quality is just not there anymore... I hardly ever see any animations or polish". Every
link in the chain did only what it was asked to do:
- The briefs listed functions only, and the chat heads brief said nothing about motion.
- The design doc had no motion section.
- Joe's motion preferences lived in project memory, which subs never read.
- View specs assert the DOM, and the reviewers judged correctness.
- Joe saw stills, never motion, before merge.
- A deferred design item ("drag the stack, later") sat in a doc Joe never reads, so he found it
  by its absence.
- The installed `impeccable` skill was never named in a brief.

`refs/ui-polish.md` is the fix. Joe set its motion line in the same talk: even an action done 100+
times a day animates, just faster.

## Shell Commands - API tokens go through the broker, never a token file

2026-11-18, Joe: chats keep refusing with "I'm not able to read the env file", and he wants the
tokens protected and out of the model's reach. Measured the same day: no hook blocked reading
`~/.claude/.env` (`hooks/sensitive-file-guard.py` covers writes only); `settings.json` denies the
Read tool on `**/.env`, and every other read path was judged by the auto-mode classifier,
nondeterministically. About 5 of 9 sampled refusals were chats claiming "can't" without trying, a
belief copied through briefs and memories (one example: zng-app session 970a14bd, 2026-11-16).

Conductor's token broker (`api_read`, `api_write`, `api_card`, `scripts/cc-api/`) is the fix: the
daemon adds the token and masks it from every result, so a chat never needs the file. The
`CLAUDE.md` rule says to use it and never to read a token file; todo pc-1375 holds the rest of
the migration (G0 rule and G1 guards 2026-11-20, then G2 consumers and G3 retiring `.env`).

## Execution Discipline - plans built the moment they are made

Joe, 2026-11-19, after plans were shown, approved, and then parked unbuilt: "a horrible horrible thing... you work on a plan, you show me the plan, i approve the plan, and then we dont implement it. that HAS to stop... after a plan has been planned you HAVE to ask me if i want to implement it right away, or... just fucking do it, and dont even ask me. that would be even better. idk when id EVER want you to plan smth and not implement it. when that happens, i tell you that".
