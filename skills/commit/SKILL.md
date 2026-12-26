---
name: commit
description: Triggers on /commit and its subcommands (v, bump, onlybump, onlyv, push, fold) to commit changes.
argument-hint: "[v|bump|push|onlyv|onlybump|fold <sha>]"
---

# /commit

> Commit changes into clean, well-organized commits.

> Removed: `/commit pushbump` and `/commit pushnbump`. A version bump is `/release`. If invoked with either, stop and tell the dev to use `/release`; never fall back to a plain push.

Sidecars, read on demand (each is a pointer from the step that needs it): `by-hand.md` (step 8 without the script, full reasoning), `baseline.md` (step 6 failures), `test-gate.md` (steps 6a-6b), `push.md` (every push), `fold.md` (`/commit fold`), `edge-cases.md` (merges, partial staging, backdating, branch protection, submodules, hook hazard), `build-watch.md`, `secret-scan.md`, `comment-tense.md`.

## `/commit`

**Commit-guard marker:** the global hook blocks a raw `git commit` only, so the `commit-pathspec.sh` route needs no marker to land a commit (the hook sees `bash ...commit-pathspec.sh`, no `git commit` token). The marker still matters in two cases: a by-hand commit (`by-hand.md`), and a shared checkout, where it registers this session as live so a peer's foreign-hunk check does not treat your dirty files as its own. Write it before the session's first by-hand commit, or first commit in a shared checkout, in its OWN tool call (never chained with the commit, the hook reads the whole command string first), through the helper only:

```powershell
& "C:\Users\tecno\.claude\hooks\write-session-marker.ps1"
```

The marker is keyed to this session and never consumed: one write per session.

**Fast path (a sub or builder committing its own files in a dedicated worktree, i.e. `git rev-parse --git-common-dir` differs from `--git-dir` and nothing else edits that tree).** Skip what the script or the worktree already covers (the weekly cap counts calls); every skipped step still happens, just not as its own call:
- Steps 2-3 (`git status`, `git diff`): skip when this run wrote the changes and knows the file list. Read the diff only for an unfamiliar change.
- Step 5a: skip the separate gate call. `commit-pathspec.sh` runs the same prefilter gate first and refuses on a hit, so fix what it prints and rerun.
- Step 7: skip `git submodule status` when the repo root has no `.gitmodules`.
- Step 7a: skip `list_peers` only (a dedicated worktree has no concurrent editor). `read_messages` stays mandatory: a stop or hold addressed to this session can arrive as a message, and `list_peers` has returned a false empty list, so neither is a receipt that nothing is waiting.
- Step 1a: one call, `git rev-parse HEAD --abbrev-ref HEAD` prints the full sha, then the branch (`--abbrev-ref` only affects the arguments after it).
- Step 8(f): the script's last line is already `git rev-parse HEAD`; read the sha from it, no second call.
- Step 9: run the save step once when the whole job finishes, not after every commit.
- Step 8: never pipe the script or chain `git push` to it (rule (a)).

