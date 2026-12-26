#!/usr/bin/env bash
# Scripts /commit step 8's fixed per-commit chain (todo 964) so an orchestrator stops
# hand-composing it: prefilter gate, branch guard, HEAD guard, overlap-check, foreign-hunk-check
# (own-ranges auto-derived from `git diff HEAD` when --own-range is omitted, gated on
# session-marker liveness - todo 924 REOPENED/933, the same per-hunk arithmetic SKILL.md step 8
# describes doing by eye), staged-pathspec coverage check, the commit, then `git rev-parse HEAD`
# on its own last line.
#
# This script ADVISES AND VERIFIES, it never DECIDES: every check that SKILL.md step 8 treats as
# a judgement call (an overlap hit, a foreign hunk, a possible half-committed move, a moved HEAD)
# stops the run by default and prints exactly what a human/orchestrator needs to decide. Once
# decided, rerun with the matching --force <check> to proceed past THAT check only - branch-guard
# and the prefilter gate accept no override, matching step 8's own "never bypass" wording.
#
# Usage:
#   commit-pathspec.sh [-C|--repo <repo>] --expect-branch <b> --expect-sha <sha>
#     [--own <sha,sha,...>] [--own-since <sha>] [--own-range <file>:<a>-<b>[,<a>-<b>...]]...
#     [--own-files <file>[,<file>...]]...
#     [--force <check>[,<check>...]] [--todo <id>]... -m <message> [-m <body>]... -- <file> [<file> ...]
#
# --todo <id> (repeatable, todo 1105): appends that todo's archive-move paths to the pathspec
# itself, so a caller closing a backlog item names the id once instead of hand-globbing
# complete-todo.ps1's own output - `.claude/todos/done/<id>-*.md` when that file exists on disk,
# and `.claude/todos/<id>-*.md` when git still tracks it (an untracked, peer-filed todo has no
# source half to name, so only the done/ file is added). `--` may be given with zero explicit
# files when --todo alone supplies the whole pathspec. <id> is the device-prefixed form
# (`pc-1407`, any padding) or a bare number, resolved by hooks/_todo_ids.py exactly as the
# PowerShell scripts do (this device's label first, else a unique other label, else an error);
# a legacy bare-numeric filename still matches as label pc.
#
# --own-range is OPTIONAL per file: when a file has no explicit range, this script derives it
# from the file's own current `@@` hunk headers (the same "1-9999" assumption step 8 already made
# implicitly, now stated on its own printed line instead of typed by hand). A caller-declared
# --own-range is ALWAYS trusted, single session or not.
#
# An auto-derived range for a file that already existed at HEAD is trustworthy only when this
# session is alone in the checkout: `hooks/.session-markers/` holds one marker per live Claude
# session sharing this checkout (see the session_marker_dir block below for the exact liveness
# rule reused from `hooks/write-session-marker.ps1`), and one live marker (or zero) means every
# current hunk really is this session's own. With two or more, a peer may hold uncommitted lines
# in that same file and an auto-derived range proves nothing (todo 924 REOPENED: the check would
# just read back the exact set it was handed) - the foreign-hunk-check step then refuses by
# default instead of printing `clean`, same as any other judgement call below, and needs either a
# declared --own-range or --force foreign-hunk to proceed. A brand-new (untracked) file's
# auto-derived range stays trusted regardless of session count: it has no HEAD baseline, so there
# is no pre-existing structure for a peer's lines to hide inside, and forcing a range declaration
# on every new file in an almost-always-multi-session checkout would make the common case (all
# new files, todo 924's own Notes) constantly require --force for no real safety gain.
#
# --own-since <sha> resolves to `git log --format=%H <sha>..HEAD` and merges that sha list into
# --own (todo 978) - the retyped `git log --format=%H <session-start>..HEAD` substitution every
# caller previously rebuilt by hand before each call. It ALSO changes the foreign-hunk-check
# baseline for every file that has no explicit --own-range: the auto-derive diffs against <sha>
# instead of HEAD, so the derived range covers everything this session's own commits (sha..HEAD)
# plus its current working-tree changes to that file, not only the currently-uncommitted delta.
# That range is TRUSTED regardless of live session-marker count, the same as a caller-declared
# --own-range, because it traces to a concrete, git-verifiable commit list (git answered "what did
# sha..HEAD touch", not "what is currently sitting uncommitted") rather than the assumption the
# marker gate exists to police in the first place: that whatever is uncommitted right now must be
# this session's own. A file that also has an explicit --own-range keeps using that declared
# range instead - --own-since only fills the gap for files that would otherwise fall back to the
# HEAD-relative auto-derive.
#
# A repo's root commit (HEAD unborn, `git init` just ran): the branch guard compares the symbolic ref
# name, `--expect-sha none` is the HEAD guard's sentinel (it refuses on a branch that has commits,
# and a real sha refuses on an unborn one), and overlap-check and foreign-hunk-check are skipped
# since there is no history to read. A staged mode change cannot ride a root commit (exit 2).
#
# --force values: head-guard, overlap, foreign-hunk, coverage, coverage-tests. Never: branch-guard,
# prefilter.
#
# Exit 0: committed, full sha printed on the last line. Exit 1: a check refused (nothing
# committed) - the printed verdict says what to decide. Exit 2: could not run (bad args/repo/git
# failure) - not a finding to act on, fix and rerun.
set -uo pipefail

# Suppresses only the "LF will be replaced by CRLF" / "CRLF will be replaced by LF" class of
# warning (todo 1115): core.safecrlf's default "warn" still runs the same conversion, it just
# prints first - every diff this script or a child script (prefilter-gate.sh and whatever it
# forwards to) takes against a tracked file re-triggers it once per file in an autocrlf repo,
# flooding real output and tempting a caller into a forbidden pipe/filter to read past it.
# core.safecrlf=false never turns a prior success into a failure (unlike =true, which can),
# so this cannot change any exit code - only the warning text disappears. Exported as GIT_CONFIG_*
# rather than a per-call `-c` flag so a child bash script's OWN git calls (em-dash.sh, secret-
# scan.sh, comment-tense.sh - none of which this script owns or invokes via
# `git -c`) inherit the same suppression through the environment.
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0=core.safecrlf
export GIT_CONFIG_VALUE_0=false

# pwd -P: skills/ is also reachable through the ~/.claude-personal symlink, which has no hooks/
# or refs/ of its own, so a logical path would send every ../../ lookup below to a missing file.
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

# Windows caps one command line near 32K characters, and a commit of a few hundred generated files
# names more paths than that. Every external call below that receives the whole path list either
# stays on argv while it fits under PREFILTER_ARGV_BUDGET characters or moves the list through a
# file (git's --pathspec-from-file, the gate's --paths-from-file) or into argv-sized chunks. The
# env override lets a test force those paths with a handful of files. _argv-budget.sh, not
# _prefilter-lib.sh, because the lib's global `repo` and git_c would clash with this script's own.
. "$dir/_argv-budget.sh" || { printf 'ERROR: missing argv-budget helper: %s/_argv-budget.sh\n' "$dir"; exit 2; }

# Scratch files for the path lists above; removed on any exit.
work_dir=$(mktemp -d) || { printf 'ERROR: could not create a scratch directory\n'; exit 2; }
trap 'rm -rf "$work_dir"' EXIT

