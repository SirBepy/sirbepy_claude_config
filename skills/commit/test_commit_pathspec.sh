#!/usr/bin/env bash
# Fixture suite for commit-pathspec.sh (todo 964). Invoke directly:
#   bash skills/commit/test_commit_pathspec.sh
# Discovered by ci/run_all.py's skills/commit/test_*.sh glob.
set -uo pipefail

script_dir=$(cd "$(dirname "$0")" && pwd)
cp="$script_dir/commit-pathspec.sh"

fail=0
tmp_dirs=()
cleanup() { for d in "${tmp_dirs[@]}"; do rm -rf "$d"; done; }
trap cleanup EXIT

# --todo resolves ids through hooks/_todo_ids.py, which reads the device label. Every case below
# points it at a throwaway label file so none of them touches the real ~/.claude/device-label.
label_dir=$(mktemp -d) || { echo "FAIL: mktemp -d"; exit 1; }
tmp_dirs+=("$label_dir")
printf 'pc\n' > "$label_dir/device-label"
export CLAUDE_DEVICE_LABEL_FILE="$label_dir/device-label"

new_repo() {
  local d
  d=$(mktemp -d) || { echo "FAIL: mktemp -d"; exit 1; }
  git -C "$d" init -q
  git -C "$d" config user.email "test@example.com"
  git -C "$d" config user.name "test"
  # Deterministic hunks: autocrlf would turn every line into a line-ending change, widening
  # every hunk to the whole file and breaking the exact-range assertions below.
  git -C "$d" config core.autocrlf false
  printf 'seed\n' > "$d/README.md"
  git -C "$d" add README.md
  git -C "$d" commit -q -m seed
  printf '%s' "$d"
}

check() {
  local desc=$1 want_exit=$2 want_pattern=$3 unwant_pattern=$4 out=$5 got_exit=$6
  if [ "$got_exit" != "$want_exit" ]; then
    echo "FAIL: $desc - exit $got_exit, want $want_exit (out: $out)"
    fail=1
    return
  fi
  if [ -n "$want_pattern" ] && ! printf '%s' "$out" | grep -qE "$want_pattern"; then
    echo "FAIL: $desc - output missing /$want_pattern/: $out"
    fail=1
    return
  fi
  if [ -n "$unwant_pattern" ] && printf '%s' "$out" | grep -qE "$unwant_pattern"; then
    echo "FAIL: $desc - output unexpectedly matched /$unwant_pattern/: $out"
    fail=1
    return
  fi
  echo "PASS: $desc"
}

# --- deterministic session-marker liveness for every test below (todo 924 REOPENED) ---
# commit-pathspec.sh's own default marker dir is the REAL hooks/.session-markers/ next to this
# checkout, which routinely holds more than one live entry (this machine runs several concurrent
# Claude Code sessions against ~/.claude). Every existing auto-derive assertion below assumes a
# SOLO session, so this suite must never read that real, shared, moving-target directory - it
# stubs COMMIT_PATHSPEC_SESSION_MARKER_DIR (the injection point added for this todo) to a private
# one-marker scratch dir by default, and overrides it per-call only for the tests further down
# that specifically exercise the 2+-marker path.
make_marker_dir() {
  local n="$1" d i
  d=$(mktemp -d) || { echo "FAIL: mktemp -d (marker dir)"; exit 1; }
  i=1
  while [ "$i" -le "$n" ]; do
    # UUID-shaped on purpose: the count filter in commit-pathspec.sh only recognises a bare
    # session-id marker, so a fake named session-$i would be skipped and every multi-session
    # assertion here would pass for the wrong reason.
    printf 'x' > "$d/$(printf '%08d' "$i")-0000-4000-8000-000000000000"
    i=$((i + 1))
  done
  # A non-marker file the filter must IGNORE, in every marker dir this suite builds: proves the
  # count is not just globbing the directory (todo 426 put precompact backups in here).
  printf 'x' > "$d/precompact-00000000-0000-4000-8000-000000000000.json"
  printf '%s' "$d"
}
solo_marker_dir=$(make_marker_dir 1)
tmp_dirs+=("$solo_marker_dir")
export COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir"

