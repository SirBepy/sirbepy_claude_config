"""Data dump and mechanical checks for /grill (spec: the skill's SKILL.md and suspect.md).

Subcommands:
  dump            writes chats/clusters/complaints/git/phase0/sources/todos/goal JSONL plus summary.md into --out
  check-receipts  verifies every candidate's receipt quote is really on its file:line
  gate            checks the main chat's L2 rows before refuters run
  cost            prints one cost line for a session and its subagents, writes nothing

Stdlib only; run with `python -I`. `dump` writes only inside --out, the rest write nothing.
Every JSONL file holds one object per physical line, so any number in it is a citable
file:line receipt.
"""

import argparse
import glob
import json
import math
import os
import re
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

# Short, common English words that would otherwise make unrelated decisions look alike.
STOP_WORDS = frozenset("""
the and for are but not you all any can was one our out has have this that with from they
will would should could what which when where who why how its into than then them there these
those about just also yes does did
""".split())

COMPLAINT_REGEXES = [re.compile(p, re.IGNORECASE) for p in (
    r"\b(wrong|broken|doesn'?t work|not working|still (fails|broken|wrong))\b",
    r"\b(revert|undo|roll ?back|scrap (that|it))\b",
    r"\b(why (did|is|are) (you|it)|i (told|said|asked) you)\b",
    r"\b(keeps? (doing|happening|breaking|failing|asking)|every (single )?time|already (said|told|asked)|yet again)\b",
    r"\b(too (much|many|slow|long|noisy)|annoying|useless|pointless)\b",
    r"\b(not what (i|we) (asked|meant|wanted)|that'?s not what|that is not what)\b",
    r"\bi (don'?t|do not) (need|want|use|read)\b",
)]

ARCHIVE_HEADER = "| slug | surface | tag | lane | verdict | joe | todo | declined |"
EXAMINE_CAP = 40
IDLE_GAP_S = 600
LATER_FIX_DAYS = 21
CAPS = {"chats": 20, "clusters": EXAMINE_CAP, "complaints": 20, "git": 15, "logs": 30}
# `other` holds every transcript that neither owns a decisions log nor is a logged sub (gate
# chats, helper processes, plain CLI chats). Counting those as `main` put 499 chats in the main
# bucket of claude_usage_in_taskbar on 2026-11-12, when only 5 were real main chats.
KINDS = ("main", "sub-with-card", "sub-without-card", "other")
OTHER_STARTS = ("gate", "scheduled", "brief", "command", "plain")

# Card asks that are logistics, not product calls. On 2026-11-12 these took devil slots in
# claude_usage_in_taskbar ("May Claude edit that one file?", "Which of these lifts should
# Claude apply?"). Matched on the question's final ask line only.
NOISE_REGEXES = (
    # A permission ask points at specific things: "them", "that/those ... file(s)/branch/repro",
    # or a file name with an extension, so "May Claude add a branch protection rule?" stays in.
    # It is a heuristic ("remove that file upload feature" still matches); a misfiled call is
    # only ranked last and listed in the summary, never hidden.
    ("permission", re.compile(
        r"\bmay (claude|this sub|the sub) (edit|run|push|delete|touch|install|remove|add|use|change|"
        r"create|write|start|open|read|launch)\b(\s+\S+){0,4}?\s+"
        r"(them\b|(that|this|these|those)(\s+\S+)?\s+(files?|folders?|branch(es)?|repos?|worktrees?|repro)\b"
        r"|\S+\.(rs|ts|js|mjs|cjs|py|md|json|toml|ps1|sh|css|html)\b)",
        re.IGNORECASE)),
    ("lift", re.compile(r"\bwhich of these lifts\b", re.IGNORECASE)),
    # Operational asks: when to release, which lane or queue runs next, which chat Joe meant.
    # Round 1 (2026-11-13) found 8-11 of taskbar's clusters 26-40 were these. Same heuristic
    # limit as above: a misfiled product call is ranked last and listed, never hidden.
    ("release-timing", re.compile(
        r"\b(release|publish|deploy)\w*\b[^?]*\b(now|today|tonight|tomorrow|later|this week|next week|"
        r"wait|hold off|after|before|first)\b"
        r"|\bwhen (should|shall|do you want)\b[^?]*\b(release|publish|deploy|push)", re.IGNORECASE)),
    ("scheduling", re.compile(
        r"\b(which|what) (lane|queue|batch|todo)s?\b[^?]*\b(first|next|now|start|run|order)\b"
        r"|\b(start|spawn|run|queue|schedule)\b[^?]*\b(lane|queue|batch)s?\b[^?]*\b(now|next|first|after|later|tonight)\b",
        re.IGNORECASE)),
    ("clarification", re.compile(
        r"\bwhich (chat|session|sub|thread|one) (do you|did you|you) (mean|meant)\b|\bdo you mean\b"
        r"|\bwhich (chat|session|sub|thread)\b[^?]*\b(mean|meant|refer)", re.IGNORECASE)),
)

# Tools whose string inputs become another chat's user turn (a respawn brief, a scheduled
# prompt, a sub brief) or text Joe may paste back (a message, a card question). A sentence found
# there before Joe's turn is Claude's, not Joe's.
RELAY_TOOL = re.compile(r"respawn|spawn|subchat|schedul|cron|wakeup|send|post_message|message|question",
                        re.IGNORECASE)
# Shorter sentences ("Why?", "Done so far:") are too common to attribute to Claude.
RELAY_SENTENCE_MIN = 25
ZERO_WIDTH = re.compile("[​‌‍⁠﻿]")
# Machine-added blocks inside a user turn (slash-command context, reminders, card relays).
TAGGED_BLOCK = re.compile(r"<([a-zA-Z][\w-]*)\b[^>]*>.*?</\1>|<[a-zA-Z][\w-]*\b[^>]*/>", re.DOTALL)
SENTENCE_SPLIT = re.compile(r"(?<=[.?!:;])\s+|\n+")


def _default_projects():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude-personal")
    return Path(base) / "projects"


def _default_decisions():
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "claude-conductor" / "subchats"


DEFAULT_DIGESTS = Path.home() / ".claude" / "memory-archive" / "digests"
DEFAULT_ARCHIVE = Path.home() / ".claude" / ".claude" / "grill"


# ---------------------------------------------------------------- small helpers

def iter_lines(path):
    """Physical lines split on \\n only (binary iteration), so a stray \\r stays inside its
    line and line numbers match what a receipt check counts."""
    with open(path, "rb") as fh:
        for raw in fh:
            yield raw.rstrip(b"\n").decode("utf-8", "replace")


def _norm(p):
    return str(p).replace("/", "\\").rstrip("\\").lower()


def _under(path, base):
    """Whole-segment containment: C:\\a\\.claude never matches C:\\a\\.claude-personal."""
    n, b = _norm(path), _norm(base)
    return n == b or n.startswith(b + "\\")


def match_scope(cwd, scopes):
    """The longest scope containing cwd, so nested scopes never double-count.

    Conductor sub worktrees sit under `<scope>\\.claude\\worktrees\\`, so plain containment covers
    them: on 2026-11-12 every worktree or subchat cwd across all transcripts was under a repo's
    own `.claude\\worktrees` (or a cargo-scratch test repo), none under a separate root like D:\\subchats-*.
    """
    best = None
    if not cwd:
        return None
    for s in scopes:
        if _under(cwd, s) and (best is None or len(_norm(s)) > len(_norm(best))):
            best = s
    return best


def _parse_ts(s):
    if not isinstance(s, str) or not s:
        return None
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _round(x):
    return int(math.floor(x + 0.5))


def _folder_name(path):
    return re.split(r"[\\/]", str(path).rstrip("\\/"))[-1]


def scope_slug(scope):
    name = _folder_name(scope).lower()
    return "claude-tooling" if name == ".claude" else name


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=True)


def _write_jsonl(path, rows):
    with open(path, "w", encoding="ascii", newline="") as fh:
        for r in rows:
            fh.write(_dumps(r) + "\n")


def _read_jsonl(path):
    p = Path(path)
    if not p.is_file():
        return []
    rows = []
    for n, line in enumerate(iter_lines(p), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError as e:
                raise ValueError(f"{p}:{n} is not valid JSON ({e})") from None
    return rows


def first_cwd(path):
    """The first record that HAS a cwd: Conductor transcripts open with owner/queue records without one."""
    for line in iter_lines(path):
        if '"cwd"' not in line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("cwd"):
            return r["cwd"]
    return None


# ---------------------------------------------------------------- decisions logs and digests

_HEADER = re.compile(r"^## D(\d+) - (\w+) - (\d{4}-\d{2}-\d{2}) - (.*)$")
_FIELD = re.compile(r"^(Sub|Question|Answer|Decided|Ruled out|Closed by): ?(.*)$")


def parse_decisions(text, path):
    entries = []
    cur = None
    field = None
    for lineno, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        line = line.rstrip("\r")
        m = _HEADER.match(line)
        if m:
            cur = {"n": int(m.group(1)), "kind": m.group(2), "date": m.group(3), "line": lineno,
                   "label": m.group(4).strip(), "fields": {}, "lines": {}}
            entries.append(cur)
            field = None
            continue
        if cur is None:
            continue
        m = _FIELD.match(line)
        if m:
            field = m.group(1)
            cur["fields"][field] = [m.group(2)]
            cur["lines"][field] = lineno
            continue
        if field and (line.startswith("  ") or line.startswith("\t")):
            cur["fields"][field].append(line[2:] if line.startswith("  ") else line[1:])
            continue
        if not line.strip():
            field = None

    out = []
    for e in entries:
        f = {k: "\n".join(v).strip() for k, v in e["fields"].items()}
        out.append({
            "n": e["n"], "kind": e["kind"], "date": e["date"], "label": e["label"], "line": e["line"],
            # The header holds only date, kind and label; a receipt for what an entry says quotes
            # the first line of its question (card) or its decisions (finish).
            "text_line": e["lines"].get("Question") or e["lines"].get("Decided") or e["line"],
            "sub": f.get("Sub") or None, "question": f.get("Question", ""),
            "answer": f.get("Answer", ""), "answer_line": e["lines"].get("Answer"),
            "decided": f.get("Decided", ""),
            "ruled_out": f.get("Ruled out", ""), "superseded": "Closed by" in f,
            "ref": f"{path}#D{e['n']}",
        })
    return out


def parse_digest(text):
    d = {"title": "", "date": None, "repo": "", "session": "", "decided": []}
    section = None
    for line in text.replace("\r\n", "\n").split("\n"):
        s = line.strip()
        m = re.match(r"^# Digest:\s*(.*)$", s)
        if m and not d["title"]:
            d["title"] = m.group(1).strip()
            continue
        m = re.match(r"^- Date:\s*(\d{4}-\d{2}-\d{2})", s)
        if m and section is None:
            d["date"] = m.group(1)
            continue
        m = re.match(r"^- Repo:\s*(.*)$", s)
        if m and section is None:
            d["repo"] = m.group(1).strip()
            continue
        m = re.match(r"^- Session:\s*(\S+)", s)
        if m and section is None:
            d["session"] = m.group(1)
            continue
        if s.startswith("## "):
            section = s[3:].strip().lower()
            continue
        if section == "decided" and s:
            body = re.sub(r"^[-*]\s+", "", s)
            if body.lower().rstrip(".") == "none":
                continue
            for piece in re.split(r"(?=Joe:)", body):
                piece = piece.strip().lstrip("-* ").strip()
                if piece:
                    d["decided"].append(piece)
    return d


# ---------------------------------------------------------------- usage

def sum_usage(parent_lines, subagent_line_lists):
    usage = {}
    anon = 0
    stamps = []

    def eat(lines, is_parent):
        nonlocal anon
        for line in lines:
            # Subagent files only contribute usage, so their other records are never parsed.
            if '"usage"' not in line and (not is_parent or '"timestamp"' not in line):
                continue
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict):
                continue
            if is_parent:
                t = _parse_ts(r.get("timestamp"))
                if t is not None:
                    stamps.append((t, r["timestamp"]))
            msg = r.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("usage"), dict):
                # One API message is split over several records sharing message.id; the last one wins.
                key = msg.get("id")
                if not key:
                    anon += 1
                    key = f"__anon{anon}"
                usage[key] = msg["usage"]

    eat(parent_lines, True)
    for lines in subagent_line_lists:
        eat(lines, False)

    def total(k):
        return sum(int(u.get(k) or 0) for u in usage.values())

    inp, cw = total("input_tokens"), total("cache_creation_input_tokens")
    cr, out = total("cache_read_input_tokens"), total("output_tokens")
    stamps.sort(key=lambda x: x[0])
    wall = 0.0
    for (a, _), (b, _) in zip(stamps, stamps[1:]):
        gap = (b - a).total_seconds()
        if 0 < gap <= IDLE_GAP_S:
            wall += gap
    return {
        "input": inp, "cache_write": cw, "cache_read": cr, "output": out,
        "input_equiv": inp + 1.25 * cw + 0.1 * cr + 5 * out,
        "wall_s": wall,
        "first_ts": stamps[0][1] if stamps else None,
        "last_ts": stamps[-1][1] if stamps else None,
    }


