<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
# invoice.py should be split at the pure/IO boundary

**Type:** task
**Origin:** ai
**Summary:** Move the pure invoice rules and UBL build/parse out of `skills/invoice-cinnamon/invoice.py` (665 lines) into their own module, leaving IO and the commands behind.

## Goal

`invoice.py` holds only the HTTP/ePoslovanje/Clockify IO and the `cmd_*` commands; a new module (e.g. `ubl.py`) holds `CFG`, the date, rounding and numbering helpers, `build_xml`, `read_invoice` and `self_check`.

## Context

Found by `/code-check shas:fc27822 72d3edf` on 2026-11-11 (close of the session that built the skill). `skills/invoice-cinnamon/invoice.py` is 665 lines and mixes four jobs: rules, UBL XML, network IO, CLI commands. Class 2 (structural), filed not applied.

## Approach

Cut along the existing section comments (`# ---- pure helpers`, `# ---- IO`, `# ---- commands`). `test_invoice.py` imports `invoice as I` and only reaches pure helpers, so point it at the new module.

## Acceptance

`python -I test_invoice.py` passes (19 tests); `python -I invoice.py history` still lists the sent invoices.

## Notes

- Archived by /cleanup-todos 2026-11-21 (unattended, worth 4): invoice.py is a local-only gitignored skill (commit bba8f69) with no commit path in this repo, its 19 tests pass, and the pure/IO split is marginal structural churn for a one-person tool.
