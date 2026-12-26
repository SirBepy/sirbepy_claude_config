"""Self-test for grill_dump.py. Builds every input in a temp dir (transcripts, decisions logs,
digests, archives, git repos), so it never reads real data and runs on CI's bare Windows runner.

Run: python skills/grill/test_grill_dump.py   (exit 0 = all pass). pytest also collects it.
"""

import contextlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import grill_dump  # noqa: E402

FIXTURES = HERE / "fixtures"
NOW = "2026-11-12T12:00:00+00:00"

MAIN = "11111111-0000-0000-0000-000000000001"
SUBCARD = "11111111-0000-0000-0000-000000000002"
SUBFIN = "11111111-0000-0000-0000-000000000003"
UNLOGGED = "11111111-0000-0000-0000-000000000004"
OUTSIDE = "11111111-0000-0000-0000-000000000005"
WORKTREE = "11111111-0000-0000-0000-000000000006"
PREFIX_TRAP = "11111111-0000-0000-0000-000000000007"
OLD = "11111111-0000-0000-0000-000000000008"
MISSING_SUB = "11111111-0000-0000-0000-000000000009"
GONE = "11111111-0000-0000-0000-000000000010"


def epoch(iso):
    return datetime.fromisoformat(iso).timestamp()


IN_WINDOW_MTIME = epoch("2026-10-20T12:00:00+00:00")
OLD_MTIME = epoch("2026-09-01T12:00:00+00:00")


# ---------------------------------------------------------------- helpers

