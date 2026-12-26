#!/usr/bin/env bash
# Prefilter gate: runs comment-tense.sh, em-dash.sh, secret-scan.sh, todo-ref.sh; exits non-zero
# if any prints or errors, so `prefilter-gate.sh <files> && git commit ...` structurally blocks a
# flagged diff. Wraps those scripts unchanged - they still work standalone. todo-ref.sh flags an
# added code comment that names a backlog item by its numeric id; like comment-tense.sh it is
# fix-and-continue, not a STOP like secret-scan.sh.

# Usage: prefilter-gate.sh [-C <repo>|--repo <repo>] <file> [<file> ...]   working-tree mode
#        prefilter-gate.sh [-C <repo>] --paths-from-file <list>            same, the paths NUL-separated in a file
#        prefilter-gate.sh --range <base>                                  range mode, forwarded as-is
# --paths-from-file exists for a path list too long for one Windows command line (~32K characters);
# the wrapped scripts get the same list the same way once it outgrows PREFILTER_ARGV_BUDGET.
# Exit 0 = clean, 1 = a prefilter flagged something, 2 = could not run (bad path, no repo found).
set -uo pipefail

# Fail closed: this script needs bash 4+ (declare -A, mapfile, readarray). Under macOS's stock 3.2
# those die mid-run and the last command's status (0) used to leave the script, so the chained
# `&& git commit` ran with every scan skipped (todo 869). Exit 2 = could not run.
if [ "${BASH_VERSINFO[0]:-0}" -lt 4 ]; then
  printf 'ERROR: prefilter-gate.sh needs bash 4 or newer, found %s; the commit gate cannot run, so the commit is blocked. On the Mac use PATH="$HOME/.local/bin:$PATH" (bash 5).\n' "${BASH_VERSION:-unknown}"
  exit 2
fi

# Suppresses only the "LF will be replaced by CRLF" / "CRLF will be replaced by LF" class of
# warning: every wrapped script below (comment-tense.sh, em-dash.sh, secret-scan.sh)
# diffs a tracked file via plain `git diff`, which re-triggers core.safecrlf's
# default "warn" once per file in an autocrlf repo - none of those scripts are touched here, so
# the suppression goes through the environment (GIT_CONFIG_*, same as a global `-c` on every git
# call they make) instead of a per-call flag. =false only drops the warning text; it never turns
# a prior success into a failure the way =true could, so exit codes are unaffected.
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0=core.safecrlf
export GIT_CONFIG_VALUE_0=false

dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$dir/_prefilter-lib.sh" || { printf 'ERROR: missing prefilter lib: %s/_prefilter-lib.sh\n' "$dir"; exit 2; }
status=0
repo=""

# run_prefilter <script> <repo or ""> <paths...>: one wrapped script over the paths, as argv while
# that fits and through --paths-from-file once it would not.
run_prefilter() {
  local script="$1" target="$2" pf rc
  shift 2
  local pre=()
  [ -n "$target" ] && pre=(--repo "$target")
  if ! paths_over_budget "$@"; then
    bash "$dir/$script" "${pre[@]}" "$@"
    return
  fi
  pf=$(mktemp) || { printf 'ERROR: could not create a temporary path list\n'; return 2; }
  printf '%s\0' "$@" > "$pf"
  bash "$dir/$script" "${pre[@]}" --paths-from-file "$pf"
  rc=$?
  rm -f "$pf"
  return $rc
}

# Reads a leading `--paths-from-file <list>` into the positional parameters. Inline at both call
# sites below because `set --` inside a function would not reach the script's own "$@".
if [ "${1:-}" = "--paths-from-file" ]; then
  mapfile -d '' -t _pf_paths < "${2:-/dev/null}"
  shift 2
  set -- "${_pf_paths[@]}" "$@"
fi

if [ "${1:-}" = "-C" ] || [ "${1:-}" = "--repo" ]; then
  repo="${2:-}"
  shift 2
  if ! git -C "$repo" rev-parse --show-toplevel >/dev/null 2>&1; then
    printf 'ERROR: %s is not a git repository\n' "$repo"
    exit 2
  fi
  if [ "${1:-}" = "--paths-from-file" ]; then
    mapfile -d '' -t _pf_paths < "${2:-/dev/null}"
    shift 2
    set -- "${_pf_paths[@]}" "$@"
  fi