def chat_kind(uuid, card_subs, finish_subs, stems):
    """A sub wins over owning a log (a sub that ran its own sub owns one too)."""
    if uuid in card_subs:
        return "sub-with-card"
    if uuid in finish_subs:
        return "sub-without-card"
    if uuid in stems:
        return "main"
    return "other"


def decisions_format_warnings(text, path, entries):
    """Format rot must not read as a quiet month: say so when a log's text does not parse."""
    warn = []
    name = Path(path).name
    bad = [ln.rstrip("\r") for ln in text.split("\n")
           if ln.startswith("## D") and not _HEADER.match(ln.rstrip("\r"))]
    if bad:
        warn.append(f"{name}: {len(bad)} entry header(s) not in the '## D<n> - <kind> - <date> - <label>' "
                    f"form were skipped, first: {bad[0][:80]}")
    kinds = sorted({e["kind"] for e in entries} - {"card", "finish"})
    if kinds:
        warn.append(f"{name}: unknown entry kind(s) {', '.join(kinds)}, read as neither card nor finish")
    blank = sum(1 for e in entries if e["kind"] == "card" and not (e["question"] and e["answer"]))
    if blank:
        warn.append(f"{name}: {blank} card entr(ies) with no Question or Answer field")
    return warn


def card_noise(question):
    """The NOISE_REGEXES name matching the question's final ask line, else None."""
    lines = [ln.strip() for ln in str(question).split("\n") if ln.strip()]
    asks = [ln for ln in lines if "?" in ln]
    ask = asks[-1] if asks else (lines[-1] if lines else "")
    for name, rx in NOISE_REGEXES:
        if rx.search(ask):
            return name
    return None


# ---------------------------------------------------------------- clusters

def _tokens(text):
    return {t for t in re.split(r"[^a-z0-9]+", text.lower()) if len(t) >= 3 and t not in STOP_WORDS}


def _norm_ref(ref):
    return str(ref).replace("/", "\\").lower()


def _ref_key(ref):
    """(file, entry number) so D10 sorts after D9 and the tie-break never depends on which
    folder a source lives in (a path-string tie-break once put every digest before every card)."""
    path, _, frag = str(ref).rpartition("#")
    m = re.fullmatch(r"D?(\d+)", frag)
    return (_norm_ref(path), int(m.group(1)) if m else 0, frag)


def _token_groups(es):
    groups = []
    for e in es:
        toks = _tokens(f"{e.get('question', '')} {e.get('answer', '')}")
        for g in groups:
            union = len(toks | g["tokens"])
            if union and len(toks & g["tokens"]) / union >= 0.5:
                g["entries"].append(e)
                g["tokens"] |= toks
                break
        else:
            groups.append({"entries": [e], "tokens": set(toks)})
    return [g["entries"] for g in groups]


def _overlap(a, b, min_shared=2, ratio=0.5):
    """Two token sets about the same subject: enough shared words, and they cover half of the
    smaller set. Lexical only, so a paraphrase with no common word is missed and two unrelated
    items sharing a product term can match; callers list matches as evidence, never as proof."""
    small = min(len(a), len(b))
    shared = len(a & b)
    return bool(small) and shared >= min_shared and shared / small >= ratio


def _entry_tokens(e):
    return _tokens(f"{e.get('question', '')} {e.get('answer', '')}")


def _reasks(es, thread):
    """A later round that asks the same subject again. A sub's next card is usually a new
    question (round 1 found 'outcome' right on 3 of 43 clusters when any later round counted),
    so a thread needs word overlap with its first call; a loose group was already built from
    word overlap."""
    if len(es) < 2:
        return False
    if thread is None:
        return True
    first = _entry_tokens(es[0])
    return any(_overlap(_entry_tokens(x), first) for x in es[1:])


def _cluster_record(es, scope, today, thread):
    d0 = es[0]["date"]
    revisits = len(es) - 1
    age = (today - date.fromisoformat(d0)).days
    reversed_ = any(x.get("superseded") for x in es)
    why = "reask" if _reasks(es, thread) else ("closed" if reversed_ else None)
    return {
        "id": es[0]["ref"], "scope": scope, "rank": 0, "size": len(es), "revisits": revisits,
        "reversed": any(x.get("superseded") for x in es), "examined": False,
        # A digest line grouped with a card answer must not demote the card's cluster.
        "source": "card" if any(x.get("source", "card") == "card" for x in es) else es[0].get("source"),
        "noise": es[0].get("noise"), "thread": thread,
        "first_date": d0, "last_date": max(x["date"] for x in es), "age_days": age,
        # `outcome` only with evidence of one: a re-ask or a `Closed by` here, a complaint or commit
        # linked later by link_outcomes. Everything else is judged on its reasoning at the time.
        "basis_hint": "outcome" if why else "reasoning", "basis_why": why, "outcome_links": [],
        "later_entries": [],
        "entries": [{"source": x.get("source", "card"), "ref": x["ref"], "date": x["date"],
                     "question": x.get("question", ""), "answer": x.get("answer", ""),
                     "sub": x.get("sub"), "superseded": bool(x.get("superseded"))} for x in es],
    }


def _rank_key(c):
    # Logistics cards after everything, Joe's own card answers before his digest lines, then the
    # threads that took the most rounds, then the oldest call (the longest time to show an outcome).
    return (1 if c["noise"] else 0, 0 if c["source"] == "card" else 1, -c["revisits"],
            date.fromisoformat(c["first_date"]).toordinal(), _ref_key(c["id"]))


def cluster(entries, include_refs=(), cap=EXAMINE_CAP, today=None):
    """Clusters of Joe's calls, ranked, with at most `cap` examined, shared fairly across scopes.

    A sub's card answers form one thread: a sub is one job on one surface, and word overlap
    alone never grouped its rounds (743 of 746 clusters were size 1 on 2026-11-12, while the
    Answers card took 46 rounds in one sub). Main-chat cards and digest lines group by word overlap.
    """
    today = today or date.today()
    by_scope = {}
    for e in entries:
        by_scope.setdefault(e.get("scope"), []).append(e)

    built = []
    for scope, es in by_scope.items():
        threads, loose = {}, []
        for e in sorted(es, key=lambda x: (x["date"], _ref_key(x["ref"]))):
            if e.get("noise"):
                built.append(_cluster_record([e], scope, today, None))
            elif e.get("source", "card") == "card" and e.get("sub"):
                key = (_norm_ref(str(e["ref"]).rpartition("#")[0]), e["sub"])
                threads.setdefault(key, []).append(e)
            else:
                loose.append(e)
        for es2 in threads.values():
            built.append(_cluster_record(es2, scope, today, es2[0].get("label") or es2[0]["sub"]))
        for es2 in _token_groups(loose):
            built.append(_cluster_record(es2, scope, today, None))

    built.sort(key=_rank_key)
    for i, c in enumerate(built, 1):
        c["rank"] = i

    wanted = {_norm_ref(r) for r in include_refs}
    marked = 0
    for c in built:
        if marked < cap and any(_norm_ref(x["ref"]) in wanted for x in c["entries"]):
            c["examined"] = True
            marked += 1
    # Round-robin over scopes in rank order: with two scopes the busier one can no longer take
    # every slot, and a scope with fewer clusters hands its unused share to the other.
    # Logistics cards go last, so a misfiled product call still gets a slot when one is free.
    for want_noise in (False, True):
        queues = {}
        for c in built:
            if not (c["examined"] or c["reversed"]) and bool(c["noise"]) == want_noise:
                queues.setdefault(c["scope"], []).append(c)
        while marked < cap and any(queues.values()):
            for q in queues.values():
                if q and marked < cap:
                    q.pop(0)["examined"] = True
                    marked += 1
    return built


def _cluster_tokens(c):
    toks = set()
    for e in c["entries"]:
        toks |= _entry_tokens(e)
    return toks


def decision_pool(decision_entries):
    """Every decisions-log entry, of any date and kind, as a later-entry candidate: a call is
    often undone by a finish entry or a card in another sub's log. An entry carries the scope of
    the chat that owns its log (None when that chat is gone); an unscoped entry never attaches."""
    pool = []
    for e in decision_entries:
        if e["kind"] == "card":
            text = f"{e['question']} {e['answer']}"
        else:
            text = f"{e['label']} {e['decided']} {e['ruled_out']}"
        pool.append({"source": "decisions-log", "ref": e["ref"], "date": e["date"], "kind": e["kind"],
                     "text": " ".join(text.split()), "scope": e.get("scope"), "sub": e.get("sub"),
                     "file": str(e["ref"]).rpartition("#")[0],
                     "line": e.get("text_line") or e.get("line") or 1})
    return pool