def run_cli(args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = grill_dump.main(args)
    return code, out.getvalue()


def joe(text, ts, cwd=None, origin="sdk", **extra):
    r = {"type": "user", "message": {"role": "user", "content": text}, "timestamp": ts}
    if origin is not None:
        r["promptSource"] = origin
        r["turnOrigin"] = origin
    if cwd is not None:
        r["cwd"] = cwd
    r.update(extra)
    return json.dumps(r)


def asst(mid, ts, inp=0, cw=0, cr=0, out=0):
    return json.dumps({
        "type": "assistant", "timestamp": ts,
        "message": {"id": mid, "role": "assistant", "content": [],
                    "usage": {"input_tokens": inp, "cache_creation_input_tokens": cw,
                              "cache_read_input_tokens": cr, "output_tokens": out}},
    })


def write_lines(path, lines, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("".join(line + "\n" for line in lines))
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def copy_fixture(name, dest, root=None):
    text = (FIXTURES / name).read_text(encoding="utf-8")
    if root is not None:
        text = text.replace("__ROOT__", str(root))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def git(repo, *args, date=None):
    env = dict(os.environ)
    if date:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    cmd = ["git", "-c", "user.name=grill-test", "-c", "user.email=grill@example.invalid",
           "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={Path(repo) / '.nohooks'}",
           "-c", "core.autocrlf=false", "-C", str(repo), *args]
    return subprocess.run(cmd, check=True, env=env, capture_output=True, text=True).stdout.strip()


def put(repo, rel, text="x\n"):
    p = Path(repo) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def commit(repo, msg, date):
    git(repo, "add", "-A", date=date)
    git(repo, "commit", "-q", "-m", msg, date=date)
    return git(repo, "rev-parse", "--short=7", "HEAD")


def read_jsonl(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return [json.loads(line) for line in fh.read().split("\n") if line.strip()]


def build_world(root):
    """The shared fixture world for tests 2, 4 and 5. Returns a dict of paths."""
    root = Path(root)
    scope = root / "demo-repo"
    projects = root / "projects"
    decisions = root / "decisions"
    digests = root / "digests"
    archive = root / "archive"
    proj = projects / "C--demo"
    s = str(scope)

    scope.mkdir(parents=True)
    git(scope, "init", "-q")
    put(scope, "README.md", "demo\n")
    commit(scope, "FEAT: start the demo", "2026-10-20T12:00:00+00:00")

    main_lines = [
        json.dumps({"type": "session-owner", "sessionId": MAIN}),
        json.dumps({"type": "queue-operation", "operation": "enqueue"}),
        joe("this is wrong, fix the layout", "2026-10-20T10:00:00Z", cwd=s),       # 3: cat 1
        joe("the old menu is wrong", "2026-09-01T10:00:00Z", cwd=s),               # 4: out of window
        asst("msg_a", "2026-10-20T10:01:00Z", 100, 1000, 10000, 50),
        asst("msg_a", "2026-10-20T10:01:30Z", 100, 1000, 10000, 60),
        joe("please revert that change", "2026-10-20T10:02:00Z", cwd=s),           # 7: cat 2
        joe("why did you delete the file", "2026-10-20T10:03:00Z", cwd=s),         # 8: cat 3
        joe("it keeps failing on start", "2026-10-20T10:04:00Z", cwd=s),           # 9: cat 4
        joe("the log is too noisy", "2026-10-20T10:05:00Z", cwd=s),                # 10: cat 5
        joe("that's not what I asked for", "2026-10-20T10:06:00Z", cwd=s),         # 11: cat 6
        joe("i don't need this panel", "2026-10-20T10:07:00Z", cwd=s),             # 12: cat 7
        joe("the build is wrong", "2026-10-20T10:08:00Z", cwd=s, origin="peer", isMeta=True),
        json.dumps({"type": "user", "timestamp": "2026-10-20T10:09:00Z", "promptSource": "sdk",
                    "message": {"role": "user",
                                "content": [{"type": "tool_result", "content": "wrong output"}]}}),
        joe("<system-reminder>this is broken</system-reminder>", "2026-10-20T10:10:00Z", cwd=s),
        joe("this is wrong", "2026-10-20T10:11:00Z", cwd=s, isSidechain=True),
        joe("it is still broken", "2026-10-20T10:12:00Z", cwd=s, origin=None),     # 17: cat 1
        asst("msg_z", "2026-10-20T10:13:00Z", 1, 0, 0, 1),
    ]
    write_lines(proj / f"{MAIN}.jsonl", main_lines, IN_WINDOW_MTIME)
    write_lines(proj / MAIN / "subagents" / "agent-x.jsonl",
                [asst("msg_b", "2026-10-20T10:05:00Z", 7, 0, 0, 3)], IN_WINDOW_MTIME)

    write_lines(proj / f"{SUBCARD}.jsonl", [
        joe("Job: the old exporter is wrong, rebuild it", "2026-10-22T09:00:00Z", cwd=s),
        joe("this is still wrong", "2026-10-22T09:05:00Z", cwd=s),
        asst("msg_c", "2026-10-22T09:06:00Z", 5, 0, 0, 5),
    ], IN_WINDOW_MTIME)
    write_lines(proj / f"{SUBFIN}.jsonl", [
        joe("Job: nested change, the menu is broken", "2026-10-24T09:00:00Z", cwd=s),
        asst("msg_d", "2026-10-24T09:01:00Z", 6, 0, 0, 6),
    ], IN_WINDOW_MTIME)
    # Case and slash variant of the scope path: matching must normalise both.
    write_lines(proj / f"{UNLOGGED}.jsonl", [
        joe("Brief: the old parser is wrong", "2026-10-25T09:00:00Z", cwd=s.upper().replace("\\", "/")),
        joe("thanks, looks good", "2026-10-25T09:02:00Z"),
        asst("msg_e", "2026-10-25T09:03:00Z", 4, 0, 0, 4),
    ], IN_WINDOW_MTIME)
    write_lines(proj / f"{OUTSIDE}.jsonl", [
        joe("this is wrong elsewhere", "2026-10-25T09:00:00Z", cwd=str(root / "other")),
        asst("msg_f", "2026-10-25T09:01:00Z", 9, 0, 0, 9),
    ], IN_WINDOW_MTIME)
    write_lines(proj / f"{PREFIX_TRAP}.jsonl", [
        joe("hello", "2026-10-25T09:00:00Z", cwd=str(root / "demo-repo-two")),
    ], IN_WINDOW_MTIME)
    write_lines(proj / f"{WORKTREE}.jsonl", [
        joe("Brief: hello", "2026-10-26T09:00:00Z", cwd=str(scope / ".claude" / "worktrees" / "wt1")),
        joe("this is annoying", "2026-10-26T09:01:00Z"),                           # 2: cat 5
        asst("msg_g", "2026-10-26T09:02:00Z", 3, 0, 0, 3),
    ], IN_WINDOW_MTIME)
    write_lines(proj / f"{OLD}.jsonl", [
        joe("this is wrong", "2026-09-01T09:00:00Z", cwd=s),
    ], OLD_MTIME)

    copy_fixture("main.decisions.md", decisions / f"{MAIN}.decisions.md")
    copy_fixture("subcard.decisions.md", decisions / f"{SUBCARD}.decisions.md")
    # A main chat whose transcript is gone: its card entries are dropped with a warning, not counted.
    (decisions / f"{GONE}.decisions.md").write_text(
        "# Decisions log\n\n## D1 - card - 2026-10-21 - main chat\nQuestion: Ship dark mode?\nAnswer: Yes\n"
        "\n## D2 - card - 2026-10-22 - main chat\nQuestion: Ship light mode?\nAnswer: Yes\n", encoding="utf-8")
    (decisions / f"{MAIN}.digest.md").write_text("not a decisions log\n", encoding="utf-8")
    copy_fixture("digest-weekly.md", digests / f"{MAIN}.md")
    copy_fixture("digest-archive.md", digests / "99999999-0000-0000-0000-000000000001.md")
    copy_fixture("digest-old.md", digests / "88888888-0000-0000-0000-000000000001.md")
    copy_fixture("digest-nowhere.md", digests / "99999999-0000-0000-0000-000000000002.md")

    copy_fixture("archive-demo-new.md", archive / "demo-repo" / "2026-10-15.md", root)
    copy_fixture("archive-demo-old.md", archive / "demo-repo" / "2026-09-15.md", root)
    put(scope, ".claude/todos/pc-0001-sidebar-cost.md", "# todo\n")
    put(root / ".claude", ".claude/todos/done/pc-0002-backup.md", "# todo\n")

    return {"root": root, "scope": scope, "projects": projects, "decisions": decisions,
            "digests": digests, "archive": archive, "proj": proj}


def dump_world(w, out, *extra):
    args = ["dump", "--scope", str(w["scope"]), "--now", NOW, "--out", str(out),
            "--projects-dir", str(w["projects"]), "--decisions-dir", str(w["decisions"]),
            "--digests-dir", str(w["digests"]), "--archive-dir", str(w["archive"]), *extra]
    return run_cli(args)


@contextlib.contextmanager
def tmpdir():
    d = tempfile.mkdtemp(prefix="grill-test-")
    try:
        yield Path(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- 1. parse_decisions

def test_parse_decisions():
    path = FIXTURES / "main.decisions.md"
    entries = grill_dump.parse_decisions(path.read_text(encoding="utf-8"), str(path))
    by_n = {e["n"]: e for e in entries}
    assert sorted(by_n) == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    d1 = by_n[1]
    assert d1["kind"] == "card" and d1["date"] == "2026-10-20" and d1["label"] == "main chat"
    assert d1["sub"] is None
    assert d1["question"] == "Should the sidebar dashboard show token cost per chat kind?"
    assert d1["answer"] == "Yes, show cost per chat kind\nin the sidebar dashboard"
    assert d1["ref"] == f"{path}#D1"
    assert by_n[2]["sub"] == SUBCARD and by_n[2]["label"] == "alpha-sub"
    assert by_n[5]["kind"] == "finish" and by_n[5]["decided"] == "Group release notes commits by ticket number"
    assert by_n[6]["superseded"] is True and by_n[7]["superseded"] is False


# ---------------------------------------------------------------- 2. scope and kind (dump)

def test_dump_scope_kind_window():
    with tmpdir() as root:
        w = build_world(root)
        out = root / "run"
        code, _ = dump_world(w, out)
        assert code == 0
        chats = {c["session"]: c for c in read_jsonl(out / "chats.jsonl")}
        # First-cwd rule, case/slash match, worktree match; outside, prefix trap and old file excluded.
        assert set(chats) == {MAIN, SUBCARD, SUBFIN, UNLOGGED, WORKTREE}
        assert chats[MAIN]["kind"] == "main"
        assert chats[SUBCARD]["kind"] == "sub-with-card"       # also a decisions-log stem
        assert chats[SUBFIN]["kind"] == "sub-without-card"
        assert chats[UNLOGGED]["kind"] == "other"         # owns no decisions log and is no logged sub
        assert chats[WORKTREE]["kind"] == "other"
        assert all(c["scope"] == str(w["scope"]) for c in chats.values())
        # Subagent usage summed into the parent, message.id deduped (last record wins).
        assert chats[MAIN]["input"] == 108 and chats[MAIN]["output"] == 64
        assert chats[MAIN]["cache_write"] == 1000 and chats[MAIN]["cache_read"] == 10000
        assert chats[MAIN]["input_equiv"] == 2678

        clusters = read_jsonl(out / "clusters.jsonl")
        refs = {e["ref"] for c in clusters for e in c["entries"]}
        dec = str(w["decisions"] / f"{MAIN}.decisions.md")
        weekly = str(w["digests"] / f"{MAIN}.md")
        fallback = str(w["digests"] / "99999999-0000-0000-0000-000000000001.md")
        assert f"{weekly}#0" in refs and f"{weekly}#1" in refs        # Session: line scope
        assert f"{fallback}#0" in refs                                # Repo: fallback
        assert f"{dec}#D9" not in refs                                # entry out of window
        assert not any("88888888" in r for r in refs)                 # digest out of window
        assert f"{dec}#D8" not in refs                                # Sub: transcript missing
        assert all(c["scope"] == str(w["scope"]) for c in clusters)

        complaints = read_jsonl(out / "complaints.jsonl")
        assert not any(c["text"].startswith("the old menu") for c in complaints)   # Joe turn out of window

        summary = (out / "summary.md").read_text(encoding="utf-8")
        assert "Window: 2026-10-13 to 2026-11-12 (30 days)" in summary
        assert "in-window chats outside the scope (or unmatched): 3" in summary
        assert "`Sub:` uuids with no transcript: 1" in summary
        assert "1 decisions log(s) whose main chat transcript is gone" in summary and GONE in summary

        for name in ("chats", "clusters", "complaints", "git", "phase0", "sources"):
            raw = (out / f"{name}.jsonl").read_bytes()
            assert raw, f"{name}.jsonl is empty"
            assert all(b < 128 for b in raw), f"{name}.jsonl is not ASCII"
            assert b"\r" not in raw, f"{name}.jsonl has CR"

        # The window start follows --now: a later now drops D1 (2026-10-20).
        out2 = root / "run2"
        dump_world(w, out2, "--now", "2026-11-25T12:00:00+00:00")
        refs2 = {e["ref"] for c in read_jsonl(out2 / "clusters.jsonl") for e in c["entries"]}
        assert f"{dec}#D1" not in refs2 and f"{dec}#D7" in refs2
        assert "Window: 2026-10-26 to 2026-11-25 (30 days)" in (out2 / "summary.md").read_text(encoding="utf-8")


def test_chat_kind():
    card, finish, stems = {SUBCARD}, {SUBFIN, SUBCARD}, {MAIN, SUBCARD}
    assert grill_dump.chat_kind(SUBCARD, card, finish, stems) == "sub-with-card"
    assert grill_dump.chat_kind(SUBFIN, card, finish, stems) == "sub-without-card"
    assert grill_dump.chat_kind(MAIN, card, finish, stems) == "main"
    assert grill_dump.chat_kind(UNLOGGED, card, finish, stems) == "other"


# ---------------------------------------------------------------- 3. sum_usage

def test_sum_usage():
    parent = [
        asst("m1", "2026-10-20T10:00:00Z", 10, 100, 1000, 5),
        asst("m1", "2026-10-20T10:00:30Z", 10, 100, 1000, 7),
        asst("m2", "2026-10-20T10:01:00Z", 1, 0, 0, 1),
        json.dumps({"type": "system", "timestamp": "2026-10-20T10:12:40Z"}),   # 700 s gap: idle
        json.dumps({"type": "system", "timestamp": "2026-10-20T10:14:20Z"}),
        "not json at all",
    ]
    sub = [[asst("m3", "2026-10-20T10:00:10Z", 2, 0, 0, 2)]]
    r = grill_dump.sum_usage(parent, sub)
    assert (r["input"], r["cache_write"], r["cache_read"], r["output"]) == (13, 100, 1000, 10)
    assert r["input_equiv"] == 13 + 125 + 100 + 50
    assert r["wall_s"] == 160
    assert r["first_ts"].startswith("2026-10-20T10:00:00") and r["last_ts"].startswith("2026-10-20T10:14:20")


# ---------------------------------------------------------------- 4. clustering

def entry(ref, date, q, a="", scope="S", superseded=False, source="card"):
    return {"source": source, "ref": ref, "date": date, "question": q, "answer": a,
            "superseded": superseded, "scope": scope}


def test_cluster_on_dump():
    with tmpdir() as root:
        w = build_world(root)
        out = root / "run"
        dump_world(w, out)
        dec = str(w["decisions"] / f"{MAIN}.decisions.md")
        clusters = {c["id"]: c for c in read_jsonl(out / "clusters.jsonl")}
        assert len(clusters) == 7
        rel = clusters[f"{dec}#D2"]
        assert [e["ref"] for e in rel["entries"]] == [f"{dec}#D2", f"{dec}#D3"]   # one sub's thread, finish D5 excluded
        assert rel["size"] == 2 and rel["revisits"] == 1 and rel["reversed"] is False
        assert rel["thread"] == "alpha-sub"
        assert f"{dec}#D4" in clusters and f"{dec}#D1" in clusters               # dissimilar stays apart
        backup = clusters[f"{dec}#D6"]
        assert backup["revisits"] == 1 and backup["reversed"] is True and backup["examined"] is False
        assert rel["rank"] == 1 and backup["rank"] == 2                           # equal rounds: older first
        assert sum(c["examined"] for c in clusters.values()) == 6
        assert sorted(c["rank"] for c in clusters.values()) == list(range(1, 8))

        summary = (out / "summary.md").read_text(encoding="utf-8")
        reversed_part = summary.split("### Reversed, not examined")[1].split("## ")[0]
        assert "revisits 1: Should the backup job retry uploads overnight?" in reversed_part

        out2 = root / "run2"
        dump_world(w, out2, "--include-refs", f"{MAIN}#D6,{MAIN}#D9")
        c2 = {c["id"]: c for c in read_jsonl(out2 / "clusters.jsonl")}
        assert c2[f"{dec}#D6"]["examined"] is True and c2[f"{dec}#D6"]["reversed"] is True
        summary2 = (out2 / "summary.md").read_text(encoding="utf-8")
        assert f"--include-refs {dec}#D9 matched no in-window, in-scope card entry" in summary2   # D9 is out of window
        assert f"--include-refs {dec}#D6 matched" not in summary2


def test_cluster_jaccard_rules():
    es = [
        entry("r#1", "2026-10-01", "aaa bbb"),
        entry("r#2", "2026-10-02", "aaa bbb ccc ddd"),             # Jaccard exactly 0.5: merges
        entry("r#3", "2026-10-03", "zzz yyy the and should"),      # stop words dropped
        entry("r#4", "2026-10-04", "zzz yyy ab cd"),               # short tokens dropped: equal sets
        entry("r#5", "2026-10-05", "qqq www eee rrr ttt"),
    ]
    cs = {c["id"]: c for c in grill_dump.cluster(es)}
    assert [e["ref"] for e in cs["r#1"]["entries"]] == ["r#1", "r#2"]
    assert [e["ref"] for e in cs["r#3"]["entries"]] == ["r#3", "r#4"]
    assert "r#5" in cs and len(cs) == 3


def test_cluster_first_not_best():
    es = [
        entry("a#1", "2026-10-01", "aaa bbb xxx"),
        entry("b#1", "2026-10-02", "aaa bbb ccc zzz"),     # 2/5 vs a#1: separate cluster
        entry("e#1", "2026-10-03", "aaa bbb ccc"),         # 0.5 vs a#1 (first), 0.75 vs b#1 (best)
    ]
    cs = {c["id"]: c for c in grill_dump.cluster(es)}
    assert [e["ref"] for e in cs["a#1"]["entries"]] == ["a#1", "e#1"]
    assert [e["ref"] for e in cs["b#1"]["entries"]] == ["b#1"]


def test_cluster_cap_and_rank():
    es = []
    for i in range(45):
        es.append(entry(f"x#{i:02d}", f"2026-10-{1 + i % 28:02d}", f"tq{i:02d}a tq{i:02d}b tq{i:02d}c"))
    # One reversed cluster with the most revisits: ranked first, never examined unless included.
    es.append(entry("rev#1", "2026-10-01", "rva rvb rvc", superseded=True))
    es.append(entry("rev#2", "2026-10-20", "rva rvb rvc"))
    cs = grill_dump.cluster(es)
    assert len(cs) == 46
    by_rank = sorted(cs, key=lambda c: c["rank"])
    assert by_rank[0]["id"] == "rev#1" and by_rank[0]["examined"] is False
    examined = [c for c in by_rank if c["examined"]]
    assert len(examined) == 40
    assert examined == [c for c in by_rank if not c["reversed"]][:40]

    cs2 = {c["id"]: c for c in grill_dump.cluster(es, include_refs=("rev#2",))}
    assert cs2["rev#1"]["examined"] is True
    assert sum(c["examined"] for c in cs2.values()) == 40
    lowest = max(cs2.values(), key=lambda c: c["rank"])
    assert lowest["examined"] is False


def test_cluster_cap_is_shared_per_scope():
    def world(n1, n2):
        es = []
        for scope, n in (("S1", n1), ("S2", n2)):
            for i in range(n):
                es.append(entry(f"{scope}#{i:02d}", "2026-10-05", f"{scope}q{i:02d}a {scope}q{i:02d}b", scope=scope))
        return grill_dump.cluster(es)

    def examined(cs, scope):
        return sum(c["examined"] for c in cs if c["scope"] == scope)

    cs = world(30, 30)
    assert len(cs) == 60 and sorted(c["rank"] for c in cs) == list(range(1, 61))
    assert (examined(cs, "S1"), examined(cs, "S2")) == (20, 20)      # neither scope takes every slot
    cs = world(30, 5)
    assert (examined(cs, "S1"), examined(cs, "S2")) == (30, 5)
    cs = world(50, 5)
    assert (examined(cs, "S1"), examined(cs, "S2")) == (35, 5)       # an unused share goes to the other


# ---------------------------------------------------------------- 5. complaints

def test_complaint_hits():
    with tmpdir() as root:
        w = build_world(root)
        start = datetime(2026, 10, 13, tzinfo=timezone.utc)
        end = datetime.fromisoformat(NOW)
        main_path = w["proj"] / f"{MAIN}.jsonl"
        hits = grill_dump.complaint_hits(str(main_path), "S", start, end, True)
        assert all(len(h["categories"]) == 1 for h in hits)
        got = sorted((h["categories"][0], h["line"]) for h in hits)
        assert got == [(1, 3), (1, 17), (2, 7), (3, 8), (4, 9), (5, 10), (6, 11), (7, 12)]
        assert all(h["session"] == MAIN and h["scope"] == "S" and h["file"] == str(main_path) for h in hits)
        # Not a decisions-log stem: the first qualifying turn (a possible sub brief) is dropped.
        brief = grill_dump.complaint_hits(str(w["proj"] / f"{UNLOGGED}.jsonl"), "S", start, end, False)
        assert brief == []
        wt = grill_dump.complaint_hits(str(w["proj"] / f"{WORKTREE}.jsonl"), "S", start, end, False)
        assert [(h["categories"], h["line"]) for h in wt] == [([5], 2)]
        # The first turn is consumed as the possible brief even when it falls outside the window.
        late = root / "late.jsonl"
        write_lines(late, [joe("old brief, this is wrong", "2026-09-01T09:00:00Z"),
                           joe("this is useless", "2026-10-20T09:00:00Z"),
                           joe("i do not read that", "2026-10-20T09:01:00Z")])
        got = grill_dump.complaint_hits(str(late), "S", start, end, False)
        assert [(h["categories"], h["line"]) for h in got] == [([5], 2), ([7], 3)]

        out = root / "run"
        dump_world(w, out)
        sessions = {c["session"] for c in read_jsonl(out / "complaints.jsonl")}
        assert sessions == {MAIN, WORKTREE}     # logged subs and the unlogged brief give nothing


# ---------------------------------------------------------------- 6. git outcome

def test_git_outcome():
    with tmpdir() as root:
        repo = root / "gitrepo"
        repo.mkdir()
        git(repo, "init", "-q")
        put(repo, "src/app/widget.py")
        put(repo, "src/app/lonely.py")
        put(repo, "src/app/old.py")
        put(repo, "README.md")
        c1 = commit(repo, "FEAT: add widget", "2026-10-01T12:00:00+00:00")
        put(repo, "src/app/widget.py", "fix 1\n")
        c2 = commit(repo, "FIX: widget crash", "2026-10-21T12:00:00+00:00")
        put(repo, "src/app/widget.py", "fix 2\n")
        c3 = commit(repo, "FIX: widget again", "2026-10-23T12:00:00+00:00")
        put(repo, "src/app/widget.py", "fix 1\n")
        commit(repo, 'Revert "FIX: widget again"', "2026-10-24T12:00:00+00:00")
        put(repo, "docs/notes/temp.md")
        commit(repo, "DATA: tweak copy", "2026-10-25T12:00:00+00:00")
        os.remove(repo / "docs" / "notes" / "temp.md")
        commit(repo, "tidy up things", "2026-10-26T12:00:00+00:00")
        git(repo, "mv", "src/app/old.py", "src/app/new.py")
        commit(repo, "CHORE: rename old", "2026-10-27T12:00:00+00:00")

        rows = {r["group"]: r for r in grill_dump.git_outcome(str(repo), "2026-09-25T00:00:00")}
        app = rows["src/app"]
        assert app["repo"] == str(repo)
        assert (app["total"], app["feat"], app["fix"], app["revert"], app["ignored"], app["unclassified"]) == (5, 1, 2, 1, 1, 0)
        assert app["later_fix_links"] == [f"{c1}->{c2}"]
        assert f"{c1}->{c3}" not in app["later_fix_links"]
        assert app["never_touched"] == ["src/app/lonely.py"]
        assert app["added_then_deleted"] == ["src/app/old.py"]
        docs = rows["docs/notes"]
        assert (docs["total"], docs["ignored"], docs["unclassified"]) == (2, 1, 1)
        assert docs["added_then_deleted"] == ["docs/notes/temp.md"]
        assert rows["README.md"]["feat"] == 1 and rows["README.md"]["never_touched"] == ["README.md"]


def test_git_top_15_groups():
    with tmpdir() as root:
        repo = root / "many"
        repo.mkdir()
        git(repo, "init", "-q")
        for i in range(1, 18):
            put(repo, f"g{i:02d}/sub/a.txt")
        commit(repo, "FEAT: all groups", "2026-10-01T00:00:00+00:00")
        for i in range(1, 17):
            put(repo, f"g{i:02d}/sub/a.txt", f"v{i}\n")
            commit(repo, f"FIX: g{i:02d}", f"2026-10-02T{i:02d}:00:00+00:00")
        rows = grill_dump.git_outcome(str(repo), "2026-09-25T00:00:00")
        assert [r["group"] for r in rows] == [f"g{i:02d}/sub" for i in range(1, 16)]
        assert all(r["total"] == 2 for r in rows)
        out = root / "run"
        run_cli(["dump", "--scope", str(repo), "--now", NOW, "--days", "60", "--out", str(out),
                 "--projects-dir", str(root / "none"), "--decisions-dir", str(root / "none"),
                 "--digests-dir", str(root / "none"), "--archive-dir", str(root / "none")])
        assert len(read_jsonl(out / "git.jsonl")) == 15
        git_part = (out / "summary.md").read_text(encoding="utf-8").split("## L4")[1].split("## ")[0]
        assert git_part.count("git.jsonl:") == 15 and "2 more not shown (path groups)" in git_part


# ---------------------------------------------------------------- 7. phase 0

def test_phase0():
    with tmpdir() as root:
        archive = root / "archive"
        demo = root / "demo-repo"
        tool2 = root / "tool2"
        dotclaude = root / ".claude"
        copy_fixture("archive-demo-new.md", archive / "demo-repo" / "2026-10-15.md", root)
        copy_fixture("archive-demo-old.md", archive / "demo-repo" / "2026-09-15.md", root)
        copy_fixture("archive-tool2-new.md", archive / "tool2" / "2026-10-01.md", root)
        copy_fixture("archive-tool2-old.md", archive / "tool2" / "2026-08-01.md", root)
        copy_fixture("archive-tool2-new.md", archive / "claude-tooling" / "2026-10-01.md", root)
        put(demo, ".claude/todos/pc-0001-sidebar-cost.md")
        put(dotclaude, ".claude/todos/done/pc-0002-backup.md")
        tool2.mkdir()

        rows = grill_dump.phase0(str(archive), [str(demo), str(tool2)])
        got = {(r["scope"], r["slug"]): r for r in rows}
        d = str(demo)
        # Every archive is read, not just the newest: slugs only an older run raised stay known.
        assert set(got) == {(d, s) for s in ("a-picked-open", "b-picked-closed", "c-picked-missing",
                                             "d-unknown-repo", "e-declined-once", "f-declined-twice",
                                             "g-not-shown", "z-old-only", "y-declined-twice-earlier")} | {
            (str(tool2), "t-new"), (str(tool2), "t-old")}
        y = got[(d, "y-declined-twice-earlier")]
        assert (y["declined"], y["never_raise"], y["last_archive"]) == (2, True, "2026-09-15")
        assert got[(d, "e-declined-once")]["last_archive"] == "2026-10-15"     # the newer row wins
        assert got[(d, "a-picked-open")]["state"] == "open"
        assert got[(d, "a-picked-open")]["surface"] == "sidebar"
        assert got[(d, "a-picked-open")]["todo"] == f"{demo}:pc-0001"
        assert got[(d, "b-picked-closed")]["state"] == "closed"
        assert got[(d, "c-picked-missing")]["state"] == "missing"
        assert got[(d, "d-unknown-repo")]["state"] == "missing"
        assert grill_dump._todo_state(f"{demo}:pc") == "missing"            # an id prefix is not a match
        e, f, g = got[(d, "e-declined-once")], got[(d, "f-declined-twice")], got[(d, "g-not-shown")]
        warned = []
        grill_dump.phase0(str(archive), [str(demo)], warned)
        assert warned == []
        assert (e["state"], e["declined"], e["never_raise"]) == ("not-picked", 1, False)
        assert (f["declined"], f["never_raise"]) == (2, True)
        assert (g["declined"], g["never_raise"]) == (1, False)

        tooling = grill_dump.phase0(str(archive), [str(dotclaude)])
        assert [r["slug"] for r in tooling] == ["t-new"]


def test_parse_archive_table_tolerant():
    text = ("intro\n\n|  slug | surface  | tag | lane | verdict | joe | todo | declined |\n"
            "|---|---|---|---|---|---|---|---|\n"
            "| pipe-slug | sidebar \\| footer | PRODUCT | L2 | survives | declined |  | 1 |\n"
            "| short | row |\n")
    skipped = []
    rows = grill_dump.parse_archive_table(text, skipped)
    assert [(r["slug"], r["surface"], r["declined"]) for r in rows] == [("pipe-slug", "sidebar | footer", "1")]
    assert skipped == ["| short | row |"]
    with tmpdir() as root:
        put(root / "archive" / "demo", "2026-10-01.md", "| no | table |\n")
        warnings = []
        assert grill_dump.phase0(str(root / "archive"), [str(root / "demo"), str(root / "x" / "demo")], warnings) == []
        assert any("no archive table rows" in w for w in warnings)
        assert any("share the archive slug 'demo'" in w for w in warnings)
        put(root / "archive" / "odd", "2026-10-01.md",
            "| slug | surface | tag | lane | verdict | joe | todo | declined |\n|---|---|---|---|---|---|---|---|\n"
            "| odd-row | menu | PRODUCT | L2 | survives | declined |  | two |\n")
        warnings = []
        rows = grill_dump.phase0(str(root / "archive"), [str(root / "odd")], warnings)
        assert [(r["slug"], r["declined"]) for r in rows] == [("odd-row", 0)]
        assert any("non-numeric declined" in w for w in warnings)


# ---------------------------------------------------------------- 8. summary.md caps

def test_summary_caps():
    with tmpdir() as root:
        scope = root / "big-repo"
        scope.mkdir()
        projects, decisions = root / "projects", root / "decisions"
        uuids = [f"22222222-0000-0000-0000-{i:012d}" for i in range(25)]
        for i, u in enumerate(uuids):
            # uuids[0] is the decisions-log stem, so its first turn is Joe's and is a complaint too.
            first = "this is wrong from the start" if i == 0 else "hello there"
            write_lines(projects / "C--big" / f"{u}.jsonl", [
                joe(first, "2026-10-20T09:00:00Z", cwd=str(scope)),
                joe("this is wrong", f"2026-10-20T09:{i + 1:02d}:00Z", cwd=str(scope)),
                asst(f"m{i}", "2026-10-20T09:30:00Z", 10 + i, 0, 0, 1),
            ], IN_WINDOW_MTIME)
        lines = ["# Decisions log", ""]
        for i in range(47):
            lines += [f"## D{i + 1} - card - 2026-10-20 - main chat",
                      f"Question: tq{i:02d}a tq{i:02d}b?", f"Answer: tq{i:02d}c", ""]
        decisions.mkdir()
        (decisions / f"{uuids[0]}.decisions.md").write_text("\n".join(lines), encoding="utf-8")
        out = root / "run"
        code, _ = run_cli(["dump", "--scope", str(scope), "--now", NOW, "--out", str(out),
                           "--projects-dir", str(projects), "--decisions-dir", str(decisions),
                           "--digests-dir", str(root / "nodigests"), "--archive-dir", str(root / "noarchive")])
        assert code == 0
        summary = (out / "summary.md").read_text(encoding="utf-8")
        assert len(read_jsonl(out / "chats.jsonl")) == 25
        assert len(read_jsonl(out / "complaints.jsonl")) == 26        # the stem's first turn counts too
        assert f"| {scope} | main | 1 |" in summary                    # only the log owner is a main chat
        assert f"| {scope} | other | 24 |" in summary                  # totals cover the cut chats
        chat_section = summary.split("## L1")[1].split("## ")[0]
        assert chat_section.count("chats.jsonl:") == 20 and "5 more not shown" in chat_section
        cluster_section = summary.split("## L2")[1].split("## ")[0]
        assert cluster_section.count("clusters.jsonl:") == 40
        assert "7 more not shown (not examined)" in cluster_section
        complaint_section = summary.split("## L5")[1].split("## ")[0]
        assert complaint_section.count("complaints.jsonl:") == 20 and "6 more not shown" in complaint_section
        assert f"git log failed for {scope}" in summary                  # not a repo: said, not silent


# ---------------------------------------------------------------- 9. check-receipts

def test_check_receipts():
    with tmpdir() as root:
        plain = root / "plain.txt"
        plain.write_text("first line of evidence\nsecond line of evidence\n", encoding="utf-8")
        esc = root / "esc.jsonl"
        write_lines(esc, [json.dumps({"path": "C:\\Users\\demo\\x"})])
        crlf = root / "crlf.txt"
        crlf.write_bytes(b"alpha line here\r\nsecond crlf line here\r\n")

        def rc(f, line, quote):
            return {"file": str(f), "line": line, "quote": quote}

        rows = [
            {"slug": "good", "receipt": rc(plain, 2, "second line of")},
            {"slug": "escaped", "receipt": rc(esc, 1, "C:\\\\Users\\\\demo")},
            {"slug": "crlf", "receipt": rc(crlf, 2, "second crlf line")},
            {"slug": "fab", "receipt": rc(plain, 50, "second line of")},
            {"slug": "offline", "receipt": rc(plain, 1, "second line of")},
            {"slug": "short", "receipt": rc(plain, 1, "first l")},
            {"slug": "badalt", "receipt": rc(plain, 1, "first line of"), "alt_receipt": rc(plain, 9, "nothing here")},
            {"slug": "none", "receipt": {"none_searched": "searched the whole repo"}},
            {"slug": "missing"},
        ]
        rows_path = root / "rows.jsonl"
        write_lines(rows_path, [json.dumps(r) for r in rows])
        code, out = run_cli(["check-receipts", str(rows_path)])
        lines = out.splitlines()
        assert code == 1
        for slug in ("good", "escaped", "crlf"):
            assert f"OK {slug}" in lines, slug
        for slug in ("fab", "offline", "short", "badalt", "none", "missing"):
            assert any(line.startswith(f"BAD {slug} ") for line in lines), slug

        ok_path = root / "ok.jsonl"
        write_lines(ok_path, [json.dumps(rows[0]), json.dumps(rows[2])])
        code, out = run_cli(["check-receipts", str(ok_path)])
        assert code == 0 and out.splitlines() == ["OK good", "OK crlf"]


# ---------------------------------------------------------------- 10. gate

def _word(i, j):
    return "".join(chr(97 + k % 26) for k in (i, j, i + j + 3, 7))


def reason(i):
    """A KEEP reason of its own per row: it names the alternative's sidebar, the rest is distinct."""
    return "a collapsible sidebar loses " + " ".join(_word(i, j) for j in range(6))


class GateWorld:
    def __init__(self, root):
        self.root = root
        self.run = root / "run"
        self.scope = root / "scope"
        self.projects = root / "projects"
        self.dec = root / "decisions" / "x.decisions.md"
        self.run.mkdir()
        self.scope.mkdir()
        self.dec.parent.mkdir()
        self.dec.write_text("# log\n\n## D1 - card - 2026-10-20 - main chat\nQuestion: keep the sidebar wide?\n"
                            "Answer: yes keep it wide\n", encoding="utf-8")
        self.evidence = self.run / "l3_0.jsonl"
        write_lines(self.evidence, [json.dumps({"measurement": "median wait of a question sub", "value": 42})])
        self.transcript = self.projects / "C--x" / "abc.jsonl"
        write_lines(self.transcript, [json.dumps({"type": "user", "message": {"content": "keep the sidebar narrow"}})])
        self.unrelated = root / "unrelated" / "x.txt"
        self.unrelated.parent.mkdir()
        self.unrelated.write_text("an unrelated line of text\n", encoding="utf-8")
        self.write_clusters(3)

    def write_clusters(self, n, examined=True):
        self.ids = [f"{self.dec}#D{i + 1}" for i in range(n)]
        recs = [{"id": cid, "scope": str(self.scope), "rank": i + 1, "examined": examined,
                 "entries": [{"ref": cid}], "later_entries": [{"file": str(self.dec), "line": 4}]}
                for i, cid in enumerate(self.ids)]
        recs.append({"id": f"{self.dec}#D99", "scope": str(self.scope), "rank": n + 1, "examined": False,
                     "entries": [{"ref": f"{self.dec}#D99"}]})
        write_lines(self.run / "clusters.jsonl", [json.dumps(r) for r in recs])

    def ev(self):
        return {"file": str(self.evidence), "line": 1, "quote": "median wait of a question sub"}

    def later_ev(self):
        """The later entry every cluster written by write_clusters carries."""
        return {"file": str(self.dec), "line": 4, "quote": "keep the sidebar wide"}

    def row(self, i, verdict="KEEP", **kw):
        r = {"slug": f"slug-{i}", "cluster": self.ids[i], "scope": str(self.scope), "surface": "sidebar",
             "decision": f"keep the sidebar wide number {i}", "alternative": f"make the sidebar collapsible {i}",
             "receipt": self.ev(), "verdict": verdict, "basis": "outcome", "why_fails": reason(i)}
        if verdict != "KEEP":
            r.pop("why_fails")
        r.update(kw)
        return r

    def valid(self):
        return [
            self.row(0, alt_receipt={"file": str(self.dec), "line": 4, "quote": "keep the sidebar wide"}),
            self.row(1, receipt={"none_searched": "searched git log and todos for revisits"}, basis="reasoning"),
            self.row(2, verdict="CHANGE-CANDIDATE"),
        ]

    def gate(self, rows, *extra):
        p = self.run / "l2_rows.jsonl"
        write_lines(p, [json.dumps(r) for r in rows])
        return run_cli(["gate", str(p), "--clusters", str(self.run / "clusters.jsonl"),
                        "--scope", str(self.scope), "--projects-dir", str(self.projects), *extra])


def rules_hit(out):
    return {int(line.split()[2]) for line in out.splitlines() if line.startswith("FAIL rule ")}


def test_gate_green_and_passing_variants():
    with tmpdir() as root:
        g = GateWorld(root)
        code, out = g.gate(g.valid())
        assert code == 0 and "KEEP=2 CHANGE=1 SUPERSEDED=0" in out.splitlines(), out
        # CHANGE receipt in its cluster's decisions log, and in a transcript.
        for rec in ({"file": str(g.dec), "line": 4, "quote": "Question: keep the sidebar"},
                    {"file": str(g.transcript), "line": 1, "quote": "keep the sidebar narrow"}):
            rows = g.valid()
            rows[2]["receipt"] = rec
            code, out = g.gate(rows)
            assert code == 0 and "KEEP=2 CHANGE=1 SUPERSEDED=0" in out.splitlines(), out
        rows = g.valid()
        rows[1]["alt_receipt"] = None                                       # optional, sent as null
        code, out = g.gate(rows)
        assert code == 0 and "KEEP=2 CHANGE=1 SUPERSEDED=0" in out.splitlines(), out


def red(g, rows, rule, *extra):
    code, out = g.gate(rows, *extra)
    assert code == 1, out
    assert rules_hit(out) == {rule}, out


def test_gate_rule1_row_set():
    with tmpdir() as root:
        g = GateWorld(root)
        rows = g.valid()
        red(g, [rows[0], rows[2]], 1)                                      # missing examined cluster
        dup = g.row(0, why_fails="the sidebar row repeats, " + reason(7))
        red(g, rows + [dup], 1)                                            # duplicate cluster


def test_gate_rule2_required():
    with tmpdir() as root:
        g = GateWorld(root)
        rows = g.valid()
        del rows[0]["receipt"]
        red(g, rows, 2)
        rows = g.valid()
        rows[0]["alternative"] = "Keep the sidebar wide, number 0!"
        red(g, rows, 2)                                                    # alternative == decision
        rows = g.valid()
        rows[0]["decision"] = ""
        red(g, rows, 2)
        rows = g.valid()
        rows[0]["decision"] = None
        rows[0]["alternative"] = None
        red(g, rows, 2)                                                    # null is not text
        rows = g.valid()
        rows[0]["slug"] = None
        red(g, rows, 2)


def test_gate_rule3_verdict():
    with tmpdir() as root:
        g = GateWorld(root)
        rows = g.valid()
        rows[0]["verdict"] = "MAYBE"
        rows[0].pop("why_fails")
        red(g, rows, 3)


def test_gate_rule4_shape():
    with tmpdir() as root:
        g = GateWorld(root)
        rows = g.valid()
        rows[0]["receipt"] = dict(g.ev(), quote="")
        red(g, rows, 4)
        rows = g.valid()
        rows[2]["receipt"] = {"none_searched": "searched git log and todos"}
        red(g, rows, 4)                                                    # none_searched on a CHANGE row
        rows = g.valid()
        rows[0]["receipt"] = dict(g.ev(), file="run/l3_0.jsonl")
        red(g, rows, 4)                                                    # relative file


def test_gate_rule5_content():
    with tmpdir() as root:
        g = GateWorld(root)
        rows = g.valid()
        rows[2]["receipt"] = {"file": str(g.unrelated), "line": 1, "quote": "an unrelated line"}
        red(g, rows, 5)
        rows = g.valid()
        rows[2]["cluster"] = ["not", "a", "string"]
        rows[2]["receipt"] = {"file": str(g.dec), "line": 4, "quote": "Question: keep the sidebar"}
        code, out = g.gate(rows)
        assert code == 1 and rules_hit(out) == {1, 2, 5}, out              # flagged, never a crash
        rows = g.valid()
        rows[2]["receipt"] = {"file": str(g.run / "clusters.jsonl"), "line": 1, "quote": '"examined": true'}
        red(g, rows, 5)
        rows = g.valid()
        rows[2]["receipt"] = {"file": str(g.scope / ".." / "unrelated" / "x.txt"), "line": 1,
                              "quote": "an unrelated line"}
        red(g, rows, 5)                                                    # `..` cannot escape a scope
        rows = g.valid()
        rows[0]["receipt"] = dict(g.ev(), line=7)
        red(g, rows, 5)                                                    # fabricated file:line


def test_gate_rule6_keep_reason():
    with tmpdir() as root:
        g = GateWorld(root)
        rows = g.valid()
        rows[0]["why_fails"] = "no"
        red(g, rows, 6)
        rows = g.valid()
        rows[1]["why_fails"] = rows[0]["why_fails"]
        red(g, rows, 6)
        # The 2026-11-12 template: unique only by its own cluster id and date.
        template = ": decided 2026-11-1{}, no outcome in the window says the collapsible sidebar call failed"
        rows = g.valid()
        rows[0]["why_fails"] = rows[0]["cluster"] + template.format(1)
        rows[1]["why_fails"] = rows[1]["cluster"] + template.format(2)
        red(g, rows, 6)
        rows = g.valid()
        rows[1]["why_fails"] = rows[0]["why_fails"] + " and also that"          # a near copy
        red(g, rows, 6)
        rows = g.valid()
        rows[0]["why_fails"] = "it would cost too much to build right now"   # never names the alternative
        red(g, rows, 6)
        # A short slug is never cut out of other words ("ui" inside "guidance").
        rows = g.valid()
        rows[0]["slug"], rows[1]["slug"] = "ui", "uj"
        rows[0]["why_fails"] = "the collapsible sidebar guidance built for wide screens loses"
        rows[1]["why_fails"] = "a collapsible sidebar hides the cost column readers want daily"
        code, out = g.gate(rows)
        assert code == 0, out
        assert grill_dump._reason_core("ui guidance word2 at 12:30", {"slug": "ui"}) == "ui guidance word at"
        # "switching" names the alternative "switch to server sessions" through its stem.
        rows = g.valid()
        rows[0]["alternative"] = "switch to server sessions"
        rows[0]["why_fails"] = "switching loses the offline mode Joe relies on"
        code, out = g.gate(rows)
        assert code == 0, out
        assert grill_dump._shares_word("interface costs", "internal tooling") is False   # a prefix only
        assert grill_dump._shares_word("understand it", "underlying data") is False
        assert grill_dump._shares_word("a switchboard", "switch servers") is False       # not an inflection
        assert grill_dump._shares_word("the porter", "port number") is False
        assert grill_dump._shares_word("the station", "state machine") is False
        for a, b in (("switching", "switch"), ("retries", "retry"), ("sharing", "share")):
            assert grill_dump._shares_word(a, b) is True, (a, b)


def test_gate_basis():
    with tmpdir() as root:
        g = GateWorld(root)
        rows = g.valid()
        del rows[0]["basis"]
        red(g, rows, 2)
        rows = g.valid()
        rows[0]["basis"] = "vibes"
        red(g, rows, 3)
        rows = g.valid()
        rows[1]["basis"] = "outcome"                                         # outcome with none_searched
        red(g, rows, 4)
        rows = g.valid()
        rows[2]["basis"] = "reasoning"                                       # a fresh call may still change
        code, out = g.gate(rows)
        assert code == 0, out


def test_gate_rule7_rubber_stamp():
    with tmpdir() as root:
        g = GateWorld(root)
        g.write_clusters(20)
        rows = [g.row(i, receipt={"none_searched": f"searched everything for case {i}"}, basis="reasoning")
                for i in range(19)]
        rows.append(g.row(19, verdict="CHANGE-CANDIDATE"))
        assert math.ceil(0.1 * 20) == 2
        red(g, rows, 7)
        code, out = g.gate(rows, "--allow-all-keep", "every decision held up under the outcome data")
        assert code == 0 and any(line.startswith("KEEP=19 CHANGE=1 SUPERSEDED=0") for line in out.splitlines()), out
        assert "every decision held up under the outcome data" in out


def test_gate_no_decisions():
    with tmpdir() as root:
        g = GateWorld(root)
        g.write_clusters(0)
        code, out = g.gate([])
        assert code == 0 and "KEEP=0 CHANGE=0 (no decisions in window)" in out.splitlines(), out
        code, out = run_cli(["gate", str(g.run / "absent.jsonl"), "--clusters", str(g.run / "clusters.jsonl"),
                             "--scope", str(g.scope)])
        assert code == 0 and "KEEP=0 CHANGE=0 (no decisions in window)" in out.splitlines(), out
        code, out = run_cli(["gate", str(g.run / "absent.jsonl"), "--clusters", str(g.run / "clusterz.jsonl"),
                             "--scope", str(g.scope)])
        assert code == 1 and rules_hit(out) == {1}, out                    # a typo is not "no decisions"


# ---------------------------------------------------------------- 11. cost

def test_cost():
    with tmpdir() as root:
        projects = root / "projects"
        sid = "33333333-0000-0000-0000-000000000001"
        proj = projects / "C--cost"
        write_lines(proj / f"{sid}.jsonl", [
            asst("k1", "2026-10-20T10:00:00Z", 1000, 400, 10000, 100),
            asst("k1", "2026-10-20T10:01:00Z", 1000, 400, 10000, 200),
            asst("k2", "2026-10-20T10:03:00Z", 500, 0, 0, 0),
            json.dumps({"type": "system", "timestamp": "2026-10-20T11:00:00Z"}),
            json.dumps({"type": "system", "timestamp": "2026-10-20T11:01:30Z"}),
        ])
        write_lines(proj / sid / "subagents" / "agent-a.jsonl", [asst("s1", "2026-10-20T10:02:00Z", 300, 0, 0, 10)])
        write_lines(proj / sid / "subagents" / "agent-b.jsonl", [asst("s2", "2026-10-20T10:02:00Z", 200, 0, 0, 0)])
        before = sorted(p for p in root.rglob("*"))
        code, out = run_cli(["cost", "--session", sid, "--projects-dir", str(projects)])
        # input 2000, cw 400, cr 10000, out 210: 2000 + 500 + 1000 + 1050 = 4550; wall 60+120+90 s = 4.5
        # min, which rounds half up to 5 (round() would give 4).
        assert code == 0 and out.strip() == "Cost: main 4550 input-equiv tokens, 2 agents, 5 min", out
        assert sorted(p for p in root.rglob("*")) == before
        code, out = run_cli(["cost", "--session", "44444444-0000-0000-0000-000000000000",
                             "--projects-dir", str(projects)])
        assert code == 1 and out.strip()


# ---------------------------------------------------------------- 12. round 1 fixes (2026-11-13 judge)

def test_cards_rank_before_digests():
    # The 2026-11-12 failure: 45 newer digest lines whose path sorts first took all 40 slots.
    es = [entry(f"C:\\u\\.claude\\memory-archive\\digests\\d{i:02d}.md#0", "2026-11-11",
                f"dg{i:02d}a dg{i:02d}b dg{i:02d}c", source="digest") for i in range(45)]
    es += [entry(f"C:\\u\\AppData\\log.decisions.md#D{n}", "2026-10-20", f"cd{n}a cd{n}b cd{n}c")
           for n in (2, 10, 9)]
    cs = grill_dump.cluster(es, today=datetime(2026, 11, 12).date())
    cards = [c for c in cs if c["source"] == "card"]
    assert len(cards) == 3 and all(c["examined"] for c in cards)
    assert [c["rank"] for c in sorted(cs, key=lambda c: c["rank"])[:3]] == [1, 2, 3]
    assert [c["id"].rpartition("#")[2] for c in sorted(cards, key=lambda c: c["rank"])] == ["D2", "D9", "D10"]
    assert sum(c["examined"] for c in cs) == 40
    # A Joe: digest line that groups with a later card answer keeps the cluster a card cluster.
    mixed = grill_dump.cluster([entry("d#0", "2026-10-01", "mx1 mx2 mx3", source="digest"),
                                entry("c#D1", "2026-10-02", "mx1 mx2 mx3")])
    assert len(mixed) == 1 and mixed[0]["source"] == "card"


def test_cluster_sub_threads_and_noise():
    es = [
        dict(entry("L#D1", "2026-10-01", "Which resting height for the card?", "180px"), sub="S1", label="answers-design"),
        dict(entry("L#D2", "2026-10-01", "Which entrance animation?", "Fade"), sub="S1", label="answers-design"),
        dict(entry("L#D3", "2026-10-02", "Where should Read more sit?", "Bottom row"), sub="S1", label="answers-design"),
        dict(entry("L#D4", "2026-10-03", "Body.\nMay Claude edit that one file?", "Allow it"), sub="S1",
             label="answers-design", noise="permission"),
        entry("L#D5", "2026-10-04", "Ship the phone app first?", "No"),
        entry("L#D6", "2026-10-05", "Which colour for the tray icon?", "Green"),
    ]
    cs = {c["id"]: c for c in grill_dump.cluster(es, today=datetime(2026, 11, 12).date())}
    thread = cs["L#D1"]
    # Dissimilar words, one sub: one thread whose later rounds are its revisits.
    assert [e["ref"] for e in thread["entries"]] == ["L#D1", "L#D2", "L#D3"]
    assert thread["revisits"] == 2 and thread["thread"] == "answers-design" and thread["rank"] == 1
    assert "L#D5" in cs and "L#D6" in cs                        # main-chat cards still group by words
    noise = cs["L#D4"]
    assert noise["noise"] == "permission" and noise["rank"] == len(cs)    # logistics rank last
    assert noise["examined"] is True                             # a free slot still reaches it
    tight = {c["id"]: c for c in grill_dump.cluster(es, cap=3, today=datetime(2026, 11, 12).date())}
    assert tight["L#D4"]["examined"] is False and tight["L#D1"]["examined"] is True
    assert grill_dump.card_noise("Body text.\nMay Claude edit that one file?") == "permission"
    assert grill_dump.card_noise("Which of these lifts should Claude apply? Nothing ticked means ignore.") == "lift"
    assert grill_dump.card_noise("May Claude edit files?\n\nShould the main chat answer inline?") is None
    assert grill_dump.card_noise("May Claude auto-commit by default?") is None    # a policy call, kept
    assert grill_dump.card_noise("May Claude add a retry policy for failed pushes?") is None
    assert grill_dump.card_noise("May this sub add the wrapper to those two files?") == "permission"
    assert grill_dump.card_noise("May Claude edit them?") == "permission"
    assert grill_dump.card_noise("May Claude push that dry-run branch?") == "permission"
    assert grill_dump.card_noise("May Claude edit tests/chat-dashboard-*.test.mjs too?") == "permission"
    for product in ("May Claude remove the legacy login flow?", "May Claude run nightly by default?",
                    "May Claude use a branch-per-feature policy by default?",
                    "May Claude add a branch protection rule?", "May Claude use and/or semantics in search?",
                    "May Claude remove the legacy file upload feature?",
                    "May Claude change the default path for new users?"):
        assert grill_dump.card_noise(product) is None, product


def test_cluster_age_and_basis():
    today = datetime(2026, 11, 12).date()
    es = [entry("a#1", "2026-11-11", "fresh aaa bbb"), entry("b#1", "2026-11-01", "old ccc ddd"),
          dict(entry("c#1", "2026-11-10", "thread eee"), sub="S", label="t"),
          dict(entry("c#2", "2026-11-11", "thread fff"), sub="S", label="t")]
    cs = {c["id"]: c for c in grill_dump.cluster(es, today=today)}
    assert (cs["a#1"]["age_days"], cs["a#1"]["basis_hint"]) == (1, "reasoning")   # kept, labelled
    assert cs["a#1"]["examined"] is True
    # Age alone is no outcome, and a sub's next question on another subject is not one either.
    assert (cs["b#1"]["age_days"], cs["b#1"]["basis_hint"]) == (11, "reasoning")
    assert cs["c#1"]["basis_hint"] == "reasoning" and cs["c#1"]["revisits"] == 1


def test_dump_joe_digest_lines_and_noise_counts():
    with tmpdir() as root:
        w = build_world(root)
        (w["digests"] / "77777777-0000-0000-0000-000000000001.md").write_text(
            "# Digest: Claude notes\n- Date: 2026-10-28 09:00 -> 10:00\n- Repo: demo-repo\n"
            f"- Session: {MAIN}\n## Decided\n- Claude's call: split the parser into two files\n"
            "- Joe: keep the parser in one place\n- joe: lowercase marks count too\n", encoding="utf-8")
        log = w["decisions"] / f"{MAIN}.decisions.md"
        log.write_text(log.read_text(encoding="utf-8") + "\n## D10 - card - 2026-10-29 - main chat\n"
                       "Question: The file is outside the list.\n  May Claude edit that one file?\nAnswer: Allow it\n",
                       encoding="utf-8")
        out = root / "run"
        dump_world(w, out)
        clusters = read_jsonl(out / "clusters.jsonl")
        answers = [e["answer"] for c in clusters for e in c["entries"]]
        assert "Joe: keep the parser in one place" in answers
        assert "joe: lowercase marks count too" in answers
        assert not any("split the parser" in a for a in answers)
        d10 = [c for c in clusters if c["id"].endswith("#D10")][0]
        assert d10["noise"] == "permission" and d10["rank"] == max(c["rank"] for c in clusters)
        summary = (out / "summary.md").read_text(encoding="utf-8")
        assert "left out as Claude's calls: 1." in summary
        # With no slot free, the logistics card is listed by name, not just counted.
        out2 = root / "run2"
        saved = grill_dump.EXAMINE_CAP
        grill_dump.EXAMINE_CAP = 2
        try:
            dump_world(w, out2)
        finally:
            grill_dump.EXAMINE_CAP = saved
        summary2 = (out2 / "summary.md").read_text(encoding="utf-8")
        assert "not examined: 1." in summary2 and "permission: The file is outside the list." in summary2
        assert "| other |" in summary


def test_complaints_one_hit_per_message_and_claude_text():
    with tmpdir() as root:
        start = datetime(2026, 10, 13, tzinfo=timezone.utc)
        end = datetime.fromisoformat(NOW)
        sched = "Fallback check on the build chain: run subchat list, and if it is still broken, nudge it"
        brief = "We are continuing the design. Done so far: the old menu was wrong and got replaced by tabs"
        older = root / "older.jsonl"
        write_lines(older, [json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "mcp__cc_conductor__respawn", "input": {"brief": brief}}]}})])
        path = root / "main.jsonl"
        write_lines(path, [
            joe(brief, "2026-10-20T09:00:00Z"),                                           # 1: respawn brief
            json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "mcp__cc_conductor__schedule", "input": {"prompt": sched}}]}}),
            joe("this is wrong and you keep doing it", "2026-10-20T09:01:00Z"),           # 3: cats 1 and 4
            joe(sched, "2026-10-20T09:02:00Z"),                                           # 4: scheduled prompt
            joe("i see you scheduled this msg\n\n" + sched, "2026-10-20T09:03:00Z"),       # 5: quoted, no own complaint
            joe("why did you do this?\n\n" + sched, "2026-10-20T09:04:00Z"),              # 6: own words hit
            joe("\u200b[daemon-meta]\u200b[schedule] this is broken again", "2026-10-20T09:05:00Z"),
        ])
        index = grill_dump.claude_written_texts([older, path])
        hits = grill_dump.complaint_hits(str(path), "S", start, end, True, index)
        assert [(h["line"], h["categories"]) for h in hits] == [(3, [1, 4]), (6, [3])]
        assert hits[1]["text"] == "why did you do this?"
        # A paste that lost its formatting is still Claude's; a sentence Claude wrote only AFTER
        # Joe's turn (quoting him) stays Joe's.
        later = root / "later.jsonl"
        write_lines(later, [
            joe("why did you do this? the `subchat` list is still broken again", "2026-10-20T09:00:00Z"),
            json.dumps({"type": "assistant", "timestamp": "2026-10-20T09:10:00Z", "message": {"content": [
                {"type": "tool_use", "name": "mcp__cc_conductor__send_message",
                 "input": {"text": "Joe said: the subchat list is still broken again"}}]}}),
            joe("i pasted it: **the subchat list is still broken again**", "2026-10-20T09:20:00Z"),
            joe("​<auq-answer id=\"x\"/>User answered: this is wrong", "2026-10-20T09:30:00Z"),
        ])
        late_hits = grill_dump.complaint_hits(str(later), "S", start, end, True,
                                              grill_dump.claude_written_texts([later]))
        assert [(h["line"], h["categories"]) for h in late_hits] == [(1, [1, 3])], late_hits
        # Without the index the Claude-written turns are read as Joe's, which was the bug.
        raw = grill_dump.complaint_hits(str(path), "S", start, end, True)
        assert {h["line"] for h in raw} >= {1, 4, 5}