elif [ "${1:-}" != "--range" ] && [ $# -gt 0 ]; then
  # A path inside a submodule resolves to the SUBMODULE's own root, not the parent's, so
  # keying off argv[1] alone (as 447 did) leaves any other group's paths silently unresolved
  # (todo 412). Group every path by its own resolved repo instead.
  cwd_repo=$(git rev-parse --show-toplevel 2>/dev/null)
  declare -A group_paths
  # "${!group_paths[@]}" is hash-bucket order, not insertion order, so a multi-repo report
  # was not diffable run to run (todo 802). Track first-seen order in a plain array instead.
  declare -a repo_order=()
  for a in "$@"; do
    if [ -e "$a" ]; then
      # A directory argument that IS a submodule root resolves via its own toplevel, not its
      # parent's, or the whole submodule reads back as one gitlink entry (todo 801).
      if [ -d "$a" ]; then
        arg_repo=$(git -C "$a" rev-parse --show-toplevel 2>/dev/null)
      else
        arg_repo=$(git -C "$(dirname -- "$a")" rev-parse --show-toplevel 2>/dev/null)
      fi
    else
      # Missing from disk: `git rm` can delete the last file in a directory and take the
      # directory with it, so even dirname's OWN dirname can be gone (todo 944). Walk up to
      # the nearest surviving ancestor to resolve a repo, then ask the INDEX (not the working
      # tree) whether git still tracks this exact path - that is the mechanical line between
      # "legitimately gone" and "typo'd path, wrong cwd".
      probe="$(dirname -- "$a")"
      while [ -n "$probe" ] && [ "$probe" != "." ] && [ "$probe" != "/" ] && [ ! -d "$probe" ]; do
        probe="$(dirname -- "$probe")"
      done
      [ -d "$probe" ] || probe="."
      probe_repo=$(git -C "$probe" rev-parse --show-toplevel 2>/dev/null)
      known=""
      if [ -n "$probe_repo" ]; then
        # Two different deletions reach here and NEITHER check sees both, so ask both. A
        # `git rm` drops the path from the index, so ls-files misses it but `diff --cached`
        # reports `D`. An archive helper that moves the file and only `git add`s the
        # destination leaves the source deletion UNSTAGED, so `diff --cached` reports nothing
        # while ls-files still finds the path in the index. A path git never knew answers to
        # neither, which is what keeps a typo an exit 2.
        if [ "$(git -C "$probe_repo" diff --cached --name-status -- "$a" 2>/dev/null | cut -f1)" = "D" ]; then
          known=1
        elif git -C "$probe_repo" ls-files --error-unmatch -- "$a" >/dev/null 2>&1; then
          known=1
        fi
      fi
      if [ -n "$known" ]; then
        # A deleted file has no content left for em-dash/comment-tense/secret-scan to read -
        # skip it silently and keep scanning the rest of the pathspec.
        continue
      fi
      # Missing and untracked: a real invocation error (typo, wrong cwd). Force the same
      # ERROR/exit-2 path below even though some ancestor happened to resolve.
      arg_repo=""
    fi
    if [ -z "$arg_repo" ]; then
      printf 'ERROR: could not find a git repository for %s\n' "$a"
      exit 2
    fi
    if [ "$arg_repo" = "$cwd_repo" ]; then
      # A directory that is not a submodule root can still CONTAIN one further down (`vendor/`,
      # or the repo root); reading it as a plain path would silently skip that submodule's diff.
      # Refuse instead of guessing, and name what was skipped.
      if [ -d "$a" ]; then
        subs=$(git ls-files -s -- "$a" 2>/dev/null | grep '^160000' | cut -f2-)
        if [ -n "$subs" ]; then
          printf 'ERROR: %s contains submodule(s) a directory argument cannot resolve, pass their paths directly: %s\n' \
            "$a" "$(printf '%s' "$subs" | tr '\n' ' ')"
          exit 2
        fi
      fi
      rel="$a"
    else
      # `git -C <repo> diff` resolves pathspecs against the NEW cwd, not the caller's, so a
      # parent-relative path silently misses once forwarded - rebuild it relative to its own root.
      if [ -d "$a" ]; then
        prefix=$(git -C "$a" rev-parse --show-prefix 2>/dev/null)
        rel="${prefix%/}"
        [ -z "$rel" ] && rel="."
      else
        prefix=$(git -C "$(dirname -- "$a")" rev-parse --show-prefix 2>/dev/null)
        rel="${prefix}$(basename -- "$a")"
      fi
    fi
    if [ -z "${group_paths[$arg_repo]+_}" ]; then
      repo_order+=("$arg_repo")
    fi
    group_paths["$arg_repo"]+="$rel"$'\n'
  done

  # cwd's section is the byte-identical hot path readers expect at the top; everything else
  # follows in the order its first path argument appeared.
  ordered_keys=()
  if [ -n "$cwd_repo" ] && [ -n "${group_paths[$cwd_repo]+_}" ]; then
    ordered_keys+=("$cwd_repo")
  fi
  for repo_key in "${repo_order[@]}"; do
    [ "$repo_key" = "$cwd_repo" ] || ordered_keys+=("$repo_key")
  done

  for repo_key in "${ordered_keys[@]}"; do
    readarray -t rels <<<"${group_paths[$repo_key]}"
    paths=()
    for r in "${rels[@]}"; do [ -n "$r" ] && paths+=("$r"); done
    for script in comment-tense.sh em-dash.sh secret-scan.sh todo-ref.sh; do
      if [ "$repo_key" = "$cwd_repo" ]; then
        out=$(run_prefilter "$script" "" "${paths[@]}")
      else
        out=$(run_prefilter "$script" "$repo_key" "${paths[@]}")
      fi
      rc=$?
      if [ -n "$out" ] || [ "$rc" -ne 0 ]; then
        # cwd's own repo prints the plain header so this stays byte-identical to before todo
        # 412; a forwarded repo (submodule or otherwise) names itself in the header.
        if [ "$repo_key" = "$cwd_repo" ]; then
          printf '=== %s ===\n%s\n' "$script" "$out"
        else
          printf '=== %s (%s) ===\n%s\n' "$script" "$repo_key" "$out"
        fi
        status=1
      fi
    done
  done
  exit $status
fi

for script in comment-tense.sh em-dash.sh secret-scan.sh todo-ref.sh; do
  out=$(run_prefilter "$script" "$repo" "$@")
  rc=$?
  if [ -n "$out" ] || [ "$rc" -ne 0 ]; then
    printf '=== %s ===\n%s\n' "$script" "$out"
    status=1
  fi
done

exit $status