def attach_later_entries(clusters, pool, cap=5):
    """Fill `later_entries` of every examined cluster: pool items dated on or after the call,
    not part of the cluster, that share at least 3 words and half of their own words with it.
    The match is lexical, so an undo phrased in other words is missed and an unrelated item
    that reuses the product's terms can appear; the ruling reads them as evidence to weigh.
    Every candidate must be of the cluster's own scope: a log entry whose scope is unknown is left
    out, since its words may belong to another repo. The finish entry of the sub that made the
    call is skipped: it describes the job that made the call, not what happened to it. One main
    chat's log holds many subs, so a later sub's finish in the same log still counts. A doc line
    dated the call's own day stays in, since a same-day undo is dated that day too."""
    for p in pool:
        p.setdefault("tokens", _tokens(p["text"]))
    for c in clusters:
        if not c["examined"]:
            continue
        own = {_norm_ref(e["ref"]) for e in c["entries"]}
        own_subs = {e["sub"] for e in c["entries"] if e.get("sub")}
        toks = _cluster_tokens(c)
        found = []
        for p in pool:
            if p["date"] < c["first_date"] or _norm_ref(p["ref"]) in own:
                continue
            if p.get("scope") != c["scope"] or not _overlap(p["tokens"], toks, min_shared=3):
                continue
            if p["kind"] == "finish" and p.get("sub") and p["sub"] in own_subs:
                continue
            found.append((len(p["tokens"] & toks), p))
        found.sort(key=lambda x: (-x[0], x[1]["date"], _ref_key(x[1]["ref"])))
        c["later_entries"] = [{"source": p["source"], "ref": p["ref"], "file": p["file"], "line": p["line"],
                               "date": p["date"], "kind": p["kind"], "shared_words": n, "text": p["text"][:240]}
                              for n, p in found[:cap]]


def link_outcomes(clusters, complaints, commits_by_scope):
    """Mark a cluster `outcome` when a complaint or a commit after the call is about it. Same
    lexical match as attach_later_entries; a complaint typed inside the cluster's own card
    answer never links to itself."""
    for c in clusters:
        toks = _cluster_tokens(c)
        own = {_norm_ref(e["ref"]) for e in c["entries"]}
        links = []
        for h in complaints:
            if h.get("scope") != c["scope"] or (h.get("ts") or "")[:10] < c["first_date"]:
                continue
            if h.get("ref") and _norm_ref(h["ref"]) in own:
                continue
            if _overlap(_tokens(h["text"]), toks):
                links.append({"kind": "complaint", "ref": f"{h['file']}:{h['line']}",
                              "date": (h.get("ts") or "")[:10], "text": h["text"][:120]})
        for cm in commits_by_scope.get(c["scope"], ()):
            day = cm["date"].date().isoformat() if cm["date"] else ""
            if day < c["first_date"]:
                continue
            # The FEAT that built the call is the call itself; only a FIX or a REVERT shows it went wrong.
            if (cm.get("class") or _commit_class(cm["subject"])) not in ("fix", "revert"):
                continue
            subject = re.sub(r"^[A-Z]+:\s*", "", cm["subject"])
            if _overlap(_tokens(subject), toks):
                links.append({"kind": "commit", "ref": cm["sha"][:7], "date": day, "text": cm["subject"][:120]})
        if links:
            c["outcome_links"] = links[:5]
            if not c["basis_why"]:
                c["basis_why"] = links[0]["kind"]
                c["basis_hint"] = "outcome"


def drop_digest_duplicates(digest_entries, card_entries):
    """Digest lines whose call is already a card answer of the same chat, split into (kept,
    dropped). A `Joe:` digest line restates a card answer Joe gave in that chat, and examining
    both put one call in 4 of rodge's 5 digest slots twice. Matching is lexical: the line's words
    must be at least half contained in the card's question and answer words."""
    by_chat = {}
    for e in card_entries:
        for chat in e.get("chats", ()):
            by_chat.setdefault(chat, []).append(_entry_tokens(e))
    kept, dropped = [], []
    for d in digest_entries:
        words = _tokens(re.sub(r"^joe:\s*", "", d["answer"], flags=re.IGNORECASE))
        dup = bool(d.get("session")) and any(
            len(words & t) >= 2 and len(words & t) / len(words) >= 0.5 for t in by_chat.get(d["session"], ()))
        (dropped if dup else kept).append(d)
    return kept, dropped


def card_answer_complaints(entries, claude_texts=None):
    """The complaint scan over Joe's own card answers (decisions logs). A complaint typed into a
    sub's card never appears as a plain user turn in any transcript the other scan reads. Option
    labels Claude wrote on the card are removed like any other sentence Claude wrote."""
    hits = []
    for e in entries:
        if e.get("source", "card") != "card":
            continue
        words = joe_words(e["answer"], claude_texts)
        cats = [i for i, rx in enumerate(COMPLAINT_REGEXES, 1) if rx.search(words)]
        if cats:
            path = str(e["ref"]).rpartition("#")[0]
            hits.append({"session": e.get("owner") or Path(path).name, "scope": e["scope"], "file": path,
                         "line": e.get("answer_line") or 1, "categories": cats, "text": words[:200],
                         "ts": e["date"], "source": "card-answer", "ref": e["ref"]})
    return hits


def first_user_text(path):
    """The chat's first real user turn as text, or None."""
    for line in iter_lines(path):
        if '"user"' not in line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or r.get("type") != "user" or r.get("isMeta") or r.get("isSidechain"):
            continue
        msg = r.get("message")
        c = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(c, list):
            c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
        if isinstance(c, str) and c.strip():
            return ZERO_WIDTH.sub("", c).strip()
    return None


def start_kind(text):
    """How a chat started, from its first turn: a push gate (the hand-off phrase push-gate.py
    reads), a scheduled wake, a sub brief nobody logged (`Job:`/`Brief:`), a slash command, or a
    plain prompt. Session metadata does not tell them apart: promptSource is `sdk` for all."""
    if not text:
        return "plain"
    if "Push pipeline from step 2" in text:
        return "gate"
    if text.startswith("[daemon-meta]") or "[schedule" in text[:200]:
        return "scheduled"
    if re.match(r"(Job|Brief):", text):
        return "brief"
    if text.startswith("<command-"):
        return "command"
    return "plain"


# ---------------------------------------------------------------- complaints

def _norm_text(s):
    return " ".join(ZERO_WIDTH.sub("", str(s)).split())


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def _match_form(s):
    """Lowercase words only, so a pasted copy that lost its backticks or bold still matches."""
    return " ".join(re.sub(r"[^a-z0-9']+", " ", ZERO_WIDTH.sub("", s).lower()).split())


def _sentences(s):
    return [p for p in SENTENCE_SPLIT.split(s) if p.strip()]


def claude_written_texts(paths):
    """Each sentence Claude passed to a relay tool in these transcripts, mapped to the earliest
    time it was written. A respawn brief lands as the next chat's first turn and a scheduled
    prompt as a later turn of the same chat, both with the same promptSource as Joe's own turns
    (checked 2026-11-13), and the daemon appends its own context to a brief, so only a
    sentence-level match tells Claude's text apart from Joe's."""
    index = {}
    for path in paths:
        try:
            for line in iter_lines(path):
                if '"tool_use"' not in line or not RELAY_TOOL.search(line):
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                msg = r.get("message") if isinstance(r, dict) else None
                content = msg.get("content") if isinstance(msg, dict) else None
                if not isinstance(content, list):
                    continue
                when = _parse_ts(r.get("timestamp")) or datetime.min.replace(tzinfo=timezone.utc)
                for block in content:
                    if not (isinstance(block, dict) and block.get("type") == "tool_use"
                            and RELAY_TOOL.search(str(block.get("name", "")))):
                        continue
                    for s in _strings(block.get("input")):
                        for piece in _sentences(s):
                            m = _match_form(piece)
                            if len(m) >= RELAY_SENTENCE_MIN and (m not in index or when < index[m]):
                                index[m] = when
        except OSError:
            continue
    return index


def joe_words(text, claude_texts, when=None):
    """The turn without machine-tagged blocks and without any sentence Claude wrote before it
    (Joe often pastes one back). A sentence Claude wrote later, say quoting Joe, stays Joe's."""
    t = TAGGED_BLOCK.sub(" ", ZERO_WIDTH.sub("", str(text)))
    keep = []
    for piece in _sentences(t):
        written = (claude_texts or {}).get(_match_form(piece))
        if written is not None and (when is None or written < when):
            continue
        keep.append(piece)
    return " ".join(" ".join(keep).split())


def complaint_hits(path, scope, window_start, window_end, is_stem, claude_texts=None):
    """One hit per Joe message, listing every category it matched."""
    hits = []
    seen_first = False
    session = Path(path).stem
    for lineno, line in enumerate(iter_lines(path), 1):
        if '"user"' not in line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or r.get("type") != "user":
            continue
        msg = r.get("message")
        text = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(text, str):
            continue
        if r.get("isMeta") is True or r.get("isSidechain") is True:
            continue
        if r.get("turnOrigin") in ("peer", "system") or r.get("promptSource") in ("peer", "system"):
            continue
        # A zero-width prefix once hid a card relay (`<auq-answer .../>`) from this check.
        if _norm_text(text).startswith("<"):
            continue
        if not seen_first:
            seen_first = True
            # Outside a decisions-log stem the first turn may be an unlogged sub's brief, written
            # by a main chat rather than Joe.
            if not is_stem:
                continue
        t = _parse_ts(r.get("timestamp"))
        if t is None or not (window_start <= t <= window_end):
            continue
        # Daemon relays (schedule wakes, peer broadcasts) are framed this way, never typed by Joe.
        if _norm_text(text).startswith("[daemon-meta]"):
            continue
        words = joe_words(text, claude_texts, t)
        cats = [idx for idx, rx in enumerate(COMPLAINT_REGEXES, 1) if rx.search(words)]
        if cats:
            hits.append({"session": session, "scope": scope, "file": str(path), "line": lineno,
                         "categories": cats, "text": words[:200], "ts": r.get("timestamp")})
    return hits


# ---------------------------------------------------------------- git

def _group(path):
    parts = path.split("/")
    return "/".join(parts[:2]) if len(parts) >= 2 else parts[0]


def _commit_class(subject):
    if subject.startswith("Revert") or subject.startswith("REVERT:"):
        return "revert"
    if subject.startswith("FEAT:"):
        return "feat"
    if subject.startswith("FIX:"):
        return "fix"
    if re.match(r"^[A-Z]+:", subject):
        return "ignored"
    return "unclassified"


