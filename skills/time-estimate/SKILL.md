---
name: time-estimate
description: Use before giving any duration estimate for a task, sub or todo. Grounds it in measured past session times.
---

# /time-estimate

> Claude's unaided duration guesses are poor: they anchor on human-developer timelines absorbed
> from training data and ignore the waits Claude's own workflow adds (gates, commits, reviewer
> subagents, a sub queue). Measure, then estimate.

## Procedure

1. **Classify the job** in a few keywords (`todo`, `skill`, `hook`, `ui`, `review`, a project name).
2. **Pull comparable measured jobs**:

   ```
   python3 ~/.claude/skills/time-estimate/durations.py --match "kw1,kw2" --list 5
   python3 ~/.claude/skills/time-estimate/durations.py --subs --match "kw1" --list 5
   ```

   It reads the 500 most recently modified `~/.claude*/projects/*/*.jsonl` transcripts (`--limit N`,
   0 = all, which takes minutes on a busy machine), so it covers all repos on this machine. `--subs` limits to sub-chat jobs (a brief plus one task, the closest match to a
   delegated job). `active` drops idle gaps over 10 minutes (the dev away); `wall` is first to last
   event.
3. **Widen when n is small.** Under about 8 matches, drop a keyword or drop `--subs` and say the
   sample is thin. With no match at all, the estimate is a guess: label it `UNVERIFIED guess`.
4. **Answer as a range with its basis**, never a bare number: `about 10-20 min active (p25-p75 of
   n=48 comparable subs); p90 is 18 min`. Quote the median as the likely case and p90 as the
   plan-for-it ceiling.
5. **Say which clock.** Active time is Claude working; wall time includes the dev-away gaps and queue
   waits. A deadline or "when will it be done" question needs wall, a cost question needs active.

## Adjust for what the history cannot see

Add time only when the job has a known step that comparable past jobs mostly lack, and name it:
a push gate, an e2e run, a second reviewer pass, a dependency install, a build on a cold cache.
Never pad silently.

## Calibrate yourself

When a job you estimated finishes, compare the real active minutes (same script, `--match` on its
brief) with what you said. A repeated miss in one direction (always 2x over) is worth one line in
the reply to the dev, so he can discount the next estimate.

## Limits

- Transcripts hold time, not effort: two jobs with the same keywords can differ a lot. The
  percentile spread is the honest uncertainty, report it.
- A session that was resumed or forked can split one job across several files, which skews short.
- Only this machine's transcripts are read. A Mac and a PC each see their own history.
- Third-party estimation skills were surveyed 2026-12-23 and not adopted: their multipliers and
  story-point tables are generic, none read this workflow's own transcripts.