# dirname/basename without a process per call: coverage and test-path checks visit every pathspec
# file, and a fork each made a 1000-file commit spend minutes there. Results land in SP_DIR and
# SP_BASE; they match MSYS dirname/basename for the repo-relative paths this script handles,
# which treat a backslash as a separator too (`src\new.txt` is in `src`).
split_path() {
  local p="${1//\\//}"
  while [ "${#p}" -gt 1 ] && [ "${p%/}" != "$p" ]; do p="${p%/}"; done
  if [ "$p" = "/" ]; then SP_DIR=/; SP_BASE=/; return; fi
  SP_BASE="${p##*/}"
  case "$p" in
    */*)
      SP_DIR="${p%/*}"
      while [ "${#SP_DIR}" -gt 1 ] && [ "${SP_DIR%/}" != "$SP_DIR" ]; do SP_DIR="${SP_DIR%/}"; done
      [ -n "$SP_DIR" ] || SP_DIR=/ ;;
    *) SP_DIR=. ;;
  esac
}

repo_in=""
expect_branch=""
expect_sha=""
own_shas=""
own_since=""
declare -A explicit_ranges
# --own-files: the caller's DECLARED claim that every hunk in these files was written by this
# session's own subagents (an orchestrator committing its builders' work). Nothing can verify it
# (no record says which session touched a file), so it is printed as declared, never as verified.
own_files_raw=""
force_list=""
messages=()
todo_ids=()
files=()

while [ $# -gt 0 ]; do
  case "$1" in
    -C|--repo) repo_in="${2:-}"; shift 2 ;;
    --expect-branch) expect_branch="${2:-}"; shift 2 ;;
    --expect-sha) expect_sha="${2:-}"; shift 2 ;;
    --own) own_shas="${2:-}"; shift 2 ;;
    --own-since) own_since="${2:-}"; shift 2 ;;
    --own-files) own_files_raw="${own_files_raw:+$own_files_raw,}${2:-}"; shift 2 ;;
    --own-range)
      spec="${2:-}"; shift 2
      key="${spec%%:*}"
      explicit_ranges["$key"]+="${spec#*:},"
      ;;
    # Appended, not assigned (todo 1053): a repeated --force flag is how a caller naturally
    # writes "override these two checks", and an assignment here silently dropped every
    # earlier one, honouring only the last --force actually typed.
    --force) force_list="${force_list:+$force_list,}${2:-}"; shift 2 ;;
    # Appended, not assigned (todo 1109): a repeated -m is the natural way to pass a subject
    # plus body paragraphs, the way `git commit -m A -m B` does - an assignment here silently
    # dropped every -m but the last, landing the BODY text as the commit's subject line.
    -m|--message) messages+=("${2:-}"); shift 2 ;;
    --todo) todo_ids+=("${2:-}"); shift 2 ;;
    --) shift; files=("$@"); break ;;
    *) printf 'ERROR: unknown argument %s\n' "$1"; exit 2 ;;
  esac
done

# The files-non-empty half of this check runs further down (after --todo resolution): a
# --todo-only call legitimately has zero explicit files at parse time, filling the pathspec
# entirely from the ids' own archive paths.
if [ -z "$expect_branch" ] || [ -z "$expect_sha" ] || [ -z "$(printf '%s' "${messages[@]}" | tr -d '[:space:]')" ]; then
  printf 'ERROR: --expect-branch, --expect-sha and -m are all required\n'
  exit 2
fi

# --- AI attribution refusal - checked first, before the prefilter gate or any repo
# work, so a refusal is cheap; never overridable, matching /commit SKILL.md's "never add
# Co-authored-by: Claude or any AI attribution" with no exception. A trailer line is matched
# case-insensitively at the start of a line so a prose mention ("FIX: Player Claude listener")
# never matches; the "generated with" line has no anchor since that phrase is never legitimate
# mid-sentence prose.
for m in "${messages[@]}"; do
  while IFS= read -r line; do
    [ -z "$line" ] && continue
    if printf '%s' "$line" | grep -qiE '^co-authored-by:.*(claude|anthropic)'; then
      printf 'REFUSED: commit message carries an AI attribution trailer, never allowed - matched line: %s\n' "$line"
      exit 1
    fi
    if printf '%s' "$line" | grep -qiE 'generated with \[?claude code'; then
      printf 'REFUSED: commit message carries an AI attribution line, never allowed - matched line: %s\n' "$line"
      exit 1
    fi
  done <<<"$m"
done

if [ -n "$force_list" ]; then
  IFS=',' read -r -a force_arr <<<"$force_list"
  normalized_force=()
  for c in "${force_arr[@]}"; do
    # overlap-check is accepted as an alias for overlap (todo 1076): it is the exact label
    # the overlap-check REFUSED message itself prints, and typing that back verbatim was the
    # second failed call the todo measured.
    [ "$c" = "overlap-check" ] && c=overlap
    case "$c" in
      head-guard|overlap|foreign-hunk|coverage|coverage-tests) normalized_force+=("$c") ;;
      branch-guard|prefilter|prefilter-gate)
        printf 'ERROR: --force %s is never accepted - branch-guard and the prefilter gate are not overridable\n' "$c"
        exit 2 ;;
      *)
        printf 'ERROR: unknown --force check name %s (valid: head-guard, overlap, foreign-hunk, coverage, coverage-tests)\n' "$c"
        exit 2 ;;
    esac
  done
  force_list=$(IFS=,; echo "${normalized_force[*]}")
fi
has_force() { [[ ",$force_list," == *",$1,"* ]]; }

repo_check="${repo_in:-.}"
if ! git -C "$repo_check" rev-parse --show-toplevel >/dev/null 2>&1; then
  printf 'ERROR: %s is not a git repository\n' "$repo_check"
  exit 2
fi
repo_root=$(git -C "$repo_check" rev-parse --show-toplevel)
git_c() { git -C "$repo_root" "$@"; }

# A freshly initialised repo has a branch name but no commit: HEAD does not resolve, so every
# HEAD-relative read below falls back to the empty tree and the guards take the sentinel
# `--expect-sha none` (a repo's own root commit is otherwise impossible to script).
head_unborn=0
head_ref=HEAD
if ! git_c rev-parse --verify -q HEAD >/dev/null 2>&1; then
  head_unborn=1
  head_ref=$(git_c hash-object -t tree /dev/null 2>/dev/null) || {
    printf 'ERROR: HEAD does not resolve and the empty tree could not be computed\n'
    exit 2
  }
fi

# Every later check tests "$repo_root/$f" and hands $f to git as a repo-relative pathspec, so a
# caller's absolute path ("C:/.../f.txt", "/c/.../f.txt", backslashes) is rewritten to the
# repo-relative form once, here, before any classification. Without it the on-disk test missed
# and a modified file was reported deleted-unstaged. cygpath (Git for Windows) folds the msys,
# drive-letter and backslash spellings into the same mixed form `git rev-parse --show-toplevel`
# prints; the prefix compare is case-insensitive because Windows drive letters and directories are.
# A path outside the repo is left untouched so the existing "unknown" error still names it.
to_repo_relative() {
  local f="$1" abs root
  case "$f" in
    /*|[A-Za-z]:[/\\]*) ;;
    *) printf '%s' "$f"; return ;;
  esac
  abs="$f"
  if command -v cygpath >/dev/null 2>&1; then abs=$(cygpath -m -- "$f" 2>/dev/null) || abs="$f"; fi
  root="${repo_root%/}"
  if [ "${abs,,}" = "${root,,}" ]; then printf '.'; return; fi
  if [[ "${abs,,}" == "${root,,}/"* ]]; then
    printf '%s' "${abs:$(( ${#root} + 1 ))}"
  else
    printf '%s' "$f"
  fi
}
normalized_files=()
for f in "${files[@]}"; do normalized_files+=("$(to_repo_relative "$f")"); done
files=("${normalized_files[@]+"${normalized_files[@]}"}")
# --own-range keys are the caller's spelling of the same paths, so they follow the same rewrite.
declare -A normalized_ranges
for k in "${!explicit_ranges[@]}"; do
  normalized_ranges["$(to_repo_relative "$k")"]+="${explicit_ranges[$k]}"
done
explicit_ranges=()
for k in "${!normalized_ranges[@]}"; do explicit_ranges["$k"]="${normalized_ranges[$k]}"; done
declare -A declared_own_files
if [ -n "$own_files_raw" ]; then
  IFS=',' read -r -a _of_list <<<"$own_files_raw"
  for k in "${_of_list[@]}"; do
    [ -n "$k" ] && declared_own_files["$(to_repo_relative "$k")"]=1
  done
fi

# --todo <id> resolution (todo 1105): the done/ half is a filesystem glob (complete-todo.ps1's
# Move-Item never touches the index, so the file is untracked new content, not a git object yet)
# and the source half is a git pathspec glob gated on still being tracked - an untracked source
# (a peer-filed todo that was never committed) has no deletion for this commit to carry, and
# `git ls-files` on it correctly returns nothing rather than a path to add.
declare -A todo_seen
for f in "${files[@]}"; do todo_seen["$f"]=1; done
todo_ids_py="$dir/../../hooks/_todo_ids.py"
for tid in "${todo_ids[@]}"; do
  # Candidate paths: everything in done/ on disk plus everything git still tracks as a live
  # backlog file (its working-tree copy may already be gone). The id match is delegated to the
  # shared parser so a bare number, a padded/unpadded label form and a legacy name all resolve
  # the way complete-todo.ps1 resolved them.
  candidates=$(
    {
      for donef in "$repo_root"/.claude/todos/done/*.md; do
        [ -e "$donef" ] && printf '%s\n' "${donef#"$repo_root"/}"
      done
      git_c ls-files -- ':(glob).claude/todos/*.md' 2>/dev/null
    }
  )
  matched=$(printf '%s\n' "$candidates" | python "$todo_ids_py" match "$tid"); mrc=$?
  if [ "$mrc" -ne 0 ]; then
    printf 'ERROR: --todo %s: could not resolve the id (exit %s). Pass a device-prefixed id such as pc-1407.\n' "$tid" "$mrc"
    exit 2
  fi
  while IFS= read -r rel; do
    rel="${rel%$'\r'}"
    [ -z "$rel" ] && continue
    # A repo that keeps todos local lists .claude/todos/ in .git/info/exclude; `git add` refuses
    # an ignored path and aborts the whole commit, so the flag drops it instead.
    if git_c check-ignore -q -- "$rel" 2>/dev/null; then
      printf '[todo] %s skipped as ignored by this repo (--todo %s adds only paths git will stage)\n' "$rel" "$tid"
      continue
    fi
    if [ -z "${todo_seen[$rel]:-}" ]; then
      todo_seen["$rel"]=1
      files+=("$rel")
    fi
  done <<< "$matched"
done

if [ "${#files[@]}" -eq 0 ]; then
  printf 'ERROR: -- <files> or --todo <id> must supply at least one path\n'
  exit 2
fi

# --expect-sha accepts a short sha (todo 994): resolve it against this repo before the
# head-guard comparison, the same normalization a caller would otherwise have to do by hand.
# Restricted to a bare hex string so a branch/tag name typo can never silently resolve to
# today's HEAD and defeat the guard it is supposed to be.
if [[ "$expect_sha" =~ ^[0-9a-fA-F]{4,40}$ ]]; then
  resolved_expect_sha=$(git_c rev-parse --verify "$expect_sha" 2>/dev/null) || resolved_expect_sha=""
  [ -n "$resolved_expect_sha" ] && expect_sha="$resolved_expect_sha"
fi

# Defers to the single client-repo source of truth: refs/client-repos.txt, read through
# hooks/_client_repo.py, the same list snippets/client-repo.md and the Pre-push gate already key
# off. "personal" (not on the list, whoever owns it, including no remote at all) is personal;
# anything else - "client", or the script failing to run at all (no python on PATH, a bad path) -
# is treated as client, the stricter refusing direction, so a broken check can never silently
# open the never-ask branch below.
is_personal_repo() {
  local out rc
  out=$(python "$dir/../../hooks/_client_repo.py" is-client "$repo_root" 2>/dev/null); rc=$?
  [ "$rc" -eq 0 ] && [ "$out" = "personal" ]
}

# A path's exemption from the multi-session gate below keys on "no blob at HEAD", not on
# classify_path's live/untracked split (todo 1026): a file the caller already `git add`-ed
# before calling this script is "live" per classify_path (it is in the index now), but if it
# was never part of any commit it still has no HEAD baseline for a peer's lines to hide
# inside - the exact case the untracked exemption exists for.
# prime_head_blob_cache answers for a whole path list in one `cat-file --batch-check` process, so
# a 1000-file commit in a shared checkout does not pay one process per file below.
declare -A head_blob_cache
file_has_head_blob() {
  local c="${head_blob_cache["$1"]:-}"
  [ -n "$c" ] && return $((1 - c))
  git_c cat-file -e "HEAD:$1" 2>/dev/null
}
prime_head_blob_cache() {
  local -a ps=() res=()
  local p line i
  for p in "$@"; do
    case "$p" in *$'\n'*) return 0 ;; esac
    ps+=("$p")
  done
  [ "${#ps[@]}" -gt 0 ] || return 0
  while IFS= read -r line; do
    case "$line" in *" missing") res+=(0) ;; *) res+=(1) ;; esac
  done < <(printf 'HEAD:%s\n' "${ps[@]}" | git_c cat-file --batch-check 2>/dev/null)
  [ "${#res[@]}" -eq "${#ps[@]}" ] || return 0
  for i in "${!ps[@]}"; do head_blob_cache["${ps[i]}"]="${res[i]}"; done
}

# --own-since resolution: a shorthand for "every commit since <sha> is mine" (todo 978). Merged
# into own_shas so overlap-check.sh's own-commit exclusion sees no difference between a hand-typed
# --own and a resolved --own-since; the foreign-hunk auto-derive baseline switch lives further
# down, where the per-file diff is actually taken.
if [ -n "$own_since" ]; then
  if ! git_c rev-parse --verify "${own_since}^{commit}" >/dev/null 2>&1; then
    printf 'ERROR: --own-since %s does not resolve to a commit in %s\n' "$own_since" "$repo_root"
    exit 2
  fi
  since_shas=$(git_c log --format=%H "${own_since}..HEAD" | tr '\n' ',' | sed 's/,$//')
  if [ -n "$since_shas" ]; then
    since_count=$(printf '%s' "$since_shas" | tr ',' '\n' | grep -c .)
    if [ -n "$own_shas" ]; then own_shas="$own_shas,$since_shas"; else own_shas="$since_shas"; fi
    printf '[own-since] resolved %s..HEAD to %d commit(s): %s\n' "$own_since" "$since_count" "$since_shas"
  else
    printf '[own-since] resolved %s..HEAD to 0 commit(s) (HEAD is at or behind %s)\n' "$own_since" "$own_since"
  fi
fi

# Per-hunk `@@ -a,b +c,d @@` -> own range c-(c+d-1), the exact hand conversion SKILL.md step 8
# describes; a pure-deletion hunk (+c,0) contributes no new-file lines and is skipped, matching
# foreign-hunk-check.sh's own treatment of that case.
# Result lands in DERIVED rather than on stdout: a command substitution per file is a fork each.
derive_own_ranges() {
  local diff_out="$1" ranges="" line rest newspec c d end
  while IFS= read -r line; do
    [[ "$line" == '@@ -'* ]] || continue
    rest=${line#*+}
    newspec=${rest%% @@*}
    c=${newspec%%,*}
    if [ "$newspec" = "$c" ]; then d=1; else d=${newspec#*,}; fi
    [ "$d" -eq 0 ] && continue
    end=$((c + d - 1))
    ranges+="${c}-${end},"
  done <<<"$diff_out"
  DERIVED="${ranges%,}"
}

# Prints every hunk header plus its first changed line for one file - the per-hunk visibility a
# bare `--force foreign-hunk` never gave before taking an auto-derived range on trust. "First
# changed line" is the first +/- content line after a `@@` marker; the +++/--- file headers never
# reach here since they sit before the first `@@`.
print_taken_hunks() {
  local f="$1" diff="$2" line header="" first_line="" out=""
  while IFS= read -r line; do
    if [[ "$line" == '@@ '* ]]; then
      if [ -n "$header" ]; then
        out+="  - $f: $header"$'\n'
        [ -n "$first_line" ] && out+="    $first_line"$'\n'
      fi
      header="$line"
      first_line=""
      continue
    fi
    if [ -n "$header" ] && [ -z "$first_line" ] && { [[ "$line" == '+'* ]] || [[ "$line" == '-'* ]]; }; then
      first_line="$line"
    fi
  done <<<"$diff"
  if [ -n "$header" ]; then
    out+="  - $f: $header"$'\n'
    [ -n "$first_line" ] && out+="    $first_line"$'\n'
  fi
  printf '%s' "$out"
}

# live/untracked/index-removed/ambiguous-removed/deleted-staged/deleted-unstaged/unknown. Neither overlap-check.sh
# nor foreign-hunk-check.sh understands a deleted path (both crash or misreport on one, the second
# defect this script exists to remove) - deleted-staged and deleted-unstaged both leave nothing
# in the working tree to diff, whether the deletion was ever `git rm`'d or not (todo 1033 item
# 2), so both are excluded from both checks' file lists below but still reach the commit pathspec.
# index-removed is the `git rm --cached` shape: present in HEAD, absent from the
# index, still on disk - a plain `git commit -- <path>` cannot express it (it records the named
# path's CURRENT WORKING-TREE content, which is unchanged, silently undoing the untrack), so it
# gets its own commit path below rather than being folded into "untracked" (which would try to
# `git add` it back, failing outright once a fresh .gitignore line covers it).
# ambiguous-removed is the same shape with different working-tree content: either a NEW file
# written at the path a staged `git mv` vacated (untracked here: stage it as a replacement, since
# index-removed would commit the removal and leave the new file untracked, a HEAD that lost a file
# the working tree has), or a `git rm --cached` path that was also edited, where re-adding would
# silently undo the untrack. Only a staged rename whose source is this path proves the first
# reading; anything else, including a content hash that cannot be computed, is refused below.
#
# Exit 0: disk content differs from the HEAD blob; 1: identical; 2: could not tell. hash-object
# --path runs the same clean filter `git add` would, so an unchanged CRLF copy compares equal.
disk_differs_from_head() {
  local disk head
  if [ -L "$repo_root/$1" ]; then
    disk=$(printf '%s' "$(readlink -- "$repo_root/$1")" | git_c hash-object --stdin 2>/dev/null) || return 2
  else
    disk=$(git_c hash-object --path="$1" -- "$repo_root/$1" 2>/dev/null) || return 2
  fi
  head=$(git_c rev-parse --verify -q "HEAD:$1" 2>/dev/null) || return 2
  [ "$disk" != "$head" ]
}
# True when the staged diff holds a rename whose old side is $1 (a `git mv` away from that path) and
# whose new side travels with this commit: a new path (on disk, absent from HEAD) named in the
# pathspec. Rename detection runs over the whole index, so `git rm --cached f` next to an unrelated
# `git add g` pairs f with any near-copy g; that is no replacement for f, and reading it as one
# would re-add the edited f and undo the untrack.
staged_rename_source() {
  local status old new p
  # -z prints `<status>\0<path>\0` and, for a rename or copy, a second path.
  while IFS= read -r -d '' status && IFS= read -r -d '' old; do
    case "$status" in
      R*|C*) IFS= read -r -d '' new || return 1
             [ "${status:0:1}" = R ] && [ "$old" = "$1" ] || continue
             [ -e "$repo_root/$new" ] && ! file_has_head_blob "$new" || continue
             for p in "${files[@]}"; do
               [ "$p" = "$new" ] || [[ "$new" == "${p%/}"/* ]] && return 0
             done ;;
    esac
  done < <(git_c diff --cached -M --name-status -z 2>/dev/null)
  return 1
}

classify_path() {
  local f="$1" d
  if [ -e "$repo_root/$f" ]; then
    if git_c ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then
      echo live
    elif file_has_head_blob "$f"; then
      if [ -d "$repo_root/$f" ]; then
        echo index-removed
        return
      fi
      disk_differs_from_head "$f"; d=$?
      if [ "$d" -eq 1 ]; then
        echo index-removed
      elif [ "$d" -eq 0 ] && staged_rename_source "$f"; then
        echo untracked
      else
        echo ambiguous-removed
      fi
    else
      echo untracked
    fi
    return
  fi
  if [ "$(git_c diff --cached --name-status -- "$f" 2>/dev/null | cut -f1)" = "D" ]; then
    echo deleted-staged
  elif git_c ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then
    echo deleted-unstaged
  else
    echo unknown
  fi
}

declare -A class_of
diffable_files=()
for f in "${files[@]}"; do
  c=$(classify_path "$f")
  class_of["$f"]="$c"
  if [ "$c" = "unknown" ]; then
    printf 'ERROR: %s is not on disk, not in the index, and not staged for deletion in %s\n' "$f" "$repo_root"
    exit 2
  fi
  [ "$c" != "deleted-staged" ] && [ "$c" != "deleted-unstaged" ] && [ "$c" != "index-removed" ] && [ "$c" != "ambiguous-removed" ] && diffable_files+=("$f")
done
refuse_ambiguous_removed() {
  local -a hits=()
  local p
  for p in "${files[@]}"; do
    [ "${class_of[$p]}" = "ambiguous-removed" ] && hits+=("$p")
  done
  [ "${#hits[@]}" -gt 0 ] || return 0
  printf '[pathspec] REFUSED: %s is absent from the index (a `git rm --cached` or a `git mv` away) but the file on disk differs from HEAD, so this script cannot tell an untrack from a replacement - `git add` the path to commit the disk content as a replacement, or restore it to its HEAD content to commit the untrack, then rerun (never overridable)\n' "${hits[*]}"
  exit 1
}
refuse_ambiguous_removed

# Directory pathspec expansion: an already-tracked directory entry
# (classified "live" above, since `git ls-files --error-unmatch` matched at least one tracked
# path inside it) gets expanded into every CHANGED file under it, two ways:
#   - a brand-new file in that directory is a plain untracked path that
#     `git commit -- <dir>` never adds - git's own pathspec match follows tracked content only,
#     so the file stayed `??` while the script printed "[commit] committed".
#   - handing the bare directory itself to own-range derivation and
#     foreign-hunk-check.sh concatenates every file under it into ONE multi-file `git diff`
#     stream keyed under the single directory name. foreign-hunk-check.sh has no file-boundary
#     handling at all - its line-by-line parser only resets on a literal `@@` header, so the
#     `+++ b/<nextfile>` header line between two files' hunks gets misread as real added
#     CONTENT (it starts with `+`) at whatever stale line number the PREVIOUS file's last hunk
#     ended on, and that bogus classification gets folded into the previous hunk's own/foreign
#     tally on the next `flush_hunk`. A real incident (2026-10-08, mc_plugins_tag) turned an
#     entirely-own multi-file directory commit into a false `foreign-hunks-inside-your-hunk`
#     REFUSED. Diffing and checking each file on its own, exactly as if it had been named
#     directly in the pathspec, has no multi-file stream to misparse.
# Each expanded file is classified, added to `files` (so the per-file classification line below
# is visible) and added to `diffable_files` in the directory's place, which is first stripped of
# the bare directory entry itself - own-range derivation and foreign-hunk-check then run once per
# file instead of once for the whole directory. The commit itself still uses the ORIGINAL
# pathspec (the directory entry stays in `files` for that), since `git commit -- <dir>` already
# covers every file inside it correctly on its own. A wholly-untracked directory entry is already
# classified "untracked" above and `git add -- <dir>` already recurses into it on its own, so it
# is skipped here to avoid double-processing the same files under a second code path.
for f in "${files[@]}"; do
  [ "${class_of[$f]}" = "live" ] || continue
  [ -d "$repo_root/$f" ] || continue

  # Strip the bare directory entry from diffable_files - its per-file replacements below take
  # its place.
  stripped_diffable=()
  for df in "${diffable_files[@]}"; do
    [ "$df" = "$f" ] && continue
    stripped_diffable+=("$df")
  done
  diffable_files=("${stripped_diffable[@]}")

  # Already-tracked files CHANGED under this directory - staged or unstaged, added,
  # modified or deleted; `git diff HEAD` is the union of both. classify_path (not a bare "live")
  # so a deletion nested in the directory still gets excluded from the diff-based checks exactly
  # like a top-level deleted pathspec entry does.
  while IFS= read -r -d '' changedf; do
    [ -z "$changedf" ] && continue
    [ -n "${class_of[$changedf]:-}" ] && continue
    c2=$(classify_path "$changedf")
    class_of["$changedf"]="$c2"
    files+=("$changedf")
    [ "$c2" != "deleted-staged" ] && [ "$c2" != "deleted-unstaged" ] && [ "$c2" != "index-removed" ] && diffable_files+=("$changedf")
  done < <(git_c diff -z --name-only "$head_ref" -- "$f")

  # Brand-new untracked files under this directory. -z plus quotePath off: a
  # default listing C-quotes non-ASCII names ("d/\304\215vor.txt"), which then cannot be staged
  # and aborts the whole commit.
  while IFS= read -r -d '' newf; do
    [ -z "$newf" ] && continue
    [ -n "${class_of[$newf]:-}" ] && continue
    class_of["$newf"]=untracked
    files+=("$newf")
    diffable_files+=("$newf")
  done < <(git_c -c core.quotePath=false ls-files -z --others --exclude-standard -- "$f")
done

refuse_ambiguous_removed

echo "=== commit-pathspec: $repo_root ==="
printf '[pathspec] classification:\n'
for f in "${files[@]}"; do
  note=""
  { [ "${class_of[$f]}" = "deleted-staged" ] || [ "${class_of[$f]}" = "deleted-unstaged" ] || [ "${class_of[$f]}" = "index-removed" ]; } && note=" (excluded from overlap-check/foreign-hunk-check - nothing left to diff)"
  [ "${class_of[$f]}" = "untracked" ] && [ ! -d "$repo_root/$f" ] && file_has_head_blob "$f" && note=" (new content at a path HEAD holds but the index dropped; committed as a replacement, not a removal)"
  printf '  - %s: %s%s\n' "$f" "${class_of[$f]}" "$note"
done

# --- prefilter gate (step 5a) - never overridable ---
printf '%s\0' "${files[@]}" > "$work_dir/files.nul"
pf_out=$(bash "$dir/prefilter-gate.sh" -C "$repo_root" --paths-from-file "$work_dir/files.nul" 2>&1); pf_rc=$?
if [ "$pf_rc" -eq 2 ]; then
  printf '[prefilter-gate] ERROR (could not run):\n%s\n' "$pf_out"
  exit 2
elif [ "$pf_rc" -ne 0 ]; then
  printf '[prefilter-gate] FLAGGED (fix the added line(s) and rerun, never overridable):\n%s\n' "$pf_out"
  exit 1
else
  printf '[prefilter-gate] clean\n'
fi

# --- branch guard - never overridable, a wrong branch means the wrong commit target ---
# On an unborn branch `rev-parse --abbrev-ref HEAD` prints the literal "HEAD" and fails, so the
# branch name comes from the symbolic ref instead; a detached HEAD is never unborn, so it still
# reaches the "HEAD" refusal below.
if [ "$head_unborn" -eq 1 ]; then
  actual_branch=$(git_c symbolic-ref --short -q HEAD 2>/dev/null)
else
  actual_branch=$(git_c rev-parse --abbrev-ref HEAD 2>/dev/null)
fi
if [ -z "$actual_branch" ]; then
  printf '[branch-guard] ERROR: could not resolve current branch\n'
  exit 2
fi
if [ "$actual_branch" = "HEAD" ] || [ "$actual_branch" != "$expect_branch" ]; then
  printf '[branch-guard] REFUSED: expected %s, HEAD is on %s (never overridable)\n' "$expect_branch" "$actual_branch"
  exit 1
fi
printf '[branch-guard] OK (on %s)\n' "$actual_branch"

# --- HEAD guard - a peer commit landing here is a judgement call (SKILL.md step 8), not a fact
# this script can resolve on its own ---
# An unborn branch has no sha to compare: the caller states it with the sentinel `none`, and the
# comparison below stays a plain string match, so `none` against a branch that HAS commits (or a
# real sha against an unborn one) refuses like any other moved HEAD.
if [ "$head_unborn" -eq 1 ]; then
  actual_sha=none
else
  actual_sha=$(git_c rev-parse HEAD 2>/dev/null)
fi
if [ -z "$actual_sha" ]; then
  printf '[head-guard] ERROR: could not resolve HEAD\n'
  exit 2
fi
if [ "$actual_sha" != "$expect_sha" ]; then
  if has_force head-guard; then
    printf '[head-guard] OVERRIDDEN (--force head-guard): expected %s, HEAD is now %s\n' "$expect_sha" "$actual_sha"
  else
    printf '[head-guard] REFUSED: expected %s, HEAD is now %s - decide per SKILL.md step 8 (announce and proceed, narrow the pathspec, or ask), then rerun with --force head-guard if proceeding\n' "$expect_sha" "$actual_sha"
    exit 1
  fi
else
  printf '[head-guard] OK (HEAD matches expected %s)\n' "$expect_sha"
fi

# overlap-check.sh and foreign-hunk-check.sh each walk their file arguments one at a time, so a
# list too long for one command line runs as argv-sized chunks, a few at a time because every file
# costs several git processes, and the chunks' output is joined back in file order. A list that
# fits one chunk (the usual case) runs inline, exactly as a direct call would.
# usage: run_checker_chunks <script> <common-args array> <per-file --own spec array> <files array>
# Sets CHECK_OUT (stdout+stderr, trailing newline trimmed) and CHECK_RC (0, 1 or 2).
run_checker_chunks() {
  local script="$1"
  local -n _common="$2" _own="$3" _items="$4"
  local n="${#_items[@]}" i c start=0 len=0 add jobs=0 max_jobs=4 a out rc
  local -a starts=() ends=() args=()
  for a in "${_common[@]}"; do len=$((len + ${#a} + 1)); done
  len=$((len + ${#repo_root} + 8))
  local base_len=$len
  for ((i = 0; i < n; i++)); do
    add=$(( ${#_items[i]} + ${#_own[i]} + 8 ))
    if [ "$i" -gt "$start" ] && [ $((len + add)) -gt "$PREFILTER_ARGV_BUDGET" ]; then
      starts+=("$start"); ends+=("$i"); start=$i; len=$base_len
    fi
    len=$((len + add))
  done
  starts+=("$start"); ends+=("$n")

  build_chunk_args() {
    args=(-C "$repo_root" "${_common[@]}")
    local k
    for ((k = $1; k < $2; k++)); do
      [ -n "${_own[k]:-}" ] && args+=(--own "${_own[k]}")
    done
    for ((k = $1; k < $2; k++)); do args+=("${_items[k]}"); done
  }

  if [ "${#starts[@]}" -eq 1 ]; then
    build_chunk_args "${starts[0]}" "${ends[0]}"
    CHECK_OUT=$(bash "$dir/$script" "${args[@]}" 2>&1); CHECK_RC=$?
    return
  fi

  local cdir="$work_dir/chunks-$script"
  mkdir -p "$cdir"
  for ((c = 0; c < ${#starts[@]}; c++)); do
    build_chunk_args "${starts[c]}" "${ends[c]}"
    (
      out=$(bash "$dir/$script" "${args[@]}" 2>&1); rc=$?
      printf '%s' "$out" > "$cdir/$c.out"
      printf '%s' "$rc" > "$cdir/$c.rc"
    ) &
    jobs=$((jobs + 1))
    if [ "$jobs" -ge "$max_jobs" ]; then wait -n; jobs=$((jobs - 1)); fi
  done
  wait
  CHECK_OUT=""; CHECK_RC=0
  for ((c = 0; c < ${#starts[@]}; c++)); do
    rc=2; out=""
    [ -f "$cdir/$c.rc" ] && rc=$(<"$cdir/$c.rc")
    [ -f "$cdir/$c.out" ] && out=$(<"$cdir/$c.out")
    [ -n "$out" ] && CHECK_OUT+="${CHECK_OUT:+$'\n'}$out"
    if [ "$rc" -eq 2 ]; then CHECK_RC=2
    elif [ "$rc" -ne 0 ] && [ "$CHECK_RC" -ne 2 ]; then CHECK_RC=1; fi
  done
}

# --- unpushed-overlap check (hunk-level, own shas excluded) ---
if [ "$head_unborn" -eq 1 ]; then
  # A root commit has no earlier commit to overlap with and no HEAD blob to tell a peer's hunk
  # from the committer's, so both history-based checks have nothing to read.
  printf '[overlap-check] skipped (unborn HEAD: no history to overlap with)\n'
  diffable_files=()
elif [ "${#diffable_files[@]}" -eq 0 ]; then
  printf '[overlap-check] skipped (every pathspec file is an already-staged deletion)\n'
else
  own_args=()
  [ -n "$own_shas" ] && own_args=(--own "$own_shas")
  no_own_specs=()
  run_checker_chunks overlap-check.sh own_args no_own_specs diffable_files
  ov_out=$CHECK_OUT; ov_rc=$CHECK_RC
  if [ "$ov_rc" -eq 2 ]; then
    printf '[overlap-check] ERROR (could not run):\n%s\n' "$ov_out"
    exit 2
  elif [ "$ov_rc" -ne 0 ]; then
    if has_force overlap; then
      printf '[overlap-check] OVERRIDDEN (--force overlap):\n%s\n' "$ov_out"
    elif is_personal_repo; then
      # SKILL.md step 8, "On exit 1, evaluate in this order" branch 2: a personal repo has no
      # cross-ticket boundary to cross, so Claude never asks on an overlap hit there and always
      # takes the genuinely-separate-work branch (todo 1076) - this proceeds the same way
      # instead of making every personal-repo commit pay for a --force round trip.
      printf '[overlap-check] info, personal repo: proceeding (SKILL.md step 8 branch 2):\n%s\n' "$ov_out"
    else
      printf '[overlap-check] REFUSED (judgement call - see SKILL.md step 8, "On exit 1, evaluate in this order"; rerun with --force overlap to proceed anyway):\n%s\n' "$ov_out"
      exit 1
    fi
  else
    printf '[overlap-check] clean:\n%s\n' "$ov_out"
  fi
fi

# --- session-marker liveness: whether an auto-derived own-range can be trusted at all ---
# Reuses hooks/write-session-marker.ps1's own liveness contract verbatim (todo 924 REOPENED),
# rather than inventing a new one: that script prunes a marker whose session is PROVABLY dead
# (no record in ~/.claude/sessions/*.json for it, or a record whose pid no longer resolves via
# Get-Process) every time ANY session writes ITS OWN marker - pruning happens on write, not on
# read, and never on a schedule. That means a marker file present here was live as of the most
# recent marker-write anywhere in this checkout; a session that has since exited without another
# session writing a marker in between will not be pruned until that next write. That staleness
# only INFLATES the count, which pushes this check toward refusing an auto-derived range that was
# actually fine (annoying, safe) - it can never make a genuinely shared tree look like a solo one.
# This script only reads the directory: it never writes or deletes a marker.
session_marker_dir="${COMMIT_PATHSPEC_SESSION_MARKER_DIR:-$dir/../../hooks/.session-markers}"
# A live marker elsewhere on the machine says nothing about THIS repo (todo 985): the marker
# is keyed by session id, not by repo, so "4 live session markers" routinely meant 4 sessions
# in 4 unrelated repos, refusing a solo-repo commit as reflexively as a genuinely shared one.
# Resolve each marker's session to its registered cwd via ~/.claude/sessions/*.json - the same
# sessionId/cwd pair write-session-marker.ps1 itself reads for pid liveness - and count only
# the ones whose cwd is this repo or a path under it.
session_registry_dir="${COMMIT_PATHSPEC_SESSION_REGISTRY_DIR:-$dir/../../sessions}"
marker_shares_this_repo() {
  # No resolvable record (missing registry, unparseable line, no matching sessionId) stays
  # counted as sharing this repo - unresolved inflates the count rather than clearing it, the
  # same safe-direction rule the comment above this block already commits to for stale
  # markers: never let missing data make a genuinely shared tree look solo.
  local session_id="$1" f line cwd norm_cwd norm_repo
  norm_repo=$(printf '%s' "$repo_root" | tr '[:upper:]' '[:lower:]')
  norm_repo="${norm_repo%/}"
  [ -d "$session_registry_dir" ] || return 0
  shopt -s nullglob
  for f in "$session_registry_dir"/*.json; do
    line=$(grep -F "\"sessionId\":\"$session_id\"" "$f" 2>/dev/null) || continue
    cwd=$(printf '%s' "$line" | grep -oE '"cwd":"[^"]*"')
    cwd="${cwd#*:\"}"; cwd="${cwd%\"}"
    cwd=$(printf '%s' "$cwd" | sed 's/\\\\/\//g')
    norm_cwd=$(printf '%s' "$cwd" | tr '[:upper:]' '[:lower:]')
    norm_cwd="${norm_cwd%/}"
    shopt -u nullglob
    case "$norm_cwd" in
      "$norm_repo"|"$norm_repo"/*) return 0 ;;
      *) return 1 ;;
    esac
  done
  shopt -u nullglob
  return 0
}
session_marker_count=0
if [ -d "$session_marker_dir" ]; then
  # Count ONLY bare session-id markers. write-session-marker.ps1 names its file exactly
  # <session-id>, a UUID, but other tooling drops differently-named files in this same
  # directory: a silent-turns-<id> counter, and precompact-backup.py's per-session backups
  # (todo 426). Globbing everything counted those as live peers, so a session genuinely
  # alone in the tree could be refused an auto-derived range by its own leftovers.
  shopt -s nullglob
  for marker_path in "$session_marker_dir"/*; do
    case "${marker_path##*/}" in
      [0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]-[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]-[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]-[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]-[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F])
        if marker_shares_this_repo "${marker_path##*/}"; then
          session_marker_count=$((session_marker_count + 1))
        fi ;;
    esac
  done
  shopt -u nullglob