def git_commits(repo, since):
    """The repo's commits since `since`, oldest first, each with its non-.claude changes; None
    when `git log` cannot run there."""
    # core.quotepath=off keeps non-ASCII paths readable instead of octal-escaped.
    cmd = ["git", "-c", "core.quotepath=off", "-C", str(repo), "log", f"--since={since}",
           "--no-merges", "--no-renames", "--name-status", "--format=%H%x09%aI%x09%s"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    if proc.returncode != 0:
        return None

    commits = []
    for line in proc.stdout.split("\n"):
        line = line.rstrip("\r")
        if not line.strip():
            continue
        m = re.match(r"^([0-9a-f]{40})\t([^\t]*)\t(.*)$", line)
        if m:
            commits.append({"sha": m.group(1), "date": _parse_ts(m.group(2)), "subject": m.group(3),
                            "changes": []})
            continue
        parts = line.split("\t")
        # .claude/ holds todos, plans and memory that every session commits, so it topped rodge's
        # hotspots on 2026-11-12 without saying anything about a product call.
        # Any .claude/ segment, so a scope that is a subfolder of a bigger repo is covered too.
        if commits and len(parts) >= 2 and "/.claude/" not in "/" + parts[-1]:
            commits[-1]["changes"].append((parts[0][:1], parts[-1]))
    commits.reverse()  # oldest first
    return commits


def git_groups(repo, since, commits=None):
    """Every path group's outcome row, best first; None when `git log` cannot run there.
    `commits` is git_commits' result when the caller already ran it."""
    if commits is None:
        commits = git_commits(repo, since)
    if commits is None:
        return None

    stats = {}

    def g(name):
        return stats.setdefault(name, {"total": 0, "feat": 0, "fix": 0, "revert": 0, "ignored": 0,
                                       "unclassified": 0, "links": set(), "fixed": set(), "atd": set(),
                                       "never": set()})

    for c in commits:
        c["class"] = _commit_class(c["subject"])
        c["files"] = {p for _, p in c["changes"]}
        for name in {_group(p) for p in c["files"]}:
            s = g(name)
            s["total"] += 1
            s[c["class"]] += 1

    last_touch = {}
    for i, c in enumerate(commits):
        for p in c["files"]:
            last_touch[p] = i

    added = set()
    for i, c in enumerate(commits):
        for status, p in c["changes"]:
            if status == "A":
                added.add(p)
            elif status == "D" and p in added:
                g(_group(p))["atd"].add(p)
        if c["class"] == "feat":
            for status, p in c["changes"]:
                if status == "A" and last_touch[p] == i:
                    g(_group(p))["never"].add(p)
            for later in commits[i + 1:]:
                if later["class"] != "fix" or c["date"] is None or later["date"] is None:
                    continue
                gap = later["date"] - c["date"]
                if timedelta(0) < gap <= timedelta(days=LATER_FIX_DAYS):
                    for p in c["files"] & later["files"]:
                        g(_group(p))["links"].add(f"{c['sha'][:7]}->{later['sha'][:7]}")
                        g(_group(p))["fixed"].add(c["sha"])

    rows = []
    for name, s in stats.items():
        rows.append({"repo": str(repo), "group": name, "total": s["total"], "feat": s["feat"],
                     "fix": s["fix"], "revert": s["revert"], "ignored": s["ignored"],
                     "unclassified": s["unclassified"],
                     # The lists are samples; the *_count fields are the real totals.
                     # later_fix_count is features with a fix inside LATER_FIX_DAYS, each once (a
                     # count of feature-fix pairs read 1123 against 183 features in round 1);
                     # later_fix_links keeps the pairs.
                     "later_fix_count": len(s["fixed"]), "later_fix_links": sorted(s["links"])[:10],
                     "added_then_deleted_count": len(s["atd"]), "added_then_deleted": sorted(s["atd"])[:10],
                     "never_touched_count": len(s["never"]), "never_touched": sorted(s["never"])[:10]})
    rows.sort(key=lambda r: (-r["total"], r["group"]))
    return rows


def git_outcome(repo, since):
    return (git_groups(repo, since) or [])[:CAPS["git"]]


# ---------------------------------------------------------------- phase 0

def archives(archive_dir, scope):
    """Every dated archive of the scope, oldest first."""
    d = Path(archive_dir) / scope_slug(scope)
    if not d.is_dir():
        return []
    return sorted(p for p in d.glob("*.md") if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", p.name))


def newest_archive(archive_dir, scope):
    files = archives(archive_dir, scope)
    return files[-1] if files else None


ARCHIVE_COLUMNS = ("slug", "surface", "tag", "lane", "verdict", "joe", "todo", "declined")


def _table_cells(line):
    """Cells of one markdown table row; an escaped `\\|` stays inside its cell."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def parse_archive_table(text, skipped=None):
    """Rows of the first table whose header is the archive header (cell padding ignored).
    A row with the wrong cell count is appended to `skipped` instead of vanishing."""
    lines = text.replace("\r\n", "\n").split("\n")
    rows = []
    for i, line in enumerate(lines):
        if line.strip().startswith("|") and tuple(_table_cells(line)) == ARCHIVE_COLUMNS:
            for row in lines[i + 2:]:
                if not row.strip().startswith("|"):
                    break
                cells = _table_cells(row)
                if len(cells) == len(ARCHIVE_COLUMNS):
                    rows.append(dict(zip(ARCHIVE_COLUMNS, cells)))
                elif skipped is not None:
                    skipped.append(row.strip())
            break
    return rows


def _todo_state(todo):
    if not todo:
        return "not-picked"
    repo, _, tid = todo.rpartition(":")
    if not repo or not tid or not Path(repo).is_dir():
        return "missing"
    todos = Path(repo) / ".claude" / "todos"
    # Ids are <label>-<number> (pc-0450); a bare prefix like "pc" would glob every todo.
    if not re.fullmatch(r"[A-Za-z0-9]+-[0-9]+", tid):
        return "missing"
    pattern = f"{glob.escape(tid)}-*.md"
    if list(todos.glob(pattern)):
        return "open"
    # done/ also holds todos archived as dead, so "closed" is not proof of a fix.
    if list((todos / "done").glob(pattern)):
        return "closed"
    return "missing"


def phase0(archive_dir, scopes, warnings=None):
    """Every slug ever archived per scope, each from the newest archive that holds it.

    Reading only the newest archive made a slug that one run did not raise lose its declined
    count, so a "never raise again" slug came back. `declined` is cumulative per slug, so the
    newest row holding it carries its full count. Problems that would silently empty Phase 0
    (no archive table, unparsable rows, two scopes sharing one archive slug) go to `warnings`."""
    out = []
    warn = warnings if warnings is not None else []
    slugs = [scope_slug(s) for s in scopes]
    for s in sorted({x for x in slugs if slugs.count(x) > 1}):
        warn.append(f"two scopes share the archive slug {s!r}; their archives collide")
    for scope in scopes:
        latest = {}
        for path in archives(archive_dir, scope):
            seen = set()
            skipped = []
            rows = parse_archive_table(path.read_text(encoding="utf-8", errors="replace"), skipped)
            if not rows:
                warn.append(f"{path} has no archive table rows (header must be: {ARCHIVE_HEADER})")
            for bad in skipped:
                warn.append(f"{path}: skipped a row without 8 cells: {bad[:120]}")
            for row in rows:
                if row["slug"] in seen or not row["slug"]:
                    continue
                seen.add(row["slug"])
                if re.fullmatch(r"[0-9]*", row["declined"]):
                    declined = int(row["declined"] or 0)
                else:
                    declined = 0
                    warn.append(f"{path}: slug {row['slug']} has a non-numeric declined cell "
                                f"{row['declined']!r}, read as 0")
                # A later archive replaces the row, but never lowers the count it carried.
                prev = latest.get(row["slug"], {}).get("declined", 0)
                latest[row["slug"]] = {"scope": scope, "slug": row["slug"], "surface": row["surface"],
                                       "todo": row["todo"], "declined": max(declined, prev),
                                       "last_archive": path.stem}
        for r in latest.values():
            r["state"] = _todo_state(r["todo"])
            r["never_raise"] = r["declined"] >= 2
            out.append(r)
    return out


# ---------------------------------------------------------------- receipts and gate

def _receipt_shape(r, allow_none):
    if not isinstance(r, dict):
        return "receipt is not an object"
    if "none_searched" in r:
        if not allow_none:
            return "none_searched is not allowed here"
        v = r.get("none_searched")
        if not isinstance(v, str) or len(v.strip()) < 8:
            return "none_searched under 8 chars"
        return None
    f, line, quote = r.get("file"), r.get("line"), r.get("quote")
    if not isinstance(f, str) or not f:
        return "missing file"
    if not os.path.isabs(f):
        return f"file is not absolute: {f}"
    if not isinstance(line, int) or isinstance(line, bool) or line < 1:
        return "line is not a positive integer"
    if not isinstance(quote, str) or len(quote) < 8:
        return "quote under 8 chars"
    return None


def _receipt_content(r):
    f, n, quote = r["file"], r["line"], r["quote"]
    if not Path(f).is_file():
        return f"no such file: {f}"
    try:
        for i, text in enumerate(iter_lines(f), 1):
            if i == n:
                return None if quote in text else f"quote not on line {n}"
    except OSError as e:
        return f"cannot read {f}: {e}"
    return f"line {n} is past the end of the file"


def verify_receipt(r):
    err = _receipt_shape(r, allow_none=True)
    if err or "none_searched" in r:
        return err
    return _receipt_content(r)


def _alnum(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _real(path):
    """Canonical form for path comparison: `..`, 8.3 short names (TEMP on CI) and junctions
    otherwise make one file look like two."""
    return os.path.realpath(str(path))


def _change_file_ok(f, rundir, scopes, projects_dir, cluster_rec):
    real = _real(f)
    name = Path(real).name.lower()
    if name == "clusters.jsonl" and _norm(Path(real).parent) == _norm(_real(rundir)):
        return False
    if _norm(Path(real).parent) == _norm(_real(rundir)):
        return True
    if any(_under(real, _real(s)) for s in scopes):
        return True
    if projects_dir and _under(real, _real(projects_dir)) and name.endswith(".jsonl"):
        return True
    for e in (cluster_rec or {}).get("entries", []):
        if _norm(_real(str(e.get("ref", "")).rsplit("#", 1)[0])) == _norm(real):
            return True
    return False


REQUIRED_ROW_KEYS = ("slug", "cluster", "scope", "surface", "decision", "alternative", "receipt", "verdict",
                     "basis")
BASES = ("outcome", "reasoning")
WHY_FAILS_NEAR = 0.8
WHY_FAILS_NEAR_MIN = 8
WORD_SUFFIX = re.compile(r"s|es|ed|d|ing|ion|ions|ation|ations|ly|ment|ments|ies|ied")


def _shares_word(a, b):
    """A shared token, or one token whole at the start of the other ("switch" in "switching");
    a mere shared prefix ("inter" in interface and internal) is not a shared word."""
    ta, tb = _tokens(a), _tokens(b)
    if ta & tb:
        return True
    for x in ta:
        for y in tb:
            short, long_ = sorted((x, y), key=len)
            if len(short) < 4:
                continue
            # Only an inflection: "switch"/"switching", "retry"/"retries", "share"/"sharing";
            # never "switch"/"switchboard" or "port"/"porter".
            if long_.startswith(short) and WORD_SUFFIX.fullmatch(long_[len(short):]):
                return True
            # A dropped final e or y takes only these endings, so "state" never matches "station".
            if short[-1] in "ey" and long_.startswith(short[:-1]) and long_[len(short) - 1:] in (
                    "ing", "ed", "es", "ies", "ied"):
                return True
    return False


def _reason_core(text, row):
    """why_fails with the row's own ids, paths and numbers taken out. On 2026-11-12 a template
    ("<cluster id>: decided <date>, no outcome in the window says the call failed...") passed 37
    KEEPs as unique only because each copy carried its own id and date."""
    t = str(text).lower()
    for k in ("cluster", "slug"):
        v = row.get(k)
        if not isinstance(v, str):
            continue
        for needle in {v.lower(), _folder_name(v.rpartition("#")[0] or v).lower()}:
            # Whole tokens only, and never a short one: slug "ui" must not cut "guidance".
            if len(needle) >= 4:
                t = re.sub(rf"(?<![\w-]){re.escape(needle)}(?![\w-])", " ", t)
    t = re.sub(r"\S*[\\/]\S*", " ", t)
    t = re.sub(r"(?<![a-z])#?d?\d[\d\-:.]*", " ", t)
    return " ".join(re.sub(r"[^a-z ]+", " ", t).split())


def gate(rows, clusters, rundir, scopes, projects_dir, allow_all_keep):
    clusters = [c for c in clusters if isinstance(c, dict) and isinstance(c.get("id"), str)]
    examined = [c["id"] for c in clusters if c.get("examined")]
    if not examined and not rows:
        return 0, "KEEP=0 CHANGE=0 (no decisions in window)"
    by_id = {c["id"]: c for c in clusters}
    fails = []
    for n, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            fails.append((2, f"row{n}", "row is not a JSON object"))
    rows = [r for r in rows if isinstance(r, dict)]

    ids = [r.get("cluster") if isinstance(r.get("cluster"), str) else repr(r.get("cluster")) for r in rows]
    for cid in sorted({i for i in ids if ids.count(i) > 1}, key=str):
        fails.append((1, cid, "cluster has more than one row"))
    for cid in sorted(set(examined) - set(ids)):
        fails.append((1, cid, "examined cluster has no row"))
    for cid in sorted({i for i in ids if i not in set(examined)}, key=str):
        fails.append((1, cid, "row names a cluster that is not examined"))

    reasons = []
    for r in rows:
        slug = r.get("slug") or "?"
        verdict = r.get("verdict")
        missing = [k for k in REQUIRED_ROW_KEYS if k not in r]
        if missing:
            fails.append((2, slug, f"missing {', '.join(missing)}"))
        for k in ("slug", "cluster", "scope", "surface", "decision", "alternative"):
            if k in r and (not isinstance(r[k], str) or not r[k].strip()):
                fails.append((2, slug, f"empty or non-text {k}"))
        if (isinstance(r.get("decision"), str) and isinstance(r.get("alternative"), str)
                and r["decision"].strip() and _alnum(r["decision"]) == _alnum(r["alternative"])):
            fails.append((2, slug, "alternative repeats the decision"))
        if r.get("superseded") is not None and verdict != "KEEP":
            fails.append((3, slug, "superseded is only for a KEEP row"))
        if "verdict" in r and verdict not in ("KEEP", "CHANGE-CANDIDATE"):
            fails.append((3, slug, f"verdict {verdict!r}"))
        if "basis" in r and r["basis"] not in BASES:
            fails.append((3, slug, f"basis {r['basis']!r}, must be outcome or reasoning"))
        if (r.get("basis") == "outcome" and isinstance(r.get("receipt"), dict)
                and "none_searched" in r["receipt"]):
            fails.append((4, slug, "receipt: an outcome basis needs the outcome's file:line, not none_searched"))
        for key in ("receipt", "alt_receipt", "superseded"):
            # An optional alt_receipt or superseded sent as JSON null means "none", same as check-receipts.
            if key not in r or (key != "receipt" and r[key] is None):
                continue
            rec = r[key]
            err = _receipt_shape(rec, allow_none=(key == "receipt" and verdict == "KEEP"))
            if not err and key == "superseded" and "none_searched" in rec:
                err = "the undoing entry needs its file:line"
            if err:
                fails.append((4, slug, f"{key}: {err}"))
                continue
            if "none_searched" in rec:
                continue
            err = _receipt_content(rec)
            if not err and key == "superseded":
                # The waiver it buys holds only for an entry the dump itself attached to this call.
                c = by_id.get(r["cluster"]) if isinstance(r.get("cluster"), str) else None
                later = {(_norm_ref(str(x.get("file"))), x.get("line")) for x in (c or {}).get("later_entries") or []}
                if (_norm_ref(str(rec["file"])), rec["line"]) not in later:
                    err = "not one of this cluster's later_entries (file and line)"
            if err:
                fails.append((5, slug, f"{key}: {err}"))
            elif key == "receipt" and verdict == "CHANGE-CANDIDATE" and not _change_file_ok(
                    rec["file"], rundir, scopes, projects_dir,
                    by_id.get(r["cluster"]) if isinstance(r.get("cluster"), str) else None):
                fails.append((5, slug, f"receipt file is not outcome evidence for this cluster: {rec['file']}"))
        if verdict == "KEEP":
            wf = r.get("why_fails")
            if not isinstance(wf, str) or len(wf.strip()) < 20:
                fails.append((6, slug, "why_fails missing or under 20 chars"))
                continue
            core = _reason_core(wf, r)
            reasons.append((slug, core, _tokens(core)))
            # A reason why the alternative loses names something from that alternative; a superseded
            # call lost because a later entry undid it, which names nothing of the alternative.
            if (r.get("superseded") is None and isinstance(r.get("alternative"), str)
                    and not _shares_word(core, r["alternative"])):
                fails.append((6, slug, "why_fails shares no word with its own alternative"))
    flagged = set()
    for i, (slug_a, core_a, tok_a) in enumerate(reasons):
        for slug_b, core_b, tok_b in reasons[i + 1:]:
            union = tok_a | tok_b
            # Short reasons differ by one word and still score high, so near-copies need length.
            near = len(union) >= WHY_FAILS_NEAR_MIN and len(tok_a & tok_b) / len(union) >= WHY_FAILS_NEAR
            if core_a == core_b or near:
                flagged.update((slug_a, slug_b))
    for slug in sorted(flagged):
        fails.append((6, slug, "why_fails repeats another row (ids, paths and numbers ignored)"))

    keep = sum(1 for r in rows if r.get("verdict") == "KEEP")
    change = sum(1 for r in rows if r.get("verdict") == "CHANGE-CANDIDATE")
    # A superseded call is settled by a later entry, so it can never be a CHANGE-CANDIDATE and is
    # not part of what the 10% floor measures.
    sup = sum(1 for r in rows if r.get("verdict") == "KEEP" and r.get("superseded") is not None)
    live = len(rows) - sup
    need = max(1, math.ceil(0.1 * live)) if live else 0
    if change < need and not allow_all_keep:
        fails.append((7, "-", f"{change} CHANGE-CANDIDATE rows, need at least {need} (or --allow-all-keep)"))

    lines = [f"FAIL rule {rule} {slug}: {msg}" for rule, slug, msg in fails]
    last = f"KEEP={keep} CHANGE={change} SUPERSEDED={sup}"
    if allow_all_keep:
        last += f" (all-keep allowed: {allow_all_keep})"
    lines.append(last)
    return (1 if fails else 0), "\n".join(lines)


# ---------------------------------------------------------------- sources for scouts

# Where a scope writes its decisions down outside the Conductor logs. rodge keeps them in
# docs/context, marked (Joe), (Dane) or Claude's call, and its plan in .claude/todos/PLAN.md.
DOC_GLOBS = ("PLAN.md", "ROADMAP.md", ".claude/todos/PLAN.md", "docs/context/**/*.md",
             "docs/adr/**/*.md", "docs/**/*decision*.md",
             # claude_usage_in_taskbar keeps its main design in docs/chat-dashboard-design.md.
             "docs/**/*design*.md", "docs/**/*plan*.md", "docs/**/*roadmap*.md", "design/**/*.md",
             "plans/**/*.md")
_PLAN_NAME = re.compile(r"(^|[^a-z])plan([^a-z]|$)")
_DATE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
SKIP_DIRS = frozenset(("node_modules", ".git", "target", "dist", "build", ".venv", "venv",
                       "worktrees", "__pycache__", ".next"))
LOG_DEPTH = 3
# One depth for finding a log folder and for listing its files, so a folder that qualifies is
# never listed empty (`<app>/logs/sub/x.log` is two levels down).
LOG_FOLDER_DEPTH = 2
_MARK_NAME = re.compile(r"\(([A-Z][a-z]+)(?:, \d{4}-\d{2}-\d{2})?\)")
_MARK_CLAUDE = re.compile(r"Claude's call")
# The code has no people list, so a mark counts only when the name is on this explicit list (the
# teammates CLAUDE.md names, plus Dane from rodge's docs) or is the first word of a note in the
# vault's People folder. Counting every capitalised word put France, Anthropic, Vertex and Opus
# among the deciders in round 1.
ALLOWED_PEOPLE = frozenset("Joe Dane Airion Stevan Lenar Liv Johanna".split())
DEFAULT_PEOPLE_DIR = Path.home() / "Documents" / "ObsidianVault" / "People"


def known_people(people_dir=None):
    names = set(ALLOWED_PEOPLE)
    d = Path(people_dir) if people_dir else DEFAULT_PEOPLE_DIR
    if d.is_dir():
        for p in d.glob("*.md"):
            first = p.stem.split()[0] if p.stem.split() else ""
            if first.isalpha() and first.istitle():
                names.add(first)
    return names


def _doc_marks(text, people=None):
    """Who-decided markers in a decision doc, so a scout can tell Joe's calls from others'."""
    people = known_people() if people is None else people
    names = {}
    for m in _MARK_NAME.finditer(text):
        if m.group(1) in people:
            names[m.group(1)] = names.get(m.group(1), 0) + 1
    marks = dict(sorted(names.items(), key=lambda kv: (-kv[1], kv[0]))[:5])
    claude = len(_MARK_CLAUDE.findall(text))
    if claude:
        marks["Claude's call"] = claude
    return marks


def _log_files(base, depth):
    found = []
    base = Path(base)
    if not base.is_dir():
        return found
    for dirpath, dirnames, filenames in os.walk(base):
        rel = Path(dirpath).relative_to(base)
        if len(rel.parts) >= depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            if f.lower().endswith(".log"):
                found.append(Path(dirpath) / f)
    return found


def _log_rows(scope, logs):
    """Newest CAPS["logs"] of these log files, each once however it was reached."""
    stat, seen_logs = [], set()
    for p in logs:
        key = _norm(_real(p))
        if key in seen_logs:
            continue
        seen_logs.add(key)
        try:
            st = p.stat()
        except OSError:
            continue
        stat.append((st.st_mtime, st.st_size, p))
    stat.sort(key=lambda x: (-x[0], str(x[2])))
    return [{"scope": scope, "kind": "log", "path": str(p), "bytes": size,
             "modified": datetime.fromtimestamp(mtime, timezone.utc).strftime("%Y-%m-%d")}
            for mtime, size, p in stat[:CAPS["logs"]]]


def extra_log_rows(scope, folders, skip=()):
    """The --logs folders Joe named, with their own cap so repo build logs never crowd them out."""
    skip = {_norm(_real(r["path"])) for r in skip if r.get("kind") == "log"}
    logs = [p for d in folders for p in _log_files(d, LOG_FOLDER_DEPTH) if _norm(_real(p)) not in skip]
    return _log_rows(scope, logs)


def app_log_folders(scope, roots=None):
    """Log folders of the scope's app under %LOCALAPPDATA% and %APPDATA%, found by app name, for
    a run without `--logs`. rodge's logs sit in AppData\\Local\\ai.rodge.desktop\\logs, which no
    repo file names. A folder matches when its name, letters and digits only, contains the scope
    folder's name; a hidden scope folder (`.claude`) and names under 4 characters are skipped,
    since they would match unrelated folders."""
    name = _folder_name(scope)
    app = re.sub(r"[^a-z0-9]", "", name.lower())
    if name.startswith(".") or len(app) < 4:
        return []
    if roots is None:
        roots = [os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"),
                 os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")]
    found = []
    for base in roots:
        b = Path(base)
        if not b.is_dir():
            continue
        try:
            kids = sorted(b.iterdir())
        except OSError:
            continue
        for d in kids:
            if d.is_dir() and app in re.sub(r"[^a-z0-9]", "", d.name.lower()) and _log_files(d, LOG_FOLDER_DEPTH):
                found.append(str(d))
    return found


def _doc_paths(root):
    seen = set()
    for pat in DOC_GLOBS:
        for p in sorted(root.glob(pat)):
            rel = p.relative_to(root).parts
            if not p.is_file() or p in seen or any(part in SKIP_DIRS for part in rel[:-1]):
                continue
            seen.add(p)
            yield p


def _doc_kind(p):
    name = p.name.lower()
    if _PLAN_NAME.search(name[:-3] if name.endswith(".md") else name):
        return "plan"
    return "design-doc" if "design" in name else "decision-doc"


def _last_dated(text, today):
    """Newest YYYY-MM-DD in the text that is not in the future (a review date next year is not
    when the doc was last updated)."""
    days = [d for d in _DATE.findall(text) if d <= today.isoformat()]
    return max(days) if days else None


def dated_doc_lines(scope, today=None):
    """Doc lines carrying a date, as later-entry candidates. A line's date is its own, else the
    date of the closest heading above it that has one ('## 2026-11-07 re-scope')."""
    today = today or date.today()
    root = Path(scope)
    out = []
    if not root.is_dir():
        return out
    for p in _doc_paths(root):
        heading_day = None
        for n, line in enumerate(iter_lines(p), 1):
            s = line.strip()
            own = [d for d in _DATE.findall(s) if d <= today.isoformat()]
            if s.startswith("#"):
                heading_day = max(own) if own else None
            day = max(own) if own else heading_day
            if day and len(s) >= 20:
                out.append({"source": "decision-doc", "ref": f"{p}:{n}", "date": day, "kind": "doc-update",
                            "text": s[:300], "scope": scope, "file": str(p), "line": n})
    return out


def goal_source(scope, rows):
    """The newest plan or doc of the scope by its newest dated line (else its mtime), with
    PLAN.md's own date beside it, so the goal is proposed from what is current and not from a
    stale PLAN.md (rodge's was 2 weeks old). None when the scope has no doc."""
    docs = [r for r in rows if r["scope"] == scope and r["kind"] in ("plan", "decision-doc", "design-doc")]
    if not docs:
        return None

    def doc_date(r):
        return r["last_dated"] or r["modified"] or ""
    best = max(docs, key=lambda r: (doc_date(r), r["path"]))
    plans = [r for r in docs if Path(r["path"]).name.lower() == "plan.md"]
    plan = max(plans, key=lambda r: (doc_date(r), r["path"])) if plans else None
    return {"scope": scope, "path": best["path"], "kind": best["kind"], "date": doc_date(best),
            "date_basis": "dated-line" if best["last_dated"] else "modified",
            "plan_path": plan["path"] if plan else None, "plan_date": doc_date(plan) if plan else None}


def find_sources(scope, today=None, people=None):
    """Decision docs, in-repo logs and the code root a free scout may measure (SKILL.md lane L3).

    Doc rows carry `last_dated` (newest dated line) and `modified`; goal_source() reads them."""
    today = today or date.today()
    people = known_people() if people is None else people
    root = Path(scope)
    rows = []
    if not root.is_dir():
        return rows
    for p in _doc_paths(root):
        text = p.read_text(encoding="utf-8", errors="replace")
        try:
            modified = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d")
        except OSError:
            modified = None
        rows.append({"scope": scope, "kind": _doc_kind(p), "path": str(p), "bytes": len(text.encode("utf-8")),
                     "marks": _doc_marks(text, people), "last_dated": _last_dated(text, today),
                     "modified": modified})
    rows += _log_rows(scope, _log_files(root, LOG_DEPTH))
    rows.append({"scope": scope, "kind": "code", "path": str(root)})
    return rows


# ---------------------------------------------------------------- backlog

_TODO_ID = re.compile(r"^([A-Za-z0-9]+-\d+)\b")


def open_todos(scope):
    """The scope repo's open todos (`.claude/todos/*.md`, never `done/`), so a survivor that
    restates one can be shown as 'already a todo' instead of a new pick."""
    d = Path(scope) / ".claude" / "todos"
    out = []
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.md")):
        m = _TODO_ID.match(p.name)
        if not m:
            continue
        title = None
        for line in iter_lines(p):
            t = re.match(r"^(?:title:\s*|#\s+)(.+)$", line.strip())
            if t:
                title = t.group(1).strip().strip("\"'")
                break
        out.append({"scope": str(scope), "id": m.group(1), "path": str(p),
                    "title": title or p.stem[len(m.group(1)) + 1:].replace("-", " ")})
    return out


# ---------------------------------------------------------------- dump

def _window(now_arg, days):
    now = _parse_now(now_arg)
    start_day = (now - timedelta(days=days)).date()
    return now, datetime.combine(start_day, time(0), tzinfo=now.tzinfo)


def _parse_now(now_arg):
    if not now_arg:
        return datetime.now().astimezone()
    t = datetime.fromisoformat(now_arg.replace("Z", "+00:00"))
    return t if t.tzinfo else t.astimezone()


def _cell(s, limit=160):
    s = " ".join(str(s).split())
    if len(s) > limit:
        s = s[:limit - 3] + "..."
    return s.replace("|", "\\|")


def _subagent_files(transcript):
    d = transcript.parent / transcript.stem / "subagents"
    return sorted(d.glob("agent-*.jsonl")) if d.is_dir() else []


def cmd_dump(args):
    scopes = [s.strip() for s in args.scope.split(",") if s.strip()]
    now, start = _window(args.now, args.days)
    projects = Path(args.projects_dir) if args.projects_dir else _default_projects()
    decisions_dir = Path(args.decisions_dir) if args.decisions_dir else _default_decisions()
    digests_dir = Path(args.digests_dir) if args.digests_dir else DEFAULT_DIGESTS
    archive_dir = Path(args.archive_dir) if args.archive_dir else DEFAULT_ARCHIVE
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    def in_window(day):
        try:
            return start.date() <= date.fromisoformat(day) <= now.date()
        except (TypeError, ValueError):
            return False

    top = {p.stem: p for p in sorted(projects.glob("*/*.jsonl"))} if projects.is_dir() else {}
    scope_cache = {}

    def scope_of(uuid):
        if uuid not in scope_cache:
            scope_cache[uuid] = match_scope(first_cwd(top[uuid]), scopes)
        return scope_cache[uuid]

    # Decisions logs: kinds come from every entry, clusters only from in-window card entries.
    stems, card_subs, finish_subs, all_entries = set(), set(), set(), []
    warnings = []
    logs_touched = 0
    if decisions_dir.is_dir():
        for f in sorted(decisions_dir.glob("*.decisions.md")):
            stem = f.name[:-len(".decisions.md")]
            stems.add(stem)
            text = f.read_text(encoding="utf-8", errors="replace")
            parsed = parse_decisions(text, str(f))
            warnings.extend(decisions_format_warnings(text, str(f), parsed))
            try:
                logs_touched += f.stat().st_mtime >= start.timestamp()
            except OSError:
                pass
            for e in parsed:
                e["owner"] = e["sub"] or stem
                e["chats"] = {stem, e["sub"]} - {None}
                if e["sub"]:
                    (card_subs if e["kind"] == "card" else finish_subs).add(e["sub"])
                all_entries.append(e)

    unresolved_chats = 0
    missing_subs = set()
    gone_logs = set()
    entries = []
    in_window_entries = 0
    for e in all_entries:
        if not in_window(e["date"]):
            continue
        in_window_entries += 1
        if e["owner"] not in top:
            if e["sub"]:
                missing_subs.add(e["sub"])
            elif e["kind"] == "card":
                gone_logs.add(e["owner"])
            continue
        if e["kind"] != "card":
            continue
        sc = scope_of(e["owner"])
        if sc is None:
            continue
        kind_of_noise = card_noise(e["question"])
        entries.append({"source": "card", "ref": e["ref"], "date": e["date"], "question": e["question"],
                        "answer": e["answer"], "superseded": e["superseded"], "scope": sc,
                        "sub": e["sub"], "label": e["label"], "noise": kind_of_noise,
                        "owner": e["owner"], "chats": e["chats"], "answer_line": e["answer_line"]})
    # The daemon only appends, so a log changed in the window holds an entry dated in it.
    if logs_touched and not in_window_entries:
        warnings.append(f"{logs_touched} decisions log(s) changed in the window but no entry in the window "
                        f"parsed; check the log format before reading this as a quiet month")

    # Digest "Decided" lines are Claude's after-job notes; only a line marked "Joe:" is Joe's call.
    claude_lines = 0
    digest_entries = []
    if digests_dir.is_dir():
        for f in sorted(digests_dir.glob("*.md")):
            d = parse_digest(f.read_text(encoding="utf-8", errors="replace"))
            if not in_window(d["date"]) or not d["decided"]:
                continue
            if d["session"] in top:
                sc = scope_of(d["session"])
                if sc is None:
                    continue
            else:
                names = [s for s in scopes if _folder_name(s).lower() == d["repo"].lower()]
                if not names:
                    unresolved_chats += 1
                    continue
                sc = names[0]
            for i, piece in enumerate(d["decided"]):
                if not piece.lower().startswith("joe:"):
                    claude_lines += 1
                    continue
                digest_entries.append({"source": "digest", "ref": f"{f}#{i}", "date": d["date"],
                                       "question": d["title"], "answer": piece, "superseded": False,
                                       "scope": sc, "session": d["session"]})
    cards_only = list(entries)
    kept_digest, dup_digest = drop_digest_duplicates(digest_entries, cards_only)
    entries.extend(kept_digest)

    include = []
    for item in [x.strip() for x in (args.include_refs or "").split(",") if x.strip()]:
        stem, _, dn = item.partition("#")
        include.append(f"{decisions_dir / (stem + '.decisions.md')}#{dn}")
    clusters = cluster(entries, include, EXAMINE_CAP, now.date())
    found_refs = {_norm_ref(x["ref"]) for c in clusters for x in c["entries"]}
    for r in include:
        if _norm_ref(r) not in found_refs:
            warnings.append(f"--include-refs {r} matched no in-window, in-scope card entry")
    if gone_logs:
        warnings.append(f"{len(gone_logs)} decisions log(s) whose main chat transcript is gone; their "
                        f"in-window card entries were dropped: {', '.join(sorted(gone_logs))}")

    chats, scanned = [], []
    for uuid, path in top.items():
        try:
            if path.stat().st_mtime < start.timestamp():
                continue
        except OSError:
            continue
        sc = scope_of(uuid)
        if sc is None:
            unresolved_chats += 1
            continue
        kind = chat_kind(uuid, card_subs, finish_subs, stems)
        u = sum_usage(iter_lines(path), [iter_lines(s) for s in _subagent_files(path)])
        chats.append({"session": uuid, "scope": sc, "kind": kind, "first_ts": u["first_ts"],
                      "last_ts": u["last_ts"], "wall_s": _round(u["wall_s"]), "input": u["input"],
                      "cache_write": u["cache_write"], "cache_read": u["cache_read"], "output": u["output"],
                      "input_equiv": _round(u["input_equiv"]),
                      # `other` held 80% of spend with no breakdown in round 1; the first turn says how it began.
                      "start": start_kind(first_user_text(path)) if kind == "other" else None})
        scanned.append((uuid, path, sc, kind))

    # Every in-window transcript, not just in-scope ones: a ~/.claude chat can spawn or respawn
    # into this scope, and its brief would otherwise read as Joe's words.
    writers = []
    for p in top.values():
        try:
            if p.stat().st_mtime >= start.timestamp():
                writers.append(p)
        except OSError:
            continue
    claude_texts = claude_written_texts(writers)
    complaints = []
    for uuid, path, sc, kind in scanned:
        # Subs talk to their main chat, not to Joe; every other chat may carry Joe's own turns.
        if kind in ("main", "other"):
            complaints.extend(complaint_hits(str(path), sc, start, now, uuid in stems, claude_texts))
    complaints.extend(card_answer_complaints(cards_only, claude_texts))

    chats.sort(key=lambda c: (-c["input_equiv"], c["session"]))
    per_session = {}
    for h in complaints:
        s = per_session.setdefault(h["session"], {"n": 0, "newest": ""})
        s["n"] += 1
        s["newest"] = max(s["newest"], h.get("ts") or "")
    complaints.sort(key=lambda h: (-per_session[h["session"]]["n"], _neg_str(per_session[h["session"]]["newest"]),
                                   h["session"], h["line"]))
    git_rows = []
    git_cut = 0
    since = start.strftime("%Y-%m-%dT00:00:00")
    commits_by_scope = {}
    for sc in scopes:
        commits = git_commits(sc, since)
        groups = git_groups(sc, since, commits) if commits is not None else None
        commits_by_scope[sc] = commits or []
        if groups is None:
            warnings.append(f"git log failed for {sc}; L4 has no rows for it")
            continue
        git_rows.extend(groups[:CAPS["git"]])
        git_cut += max(0, len(groups) - CAPS["git"])
    p0 = phase0(archive_dir, scopes, warnings)
    extra_logs = [x.strip() for x in (args.logs or "").split(",") if x.strip()]
    for d in extra_logs:
        if not Path(d).is_dir():
            warnings.append(f"--logs {d} is not a folder")
    people = known_people()
    sources = [row for sc in scopes for row in find_sources(sc, now.date(), people)]
    # Without --logs, each scope's app log folders are found by app name under AppData.
    if not extra_logs:
        for sc in scopes:
            auto = extra_log_rows(sc, app_log_folders(sc), sources)
            for r in auto:
                r["via"] = "app-name"
            sources += auto
    # Listed once, under the first scope, whether or not that scope's folder exists.
    if extra_logs and scopes:
        listed = {_norm(_real(r["path"])) for r in sources if r.get("kind") == "log"}
        found = len({_norm(_real(p)) for d in extra_logs for p in _log_files(d, LOG_FOLDER_DEPTH)} - listed)
        sources += extra_log_rows(scopes[0], extra_logs, sources)
        if found > CAPS["logs"]:
            warnings.append(f"--logs: {found} log files found, only the newest {CAPS['logs']} are listed")
    for w in warnings:
        print(f"WARNING: {w}", file=sys.stderr)

    link_outcomes(clusters, complaints, commits_by_scope)
    for e in all_entries:
        e["scope"] = scope_of(e["owner"]) if e["owner"] in top else None
    pool = decision_pool(all_entries)
    for sc in scopes:
        pool += dated_doc_lines(sc, now.date())
    attach_later_entries(clusters, pool)
    todos = [t for sc in scopes for t in open_todos(sc)]
    goals = [g for g in (goal_source(sc, sources) for sc in scopes) if g]

    files = {"chats": chats, "clusters": clusters, "complaints": complaints, "git": git_rows, "phase0": p0,
             "sources": sources, "todos": todos, "goal": goals}
    for name, rows in files.items():
        _write_jsonl(out / f"{name}.jsonl", rows)

    counts = {"claude_lines": claude_lines, "digest_dups": len(dup_digest)}
    summary = _summary(out, args, scopes, now, start, files, archive_dir, unresolved_chats,
                       len(missing_subs), warnings, git_cut, counts)
    with open(out / "summary.md", "w", encoding="utf-8", newline="") as fh:
        fh.write(summary)
    return 0


def _neg_str(s):
    """Sort key that orders ISO timestamps newest first inside an ascending sort."""
    return tuple(-ord(ch) for ch in s)


def _summary(out, args, scopes, now, start, files, archive_dir, unresolved_chats, missing_subs, warnings,
             git_cut, counts=None):
    counts = counts or {}
    chats, clusters, complaints = files["chats"], files["clusters"], files["complaints"]
    git_rows, p0, sources = files["git"], files["phase0"], files.get("sources", [])
    L = [f"# /grill dump", "",
         f"Window: {start:%Y-%m-%d} to {now:%Y-%m-%d} ({args.days} days). Run dir: {out}", "",
         "Scopes:"] + [f"- {s}" for s in scopes] + [""]
    L += ["Every row cites its run-dir `file:line`; cite that as the receipt. Cells are cut to fit:",
          "read the full text from the cited JSONL line, never from this table.", ""]
    if warnings:
        L += ["## Warnings", ""] + [f"- {w}" for w in warnings] + [""]

    L += ["## Totals (all chats in scope)", "",
          "`main` owns a decisions log; `other` is every chat that neither owns one nor is a logged sub.", "",
          "| scope | kind | chats | input-equiv | wall min |", "|---|---|---|---|---|"]
    for s in scopes:
        for k in KINDS:
            mine = [c for c in chats if c["scope"] == s and c["kind"] == k]
            L.append(f"| {s} | {k} | {len(mine)} | {sum(c['input_equiv'] for c in mine)} | "
                     f"{_round(sum(c['wall_s'] for c in mine) / 60)} |")
    L.append("")
    L += ["`other` by how the chat started (first turn: gate hand-off, scheduled wake, unlogged `Job:`/`Brief:` "
          "sub, slash command, plain):", "",
          "| scope | start | chats | input-equiv | wall min |", "|---|---|---|---|---|"]
    for s in scopes:
        for st in OTHER_STARTS:
            mine = [c for c in chats if c["scope"] == s and c["kind"] == "other" and c.get("start") == st]
            if mine:
                L.append(f"| {s} | {st} | {len(mine)} | {sum(c['input_equiv'] for c in mine)} | "
                         f"{_round(sum(c['wall_s'] for c in mine) / 60)} |")
    L.append("")

    L += ["## Phase 0", ""]
    for s in scopes:
        a = newest_archive(archive_dir, s)
        L.append(f"- {s}: newest archive {a} ({a.stem})" if a else f"- {s}: no archive yet")
    L += ["", "| receipt | scope | slug | surface | todo | state | declined | never raise |",
          "|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(p0, 1):
        L.append(f"| `{out / 'phase0.jsonl'}:{i}` | {r['scope']} | {r['slug']} | {_cell(r['surface'])} | "
                 f"{_cell(r['todo'])} | {r['state']} | {r['declined']} | {'yes' if r['never_raise'] else 'no'} |")
    never = [r["slug"] for r in p0 if r["never_raise"]]
    L += ["", f"Never raise again: {', '.join(never) if never else 'none'}", ""]

    L += [f"## L1 chats (top {CAPS['chats']} by input-equiv)", "",
          "| receipt | session | scope | kind | input-equiv | wall min |", "|---|---|---|---|---|---|"]
    for i, c in enumerate(chats[:CAPS["chats"]], 1):
        L.append(f"| `{out / 'chats.jsonl'}:{i}` | {c['session']} | {c['scope']} | {c['kind']} | "
                 f"{c['input_equiv']} | {_round(c['wall_s'] / 60)} |")
    if len(chats) > CAPS["chats"]:
        L.append(f"\n{len(chats) - CAPS['chats']} more not shown")
    L.append("")

    examined = [(i, c) for i, c in enumerate(clusters, 1) if c["examined"]]
    L += ["## L2 clusters (examined)", "",
          "Joe's card answers first; a sub's cards form one thread. Basis `outcome` only when a later round "
          "re-asks the same subject, the log marks the call closed, or a complaint or commit links to it "
          f"(`basis_why`, `outcome_links`); else `reasoning`, judged on the reasoning at the time "
          "(no evidence of an outcome yet, at any age). `later_entries` "
          "lists later log or doc entries on the same subject.", "",
          "| receipt | rank | scope | source | thread | rounds | age days | basis | first entry: question -> answer |",
          "|---|---|---|---|---|---|---|---|---|"]
    for i, c in examined:
        e = c["entries"][0]
        L.append(f"| `{out / 'clusters.jsonl'}:{i}` | {c['rank']} | {c['scope']} | {c['source']} | "
                 f"{_cell(c.get('thread') or '-', 40)} | {c['size']} | {c['age_days']} | {c['basis_hint']} | "
                 f"{_cell(e['question'] + ' -> ' + e['answer'])} |")
    L.append("")
    for s in scopes:
        mine = [c for c in clusters if c["scope"] == s]
        seen = sum(1 for c in mine if c["examined"])
        cards = sum(1 for c in mine if c["source"] == "card")
        L.append(f"- {s}: {seen} examined, {len(mine) - seen} not examined, of {len(mine)} clusters "
                 f"({cards} from cards)")
    not_examined = len(clusters) - len(examined)
    if not_examined:
        L.append(f"\n{not_examined} more not shown (not examined)")
    idle_noise = [(i, c) for i, c in enumerate(clusters, 1) if c["noise"] and not c["examined"]]
    L.append(f"\nLogistics cards (permission, lift, release-timing, scheduling and clarification asks), "
             f"not examined: {len(idle_noise)}. "
             f"Digest lines not marked `Joe:`, left out as Claude's calls: {counts.get('claude_lines', 0)}. "
             f"`Joe:` digest lines dropped because the same chat's card answer already holds the call: "
             f"{counts.get('digest_dups', 0)}.")
    # Listed so a product call the noise rule misfiled can be pulled in with --include-refs.
    for i, c in idle_noise[:CAPS["clusters"]]:
        L.append(f"- `{out / 'clusters.jsonl'}:{i}` {c['noise']}: {_cell(c['entries'][0]['question'], 120)}")
    L += ["", "### Threads with later rounds (outcome evidence for the first call)", ""]
    rounds = [(i, c) for i, c in enumerate(clusters, 1) if c["revisits"] and not c["noise"]]
    for i, c in rounds[:CAPS["clusters"]]:
        L.append(f"- `{out / 'clusters.jsonl'}:{i}` {c['size']} rounds, {c['first_date']} to {c['last_date']}"
                 f"{', examined' if c['examined'] else ''}: {_cell(c.get('thread') or c['entries'][0]['question'], 80)}")
    if not rounds:
        L.append("none")
    elif len(rounds) > CAPS["clusters"]:
        L.append(f"\n{len(rounds) - CAPS['clusters']} more not shown")
    L += ["", "### Reversed, not examined (patterns, no verdict)", "",
          "Only a card entry the log marks `Closed by` counts; today's logs close finish entries only.", ""]
    rev = [(i, c) for i, c in enumerate(clusters, 1) if c["reversed"] and not c["examined"]]
    for i, c in rev:
        L.append(f"- `{out / 'clusters.jsonl'}:{i}` revisits {c['revisits']}: {_cell(c['entries'][0]['question'])}")
    if not rev:
        L.append("none")
    L += ["", "### Later entries on the same subject (examined clusters; may undo or re-scope the call)", ""]
    later = [(i, c) for i, c in enumerate(clusters, 1) if c["later_entries"]]
    for i, c in later:
        L.append(f"- `{out / 'clusters.jsonl'}:{i}` {len(c['later_entries'])} later: "
                 f"{_cell(c['later_entries'][0]['text'], 100)} ({c['later_entries'][0]['source']}, "
                 f"{c['later_entries'][0]['date']})")
    if not later:
        L.append("none")
    L.append("")

    L += ["## Goal source and open todos", ""]
    for r in files.get("goal", []):
        L.append(f"- {r['scope']}: newest dated plan or doc {r['path']} ({r['date']}, {r['date_basis']}); "
                 f"PLAN.md: {r['plan_path'] or 'none'} ({r['plan_date'] or '-'})")
    todos = files.get("todos", [])
    for s in scopes:
        mine = [t for t in todos if t["scope"] == s]
        L.append(f"- {s}: {len(mine)} open todos in `{out / 'todos.jsonl'}`")
    L.append("")

    L += ["## L4 git (commit outcomes per path group)", "",
          "| receipt | repo | group | total | feat | fix | revert | later fixes | added then deleted | never touched |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    # git.jsonl already holds at most CAPS["git"] groups per scope; git_cut counts the rest.
    for i, g in enumerate(git_rows, 1):
        L.append(f"| `{out / 'git.jsonl'}:{i}` | {g['repo']} | {g['group']} | {g['total']} | {g['feat']} | "
                 f"{g['fix']} | {g['revert']} | {g['later_fix_count']} | {g['added_then_deleted_count']} | "
                 f"{g['never_touched_count']} |")
    if git_cut:
        L.append(f"\n{git_cut} more not shown (path groups)")
    L.append("")

    L += [f"## L5 complaints (top {CAPS['complaints']}, sessions by hit count)", "",
          "| receipt | session | date | categories | text |", "|---|---|---|---|---|"]
    for i, h in enumerate(complaints[:CAPS["complaints"]], 1):
        L.append(f"| `{out / 'complaints.jsonl'}:{i}` | {h['session']} | {(h.get('ts') or '')[:10]} | "
                 f"{','.join(str(x) for x in h['categories'])} | {_cell(h['text'], 120)} |")
    if len(complaints) > CAPS["complaints"]:
        L.append(f"\n{len(complaints) - CAPS['complaints']} more not shown")
    L.append("")

    L += ["## Sources for scouts (decision docs, logs, code)", "",
          "| receipt | scope | kind | path | size | marks or modified |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(sources, 1):
        extra = ", ".join(f"{k} {v}" for k, v in r.get("marks", {}).items()) or r.get("modified", "")
        L.append(f"| `{out / 'sources.jsonl'}:{i}` | {r['scope']} | {r['kind']} | {r['path']} | "
                 f"{r.get('bytes', '')} | {_cell(extra, 80)} |")
    if not sources:
        L.append("none")
    L.append("")

    L += ["## Unresolved (counted only, never rows)", "",
          f"- in-window chats outside the scope (or unmatched): {unresolved_chats}",
          f"- `Sub:` uuids with no transcript: {missing_subs}", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- other commands

def _rows_paths(patterns):
    """Each argument, glob-expanded here because PowerShell passes `l3_*.jsonl` through as is."""
    paths = []
    for pat in patterns:
        hits = sorted(glob.glob(pat)) if glob.has_magic(pat) else [pat]
        paths.extend(Path(h) for h in hits) if hits else paths.append(Path(pat))
    return paths


def _check_row(r):
    if "receipt" not in r:
        return "missing receipt"
    if isinstance(r["receipt"], dict) and "none_searched" in r["receipt"]:
        return "receipt: a candidate or scout row needs a real {file, line, quote}, not none_searched"
    e = verify_receipt(r["receipt"])
    if e:
        return f"receipt: {e}"
    if r.get("alt_receipt") is not None:
        alt = r["alt_receipt"]
        e = _receipt_shape(alt, allow_none=False) or _receipt_content(alt)
        if e:
            return f"alt_receipt: {e}"
    if r.get("lane") == "L2" and r.get("basis") not in BASES:
        return f"basis {r.get('basis')!r}: an L2 candidate says outcome or reasoning"
    return None


def cmd_check_receipts(args):
    """Checks candidates.jsonl and every scout reply file (l3_<n>.jsonl) the same way."""
    paths = _rows_paths(args.rows)
    bad = 0
    for path in paths:
        if len(paths) > 1:
            print(f"# {path}")
        if not path.is_file():
            print(f"no such rows file: {path}")
            bad += 1
            continue
        for n, line in enumerate(iter_lines(path), 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                print(f"BAD line{n} not JSON")
                bad += 1
                continue
            if not isinstance(r, dict):
                print(f"BAD line{n} not a JSON object")
                bad += 1
                continue
            label = r.get("slug") or _cell(r.get("measurement") or "", 40).replace(" ", "-") or f"line{n}"
            err = _check_row(r)
            if err:
                print(f"BAD {label} {err}")
                bad += 1
            else:
                print(f"OK {label}")
    return 1 if bad else 0


def cmd_gate(args):
    clusters_path = Path(args.clusters)
    # A mistyped --clusters path must not read as "no decisions in window" and pass.
    if not clusters_path.is_file():
        print(f"FAIL rule 1 -: no clusters file at {clusters_path}")
        return 1
    try:
        rows = _read_jsonl(args.rows)
        clusters = _read_jsonl(clusters_path)
    except ValueError as e:
        print(f"FAIL rule 2 -: {e}")
        return 1
    scopes = [s.strip() for s in args.scope.split(",") if s.strip()]
    projects = Path(args.projects_dir) if args.projects_dir else _default_projects()
    code, text = gate(rows, clusters, str(clusters_path.resolve().parent), scopes, str(projects),
                      args.allow_all_keep)
    print(text)
    return code


def cmd_cost(args):
    projects = Path(args.projects_dir) if args.projects_dir else _default_projects()
    hits = sorted(projects.glob(f"*/{glob.escape(args.session)}.jsonl")) if projects.is_dir() else []
    if not hits:
        print(f"no transcript named {args.session}.jsonl under {projects}")
        return 1
    path = hits[0]
    subs = _subagent_files(path)
    u = sum_usage(iter_lines(path), [iter_lines(s) for s in subs])
    print(f"Cost: main {_round(u['input_equiv'])} input-equiv tokens, {len(subs)} agents, "
          f"{_round(u['wall_s'] / 60)} min")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="grill_dump.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dump")
    d.add_argument("--scope", required=True)
    d.add_argument("--days", type=int, default=30)
    d.add_argument("--now")
    d.add_argument("--include-refs", default="")
    d.add_argument("--projects-dir")
    d.add_argument("--decisions-dir")
    d.add_argument("--digests-dir")
    d.add_argument("--archive-dir")
    d.add_argument("--logs", default="", help="extra log folders for scouts, comma-separated")
    d.add_argument("--out", required=True)
    c = sub.add_parser("check-receipts")
    c.add_argument("rows", nargs="+")
    g = sub.add_parser("gate")
    g.add_argument("rows")
    g.add_argument("--clusters", required=True)
    g.add_argument("--scope", required=True)
    g.add_argument("--projects-dir")
    g.add_argument("--allow-all-keep")
    k = sub.add_parser("cost")
    k.add_argument("--session", required=True)
    k.add_argument("--projects-dir")
    args = parser.parse_args(argv)
    return {"dump": cmd_dump, "check-receipts": cmd_check_receipts, "gate": cmd_gate,
            "cost": cmd_cost}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
