# /commit steps 6a and 6b: finding the suite, and the fast-check and test-coverage gate

Read from `SKILL.md` steps 6a and 6b. Step 6's baseline comparison (`baseline.md`) applies to a failure from anything below.

## 6a. No `run-tests` skill found: detect an obvious suite before concluding there is nothing to run

Mechanical checks only, excluding `node_modules`/`.git`/vendor dirs:

- **A `ci/run_all.py` at the repo root: run `python ci/run_all.py` and treat its verdict as the whole suite, then skip the remaining bullets** - except for a pure-prose pathspec (next bullet). In `~/.claude` it covers every `hooks/test_*.py` suite, skill-frontmatter validation across every skill and the always-loaded instruction token budget; GitHub Actions runs the same workflow.
- **Pure-prose pathspec in `~/.claude`:** every path is markdown under `skills/` or `refs/` and none is `hooks/`, `tools/`, `ci/`, `CLAUDE.md`, `settings.json`, or any `skills/**/test_*` file or executable script: skip the full `python ci/run_all.py` and run only `python ci/check_skill_frontmatter.py` and `python ci/check_instruction_budget.py`, plus any `test_*` file that names a touched skill or reads a touched file (`Grep` the test files for the path: `skills/release/test_pipeline_order.py` pins `skills/commit/push.md` wording). The full suite still runs at the push gate and in GitHub Actions. A failure in either check on a file outside the pathspec is a peer's uncommitted edit: apply the baseline comparison, do not fix it here. Any executable path in the pathspec means the full suite runs.
- Python: any `test_*.py` or `*_test.py` in the repo; run each with `python <file>`.
- Node: a root `package.json` with a `"test"` script; run the project's package manager `test` command.
- A `tests/` directory with a runner config (`pytest.ini`, `jest.config.*`, etc): run the matching runner.

Step 6's baseline comparison, evidence and unattended-aborts rule apply to whichever matched. If none: say "no test suite detected" explicitly. Slow e2e suites are out of scope here (once per push, in the Pre-push gate).

## 6b. Fast-check and test-coverage gate (every repo, per the floor in `CLAUDE.md`)

- **`/test`** runs in place of step 6a's detection (it also covers typecheck, lint and build); step 6's baseline comparison applies to its failures. A repo with a `run-tests` skill still runs `/test` afterwards for what that skill does not cover.
- **Test coverage check:** `commit-pathspec.sh` enforces it (`[coverage-tests-check]`): if the pathspec changes non-test source files and touches no test file, it refuses. A test file is recognised by basename (`test_*`/`*_test.*`/`*_tests.*`/`*.test.*`/`*.spec.*`/`*-probe.*`/`*-unit.*`) or path segment (`test`/`tests`/`__tests__`/`spec`/`verify`); a `.rs` file whose own content has a line-anchored `#[cfg(test)]` block covers itself. Write the test that fails without the change, or rerun with `--force coverage-tests` and state in the commit report why the change is untestable by Claude. In a repo listed in `refs/local-only-tests.txt` (tests never committed there), an untracked test file in the pathspec is refused outright and never overridable (add it to `.git/info/exclude` instead), and the "no test file in the pathspec" pass condition becomes "an untracked/ignored test-path file was modified somewhere in the repo within the last 24h".
- `/code-check` does not run here; it runs once per push, in the Pre-push gate.