# --- clean commit end-to-end, with a REAL multi-hunk diff and NO --own-range given: proves
# the auto-derive path (todo 924/933) against two separate hunks in one file, not a synthetic
# single-line change ---
r1=$(new_repo); tmp_dirs+=("$r1")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r1/multi.txt"
git -C "$r1" add multi.txt
git -C "$r1" commit -q -m "seed multi.txt"
branch=$(git -C "$r1" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r1" rev-parse HEAD)
sed -i '3s/.*/line 03 CHANGED/' "$r1/multi.txt"
sed -i '20s/.*/line 20 CHANGED/' "$r1/multi.txt"
out=$("$cp" -C "$r1" --expect-branch "$branch" --expect-sha "$sha" -m "edit two hunks" -- multi.txt 2>&1); rc=$?
# Ranges are whole-hunk spans (default 3-line diff context on each side of the changed line,
# same convention foreign-hunk-check.sh's own doc comment describes), not single-line: line 3's
# edit widens to 1-6, line 20's to 17-23.
check "clean multi-hunk commit: auto-derived own-range covers both hunks" \
  0 'auto-derived own-range 1-6,17-23' 'REFUSED' "$out" "$rc"
new_head=$(git -C "$r1" rev-parse HEAD)
last_line=$(printf '%s' "$out" | tail -n1)
if [ "$last_line" != "$new_head" ]; then
  echo "FAIL: clean commit - last printed line ($last_line) is not the new HEAD ($new_head)"
  fail=1
else
  echo "PASS: clean commit - last line is the full new HEAD sha"
fi
if [ "$new_head" = "$sha" ]; then
  echo "FAIL: clean commit - HEAD did not move"
  fail=1
else
  echo "PASS: clean commit - HEAD advanced"
fi

# --- pathspec including a deleted path: no manual filtering needed, deletion classified and
# excluded from the diff-based checks while a live file in the same pathspec still gets them ---
r2=$(new_repo); tmp_dirs+=("$r2")
printf 'keep me\nline2\n' > "$r2/keep.txt"
printf 'gone soon\n' > "$r2/gone.txt"
git -C "$r2" add keep.txt gone.txt
git -C "$r2" commit -q -m "seed keep+gone"
branch=$(git -C "$r2" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r2" rev-parse HEAD)
git -C "$r2" rm -q gone.txt
sed -i '2s/.*/line2 EDITED/' "$r2/keep.txt"
out=$("$cp" -C "$r2" --expect-branch "$branch" --expect-sha "$sha" -m "delete gone.txt, edit keep.txt" -- gone.txt keep.txt 2>&1); rc=$?
check "pathspec with a staged-deleted path commits cleanly, no manual filtering" \
  0 'gone\.txt: deleted-staged \(excluded' 'REFUSED|ERROR' "$out" "$rc"
if git -C "$r2" ls-files --error-unmatch -- gone.txt >/dev/null 2>&1; then
  echo "FAIL: gone.txt is still tracked after the commit"
  fail=1
else
  echo "PASS: gone.txt's deletion actually landed"
fi

# --- foreign hunk present must be SURFACED, never swallowed: two separate hunks, only one
# declared via --own-range, the other must block; then --force foreign-hunk lets it through ---
r3=$(new_repo); tmp_dirs+=("$r3")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r3/shared.txt"
git -C "$r3" add shared.txt
git -C "$r3" commit -q -m "seed shared.txt"
branch=$(git -C "$r3" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r3" rev-parse HEAD)
# Line 2: mine. Line 20: an edit I did NOT declare, standing in for a peer's working-tree line
# in a shared checkout - foreign-hunk-check has no other way to know it isn't mine.
sed -i '2s/.*/line 02 MINE/' "$r3/shared.txt"
sed -i '20s/.*/line 20 NOT-MINE/' "$r3/shared.txt"
out=$("$cp" -C "$r3" --expect-branch "$branch" --expect-sha "$sha" --own-range shared.txt:2-2 \
  -m "should be refused" -- shared.txt 2>&1); rc=$?
check "an undeclared second hunk is surfaced, not silently swallowed" \
  1 'foreign-hunk-check.*REFUSED' '' "$out" "$rc"
if [ "$(git -C "$r3" rev-parse HEAD)" != "$sha" ]; then
  echo "FAIL: a refused foreign-hunk-check must not have committed anything"
  fail=1
else
  echo "PASS: refused foreign-hunk-check left HEAD untouched"
fi
out=$("$cp" -C "$r3" --expect-branch "$branch" --expect-sha "$sha" --own-range shared.txt:2-2 \
  --force foreign-hunk -m "forced through" -- shared.txt 2>&1); rc=$?
check "--force foreign-hunk proceeds past the same surfaced hit" \
  0 'OVERRIDDEN \(--force foreign-hunk\)' 'REFUSED' "$out" "$rc"

# --- branch guard: never overridable ---
r4=$(new_repo); tmp_dirs+=("$r4")
git -C "$r4" checkout -q -b feature-x
printf 'x\n' >> "$r4/README.md"
out=$("$cp" -C "$r4" --expect-branch "master" --expect-sha "$(git -C "$r4" rev-parse HEAD)" \
  -m "wrong branch" -- README.md 2>&1); rc=$?
check "branch guard refuses on a mismatched branch" \
  1 'branch-guard.*REFUSED.*expected master, HEAD is on feature-x' '' "$out" "$rc"
out=$("$cp" -C "$r4" --force branch-guard --expect-branch "master" \
  --expect-sha "$(git -C "$r4" rev-parse HEAD)" -m "x" -- README.md 2>&1); rc=$?
check "branch-guard is never a valid --force target" 2 'never accepted' '' "$out" "$rc"

# --- HEAD guard: a peer commit landing here is a judgement call, refused then --force ---
r5=$(new_repo); tmp_dirs+=("$r5")
stale_sha=$(git -C "$r5" rev-parse HEAD)
branch=$(git -C "$r5" rev-parse --abbrev-ref HEAD)
printf 'peer commit\n' >> "$r5/README.md"
git -C "$r5" commit -q -am "simulated peer commit"
printf 'new file\n' > "$r5/new.txt"
git -C "$r5" add new.txt
out=$("$cp" -C "$r5" --expect-branch "$branch" --expect-sha "$stale_sha" -m "stale head" -- new.txt 2>&1); rc=$?
check "HEAD guard refuses and prints both shas on a moved HEAD" \
  1 "head-guard.*REFUSED: expected $stale_sha, HEAD is now" '' "$out" "$rc"
out=$("$cp" -C "$r5" --expect-branch "$branch" --expect-sha "$stale_sha" --force head-guard \
  -m "proceeding anyway" -- new.txt 2>&1); rc=$?
check "--force head-guard proceeds past a moved HEAD" \
  0 'OVERRIDDEN \(--force head-guard\)' 'REFUSED' "$out" "$rc"

# --- coverage check: a half-committed rename (dest named, source left out in the same dir) ---
r6=$(new_repo); tmp_dirs+=("$r6")
mkdir -p "$r6/src"
printf 'moved content\n' > "$r6/src/old.txt"
git -C "$r6" add src/old.txt
git -C "$r6" commit -q -m "seed src/old.txt"
branch=$(git -C "$r6" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r6" rev-parse HEAD)
git -C "$r6" mv src/old.txt src/new.txt
out=$("$cp" -C "$r6" --expect-branch "$branch" --expect-sha "$sha" -m "only the destination" -- src/new.txt 2>&1); rc=$?
check "coverage check refuses a half-named same-directory move" \
  1 'coverage-check.*REFUSED.*src/old\.txt' '' "$out" "$rc"
out=$("$cp" -C "$r6" --expect-branch "$branch" --expect-sha "$sha" --force coverage \
  -m "deliberately partial" -- src/new.txt 2>&1); rc=$?
check "--force coverage proceeds past the same half-named move" \
  0 'OVERRIDDEN \(--force coverage\)' 'REFUSED' "$out" "$rc"

# --- prefilter gate: a flagged secret blocks and is never overridable via any --force ---
r7=$(new_repo); tmp_dirs+=("$r7")
branch=$(git -C "$r7" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r7" rev-parse HEAD)
fake_tok="ghp_""abcdefghij1234567890abcdef"
printf 'const tok = "%s";\n' "$fake_tok" > "$r7/config.js"
out=$("$cp" -C "$r7" --expect-branch "$branch" --expect-sha "$sha" -m "should never land" -- config.js 2>&1); rc=$?
check "prefilter gate blocks a planted secret, never overridable" \
  1 'prefilter-gate.*FLAGGED.*never overridable' '' "$out" "$rc"
if [ "$(git -C "$r7" rev-parse HEAD)" != "$sha" ]; then
  echo "FAIL: a secret-flagged commit must not have landed"
  fail=1
else
  echo "PASS: secret-flagged commit did not land"
fi

# --- a brand-new untracked file is staged and committed without a separate `git add` step ---
r8=$(new_repo); tmp_dirs+=("$r8")
branch=$(git -C "$r8" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r8" rev-parse HEAD)
printf 'brand new\n' > "$r8/brand-new.txt"
out=$("$cp" -C "$r8" --expect-branch "$branch" --expect-sha "$sha" -m "add brand-new.txt" -- brand-new.txt 2>&1); rc=$?
check "an untracked file is auto-staged and committed" 0 'untracked' 'REFUSED|ERROR' "$out" "$rc"
if ! git -C "$r8" ls-files --error-unmatch -- brand-new.txt >/dev/null 2>&1; then
  echo "FAIL: brand-new.txt was not actually committed"
  fail=1
else
  echo "PASS: brand-new.txt landed in the commit"
fi

# --- session-marker liveness gate (todo 924 REOPENED): 2+ live markers make an auto-derived
# own-range UNVERIFIED, never "clean" - same two-separate-hunks shape as the very first test
# above (own hunk at line 3, a peer-standin hunk at line 20), the exact repro the todo recorded ---
r9=$(new_repo); tmp_dirs+=("$r9")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r9/multi.txt"
git -C "$r9" add multi.txt
git -C "$r9" commit -q -m "seed multi.txt"
branch=$(git -C "$r9" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r9" rev-parse HEAD)
sed -i '3s/.*/line 03 CHANGED/' "$r9/multi.txt"
sed -i '20s/.*/line 20 CHANGED/' "$r9/multi.txt"
multi_marker_dir=$(make_marker_dir 2)
tmp_dirs+=("$multi_marker_dir")
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r9" --expect-branch "$branch" --expect-sha "$sha" -m "should be unverified" -- multi.txt 2>&1); rc=$?
check "2+ live markers: auto-derived range is UNVERIFIED, never printed clean" \
  1 'foreign-hunk-check.*UNVERIFIED' 'foreign-hunk-check.*clean' "$out" "$rc"
if [ "$(git -C "$r9" rev-parse HEAD)" != "$sha" ]; then
  echo "FAIL: an UNVERIFIED foreign-hunk-check must not have committed anything"
  fail=1
else
  echo "PASS: UNVERIFIED foreign-hunk-check left HEAD untouched"
fi
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r9" --expect-branch "$branch" --expect-sha "$sha" --force foreign-hunk -m "forced through despite peers" -- multi.txt 2>&1); rc=$?
# multi.txt here has TWO auto-derived hunks (line 3, line 20) and no --own-range - a bare
# --force foreign-hunk must no longer take that whole file sight-unseen (the exact 2026-10-07
# incident shape); it refuses and names the file instead of silently overriding.
check "--force foreign-hunk on a 2-hunk file with no --own-range now REFUSES, never silently overridden (todo 1124)" \
  1 'REFUSED despite --force foreign-hunk.*2 live session markers.*multi\.txt' 'OVERRIDDEN' "$out" "$rc"
if [ "$(git -C "$r9" rev-parse HEAD)" != "$sha" ]; then
  echo "FAIL: todo 1124 - a refused --force foreign-hunk must not have committed anything"
  fail=1
else
  echo "PASS: todo 1124 - refused --force foreign-hunk (2+ hunks, no --own-range) left HEAD untouched"
fi

# --- the SAME 2-hunk file, but with --own-range declared for both hunks - a stated claim is
# exactly what the refusal above asks for, so --force foreign-hunk now proceeds ---
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r9" --expect-branch "$branch" --expect-sha "$sha" \
  --own-range multi.txt:1-6,17-23 --force foreign-hunk -m "forced through with a declared range" -- multi.txt 2>&1); rc=$?
check "a declared --own-range for every hunk lets --force foreign-hunk proceed (todo 1124)" \
  0 '\[commit\] committed' 'REFUSED' "$out" "$rc"

# --- a SINGLE-hunk file under the same 2-marker UNVERIFIED gate has nothing left to
# disambiguate (one hunk is the whole candidate) - --force foreign-hunk proceeds, but prints the
# hunk header and its first changed line first, the exact visibility the incident had none of ---
r9b=$(new_repo); tmp_dirs+=("$r9b")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r9b/single.txt"
git -C "$r9b" add single.txt
git -C "$r9b" commit -q -m "seed single.txt"
branch_9b=$(git -C "$r9b" rev-parse --abbrev-ref HEAD)
sha_9b=$(git -C "$r9b" rev-parse HEAD)
sed -i '3s/.*/line 03 CHANGED/' "$r9b/single.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r9b" --expect-branch "$branch_9b" --expect-sha "$sha_9b" \
  --force foreign-hunk -m "single hunk, forced through with the hunk printed" -- single.txt 2>&1); rc=$?
check "a single-hunk file under --force foreign-hunk proceeds, announcing hunks taken on trust (todo 1124)" \
  0 'hunk\(s\) taken on trust' 'REFUSED' "$out" "$rc"
check "the printed block names the file's hunk header (todo 1124)" \
  0 'single\.txt: @@ -1,6 \+1,6 @@' '' "$out" "$rc"
check "the printed hunk block also names the first changed line (todo 1124)" \
  0 'line 03' '' "$out" "$rc"
if [ "$(git -C "$r9b" rev-parse HEAD)" = "$sha_9b" ]; then
  echo "FAIL: todo 1124 - the single-hunk forced commit did not land"
  fail=1
else
  echo "PASS: todo 1124 - the single-hunk forced commit landed with its hunk printed first"
fi

# --- the same auto-derive path, alone in the tree (1 live marker): still commits normally, no
# extra ceremony added for the common single-session case ---
r10=$(new_repo); tmp_dirs+=("$r10")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r10/multi.txt"
git -C "$r10" add multi.txt
git -C "$r10" commit -q -m "seed multi.txt"
branch=$(git -C "$r10" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r10" rev-parse HEAD)
sed -i '3s/.*/line 03 CHANGED/' "$r10/multi.txt"
sed -i '20s/.*/line 20 CHANGED/' "$r10/multi.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r10" --expect-branch "$branch" --expect-sha "$sha" -m "solo auto-derive still commits" -- multi.txt 2>&1); rc=$?
check "exactly 1 live marker: auto-derived range is trusted, commits normally" \
  0 'auto-derived own-range 1-6,17-23 \(every current hunk assumed own' 'UNVERIFIED|REFUSED' "$out" "$rc"
if [ "$(git -C "$r10" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: solo-session commit did not land"
  fail=1
else
  echo "PASS: solo-session commit landed"
fi

# --- a caller-declared --own-range is trusted unconditionally, even with 2+ live markers ---
r11=$(new_repo); tmp_dirs+=("$r11")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r11/multi.txt"
git -C "$r11" add multi.txt
git -C "$r11" commit -q -m "seed multi.txt"
branch=$(git -C "$r11" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r11" rev-parse HEAD)
sed -i '3s/.*/line 03 CHANGED/' "$r11/multi.txt"
sed -i '20s/.*/line 20 CHANGED/' "$r11/multi.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r11" --expect-branch "$branch" --expect-sha "$sha" --own-range multi.txt:1-6,17-23 -m "declared range trusted regardless of peers" -- multi.txt 2>&1); rc=$?
check "a caller-declared --own-range is trusted under 2+ live markers, no force needed" \
  0 'caller-declared own-range 1-6,17-23' 'UNVERIFIED|REFUSED' "$out" "$rc"

# --- an untracked (brand-new) file's auto-derived range stays trusted under 2+ live markers: it
# has no HEAD baseline, so there is no pre-existing structure for a peer's lines to hide inside ---
r12=$(new_repo); tmp_dirs+=("$r12")
branch=$(git -C "$r12" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r12" rev-parse HEAD)
printf 'brand new\nsecond line\n' > "$r12/brand-new.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r12" --expect-branch "$branch" --expect-sha "$sha" -m "untracked exempt from the multi-session gate" -- brand-new.txt 2>&1); rc=$?
check "an untracked file's auto-derived range is exempt from the 2+-marker gate" \
  0 'auto-derived own-range 1-2 \(every current hunk assumed own' 'UNVERIFIED|REFUSED' "$out" "$rc"

# --- archive shape (todo 978): a pathspec carrying a DELETED source path AND an ADDED
# destination path together, in different directories (mirrors .claude/todos/<id>-*.md moving to
# .claude/todos/done/<id>-*.md) - the exact shape the coverage-check's same-directory heuristic
# cannot see (source and destination sit in different directories, so a caller who forgot the
# source half would fall into the non-blocking coverage_other warning, not coverage_move) and the
# shape a raw filesystem move (no `git rm`) leaves as a tracked-but-missing, never-staged file
# (deleted-unstaged) rather than the deleted-staged case r2 above already covers ---
r13=$(new_repo); tmp_dirs+=("$r13")
mkdir -p "$r13/todos" "$r13/todos/done"
printf 'the archived todo\n' > "$r13/todos/978-example.md"
git -C "$r13" add todos/978-example.md
git -C "$r13" commit -q -m "seed todos/978-example.md"
branch=$(git -C "$r13" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r13" rev-parse HEAD)
# A raw move, not `git mv` - matches complete-todo.ps1's Move-Item, which never touches the
# index. The source stays tracked (still in the index) but is gone from disk: deleted-unstaged.
mv "$r13/todos/978-example.md" "$r13/todos/done/978-example.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r13" --expect-branch "$branch" --expect-sha "$sha" \
  -m "archive todo 978" -- todos/978-example.md todos/done/978-example.md 2>&1); rc=$?
check "archive shape: deleted source + added destination together commits cleanly" \
  0 'todos/978-example\.md: deleted-unstaged' 'REFUSED|ERROR' "$out" "$rc"
if [ -n "$(git -C "$r13" status --porcelain)" ]; then
  echo "FAIL: archive shape - working tree not clean after the commit: $(git -C "$r13" status --porcelain)"
  fail=1
else
  echo "PASS: archive shape - working tree clean after the commit"
fi
if git -C "$r13" ls-files --error-unmatch -- todos/978-example.md >/dev/null 2>&1; then
  echo "FAIL: archive shape - the source deletion did not land (still tracked)"
  fail=1
else
  echo "PASS: archive shape - the source deletion landed"
fi
if ! git -C "$r13" ls-files --error-unmatch -- todos/done/978-example.md >/dev/null 2>&1; then
  echo "FAIL: archive shape - the destination add did not land"
  fail=1
else
  echo "PASS: archive shape - the destination add landed"
fi

# --- archive shape, forgotten source half (todo 983): naming only the destination must now be
# CAUGHT by the coverage check, not silently commit while the source rides along as an invisible
# unstaged delete. This replaces the old assertion that it "still commits" (that was the exact
# defect todo 983 fixes) - the coverage check now widens to unstaged deletions and matches by
# basename across directories, so it sees the source half and refuses before ever committing ---
r14=$(new_repo); tmp_dirs+=("$r14")
mkdir -p "$r14/todos" "$r14/todos/done"
printf 'the archived todo\n' > "$r14/todos/978-example.md"
git -C "$r14" add todos/978-example.md
git -C "$r14" commit -q -m "seed todos/978-example.md"
branch=$(git -C "$r14" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r14" rev-parse HEAD)
mv "$r14/todos/978-example.md" "$r14/todos/done/978-example.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r14" --expect-branch "$branch" --expect-sha "$sha" \
  -m "destination only, forgot the source" -- todos/done/978-example.md 2>&1); rc=$?
check "archive shape: destination-only pathspec is caught by the coverage check, names the source" \
  1 'coverage-check.*REFUSED.*todos/978-example\.md' '' "$out" "$rc"
if [ "$(git -C "$r14" rev-parse HEAD)" != "$sha" ]; then
  echo "FAIL: a refused coverage-check must not have committed anything"
  fail=1
else
  echo "PASS: refused coverage-check left HEAD untouched"
fi
if git -C "$r14" ls-files --error-unmatch -- todos/978-example.md >/dev/null 2>&1; then
  echo "PASS: forgotten-source case - source deletion left uncommitted and visible in git status, not silently dropped"
else
  echo "FAIL: forgotten-source case - source path vanished from the index entirely (should still be tracked, just deleted on disk)"
  fail=1
fi
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r14" --expect-branch "$branch" --expect-sha "$sha" \
  --force coverage -m "destination only, forced through" -- todos/done/978-example.md 2>&1); rc=$?
check "--force coverage proceeds past the same forgotten-source hit" \
  0 'OVERRIDDEN \(--force coverage\).*todos/978-example\.md' 'REFUSED' "$out" "$rc"
if [ -z "$(git -C "$r14" status --porcelain -- todos/978-example.md)" ]; then
  echo "FAIL: forgotten-source case - git status shows nothing for the un-pathspec'd deletion after forcing through (it should show as a pending unstaged delete)"
  fail=1
else
  echo "PASS: forgotten-source case - git status still shows the pending unstaged delete after forcing through, confirming --force coverage does not silently fix it for the caller either"
fi

# --- unrelated STAGED deletion (todo 983 regression guard): another session's own staged delete,
# unrelated directory AND unrelated basename to anything in THIS pathspec, must stay a
# non-blocking warning - refusing here would brick /commit for every concurrent session sharing
# this checkout, which is the exact regression the coverage check must never introduce ---
r17=$(new_repo); tmp_dirs+=("$r17")
mkdir -p "$r17/peer-dir"
printf 'peer content\n' > "$r17/peer-dir/unrelated-peer-file.txt"
printf 'my content\n' > "$r17/mine.txt"
git -C "$r17" add peer-dir/unrelated-peer-file.txt mine.txt
git -C "$r17" commit -q -m "seed peer file + mine.txt"
branch=$(git -C "$r17" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r17" rev-parse HEAD)
git -C "$r17" rm -q peer-dir/unrelated-peer-file.txt
printf 'my content EDITED\n' > "$r17/mine.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r17" --expect-branch "$branch" --expect-sha "$sha" \
  -m "edit mine.txt, unrelated staged delete alongside it" -- mine.txt 2>&1); rc=$?
check "an unrelated STAGED deletion (different dir, different basename) only warns, never refuses" \
  0 'coverage-check.*warning, non-blocking.*peer-dir/unrelated-peer-file\.txt' 'coverage-check.*REFUSED' "$out" "$rc"
if [ "$(git -C "$r17" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: the unrelated-staged-deletion case did not commit mine.txt"
  fail=1
else
  echo "PASS: the unrelated-staged-deletion case committed mine.txt despite the peer's staged delete"
fi

# --- unrelated UNSTAGED deletion (todo 983 regression guard): another session's raw filesystem
# delete of a tracked file it never staged - unrelated directory AND unrelated basename - must
# also stay a non-blocking warning. This is the exact new READ path this todo adds (unstaged
# `git diff --name-status`), so it is the case most likely for a careless fix to turn into a
# refusal by accident ---
r18=$(new_repo); tmp_dirs+=("$r18")
mkdir -p "$r18/other-peer-dir"
printf 'peer content\n' > "$r18/other-peer-dir/leftover.txt"
printf 'my content\n' > "$r18/mine.txt"
git -C "$r18" add other-peer-dir/leftover.txt mine.txt
git -C "$r18" commit -q -m "seed peer leftover + mine.txt"
branch=$(git -C "$r18" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r18" rev-parse HEAD)
rm "$r18/other-peer-dir/leftover.txt"
printf 'my content EDITED\n' > "$r18/mine.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r18" --expect-branch "$branch" --expect-sha "$sha" \
  -m "edit mine.txt, unrelated unstaged delete alongside it" -- mine.txt 2>&1); rc=$?
check "an unrelated UNSTAGED deletion (different dir, different basename) only warns, never refuses" \
  0 'coverage-check.*warning, non-blocking.*other-peer-dir/leftover\.txt' 'coverage-check.*REFUSED' "$out" "$rc"
if [ "$(git -C "$r18" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: the unrelated-unstaged-deletion case did not commit mine.txt"
  fail=1
else
  echo "PASS: the unrelated-unstaged-deletion case committed mine.txt despite the peer's unstaged delete"
fi
if ! git -C "$r18" ls-files --error-unmatch -- other-peer-dir/leftover.txt >/dev/null 2>&1; then
  echo "FAIL: the peer's unrelated unstaged delete must not have been touched by this commit at all"
  fail=1
else
  echo "PASS: the peer's unrelated unstaged delete is untouched (still tracked, just missing on disk, exactly as the peer left it)"
fi

# --- --own-since fixture: seed, then two "own" commits touching the same file, mirroring a
# session that committed twice before reaching for commit-pathspec.sh a third time. A fresh
# instance is built per scenario below rather than reusing one repo across several committing
# calls, so an earlier scenario's real commit never drifts the next scenario's --expect-sha.
make_own_since_fixture() {
  local d
  d=$(new_repo)
  printf 'seed\n' > "$d/own-since.txt"
  git -C "$d" add own-since.txt
  git -C "$d" commit -q -m "seed own-since.txt"
  printf '%s' "$d"
}

# --- --own-since: resolves <sha>..HEAD into the same sha list --own accepts, removing the
# retyped `git log --format=%H <session-start>..HEAD` substitution (todo 978) ---
r15=$(make_own_since_fixture); tmp_dirs+=("$r15")
since_sha=$(git -C "$r15" rev-parse HEAD)
branch=$(git -C "$r15" rev-parse --abbrev-ref HEAD)
printf 'seed\ncommit one\n' > "$r15/own-since.txt"
git -C "$r15" commit -q -am "own commit one"
commit_one=$(git -C "$r15" rev-parse HEAD)
printf 'seed\ncommit one\ncommit two\n' > "$r15/own-since.txt"
git -C "$r15" commit -q -am "own commit two"
sha=$(git -C "$r15" rev-parse HEAD)
commit_two=$(git -C "$r15" rev-parse HEAD)
printf 'seed\ncommit one\ncommit two\nworking tree edit\n' > "$r15/own-since.txt"
# `git log --format=%H a..b` lists newest first, so commit two (== HEAD) precedes commit one.
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r15" --expect-branch "$branch" --expect-sha "$sha" \
  --own-since "$since_sha" -m "own-since resolves the sha list" -- own-since.txt 2>&1); rc=$?
check "--own-since resolves <sha>..HEAD to the 2 commits actually made since it" \
  0 "own-since. resolved $since_sha..HEAD to 2 commit\(s\): $commit_two,$commit_one" 'REFUSED' "$out" "$rc"

# --- --own-since: an invalid ref is a usage error (exit 2), not a silent no-op - a fresh fixture
# so an earlier scenario's real commit can never be mistaken for one this call made ---
r15b=$(make_own_since_fixture); tmp_dirs+=("$r15b")
since_sha_b=$(git -C "$r15b" rev-parse HEAD)
branch_b=$(git -C "$r15b" rev-parse --abbrev-ref HEAD)
printf 'seed\ncommit one\n' > "$r15b/own-since.txt"
git -C "$r15b" commit -q -am "own commit one"
printf 'seed\ncommit one\ncommit two\n' > "$r15b/own-since.txt"
git -C "$r15b" commit -q -am "own commit two"
sha_b=$(git -C "$r15b" rev-parse HEAD)
printf 'seed\ncommit one\ncommit two\nworking tree edit\n' > "$r15b/own-since.txt"
out=$("$cp" -C "$r15b" --expect-branch "$branch_b" --expect-sha "$sha_b" \
  --own-since "not-a-real-sha" -m "should not run" -- own-since.txt 2>&1); rc=$?
check "--own-since with an unresolvable ref exits 2, not silently ignored" \
  2 'does not resolve to a commit' '' "$out" "$rc"
if [ "$(git -C "$r15b" rev-parse HEAD)" != "$sha_b" ]; then
  echo "FAIL: an ERROR exit from bad --own-since must not have committed anything"
  fail=1
else
  echo "PASS: bad --own-since left HEAD untouched"
fi

# --- --own-since: the foreign-hunk own-range for a file changed across the SINCE commits plus
# the current working tree is derived from that wider baseline and TRUSTED regardless of live
# session-marker count (todo 978) - stronger evidence than the HEAD-only auto-derive, which the
# same 2+-marker dir makes UNVERIFIED (proven above by r9). This is the interaction the todo asks
# to be resolved and documented: --own-since satisfies the gate the way a declared --own-range
# does, because the range traces to a concrete, git-verifiable commit list rather than "whatever
# is uncommitted right now" - a fresh fixture again, since this scenario also commits ---
r15c=$(make_own_since_fixture); tmp_dirs+=("$r15c")
since_sha_c=$(git -C "$r15c" rev-parse HEAD)
branch_c=$(git -C "$r15c" rev-parse --abbrev-ref HEAD)
printf 'seed\ncommit one\n' > "$r15c/own-since.txt"
git -C "$r15c" commit -q -am "own commit one"
printf 'seed\ncommit one\ncommit two\n' > "$r15c/own-since.txt"
git -C "$r15c" commit -q -am "own commit two"
sha_c=$(git -C "$r15c" rev-parse HEAD)
printf 'seed\ncommit one\ncommit two\nworking tree edit\n' > "$r15c/own-since.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r15c" --expect-branch "$branch_c" --expect-sha "$sha_c" \
  --own-since "$since_sha_c" -m "own-since bypasses the multi-session gate" -- own-since.txt 2>&1); rc=$?
check "--own-since's wider baseline is trusted under 2+ live markers, no --force needed" \
  0 'derived since '"$since_sha_c"', trusted - own commit history, todo 978' 'UNVERIFIED|REFUSED' "$out" "$rc"
new_head=$(git -C "$r15c" rev-parse HEAD)
if [ "$new_head" = "$sha_c" ]; then
  echo "FAIL: --own-since commit under 2+ markers did not land"
  fail=1
else
  echo "PASS: --own-since commit under 2+ markers landed"
fi

# --- --own-since: the plain --own form is unchanged - passing an (unrelated, unreachable) sha
# via --own alongside the ordinary HEAD-relative auto-derive still produces the exact same
# auto-derive verdict as the very first test in this suite, proving --own-since's new merge logic
# never runs when --own-since itself is absent ---
r16=$(new_repo); tmp_dirs+=("$r16")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r16/multi.txt"
git -C "$r16" add multi.txt
git -C "$r16" commit -q -m "seed multi.txt"
branch=$(git -C "$r16" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r16" rev-parse HEAD)
sed -i '3s/.*/line 03 CHANGED/' "$r16/multi.txt"
sed -i '20s/.*/line 20 CHANGED/' "$r16/multi.txt"
unrelated_sha=$(git -C "$r16" rev-parse HEAD)
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r16" --expect-branch "$branch" --expect-sha "$sha" \
  --own "$unrelated_sha" -m "edit two hunks, plain --own untouched" -- multi.txt 2>&1); rc=$?
check "plain --own (no --own-since) still leaves the HEAD-relative auto-derive unchanged" \
  0 'auto-derived own-range 1-6,17-23 \(every current hunk assumed own' 'derived since|UNVERIFIED|REFUSED' "$out" "$rc"

# --- repeated --force flags accumulate, never last-one-wins (todo 1053): a stale HEAD plus an
# undeclared second hunk in the same call, overridden with two SEPARATE --force flags rather
# than one comma-joined value - proves the arg parser appends instead of overwriting ---
r19=$(new_repo); tmp_dirs+=("$r19")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r19/multi.txt"
git -C "$r19" add multi.txt
git -C "$r19" commit -q -m "seed multi.txt"
branch=$(git -C "$r19" rev-parse --abbrev-ref HEAD)
stale_sha=$(git -C "$r19" rev-parse HEAD)
printf 'peer commit\n' >> "$r19/README.md"
git -C "$r19" commit -q -am "simulated peer commit, unrelated file"
sed -i '3s/.*/line 03 CHANGED/' "$r19/multi.txt"
sed -i '20s/.*/line 20 CHANGED/' "$r19/multi.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r19" --expect-branch "$branch" --expect-sha "$stale_sha" \
  --own-range multi.txt:1-6 --force head-guard --force foreign-hunk -m "repeated force accumulates" -- multi.txt 2>&1); rc=$?
check "repeated --force head-guard: overridden rather than lost to a later --force" \
  0 'OVERRIDDEN \(--force head-guard\)' 'REFUSED' "$out" "$rc"
check "repeated --force foreign-hunk: ALSO overridden in the same call (todo 1053)" \
  0 'OVERRIDDEN \(--force foreign-hunk\)' 'REFUSED' "$out" "$rc"

# --- overlap-check on a personal-repo origin proceeds without --force (todo 1076): a local
# bare remote stands in for "has an upstream" without needing network access, then the
# origin url decides personal vs client exactly as hooks/gh-account-switch.sh's own mapping
# does. Unpushed commit changes line 5; the working tree edits line 5 again - a real
# hunk-level overlap, not file-level ---
r20=$(new_repo); tmp_dirs+=("$r20")
bare20=$(mktemp -d) || { echo "FAIL: mktemp -d (bare20)"; exit 1; }
tmp_dirs+=("$bare20")
git init -q --bare "$bare20"
git -C "$r20" remote add origin "$bare20"
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r20/multi.txt"
git -C "$r20" add multi.txt
git -C "$r20" commit -q -m "seed multi.txt"
branch=$(git -C "$r20" rev-parse --abbrev-ref HEAD)
git -C "$r20" push -q -u origin "$branch"
sed -i '5s/.*/line 05 UNPUSHED/' "$r20/multi.txt"
git -C "$r20" commit -q -am "unpushed change to line 5"
sha=$(git -C "$r20" rev-parse HEAD)
sed -i '5s/.*/line 05 WORKING TREE EDIT/' "$r20/multi.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r20" --expect-branch "$branch" --expect-sha "$sha" \
  -m "personal repo proceeds on overlap without force" -- multi.txt 2>&1); rc=$?
check "personal-repo origin: an overlap hit proceeds without --force, prints the info line" \
  0 'personal repo: proceeding \(SKILL.md step 8 branch 2\)' 'REFUSED' "$out" "$rc"
if [ "$(git -C "$r20" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: personal-repo overlap bypass did not commit"
  fail=1
else
  echo "PASS: personal-repo overlap bypass committed"
fi

# --- the same overlap hit on a client-repo origin still refuses by default (todo 1076) - the
# origin is changed to a client url AFTER the local push, since @{u} only needs the
# already-fetched tracking ref, not a reachable remote. The slug must be one actually ON
# refs/client-repos.txt (is_personal_repo now checks that exact list via hooks/_client_repo.py,
# not an org-name wildcard - an org match alone, e.g. zirtue-corp/some-other-repo, is no longer
# enough) ---
r21=$(new_repo); tmp_dirs+=("$r21")
bare21=$(mktemp -d) || { echo "FAIL: mktemp -d (bare21)"; exit 1; }
tmp_dirs+=("$bare21")
git init -q --bare "$bare21"
git -C "$r21" remote add origin "$bare21"
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r21/multi.txt"
git -C "$r21" add multi.txt
git -C "$r21" commit -q -m "seed multi.txt"
branch=$(git -C "$r21" rev-parse --abbrev-ref HEAD)
git -C "$r21" push -q -u origin "$branch"
sed -i '5s/.*/line 05 UNPUSHED/' "$r21/multi.txt"
git -C "$r21" commit -q -am "unpushed change to line 5"
sha=$(git -C "$r21" rev-parse HEAD)
sed -i '5s/.*/line 05 WORKING TREE EDIT/' "$r21/multi.txt"
git -C "$r21" remote set-url origin "https://github.com/zirtue-corp/zng-app.git"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r21" --expect-branch "$branch" --expect-sha "$sha" \
  -m "client repo still refuses on overlap" -- multi.txt 2>&1); rc=$?
check "client-repo origin: an overlap hit still refuses by default" \
  1 'overlap-check.*REFUSED' 'personal repo: proceeding' "$out" "$rc"
check "client-repo overlap REFUSED message names a --force value the script actually accepts" \
  1 'REFUSED.*--force overlap' '' "$out" "$rc"
if [ "$(git -C "$r21" rev-parse HEAD)" != "$sha" ]; then
  echo "FAIL: a refused client-repo overlap must not have committed"
  fail=1
else
  echo "PASS: refused client-repo overlap left HEAD untouched"
fi

# --- --force overlap-check is accepted as an alias for --force overlap (todo 1076) - the
# label the REFUSED message itself prints, which a caller naturally retypes verbatim ---
r22=$(new_repo); tmp_dirs+=("$r22")
bare22=$(mktemp -d) || { echo "FAIL: mktemp -d (bare22)"; exit 1; }
tmp_dirs+=("$bare22")
git init -q --bare "$bare22"
git -C "$r22" remote add origin "$bare22"
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r22/multi.txt"
git -C "$r22" add multi.txt
git -C "$r22" commit -q -m "seed multi.txt"
branch=$(git -C "$r22" rev-parse --abbrev-ref HEAD)
git -C "$r22" push -q -u origin "$branch"
sed -i '5s/.*/line 05 UNPUSHED/' "$r22/multi.txt"
git -C "$r22" commit -q -am "unpushed change to line 5"
sha=$(git -C "$r22" rev-parse HEAD)
sed -i '5s/.*/line 05 WORKING TREE EDIT/' "$r22/multi.txt"
git -C "$r22" remote set-url origin "https://github.com/zirtue-corp/zng-app.git"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r22" --expect-branch "$branch" --expect-sha "$sha" \
  --force overlap-check -m "overlap-check alias accepted" -- multi.txt 2>&1); rc=$?
check "--force overlap-check is accepted as an alias for --force overlap" \
  0 'OVERRIDDEN \(--force overlap\)' 'REFUSED' "$out" "$rc"

# --- coverage check: a staged MODIFY to an unrelated, same-basename file in a different
# directory must only WARN, never REFUSE (todo 1073) - the false positive was the staged-diff
# loop calling check_coverage_hit for every status, not only a deletion/rename, so a same-
# basename M status (still fully present, nothing missing) got treated as "half a move" ---
r28=$(new_repo); tmp_dirs+=("$r28")
mkdir -p "$r28/a" "$r28/b"
printf 'a-content\n' > "$r28/a/config.yml"
printf 'b-content\n' > "$r28/b/config.yml"
git -C "$r28" add a/config.yml b/config.yml
git -C "$r28" commit -q -m "seed a/config.yml b/config.yml"
branch=$(git -C "$r28" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r28" rev-parse HEAD)
printf 'a-content EDITED\n' > "$r28/a/config.yml"
git -C "$r28" add a/config.yml
printf 'b-content EDITED\n' > "$r28/b/config.yml"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r28" --expect-branch "$branch" --expect-sha "$sha" \
  -m "unrelated same-basename staged edit only warns" -- b/config.yml 2>&1); rc=$?
check "a staged MODIFY to an unrelated same-basename file only warns, never refuses (todo 1073)" \
  0 'coverage-check.*warning, non-blocking.*a/config\.yml' 'coverage-check.*REFUSED' "$out" "$rc"
if [ "$(git -C "$r28" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: the same-basename-modify case did not commit b/config.yml"
  fail=1
else
  echo "PASS: the same-basename-modify case committed b/config.yml despite the unrelated staged edit"
fi

# --- coverage check regression guard: a REAL git mv across directories with the SAME
# basename, destination only in the pathspec, still refuses (todo 1073 must not regress the
# todo-983 archival-move case the basename rule exists for) ---
r27=$(new_repo); tmp_dirs+=("$r27")
mkdir -p "$r27/x" "$r27/y"
printf 'moved content\n' > "$r27/x/f.md"
git -C "$r27" add x/f.md
git -C "$r27" commit -q -m "seed x/f.md"
branch=$(git -C "$r27" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r27" rev-parse HEAD)
git -C "$r27" mv x/f.md y/f.md
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r27" --expect-branch "$branch" --expect-sha "$sha" \
  -m "same-basename real rename, destination only" -- y/f.md 2>&1); rc=$?
check "same-basename rename across directories (real git mv) still refuses when only destination is named" \
  1 'coverage-check.*REFUSED.*x/f\.md' '' "$out" "$rc"

# --- foreign-hunk-check liveness filter (todo 985): a marker whose registered cwd (via
# ~/.claude/sessions/*.json, COMMIT_PATHSPEC_SESSION_REGISTRY_DIR overridden here) is a
# DIFFERENT repo cannot hold a hunk in THIS one, so it must not count toward the 2+-marker
# gate - leaving a genuinely solo session free of the UNVERIFIED refusal just because other
# Claude sessions are live elsewhere on the machine ---
r25=$(new_repo); tmp_dirs+=("$r25")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r25/multi.txt"
git -C "$r25" add multi.txt
git -C "$r25" commit -q -m "seed multi.txt"
branch=$(git -C "$r25" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r25" rev-parse HEAD)
sed -i '3s/.*/line 03 CHANGED/' "$r25/multi.txt"
sed -i '20s/.*/line 20 CHANGED/' "$r25/multi.txt"
marker_dir25=$(mktemp -d); tmp_dirs+=("$marker_dir25")
registry_dir25=$(mktemp -d); tmp_dirs+=("$registry_dir25")
unrelated_dir25=$(mktemp -d); tmp_dirs+=("$unrelated_dir25")
same_id25="11111111-1111-4111-8111-111111111111"
other_id25="22222222-2222-4222-8222-222222222222"
printf 'x' > "$marker_dir25/$same_id25"
printf 'x' > "$marker_dir25/$other_id25"
repo25_root=$(git -C "$r25" rev-parse --show-toplevel)
printf '{"pid":1,"sessionId":"%s","cwd":"%s"}' "$same_id25" "$repo25_root" > "$registry_dir25/same.json"
printf '{"pid":2,"sessionId":"%s","cwd":"%s"}' "$other_id25" "$unrelated_dir25" > "$registry_dir25/other.json"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$marker_dir25" COMMIT_PATHSPEC_SESSION_REGISTRY_DIR="$registry_dir25" \
  "$cp" -C "$r25" --expect-branch "$branch" --expect-sha "$sha" -m "only the same-repo marker counts" -- multi.txt 2>&1); rc=$?
check "a marker registered to a DIFFERENT repo's cwd is not counted, leaving this session solo (todo 985)" \
  0 'auto-derived own-range 1-6,17-23 \(every current hunk assumed own' 'UNVERIFIED|REFUSED' "$out" "$rc"

# --- same filter, regression guard: two markers BOTH registered to THIS repo's cwd still
# trigger the UNVERIFIED gate - proves the repo-scoping does not just silence the check ---
r26=$(new_repo); tmp_dirs+=("$r26")
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r26/multi.txt"
git -C "$r26" add multi.txt
git -C "$r26" commit -q -m "seed multi.txt"
branch=$(git -C "$r26" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r26" rev-parse HEAD)
sed -i '3s/.*/line 03 CHANGED/' "$r26/multi.txt"
sed -i '20s/.*/line 20 CHANGED/' "$r26/multi.txt"
marker_dir26=$(mktemp -d); tmp_dirs+=("$marker_dir26")
registry_dir26=$(mktemp -d); tmp_dirs+=("$registry_dir26")
peer_id26="33333333-3333-4333-8333-333333333333"
own_id26="44444444-4444-4444-8444-444444444444"
printf 'x' > "$marker_dir26/$peer_id26"
printf 'x' > "$marker_dir26/$own_id26"
repo26_root=$(git -C "$r26" rev-parse --show-toplevel)
printf '{"pid":3,"sessionId":"%s","cwd":"%s"}' "$peer_id26" "$repo26_root" > "$registry_dir26/peer.json"
printf '{"pid":4,"sessionId":"%s","cwd":"%s"}' "$own_id26" "$repo26_root" > "$registry_dir26/own.json"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$marker_dir26" COMMIT_PATHSPEC_SESSION_REGISTRY_DIR="$registry_dir26" \
  "$cp" -C "$r26" --expect-branch "$branch" --expect-sha "$sha" -m "two same-repo markers still refuse" -- multi.txt 2>&1); rc=$?
check "two markers both registered to THIS repo's cwd still trigger UNVERIFIED (todo 985)" \
  1 'foreign-hunk-check.*UNVERIFIED' 'foreign-hunk-check.*clean' "$out" "$rc"

# --- a short --expect-sha resolves via git rev-parse before the head-guard comparison (todo
# 994, script half) instead of a bare string-equality that could only ever match a full sha ---
r24=$(new_repo); tmp_dirs+=("$r24")
branch=$(git -C "$r24" rev-parse --abbrev-ref HEAD)
full_sha24=$(git -C "$r24" rev-parse HEAD)
short_sha24="${full_sha24:0:7}"
printf 'seed\nedited\n' > "$r24/README.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r24" --expect-branch "$branch" --expect-sha "$short_sha24" \
  -m "short expect-sha resolves before comparing" -- README.md 2>&1); rc=$?
check "a short --expect-sha resolves to the full sha before the head-guard comparison" \
  0 'head-guard. OK' 'REFUSED|ERROR' "$out" "$rc"

# --- untracked-file exemption keys on "no blob at HEAD", not on classify_path's live/
# untracked split (todo 1026): a brand-new file the caller already `git add`-ed before calling
# this script is "live" per classify_path (it's in the index now), but it still has no HEAD
# baseline for a peer's lines to hide inside, so it must stay exempt from the 2+-marker gate
# exactly like a never-added untracked file does ---
r23=$(new_repo); tmp_dirs+=("$r23")
branch=$(git -C "$r23" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r23" rev-parse HEAD)
printf 'brand new\nsecond line\n' > "$r23/brand-new.txt"
git -C "$r23" add brand-new.txt
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r23" --expect-branch "$branch" --expect-sha "$sha" \
  -m "pre-added new file keeps the untracked exemption" -- brand-new.txt 2>&1); rc=$?
check "a pre-git-add'ed new file (no HEAD blob) stays exempt from the 2+-marker gate (todo 1026)" \
  0 'auto-derived own-range 1-2 \(every current hunk assumed own' 'UNVERIFIED|REFUSED' "$out" "$rc"

# --- coverage-basename-new-file: the same-basename rule (todo 983's archival heuristic) must
# only fire when the PATHSPEC file itself is new (a move's destination always is) - an unrelated
# deletion elsewhere that merely happens to share a basename with an EXISTING, modified pathspec
# file is not "half of a move" the way a brand-new same-basename destination is, since the
# pathspec file already had its own HEAD blob before this commit touched it ---
r29=$(new_repo); tmp_dirs+=("$r29")
mkdir -p "$r29/skills/foo" "$r29/skills/bar"
printf 'foo content\n' > "$r29/skills/foo/SKILL.md"
printf 'bar content\n' > "$r29/skills/bar/SKILL.md"
git -C "$r29" add skills/foo/SKILL.md skills/bar/SKILL.md
git -C "$r29" commit -q -m "seed skills/foo and skills/bar"
branch=$(git -C "$r29" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r29" rev-parse HEAD)
printf 'foo content EDITED\n' > "$r29/skills/foo/SKILL.md"
rm "$r29/skills/bar/SKILL.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r29" --expect-branch "$branch" --expect-sha "$sha" \
  -m "edit an existing same-basename file, unrelated deletion pending elsewhere" -- skills/foo/SKILL.md 2>&1); rc=$?
check "an existing (non-new) pathspec file is never caught by the same-basename move heuristic" \
  0 'coverage-check.*warning, non-blocking.*skills/bar/SKILL\.md' 'coverage-check.*REFUSED' "$out" "$rc"
if [ "$(git -C "$r29" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: coverage-basename-new-file - the edit to skills/foo/SKILL.md did not commit"
  fail=1
else
  echo "PASS: coverage-basename-new-file - the edit to skills/foo/SKILL.md committed despite the unrelated same-basename deletion"
fi

# --- a working-tree deletion (never `git rm`'d, classify_path's deleted-unstaged) is excluded
# from overlap-check/foreign-hunk-check exactly like an already-`git rm`'d deleted-staged path -
# both have nothing left in the working tree to diff, so the classification line's exclusion
# note must name both, not only the git-rm case (todo 1033 item 2) ---
r30=$(new_repo); tmp_dirs+=("$r30")
mkdir -p "$r30/todos" "$r30/todos/done"
printf 'the archived todo\n' > "$r30/todos/1033-example.md"
git -C "$r30" add todos/1033-example.md
git -C "$r30" commit -q -m "seed todos/1033-example.md"
branch=$(git -C "$r30" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r30" rev-parse HEAD)
mv "$r30/todos/1033-example.md" "$r30/todos/done/1033-example.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r30" --expect-branch "$branch" --expect-sha "$sha" \
  -m "archive todo 1033" -- todos/1033-example.md todos/done/1033-example.md 2>&1); rc=$?
check "a working-tree (never git-rm'd) deletion is excluded from overlap-check/foreign-hunk-check same as a git-rm'd one" \
  0 'todos/1033-example\.md: deleted-unstaged \(excluded from overlap-check/foreign-hunk-check - nothing left to diff\)' 'REFUSED' "$out" "$rc"

# --- directory pathspec expansion (todo 1101): naming an already-tracked directory in the
# pathspec must not silently drop brand-new untracked files sitting inside it - the previous
# defect committed only the tracked modification and printed "[commit] committed" with the new
# file still `??`. Both the modified tracked file and the new file must land ---
r31=$(new_repo); tmp_dirs+=("$r31")
mkdir -p "$r31/mydir"
printf 'tracked content\n' > "$r31/mydir/tracked.txt"
git -C "$r31" add mydir/tracked.txt
git -C "$r31" commit -q -m "seed mydir/tracked.txt"
branch=$(git -C "$r31" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r31" rev-parse HEAD)
printf 'tracked content EDITED\n' > "$r31/mydir/tracked.txt"
printf 'brand new in dir\n' > "$r31/mydir/newfile.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r31" --expect-branch "$branch" --expect-sha "$sha" \
  -m "dir pathspec with modified + new file" -- mydir 2>&1); rc=$?
check "a tracked-directory pathspec expands to list the new untracked file inside it (todo 1101)" \
  0 'mydir/newfile\.txt: untracked' 'REFUSED|ERROR' "$out" "$rc"
if [ "$(git -C "$r31" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1101 - dir-pathspec commit did not land"
  fail=1
else
  echo "PASS: todo 1101 - dir-pathspec commit landed"
fi
if ! git -C "$r31" ls-files --error-unmatch -- mydir/newfile.txt >/dev/null 2>&1; then
  echo "FAIL: todo 1101 - new file inside the tracked-dir pathspec was not committed"
  fail=1
else
  echo "PASS: todo 1101 - new file inside the tracked-dir pathspec landed in the commit"
fi
if [ "$(git -C "$r31" show HEAD:mydir/tracked.txt)" != "tracked content EDITED" ]; then
  echo "FAIL: todo 1101 - the modified tracked file inside the dir pathspec did not land"
  fail=1
else
  echo "PASS: todo 1101 - the modified tracked file inside the dir pathspec landed"
fi

# --- regression guard: a WHOLLY untracked directory named as a pathspec entry keeps its
# existing behaviour (the whole directory is staged and committed via the untracked-classify
# path, unchanged by the todo-1101 expansion which only triggers for an already-tracked dir) ---
r32=$(new_repo); tmp_dirs+=("$r32")
mkdir -p "$r32/freshdir"
printf 'all new\n' > "$r32/freshdir/a.txt"
printf 'also new\n' > "$r32/freshdir/b.txt"
branch=$(git -C "$r32" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r32" rev-parse HEAD)
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r32" --expect-branch "$branch" --expect-sha "$sha" \
  -m "wholly untracked dir, unchanged behaviour" -- freshdir 2>&1); rc=$?
check "a wholly untracked directory pathspec still commits every file inside it (regression guard)" \
  0 'freshdir: untracked' 'REFUSED|ERROR' "$out" "$rc"
if ! git -C "$r32" ls-files --error-unmatch -- freshdir/a.txt freshdir/b.txt >/dev/null 2>&1; then
  echo "FAIL: regression guard - a wholly untracked directory no longer commits all its files"
  fail=1
else
  echo "PASS: regression guard - a wholly untracked directory still commits all its files"
fi

# --- a non-ASCII new file inside a tracked-directory pathspec: git quotes such paths
# ("d/\304\215vor.txt") unless core.quotePath is off, and a quoted name cannot be staged,
# which used to abort the whole commit ---
r33=$(new_repo); tmp_dirs+=("$r33")
mkdir -p "$r33/d"
printf 'tracked\n' > "$r33/d/t.txt"
git -C "$r33" add d/t.txt
git -C "$r33" commit -q -m "seed d/t.txt"
branch=$(git -C "$r33" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r33" rev-parse HEAD)
printf 'tracked EDITED\n' > "$r33/d/t.txt"
printf 'novo\n' > "$r33/d/čvor.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r33" --expect-branch "$branch" --expect-sha "$sha" \
  -m "dir pathspec with a non-ASCII new file" -- d 2>&1); rc=$?
check "a non-ASCII new file inside a tracked-directory pathspec commits (unquoted path)" \
  0 'd/čvor\.txt: untracked' 'REFUSED|ERROR' "$out" "$rc"
if ! git -C "$r33" -c core.quotePath=false ls-files --error-unmatch -- "d/čvor.txt" >/dev/null 2>&1; then
  echo "FAIL: the non-ASCII new file inside the tracked-dir pathspec was not committed"
  fail=1
else
  echo "PASS: the non-ASCII new file inside the tracked-dir pathspec landed"
fi

# --- repeated -m accumulates into subject + body, never last-one-wins (todo 1109): git joins
# separate -m values as paragraphs, so the FIRST lands as %s (subject) and the SECOND as %b
# (body) - the defect was an assignment that kept only the last one, landing the body text as
# the subject and losing the real subject entirely ---
r34=$(new_repo); tmp_dirs+=("$r34")
branch=$(git -C "$r34" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r34" rev-parse HEAD)
printf 'two message file\n' > "$r34/two-m.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r34" --expect-branch "$branch" --expect-sha "$sha" \
  -m "subject line" -m "body paragraph" -- two-m.txt 2>&1); rc=$?
check "two -m flags commit cleanly" 0 '\[commit\] committed' 'REFUSED|ERROR' "$out" "$rc"
new_subject=$(git -C "$r34" log -1 --format=%s)
new_body=$(git -C "$r34" log -1 --format=%b)
if [ "$new_subject" = "subject line" ]; then
  echo "PASS: repeated -m (todo 1109) - subject landed as the first -m value"
else
  echo "FAIL: repeated -m (todo 1109) - subject is '$new_subject', want 'subject line'"
  fail=1
fi
if [ "$new_body" = "body paragraph" ]; then
  echo "PASS: repeated -m (todo 1109) - body landed as the second -m value"
else
  echo "FAIL: repeated -m (todo 1109) - body is '$new_body', want 'body paragraph'"
  fail=1
fi

# --- CRLF/LF conversion warning never prints from this script's own internal git calls, and
# the commit still lands with every verdict line intact (todo 1115): new_repo()'s own
# `core.autocrlf false` exists specifically so every fixture ABOVE this one never hits this
# warning, so this test builds a dedicated autocrlf=true repo - the exact setting that makes a
# plain `git diff` on a tracked, edited file print "LF will be replaced by CRLF" ---
r35=$(mktemp -d) || { echo "FAIL: mktemp -d (r35)"; exit 1; }
tmp_dirs+=("$r35")
git -C "$r35" init -q
git -C "$r35" config user.email "test@example.com"
git -C "$r35" config user.name "test"
git -C "$r35" config core.autocrlf true
printf 'line1\nline2\n' > "$r35/f.txt"
git -C "$r35" add f.txt
git -C "$r35" commit -q -m seed
branch=$(git -C "$r35" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r35" rev-parse HEAD)
printf 'line1\nline2 EDITED\n' > "$r35/f.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r35" --expect-branch "$branch" --expect-sha "$sha" \
  -m "autocrlf repo, no CRLF warning expected" -- f.txt 2>&1); rc=$?
check "commit-pathspec.sh prints no LF/CRLF conversion warning in an autocrlf repo" \
  0 '\[commit\] committed' 'will be replaced by CRLF|will be replaced by LF' "$out" "$rc"
if [ "$(git -C "$r35" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1115 - the autocrlf commit did not land"
  fail=1
else
  echo "PASS: todo 1115 - the autocrlf commit landed despite the suppressed warning class"
fi

# --- --todo <id> appends a TRACKED todo's archive-move paths by itself (todo 1105): both the
# done/ destination (filesystem glob, since complete-todo.ps1's Move-Item never stages anything)
# and the still-tracked source deletion land, with no coverage refusal and no pathspec typed by
# hand beyond `--` itself ---
r36=$(new_repo); tmp_dirs+=("$r36")
mkdir -p "$r36/.claude/todos/done"
printf 'the archived todo\n' > "$r36/.claude/todos/1105-example.md"
git -C "$r36" add .claude/todos/1105-example.md
git -C "$r36" commit -q -m "seed .claude/todos/1105-example.md"
branch=$(git -C "$r36" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r36" rev-parse HEAD)
mv "$r36/.claude/todos/1105-example.md" "$r36/.claude/todos/done/1105-example.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r36" --expect-branch "$branch" --expect-sha "$sha" \
  --todo 1105 -m "archive todo 1105 via --todo" -- 2>&1); rc=$?
check "--todo on a tracked todo commits both the done/ destination and the source deletion" \
  0 '\[commit\] committed' 'REFUSED|ERROR' "$out" "$rc"
if git -C "$r36" ls-files --error-unmatch -- .claude/todos/1105-example.md >/dev/null 2>&1; then
  echo "FAIL: --todo (tracked) - the source deletion did not land"
  fail=1
else
  echo "PASS: --todo (tracked) - the source deletion landed"
fi
if ! git -C "$r36" ls-files --error-unmatch -- .claude/todos/done/1105-example.md >/dev/null 2>&1; then
  echo "FAIL: --todo (tracked) - the done/ destination did not land"
  fail=1
else
  echo "PASS: --todo (tracked) - the done/ destination landed"
fi

# --- --todo <id> on an UNTRACKED todo (a peer-filed todo never committed) appends only the
# done/ destination - there is no tracked source to delete, so `git ls-files` finds nothing and
# this must not error or invent a path ---
r37=$(new_repo); tmp_dirs+=("$r37")
branch=$(git -C "$r37" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r37" rev-parse HEAD)
mkdir -p "$r37/.claude/todos/done"
printf 'untracked todo\n' > "$r37/.claude/todos/1106-untracked.md"
mv "$r37/.claude/todos/1106-untracked.md" "$r37/.claude/todos/done/1106-untracked.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r37" --expect-branch "$branch" --expect-sha "$sha" \
  --todo 1106 -m "archive untracked todo 1106 via --todo" -- 2>&1); rc=$?
check "--todo on an untracked todo commits only the done/ destination" \
  0 '\.claude/todos/done/1106-untracked\.md: untracked' 'REFUSED|ERROR' "$out" "$rc"
if ! git -C "$r37" ls-files --error-unmatch -- .claude/todos/done/1106-untracked.md >/dev/null 2>&1; then
  echo "FAIL: --todo (untracked) - the done/ destination did not land"
  fail=1
else
  echo "PASS: --todo (untracked) - the done/ destination landed"
fi

# --- --todo with device-prefixed ids: a full id (any padding), a bare number resolved to this
# device's label, and a legacy bare-numeric file all find the same archive-move paths ---
r36b=$(new_repo); tmp_dirs+=("$r36b")
mkdir -p "$r36b/.claude/todos/done"
printf 'prefixed tracked\n' > "$r36b/.claude/todos/pc-1405-prefixed.md"
printf 'bare-resolved tracked\n' > "$r36b/.claude/todos/pc-1406-bare.md"
printf 'other device, same number\n' > "$r36b/.claude/todos/mac-1405-theirs.md"
git -C "$r36b" add .claude/todos
git -C "$r36b" commit -q -m "seed prefixed todos"
branch=$(git -C "$r36b" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r36b" rev-parse HEAD)
mv "$r36b/.claude/todos/pc-1405-prefixed.md" "$r36b/.claude/todos/done/pc-1405-prefixed.md"
mv "$r36b/.claude/todos/pc-1406-bare.md" "$r36b/.claude/todos/done/pc-1406-bare.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r36b" --expect-branch "$branch" --expect-sha "$sha" \
  --todo pc-1405 --todo 1406 -m "archive prefixed todos via --todo" -- 2>&1); rc=$?
check "--todo pc-1405 and a bare 1406 commit both archive moves (source deletion + done/ destination)" \
  0 '\[commit\] committed' 'REFUSED|ERROR' "$out" "$rc"
tracked=$(git -C "$r36b" ls-files -- .claude/todos | sort | tr '\n' ' ')
if [ "$tracked" = ".claude/todos/done/pc-1405-prefixed.md .claude/todos/done/pc-1406-bare.md .claude/todos/mac-1405-theirs.md " ]; then
  echo "PASS: --todo pc-1405 moved only pc-1405 (mac-1405 untouched) and the bare 1406 resolved to pc-1406"
else
  echo "FAIL: --todo with prefixed ids - unexpected tracked set: $tracked"
  fail=1
fi

r36c=$(new_repo); tmp_dirs+=("$r36c")
mkdir -p "$r36c/.claude/todos/done"
printf 'padded\n' > "$r36c/.claude/todos/done/pc-1407-padded.md"
printf 'legacy\n' > "$r36c/.claude/todos/done/0108-legacy.md"
branch=$(git -C "$r36c" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r36c" rev-parse HEAD)
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r36c" --expect-branch "$branch" --expect-sha "$sha" \
  --todo pc-01407 --todo pc-108 -m "archive via differently padded ids" -- 2>&1); rc=$?
check "--todo accepts a differently padded full id and finds a legacy bare-numeric file as pc" \
  0 'done/pc-1407-padded\.md' 'REFUSED|ERROR' "$out" "$rc"
if [ -n "$(git -C "$r36c" ls-files -- .claude/todos/done/0108-legacy.md)" ] \
  && [ -n "$(git -C "$r36c" ls-files -- .claude/todos/done/pc-1407-padded.md)" ]; then
  echo "PASS: both the padded pc-1407 file and the legacy 0108 file landed"
else
  echo "FAIL: --todo padded/legacy - not both files landed"
  fail=1
fi

r36d=$(new_repo); tmp_dirs+=("$r36d")
mkdir -p "$r36d/.claude/todos/done"
printf 'a\n' > "$r36d/.claude/todos/done/mac-1409-a.md"
printf 'b\n' > "$r36d/.claude/todos/done/mac2-1409-b.md"
branch=$(git -C "$r36d" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r36d" rev-parse HEAD)
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r36d" --expect-branch "$branch" --expect-sha "$sha" \
  --todo 1409 -m "ambiguous bare id" -- 2>&1); rc=$?
check "--todo with a bare number on several other labels refuses (exit 2) and names every candidate" \
  2 'mac-1409.*mac2-1409' '\[commit\] committed' "$out" "$rc"
if [ "$(git -C "$r36d" rev-parse HEAD)" = "$sha" ]; then
  echo "PASS: the ambiguous --todo left HEAD untouched"
else
  echo "FAIL: the ambiguous --todo created a commit"
  fail=1
fi

r36e=$(new_repo); tmp_dirs+=("$r36e")
mkdir -p "$r36e/.claude/todos/done"
printf 'x\n' > "$r36e/.claude/todos/done/pc-1410-x.md"
branch=$(git -C "$r36e" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r36e" rev-parse HEAD)
out=$(CLAUDE_DEVICE_LABEL_FILE="$label_dir/does-not-exist" COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r36e" --expect-branch "$branch" --expect-sha "$sha" \
  --todo 1410 -m "bare id with no device label" -- 2>&1); rc=$?
check "--todo with a bare number and no device-label fails loudly with the fix, never guessing pc" \
  2 'device-label' '\[commit\] committed' "$out" "$rc"
out=$(CLAUDE_DEVICE_LABEL_FILE="$label_dir/does-not-exist" COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r36e" --expect-branch "$branch" --expect-sha "$sha" \
  --todo pc-1410 -m "full id needs no device label" -- 2>&1); rc=$?
check "--todo with a full device-prefixed id needs no device-label" \
  0 '\[commit\] committed' 'REFUSED|ERROR' "$out" "$rc"

# --- AI attribution refusal: a Co-Authored-By: Claude/Anthropic trailer line never lands,
# checked before any repo work so the refusal is cheap and creates no commit ---
r40=$(new_repo); tmp_dirs+=("$r40")
branch=$(git -C "$r40" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r40" rev-parse HEAD)
printf 'f\n' > "$r40/f.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r40" --expect-branch "$branch" --expect-sha "$sha" \
  -m "$(printf 'add f.txt\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>')" -- f.txt 2>&1); rc=$?
check "a Co-Authored-By: Claude trailer is refused, naming the matched line (todo 1117)" \
  1 'REFUSED.*AI attribution.*Co-Authored-By: Claude Opus 5\.5' '' "$out" "$rc"
if [ "$(git -C "$r40" rev-parse HEAD)" != "$sha" ]; then
  echo "FAIL: todo 1117 - an AI-attribution-trailer commit must not have landed"
  fail=1
else
  echo "PASS: todo 1117 - AI-attribution-trailer commit was refused, HEAD untouched"
fi

# --- AI attribution refusal: a HUMAN Co-Authored-By trailer is unaffected ---
r41=$(new_repo); tmp_dirs+=("$r41")
branch=$(git -C "$r41" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r41" rev-parse HEAD)
printf 'f\n' > "$r41/f.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r41" --expect-branch "$branch" --expect-sha "$sha" \
  -m "$(printf 'add f.txt\n\nCo-Authored-By: Jane Doe <jane@x.com>')" -- f.txt 2>&1); rc=$?
check "a human Co-Authored-By trailer still commits (todo 1117)" \
  0 '\[commit\] committed' 'REFUSED' "$out" "$rc"
if [ "$(git -C "$r41" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1117 - the human-trailer commit did not land"
  fail=1
else
  echo "PASS: todo 1117 - the human-trailer commit landed"
fi

# --- AI attribution refusal: a subject merely mentioning "Claude" in prose is unaffected -
# mc_plugins_tag has many such subjects naming the in-game character ---
r42=$(new_repo); tmp_dirs+=("$r42")
branch=$(git -C "$r42" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r42" rev-parse HEAD)
printf 'f\n' > "$r42/f.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r42" --expect-branch "$branch" --expect-sha "$sha" \
  -m "FIX: Player Claude listener" -- f.txt 2>&1); rc=$?
check "a subject mentioning Claude in prose (not a trailer) still commits (todo 1117)" \
  0 '\[commit\] committed' 'REFUSED' "$out" "$rc"
if [ "$(git -C "$r42" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1117 - the Player-Claude-subject commit did not land"
  fail=1
else
  echo "PASS: todo 1117 - the Player-Claude-subject commit landed"
fi

# --- AI attribution refusal: a "Generated with [Claude Code]" line is refused too, with or
# without the brackets ---
r43=$(new_repo); tmp_dirs+=("$r43")
branch=$(git -C "$r43" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r43" rev-parse HEAD)
printf 'f\n' > "$r43/f.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r43" --expect-branch "$branch" --expect-sha "$sha" \
  -m "$(printf 'add f.txt\n\nGenerated with [Claude Code]')" -- f.txt 2>&1); rc=$?
check "a Generated with [Claude Code] line is refused, naming the matched line (todo 1117)" \
  1 'REFUSED.*AI attribution.*Generated with \[Claude Code\]' '' "$out" "$rc"
if [ "$(git -C "$r43" rev-parse HEAD)" != "$sha" ]; then
  echo "FAIL: todo 1117 - a Generated-with-Claude-Code commit must not have landed"
  fail=1
else
  echo "PASS: todo 1117 - Generated-with-Claude-Code commit was refused, HEAD untouched"
fi

# --- directory pathspec coverage: deleting two tracked files under a tracked dir
# and committing with -- <dir> must pass without --force coverage. A new sibling file in the
# SAME nested subdirectory (vendor/scripts/new.mjs) is included deliberately: it is exactly what
# made the old same-directory heuristic fire a false REFUSED in the real incident (a co-located
# add alongside the old heuristic's directory-level dirname match), so this fixture proves the
# new containment check wins over that heuristic rather than merely avoiding triggering it ---
r38=$(new_repo); tmp_dirs+=("$r38")
mkdir -p "$r38/vendor/scripts"
printf 'keep\n' > "$r38/vendor/scripts/keep.mjs"
printf 'one\n' > "$r38/vendor/scripts/one.mjs"
printf 'two\n' > "$r38/vendor/scripts/two.mjs"
git -C "$r38" add vendor/scripts/keep.mjs vendor/scripts/one.mjs vendor/scripts/two.mjs
git -C "$r38" commit -q -m "seed vendor/scripts"
branch=$(git -C "$r38" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r38" rev-parse HEAD)
rm "$r38/vendor/scripts/one.mjs" "$r38/vendor/scripts/two.mjs"
printf 'new\n' > "$r38/vendor/scripts/new.mjs"
# --force coverage-tests: this fixture's .mjs files make it a source-only pathspec with no test
# file, which the test-coverage check would otherwise refuse on its own unrelated concern -
# forced past here since this test is specifically about the
# directory-pathspec move/deletion heuristic above, not test coverage.
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r38" --expect-branch "$branch" --expect-sha "$sha" \
  --force coverage-tests -m "directory pathspec covers deletions under it, new sibling file too" -- vendor 2>&1); rc=$?
check "a directory pathspec covers deletions nested under it, no coverage refusal (todo 1134)" \
  0 'coverage-check.*clean' 'coverage-check.*REFUSED' "$out" "$rc"
if [ "$(git -C "$r38" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1134 - directory-pathspec deletion commit did not land"
  fail=1
else
  echo "PASS: todo 1134 - directory-pathspec deletion commit landed"
fi
if git -C "$r38" ls-files --error-unmatch -- vendor/scripts/one.mjs vendor/scripts/two.mjs >/dev/null 2>&1; then
  echo "FAIL: todo 1134 - the deleted files under vendor/scripts are still tracked after the commit"
  fail=1
else
  echo "PASS: todo 1134 - the deleted files under vendor/scripts landed as deletions"
fi

# --- directory pathspec coverage regression guard: a staged deletion outside EVERY
# pathspec entry, sharing a directory with a named FILE entry (not a directory entry), must still
# refuse exactly as before - proves the new directory-containment check only short-circuits for
# an actual directory pathspec entry and never swallows the pre-existing same-directory-file
# heuristic ---
r39=$(new_repo); tmp_dirs+=("$r39")
mkdir -p "$r39/mixed"
printf 'target\n' > "$r39/mixed/target.txt"
printf 'other\n' > "$r39/mixed/other.txt"
git -C "$r39" add mixed/target.txt mixed/other.txt
git -C "$r39" commit -q -m "seed mixed/target.txt mixed/other.txt"
branch=$(git -C "$r39" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r39" rev-parse HEAD)
printf 'target EDITED\n' > "$r39/mixed/target.txt"
git -C "$r39" rm -q mixed/other.txt
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r39" --expect-branch "$branch" --expect-sha "$sha" \
  -m "edit target.txt, unrelated staged delete of sibling named only as a FILE entry" -- mixed/target.txt 2>&1); rc=$?
check "a staged deletion outside every pathspec entry, sharing a directory with a named FILE entry, still refuses (todo 1134 regression guard)" \
  1 'coverage-check.*REFUSED.*mixed/other\.txt' '' "$out" "$rc"
if [ "$(git -C "$r39" rev-parse HEAD)" != "$sha" ]; then
  echo "FAIL: todo 1134 regression guard - a refused coverage-check must not have committed anything"
  fail=1
else
  echo "PASS: todo 1134 regression guard - refused coverage-check left HEAD untouched"
fi

# --- is_personal_repo now defers to refs/client-repos.txt via hooks/_client_repo.py instead of
# an org-name wildcard. A repo whose origin slug IS on that list still refuses an overlap hit by
# default even though its org ("zirtue-corp") is the same
# org the old wildcard matched - this fixture would have passed under the OLD check too, so the
# real proof is r45 below (an unlisted repo under the SAME org) ---
r44=$(new_repo); tmp_dirs+=("$r44")
bare44=$(mktemp -d) || { echo "FAIL: mktemp -d (bare44)"; exit 1; }
tmp_dirs+=("$bare44")
git init -q --bare "$bare44"
git -C "$r44" remote add origin "$bare44"
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r44/multi.txt"
git -C "$r44" add multi.txt
git -C "$r44" commit -q -m "seed multi.txt"
branch=$(git -C "$r44" rev-parse --abbrev-ref HEAD)
git -C "$r44" push -q -u origin "$branch"
sed -i '5s/.*/line 05 UNPUSHED/' "$r44/multi.txt"
git -C "$r44" commit -q -am "unpushed change to line 5"
sha=$(git -C "$r44" rev-parse HEAD)
sed -i '5s/.*/line 05 WORKING TREE EDIT/' "$r44/multi.txt"
git -C "$r44" remote set-url origin "https://github.com/zirtue-corp/zng-app.git"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r44" --expect-branch "$branch" --expect-sha "$sha" \
  -m "a repo slug actually on refs/client-repos.txt still refuses on overlap" -- multi.txt 2>&1); rc=$?
check "an origin slug ON refs/client-repos.txt refuses an overlap hit by default (todo 1045)" \
  1 'overlap-check.*REFUSED' 'personal repo: proceeding' "$out" "$rc"
if [ "$(git -C "$r44" rev-parse HEAD)" = "$sha" ]; then
  echo "PASS: todo 1045 - listed-client-repo overlap refusal left HEAD untouched"
else
  echo "FAIL: todo 1045 - listed-client-repo overlap refusal should not have committed"
  fail=1
fi

# --- the real proof: an origin under the SAME org ("zirtue-corp") but a repo
# slug NOT on refs/client-repos.txt now proceeds as personal - the old org-wildcard
# (`*zirtue-corp/*`) would have refused this one too, since it matched on org alone. This is
# exactly the "Fibo-Studio repo flips from ask to never-ask" shape Joe's decision accepted ---
r45=$(new_repo); tmp_dirs+=("$r45")
bare45=$(mktemp -d) || { echo "FAIL: mktemp -d (bare45)"; exit 1; }
tmp_dirs+=("$bare45")
git init -q --bare "$bare45"
git -C "$r45" remote add origin "$bare45"
{
  printf 'line %02d\n' $(seq 1 30)
} > "$r45/multi.txt"
git -C "$r45" add multi.txt
git -C "$r45" commit -q -m "seed multi.txt"
branch=$(git -C "$r45" rev-parse --abbrev-ref HEAD)
git -C "$r45" push -q -u origin "$branch"
sed -i '5s/.*/line 05 UNPUSHED/' "$r45/multi.txt"
git -C "$r45" commit -q -am "unpushed change to line 5"
sha=$(git -C "$r45" rev-parse HEAD)
sed -i '5s/.*/line 05 WORKING TREE EDIT/' "$r45/multi.txt"
git -C "$r45" remote set-url origin "https://github.com/zirtue-corp/some-other-unlisted-repo.git"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r45" --expect-branch "$branch" --expect-sha "$sha" \
  -m "same org, repo slug NOT on the list, proceeds as personal" -- multi.txt 2>&1); rc=$?
check "same-org repo slug NOT on refs/client-repos.txt proceeds as personal, unlike the old org-wildcard (todo 1045)" \
  0 'personal repo: proceeding' 'overlap-check.*REFUSED' "$out" "$rc"
if [ "$(git -C "$r45" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1045 - the unlisted-same-org-repo commit did not land"
  fail=1
else
  echo "PASS: todo 1045 - the unlisted-same-org-repo commit landed as personal"
fi

# --- a non-test source file alone is refused by the coverage-tests check ---
r46=$(new_repo); tmp_dirs+=("$r46")
branch=$(git -C "$r46" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r46" rev-parse HEAD)
mkdir -p "$r46/src"
printf 'export const x = 1;\n' > "$r46/src/x.ts"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r46" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/x.ts alone, no test" -- src/x.ts 2>&1); rc=$?
check "a non-test source file alone is refused by the coverage-tests check (todo 1045)" \
  1 'coverage-tests-check.*REFUSED.*src/x\.ts' '' "$out" "$rc"
if [ "$(git -C "$r46" rev-parse HEAD)" = "$sha" ]; then
  echo "PASS: todo 1045 - refused coverage-tests-check left HEAD untouched"
else
  echo "FAIL: todo 1045 - a refused coverage-tests-check must not have committed anything"
  fail=1
fi
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r46" --expect-branch "$branch" --expect-sha "$sha" \
  --force coverage-tests -m "src/x.ts alone, forced through" -- src/x.ts 2>&1); rc=$?
check "--force coverage-tests proceeds past the same untested-source hit (todo 1045)" \
  0 'OVERRIDDEN \(--force coverage-tests\)' 'REFUSED' "$out" "$rc"

# --- the source file plus its own test file passes with no force needed ---
r47=$(new_repo); tmp_dirs+=("$r47")
branch=$(git -C "$r47" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r47" rev-parse HEAD)
mkdir -p "$r47/src"
printf 'export const x = 1;\n' > "$r47/src/x.ts"
printf 'test x\n' > "$r47/src/x.test.ts"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r47" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/x.ts plus src/x.test.ts" -- src/x.ts src/x.test.ts 2>&1); rc=$?
check "a source file committed alongside its own test file passes with no force (todo 1045)" \
  0 'coverage-tests-check.*clean' 'coverage-tests-check.*REFUSED' "$out" "$rc"
if [ "$(git -C "$r47" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1045 - the source-plus-test commit did not land"
  fail=1
else
  echo "PASS: todo 1045 - the source-plus-test commit landed"
fi

# --- a docs-only commit (no source extension at all) passes untouched ---
r48=$(new_repo); tmp_dirs+=("$r48")
branch=$(git -C "$r48" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r48" rev-parse HEAD)
printf '# notes\n' > "$r48/notes.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r48" --expect-branch "$branch" --expect-sha "$sha" \
  -m "docs-only commit" -- notes.md 2>&1); rc=$?
check "a docs-only commit (no source extension) passes the coverage-tests check with no force (todo 1045)" \
  0 'coverage-tests-check.*clean' 'coverage-tests-check.*REFUSED' "$out" "$rc"
if [ "$(git -C "$r48" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1045 - the docs-only commit did not land"
  fail=1
else
  echo "PASS: todo 1045 - the docs-only commit landed"
fi

# --- a source file under .claude/todos/ is exempt from the coverage-tests
# check (backlog text files, not code, even when their basename ends in an extension this check
# would otherwise treat as source - not applicable here since .md is never a source extension
# anyway, so this fixture instead proves a .py-extensioned path under .claude/todos/ is exempt) ---
r49=$(new_repo); tmp_dirs+=("$r49")
branch=$(git -C "$r49" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r49" rev-parse HEAD)
mkdir -p "$r49/.claude/todos"
printf 'not real code\n' > "$r49/.claude/todos/scratch.py"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r49" --expect-branch "$branch" --expect-sha "$sha" \
  -m "a .py-named file under .claude/todos/ is exempt from coverage-tests" -- .claude/todos/scratch.py 2>&1); rc=$?
check "a path under .claude/todos/ is exempt from the coverage-tests check regardless of extension (todo 1045)" \
  0 'coverage-tests-check.*clean' 'coverage-tests-check.*REFUSED' "$out" "$rc"

# --- a .rs file whose own content carries a #[cfg(test)] block is its own test coverage ---
r49a=$(new_repo); tmp_dirs+=("$r49a")
branch=$(git -C "$r49a" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r49a" rev-parse HEAD)
mkdir -p "$r49a/src"
printf 'pub fn add(a: i32, b: i32) -> i32 { a + b }\n\n#[cfg(test)]\nmod tests {\n    use super::*;\n    #[test]\n    fn adds() { assert_eq!(add(1, 2), 3); }\n}\n' > "$r49a/src/lib.rs"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r49a" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/lib.rs with an inline test module" -- src/lib.rs 2>&1); rc=$?
check "a .rs file with its own #[cfg(test)] block passes coverage-tests-check with no force (todo 1196)" \
  0 'coverage-tests-check.*clean' 'coverage-tests-check.*REFUSED|OVERRIDDEN' "$out" "$rc"
if [ "$(git -C "$r49a" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1196 - the inline-test .rs commit did not land"
  fail=1
else
  echo "PASS: todo 1196 - the inline-test .rs commit landed"
fi

# A .rs file with no #[cfg(test)] still refuses, exactly as before.
r49b=$(new_repo); tmp_dirs+=("$r49b")
branch=$(git -C "$r49b" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r49b" rev-parse HEAD)
mkdir -p "$r49b/src"
printf 'pub fn add(a: i32, b: i32) -> i32 { a + b }\n' > "$r49b/src/plain.rs"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r49b" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/plain.rs, no test" -- src/plain.rs 2>&1); rc=$?
check "a .rs file with no #[cfg(test)] block is still refused by coverage-tests-check (todo 1196)" \
  1 'coverage-tests-check.*REFUSED.*src/plain\.rs' '' "$out" "$rc"

# The inline test covers ITS OWN file only: a second, untested source file in the same pathspec refuses.
r49c=$(new_repo); tmp_dirs+=("$r49c")
branch=$(git -C "$r49c" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r49c" rev-parse HEAD)
mkdir -p "$r49c/src"
printf 'pub fn add(a: i32, b: i32) -> i32 { a + b }\n\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() {}\n}\n' > "$r49c/src/lib.rs"
printf 'export const y = 2;\n' > "$r49c/src/y.ts"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r49c" --expect-branch "$branch" --expect-sha "$sha" \
  -m "tested .rs plus an untested .ts" -- src/lib.rs src/y.ts 2>&1); rc=$?
check "an inline-tested .rs file does not cover a different untested source file in the pathspec (todo 1196)" \
  1 'coverage-tests-check.*REFUSED' '' "$out" "$rc"

# A #[cfg(test)] that only appears inside a comment is not a test module.
r49d=$(new_repo); tmp_dirs+=("$r49d")
branch=$(git -C "$r49d" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r49d" rev-parse HEAD)
mkdir -p "$r49d/src"
printf '// TODO: add #[cfg(test)] later\npub fn add(a: i32, b: i32) -> i32 { a + b }\n' > "$r49d/src/commented.rs"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r49d" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/commented.rs, #[cfg(test)] only in a comment" -- src/commented.rs 2>&1); rc=$?
check "a #[cfg(test)] mentioned only in a comment does not count as coverage (todo 1196)" \
  1 'coverage-tests-check.*REFUSED.*src/commented\.rs' '' "$out" "$rc"

# An empty -m fails fast at argument parsing, before any gate runs.
r50=$(new_repo); tmp_dirs+=("$r50")
printf 'x\n' > "$r50/notes.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r50" --expect-branch master \
  --expect-sha "$(git -C "$r50" rev-parse HEAD)" -m "" -- notes.md 2>&1); rc=$?
check "an empty -m is refused at argument parsing" 2 'all required' 'prefilter-gate' "$out" "$rc"

# --- an index-only removal: a `git rm --cached` path (present in HEAD, absent from the index, still on
# disk) is classified "index-removed", excluded from the diff-based checks, and commits the
# removal cleanly through the temp-index/commit-tree path even when a fresh .gitignore line for
# it rides in the same pathspec - a plain `git add` on it (the old "untracked" classification)
# would refuse outright once that ignore rule exists. A second, already-tracked file (keep.txt)
# is edited in the SAME commit to prove the plumbing path still carries an ordinary live-file
# change correctly, not only the removal ---
r51=$(new_repo); tmp_dirs+=("$r51")
printf 'hello\n' > "$r51/tracked.txt"
printf 'keepme\n' > "$r51/keep.txt"
git -C "$r51" add tracked.txt keep.txt
git -C "$r51" commit -q -m "seed tracked.txt keep.txt"
branch=$(git -C "$r51" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r51" rev-parse HEAD)
git -C "$r51" rm -q --cached tracked.txt
printf 'tracked.txt\n' > "$r51/.gitignore"
git -C "$r51" add .gitignore
printf 'keepme EDITED\n' > "$r51/keep.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r51" --expect-branch "$branch" --expect-sha "$sha" \
  -m "untrack tracked.txt via rm --cached" -- .gitignore tracked.txt keep.txt 2>&1); rc=$?
check "an index-only removal (git rm --cached) is classified separately and commits cleanly (todo 1141)" \
  0 'tracked\.txt: index-removed \(excluded' 'REFUSED|ERROR' "$out" "$rc"
if [ "$(git -C "$r51" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1141 - the index-only-removal commit did not land"
  fail=1
else
  echo "PASS: todo 1141 - the index-only-removal commit landed"
fi
if git -C "$r51" ls-files --error-unmatch -- tracked.txt >/dev/null 2>&1; then
  echo "FAIL: todo 1141 - tracked.txt is still tracked after the commit"
  fail=1
else
  echo "PASS: todo 1141 - tracked.txt's untracking landed"
fi
if [ ! -e "$r51/tracked.txt" ]; then
  echo "FAIL: todo 1141 - tracked.txt was deleted from disk, should remain untouched"
  fail=1
else
  echo "PASS: todo 1141 - tracked.txt remains on disk, untracked"
fi
if [ -n "$(git -C "$r51" status --porcelain)" ]; then
  echo "FAIL: todo 1141 - working tree not clean after the commit: $(git -C "$r51" status --porcelain)"
  fail=1
else
  echo "PASS: todo 1141 - working tree clean after the commit"
fi
if [ "$(git -C "$r51" show HEAD:keep.txt)" != "keepme EDITED" ]; then
  echo "FAIL: todo 1141 - the ordinary live-file edit (keep.txt) riding alongside the removal did not land"
  fail=1
else
  echo "PASS: todo 1141 - the ordinary live-file edit (keep.txt) landed alongside the removal"
fi

# --- directory pathspec expansion: a directory pathspec entry with 2+ changed files must get own-range derivation
# and foreign-hunk-check run once PER FILE, not once for the whole directory concatenated into
# one `git diff` stream. Without the fix, foreign-hunk-check.sh (which has no file-boundary
# handling) misreads the `+++ b/<next file>` header line between files as real added content at
# a stale line number left over from the PREVIOUS file's last hunk, bleeding a bogus foreign hit
# into that file's own, entirely-own hunk - the exact 2026-10-08 mc_plugins_tag incident shape ---
r52=$(new_repo); tmp_dirs+=("$r52")
mkdir -p "$r52/dirs"
printf 'a%02d\n' $(seq 1 30) > "$r52/dirs/fileA.txt"
printf 'b%02d\n' $(seq 1 30) > "$r52/dirs/fileB.txt"
git -C "$r52" add dirs/fileA.txt dirs/fileB.txt
git -C "$r52" commit -q -m "seed dirs/fileA.txt dirs/fileB.txt"
branch=$(git -C "$r52" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r52" rev-parse HEAD)
sed -i '3s/.*/a03 CHANGED/' "$r52/dirs/fileA.txt"
sed -i '20s/.*/b20 CHANGED/' "$r52/dirs/fileB.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r52" --expect-branch "$branch" --expect-sha "$sha" \
  --force coverage-tests -m "directory pathspec, two own files" -- dirs 2>&1); rc=$?
check "a directory pathspec's own-range derivation prints one line for fileA (todo 1149)" \
  0 'dirs/fileA\.txt: auto-derived own-range 1-6' '' "$out" "$rc"
check "a directory pathspec's own-range derivation prints a SEPARATE line for fileB (todo 1149)" \
  0 'dirs/fileB\.txt: auto-derived own-range 17-23' '' "$out" "$rc"
check "the directory pathspec passes foreign-hunk-check per file, no merged-range false hit (todo 1149)" \
  0 'foreign-hunk-check.*clean' 'foreign-hunks-inside-your-hunk|foreign-hunk-check.*REFUSED' "$out" "$rc"
if [ "$(git -C "$r52" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1149 - the directory-pathspec commit did not land"
  fail=1
else
  echo "PASS: todo 1149 - the directory-pathspec commit landed"
fi

# --- coverage-tests-check test-path patterns: the new basename (*-probe.*, *-unit.*) and path-segment (verify/)
# test patterns, countoff's own convention, satisfy the coverage-tests check with no --force ---
r53=$(new_repo); tmp_dirs+=("$r53")
branch=$(git -C "$r53" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r53" rev-parse HEAD)
mkdir -p "$r53/src" "$r53/verify"
printf 'export const y = 2;\n' > "$r53/src/y.ts"
printf 'probe\n' > "$r53/verify/y-probe.cjs"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r53" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/y.ts plus verify/y-probe.cjs" -- src/y.ts verify/y-probe.cjs 2>&1); rc=$?
check "a verify/*-probe.* test file satisfies the coverage-tests check with no force (todo 1138)" \
  0 'coverage-tests-check.*clean' 'coverage-tests-check.*REFUSED' "$out" "$rc"

r54=$(new_repo); tmp_dirs+=("$r54")
branch=$(git -C "$r54" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r54" rev-parse HEAD)
mkdir -p "$r54/src"
printf 'export const z = 3;\n' > "$r54/src/z.ts"
printf 'unit test\n' > "$r54/dropped-work-unit.mjs"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r54" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/z.ts plus a top-level *-unit.mjs test" -- src/z.ts dropped-work-unit.mjs 2>&1); rc=$?
check "a *-unit.* basename test file (no verify/ path segment) satisfies coverage-tests-check (todo 1138)" \
  0 'coverage-tests-check.*clean' 'coverage-tests-check.*REFUSED' "$out" "$rc"

# --- local-only-tests policy: local-only-tests repos (refs/local-only-tests.txt) - origin set to a
# listed slug (zirtue-corp/zng-app), no push needed since detection only reads the local
# `remote.origin.url`, same as the client-repo detection it mirrors ---
new_listed_repo() {
  local d
  d=$(new_repo)
  git -C "$d" remote add origin "https://github.com/zirtue-corp/zng-app.git"
  printf '%s' "$d"
}

# (i) an UNTRACKED test file in the pathspec is refused outright in a listed repo, and the
# refusal is NOT lifted by --force coverage-tests - forcing past it would still commit exactly
# the file this check exists to keep local.
r55=$(new_listed_repo); tmp_dirs+=("$r55")
branch=$(git -C "$r55" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r55" rev-parse HEAD)
mkdir -p "$r55/src"
printf 'export const x = 1;\n' > "$r55/src/x.ts"
printf 'test x\n' > "$r55/src/x.test.ts"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r55" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/x.ts plus a brand-new test, listed repo" -- src/x.ts src/x.test.ts 2>&1); rc=$?
check "a local-only-tests repo refuses an UNTRACKED test file in the pathspec, naming .git/info/exclude (todo 1138)" \
  1 'coverage-tests-check.*REFUSED.*tests stay local.*\.git/info/exclude' '' "$out" "$rc"
if [ "$(git -C "$r55" rev-parse HEAD)" = "$sha" ]; then
  echo "PASS: todo 1138 - refused untracked-test commit left HEAD untouched"
else
  echo "FAIL: todo 1138 - a refused untracked-test commit must not have committed anything"
  fail=1
fi
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r55" --expect-branch "$branch" --expect-sha "$sha" \
  --force coverage-tests -m "same, forced" -- src/x.ts src/x.test.ts 2>&1); rc=$?
check "the untracked-test refusal in a local-only-tests repo is NOT overridable by --force coverage-tests (todo 1138)" \
  1 'coverage-tests-check.*REFUSED.*tests stay local' 'OVERRIDDEN' "$out" "$rc"

# (ii) a recently (24h) modified untracked test file elsewhere in the repo substitutes for "a
# test file is in the pathspec" in a listed repo - the source-only commit passes, the test stays
# on disk, uncommitted.
r56=$(new_listed_repo); tmp_dirs+=("$r56")
branch=$(git -C "$r56" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r56" rev-parse HEAD)
mkdir -p "$r56/src"
printf 'export const x = 1;\n' > "$r56/src/x.ts"
printf 'test x\n' > "$r56/src/x.test.ts"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r56" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/x.ts only, a recent local untracked test exists on disk" -- src/x.ts 2>&1); rc=$?
check "a recently modified untracked test file elsewhere satisfies coverage-tests-check in a local-only-tests repo (todo 1138)" \
  0 'coverage-tests-check.*clean.*src/x\.test\.ts.*last 24h' 'REFUSED' "$out" "$rc"
if [ "$(git -C "$r56" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1138 - the source-only commit (with a local test on disk) did not land"
  fail=1
else
  echo "PASS: todo 1138 - the source-only commit landed, the local test file stayed uncommitted"
fi
if git -C "$r56" ls-files --error-unmatch -- src/x.test.ts >/dev/null 2>&1; then
  echo "FAIL: todo 1138 - the local test file must not have been committed"
  fail=1
else
  echo "PASS: todo 1138 - the local test file remained untracked, as intended"
fi

# (iii) with no recent local test anywhere, a listed repo still refuses exactly like an
# unlisted one, and that refusal IS overridable with --force coverage-tests.
r57=$(new_listed_repo); tmp_dirs+=("$r57")
branch=$(git -C "$r57" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r57" rev-parse HEAD)
mkdir -p "$r57/src"
printf 'export const x = 1;\n' > "$r57/src/x.ts"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r57" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/x.ts only, no local test anywhere" -- src/x.ts 2>&1); rc=$?
check "no test file in the pathspec and no recent local test refuses exactly as an unlisted repo would (todo 1138)" \
  1 'coverage-tests-check.*REFUSED: pathspec changes non-test' '' "$out" "$rc"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r57" --expect-branch "$branch" --expect-sha "$sha" \
  --force coverage-tests -m "same, forced" -- src/x.ts 2>&1); rc=$?
check "that ordinary refusal IS overridable with --force coverage-tests in a local-only-tests repo (todo 1138)" \
  0 'OVERRIDDEN \(--force coverage-tests\)' 'REFUSED' "$out" "$rc"

# --- local-only-tests regression guard: an UNLISTED repo's untracked test file in the pathspec is
# never hard-refused - the new non-overridable refusal only applies to a repo on
# refs/local-only-tests.txt, unlisted repos behave exactly as before ---
r58=$(new_repo); tmp_dirs+=("$r58")
branch=$(git -C "$r58" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r58" rev-parse HEAD)
mkdir -p "$r58/src"
printf 'export const x = 1;\n' > "$r58/src/x.ts"
printf 'test x\n' > "$r58/src/x.test.ts"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r58" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/x.ts plus a brand-new test, UNLISTED repo" -- src/x.ts src/x.test.ts 2>&1); rc=$?
check "an unlisted repo's untracked test file in the pathspec is never hard-refused (todo 1138 regression guard)" \
  0 '\[commit\] committed' 'tests stay local' "$out" "$rc"

# --- an absolute pathspec entry classifies the same as its repo-relative form: the caller's raw
# string used to be tested as "$repo_root/$f", so "C:/.../f.txt" missed on disk and a modified
# file was reported deleted-unstaged and skipped by overlap/foreign-hunk checks ---
r59=$(new_repo); tmp_dirs+=("$r59")
printf 'one\n' > "$r59/abs.txt"
git -C "$r59" add abs.txt
git -C "$r59" commit -q -m "seed abs.txt"
branch=$(git -C "$r59" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r59" rev-parse HEAD)
printf 'two\n' > "$r59/abs.txt"
# The root comes from git, not mktemp: an 8.3 short TEMP (the GitHub runner's RUNNER~1) would
# otherwise give a path the script's long-form repo root can never prefix-match.
top59=$(git -C "$r59" rev-parse --show-toplevel)
if command -v cygpath >/dev/null 2>&1; then abs59=$(cygpath -m "$top59/abs.txt"); else abs59="$top59/abs.txt"; fi
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r59" --expect-branch "$branch" --expect-sha "$sha" \
  -m "modify abs.txt by absolute path" -- "$abs59" 2>&1); rc=$?
check "an absolute path to a modified file classifies live, relative in the output (todo 1192)" \
  0 '  - abs\.txt: live' 'deleted-unstaged' "$out" "$rc"
check "the absolute-path commit runs foreign-hunk-check against the file instead of skipping it (todo 1192)" \
  0 'foreign-hunk-check.*clean' 'nothing left to diff' "$out" "$rc"
if [ "$(git -C "$r59" rev-parse HEAD)" = "$sha" ]; then
  echo "FAIL: todo 1192 - the absolute-path commit did not land"
  fail=1
else
  echo "PASS: todo 1192 - the absolute-path commit landed"
fi

# --- --todo drops a todo path the repo git-ignores (.claude/todos/ in .git/info/exclude) instead
# of failing the whole commit on `git add` refusing it ---
r60=$(new_repo); tmp_dirs+=("$r60")
printf '.claude/todos/\n' >> "$r60/.git/info/exclude"
branch=$(git -C "$r60" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r60" rev-parse HEAD)
mkdir -p "$r60/.claude/todos/done"
printf 'ignored todo\n' > "$r60/.claude/todos/done/1169-ignored.md"
printf 'real change\n' > "$r60/real.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r60" --expect-branch "$branch" --expect-sha "$sha" \
  --todo 1169 -m "real.txt with an ignored todo" -- real.txt 2>&1); rc=$?
check "--todo skips a todo path the repo ignores, prints that it was skipped, and still commits (todo 1169)" \
  0 '1169-ignored\.md skipped as ignored' 'could not stage|ERROR' "$out" "$rc"
if git -C "$r60" show --stat --format= HEAD | grep -q 'real\.txt'; then
  echo "PASS: todo 1169 - real.txt landed in the commit"
else
  echo "FAIL: todo 1169 - real.txt did not land"
  fail=1
fi

# --- coverage-tests-check scan ordering and scope in a local-only-tests repo (todos 1200, 1220) ---
# 1200: --force coverage-tests already decides the outcome, so the local-test scan must not run
# (it printed "clean (local-only-tests repo ...)" first because the scan came before the force check).
r61=$(new_listed_repo); tmp_dirs+=("$r61")
branch=$(git -C "$r61" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r61" rev-parse HEAD)
mkdir -p "$r61/src"
printf 'export const x = 1;\n' > "$r61/src/x.ts"
printf 'test x\n' > "$r61/src/x.test.ts"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r61" --expect-branch "$branch" --expect-sha "$sha" \
  --force coverage-tests -m "forced, local test on disk" -- src/x.ts 2>&1); rc=$?
check "--force coverage-tests decides before the local-test scan runs (todo 1200)" \
  0 'OVERRIDDEN \(--force coverage-tests\)' 'local-only-tests repo:' "$out" "$rc"

# 1220: fresh files under dependency/build trees never satisfy the local-test condition.
r62=$(new_listed_repo); tmp_dirs+=("$r62")
printf 'node_modules/\n.dart_tool/\nbuild/\nvendor/\n' >> "$r62/.git/info/exclude"
branch=$(git -C "$r62" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r62" rev-parse HEAD)
mkdir -p "$r62/src" "$r62/node_modules/x/test" "$r62/.dart_tool/p/test" "$r62/build/test" "$r62/vendor/v/test"
printf 'export const x = 1;\n' > "$r62/src/x.ts"
printf 'dep\n' > "$r62/node_modules/x/test/a.js"
printf 'dep\n' > "$r62/.dart_tool/p/test/b.js"
printf 'dep\n' > "$r62/build/test/c.js"
printf 'dep\n' > "$r62/vendor/v/test/d.js"
printf 'dep\n' > "$r62/node_modules/x/e.test.js"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r62" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/x.ts, only dependency-tree tests exist" -- src/x.ts 2>&1); rc=$?
check "fresh test-path files under node_modules/.dart_tool/build/vendor do not satisfy the local-only check (todo 1220)" \
  1 'coverage-tests-check.*REFUSED: pathspec changes non-test' 'clean \(local-only-tests' "$out" "$rc"

# 1220: a real test listed in .git/info/exclude still satisfies it, even beside the dependency noise.
printf 'src/x.test.ts\n' >> "$r62/.git/info/exclude"
printf 'test x\n' > "$r62/src/x.test.ts"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r62" --expect-branch "$branch" --expect-sha "$sha" \
  -m "src/x.ts, an excluded real test exists" -- src/x.ts 2>&1); rc=$?
check "an excluded real test file still satisfies the local-only check beside dependency noise (todo 1220)" \
  0 'coverage-tests-check.*clean.*src/x\.test\.ts.*last 24h' 'REFUSED|node_modules' "$out" "$rc"

# --- a commit whose expanded path list outgrows one Windows command line (~32K characters) ---
# 220 new files with ~150 character names under a tracked directory expand to ~34K characters of
# argv, past what one git/bash call can take, so any call handed the whole list dies with
# "Argument list too long" and nothing commits.
new_big_dir_repo() {
  local d
  d=$(new_repo) || return 1
  mkdir -p "$d/gen"
  printf 'seed\n' > "$d/gen/seed.txt"
  git -C "$d" add gen/seed.txt
  git -C "$d" commit -q -m "seed gen"
  printf '%s' "$d"
}
r70=$(new_big_dir_repo); tmp_dirs+=("$r70")
branch=$(git -C "$r70" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r70" rev-parse HEAD)
pad=$(printf 'x%.0s' $(seq 1 140))
i=1
while [ "$i" -le 220 ]; do
  printf 'item %d\n' "$i" > "$r70/gen/f$(printf '%03d' "$i")_$pad.txt"
  i=$((i + 1))
done
printf 'edited\n' >> "$r70/README.md"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r70" --expect-branch "$branch" --expect-sha "$sha" \
  -m "220 long-named files" -- gen README.md 2>&1); rc=$?
check "a pathspec whose expansion exceeds the Windows command line still commits (todo 1161)" \
  0 '\[commit\] committed' 'Argument list too long|ERROR' "$out" "$rc"
if [ "$(git -C "$r70" ls-tree -r --name-only HEAD -- gen | wc -l | tr -d ' ')" = "221" ] && [ -z "$(git -C "$r70" status --porcelain)" ]; then
  echo "PASS: todo 1161 - all 221 files under gen/ landed and the tree is clean"
else
  echo "FAIL: todo 1161 - expected 221 files under gen/ in HEAD and a clean tree"
  git -C "$r70" status --porcelain | head -n 3
  fail=1
fi

# --- the same commit with the budget forced tiny, so the gate's path file, the chunked
# overlap/foreign-hunk runs and the batched untracked diffs all run on a small fixture ---
chunked_fixture() {
  local d
  d=$(new_repo) || return 1
  mkdir -p "$d/dd"
  { printf 'line %02d\n' $(seq 1 30); } > "$d/dd/shared.txt"
  git -C "$d" add dd/shared.txt
  git -C "$d" commit -q -m "seed dd"
  printf '%s' "$d"
}
fill_chunked_fixture() {
  local d="$1" n
  sed -i '2s/.*/line 02 MINE/' "$d/dd/shared.txt"
  sed -i '20s/.*/line 20 NOT-MINE/' "$d/dd/shared.txt"
  for n in $(seq 1 24); do printf 'new %d\n' "$n" > "$d/dd/new_$(printf '%02d' "$n").txt"; done
}
r71=$(chunked_fixture); tmp_dirs+=("$r71")
fill_chunked_fixture "$r71"
branch=$(git -C "$r71" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r71" rev-parse HEAD)
out=$(PREFILTER_ARGV_BUDGET=250 COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r71" --expect-branch "$branch" --expect-sha "$sha" \
  --own-range dd/shared.txt:2-2 -m "chunked, undeclared hunk" -- dd 2>&1); rc=$?
check "a foreign hunk is still refused when the checks run as several chunks (todo 1161)" \
  1 'foreign-hunk-check.*REFUSED' '' "$out" "$rc"
check "the chunked foreign-hunk refusal names the file and the undeclared hunk (todo 1161)" \
  1 'dd/shared\.txt: foreign-hunks-present' '' "$out" "$rc"
if [ "$(git -C "$r71" rev-parse HEAD)" = "$sha" ]; then
  echo "PASS: todo 1161 - the chunked refusal left HEAD untouched"
else
  echo "FAIL: todo 1161 - the chunked refusal must not have committed anything"
  fail=1
fi
out=$(PREFILTER_ARGV_BUDGET=250 COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r71" --expect-branch "$branch" --expect-sha "$sha" \
  --own-range dd/shared.txt:1-6,17-23 -m "chunked, both hunks declared" -- dd 2>&1); rc=$?
check "the same chunked commit lands once every hunk is declared (todo 1161)" \
  0 '\[commit\] committed' 'REFUSED|Argument list too long' "$out" "$rc"
if [ -z "$(git -C "$r71" status --porcelain)" ]; then
  echo "PASS: todo 1161 - chunked commit left a clean tree"
else
  echo "FAIL: todo 1161 - chunked commit left uncommitted paths"
  git -C "$r71" status --porcelain | head -n 3
  fail=1
fi

# A prefilter finding in one of many files is still reported through the gate's path file.
r72=$(chunked_fixture); tmp_dirs+=("$r72")
branch=$(git -C "$r72" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r72" rev-parse HEAD)
for n in $(seq 1 24); do printf 'new %d\n' "$n" > "$r72/dd/new_$(printf '%02d' "$n").txt"; done
printf 'dash \xe2\x80\x94 here\n' > "$r72/dd/new_13.txt"
out=$(PREFILTER_ARGV_BUDGET=250 COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r72" --expect-branch "$branch" --expect-sha "$sha" \
  -m "chunked, em dash in one file" -- dd 2>&1); rc=$?
check "an em dash in one of many files is refused by the gate fed through its path file (todo 1161)" \
  1 'prefilter-gate.*FLAGGED' '' "$out" "$rc"
check "the gate's finding names the flagged file and line (todo 1161)" \
  1 'dd/new_13\.txt:1' '' "$out" "$rc"

# An overlap hit against an unpushed commit still refuses when the overlap check runs as chunks.
r73=$(chunked_fixture); tmp_dirs+=("$r73")
bare73=$(mktemp -d) || { echo "FAIL: mktemp -d (bare73)"; exit 1; }
tmp_dirs+=("$bare73")
git init -q --bare "$bare73"
git -C "$r73" remote add origin "$bare73"
branch=$(git -C "$r73" rev-parse --abbrev-ref HEAD)
git -C "$r73" push -q -u origin "$branch"
sed -i '5s/.*/line 05 UNPUSHED/' "$r73/dd/shared.txt"
git -C "$r73" commit -q -am "unpushed change to line 5"
sha=$(git -C "$r73" rev-parse HEAD)
sed -i '5s/.*/line 05 WORKING TREE EDIT/' "$r73/dd/shared.txt"
for n in $(seq 1 24); do printf 'new %d\n' "$n" > "$r73/dd/new_$(printf '%02d' "$n").txt"; done
git -C "$r73" remote set-url origin "https://github.com/zirtue-corp/zng-app.git"
out=$(PREFILTER_ARGV_BUDGET=250 COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r73" --expect-branch "$branch" --expect-sha "$sha" \
  -m "chunked overlap" -- dd 2>&1); rc=$?
check "a client-repo overlap hit still refuses when overlap-check runs as chunks (todo 1161)" \
  1 'overlap-check.*REFUSED' '' "$out" "$rc"
check "the chunked overlap refusal names the overlapping hunk (todo 1161)" \
  1 'dd/shared\.txt:2-8 .*unpushed change to line 5' '' "$out" "$rc"

# A backslash-separated pathspec still lands in its directory, so a half-committed move named that
# way is refused, not waved through with the source deletion left behind.
r74=$(new_repo); tmp_dirs+=("$r74")
mkdir -p "$r74/src"
printf 'moved\n' > "$r74/src/old.txt"
git -C "$r74" add src/old.txt
git -C "$r74" commit -q -m "add old"
sha=$(git -C "$r74" rev-parse HEAD)
branch=$(git -C "$r74" rev-parse --abbrev-ref HEAD)
mv "$r74/src/old.txt" "$r74/src/new.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r74" --expect-branch "$branch" --expect-sha "$sha" \
  -m "half move" -- 'src\new.txt' 2>&1); rc=$?
check "a backslash pathspec still refuses a half-committed move in its directory" \
  1 'coverage-check\] REFUSED.*src/old\.txt' '\[commit\] committed' "$out" "$rc"

# --- a whole-file --own-range on a tracked multi-hunk file warns and lists the hunks, because a
# range covering every line makes the foreign-hunk check pass by definition ---
wf_fixture() {
  local d
  d=$(new_repo)
  printf 'line %02d\n' $(seq 1 30) > "$d/multi.txt"
  git -C "$d" add multi.txt
  git -C "$d" commit -q -m "seed multi.txt"
  sed -i '3s/.*/line 03 CHANGED/' "$d/multi.txt"
  sed -i '20s/.*/line 20 CHANGED/' "$d/multi.txt"
  printf '%s' "$d"
}
r75=$(wf_fixture); tmp_dirs+=("$r75")
branch=$(git -C "$r75" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r75" rev-parse HEAD)
out=$("$cp" -C "$r75" --expect-branch "$branch" --expect-sha "$sha" --own-range multi.txt:1-9999 \
  -m "whole-file claim" -- multi.txt 2>&1); rc=$?
check "a tracked 2-hunk file with --own-range 1-9999 prints the whole-file WARNING and still commits" \
  0 '\[own-range\] WARNING: multi\.txt claims the whole file; foreign hunks would pass as own\. Hunks:' '' "$out" "$rc"
check "the whole-file WARNING lists the first hunk header" \
  0 '@@ -1,6 \+1,6 @@' '' "$out" "$rc"
check "the whole-file WARNING lists the second hunk header" \
  0 '@@ -17,7 \+17,7 @@' '' "$out" "$rc"

r76=$(wf_fixture); tmp_dirs+=("$r76")
sha=$(git -C "$r76" rev-parse HEAD)
out=$("$cp" -C "$r76" --expect-branch "$branch" --expect-sha "$sha" --own-range multi.txt:1-6,17-23 \
  -m "exact ranges" -- multi.txt 2>&1); rc=$?
check "exact per-hunk --own-range prints no whole-file WARNING" \
  0 'caller-declared own-range 1-6,17-23' 'WARNING' "$out" "$rc"

# A range that starts at 1 and stops at the file's real last line is whole-file too, not just 1-9999.
r77=$(wf_fixture); tmp_dirs+=("$r77")
sha=$(git -C "$r77" rev-parse HEAD)
out=$("$cp" -C "$r77" --expect-branch "$branch" --expect-sha "$sha" --own-range multi.txt:1-30 \
  -m "whole-file exact length" -- multi.txt 2>&1); rc=$?
check "--own-range 1-<file line count> also prints the whole-file WARNING" \
  0 'multi\.txt claims the whole file' '' "$out" "$rc"

# A new untracked file is wholly the committer's, so a whole-file range on it stays silent.
r78=$(new_repo); tmp_dirs+=("$r78")
sha=$(git -C "$r78" rev-parse HEAD)
branch78=$(git -C "$r78" rev-parse --abbrev-ref HEAD)
printf 'line %02d\n' $(seq 1 30) > "$r78/fresh.txt"
out=$("$cp" -C "$r78" --expect-branch "$branch78" --expect-sha "$sha" --own-range fresh.txt:1-9999 \
  -m "new file" -- fresh.txt 2>&1); rc=$?
check "an untracked new file with a whole-file --own-range prints no WARNING" \
  0 'caller-declared own-range 1-9999' 'WARNING' "$out" "$rc"

# Negative: the warning is advisory only, so a genuinely foreign hunk outside a declared range
# is still refused by the foreign-hunk check.
r79=$(wf_fixture); tmp_dirs+=("$r79")
sha=$(git -C "$r79" rev-parse HEAD)
out=$("$cp" -C "$r79" --expect-branch "$branch" --expect-sha "$sha" --own-range multi.txt:1-6 \
  -m "partial claim" -- multi.txt 2>&1); rc=$?
check "a partial --own-range still refuses a hunk outside it, with no whole-file WARNING" \
  1 'foreign-hunk-check\] REFUSED' 'whole file' "$out" "$rc"

# --- symlinked skills path: ~/.claude-personal/skills is a symlink to ~/.claude/skills
# and has no refs/ or hooks/ beside it, so a logical $dir sent the local-only-tests lookup to files
# that do not exist and the repo was refused as "no test in the pathspec". The fake root below has
# the same shape: skills -> real skills dir, nothing else.
sym_root=$(mktemp -d); tmp_dirs+=("$sym_root")
# nativestrict makes MSYS create a real symlink instead of a silent copy; a copy would not
# reproduce the logical-path problem, so a failed link skips the case rather than passing it.
# The link target is normalized first, and the case runs only when `pwd -P` inside the link lands on
# that real directory. It also skips on the GitHub Windows runner (GITHUB_ACTIONS): there the test's
# own `pwd -P` resolves the link yet secret-scan.sh, started through prefilter-gate.sh, still sees the
# logical path (observed 2026-11-09, run 42612035735) and cannot find hooks/ beside the link. That is
# a runner quirk the local run does not reproduce, so the case stays a local-machine check.
real_skills=$(cd "$script_dir/.." && pwd -P)
if [ -z "${GITHUB_ACTIONS:-}" ] \
   && MSYS=winsymlinks:nativestrict ln -s "$real_skills" "$sym_root/skills" 2>/dev/null && [ -L "$sym_root/skills" ] \
   && [ "$(cd "$sym_root/skills" && pwd -P)" = "$real_skills" ]; then
  r90=$(new_listed_repo); tmp_dirs+=("$r90")
  branch=$(git -C "$r90" rev-parse --abbrev-ref HEAD)
  sha=$(git -C "$r90" rev-parse HEAD)
  mkdir -p "$r90/src"
  printf 'export const x = 1;\n' > "$r90/src/x.ts"
  printf 'test x\n' > "$r90/src/x.test.ts"
  out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" bash "$sym_root/skills/commit/commit-pathspec.sh" -C "$r90" \
    --expect-branch "$branch" --expect-sha "$sha" \
    -m "src/x.ts only, called through a symlinked skills dir" -- src/x.ts 2>&1); rc=$?
  check "a local-only-tests repo gets the same verdict when the script is called through a symlinked skills dir (todo 1309)" \
    0 'coverage-tests-check.*clean.*local-only-tests repo' 'REFUSED' "$out" "$rc"
else
  echo "SKIP: todo 1309 - cannot create a native symlink that pwd -P resolves here"
fi

# --- a mode change only the index holds: with core.fileMode=false, `git commit -- <path>`
# rebuilds the entry from HEAD's mode, so `update-index --chmod=+x` was dropped and the file
# shipped as 100644. The fixture uses a .txt so the test-coverage check stays out of the way.
r91=$(new_repo); tmp_dirs+=("$r91")
git -C "$r91" config core.fileMode false
printf 'run\n' > "$r91/tool.txt"
printf 'keep\n' > "$r91/plain.txt"
git -C "$r91" add tool.txt plain.txt
git -C "$r91" commit -q -m "add tool"
printf 'run v2\n' > "$r91/tool.txt"
git -C "$r91" update-index --chmod=+x -- tool.txt
branch=$(git -C "$r91" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r91" rev-parse HEAD)
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r91" --expect-branch "$branch" --expect-sha "$sha" \
  -m "tool.txt content plus exec bit" -- tool.txt 2>&1); rc=$?
check "a pathspec commit keeps a staged chmod +x under core.fileMode=false (todo 1324)" \
  0 'staged mode change.*tool\.txt' 'ERROR|REFUSED' "$out" "$rc"
mode=$(git -C "$r91" ls-tree HEAD -- tool.txt | cut -d' ' -f1)
if [ "$mode" = 100755 ]; then
  echo "PASS: todo 1324 - HEAD holds tool.txt at 100755"
else
  echo "FAIL: todo 1324 - HEAD holds tool.txt at $mode, want 100755"
  fail=1
fi
if [ "$(git -C "$r91" show HEAD:tool.txt)" = "run v2" ]; then
  echo "PASS: todo 1324 - the content change rode along with the mode"
else
  echo "FAIL: todo 1324 - tool.txt content in HEAD is not the working-tree content"
  fail=1
fi
if [ -z "$(git -C "$r91" status --porcelain --untracked-files=no)" ] && [ "$(git -C "$r91" ls-files -s -- plain.txt | cut -d' ' -f1)" = 100644 ]; then
  echo "PASS: todo 1324 - real index matches HEAD afterwards and an unrelated file kept 100644"
else
  echo "FAIL: todo 1324 - leftover status: $(git -C "$r91" status --porcelain)"
  fail=1
fi
# Removing the bit works the same way: a path HEAD holds as 100755 and the index restages as 100644.
git -C "$r91" update-index --chmod=-x -- tool.txt
printf 'run v3\n' > "$r91/tool.txt"
sha=$(git -C "$r91" rev-parse HEAD)
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$r91" --expect-branch "$branch" --expect-sha "$sha" \
  -m "tool.txt drops the exec bit" -- tool.txt 2>&1); rc=$?
mode=$(git -C "$r91" ls-tree HEAD -- tool.txt | cut -d' ' -f1)
check "a staged chmod -x is kept too (todo 1324)" 0 'staged mode change' 'ERROR|REFUSED' "$out" "$rc"
if [ "$mode" = 100644 ]; then
  echo "PASS: todo 1324 - HEAD holds tool.txt back at 100644"
else
  echo "FAIL: todo 1324 - HEAD holds tool.txt at $mode, want 100644"
  fail=1
fi

# git reads core.fileMode as a bool, so `False`, `0`, `no` and `off` all mean false; a raw
# string compare against "false" skipped the fix for every spelling but the lowercase one.
for spelling in False 0 no off; do
  rs=$(new_repo); tmp_dirs+=("$rs")
  git -C "$rs" config core.fileMode "$spelling"
  printf 'run\n' > "$rs/tool.txt"
  git -C "$rs" add tool.txt
  git -C "$rs" commit -q -m "add tool"
  printf 'run v2\n' > "$rs/tool.txt"
  git -C "$rs" update-index --chmod=+x -- tool.txt
  branch=$(git -C "$rs" rev-parse --abbrev-ref HEAD)
  sha=$(git -C "$rs" rev-parse HEAD)
  out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$solo_marker_dir" "$cp" -C "$rs" --expect-branch "$branch" --expect-sha "$sha" \
    -m "tool.txt content plus exec bit" -- tool.txt 2>&1); rc=$?
  mode=$(git -C "$rs" ls-tree HEAD -- tool.txt | cut -d' ' -f1)
  if [ "$rc" -eq 0 ] && [ "$mode" = 100755 ]; then
    echo "PASS: core.fileMode=$spelling keeps a staged chmod +x"
  else
    echo "FAIL: core.fileMode=$spelling left tool.txt at $mode (rc=$rc), want 100755"
    fail=1
  fi
done

# --- a Rust `*_tests.rs` sibling counts as a test file: the parent pulls it in with
# `#[cfg(test)] #[path = "idle_tests.rs"] mod tests;`, so a pathspec can list the sibling and its
# source without any `*_test.*` name and without the parent's own cfg(test) line ---
r92=$(new_repo); tmp_dirs+=("$r92")
mkdir -p "$r92/src"
printf 'pub fn idle() -> bool {\n    true\n}\n' > "$r92/src/idle.rs"
printf 'use super::*;\n\nfn idle_is_true() {\n    assert!(idle());\n}\n' > "$r92/src/idle_tests.rs"
branch=$(git -C "$r92" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r92" rev-parse HEAD)
out=$("$cp" -C "$r92" --expect-branch "$branch" --expect-sha "$sha" -m "idle plus its tests sibling" -- src/idle.rs src/idle_tests.rs 2>&1); rc=$?
check "a pathspec with a *_tests.rs sibling passes the coverage-tests check without --force (todo 1349)" \
  0 'coverage-tests-check\] clean' 'REFUSED|OVERRIDDEN' "$out" "$rc"
printf 'use super::*;\n\nfn idle_stays_true() {\n    assert!(idle());\n}\n' > "$r92/src/idle_tests.rs"
sha=$(git -C "$r92" rev-parse HEAD)
out=$("$cp" -C "$r92" --expect-branch "$branch" --expect-sha "$sha" -m "tests sibling alone" -- src/idle_tests.rs 2>&1); rc=$?
check "a *_tests.rs sibling listed on its own is not refused as an untested source file (todo 1349)" \
  0 'coverage-tests-check\] clean' 'REFUSED|OVERRIDDEN' "$out" "$rc"
# The pattern must stay a basename match: a source file that merely contains "tests" is still source.
r93=$(new_repo); tmp_dirs+=("$r93")
printf 'pub fn attests() {}\n' > "$r93/attests.rs"
branch=$(git -C "$r93" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r93" rev-parse HEAD)
out=$("$cp" -C "$r93" --expect-branch "$branch" --expect-sha "$sha" -m "plain source" -- attests.rs 2>&1); rc=$?
check "attests.rs is still a source file that needs a test (todo 1349)" \
  1 'coverage-tests-check\] REFUSED' '' "$out" "$rc"

# --- a new file at the old path of a staged `git mv` is committed with the rename, never left
# untracked behind a "committed" exit 0: the vacated path used to classify as
# index-removed, so only the removal landed and every importer of the path broke at HEAD ---
r94=$(new_repo); tmp_dirs+=("$r94")
printf 'old queries\nline2\nline3\n' > "$r94/queries.txt"
git -C "$r94" add queries.txt
git -C "$r94" commit -q -m "seed queries"
git -C "$r94" mv queries.txt data.txt
printf 'brand new queries\n' > "$r94/queries.txt"
branch=$(git -C "$r94" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r94" rev-parse HEAD)
out=$("$cp" -C "$r94" --expect-branch "$branch" --expect-sha "$sha" -m "move queries to data, new queries" -- queries.txt data.txt 2>&1); rc=$?
check "a new file at a staged git mv source path commits with the rename (todo 1368)" \
  0 'queries\.txt: untracked .*replacement' 'REFUSED|ERROR|queries\.txt: index-removed' "$out" "$rc"
if [ -z "$(git -C "$r94" status --porcelain)" ]; then
  echo "PASS: todo 1368 - nothing is left untracked or dirty after the commit"
else
  echo "FAIL: todo 1368 - leftover status: $(git -C "$r94" status --porcelain)"
  fail=1
fi
if [ "$(git -C "$r94" show HEAD:queries.txt 2>/dev/null)" = "brand new queries" ] && [ "$(git -C "$r94" show HEAD:data.txt 2>/dev/null | head -n1)" = "old queries" ]; then
  echo "PASS: todo 1368 - HEAD holds the new file at the old path and the moved file at the new one"
else
  echo "FAIL: todo 1368 - HEAD tree is wrong: $(git -C "$r94" ls-tree -r HEAD --name-only | tr '\n' ' ')"
  fail=1
fi

# A bare `git rm --cached` (working copy still equal to HEAD) stays an untrack, not a re-add.
r95=$(new_repo); tmp_dirs+=("$r95")
printf 'keep on disk\n' > "$r95/untrack.txt"
git -C "$r95" add untrack.txt
git -C "$r95" commit -q -m "seed untrack"
git -C "$r95" rm -q --cached untrack.txt
branch=$(git -C "$r95" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r95" rev-parse HEAD)
out=$("$cp" -C "$r95" --expect-branch "$branch" --expect-sha "$sha" -m "untrack untrack.txt" -- untrack.txt 2>&1); rc=$?
check "an unchanged git rm --cached path is still an untrack (todo 1368)" \
  0 'untrack\.txt: index-removed' 'REFUSED|ERROR' "$out" "$rc"
if git -C "$r95" ls-files --error-unmatch -- untrack.txt >/dev/null 2>&1; then
  echo "FAIL: todo 1368 - untrack.txt is tracked again after the untrack commit"
  fail=1
else
  echo "PASS: todo 1368 - untrack.txt stays untracked after the untrack commit"
fi

# An untrack whose file was also edited is ambiguous (the same shape as a replacement, minus the
# staged rename): the script refuses instead of re-adding the path and silently undoing the untrack.
r99=$(new_repo); tmp_dirs+=("$r99")
printf 'tracked once\n' > "$r99/edited.txt"
git -C "$r99" add edited.txt
git -C "$r99" commit -q -m "seed edited"
git -C "$r99" rm -q --cached edited.txt
printf 'tracked once, then edited\n' > "$r99/edited.txt"
branch=$(git -C "$r99" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r99" rev-parse HEAD)
out=$("$cp" -C "$r99" --expect-branch "$branch" --expect-sha "$sha" -m "untrack and edit" -- edited.txt 2>&1); rc=$?
check "an edited git rm --cached path is refused as ambiguous, never re-added (todo 1368)" \
  1 'REFUSED: edited\.txt is absent from the index' 'committed' "$out" "$rc"
if [ "$(git -C "$r99" rev-parse HEAD)" = "$sha" ]; then
  echo "PASS: todo 1368 - the ambiguous path left HEAD untouched"
else
  echo "FAIL: todo 1368 - the ambiguous path still produced a commit"
  fail=1
fi

# An untrack of an edited file next to an UNRELATED staged near-copy: git's rename detection pairs the
# removal with the new file, but the new file is not in the pathspec, so no replacement is declared and
# the path stays ambiguous (todo 1407). Re-adding it would silently undo the untrack.
r1407=$(new_repo); tmp_dirs+=("$r1407")
printf 'line a\nline b\nline c\nline d\nline e\n' > "$r1407/f.txt"
git -C "$r1407" add f.txt
git -C "$r1407" commit -q -m "seed f"
git -C "$r1407" rm -q --cached f.txt
printf 'line a\nline b\nline c\nline d\nline e\n' > "$r1407/g.txt"
git -C "$r1407" add g.txt
printf 'line a\nline b\nline c\nline d\nline e EDITED\n' > "$r1407/f.txt"
branch=$(git -C "$r1407" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r1407" rev-parse HEAD)
out=$("$cp" -C "$r1407" --expect-branch "$branch" --expect-sha "$sha" -m "untrack and edit f" -- f.txt 2>&1); rc=$?
check "an edited untrack next to an unrelated staged near-copy is refused, not read as a rename (todo 1407)" \
  1 'REFUSED: f\.txt is absent from the index' 'committed' "$out" "$rc"
if [ "$(git -C "$r1407" rev-parse HEAD)" = "$sha" ]; then
  echo "PASS: todo 1407 - the ambiguous path left HEAD untouched"
else
  echo "FAIL: todo 1407 - the ambiguous path still produced a commit"
  fail=1
fi

# --- the root commit of a freshly initialised repo: HEAD is unborn, so the branch comes from the
# symbolic ref, `--expect-sha none` is the HEAD guard's sentinel, and the history-based checks are
# skipped ---
new_unborn_repo() {
  local d
  d=$(mktemp -d) || { echo "FAIL: mktemp -d"; exit 1; }
  git -C "$d" init -q -b main
  git -C "$d" config user.email "test@example.com"
  git -C "$d" config user.name "test"
  git -C "$d" config core.autocrlf false
  printf '%s' "$d"
}
r96=$(new_unborn_repo); tmp_dirs+=("$r96")
mkdir -p "$r96/docs"
printf 'scaffold readme\n' > "$r96/README.md"
printf 'one\ntwo\n' > "$r96/docs/notes.txt"
out=$("$cp" -C "$r96" --expect-branch main --expect-sha none -m "root commit" -- README.md docs 2>&1); rc=$?
check "the root commit of an unborn repo goes through with --expect-sha none (todo 1370)" \
  0 'overlap-check\] skipped \(unborn' 'REFUSED|ERROR' "$out" "$rc"
if [ "$(git -C "$r96" rev-list --count HEAD 2>/dev/null)" = 1 ] && [ "$(git -C "$r96" ls-tree -r HEAD --name-only | tr '\n' ' ')" = "README.md docs/notes.txt " ]; then
  echo "PASS: todo 1370 - the root commit holds exactly the named paths"
else
  echo "FAIL: todo 1370 - HEAD after the root commit: $(git -C "$r96" log --oneline 2>&1 | head -n3) / $(git -C "$r96" ls-tree -r HEAD --name-only 2>&1 | tr '\n' ' ')"
  fail=1
fi
last_line=$(printf '%s' "$out" | tail -n1)
if [ "$last_line" = "$(git -C "$r96" rev-parse HEAD 2>/dev/null)" ]; then
  echo "PASS: todo 1370 - the last line is the new root sha"
else
  echo "FAIL: todo 1370 - last line ($last_line) is not the root sha"
  fail=1
fi

# A wrong branch name is still refused on an unborn HEAD (the guard compares the symbolic ref).
r97=$(new_unborn_repo); tmp_dirs+=("$r97")
printf 'x\n' > "$r97/a.txt"
out=$("$cp" -C "$r97" --expect-branch develop --expect-sha none -m "root" -- a.txt 2>&1); rc=$?
check "an unborn branch is still checked against --expect-branch (todo 1370)" \
  1 'branch-guard\] REFUSED: expected develop, HEAD is on main' '' "$out" "$rc"
if git -C "$r97" rev-parse --verify -q HEAD >/dev/null 2>&1; then
  echo "FAIL: todo 1370 - a refused root commit still created a commit"
  fail=1
else
  echo "PASS: todo 1370 - the refused root commit created nothing"
fi

# A real sha cannot match an unborn HEAD, and `none` cannot match a branch that has commits.
out=$("$cp" -C "$r97" --expect-branch main --expect-sha 0123456789abcdef0123456789abcdef01234567 -m "root" -- a.txt 2>&1); rc=$?
check "a sha against an unborn HEAD is a head-guard refusal (todo 1370)" \
  1 'head-guard\] REFUSED: expected 0123456789abcdef0123456789abcdef01234567, HEAD is now none' '' "$out" "$rc"
r98=$(new_repo); tmp_dirs+=("$r98")
printf 'more\n' > "$r98/more.txt"
branch=$(git -C "$r98" rev-parse --abbrev-ref HEAD)
out=$("$cp" -C "$r98" --expect-branch "$branch" --expect-sha none -m "not a root" -- more.txt 2>&1); rc=$?
check "--expect-sha none against a branch that has commits is a head-guard refusal (todo 1370)" \
  1 'head-guard\] REFUSED: expected none' '' "$out" "$rc"

# --- --own-files: an orchestrator committing its builders' files declares them in one flag; the
# claim is trusted past the 2-marker UNVERIFIED gate but printed as DECLARED, NOT VERIFIED so the
# commit report cannot pass it off as checked (todo pc-1364) ---
of_fixture() {
  local d
  d=$(new_repo)
  printf 'line %02d\n' $(seq 1 30) > "$d/multi.txt"
  git -C "$d" add multi.txt
  git -C "$d" commit -q -m "seed multi.txt"
  awk 'NR==3{print "line 03 CHANGED"; next} NR==20{print "line 20 CHANGED"; next} {print}' "$d/multi.txt" > "$d/multi.tmp"
  mv "$d/multi.tmp" "$d/multi.txt"
  printf '%s' "$d"
}
r120=$(of_fixture); tmp_dirs+=("$r120")
branch=$(git -C "$r120" rev-parse --abbrev-ref HEAD)
sha=$(git -C "$r120" rev-parse HEAD)
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r120" --expect-branch "$branch" --expect-sha "$sha" \
  --own-files multi.txt -m "builders' file" -- multi.txt 2>&1); rc=$?
check "--own-files commits a 2-hunk file under 2+ live markers" \
  0 '\[commit\] committed' 'REFUSED' "$out" "$rc"
check "--own-files prints the declared-not-verified line naming the file" \
  0 '\[own-files\] DECLARED, NOT VERIFIED: multi\.txt' '' "$out" "$rc"
check "--own-files marks the derivation note as declared" \
  0 'multi\.txt: auto-derived own-range 1-6,17-23, DECLARED own via --own-files' 'UNVERIFIED' "$out" "$rc"

# A file NOT named in --own-files keeps the UNVERIFIED refusal, so the flag is per file.
r121=$(of_fixture); tmp_dirs+=("$r121")
printf 'x\n' > "$r121/other.txt"
git -C "$r121" add other.txt
git -C "$r121" commit -q -m "seed other"
sha=$(git -C "$r121" rev-parse HEAD)
printf 'y\n' >> "$r121/other.txt"
out=$(COMMIT_PATHSPEC_SESSION_MARKER_DIR="$multi_marker_dir" "$cp" -C "$r121" --expect-branch "$branch" --expect-sha "$sha" \
  --own-files other.txt -m "only other declared" -- multi.txt 2>&1); rc=$?
check "--own-files naming another file does not unlock this file" \
  1 'foreign-hunk-check.*UNVERIFIED' '\[own-files\]' "$out" "$rc"

if [ "$fail" -eq 0 ]; then
  echo "ALL PASS"
else
  echo "SOME FAILED"
fi
exit "$fail"