def test_git_skips_dot_claude_and_counts_past_ten():
    with tmpdir() as root:
        repo = root / "r"
        repo.mkdir()
        git(repo, "init", "-q")
        for i in range(12):
            put(repo, f"src/app/f{i:02d}.py")
        put(repo, ".claude/todos/pc-0001-x.md")
        put(repo, "apps/web/.claude/todos/pc-0002-y.md")
        commit(repo, "FEAT: add twelve files", "2026-10-01T12:00:00+00:00")
        put(repo, ".claude/todos/pc-0001-x.md", "y\n")
        put(repo, "apps/web/.claude/todos/pc-0002-y.md", "y\n")
        commit(repo, "FIX: todo churn", "2026-10-02T12:00:00+00:00")
        rows = {r["group"]: r for r in grill_dump.git_outcome(str(repo), "2026-09-25T00:00:00")}
        assert not any(".claude" in g for g in rows), rows.keys()
        app = rows["src/app"]
        assert app["never_touched_count"] == 12 and len(app["never_touched"]) == 10
        out = root / "run"
        run_cli(["dump", "--scope", str(repo), "--now", NOW, "--days", "60", "--out", str(out),
                 "--projects-dir", str(root / "none"), "--decisions-dir", str(root / "none"),
                 "--digests-dir", str(root / "none"), "--archive-dir", str(root / "none")])
        git_part = (out / "summary.md").read_text(encoding="utf-8").split("## L4")[1].split("## ")[0]
        assert "| src/app | 1 | 1 | 0 | 0 | 0 | 0 | 12 |" in git_part