fi
# Exactly one marker (this session's own) or zero (not written yet) - this session is alone, so
# every current hunk really is its own and an auto-derived range is a true "clean" verdict. Two
# or more - a peer shares the tree and an auto-derived range proves nothing.
multi_session=0
[ "$session_marker_count" -gt 1 ] && multi_session=1

# --- working-tree foreign-hunk check, own-ranges derived automatically unless declared ---
# Untracked files' hunk headers taken from one diff instead of a `git diff --no-index` process per
# file: with 16 or more regular untracked files they are registered intent-to-add in a throwaway
# index and diffed against the empty tree, which prints the same new-file diffs without touching
# the real index or writing objects. Only the diff --git and @@ lines are kept (content lines cannot
# start with either, they carry a +/-/space prefix). A file the batch did not see, or any git
# failure, leaves that file on the per-file call in the loop below.
declare -A ut_have ut_hunks
batch_untracked_diffs() {
  local f line cur tree
  local -a ut=()
  local -A hdr_of=()
  for f in "${diffable_files[@]}"; do
    if [ "${class_of[$f]}" = "untracked" ] && [ -f "$repo_root/$f" ]; then
      ut+=("$f")
      hdr_of["diff --git a/$f b/$f"]="$f"
    fi
  done
  [ "${#ut[@]}" -ge 16 ] || return 0
  printf '%s\0' "${ut[@]}" > "$work_dir/ut.nul"
  tree=$(git_c hash-object -t tree /dev/null 2>/dev/null) || return 0
  GIT_LITERAL_PATHSPECS=1 GIT_INDEX_FILE="$work_dir/ut.index" git_c add -N --pathspec-from-file="$work_dir/ut.nul" --pathspec-file-nul >/dev/null 2>&1 || return 0
  GIT_INDEX_FILE="$work_dir/ut.index" git_c diff "$tree" > "$work_dir/ut.diff" 2>/dev/null || return 0
  cur=""
  while IFS= read -r line; do
    case "$line" in
      "diff --git "*) cur="${hdr_of["$line"]:-}"; [ -n "$cur" ] && ut_have["$cur"]=1 ;;
      "@@ "*) [ -n "$cur" ] && ut_hunks["$cur"]+="$line"$'\n' ;;
    esac
  done < <(grep -E '^(diff --git |@@ )' "$work_dir/ut.diff")
}
batch_untracked_diffs
if [ "$multi_session" -eq 1 ] || [ -n "$own_since" ]; then
  untracked_for_prime=()
  for f in "${diffable_files[@]}"; do
    [ "${class_of[$f]}" = "untracked" ] && untracked_for_prime+=("$f")
  done
  [ "${#untracked_for_prime[@]}" -ge 16 ] && prime_head_blob_cache "${untracked_for_prime[@]}"
