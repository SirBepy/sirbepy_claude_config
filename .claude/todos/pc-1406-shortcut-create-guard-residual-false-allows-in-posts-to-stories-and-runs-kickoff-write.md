<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: pc-1340 and pc-1388 are done; this is what their fresh review found and left open -->
# Shortcut create guard: residual false allows in posts_to_stories and runs_kickoff_write

**Type:** task
**Origin:** ai
**Summary:** A fresh review of the pc-1340 and pc-1388 changes found creates that still pass `hooks/shortcut-create-guard.py` unmarked, none introduced by those changes except the kickoff ones listed.

## Goal

Each input below is a create (`guard.is_story_creation` True), with a regression test that is red first (`tools/red-check.ps1`). Guards fail closed.

## Context

Found 2026-12-23 by a sonnet reviewer of c03729b..HEAD, confirmed by running them from a file. U is `https://api.app.shortcut.com/api/v3/stories`.

Existed before pc-1340 (the regexes in `hooks/shortcut-create-guard.py:50-54` read raw text, not words):

- `curl '-X' POST U/bulk`, `curl "-X" POST U` and `curl \-X POST U`: a quoted or escaped verb flag is invisible to `POST_VERB_RE`.
- `curl -X "POST" U -T p.json`, `curl --json @p.json U`, `curl -F a=b U/bulk`: `DATA_FLAG_RE` has no `--json`, `-F`/`--form` or `-T`/`--upload-file`, and `POST_VERB_RE` does not accept a quoted verb.

Left open in `runs_kickoff_write` (`hooks/_python_http_write.py`), the pc-1388 matcher:

- python API calls that dodge `_KICKOFF_CALL_RE`: `python -c "from kickoff import cmd_create as c; c(a)"`, `getattr(kickoff,'cmd_create')(a)`, `kickoff.main(['create', ...])`.
- the subcommand arrives by pipe or a split name: `printf 'create\n' | xargs -n1 python kickoff.py`, `K=kick; python ${K}off.py create`, `Start-Process python -ArgumentList kickoff.py,create`.
- false denies: a heredoc body line that merely names `kickoff.py create` when fed to a text command (`git commit -F - <<EOF`), and `rg "kickoff.cmd_describe"` (the call regex matches inside quotes).

The in-script check (`kickoff.py create` refusing without the marker, which also covers a call from inside another script) was parked with the F1 lane because `skills/zng-kickoff/scripts/kickoff.py` and its SKILL.md belong to pc-1356 and pc-1384.

## Approach

1. In `posts_to_stories`, decide the verb and body flags from `_statement_words` (a word equal to `-X`/`--request`, a `-Method` value, any of `-d --data* --json -F --form -T --upload-file`) instead of regexes over raw text.
2. Add the kickoff shapes above to `hooks/test_shortcut_create_guard.py`, then close the ones that can be closed without false-denying normal commit and search commands.
3. Once pc-1356 and pc-1384 land, add the marker check inside `kickoff.py create` and `describe`.

## Acceptance

- Every input above that is a create returns True from `is_story_creation`, red before the fix.
- The existing cases in `hooks/test_shortcut_create_guard.py` and `hooks/test_outbound_verify_guard.py` still pass.