def test_decisions_format_rot_warns():
    with tmpdir() as root:
        w = build_world(root)
        (w["decisions"] / "rot.decisions.md").write_text(
            "# Decisions log\n\n## D1 | card | 2026-10-30 | main chat\nQuestion: q?\nAnswer: a\n\n"
            "## D2 - poll - 2026-10-30 - main chat\nQuestion: q?\n", encoding="utf-8")
        out = root / "run"
        dump_world(w, out)
        summary = (out / "summary.md").read_text(encoding="utf-8")
        assert "rot.decisions.md: 1 entry header(s) not in the" in summary
        assert "rot.decisions.md: unknown entry kind(s) poll" in summary
        # Logs changed in the window but nothing parses: said, never a quiet month.
        quiet = root / "quiet"
        quiet.mkdir()
        (quiet / f"{MAIN}.decisions.md").write_text("# Decisions log\n\n## D1 | card | 2026-10-30\n",
                                                    encoding="utf-8")
        out2 = root / "run2"
        dump_world(w, out2, "--decisions-dir", str(quiet))
        assert "no entry in the window parsed" in (out2 / "summary.md").read_text(encoding="utf-8")
        # A finish-only log changed in the window is not format rot.
        (quiet / f"{MAIN}.decisions.md").write_text(
            "# Decisions log\n\n## D1 - finish - 2026-11-01 - a-sub\nDecided: shipped it\n", encoding="utf-8")
        out3 = root / "run3"
        dump_world(w, out3, "--decisions-dir", str(quiet))
        assert "no entry in the window parsed" not in (out3 / "summary.md").read_text(encoding="utf-8")


