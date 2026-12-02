# clockify-reconciliator - Friday run (`--friday`)

Read this file only when the invocation contains `--friday` (the Friday schedule's prompt). It
replaces the Mon-Thu "build a proposal, wait for a card" flow for ONE run per week: the Friday
15:30 run finishes the whole week with no card, takes HubStaff's own screenshot, and hands it to
Cinnamon's two people.

Why (Joe, 2026-12-02): Cinnamon Agency (Kristina Zecevic) keeps not getting the weekly HubStaff hours
screenshot. Their platform accepts hours only until **Monday 11:00**, then locks, and their own
words were "we never know if Clockify and HubStaff match 100%, and they have to match". Kristina,
2026-12-01: "can you send us HubStaff on Fridays once you finish everything for that week?" Joe:
"Hello može može". So the screenshot goes out automatically every Friday.

## Settings: one place for the times

`friday.json` holds `run_time` (15:30) and `send_time` (16:00), the recipients and the send mode.
Joe may later move them to 20:00 / 21:00. To move them: edit `friday.json`, then re-apply the
Conductor schedule (below). `send_time` is read fresh by every run, so changing it needs no
schedule edit at all; only `run_time` lives in a Conductor schedule item.

The repo is public, so the recipients' chat addresses never go in `friday.json`: they live in the
gitignored `friday.local.json` (`{"addresses": {"kristina": "...", "hrvoje": "..."}}`, plus an
optional `send` override such as `{"mode": "rodge", "command": "..."}`), which `friday_send.py`
merges over it. A test target is a run with both addresses pointed at Joe's own DM; never at the
real two before Joe confirms a test message arrived.

**The recurring schedule (one item):** `schedule add`, `target new_chat`, cwd
`C:\Users\tecno\Desktop\Projects\zng-app`, `at` the next Friday at `run_time`, `repeat weekly`,
model opus, name `Friday HubStaff run`, prompt = the "Schedule prompt" at the end of this file. To
change `run_time`: `schedule cancel` that item, add it again at the new time, and edit
`friday.json` to match. Do not touch item `bbf29aef` (the weekday 23:55 run, below).

**How Mon-Thu stays as it was:** `bbf29aef` fires Mon-Fri 23:55 (its `weekdays` are 0=Mon..4=Fri,
`scheduled_items.rs:103` in the Conductor repo) with `check-ran.py zirtue` as its guard. This
run marks Mon to Fri at step 3, so on a Friday the guard finds today's marker and skips the 23:55
firing. If the 15:30 run never started (PC off, app closed) there is no marker and `bbf29aef` still
fires on Friday night with its old card flow, which is the intended fallback.

## The run

**Step 0, before anything else: arm the watchdog.** A chat that dies (crash, context overflow, app
closed, a hung HubStaff login) can never push its own failure, so a second item outside the chat
checks at send time. `schedule add`, once, `at` today's `send_time` (from `friday.json`, so it moves
with the setting), target new_chat, cwd `C:\Users\tecno\.claude`, name `Friday watchdog`, prompt: "Run
`python C:\Users\tecno\.claude\skills\clockify-reconciliator\friday_send.py check-ready` (today's
date). Exit 0 and send.mode `rodge`: also read both messages back through rodge's list command and
push-notify Joe if either is not sent or scheduled. Exit 0 and send.mode `manual-notify`: run
`friday_send.py messages --commit`, then push-notify Joe 'HubStaff screenshot <png> is ready, send
it to Kristina (<her text>) and Hrvoje (<his text>) now'. Non-zero exit: push-notify Joe 'Friday
HubStaff send FAILED: <reason>. Fix before Mon 11:00.' Load `PushNotification` with ToolSearch
first. Then close this chat." If `schedule add` itself fails, push-notify Joe at once and stop: an
unwatched run is worse than none.

Window: this week's Monday to Friday as an explicit range `YYYY-MM-DD..YYYY-MM-DD` (it starts
Monday 00:00 and runs through the week's elapsed end, so step 9a's full-week gate and step 10a's
condition 4 hold). Run SKILL.md steps 1 to 8a exactly as written (config, run marker, fetch,
memory check, commits, gap detection, proposals, the step 7a dual-bound subagents). The deviations:

1. **Step 9: no card.** Do not ask the Apply all / some / cancel question. Push the week as the usual
   visual (`send_message` with `visuals` or `show_preview`, as step 9a says) so Joe can read it
   afterward, then apply every row of the proposal (step 10). The hard rules in SKILL.md "Rules"
   still hold: nothing invented, no entry with a description touched, 5-minute marks, no same-project
   overlap.
2. **Anything that would have needed a question is a failure, not a guess.** A day with zero commits
   ("ask the dev what was done"), a stated-target scope question, a timezone spot-check mismatch,
   an integrity-check fetch that stays stale after one retry: write nothing for what is unclear, then
   go to **Failure** with the question as the reason.