fi

# A caller-declared range is trusted as given, so one that spans the whole file (the `1-9999`
# shortcut) makes every hunk "own" and the foreign-hunk check structurally unable to fire. Prints
# a warning plus the file's hunk headers so the caller sees what it is claiming; never changes the
# exit code. Silent for a file with fewer than 2 hunks (nothing to tell apart) and, by the caller
# in the loop below, for untracked files (a new file is entirely the committer's by definition).
warn_whole_file_range() {
  local f="$1" spec="$2" diff="$3" nlines=0 hunks=0 last_end=0 piece a b hit=0 line
  nlines=$(grep -c '' -- "$repo_root/$f" 2>/dev/null) || nlines=0
  hunks=$(printf '%s\n' "$diff" | grep -c '^@@ ')
  [ "$hunks" -ge 2 ] || return 0
  derive_own_ranges "$diff"
  [ -n "$DERIVED" ] && last_end=${DERIVED##*-}
  local -a pieces
  IFS=',' read -r -a pieces <<<"$spec"
  for piece in "${pieces[@]}"; do
    a=${piece%%-*}
    b=${piece#*-}
    [[ "$a" =~ ^[0-9]+$ && "$b" =~ ^[0-9]+$ ]] || continue
    if [ "$a" -le 1 ] && { [ "$b" -ge "$nlines" ] || [ "$b" -ge "$last_end" ]; }; then hit=1; fi
  done
  [ "$hit" -eq 1 ] || return 0
  whole_file_warnings+="[own-range] WARNING: $f claims the whole file; foreign hunks would pass as own. Hunks:"$'\n'
  while IFS= read -r line; do
    [[ "$line" == '@@ '* ]] && whole_file_warnings+="  $line"$'\n'
  done <<<"$diff"
}

whole_file_warnings=""
fh_files=()
fh_own_specs=()
derive_notes=""
declared_notes=""
unverified_files=()
declare -A unverified_diff
for f in "${diffable_files[@]}"; do
  if [ "${class_of[$f]}" = "untracked" ]; then
    if [ -n "${ut_have["$f"]:-}" ]; then
      diff_out="diff --git a/$f b/$f"$'\n'"${ut_hunks["$f"]:-}"
    else
      diff_out=$(git_c diff --no-index -- /dev/null "$f" 2>/dev/null)
    fi
  elif [ -n "$own_since" ]; then
    # --own-since baseline (todo 978): everything this session's own commits (own_since..HEAD)
    # plus its current working tree changed for this file, not only the uncommitted delta.
    diff_out=$(git_c diff "$own_since" -- "$f")
  else
    diff_out=$(git_c diff HEAD -- "$f")
  fi
  [ -z "$diff_out" ] && continue
  if [ -n "${explicit_ranges[$f]:-}" ]; then
    spec="${explicit_ranges[$f]%,}"
    derive_notes+="  - $f: caller-declared own-range $spec"$'\n'
    [ "${class_of[$f]}" = "untracked" ] || warn_whole_file_range "$f" "$spec" "$diff_out"
  else
    derive_own_ranges "$diff_out"
    spec=$DERIVED
    if [ -z "$spec" ]; then
      derive_notes+="  - $f: pure deletion, no new-file lines to own, skipped for this check"$'\n'
      continue
    fi
    if [ -n "$own_since" ] && file_has_head_blob "$f"; then
      # Traces to a concrete, git-verifiable commit list (own_since..HEAD), not an assumption
      # that whatever is currently uncommitted must be mine - the same trust level as a
      # caller-declared --own-range (todo 978). Bypasses the multi-session gate below.
      derive_notes+="  - $f: auto-derived own-range $spec (derived since $own_since, trusted - own commit history, todo 978)"$'\n'
    elif [ -n "${declared_own_files[$f]:-}" ]; then
      # A declared claim stays trusted whatever the marker count, like a caller --own-range, but
      # the report line says "declared" so a reader never mistakes it for a checked verdict.
      derive_notes+="  - $f: auto-derived own-range $spec, DECLARED own via --own-files (caller claims every hunk is this session's own subagents' work; NOT VERIFIED)"$'\n'
      declared_notes+="$f "
    elif [ "$multi_session" -eq 1 ] && file_has_head_blob "$f"; then
      unverified_files+=("$f")
      unverified_diff["$f"]="$diff_out"
      derive_notes+="  - $f: auto-derived own-range $spec, UNVERIFIED ($session_marker_count live session markers - a peer may hold lines in this file, todo 924 REOPENED)"$'\n'
    else
      derive_notes+="  - $f: auto-derived own-range $spec (every current hunk assumed own, todo 924/933)"$'\n'
    fi
  fi
  fh_files+=("$f")
  fh_own_specs+=("$f:$spec")
done
printf '[own-range] derivation:\n%s' "${derive_notes:-  (nothing to derive)$'\n'}"
[ -z "$whole_file_warnings" ] || printf '%s' "$whole_file_warnings"
[ -z "$declared_notes" ] || printf '[own-files] DECLARED, NOT VERIFIED: %s- say in the commit report which of these were diff-read and which were taken on the builder'"'"'s word\n' "$declared_notes"

if [ "$head_unborn" -eq 1 ]; then
  printf '[foreign-hunk-check] skipped (unborn HEAD: every line is new, no HEAD baseline to tell hunks apart)\n'
elif [ "${#fh_files[@]}" -eq 0 ]; then
  printf '[foreign-hunk-check] skipped (no file has new-file content to check)\n'
else
  no_common_args=()
  run_checker_chunks foreign-hunk-check.sh no_common_args fh_own_specs fh_files
  fh_out=$CHECK_OUT; fh_rc=$CHECK_RC
  if [ "$fh_rc" -eq 2 ]; then
    printf '[foreign-hunk-check] ERROR (could not run):\n%s\n' "$fh_out"
    exit 2
  elif [ "$fh_rc" -ne 0 ]; then
    if has_force foreign-hunk; then
      printf '[foreign-hunk-check] OVERRIDDEN (--force foreign-hunk):\n%s\n' "$fh_out"
    else
      printf '[foreign-hunk-check] REFUSED (judgement call - see SKILL.md step 8 and edge-cases.md "Foreign hunk inside your own hunk"):\n%s\n' "$fh_out"
      exit 1
    fi
  elif [ "${#unverified_files[@]}" -gt 0 ]; then
    # fh_rc is 0 here, meaning the check found nothing IN THE RANGES IT WAS HANDED - but for an
    # auto-derived range under multi_session that is not evidence of anything (todo 924
    # REOPENED): the check read back the exact hunk set it was given and structurally cannot
    # report a foreign hunk on that file. Never call this "clean"; it was never checked. $fh_out
    # is deliberately NOT echoed here - it holds foreign-hunk-check.sh's own per-file "clean"
    # line for these exact unverified files, and printing that text next to a refusal would be
    # the same laundering this fix exists to remove.
    if has_force foreign-hunk; then
      # A bare --force foreign-hunk used to take a peer's in-progress lines whole, with no
      # warning, because the override trusted an auto-derived range exactly as blindly as the
      # UNVERIFIED verdict it was overriding. A file with 2+ hunks and no caller --own-range is
      # refused even under --force foreign-hunk - the override needs a stated claim (--own-range
      # per hunk) rather than a bare flag. A single-hunk file has nothing left to disambiguate (one
      # hunk is the whole candidate), so it proceeds, but every hunk it is about to take is printed
      # first via print_taken_hunks - the visibility the 2026-10-07 incident had none of.
      needs_range=()
      hunk_notes=""
      for uf in "${unverified_files[@]}"; do
        hunk_count=$(printf '%s\n' "${unverified_diff[$uf]}" | grep -c '^@@ ')
        if [ "$hunk_count" -ge 2 ]; then
          needs_range+=("$uf")
        else
          # Command substitution strips the trailing newline print_taken_hunks always emits
          # (bash's own $(...) rule, not a print_taken_hunks defect) - re-add it so a second
          # file's block does not run on to the end of this one's line.
          hunk_notes+="$(print_taken_hunks "$uf" "${unverified_diff[$uf]}")"$'\n'
        fi
      done
      if [ "${#needs_range[@]}" -gt 0 ]; then
        printf '[foreign-hunk-check] REFUSED despite --force foreign-hunk (%d live session markers): file(s) below have 2+ auto-derived hunks with no caller --own-range - a bare --force cannot take a multi-hunk file sight-unseen, declare --own-range for each hunk you actually own and rerun: %s\n' "$session_marker_count" "${needs_range[*]}"
        exit 1
      fi
      printf '[foreign-hunk-check] OVERRIDDEN (--force foreign-hunk): auto-derived own-range trusted despite %d live session markers for: %s\n' "$session_marker_count" "${unverified_files[*]}"
      printf '[foreign-hunk-check] hunk(s) taken on trust:\n%s' "$hunk_notes"
    else
      printf '[foreign-hunk-check] UNVERIFIED, refusing (%d live session markers - a shared checkout means an auto-derived own-range cannot prove absence of a foreign hunk; declare --own-range for the file(s) below, or rerun with --force foreign-hunk to proceed anyway): %s\n' "$session_marker_count" "${unverified_files[*]}"
      exit 1
    fi
  else
    printf '[foreign-hunk-check] clean:\n%s\n' "$fh_out"
  fi
fi

# --- pathspec coverage check: a half-committed move leaves an add and a delete apart, and naming
# only the destination silently commits the copy while the delete rides along unreported (todo
# 495/964) - or, todo 983, never even rides along, because an archival move (complete-todo.ps1's
# raw filesystem Move-Item) never touches the index at all. That source deletion is invisible to
# `git diff --cached` (nothing was ever staged) AND falls outside the old same-directory heuristic
# (.claude/todos/<id>-*.md -> .claude/todos/done/<id>-*.md are different directories), so it needs
# both a wider read (unstaged working-tree deletions, not only staged ones) and a second match
# rule (same basename, any directory) alongside the original directory-match rule that git's own
# rename detection already fed correctly for years.
declare -A in_pathspec
for f in "${files[@]}"; do in_pathspec["$f"]=1; done
# Per-entry parts, computed once: check_coverage_hit compares every staged path against every
# pathspec entry, so deriving them inside it costs staged-paths x pathspec-entries.
ps_dir_of=(); ps_base_of=(); ps_dir_entries=()
for f in "${files[@]}"; do
  split_path "$f"; ps_dir_of+=("$SP_DIR"); ps_base_of+=("$SP_BASE")
  fn="${f//\\//}"; fn="${fn%/}"
  [ -d "$repo_root/$fn" ] && ps_dir_entries+=("$fn")
done
coverage_move=()
coverage_other=()
declare -A move_seen other_seen
check_coverage_hit() {
  # $1: a path NOT in the pathspec that showed up in either diff below. $2: 1 when $1's status
  # is deletion-shaped (a plain delete, or the old side of a rename) - 0 for anything else
  # (add, modify, the new side of a rename), i.e. the path still fully exists somewhere and so
  # cannot be "half of a move" (todo 1073).
  #   - same directory as a pathspec file: git's own rename detection already paired an old path
  #     with a differently-named new path (e.g. src/old.txt -> src/new.txt) via R-status, so a
  #     directory match is sufficient signal there (todo 495/964's original heuristic, unchanged
  #     for any status - an unrelated ADD or MODIFY co-located with the pathspec was already the
  #     documented "move shape" per SKILL.md step 8, not something this todo revisits).
  #   - same basename as a pathspec file, regardless of directory (todo 983): the archival shape,
  #     where <id>-<slug>.md is identical on both sides and only the directory differs. Gated on
  #     $2 (todo 1073): a same-basename file elsewhere that is merely being edited, not deleted
  #     or renamed away, is not missing anything a move would have left behind - the false
  #     positive was this basename rule firing on a staged MODIFY to an unrelated file that
  #     happened to share a filename with the pathspec's own target. ALSO gated on the pathspec
  #     file having no HEAD blob (coverage-basename-new-file): a move's destination is always
  #     new, but an EXISTING pathspec file that is merely being edited already had its own HEAD
  #     blob before this commit touched it, so an unrelated deletion sharing its basename is not
  #     "half of a move" either - without this, editing skills/foo/SKILL.md while an unrelated
  #     skills/bar/SKILL.md deletion was pending anywhere else refused on basename alone.
  local p="$1" is_del="$2" pd pb fn i
  [ -n "${in_pathspec[$p]:-}" ] && return
  # Directory-pathspec containment: a path equal to, or nested at any depth under,
  # a pathspec entry that is ITSELF a directory is already covered the way `git commit -- <dir>`
  # covers it natively - this is a stronger, exact membership test, not the same-directory-level
  # heuristic below (which only ever compares two paths' immediate dirname, so it can never match
  # a directory pathspec entry against a file nested two or more levels under it). Backslashes are
  # normalized and a trailing slash stripped first, matching how a caller might type a Windows-
  # style or slash-terminated directory pathspec; $p itself never needs this since it always comes
  # from git's own output, which is already forward-slash. Gated on -d so a FILE pathspec entry
  # (e.g. src/new.txt) never falls into this branch and still reaches the heuristic below.
  for fn in "${ps_dir_entries[@]}"; do
    case "$p" in
      "$fn"|"$fn"/*) return ;;
    esac
  done
  split_path "$p"
  pd=$SP_DIR
  pb=$SP_BASE
  for i in "${!files[@]}"; do
    if [ "${ps_dir_of[i]}" = "$pd" ] || { [ "$is_del" = "1" ] && [ "${ps_base_of[i]}" = "$pb" ] && ! file_has_head_blob "${files[i]}"; }; then
      if [ -z "${move_seen[$p]:-}" ]; then
        move_seen["$p"]=1
        coverage_move+=("$p")
      fi
      return
    fi
  done
  if [ -z "${other_seen[$p]:-}" ]; then
    other_seen["$p"]=1
    coverage_other+=("$p")
  fi
}

# Staged half: `git diff --cached --name-status` - a `git mv`/`git rm`/`git add` already sitting
# in the index. Every staged status still reaches check_coverage_hit, unchanged from before
# todo 983 - only the is_del flag it is passed is new.
staged=$(git_c diff --cached --name-status)
while IFS=$'\t' read -r status path rest; do
  [ -z "$path" ] && continue
  if [[ "$status" == R* ]]; then
    check_coverage_hit "$path" 1
    check_coverage_hit "$rest" 0
  else
    is_del=0
    [[ "$status" == D* ]] && is_del=1
    check_coverage_hit "$path" "$is_del"
  fi
done <<<"$staged"

# Unstaged half (todo 983): `git diff --name-status` with no `--cached` diffs the index against
# the working tree, so a tracked file that a raw filesystem move deleted from disk but never
# staged (`deleted-unstaged` in classify_path above) shows up here as a plain `D` - the ONLY place
# it shows up anywhere in git, since `--cached` never saw it. Only D and the old side of an R are
# read: an untracked destination add is already known directly from $files and never appears in
# this diff at all (untracked files are invisible to `git diff` without `--others`).
unstaged=$(git_c diff --name-status)
while IFS=$'\t' read -r status path rest; do
  [ -z "$path" ] && continue
  case "$status" in
    D*) check_coverage_hit "$path" 1 ;;
    R*) check_coverage_hit "$path" 1; check_coverage_hit "$rest" 0 ;;
  esac
done <<<"$unstaged"

if [ "${#coverage_move[@]}" -gt 0 ]; then
  if has_force coverage; then
    printf '[coverage-check] OVERRIDDEN (--force coverage): path(s) matching the pathspec by directory or basename are not in it: %s\n' "${coverage_move[*]}"
  else
    printf '[coverage-check] REFUSED: path(s) matching the pathspec by directory or basename are not in it (possible half-committed move) - widen the pathspec, or rerun with --force coverage if deliberately leaving it behind: %s\n' "${coverage_move[*]}"
    exit 1
  fi
fi
if [ "${#coverage_other[@]}" -gt 0 ]; then
  printf '[coverage-check] warning, non-blocking (unrelated path, staged or unstaged - likely another session'"'"'s own work): %s\n' "${coverage_other[*]}"
fi
if [ "${#coverage_move[@]}" -eq 0 ] && [ "${#coverage_other[@]}" -eq 0 ]; then
  printf '[coverage-check] clean\n'
fi

# --- test-coverage check: SKILL.md step 6b's "pathspec changes non-test source files and
# touches no test file" rule, mechanised instead of applied by eye per commit.
# Deleted paths count as changed - $files already holds them (classify_path above), and removing
# a source file untested is the same unverified-change shape as editing one.
# Deliberately narrower than hooks/_testing_floor_lib.py's SOURCE_SUFFIXES: that list decides what
# is worth a fast-check run, this one what must ship with a test file, and stylesheets, SQL,
# C++ headers and Gradle scripts rarely get a test file of their own.
is_source_file() {
  case "$1" in
    .claude/todos/*|*/.claude/todos/*) return 1 ;;
  esac
  case "$1" in
    *.py|*.js|*.mjs|*.cjs|*.ts|*.tsx|*.jsx|*.dart|*.rs|*.go|*.rb|*.java|*.kt|*.swift|*.c|*.cc|*.cpp|*.h|*.cs|*.php|*.lua|*.luau|*.sh|*.ps1|*.vue|*.svelte) return 0 ;;
    *) return 1 ;;
  esac
}
is_test_path() {
  local base
  split_path "$1"
  base=$SP_BASE
  # *-probe.* / *-unit.*: countoff's own convention, a repo that keeps every test
  # under verify/ as *-probe.cjs and *-unit.mjs instead of any basename pattern already covered.
  # *_tests.*: Rust's `#[cfg(test)] #[path = "idle_tests.rs"] mod tests;` sibling file, which a
  # pathspec can list on its own without the parent that holds the cfg(test) line.
  case "$base" in
    test_*|*_test.*|*_tests.*|*.test.*|*.spec.*|*-probe.*|*-unit.*) return 0 ;;
  esac
  # */verify/*: the path-segment half of the same countoff convention.
  case "/$1/" in
    */test/*|*/tests/*|*/__tests__/*|*/spec/*|*/verify/*) return 0 ;;
  esac
  return 1
}

# Local-only-tests repos (Joe's 2026-10-08 reframing): some repos must never get
# Claude's own tests committed - the team doesn't track them there, so they stay on disk only.
# Listed in refs/local-only-tests.txt, matched by hooks/_client_repo.py's `is-client --list`, the
# same origin-slug algorithm that reads refs/client-repos.txt, so the two lists can never read the
# same origin url differently. Its output words stay client|personal whichever list it reads, so
# "client" here means "listed". No python on PATH means not local-only (the safe direction: the
# repo then gets the normal test-file requirement).
local_only_tests_path="$dir/../../refs/local-only-tests.txt"
is_local_only_tests_repo() {
  local out
  [ -f "$local_only_tests_path" ] || return 1
  out=$(python "$dir/../../hooks/_client_repo.py" is-client "$repo_root" --list "$local_only_tests_path" 2>/dev/null) || return 1
  [ "$out" = "client" ]
}
# An untracked-or-ignored test-path file modified within the last 24h, anywhere in the repo -
# the (ii) pass condition below in a local-only-tests repo substitutes for "a test file is
# named in THIS pathspec", since the whole point of such a repo is that a test file is never
# meant to reach the pathspec at all. `git ls-files --others` with no `--exclude-standard`
# lists every path outside the index regardless of ignore status - the exact "untracked-or-
# ignored" union needed, since a file added to `.git/info/exclude` per this check's own (i)
# message is exactly as invisible to `--exclude-standard` as a plain `.gitignore` entry.
#
# Cost control: git itself narrows the listing to test-path candidates (the glob pathspecs mirror
# is_test_path) and drops dependency/build trees, because an unfiltered listing of an
# `npm install`ed or Flutter repo is tens of thousands of ignored paths. Those same trees are
# re-checked per path below: a fresh `node_modules/**/test/*.js` is not a test Claude wrote, and
# the pathspec exclusion alone would not survive someone editing one list but not the other.
# Mtimes come from one batched `stat` instead of a `date -r` process per file.
find_recent_local_test() {
  local f mtime now cutoff candidates=() line
  now=$(date +%s)
  cutoff=$((now - 86400))
  while IFS= read -r -d '' f; do
    is_test_path "$f" || continue
    case "/$f/" in
      */node_modules/*|*/.dart_tool/*|*/build/*|*/vendor/*) continue ;;
    esac
    candidates+=("$f")
  done < <(git_c ls-files -z --others -- \
    ':(glob)**/test_*' ':(glob)**/*_test.*' ':(glob)**/*_tests.*' ':(glob)**/*.test.*' ':(glob)**/*.spec.*' \
    ':(glob)**/*-probe.*' ':(glob)**/*-unit.*' \
    ':(glob)**/test/**' ':(glob)**/tests/**' ':(glob)**/__tests__/**' ':(glob)**/spec/**' ':(glob)**/verify/**' \
    ':(exclude,glob)**/node_modules/**' ':(exclude,glob)**/.dart_tool/**' \
    ':(exclude,glob)**/build/**' ':(exclude,glob)**/vendor/**')
  [ "${#candidates[@]}" -gt 0 ] || return 1
  # stat reports a vanished candidate on stderr and carries on with the rest.
  while IFS= read -r line; do
    mtime=${line%% *}
    if [ "$mtime" -ge "$cutoff" ] 2>/dev/null; then
      printf '%s' "${line#* }"
      return 0
    fi
  done < <(cd "$repo_root" && printf '%s\0' "${candidates[@]}" | xargs -0 stat -c '%Y %n' -- 2>/dev/null)
  return 1
}
local_only_repo=0
is_local_only_tests_repo && local_only_repo=1

if [ "$local_only_repo" -eq 1 ]; then
  # (i) an UNTRACKED test file in the pathspec is a new test Claude just wrote,
  # about to land in a repo whose team never tracks tests at all - never overridable, since
  # forcing past this one would still commit exactly the file it exists to keep off the team's
  # history. Modifying an already-tracked team test file is unaffected: that path classifies
  # "live", not "untracked".
  untracked_tests=()
  for f in "${files[@]}"; do
    if [ "${class_of[$f]}" = "untracked" ] && is_test_path "$f"; then
      untracked_tests+=("$f")
    fi
  done
  if [ "${#untracked_tests[@]}" -gt 0 ]; then
    printf '[coverage-tests-check] REFUSED: tests stay local in this repo, never committed - add %s to .git/info/exclude instead (never the team'"'"'s .gitignore); not overridable: %s\n' "${untracked_tests[0]}" "${untracked_tests[*]}"
    exit 1
  fi
fi

# Rust's idiomatic test lives in the same file as the code, so no separate test path ever appears
# in the pathspec. A .rs file whose current working-tree content opens a #[cfg(test)] block covers
# itself and nothing else. The match is line-anchored, so a `//` mention does not count, but a line
# inside a /* */ block comment or a raw string does: a presence check, not a parse.
rust_has_inline_tests() {
  case "$1" in *.rs) ;; *) return 1 ;; esac
  [ -f "$repo_root/$1" ] && grep -qE '^[[:space:]]*#\[cfg\(test\)\]' "$repo_root/$1" 2>/dev/null
}

has_source=0
has_test=0
for f in "${files[@]}"; do
  is_test_path "$f" && has_test=1
  is_source_file "$f" && ! rust_has_inline_tests "$f" && has_source=1
done
if [ "$has_source" -eq 1 ] && [ "$has_test" -eq 0 ]; then
  recent_local_test=""
  # Scan only when it can change the outcome: a test file named in the pathspec never reaches
  # this block, and --force coverage-tests overrides the refusal whether or not a local test
  # exists, so neither pays for the walk.
  if [ "$local_only_repo" -eq 1 ] && ! has_force coverage-tests; then
    # (ii) the ordinary "no test file in the pathspec" refusal below does not apply
    # the same way in a local-only-tests repo, since a test there is BY DESIGN never meant to
    # reach the pathspec - it is replaced with "a local test file was touched recently", proof
    # Claude did write and run one, just not commit it.
    recent_local_test=$(find_recent_local_test) || true
  fi
  if [ -n "$recent_local_test" ]; then
    printf '[coverage-tests-check] clean (local-only-tests repo: %s was modified in the last 24h, untracked/ignored and deliberately kept off the pathspec)\n' "$recent_local_test"
  elif has_force coverage-tests; then
    printf '[coverage-tests-check] OVERRIDDEN (--force coverage-tests): pathspec changes non-test source file(s) and touches no test file\n'
  else
    printf '[coverage-tests-check] REFUSED: pathspec changes non-test source file(s) and touches no test file - write the test that fails without this change, or rerun with --force coverage-tests if the change is untestable: %s\n' "${files[*]}"
    exit 1
  fi
else
  printf '[coverage-tests-check] clean\n'
fi

# --- commit by pathspec, never stage-then-commit ---
# Each -m lands as its own paragraph (git joins them with a blank line), matching
# `git commit -m A -m B`'s own subject+body shape - todo 1109.
commit_msg_args=()
for m in "${messages[@]}"; do commit_msg_args+=(-m "$m"); done

has_index_removed=0
for f in "${files[@]}"; do
  [ "${class_of[$f]}" = "index-removed" ] && has_index_removed=1
done

# A mode change that only the real index holds. With core.fileMode=false (NTFS) git has no
# executable bit to read from the working tree, so `git commit -- <paths>` rebuilds each path's
# entry from HEAD's mode and silently drops a `git update-index --chmod=+x` (a script that must
# be executable on a Linux runner then ships as 100644). `diff --cached --raw` lists exactly
# the staged mode changes in one call; the plumbing commit below replays them into its
# throwaway index. fileMode=true repos are left alone: there the working tree is the truth.
declare -A mode_fix=()
# --type=bool normalises False/0/no/off; an unparsable value errors to empty, i.e. not false.
if [ "$(git_c config --type=bool --get core.fileMode 2>/dev/null)" = "false" ]; then
  while IFS= read -r -d '' meta && IFS= read -r -d '' mpath; do
    read -r old_mode new_mode _ _ _ <<<"${meta#:}"
    [ -n "${class_of[$mpath]:-}" ] || continue
    case "${class_of[$mpath]}" in live|untracked) ;; *) continue ;; esac
    # A new file staged as plain 100644 is what `git add` produces anyway; only an exec bit
    # (or its removal from a path HEAD holds as 100755) needs replaying.
    if [ "$new_mode" = 100755 ] && [ "$old_mode" != 100755 ]; then
      mode_fix["$mpath"]=+x
    elif [ "$new_mode" = 100644 ] && [ "$old_mode" = 100755 ]; then
      mode_fix["$mpath"]=-x
    fi
  done < <(git_c diff --cached --raw -z --no-renames 2>/dev/null)