def test_sources_for_scouts():
    with tmpdir() as root:
        scope = root / "app"
        put(scope, "docs/context/04-next-steps.md",
            "## Decision (Joe)\n- ship slice 1 (Joe, 2026-10-25)\n- host it (Dane)\n- Claude's call: sqlite\n"
            "- a field (Optional)\n")
        put(scope, ".claude/todos/PLAN.md", "# Plan\n")
        put(scope, "logs/app.log", "boot\n")
        put(scope, "node_modules/pkg/x.log", "noise\n")
        ext = root / "appdata"
        put(ext, "daemon.log", "restart: wdio kill\n")
        rows = grill_dump.find_sources(str(scope))
        extra = grill_dump.extra_log_rows(str(scope), [str(ext), str(scope / "logs")], rows)
        # A --logs folder inside the scope adds nothing twice; one outside adds its logs.
        assert [Path(r["path"]).name for r in extra] == ["daemon.log"]
        by_path = {Path(r["path"]).name: r for r in rows + extra}
        assert by_path["04-next-steps.md"]["kind"] == "decision-doc"
        assert by_path["04-next-steps.md"]["marks"] == {"Joe": 2, "Dane": 1, "Claude's call": 1}
        assert by_path["PLAN.md"]["kind"] == "plan"
        assert by_path["app.log"]["kind"] == "log" and by_path["daemon.log"]["kind"] == "log"
        assert "x.log" not in by_path
        assert rows[-1] == {"scope": str(scope), "kind": "code", "path": str(scope)}
        # Repo build logs past the cap never crowd out a folder Joe named with --logs.
        for i in range(35):
            put(scope, f"var/run/{i:02d}.log")
        rows = grill_dump.find_sources(str(scope))
        assert sum(r["kind"] == "log" for r in rows) == 30
        extra = grill_dump.extra_log_rows(str(scope), [str(ext)], rows)
        assert [Path(r["path"]).name for r in extra] == ["daemon.log"]
        # A scope folder that does not exist still gets the --logs rows from cmd_dump.
        out = root / "run"
        run_cli(["dump", "--scope", f"{root / 'gone'},{scope}", "--now", NOW, "--out", str(out),
                 "--logs", str(ext), "--projects-dir", str(root / "none"), "--decisions-dir", str(root / "none"),
                 "--digests-dir", str(root / "none"), "--archive-dir", str(root / "none")])
        assert sum(Path(r["path"]).name == "daemon.log" for r in read_jsonl(out / "sources.jsonl")) == 1
        assert "log files found" not in (out / "summary.md").read_text(encoding="utf-8")
        for i in range(31):
            put(ext, f"svc{i:02d}.log")
        out2 = root / "run2"
        run_cli(["dump", "--scope", str(scope), "--now", NOW, "--out", str(out2), "--logs", str(ext),
                 "--projects-dir", str(root / "none"), "--decisions-dir", str(root / "none"),
                 "--digests-dir", str(root / "none"), "--archive-dir", str(root / "none")])
        assert "--logs: 32 log files found, only the newest 30 are listed" in (out2 / "summary.md").read_text(
            encoding="utf-8")