1. Check for project-level overrides at `.claude/commit-style.md`. If it exists, read it fully and let its rules override the defaults below (prefixes, grouping, message format, etc.), including a documented "pre-commit hook reformats beyond the staged diff" note: if present, follow its stated `--no-verify` authorization and size threshold exactly. Absent such a note, never bypass a hook on your own judgment, except the shared-checkout hazard in step 8, which applies regardless of commit-style.md. Read it once per session, and if it exists but was not actually read this session (not "probably"), read it before step 8.
1a. **Run bookkeeping and branch protection.** Run `git rev-parse --abbrev-ref HEAD` (this run's EXPECTED branch) and `git rev-parse HEAD` (EXPECTED sha); step 8 re-checks both before every commit, and the sha catches a peer commit on the SAME branch. Start this run's OWN-COMMIT list and overlap queue empty; the session's cumulative own-commit list and fold-policy (unset until step 8's end-of-queue question is answered) persist across `/commit` runs, so initialise them only on the session's first. **Branch protection:** a protected-trunk branch (`main`, `master`, `develop`, or a project override) in a repo with a remote and a `GIT_FLOW.md` (or an equivalent rule in root `CLAUDE.md`): read `edge-cases.md` "Branch protection" and ask first. Repos without that convention, and `~/.claude` itself, are not covered.
2. Run `git status`
3. Run `git diff` to understand the changes
4. Infer the right commit prefix (see below, or per project overrides)
5. Check if a linter exists - if yes, run it and fix all issues first
5a. **Em-dash, secret-scan, todo-ref and comment-tense check** (always runs, no size/skip-review gate, no exception for a small diff). One shot via the gate, with `<files>` = the paths this commit will touch, including not-yet-`git add`ed new files (each wrapped script's untracked-file pass makes those visible; a bare `git diff HEAD` cannot):

    ```
    bash ~/.claude/skills/commit/prefilter-gate.sh <files>
    ```

    Absolute script path; the gate resolves EACH path's own repo, so parent-repo and submodule paths can mix. Exit 0 = clean. Exit 1 = a prefilter flagged something (output labeled per script). **Exit 2 = the gate itself could not run** (bad path, no git repo): fix the path/cwd and rerun, not a finding. Treatments, none needing a question: em-dash flagged = fix that added line (only added lines are checked); todo-ref flagged (an added comment citing a backlog todo by number) = drop the number, keep the reason; comment-tense flagged = rewrite the comment to state what the code IS, never what changed. **Secret-scan flagged = STOP, do not auto-fix**: remove the literal, use an env var or secret-store read, re-run (`secret-scan.md`).
6. Check if the repo has a project-level `run-tests` skill at `.claude/skills/run-tests/SKILL.md`. If yes, invoke it and wait. If it fails, do not abort on the raw exit code alone (a failure that already existed before this change is not this change's to fix): run the **baseline comparison** in `baseline.md` (failing-test IDENTITY against `HEAD`, never a pass/fail count) before deciding. A new failure aborts the commit; an unattended run aborts unconditionally and records the identity; a subset-of-baseline failure proceeds with both identity sets recorded as evidence.
6a. **No `run-tests` skill: detect an obvious suite before concluding there is nothing to run.** A root `ci/run_all.py` (`python ci/run_all.py`) is the whole suite, with a lighter check set for a pure-prose pathspec in `~/.claude`; otherwise any `test_*.py`, a `package.json` `test` script, or a `tests/` dir with a runner config. Details and the pure-prose rule: `test-gate.md`. Step 6's baseline comparison applies to a failure. None found: say "no test suite detected" explicitly.
6b. **Fast-check and test-coverage gate** (every repo, per the `CLAUDE.md` floor): `/test` runs in place of 6a's detection, and `commit-pathspec.sh` refuses (`[coverage-tests-check]`) a pathspec that changes non-test source and touches no test file. Write the test that fails without the change, or rerun with `--force coverage-tests` and say in the commit report why the change is untestable by Claude. Recognised test shapes and the `refs/local-only-tests.txt` carve-out: `test-gate.md`. `/code-check` does not run here, it runs once per push.
7. **Submodule check:** run `git submodule status` (no flags). `-` prefix (uninitialized): warn the user, never auto-commit it. `+` prefix (new commits not yet staged in the parent): fine, include `<submodule-path>` in step 8's pathspec. Uncommitted working-tree changes inside it (`git -C <submodule-path> status --porcelain`): follow `edge-cases.md` "Submodule check" (commit inside the submodule first). No submodules, or all clean: skip silently.
7a. **Peer check:** call `read_messages` first, every commit, whether or not `list_peers` shows anyone (it has returned a false empty list before). If an unread message addresses this session, names a file in the pathspec or the feature being committed, or says stop / hold / don't commit or ship, act on it first: proceed only if it is clearly unrelated or superseded, otherwise narrow the pathspec or stop and ask. Then call `list_peers`; another active session needs no pathspec broadcast (a pathspec commit never reads the index, so a peer's staged files cannot ride in; the only interleave is the script's own `git add` of untracked entries). `post_message` only when a peer is mid-edit on a file in the pathspec, addressed to that one peer, naming the file; then proceed, even inside a dedicated worktree. The same `read_messages` check runs again right before `git push` and before any deploy-style step after a commit. All three are MCP tools; if one is unavailable, skip it silently.
8. **Commit by pathspec, never stage-then-commit, via the script.** One call per commit, absolute path:

   ```
   bash ~/.claude/skills/commit/commit-pathspec.sh --expect-branch <1a EXPECTED branch> --expect-sha <1a EXPECTED sha> -m "<message>" -- <files>
   ```

   It runs, in order: prefilter gate, branch guard, HEAD guard, overlap-check, foreign-hunk-check, staged-pathspec coverage check, test-coverage check, the commit, then `git rev-parse HEAD` on its last line. Name every path (never `git add -A`, never `git commit -a`); the pathspec commit takes exactly those paths' working-tree state and never reads the index, so a peer's staged work cannot ride in, and no shared-index check is needed. Flags: `--own <comma-joined full shas>` = the OWN-COMMIT list (omit while empty), `--own-since <sha>` (merges `<sha>..HEAD` into `--own`), `--own-range <file>:<a>-<b>[,..]` per file (`bash ~/.claude/skills/commit/hunk-ranges.sh <files>` prints a file's current hunks as ready `--own-range` arguments plus each hunk's first changed line: keep only hunks this session wrote and read each before keeping it), `--own-files <file>[,..]` (an orchestrator's declared claim, see **Committing a builder's files** below), repeated `-m` (subject plus body paragraphs, never last-one-wins), repeatable `--todo <id>` (appends that todo's archive-move paths: `.claude/todos/done/<id>-*.md`, plus `.claude/todos/<id>-*.md` when git still tracks it; see `refs/ai-todos-format.md`).

   A repo's first commit (`git init` just ran, `git rev-parse HEAD` fails): pass `--expect-sha none`; the branch guard reads the symbolic ref and overlap-check and foreign-hunk-check are skipped, so no hand-run `git add` + `git commit` is needed.

   It ADVISES, never decides: every judgement branch refuses by default and needs `--force <check>`, one of `head-guard`, `overlap` (also `overlap-check`), `foreign-hunk`, `coverage`, `coverage-tests`, comma-joined or repeated. The branch guard and the prefilter gate take no override. The branch guard exists because a pathspec commit protects the INDEX from a peer's staged files but says nothing about which BRANCH receives the commit; on a mismatch, or detached `HEAD`, STOP and surface both branch names. On a HEAD-guard mismatch (a commit landed here since the run started, a peer detected from git alone) pick before committing: `post_message` on the repo channel and proceed, narrow the pathspec to avoid files the new commit touched, or stop and ask.

   **Foreign hunks.** The script derives `--own` ranges from `git diff HEAD`, trusted only when `hooks/.session-markers/` shows this session alone (one live marker or zero). With 2+ live markers it refuses UNVERIFIED unless a real `--own-range` (or `--own-files`) is declared; a caller-declared range and a brand-new untracked file's derived range stay trusted regardless. `--force foreign-hunk` on an UNVERIFIED file is not a bare override: a file with 2+ auto-derived hunks and no declared claim is REFUSED even with it, and a one-hunk file proceeds only after printing that hunk under `hunk(s) taken on trust:`. Exit 1 `foreign-hunks-present <range>` = a separate hunk: drop that path or announce on the repo channel that you take the file whole, naming whose lines ride along. `foreign-hunks-inside-your-hunk <range>` = a peer's lines in the SAME `@@` hunk: `edge-cases.md` "Foreign hunk inside your own hunk" has the two safe orders. Never assume a dirty file in your pathspec is dirty only because of you. A path already deleted is excluded from the two checks that cannot diff it but kept in the commit.

   **Committing a builder's files (an orchestrator whose own subagents wrote them).** Pasting `hunk-ranges.sh` output back as `--own-range` unread proves nothing. Instead, read the diff (`git diff --stat`, then the hunks) of every risky file, then name the files whose every hunk is your builders' work in one declared claim: `--own-files <file>[,..]`. It is a claim, never a verification (no record says which session touched a file), so the script prints `[own-files] DECLARED, NOT VERIFIED: <files>`, and your commit report must say which of those files were diff-read and which were taken on a builder's word. A file where a peer may also have edited stays on per-hunk `--own-range`.

   **Staged-pathspec coverage.** A `git mv` (or `complete-todo.ps1` archiving into `done/`) stages TWO paths; naming only the destination commits the copy and leaves the source deletion staged and unreported. A staged path outside the pathspec that shares a directory with one inside it: STOP, widen the pathspec or state why it stays. One in an unrelated directory is a peer's legitimate staged work: warn and name it, never block. Already-landed half move: fold the omitted path in via `snippets/auto-commit.md` "Self-discovered: a file belongs in the commit you just made", never `git commit --amend`.

   **Overlap policy** (the script's `overlap-check.sh` exit 1 = a real hunk-level hit against a commit this run did NOT make, printed `<file>:<range> <sha> <subject>`; `--own` shas print as info only, never exit 1; exit 2 = could not run, fix and rerun; with a pathspec above roughly a dozen files give the call an explicit `timeout` up to 600000ms). **On exit 1, evaluate in this order** (the commit-style ruling-out check runs before anything else):
   1. **Cross-ticket sharing forbidden:** if `.claude/commit-style.md` forbids sharing a commit across tickets and the blamed commit belongs to a different ticket, no fold is possible: skip `AskUserQuestion`, take the genuinely-separate branch, print one line naming the commit, the blamed lines and the quoted rule.
   2. **Personal repo - never ask:** `python ~/.claude/hooks/_client_repo.py is-client <repo>` reports `personal` (not in `refs/client-repos.txt`, including a repo with no remote): take the genuinely-separate branch, print one line naming the commit and blamed lines, skip the rest. Standing dev instruction, 2026-09-05: "we never have to fold, we can always just commit". The script proceeds on its own with an info line on a personal repo; a client repo (or `_client_repo.py` failing to run) refuses and names `--force overlap`. `/commit fold <sha>` typed by the dev is unaffected.
   3. **Client repo, interactive - queue, ask once at end-of-queue:** append commit, file and blamed lines to the overlap queue, take the separate branch, continue. When no further commit is pending and the queue is non-empty (and branch 4 does not apply), ask ONE `AskUserQuestion` naming every queued commit and its lines, offering `/commit fold <sha>` per item or proceed-as-is for all, never one question per commit; record the answer as the session's fold-policy.
   4. **A recorded fold-policy covers every queued item - reuse, don't re-ask:** applies at the same end-of-queue moment when the session holds a fold-policy AND every queued item is covered (none blamed on the literal current HEAD, none naming a commit from the session's cumulative own-commit list that the policy did not already see). Apply it without asking and say in the commit report which commits it covered and that it is a session-scoped reuse. A blamed commit that IS the current HEAD, or that this session made, always gets a fresh ask.
   5. **Unattended (`/finish-todos` subs, `/autopilot`, any caller that cannot block):** never ask; take the separate branch and record commit, file and blamed lines in the run's summary for after-the-fact review. This is the only place that behavior is defined.

   **Rules around the call.** (a) Never pipe the script (`| tail`, `| head`, `| grep`) and never chain `git push` after it (`&&`): either can swallow its non-zero exit and ship a refused commit. Run it unpiped (or `set -o pipefail`) and confirm success from its exit code or the `[commit] committed` line. (b) No AI attribution trailer: it refuses any `Co-Authored-By` or "Generated with" line in `-m`, even when the harness's attribution reminder asks for one; leave it out of the first attempt. (c) PowerShell word-splits a `-m` value holding a literal `"`: escape every `"` as `\"`, and git unescapes it. (d) Untracked files: do not pre-`git add` them; the script stages a new file itself after its checks, and staging it first forfeits the exemption its untracked classification carries. (e) Never `git reset` or unstage entries you did not stage; the one exception is `/commit fold <sha>`'s own surfaced `reset --soft` on a dev-named sha. (f) Immediately after a successful commit run `git rev-parse HEAD` as its own call and append it to this run's OWN-COMMIT list and the session's cumulative list; report the `--short` form, never a sha read from the commit output (filters truncate it) or from memory. (g) After a multi-commit sweep, `git merge-base --is-ancestor <last-sha> <expected-branch>` confirms nothing landed off-branch. (h) Mass deletion or move of tracked files: pass the containing tree (`-- <tree-path>`), never a bare repo-wide pathspec. Sanity-check `git status` after and split off any unrelated edits.

   **Client-repo commit window:** `hooks/commit-window-guard.py` denies every commit and push in a client repo from 23:00 to 10:59 local unless the dev approved it this session. Follow its message; never route around it or shift a timestamp.

   **Shared-checkout hook hazard:** if the repo has a pre-commit hook (`git config core.hooksPath`) and is a shared `.git` checkout (`git rev-parse --git-common-dir` differs from `--git-dir`, or `.git/index.lock` exists), commit by hand per `by-hand.md` with `--no-verify` added (`commit-pathspec.sh` takes no such flag) and run the project's formatter/linter by hand first (a hook that stages, stashes or hides files is a working-tree risk pathspec commits do not cover). Full reasoning and recovery: `edge-cases.md`.

   **Script unavailable, or you need the reasoning behind a check:** `by-hand.md` has the whole chain done manually (preconditions, `git commit -m "<message>" -- <files>`, per-check meaning).
8b. **Post-commit index refresh, only if the repo runs `lint-staged` on pre-commit** (check `git config core.hooksPath` and read the `pre-commit` file for a `lint-staged` call). That hook rewrites the committed files in place, leaving their index entries stat-dirty though `git diff HEAD` is empty. Fix: `git add` the exact paths just committed and print which. Never `git reset` here (a shared checkout may have another session's work staged) and never `git update-index --refresh` (it only reports).
9. **Save step.** After the commit lands, run the save step in `~/.claude/refs/save-step.md` (read it once per session) over what happened since this chat's last save step. It is skipped silently when nothing new was learned, it never blocks or delays the commit, and a commit that carries only the save step's own todo files does not run it again.

If nothing to commit, say so and stop.

## `/commit v` / `/commit bump`

Same as `/commit` but also bumps the patch version before committing (e.g. 1.0.0 -> 1.0.1).

1. Run `python C:/Users/tecno/.claude/skills/release/release.py bump <repo>`. It prints `{"version","build","label","files"}` and edits the version files itself (`edge-cases.md` has the Cargo scope rules).
2. Include every path in the printed `files` in step 8's commit pathspec.

Commit message follows the normal style - no mention of the bump. `bump` exits 2 with an `error`. When it starts "no version source", report it and commit normally without a bump. Any other error (a version file already dirty, a non-version line changed) means the bump was refused and its files restored: report it and stop, since committing first and then running `/commit onlyv` is usually the fix.

## Push pipeline

Moved to `skills/commit/push.md`; read it for any push (`/commit push`, a plain push request, `/release`). It holds the ordered pipeline (the ONLY place the whole sequence is enumerated) and each push procedure under its own heading, plus the client-repo commit-window rule. Adding, removing or reordering a push step means editing that list in the same commit. A plain push never bumps a version: that is `/release`.

## `/commit push`

Same as `/commit` but also runs `git push` after committing, following `push.md` in order (never push when the commit failed; zero ahead means "nothing to commit, nothing to push").

## `/commit onlyv` / `/commit onlybump`

Only bumps the patch version. No other changes staged. Commit message is always `CHORE: bump to v1.0.1` (the actual new version). Procedure: same as `/commit v`; when `bump` exits 2 (no version source), report its error and stop.

## `/commit fold <sha>`

Folds fixes into an existing UNPUSHED commit `<sha>` the dev names, preserving every other commit's message, author and timestamp. Read `skills/commit/fold.md` first and follow it in full: its preconditions (the pushed check must query the live remote, never local refs) run before anything is written. If `<sha>` is HEAD and nothing landed on top, `snippets/auto-commit.md` Case A is simpler; use that instead.

## Prefixes

- `FEAT:` - new feature
- `FIX:` - bug fix
- `REFACTOR:` - code restructure, no behavior change
- `CHORE:` - maintenance, config, tooling
- `DOCS:` - readme, comments, documentation
- `TEST:` - adding or updating tests
- `STYLE:` - formatting only, no logic change
- `DATA:` - hardcoded data, content, or copy changes

## Rules

- Project `.claude/commit-style.md` overrides these rules when present.
- One purpose per commit. Many files is fine if it's one logical change.
- Prefer more commits over fewer big ones. Split unrelated changes.
- The title alone says what was done; a body only when something needs explaining.
- Never add `Co-authored-by: Claude` or any AI attribution.
- Never use `cd` before git commands. Use `git -C /absolute/path <command>`.
- **Target repo other than cwd:** if the dev or a prior instruction names a repo path other than the current project, use `git -C <path>` for every git command this run issues, not just some, and state that repo path in the first line of output.
- Name every path in the pathspec (step 8): never `git add -A` or `git commit -a`; mass deletion/move is rule (h).

## Edge cases and grouping

Rare paths, read on demand: `skills/commit/edge-cases.md` covers merge-commit resolution, splitting one file's changes across commits (`python skills/commit/split-hunks.py stage|commit`: `stage` for solo partial staging, `commit` for a shared-index-safe partial commit), backdating, branch protection and submodules.

**Shared-component swaps:** when a file's only change is swapping a local implementation for a shared / design-system component, it belongs with the commit that adds or changes that shared component, not the feature commit that triggered the swap. If the file also carries feature-specific edits, split it via partial staging (`edge-cases.md`): swap hunks with the component commit, the rest with the feature.