fi

if [ "$has_index_removed" -eq 1 ] || [ "${#mode_fix[@]}" -gt 0 ]; then
  if [ "$head_unborn" -eq 1 ]; then
    # The plumbing commit seeds its index from HEAD and parents on it; neither exists for a root
    # commit, and silently dropping the exec bit would ship a script as 100644.
    printf '[commit] ERROR: a staged mode change cannot be kept on an unborn HEAD (the plumbing commit needs a parent): make the root commit with `git commit` by hand, or commit without the exec bit and add it in a second commit\n'
    exit 2
  fi
  if [ "${#mode_fix[@]}" -gt 0 ]; then
    printf '[commit] staged mode change(s) kept via a plumbing commit (pre-commit hooks do not run): %s\n' "${!mode_fix[*]}"
  fi
  # A plain `git commit -- <pathspec>` cannot express an index-only removal - it
  # records the NAMED paths' current WORKING-TREE content, never the index, so a `git rm
  # --cached` path whose file is still on disk unchanged comes back exactly as it was (the
  # untrack never lands), and if the path is also newly gitignored, staging it via `git add`
  # first (the plain "untracked" path below) fails outright. Build the target tree by hand
  # instead: seed a throwaway index from HEAD, replay each pathspec file's intended end state
  # into it (working-tree content for a live/untracked file, a removed entry for anything
  # deleted OR index-only-removed), write-tree, commit-tree with HEAD as the parent, then move
  # the branch ref with the same old-value-checked `update-ref` form as the atomic recipe in
  # `snippets/auto-commit.md`'s Case A. `git reset -- <files>` afterward syncs the REAL index's
  # entries for just these paths to the new HEAD - the same partial-commit side effect a normal
  # pathspec commit already has - without reading or touching anything else a peer may have
  # staged in that same real index.
  tmp_index=$(mktemp) || { printf '[commit] ERROR: could not create a temporary index file\n'; exit 2; }
  rm -f "$tmp_index"
  if ! GIT_INDEX_FILE="$tmp_index" git_c read-tree HEAD; then
    printf '[commit] ERROR: could not seed a temporary index from HEAD\n'
    rm -f "$tmp_index"
    exit 2
  fi
  plumbing_err=0
  for f in "${files[@]}"; do
    case "${class_of[$f]}" in
      live|untracked)
        if ! GIT_INDEX_FILE="$tmp_index" git_c add -- "$f" >/dev/null 2>&1; then
          printf '[commit] ERROR: could not stage %s into the temporary index\n' "$f"
          plumbing_err=1
        elif [ -n "${mode_fix[$f]:-}" ] && ! GIT_INDEX_FILE="$tmp_index" git_c update-index --chmod="${mode_fix[$f]}" -- "$f" >/dev/null 2>&1; then
          printf '[commit] ERROR: could not set the mode of %s in the temporary index\n' "$f"
          plumbing_err=1
        fi
        ;;
      deleted-staged|deleted-unstaged|index-removed)
        if ! GIT_INDEX_FILE="$tmp_index" git_c rm --cached --ignore-unmatch -- "$f" >/dev/null 2>&1; then
          printf '[commit] ERROR: could not remove %s from the temporary index\n' "$f"
          plumbing_err=1
        fi
        ;;
    esac
  done
  if [ "$plumbing_err" -eq 1 ]; then
    rm -f "$tmp_index"
    exit 2
  fi
  new_tree=$(GIT_INDEX_FILE="$tmp_index" git_c write-tree 2>&1)
  rm -f "$tmp_index"
  if [ -z "$new_tree" ]; then
    printf '[commit] ERROR: write-tree failed:\n%s\n' "$new_tree"
    exit 2
  fi
  new_commit=$(git_c commit-tree "$new_tree" -p "$actual_sha" "${commit_msg_args[@]}" 2>&1)
  if [ -z "$new_commit" ]; then
    printf '[commit] ERROR: commit-tree failed:\n%s\n' "$new_commit"
    exit 2
  fi
  if ! git_c update-ref -m "commit-pathspec: plumbing commit (index-only removal or staged mode change)" "refs/heads/$actual_branch" "$new_commit" "$actual_sha" >/dev/null 2>&1; then
    printf '[commit] ERROR: update-ref failed to advance %s to %s\n' "$actual_branch" "$new_commit"
    exit 2
  fi
  if paths_over_budget "${files[@]}"; then
    git_c reset --pathspec-from-file="$work_dir/files.nul" --pathspec-file-nul >/dev/null 2>&1
  else
    git_c reset -- "${files[@]}" >/dev/null 2>&1
  fi
  printf '[commit] committed\n'
  git_c rev-parse HEAD
