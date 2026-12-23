<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=7, reconfirm-count=1, content-hash=13fb2f52 -->
<!-- duplicate-checked -->
# red-check reports RED when the pre-fix worktree cannot even build

**Type:** task
**Origin:** ai
**Summary:** `skills/close/red-check.ps1` printed "RED confirmed: test failed against pre-fix code (exit 101)" when cargo had failed before compiling a single test, and it showed none of the test output.

## Goal
Only an actual test failure counts as RED. A setup failure in the pre-fix worktree (a dependency that cannot resolve, a build error, a missing generated input) is reported as INCONCLUSIVE with the reason.

## Context
2026-11-10, claude_usage_in_taskbar session 3c72edf2, proving the held.json-per-instance test red. The detached worktree red-check makes has no initialised `vendor/tauri_kit` submodule and no gitignored `dist/`. cargo exits 101 with `failed to get tauri_kit_audio as a dependency`, which is the same code a failing test returns, and the script took it as RED. The script's output held only "Preparing worktree" and the RED line, so the cause could not be seen. A manual pre-fix worktree with the submodule initialised showed the real assertion failure. Related: also passing a `-FixPaths` array through `powershell -File` collapses it into one comma-joined string ("has no uncommitted changes"), so it must be called from PowerShell with `@(...)`.

## Approach
Tee the TestCommand's output into the script's own output (at least the tail). For a repo with submodules, run `git submodule update --init` in the worktree, and copy any `bootstrap` inputs the repo declares (claude_usage_in_taskbar: `dist/`, `src/types/ipc.generated.ts`), or run the repo's bootstrap script when one exists. Treat a cargo exit 101 with no `test result:` line as INCONCLUSIVE. The same applies to other runners: no test-summary line means no verdict.

## Acceptance
On a Rust repo whose pre-fix worktree cannot resolve a dependency, red-check prints INCONCLUSIVE and the cargo error, not RED. A genuine assertion failure still prints RED, with the failing test's panic message visible.

## Notes

- done in tools/red-check.ps1 + tools/test_red_check.py (2026-12-23); Windows junction branch not run on macOS