3. **Step 10a: the gate must pass.** Run step 10's writes, then a LIVE re-fetch. If the week is still
   below `weekly_target_hours`, that is a **Failure** with the real numbers ("week is at 18h 30m of
   the 20h target"), because HubStaff would be skipped and Friday's screenshot would not exist.
4. **HubStaff, applied fully with no card.** Run hubstaff.md's Step 2 preflight and Step 11
   comparison. Whatever step 11 flags (add missing, edit boundary, trim excess) is applied through
   "HubStaff update mode" using its standard defaults (full window, Reason `Forgot to start/stop
   timer`, billable unchecked, Clockify description as the note) WITHOUT the scope question or the
   proposed-edit table: the "Empty HubStaff window" evidence rule (control fetch in another week)
   still applies before any bulk add, because a wrong add cannot be undone from here. If that
   evidence check fails, that is a **Failure**.
5. **Verify, then compare.** After every mutation, re-fetch HubStaff through the activities API
   (step 11's day-by-day fetch) and re-run step 11 over a fresh Clockify fetch. Done means: no
   flagged day, no per-entry gap, and the week totals agree to the minute. Anything else is a
   **Failure** that names the day, both windows and both totals.
6. **Step 12 screenshot** for this one week into `--out-dir C:/Users/tecno/Desktop`, with `--weeks`
   set to that week's full `Mon:Sun` pair (`2026-11-30:2026-12-06`), never `Mon:Fri`: the file name
   carries the Sunday and `friday_send.py` refuses any other name. Open the PNG with Read to look
   at the Total row, and compare numerically too: the script's `totalHours` (H:MM:SS) must equal the
   Clockify week total to the minute. A `warning` from `hs_weekshot.cjs`, or any mismatch, is a
   **Failure**.
7. **A weekday with no commits is a failure, not a guess**, holidays and days off included: the
   failure names the day, and Joe reruns it by hand (a manual `/clockify-reconciliator zirtue` for the
   week, then the Friday steps) after telling Claude what that day was.

## Success

1. `python C:\Users\tecno\.claude\skills\clockify-reconciliator\friday_send.py verify-png --date <today>
   --png <the PNG path>`; exit 0 is required before anything goes out (right week's Mon-Sun file,
   written today, not a half-loaded grid).
2. `python ...\friday_send.py messages --date <today>` for the two texts (Kristina's fixed line, an
   opener for Hrvoje). Nothing is committed to the opener cursor yet.
3. Hand off at `send_time` according to `friday.json` `send.mode`:
   - **`rodge`**: for each recipient run the `send.command` template (placeholders `{address}`,
     `{text_file}`, `{png}`, `{send_at}`; write the text to a temp file first, `send_at` is today's
     date at `send_time` with the Zagreb offset). The CLI is rodge's `scripts/rodgeChat.ts` (its
     manual: `docs/setup/chat-cli.md` in the rodge repo); it needs the rodge desktop app running and
     its saved login. Exit 0 for BOTH means rodge holds two messages for
     `send_time`; read them back through `send.list_command` before saying so. A `warning` of
     `grant_expires_before_send` in the answer is a **Failure** (rodge's Google connection must be
     relinked; a testing-mode grant dies after 7 days). A recipient rodge
     holds as `needs_ok` is a **Failure** ("approve <name> in rodge before 16:00"). Only after both
     are accepted: `friday_send.py messages --date <today> --commit` so the opener counts as used.
   - **`manual-notify`** (the fallback when rodge cannot send): nothing to hand off, the step 0
     watchdog is the notification and commits the opener when Joe is told to send it.
4. Only now record success, so a death before this point leaves no `ok` behind (the watchdog then
   reports "did not record one"): `friday_send.py record --date <today> --status ok --png <the PNG
   path> --hours <total, e.g. 20.0>`, then `friday_send.py check-ready --date <today>` must exit 0.
5. Push-notify Joe once the hand-off is in place: `PushNotification` (load its schema with
   ToolSearch first) "HubStaff week 20.0h matched Clockify, screenshot goes out at 16:00". One line,
   never a wall of text. Close the chat.

## Failure

Never silent, never later than `send_time`, and the Monday 11:00 lock is the real deadline:

1. `friday_send.py record --date <today> --status failed --reason "<what failed, with numbers>"`.
2. `PushNotification` right away: "Friday HubStaff run FAILED: <reason>. Fix before Mon 11:00." Lead with
   what failed, not with the date.
3. Say the same in the chat's last message and leave the chat open (a failed run is not
   "finished"). Do not send anything to Cinnamon after a failure: a screenshot that does not match
   Clockify is exactly what they said they cannot accept.

An uncaught error is a failure too: wrap the run so the notification above fires from the error path.

## Dry run (checking this flow without writing anything)

`python ...\friday_send.py dry-run --date <a Friday>` prints both message texts (no cursor change)
and whether a fresh screenshot is on record. To dry-run the whole week, do steps 1 to 8a and step 11
read-only, take no step 10 writes and no HubStaff mutation, skip `record` and the hand-off, and print
what each would have been.

## Schedule prompt (the recurring item's text)

> Run /clockify-reconciliator for the zirtue project with --friday. Read C:\Users\tecno\.claude\skills\clockify-reconciliator\SKILL.md and C:\Users\tecno\.claude\skills\clockify-reconciliator\friday.md in full and follow them: this is the Friday run, no approval card, apply everything, take HubStaff's own screenshot, hand it to rodge for the send time in friday.json. Any failure is push-notified to Joe at once. Close this chat only after the hand-off succeeded.