def test_check_receipts_scout_files_and_basis():
    with tmpdir() as root:
        ev = root / "ev.txt"
        ev.write_text("daemon restarted: wdio kill\n", encoding="utf-8")
        good = {"measurement": "daemon restarts by cause", "value": 3, "unit": "restarts",
                "receipt": {"file": str(ev), "line": 1, "quote": "daemon restarted"}}
        write_lines(root / "l3_1.jsonl", [json.dumps(good)])
        write_lines(root / "l3_2.jsonl", [json.dumps(dict(good, receipt={"file": str(ev), "line": 1,
                                                                          "quote": "never said this"}))])
        code, out = run_cli(["check-receipts", str(root / "l3_*.jsonl")])
        assert code == 1, out
        assert out.splitlines() == [f"# {root / 'l3_1.jsonl'}", "OK daemon-restarts-by-cause",
                                    f"# {root / 'l3_2.jsonl'}",
                                    "BAD daemon-restarts-by-cause receipt: quote not on line 1"]
        cand = {"slug": "s", "lane": "L2", "receipt": good["receipt"]}
        write_lines(root / "c.jsonl", [json.dumps(cand), json.dumps(dict(cand, slug="t", basis="reasoning"))])
        code, out = run_cli(["check-receipts", str(root / "c.jsonl")])
        assert code == 1 and out.splitlines()[0].startswith("BAD s basis") and out.splitlines()[1] == "OK t"


# ---------------------------------------------------------------- 13. round 1 judge fixes (code side)

TODAY = datetime(2026, 11, 12).date()


def bare_dump(root, scope, *extra, projects=None):
    out = root / "run"
    code, _ = run_cli(["dump", "--scope", str(scope), "--now", NOW, "--out", str(out),
                       "--projects-dir", str(projects or root / "none"), "--decisions-dir", str(root / "none"),
                       "--digests-dir", str(root / "none"), "--archive-dir", str(root / "none"), *extra])
    assert code == 0
    return out


def log_card(ref, date_, q, a, label="x", scope=None):
    return {"kind": "card", "date": date_, "ref": ref, "question": q, "answer": a, "label": label,
            "decided": "", "ruled_out": "", "scope": scope}


def test_later_entries_from_other_logs_and_docs():
    with tmpdir() as root:
        scope = root / "app"
        put(scope, "docs/context/notes.md",
            "# Notes\n\n## 2026-11-07 re-scope\n- the undo toast button is out of scope for now\n"
            "- unrelated line about something else entirely here\n")
        es = [dict(entry("L1#D1", "2026-10-20", "Should the chat get an undo toast button?",
                         "Yes add the undo toast button", scope=str(scope)), sub="S1", label="undo")]
        cs = grill_dump.cluster(es, today=TODAY)
        sc = str(scope)
        pool = grill_dump.decision_pool([
            log_card("L2#D5", "2026-10-20", "Remove the undo toast button?", "Yes remove the undo toast button",
                     scope=sc),
            log_card("L2#D6", "2026-10-21", "Which colour for the tray icon?", "Green", scope=sc),
            log_card("L2#D1", "2026-10-01", "Should the undo toast button exist?", "Yes", scope=sc),  # earlier: not later
            {"kind": "finish", "date": "2026-10-22", "ref": "L3#D2", "question": "", "answer": "",
             "label": "undo-sub", "decided": "Dropped the undo toast button after the redesign", "ruled_out": "",
             "scope": sc},
        ])
        pool += grill_dump.dated_doc_lines(str(scope), TODAY)
        grill_dump.attach_later_entries(cs, pool)
        later = {x["ref"]: x for x in cs[0]["later_entries"]}
        assert set(later) == {"L2#D5", "L3#D2", f"{scope / 'docs' / 'context' / 'notes.md'}:4"}, later
        assert later["L2#D5"]["source"] == "decisions-log" and later["L2#D5"]["date"] == "2026-10-20"
        doc = later[f"{scope / 'docs' / 'context' / 'notes.md'}:4"]
        assert doc["source"] == "decision-doc" and doc["date"] == "2026-11-07"   # date from its heading
        # Only examined clusters carry them; the rest stay empty.
        cs2 = grill_dump.cluster(es, cap=0, today=TODAY)
        grill_dump.attach_later_entries(cs2, pool)
        assert cs2[0]["later_entries"] == []
        # The dump writes the key on every cluster.
        w = build_world(root / "w")
        out = root / "run"
        dump_world(w, out)
        got = read_jsonl(out / "clusters.jsonl")
        assert got and all(c["later_entries"] == [] for c in got if not c["examined"])
        assert {c["basis_why"] for c in got} <= {None, "reask", "closed", "complaint", "commit"}
        assert any(c["basis_why"] for c in got)


