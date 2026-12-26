# disk-doctor: confirmation gates

Shared by `windows.md` and `macos.md`: the delete gate (never optional) and the rule for
platform-file edits (no gate).

## Delete-confirmation gate (required before ANY delete/uninstall runs)

Confirmed with Joe 2026-08-29: Claude may run a delete/uninstall command itself (not just hand it
to Joe), but ONLY per-item through the `mcp__cc_conductor__ask_user_question` tool - never on a
bare chat "yes"/"go ahead", and never a standing grant that covers future items or a whole batch.
Each item needs its own fresh approval, even within the same session, even if Joe approved a
similar item minutes earlier.

**Tool fallback.** `mcp__cc_conductor__ask_user_question` exists only in a Conductor-hosted
session. Where it is absent (2026-09-01: the session that broke this gate had no such tool), use the
built-in `AskUserQuestion` with the same per-item content; never fall back to a plain-chat "yes". If
neither tool exists, delete nothing: list the commands for Joe to run himself.

A scope question ("which runtime?", "how many `.dart_tool` dirs?") is not an approval: it never names
the exact command, so a delete still needs its own card afterwards.

- One question per delete candidate (or a tightly related group Joe would obviously treat as one
  unit, e.g. "these 30 files from the age-based sweep") - never fold unrelated candidates from a
  ranked report into a single question.
- The question must name the exact path(s), size, and the exact command about to run - Joe is
  approving that specific command, not a category.
- The question must also name (a) what created the item - which tool, app, or session type, and
  how that was determined (a known cache/build-artifact pattern, a path convention, a grep hit),
  and (b) last-use evidence - the newest file mtime under it, or "unknown" if that wasn't checked
  (Windows: `quick-scan.ps1 -Mode idle -Path <dir>` returns the first file newer than N days in 1 to 3 s,
  which is enough for the 21-day rule; a full newest-file walk of a big tree is not worth the minutes).
  "Nothing references it" needs a receipt (a grep result, a process list), not an assertion. This
  is the information Joe actually asks for before approving (2026-10-05: 4 of 7 cards stalled on
  "what's it from?" / "are we still using it?" and needed a second round to answer).
- **Mtime alone is not last-use evidence for a venv, model dir, or anything a running process
  reads without writing to.** A venv's own files don't get touched while a long-running service
  imports from them, so a venv that hasn't been modified in months can still be the live backing
  for a process running right now (2026-10-14: `stt-sidecar\.venv` showed no file newer than
  2026-08-06 yet had two `server.py` processes actively running out of it at delete time - caught
  only because `Remove-Item` hit an access-denied on an open `.pyd` and the locking-process check
  from the Windows gotcha above was run). Before asking about any `.venv`/model-weights/library dir
  specifically (not needed for a plain build-output dir like `build`/`dist`/`target`, which no
  process holds open while idle), check for a process with that path in its working directory or
  command line (`Get-CimInstance Win32_Process -Filter "Name='<exe>'" | Where-Object { $_.CommandLine
  -match '<path-fragment>' }`) and fold the result into the last-use evidence line.
- NEVER-TOUCH entries (below, in the platform file) are never offered as an option, regardless of
  anything Joe says in the same conversation - if Joe asks for one anyway, say why it's off the
  table instead of asking.
- Only the approved item's exact command runs. A rejected or ignored item is left for Joe to
  handle himself, and is not re-asked later in the same report without new information.
- After running it, verify independently (`Test-Path`, registry check, etc. per the gotcha above)
  before reporting success - never trust the command's own exit code.

**This gate is only partly backed by mechanical enforcement, so read it as the main thing standing
between a decision and a deleted file.** As of 2026-09-04, `hooks/destructive-command-guard.py`'s
MIDDLE tier asks on `Clear-RecycleBin`, `cleanmgr`, `docker ... prune`, `winget`/`choco uninstall`,
`Uninstall-Package`, `msiexec /X` and (macOS, 2026-12-26) `xcrun simctl delete` / `simctl runtime delete`, alongside the older mkfs/dd/chmod-777/git-reset-hard/
git-clean-f/SQL-delete/diskpart checks. What it still does NOT cover is an ordinary scoped
`Remove-Item` or `rm -rf` (the 2026-09-01 Mac batch was `rm -rf`) - that only trips when it targets a drive root or a home reference, deliberately, since
`settings.json` runs `defaultMode: auto` and a broader match would prompt on routine scratch cleanup.

## Platform-file edits: no confirmation

Joe, 2026-10-05: the old "reply YES to apply" block was never read, so SCAN LOG / KNOWN-SAFE /
NEVER-TOUCH additions are written straight into the platform file at the end of a `/disk-doctor`
run, without asking. Name what was added in one line of the final summary, and commit it with the
rest of the run. This covers only those three sections. Every delete still goes through the
delete-confirmation gate above.