else
  # One `git add` for every untracked entry instead of one process each; the per-entry loop only
  # runs after a failure, to name the entry git refused.
  to_stage=()
  for f in "${files[@]}"; do
    [ "${class_of[$f]}" = "untracked" ] && to_stage+=("$f")
  done
  if [ "${#to_stage[@]}" -gt 0 ]; then
    printf '%s\0' "${to_stage[@]}" > "$work_dir/stage.nul"
    # A transient failure (a peer holding index.lock) can fail the batch and still let every
    # per-entry add succeed; the commit then goes ahead rather than leaving them staged.
    if ! GIT_LITERAL_PATHSPECS=1 git_c add --pathspec-from-file="$work_dir/stage.nul" --pathspec-file-nul >/dev/null 2>&1; then
      for f in "${to_stage[@]}"; do
        if ! git_c add -- "$f" >/dev/null 2>&1; then
          printf '[commit] ERROR: could not stage untracked file %s\n' "$f"
          exit 2
        fi
      done
    fi
  fi
  if paths_over_budget "${files[@]}"; then
    commit_out=$(git_c commit "${commit_msg_args[@]}" --pathspec-from-file="$work_dir/files.nul" --pathspec-file-nul 2>&1); commit_rc=$?
  else
    commit_out=$(git_c commit "${commit_msg_args[@]}" -- "${files[@]}" 2>&1); commit_rc=$?
  fi
  if [ "$commit_rc" -ne 0 ]; then
    printf '[commit] ERROR: git commit failed:\n%s\n' "$commit_out"
    exit 2
  fi
  printf '[commit] committed\n'
  git_c rev-parse HEAD
fi