def test_goal_source_is_newest_dated_doc():
    with tmpdir() as root:
        scope = root / "app"
        put(scope, ".claude/todos/PLAN.md", "# Plan\nupdated 2026-10-01\n")
        put(scope, "docs/context/04-next-steps.md", "## Re-scope\n- week changed (Joe, 2026-11-07)\nreview 2027-03-01\n")
        rows = grill_dump.find_sources(str(scope), TODAY)
        by = {Path(r["path"]).name: r for r in rows if r["kind"] != "code"}
        assert by["04-next-steps.md"]["last_dated"] == "2026-11-07"      # a future review date is not an update
        g = grill_dump.goal_source(str(scope), rows)
        assert Path(g["path"]).name == "04-next-steps.md" and g["date"] == "2026-11-07"
        assert g["date_basis"] == "dated-line"
        assert Path(g["plan_path"]).name == "PLAN.md" and g["plan_date"] == "2026-10-01"
        assert grill_dump.goal_source(str(root / "nodocs"), rows) is None
        out = bare_dump(root, scope)
        goal = read_jsonl(out / "goal.jsonl")
        assert [(Path(x["path"]).name, x["date"], x["plan_date"]) for x in goal] == [
            ("04-next-steps.md", "2026-11-07", "2026-10-01")]


def test_operational_asks_are_logistics():
    for q, kind in (("Should Claude release now or wait until Monday?", "release-timing"),
                    ("Which lane should run first?", "scheduling"),
                    ("Start the next lane now?", "scheduling"),
                    ("Which chat do you mean?", "clarification"),
                    ("Do you mean the main chat or the sub?", "clarification")):
        assert grill_dump.card_noise(q) == kind, q
    for product in ("Should the dashboard show release notes?", "Should the lane view be collapsible?",
                    "Should the sidebar group chats by project?"):
        assert grill_dump.card_noise(product) is None, product
    es = [dict(entry("L#D1", "2026-10-01", "Release now or wait?", "Wait"), noise="release-timing"),
          entry("L#D2", "2026-10-02", "Ship the phone app first?", "No")]
    cs = {c["id"]: c for c in grill_dump.cluster(es, cap=1, today=TODAY)}
    assert cs["L#D2"]["examined"] is True and cs["L#D1"]["examined"] is False
    assert cs["L#D1"]["rank"] == 2                                  # last, but still listed


def test_digest_line_matching_a_card_answer_is_dropped():
    card = dict(entry("L#D1", "2026-10-29", "Where should the parser live?", "Keep the parser in one place"),
                chats={MAIN})
    other = dict(entry("L#D2", "2026-10-29", "Which tray icon colour?", "Green"), chats={MAIN})
    same = dict(entry("d#0", "2026-10-29", "Digest", "Joe: keep the parser in one place", source="digest"), session=MAIN)
    elsewhere = dict(same, ref="d#1", session=SUBFIN)                       # another chat: kept
    different = dict(same, ref="d#2", answer="Joe: pick the blue theme")
    kept, dropped = grill_dump.drop_digest_duplicates([same, elsewhere, different], [card, other])
    assert [d["ref"] for d in dropped] == ["d#0"] and [d["ref"] for d in kept] == ["d#1", "d#2"]
    with tmpdir() as root:
        w = build_world(root)
        (w["digests"] / "77777777-0000-0000-0000-000000000001.md").write_text(
            "# Digest: notes\n- Date: 2026-10-29 09:00 -> 10:00\n- Repo: demo-repo\n"
            f"- Session: {MAIN}\n## Decided\n- Joe: keep the parser in one place\n- Joe: use tabs in the editor\n",
            encoding="utf-8")
        log = w["decisions"] / f"{MAIN}.decisions.md"
        log.write_text(log.read_text(encoding="utf-8") + "\n## D10 - card - 2026-10-29 - main chat\n"
                       "Question: Where should the parser live?\nAnswer: Keep the parser in one place\n",
                       encoding="utf-8")
        out = root / "run"
        dump_world(w, out)
        answers = [e["answer"] for c in read_jsonl(out / "clusters.jsonl") for e in c["entries"]]
        assert "Joe: keep the parser in one place" not in answers
        assert "Joe: use tabs in the editor" in answers
        assert "dropped because the same chat's card answer" in (out / "summary.md").read_text(encoding="utf-8")


def test_open_todos_listed():
    with tmpdir() as root:
        scope = root / "app"
        put(scope, ".claude/todos/pc-0001-sidebar-cost.md", "---\nid: pc-0001\n---\n# Show cost in the sidebar\nbody\n")
        put(scope, ".claude/todos/pc-0002-no-heading.md", "just text\n")
        put(scope, ".claude/todos/done/pc-0003-old.md", "# Old thing\n")
        put(scope, ".claude/todos/PLAN.md", "# Plan\n")
        rows = grill_dump.open_todos(str(scope))
        assert [(r["id"], r["title"]) for r in rows] == [("pc-0001", "Show cost in the sidebar"),
                                                         ("pc-0002", "no heading")]
        assert grill_dump.open_todos(str(root / "absent")) == []
        out = bare_dump(root, scope)
        assert [r["id"] for r in read_jsonl(out / "todos.jsonl")] == ["pc-0001", "pc-0002"]


def test_outcome_basis_needs_evidence():
    es = [dict(entry("L#D1", "2026-10-01", "Where should the undo toast sit?", "Bottom of the chat"),
               sub="S", label="undo"),
          dict(entry("L#D2", "2026-10-02", "Which entrance animation?", "Fade"), sub="S", label="undo")]
    c = grill_dump.cluster(es, today=TODAY)[0]
    assert c["basis_hint"] == "reasoning" and c["basis_why"] is None       # the sub's next question
    es[1] = dict(entry("L#D2", "2026-10-02", "Should the undo toast sit at the top instead?", "Keep bottom"),
                 sub="S", label="undo")
    c = grill_dump.cluster(es, today=TODAY)[0]
    assert (c["basis_hint"], c["basis_why"]) == ("outcome", "reask")       # same subject asked again
    # A commit or a complaint after the call about it links it; before it, or about something else, not.
    c = grill_dump.cluster(es[:1], today=TODAY)[0]
    commits = {"S": [{"sha": "a" * 40, "date": datetime(2026, 10, 5, tzinfo=timezone.utc),
                      "subject": "FIX: undo toast moved to the top"},
                     {"sha": "b" * 40, "date": datetime(2026, 9, 5, tzinfo=timezone.utc),
                      "subject": "FIX: undo toast moved to the top"},
                     {"sha": "c" * 40, "date": datetime(2026, 10, 6, tzinfo=timezone.utc),
                      "subject": "STYLE: tray icon colour"}]}
    grill_dump.link_outcomes([c], [], commits)
    assert c["basis_hint"] == "outcome" and c["basis_why"] == "commit"
    assert [x["ref"] for x in c["outcome_links"]] == ["aaaaaaa"]
    c2 = grill_dump.cluster(es[:1], today=TODAY)[0]
    hit = {"scope": "S", "ts": "2026-10-04T10:00:00Z", "text": "the undo toast is wrong",
           "file": "t.jsonl", "line": 3}
    grill_dump.link_outcomes([c2], [hit], {})
    assert c2["basis_why"] == "complaint"
    c3 = grill_dump.cluster(es[:1], today=TODAY)[0]
    grill_dump.link_outcomes([c3], [dict(hit, scope="other")], {})
    assert c3["basis_hint"] == "reasoning"


def test_complaints_typed_in_card_answers_are_scanned():
    entries = [dict(entry("L#D4", "2026-10-29", "How should it look?", "this is wrong, you keep doing it", scope="S"),
                    owner="sub-uuid", answer_line=7),
               dict(entry("L#D5", "2026-10-29", "Revert it?", "Revert it", scope="S"), owner="sub-uuid", answer_line=9),
               dict(entry("L#D6", "2026-10-29", "Fine?", "Yes", scope="S"), owner="sub-uuid", answer_line=11),
               dict(entry("d#0", "2026-10-29", "t", "Joe: this is wrong", scope="S", source="digest"))]
    # `Revert it` is an option label Claude wrote on the card, so it is not Joe's complaint.
    claude = {"revert it": datetime(2026, 1, 1, tzinfo=timezone.utc)}
    hits = grill_dump.card_answer_complaints(entries, claude)
    assert [(h["ref"], h["categories"], h["line"], h["source"]) for h in hits] == [("L#D4", [1, 4], 7, "card-answer")]
    assert hits[0]["file"] == "L" and hits[0]["session"] == "sub-uuid"
    parsed = grill_dump.parse_decisions("# log\n\n## D1 - card - 2026-10-29 - x\nQuestion: q?\nAnswer: no\n", "p")
    assert parsed[0]["answer_line"] == 5
    with tmpdir() as root:
        w = build_world(root)
        log = w["decisions"] / f"{MAIN}.decisions.md"
        text = log.read_text(encoding="utf-8")
        log.write_text(text + "\n## D10 - card - 2026-10-29 - main chat\nQuestion: Fix the layout?\n"
                       "Answer: this is wrong, you keep doing it\n", encoding="utf-8")
        out = root / "run"
        dump_world(w, out)
        got = [h for h in read_jsonl(out / "complaints.jsonl") if h.get("source") == "card-answer"]
        assert len(got) == 1 and got[0]["file"] == str(log) and got[0]["categories"] == [1, 4]
        assert got[0]["line"] == len(text.replace("\r\n", "\n").split("\n")) + 3


def test_sources_cover_design_docs_and_app_log_folders():
    with tmpdir() as root:
        scope = root / "rodge"
        put(scope, "docs/chat-dashboard-design.md", "# Design\n- (Joe, 2026-11-01) cards first\n")
        put(scope, "docs/notes.md", "not a design doc\n")
        rows = grill_dump.find_sources(str(scope), TODAY)
        by = {Path(r["path"]).name: r for r in rows}
        assert by["chat-dashboard-design.md"]["kind"] == "design-doc" and "notes.md" not in by
        local, roam = root / "local", root / "roam"
        put(local, "ai.rodge.desktop/logs/app.log", "boot\n")
        put(local, "other.app/logs/x.log", "boot\n")
        put(roam, "claude-conductor/daemon.log", "boot\n")
        found = grill_dump.app_log_folders(str(scope), [str(local), str(roam)])
        assert found == [str(local / "ai.rodge.desktop")]
        assert grill_dump.app_log_folders(str(root / ".claude"), [str(local)]) == []     # hidden scope: skipped
        assert grill_dump.app_log_folders(str(root / "app"), [str(local)]) == []         # name too short
        saved = {k: os.environ.get(k) for k in ("LOCALAPPDATA", "APPDATA")}
        os.environ["LOCALAPPDATA"], os.environ["APPDATA"] = str(local), str(roam)
        try:
            out = bare_dump(root, scope)
            out2 = root / "run2"
            run_cli(["dump", "--scope", str(scope), "--now", NOW, "--out", str(out2), "--logs", str(roam / "claude-conductor"),
                     "--projects-dir", str(root / "none"), "--decisions-dir", str(root / "none"),
                     "--digests-dir", str(root / "none"), "--archive-dir", str(root / "none")])
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        logs = [Path(r["path"]).name for r in read_jsonl(out / "sources.jsonl") if r["kind"] == "log"]
        assert logs == ["app.log"]
        assert [r["via"] for r in read_jsonl(out / "sources.jsonl") if r["kind"] == "log"] == ["app-name"]
        logs2 = [Path(r["path"]).name for r in read_jsonl(out2 / "sources.jsonl") if r["kind"] == "log"]
        assert logs2 == ["daemon.log"]                                     # --logs still wins, no auto search


def test_marks_count_known_people_only():
    base = "- a (Joe, 2026-10-25)\n- b (France)\n- c (Anthropic)\n- d (Vertex)\n- e (Opus)\n- f (Dane)\n"
    text = base + "- g (Hana)\n"
    assert grill_dump._doc_marks(text, {"Joe", "Dane"}) == {"Joe": 1, "Dane": 1}
    assert grill_dump._doc_marks(base) == {"Joe": 1, "Dane": 1}               # default allow list
    with tmpdir() as root:
        put(root, "Hana Kovac.md")
        put(root, "NOTES.md")
        people = grill_dump.known_people(str(root))
        assert "Hana" in people and "NOTES" not in people and "France" not in people
        assert grill_dump._doc_marks(text, people) == {"Dane": 1, "Hana": 1, "Joe": 1}


