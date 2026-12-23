"""Discovery pass for /zirtue-release-backfill (SKILL.md steps 3, 4, 4b, 6-8). Read-only.

Usage:
    python -I scan.py --repos zng-app,zng-admin,zng-biller [--repos-root DIR] [--cache-dir DIR]
                      [--state "Testing"] [--no-fetch] > scan.json

Prints one JSON document: tickets grouped into the step 8 buckets, the Release labels the run
would need created, and every dropped / skipped id with its reason. Nothing is written to
Shortcut or to a repo; story JSON is cached to <cache-dir>/sc_story_<id>.json for the apply step.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rb_lib as rb  # noqa: E402

DEV_AUTHOR = "JosipMuzicZirtue"
DEFAULT_REPOS_ROOT = "C:/Users/tecno/Desktop/Projects"
API_REPO = "zng-api"
# Shortcut label prefix per repo; zng-api tags carry no +build number but share the label shape.
LABEL_PREFIX = {"zng-app": "FE", "zng-admin": "Admin", "zng-biller": "Biller", "zng-api": "API"}
TECH_AREA_DEFAULT = {
    "zng-app": "6881029c-3921-4900-ad9a-197d3755d25f",
    "zng-admin": "6216069e-e33b-44b0-a3d8-15a130a5a88b",
    "zng-biller": "6a0366ad-d4ea-407a-bec3-d1aa9c11e99f",
}
SKILL_SET_FRONTEND = "6216069e-e3ed-403b-804c-f678c58b61a7"
PRIORITY_MEDIUM = "6260361c-7ae3-4d8f-9594-fdff9c39fe4e"
STATE_NAMES = {
    rb.STATE_BACKLOG: "Backlog",
    rb.STATE_TODO: "To Do",
    rb.STATE_IN_PROGRESS: "In Progress",
    rb.STATE_PR_REVIEW: "PR Review",
    rb.STATE_TESTING: "Testing",
    rb.STATE_BLOCKED: "Blocked",
    rb.STATE_READY: "Ready for deploy",
    rb.STATE_ON_HOLD: "On hold",
    rb.STATE_COMPLETE: "Complete",
    rb.STATE_WONT_DO: "Won't do",
}

NOT_SHIPPED = {"post_latest_tag", "unmerged", "needs_human"}
# Release is proposed only where a gate may set it (Gate A: Ready for deploy) or the report flags it.
PROPOSES_RELEASE = {"ready_release_unset", "ready_release_set", "partially_shipped"}

GitRunner = Callable[[str, List[str]], str]


def run_git(repo: str, args: List[str]) -> str:
    proc = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {repo}: {proc.stderr.strip()}")
    return proc.stdout


def discover_ids(repo: str, git: GitRunner = run_git) -> List[int]:
    """Every 5-digit ticket id in the dev's commits: `<id>:` subject prefixes plus bundled ids.

    The `\\b` anchors stop a 6-digit number yielding a phantom 5-digit id. The bundled pass
    over-collects on purpose; a story GET that 404s discards the false positives.
    """
    prefix = git(repo, ["log", "--all", f"--author={DEV_AUTHOR}", "--pretty=%s"])
    bundled = git(repo, ["log", "--all", f"--author={DEV_AUTHOR}", "--pretty=%s %b"])
    ids = set(int(m) for m in re.findall(r"^(\d{5}):", prefix, flags=re.M))
    ids |= set(int(m) for m in re.findall(r"\b\d{5}\b", bundled))
    return sorted(ids)


def find_shas(repo: str, ticket_id: int, git: GitRunner = run_git) -> List[str]:
    """Every commit naming the ticket: the `<id>:` prefix first, a broad grep only as fallback."""
    out = git(repo, ["log", "--all", "--format=%H", "-E", f"--grep=^{ticket_id}:"]).split()
    if not out:
        # Digit-class bounds instead of \\b: \\b is a GNU regex extension and is not portable to macOS git.
        out = git(repo, ["log", "--all", "--format=%H", "-E", f"--grep=(^|[^0-9]){ticket_id}([^0-9]|$)"]).split()
    return list(dict.fromkeys(out))


def version_tags(repo: str, git: GitRunner = run_git) -> List[str]:
    tags = git(repo, ["tag", "--sort=creatordate"]).split()
    return [t for t in tags if rb.VERSION_TAG_RE.match(t)]


def newest_tag(repo: str, sha: str, git: GitRunner = run_git) -> Optional[str]:
    """Newest version tag containing the sha (the dev's rule: Release = newest containing tag)."""
    tags = [t for t in git(repo, ["tag", "--contains", sha, "--sort=creatordate"]).split() if rb.VERSION_TAG_RE.match(t)]
    return tags[-1] if tags else None


def on_deploy_branch(repo: str, sha: str, git: GitRunner = run_git) -> bool:
    for line in git(repo, ["branch", "-a", "--contains", sha]).splitlines():
        name = line.strip().lstrip("*+ ").split(" -> ")[0]  # `+` marks a branch checked out in another worktree
        if re.search(r"(^|/)(main|develop)$", name):
            return True
    return False


def label_for(repo: str, tag: str) -> str:
    return f"{LABEL_PREFIX[repo]} {tag[1:]}"


def scope_decision(story: dict, fe_shas: int, api_shas: int) -> Dict[str, Any]:
    """The FE-vs-BE scope rule (SKILL.md step 9): decided by the work, never by the card owner.

    Dropped: a `BE:` title, another workflow, or commits that exist only in zng-api. Kept:
    anything else, with an `owned_by` flag when the dev is not an owner of the card.
    """
    if story.get("workflow_id") not in (None, rb.CORE_WORKFLOW_ID):
        return {"keep": False, "reason": "other workflow"}
    if story.get("name", "").lstrip().upper().startswith("BE:"):
        return {"keep": False, "reason": "BE: title"}
    if api_shas and not fe_shas:
        return {"keep": False, "reason": "commits only in zng-api"}
    owners = story.get("owner_ids") or []
    flag = {"keep": True}
    if owners and rb.DEV_ID not in owners:
        flag["owned_by"] = owners
    return flag


def missing_fields(story: dict, repo: Optional[str]) -> Dict[str, Any]:
    """Step 7: which scope fields are empty, with the safe default where there is one."""
    have = {cf["field_id"] for cf in story.get("custom_fields", []) if cf.get("value_id")}
    proposals = {}
    if rb.SKILL_SET_FIELD not in have:
        proposals[rb.SKILL_SET_FIELD] = SKILL_SET_FRONTEND
    if rb.TECH_AREA_FIELD not in have and repo in TECH_AREA_DEFAULT:
        proposals[rb.TECH_AREA_FIELD] = TECH_AREA_DEFAULT[repo]
    if rb.PRIORITY_FIELD not in have:
        proposals[rb.PRIORITY_FIELD] = PRIORITY_MEDIUM
    return {
        "missing": [
            name
            for name, fid in (
                ("Skill Set", rb.SKILL_SET_FIELD),
                ("Technical Area", rb.TECH_AREA_FIELD),
                ("ZNG: Product Area", rb.PRODUCT_AREA_FIELD),
                ("Priority", rb.PRIORITY_FIELD),
            )
            if fid not in have
        ]
        + (["Estimate"] if story.get("estimate") is None else []),
        "proposed_fields": [{"field_id": f, "value_id": v} for f, v in proposals.items()],
    }


def classify(
    story: dict,
    shas: List[Dict[str, Any]],
    rejected: Optional[dict],
    release_names: Dict[str, str],
    never_deployed: bool,
) -> "tuple[str, Optional[str]]":
    """Return (bucket, proposed_release_label) for one in-scope ticket. See SKILL.md step 8."""
    state = story["workflow_state_id"]
    tagged = [s for s in shas if s["tag"]]
    if never_deployed:
        return "never_deployed", None
    if not shas:
        return "needs_human", None
    if not tagged:
        return ("post_latest_tag" if any(s["on_deploy"] for s in shas) else "unmerged"), None
    # Rejection is checked for shipped work only (SKILL.md 4.3 and 4.5): unshipped work is out of scope anyway.
    if rejected:
        return "rejected", None
    proposed = tagged[-1]["label"]
    if len(tagged) < len(shas):
        return "partially_shipped", proposed
    current = release_names.get(rb.release_value(story) or "", "")
    has_release = bool(rb.CONCRETE_RELEASE_RE.match(current))
    if state == rb.STATE_READY:
        return ("ready_release_set" if has_release else "ready_release_unset"), proposed
    if state in rb.EARLY_STATES:
        return "shipped_early", proposed
    if state == rb.STATE_TESTING:
        return "shipped_testing", proposed
    return "shipped_untouched", proposed


def scan(
    client: "rb.Shortcut",
    repos: List[str],
    repos_root: str,
    cache_dir: Path,
    git: GitRunner = run_git,
    state_filter: Optional[int] = None,
) -> Dict[str, Any]:
    paths = {r: f"{repos_root}/{r}" for r in repos}
    repo_tags = {r: version_tags(p, git) for r, p in paths.items()}
    api_path = f"{repos_root}/{API_REPO}"

    ids = sorted({i for p in paths.values() for i in discover_ids(p, git)})
    enum = client.get(f"/custom-fields/{rb.RELEASE_FIELD}")
    release_names = {v["id"]: v["value"] for v in enum["values"]}
    enum_labels = set(release_names.values())

    out: Dict[str, Any] = {"buckets": {}, "dropped": [], "skipped": [], "enum_labels_missing": []}
    cache_dir.mkdir(parents=True, exist_ok=True)

    def story_of(sid: int) -> Optional[dict]:
        try:
            story = client.get(f"/stories/{sid}")
        except rb.NotFound:
            return None
        (cache_dir / f"sc_story_{sid}.json").write_text(json.dumps(story), encoding="utf-8")
        return story

    def add(bucket: str, item: Dict[str, Any]) -> None:
        out["buckets"].setdefault(bucket, []).append(item)

    for sid in ids:
        story = story_of(sid)
        if story is None:
            out["skipped"].append({"id": sid, "reason": "404, not a story id"})
            continue
        if story["workflow_state_id"] in rb.TERMINAL_STATES:
            out["skipped"].append({"id": sid, "reason": "terminal state"})
            continue

        shas: List[Dict[str, Any]] = []
        for repo, path in paths.items():
            for sha in find_shas(path, sid, git):
                tag = newest_tag(path, sha, git) if repo_tags[repo] else None
                shas.append(
                    {
                        "repo": repo,
                        "sha": sha,
                        "tag": tag,
                        "label": label_for(repo, tag) if tag else None,
                        "on_deploy": on_deploy_branch(path, sha, git),
                    }
                )
        api_shas = len(find_shas(api_path, sid, git)) if Path(api_path).exists() else 0
        scope = scope_decision(story, len(shas), api_shas)
        if not scope["keep"]:
            out["dropped"].append({"id": sid, "title": story["name"], "reason": scope["reason"]})
            continue

        rejected = rb.rejection(client.get(f"/stories/{sid}/history"))
        # Sorted by position in each repo's own tag list, so the last tagged sha is the newest
        # containing tag (step 4.4c: Release = newest containing tag, never the first).
        shas.sort(key=lambda s: (s["tag"] is not None, repo_tags[s["repo"]].index(s["tag"]) if s["tag"] else -1))
        repos_in = [r for r in repos if any(s["repo"] == r for s in shas)]
        never_deployed = bool(shas) and all(not repo_tags[s["repo"]] for s in shas)
        bucket, proposed = classify(story, shas, rejected, release_names, never_deployed)
        tagged = [s for s in shas if s["tag"]]
        primary_repo = tagged[-1]["repo"] if tagged else (repos_in[0] if repos_in else None)

        if state_filter is not None and story["workflow_state_id"] != state_filter:
            out["skipped"].append({"id": sid, "reason": "state filter"})
            continue
        if bucket in NOT_SHIPPED and state_filter is None:
            # Step 4.5: unshipped work is only in scope for an intentional `--state` audit.
            out["skipped"].append({"id": sid, "reason": bucket})
            continue

        item: Dict[str, Any] = {
            "id": sid,
            "title": story["name"],
            "state": STATE_NAMES.get(story["workflow_state_id"], str(story["workflow_state_id"])),
            "state_id": story["workflow_state_id"],
            "proposed_release": proposed if bucket in PROPOSES_RELEASE else None,
            "release_set": release_names.get(rb.release_value(story) or ""),
            "evidence": [{"repo": s["repo"], "sha": s["sha"][:10], "tag": s["tag"]} for s in shas],
            "multi_repo": len(repos_in) > 1,
        }
        if item["multi_repo"] and bucket in PROPOSES_RELEASE:
            # Tag recency cannot be compared across repos, and Shortcut holds one Release per ticket:
            # list the newest label per repo and let the dev pick (SKILL.md step 6, `multi-repo`).
            newest = {s["repo"]: s["label"] for s in tagged}
            item["proposed_release"] = None
            item["proposals"] = [{"repo": r, "label": lbl} for r, lbl in newest.items()]
        if scope.get("owned_by"):
            item["owned_by"] = scope["owned_by"]
        if rejected:
            item["rejected"] = rejected
        item.update(missing_fields(story, primary_repo))
        if item.get("owned_by"):
            item["proposed_fields"] = []  # Gate C fills only the dev's own tickets
        add(bucket, item)

    # Step 4b: Ready for deploy owned by the dev, no commit in step 3's list. The search index lags
    # (a story moved to Complete minutes ago still showed up), so each hit is re-fetched live.
    found = set(ids)
    query = 'owner:josipmui state:"Ready for deploy"'
    for hit in _search_all(client, f"/search/stories?query={_urlquote(query)}&page_size=25"):
        sid = hit["id"]
        if sid in found:
            continue
        if state_filter is not None and state_filter != rb.STATE_READY:
            break
        story = story_of(sid)
        if story is None or story["workflow_state_id"] != rb.STATE_READY:
            continue
        scope = scope_decision(story, 0, 0)
        if not scope["keep"]:
            out["dropped"].append({"id": sid, "title": story["name"], "reason": scope["reason"]})
            continue
        item = {"id": sid, "title": story["name"], "state": "Ready for deploy", "state_id": story["workflow_state_id"]}
        if scope.get("owned_by"):
            item["owned_by"] = scope["owned_by"]
        rej = rb.rejection(client.get(f"/stories/{sid}/history"))
        if rej:
            item["rejected"] = rej
            add("rejected", item)
        else:
            add("ready_no_commit", item)

    proposed_labels = set()
    for bucket in PROPOSES_RELEASE:
        for i in out["buckets"].get(bucket, []):
            proposed_labels.update(
                [i["proposed_release"]] if i.get("proposed_release") else [p["label"] for p in i.get("proposals", [])]
            )
    out["enum_labels_missing"] = sorted(proposed_labels - enum_labels)
    return out


def _search_all(client: "rb.Shortcut", path: str) -> List[dict]:
    """Every hit of a story search, following the `next` cursor (a page holds at most 25)."""
    hits: List[dict] = []
    while path:
        page = client.get(path)
        hits.extend(page.get("data", []))
        nxt = page.get("next")
        path = nxt.split("/api/v3", 1)[1] if nxt and "/api/v3" in nxt else None
    return hits


def _urlquote(text: str) -> str:
    from urllib.parse import quote

    return quote(text, safe="")


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repos", default="zng-app,zng-admin,zng-biller")
    ap.add_argument("--repos-root", default=DEFAULT_REPOS_ROOT)
    ap.add_argument("--cache-dir", default=str(rb.default_cache_dir()))
    ap.add_argument("--state", help="literal workflow state name to narrow the run to")
    ap.add_argument("--no-fetch", action="store_true", help="skip `git fetch --tags`")
    args = ap.parse_args(argv)

    repos = [r.strip() for r in args.repos.split(",") if r.strip()]
    unknown = [r for r in repos if r not in LABEL_PREFIX or r == API_REPO]
    if unknown:
        sys.exit(f"unsupported repos {unknown}; scan covers zng-app, zng-admin, zng-biller")
    state_filter = None
    if args.state:
        by_name = {v.lower(): k for k, v in STATE_NAMES.items()}
        if args.state.lower() not in by_name:
            sys.exit(f"unknown state {args.state!r}; known: {sorted(STATE_NAMES.values())}")
        state_filter = by_name[args.state.lower()]

    if not args.no_fetch:
        for r in repos + [API_REPO]:
            path = f"{args.repos_root}/{r}"
            if Path(path).exists():
                # A failed fetch means stale tags; stop instead of reasoning against old state.
                run_git(path, ["fetch", "--tags", "--quiet"])

    client = rb.Shortcut(rb.load_token())
    result = scan(client, repos, args.repos_root, Path(args.cache_dir), state_filter=state_filter)
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