def test_later_fix_count_counts_features_once():
    with tmpdir() as root:
        repo = root / "r"
        repo.mkdir()
        git(repo, "init", "-q")
        put(repo, "src/app/a.py")
        c1 = commit(repo, "FEAT: add a", "2026-10-01T12:00:00+00:00")
        put(repo, "src/app/a.py", "1\n")
        c2 = commit(repo, "FIX: a one", "2026-10-02T12:00:00+00:00")
        put(repo, "src/app/a.py", "2\n")
        c3 = commit(repo, "FIX: a two", "2026-10-03T12:00:00+00:00")
        app = {r["group"]: r for r in grill_dump.git_outcome(str(repo), "2026-09-25T00:00:00")}["src/app"]
        assert sorted(app["later_fix_links"]) == sorted([f"{c1}->{c2}", f"{c1}->{c3}"])
        assert app["later_fix_count"] == 1                                    # one feature, two fixes


def test_other_chats_split_by_how_they_started():
    assert grill_dump.start_kind("Run `/commit`'s Push pipeline from step 2. Read snippets") == "gate"
    assert grill_dump.start_kind("[daemon-meta][schedule] check the build") == "scheduled"
    assert grill_dump.start_kind("Job: do the thing") == "brief"
    assert grill_dump.start_kind("<command-name>/finish-todos</command-name>") == "command"
    assert grill_dump.start_kind("hello there") == "plain" and grill_dump.start_kind(None) == "plain"
    with tmpdir() as root:
        scope = root / "app"
        scope.mkdir()
        proj = root / "projects" / "C--app"
        firsts = {"gate": "Run /commit's Push pipeline from step 2 for app",
                  "sched": "​[daemon-meta]​[schedule] wake up", "plain": "fix the sidebar please"}
        for i, (name, text) in enumerate(firsts.items()):
            write_lines(proj / f"55555555-0000-0000-0000-00000000000{i}.jsonl", [
                joe(text, "2026-10-20T09:00:00Z", cwd=str(scope)),
                asst(f"m{i}", "2026-10-20T09:01:00Z", 1, 0, 0, 1)], IN_WINDOW_MTIME)
        out = bare_dump(root, scope, projects=root / "projects")
        starts = sorted(c["start"] for c in read_jsonl(out / "chats.jsonl"))
        assert starts == ["gate", "plain", "scheduled"]
        summary = (out / "summary.md").read_text(encoding="utf-8")
        assert f"| {scope} | gate | 1 |" in summary and f"| {scope} | scheduled | 1 |" in summary

# ---------------------------------------------------------------- 14. round 2 reviewer fixes

def test_implementing_commit_is_not_an_outcome():
    es = [dict(entry("L#D1", "2026-10-01", "Where should the undo toast sit?", "Bottom of the chat"),
               sub="S", label="undo")]

    def commits(*items):
        return {"S": [{"sha": ch * 40, "date": datetime(2026, 10, day, tzinfo=timezone.utc), "subject": subj}
                      for ch, day, subj in items]}

    c = grill_dump.cluster(es, today=TODAY)[0]
    grill_dump.link_outcomes([c], [], commits(("a", 1, "FEAT: undo toast sits at the bottom of the chat")))
    assert (c["basis_hint"], c["basis_why"], c["outcome_links"]) == ("reasoning", None, [])   # it built the call
    c = grill_dump.cluster(es, today=TODAY)[0]
    grill_dump.link_outcomes([c], [], commits(("a", 1, "FEAT: undo toast sits at the bottom of the chat"),
                                              ("b", 4, "FIX: undo toast moved off the bottom of the chat")))
    assert (c["basis_hint"], c["basis_why"]) == ("outcome", "commit")
    assert [x["ref"] for x in c["outcome_links"]] == ["bbbbbbb"]
    c = grill_dump.cluster(es, today=TODAY)[0]
    grill_dump.link_outcomes([c], [], commits(("c", 5, "REVERT: undo toast at the bottom of the chat")))
    assert c["basis_why"] == "commit"


def test_log_later_entries_carry_file_and_line():
    with tmpdir() as root:
        log = root / "L2.decisions.md"
        text = ("# log\n\n## D1 - card - 2026-10-20 - a\nQuestion: Should the undo toast button exist?\n"
                "Answer: yes\n\n## D2 - card - 2026-10-25 - b\nQuestion: Remove the undo toast button?\n"
                "Answer: remove the undo toast button\n")
        log.write_text(text, encoding="utf-8")
        parsed = grill_dump.parse_decisions(text, str(log))
        assert [e["line"] for e in parsed] == [3, 7]
        scope = root / "app"
        put(scope, "docs/context/notes.md", "# Notes\n\n## 2026-11-07 re-scope\n- the undo toast button is out\n")
        for e in parsed:
            e["scope"] = str(scope)
        es = [dict(entry("L1#D1", "2026-10-20", "Should the chat get an undo toast button?", "Yes add it",
                         scope=str(scope)), sub="S1", label="undo")]
        cs = grill_dump.cluster(es, today=TODAY)
        pool = grill_dump.decision_pool(parsed) + grill_dump.dated_doc_lines(str(scope), TODAY)
        grill_dump.attach_later_entries(cs, pool)
        later = {x["ref"]: x for x in cs[0]["later_entries"]}
        d2 = later[f"{log}#D2"]
        assert d2["file"] == str(log) and isinstance(d2["line"], int)
        # The line holds the entry's own words, so a receipt can quote them (the header has none).
        assert "Remove the undo toast button" in text.split("\n")[d2["line"] - 1]
        doc = next(x for x in cs[0]["later_entries"] if x["source"] == "decision-doc")
        assert doc["file"].endswith("notes.md") and doc["line"] == 4


def test_later_entries_stay_inside_the_clusters_scope():
    es = [dict(entry("L1#D1", "2026-10-20", "Should the chat get an undo toast button?", "Yes add the undo toast button",
                     scope="A"), sub="S1", label="undo")]
    pool = grill_dump.decision_pool([
        log_card("L2#D5", "2026-10-22", "Remove the undo toast button?", "Yes remove the undo toast button", scope="B"),
        log_card("L2#D6", "2026-10-22", "Drop the undo toast button?", "Yes drop the undo toast button", scope=None),
        log_card("L2#D7", "2026-10-22", "Rename the undo toast button?", "Yes rename the undo toast button", scope="A"),
    ])
    cs = grill_dump.cluster(es, today=TODAY)
    grill_dump.attach_later_entries(cs, pool)
    assert [x["ref"] for x in cs[0]["later_entries"]] == ["L2#D7"]


def test_the_calls_own_job_is_not_a_later_entry():
    with tmpdir() as root:
        scope = root / "app"
        put(scope, "docs/context/notes.md",
            "# Notes\n\n## 2026-10-20 decisions\n- the undo toast button goes in, decided today\n\n"
            "## 2026-11-07 re-scope\n- the undo toast button is out of scope for now\n")
        es = [dict(entry("L1.decisions.md#D1", "2026-10-20", "Should the chat get an undo toast button?",
                         "Yes add the undo toast button", scope=str(scope)), sub="S1", label="undo")]
        cs = grill_dump.cluster(es, today=TODAY)
        sc = str(scope)
        finish = {"kind": "finish", "date": "2026-10-22", "label": "undo-sub", "question": "", "answer": "",
                  "decided": "Added the undo toast button to the chat", "ruled_out": "", "scope": sc}
        pool = grill_dump.decision_pool([
            dict(finish, ref="L1.decisions.md#D3", sub="S1"),   # the sub that made the call: its own job
            dict(finish, ref="L1.decisions.md#D4", sub="S2",    # a later sub in the same main chat's log
                 decided="Removed the undo toast button from the chat again"),
        ])
        pool += grill_dump.dated_doc_lines(sc, TODAY)
        grill_dump.attach_later_entries(cs, pool)
        refs = [x["ref"] for x in cs[0]["later_entries"]]
        assert "L1.decisions.md#D3" not in refs and "L1.decisions.md#D4" in refs
        docs = [x for x in cs[0]["later_entries"] if x["source"] == "decision-doc"]
        # A same-day doc line stays: an undo made the day of the call is dated that day too.
        assert sorted(x["date"] for x in docs) == ["2026-10-20", "2026-11-07"]


def test_gate_superseded_row():
    with tmpdir() as root:
        g = GateWorld(root)
        g.write_clusters(11)
        rows = [g.row(i, receipt={"none_searched": f"searched everything for case {i}"}, basis="reasoning")
                for i in range(9)]
        rows.append(g.row(9, verdict="CHANGE-CANDIDATE"))
        rows.append(g.row(10, superseded=g.later_ev(), why_fails="a later log entry already undid this call outright"))
        code, out = g.gate(rows)
        assert code == 0 and "KEEP=10 CHANGE=1 SUPERSEDED=1" in out.splitlines(), out
        # Every call superseded leaves no base for the floor, so no CHANGE row is owed.
        all_sup = [g.row(i, superseded=g.later_ev(), why_fails=reason(i)) for i in range(11)]
        code, out = g.gate(all_sup)
        assert code == 0 and "KEEP=11 CHANGE=0 SUPERSEDED=11" in out.splitlines(), out
        # Without the field the same row is an ordinary KEEP: its reason names nothing of the alternative
        # and the CHANGE floor counts it.
        plain = [dict(r) for r in rows]
        del plain[10]["superseded"]
        code, out = g.gate(plain)
        assert code == 1 and rules_hit(out) == {6, 7}, out
        # Superseded rows leave the floor's base: 10 others and no CHANGE still fails.
        no_change = [dict(r) for r in rows]
        no_change[9] = g.row(9, receipt={"none_searched": "searched everything for case 9"}, basis="reasoning")
        red(g, no_change, 7)
        # The reason is still required.
        short = [dict(r) for r in rows]
        short[10]["why_fails"] = "undone"
        red(g, short, 6)


def test_gate_superseded_receipt_is_checked():
    with tmpdir() as root:
        g = GateWorld(root)
        g.write_clusters(11)
        base = [g.row(i, receipt={"none_searched": f"searched everything for case {i}"}, basis="reasoning")
                for i in range(9)]
        base.append(g.row(9, verdict="CHANGE-CANDIDATE"))
        good = g.row(10, superseded=g.later_ev(), why_fails="a later log entry already undid this call outright")
        assert g.gate(base + [good])[0] == 0
        # g.ev() is a real line, but not a later entry the dump attached to this call.
        for bad, rule in ((dict(g.later_ev(), quote="a line nobody wrote"), 5), (dict(g.later_ev(), line=0), 4),
                          ({"none_searched": "searched everything"}, 4), (g.ev(), 5)):
            red(g, base + [dict(good, superseded=bad)], rule)
        red(g, base[:9] + [g.row(9, verdict="CHANGE-CANDIDATE", superseded=g.later_ev()), good], 3)


def test_log_files_use_one_depth_for_finding_and_listing():
    with tmpdir() as root:
        scope = root / "rodge"
        scope.mkdir()
        local = root / "local"
        put(local, "ai.rodge.desktop/logs/sub/x.log", "boot\n")
        folders = grill_dump.app_log_folders(str(scope), [str(local)])
        assert folders == [str(local / "ai.rodge.desktop")]
        assert [Path(r["path"]).name for r in grill_dump.extra_log_rows(str(scope), folders)] == ["x.log"]
        saved = {k: os.environ.get(k) for k in ("LOCALAPPDATA", "APPDATA")}
        os.environ["LOCALAPPDATA"], os.environ["APPDATA"] = str(local), str(root / "roam")
        try:
            out = bare_dump(root, scope)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        rows = [r for r in read_jsonl(out / "sources.jsonl") if r["kind"] == "log"]
        assert [(Path(r["path"]).name, r["via"]) for r in rows] == [("x.log", "app-name")]


def test_summary_states_no_age_rule():
    with tmpdir() as root:
        scope = root / "app"
        scope.mkdir()
        out = bare_dump(root, scope)
        text = (out / "summary.md").read_text(encoding="utf-8")
        assert "days old" not in text and "evidence of an outcome" in text


# ---------------------------------------------------------------- runner

def main():
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    failures = []
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception:
            print(f"FAIL {name}")
            traceback.print_exc()
            failures.append(name)
    if failures:
        print(f"\n{len(failures)} of {len(tests)} failed: {', '.join(failures)}")
        return 1
    print(f"\nall {len(tests)} grill_dump tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
