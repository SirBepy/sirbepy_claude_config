"""Self-test for shell-content-write-guard.py (todo 289).

Run directly: python hooks/test_shell_content_write_guard.py
Exits 0 on all-pass, 1 on any failure, printing a PASS/FAIL line per case.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

import _testlib

guard = _testlib.load_module(
    "guard", Path(__file__).resolve().parent / "shell-content-write-guard.py"
)

# (command, expect_block, label). expect_block=False means it must PASS through.
# cwd-independent: none of these hit the git-blob-redirect carve-out (empty cwd).
CASES = [
    ("grep -nE 'Set-Content|Out-File' skills/android-drive/adb-drive.ps1", False, "todo 289 repro: single-quoted grep pattern"),
    ('grep -nE "Set-Content|Out-File" skills/foo.ps1', False, "todo 289 repro: double-quoted grep pattern"),
    ("Set-Content foo.txt bar", True, "bare Set-Content"),
    ("echo hi | Out-File y", True, "piped Out-File"),
    ('echo "use Out-File carefully"', False, "mention in prose, quoted"),
    ("Add-Content -Path x -Value y", True, "bare Add-Content"),
    ("echo hi; Set-Content x y", True, "Set-Content after semicolon"),
    ("ls | Select-Object Name && Out-File z", True, "Out-File after &&"),
    ("foo > notes.txt", True, "todo 257 regress: real redirect"),
    ("foo > /dev/null", False, "todo 257 regress: devnull redirect"),
    ("x | tee y.txt", True, "tee real write"),
    ("x | tee /dev/null", False, "tee to devnull"),
    ("(echo hi) | Out-File z", True, "Out-File after pipe following paren group"),
    ('iex "Set-Content -Path evil.txt -Value pwned"', True, "iex bypass: double-quoted payload"),
    ('Invoke-Expression "Out-File x.txt"', True, "Invoke-Expression bypass: double-quoted payload"),
    ("iex 'Set-Content -Path evil.txt -Value pwned'", True, "iex bypass: single-quoted payload"),
    ('echo "foo\\" ; Set-Content evil.txt "bar"', True, "pwsh backslash-in-dquote bypass: real Set-Content after fake escape"),
    ('echo "he said ""Set-Content"" nicely"', False, "doubled-quote pwsh escape: mention only, not an invocation"),
    ('echo "say `"Out-File`" now"', False, "backtick-escaped quote: mention only, not an invocation"),
    # todo 845: masking double-quotes globally before single-quotes let a `"`
    # trapped inside one single-quoted span pair across the boundary with a
    # stray `"` elsewhere, swallowing the real `>` in between.
    (
        'sed -e \'s|foo = "bar|baz|\' > out.txt && echo "done"',
        True,
        "todo 845 repro: odd dquote count inside squote swallows a later real redirect",
    ),
    (
        'sed -e \'s|const AUQ_ANSWER_SENTINEL = "<auq-answer/>";|const AUQ_ANSWER_SENTINEL = "<auq-answer";|\' '
        "-e 's|foldText: A|foldText: B|' e2e/a.spec.ts > e2e/zz-scratch.spec.ts && pnpm exec playwright test e2e/zz-scratch.spec.ts",
        True,
        "todo 845 call-1: balanced-but-nested dquotes inside squoted sed exprs, real redirect still catches",
    ),
    (
        "rm -f e2e/zz-scratch.spec.ts && sed -e "
        '\'s|const AUQ_ANSWER_SENTINEL = "<auq-answer/>";|const AUQ_ANSWER_SENTINEL = "<auq-answer";|\' '
        "-e 's|foldText: A|foldText: B|' src.ts > e2e/zz-scratch.spec.ts && pnpm exec playwright test e2e/zz-scratch.spec.ts",
        True,
        "todo 845 call-2: same shape, differing quote parity in the preceding sed exprs",
    ),
    # SHARED INVARIANT with todo 476 (opposite direction, same hook): both must
    # hold after either fix lands.
    ("echo x > f.txt", True, "shared invariant: plain redirect still blocked"),
    ("a >> append.txt", True, "shared invariant: append still blocked"),
    ("echo hi; foo > later.txt", True, "shared invariant: redirect after ; still blocked"),
    ("echo hi && foo > later2.txt", True, "shared invariant: redirect after && still blocked"),
    ("const f = () => onChanged(true)", False, "shared invariant: => is an operator, not a redirect"),
    ("const g = () -> onChanged(true)", False, "shared invariant: -> is an operator, not a redirect"),
    ("a !> b", False, "shared invariant: !> is an operator, not a redirect"),
    ("a <> b", False, "shared invariant: <> is an operator, not a redirect"),
    ("byId >= 0", False, "shared invariant: >= is an operator, not a redirect"),
    (
        "python - <<'PY'\nh = [r for r in h if r['x'] > 0]\nPY",
        False,
        "shared invariant: > inside a quoted-tag heredoc body is not shell syntax",
    ),
    (
        "python - <<'PY'\nonTap: () => onChanged(true)\nPY",
        False,
        "shared invariant: arrow syntax inside a quoted-tag heredoc body",
    ),
    # Todo 476's Acceptance list, pinned as cases rather than left to inspection.
    (
        "python - <<'PY'\n<strong>auth migration</strong> and Vec<String>\nPY",
        False,
        "476: html tags and generics inside a quoted-tag heredoc body",
    ),
    (
        "python - <<'PY'\nDocs say: echo hi > file.txt\nPY",
        False,
        "476: a redirect quoted as documentation text inside a heredoc body",
    ),
    (
        "python - <<'PY'\nconst i = byId >= 0 ? byId : -1\nPY",
        False,
        "476: >= inside a heredoc body (the preceded-by-only list misses this)",
    ),
    (
        "python - <<'PY'\n```ts\nconst x = 1\n```\nPY",
        False,
        "476: a triple-backtick fence inside a heredoc body",
    ),
    ("ls 2>/dev/null", False, "476: 2>/dev/null stays allowed (todo 257)"),
    ("Get-Command Set-Content", False, "476: naming a cmdlet is not using it (todo 289)"),
    # todo 956: sed/perl in-place edits write with no redirect operator at all.
    ("sed -i 's/a/b/' file.txt", True, "956: bare sed -i blocked"),
    ("sed -i.bak 's/a/b/' file.txt", True, "956: sed -i.bak (GNU suffix) blocked"),
    ("sed -i '' 's/a/b/' file.txt", True, "956: sed -i '' (BSD empty-suffix form) blocked"),
    ("perl -pi -e 's/a/b/' file.txt", True, "956: perl -pi (bundled short flags) blocked"),
    ("perl -i -pe 's/a/b/' file.txt", True, "956: perl -i blocked"),
    ("sed --in-place 's/a/b/' file.txt", True, "956: GNU long-form --in-place blocked"),
    ("cat file | sed -i 's/a/b/' -", True, "956: sed -i after a pipe still blocked"),
    ("ed file.txt", True, "956: ed has no in-place flag; any scripted invocation blocked"),
    ("sed -n '1,50p' file.txt", False, "956: regression guard - the documented sed READ carve-out stays allowed"),
    ("sed 's/a/b/' file.txt", False, "956: bare sed with no -i writes to stdout, not the file - allowed"),
    ("grep -i foo file.txt", False, "956: grep -i is case-insensitivity, unrelated to sed/perl -i"),
    ("cat file.txt", False, "956: cat still allowed"),
    ('echo "use sed -i carefully"', False, "956: mention in prose, quoted, not an invocation"),
    ("sed -f script.sed input-independent.txt", False, "956: a filename merely containing '-i...' is not a flag"),
    # A bash-escaped quote around a `>` inside a bash/git invocation's
    # -m argument is string content; the PowerShell-dialect pass read the `\"` as
    # a real quote boundary and exposed the `>` as a redirect.
    (
        'bash commit-pathspec.sh -m "text \\"</body>\\" more" file',
        False,
        "1203 repro: bash-escaped quote around </body> in a commit message",
    ),
    (
        'bash "C:/Users/tecno/.claude/skills/commit/commit-pathspec.sh" -m "fix \\"<a>\\" tag" f.txt',
        False,
        "1203: same shape through a quoted absolute script path",
    ),
    (
        'git commit -m "the literal \\"</body>\\" got cut" -- f.txt',
        False,
        "1203: same shape through git commit -m",
    ),
    (
        'bash commit-pathspec.sh -m "a \\"x\\" b" f.txt > out.txt',
        True,
        "1203 negative: a real redirect after the quoted message still blocks",
    ),
    (
        'echo "a\\" > f.txt \\"b"',
        True,
        "1203 negative: non-bash-family command keeps the pwsh pass (backslash-quote hiding a redirect)",
    ),
    (
        'powershell -Command "a\\" > f.txt \\"b"',
        True,
        "1203 negative: powershell invocation keeps the pwsh pass",
    ),
    (
        'echo "x""y" > f.txt',
        True,
        "1203 negative: PowerShell doubled-quote escape followed by a real redirect blocks",
    ),
    (
        'bash x.sh "a\\" ; Set-Content f v \\"b',
        True,
        "1203 negative: unbalanced bash quoting after a bash-first token keeps the pwsh pass",
    ),
    ("cat > file.txt", True, "1203: plain cat > file stays blocked"),
    # Scratch carve-out: capturing command output into a temp dir or .for_bepy is
    # never deliverable content (a week of transcripts held ~600 of these denials).
    ("cargo test > /tmp/run.log 2>&1", False, "scratch: /tmp redirect allowed"),
    ("cargo test > /c/tmp/run.log 2>&1; echo exit=$? >> /c/tmp/run.log", False, "scratch: /c/tmp redirect and append allowed"),
    ("cargo test > C:/tmp/run.log 2>&1", False, "scratch: C:/tmp redirect allowed"),
    ("node t.js > .for_bepy/run.log 2>&1", False, "scratch: .for_bepy relative redirect allowed"),
    ("node t.js > /c/Users/x/proj/.for_bepy/tmp/run.txt", False, "scratch: absolute .for_bepy path allowed"),
    ("x > $TMPDIR/out.txt", False, "scratch: $TMPDIR target allowed"),
    ("x > /c/Users/tecno/AppData/Local/Temp/o.txt", False, "scratch: AppData Local Temp allowed"),
    ("x > /tmp/../repo/f.txt", True, "scratch: .. walks out of the scratch dir, still blocked"),
    ("x > repo/tmp/f.txt", True, "scratch: a repo-relative tmp dir is not scratch"),
    ("x > mytmp/.for_bepy_old/f.txt", True, "scratch: lookalike dir names are not scratch"),
    ("x > /tmp/$(whoami)/f.txt", True, "scratch: substitution in the target is not provable scratch"),
    ("printf '%s\\n' 'line' > /tmp/m.new && cp /tmp/m.new MEMORY.md", True, "scratch: laundering through cp into a real file stays blocked"),
    ("printf 'x' > /tmp/a && install /tmp/a src/real.txt", True, "scratch: laundering through install stays blocked"),
    ("printf 'x' > /tmp/a && dd if=/tmp/a of=src/real.txt", True, "scratch: laundering through dd stays blocked"),
    ("printf 'x' > /tmp/a; sudo cp /tmp/a src/r", True, "scratch: laundering through sudo cp stays blocked"),
    ("printf 'x' > /tmp/a; xargs cp /tmp/a src/r", True, "scratch: laundering through xargs cp stays blocked"),
    ("git diff > /tmp/p.patch && git apply /tmp/p.patch", True, "scratch: laundering through git apply stays blocked"),
    ("cargo test > /tmp/cp.log 2>&1", False, "scratch: a scratch file named cp.log is not a move verb"),
    ("x > /tmp/a && /bin/cp /tmp/a src/r", True, "scratch: a path-qualified cp still launders"),
    ("x > /tmp/a && \\cp /tmp/a src/r", True, "scratch: a backslash-escaped cp still launders"),
    ("x > /tmp/a && FOO=1 cp /tmp/a src/r", True, "scratch: an env-assignment prefix does not hide cp"),
    ("x > /tmp/a && nice cp /tmp/a src/r", True, "scratch: nice cp still launders"),
    ("x > /tmp/a && if true; then cp /tmp/a src/r; fi", True, "scratch: cp after then still launders"),
    ("npm install > /tmp/x.log 2>&1", False, "scratch: npm install capture keeps the exemption"),
    ("pip install -r r.txt > /tmp/i.log", False, "scratch: pip install capture keeps the exemption"),
    ("grep -rn install src > /tmp/x.txt", False, "scratch: a search word install is not a move verb"),
    ("git mv a b; echo hi > /tmp/x", True, "scratch: git mv in the same command disables the exemption"),
    ("x > /tmp/a.txt && mv /tmp/a.txt src/real.txt", True, "scratch: laundering through mv stays blocked"),
    ("x | tee /tmp/o.txt", False, "scratch: tee into /tmp allowed"),
    ("x | tee /dev/stdout | wc -l", False, "tee to /dev/stdout is not a file write"),
    ("x | tee /tmp/o.txt src/real.txt", True, "scratch: tee with a second, real target stays blocked"),
    ("x | tee /tmp/x.log 2>&1", False, "tee scratch then 2>&1 is not a tee target"),
    ("x | tee /tmp/x.log > /dev/null", False, "tee scratch then > /dev/null"),
    ("x | tee /dev/null 2>&1", False, "tee devnull then 2>&1"),
    ("x | tee src/real.txt 2>&1", True, "tee real file with 2>&1 stays blocked"),
    ("x | tee /tmp/x.log &> /tmp/y.log", False, "tee scratch with &> scratch"),
    ("x | tee 2>&1 real.txt", True, "tee: 2>&1 before a real target still blocks"),
    ("x | tee >&2 real.txt", True, "tee: >&2 before a real target still blocks"),
    ("x | tee 1<>real.txt", True, "tee: a <> glued target still blocks"),
    ("x | tee -a real.txt 2>&1", True, "tee: -a real target with 2>&1 blocks"),
    ("x | tee >(cat) real.txt", True, "tee: process substitution then real target blocks"),
    ("x | tee 2>/tmp/x real.txt", True, "tee: a scratch stderr redirect does not hide a real target"),
    ("x | tee /tmp/x.log 2>&1 && echo ok", False, "tee: && still ends the tee span"),
    ("x | tee /tmp/x.log & echo ok", False, "tee: a background & still ends the tee span"),
    ('echo x | Out-File -Encoding utf8 C:\\tmp\\o.txt', False, "scratch: Out-File -Encoding to C:\\tmp allowed"),
    ("x | Out-File -FilePath $env:TEMP\\o.txt", False, "scratch: Out-File -FilePath to $env:TEMP allowed"),
    ("x *> C:\\tmp\\o.log", False, "scratch: PowerShell *> redirect to C:\\tmp allowed"),
    ('"exit 1" | Add-Content C:\\tmp\\o.log', False, "scratch: Add-Content into C:\\tmp allowed"),
    ("Set-Content -Path C:\\tmp\\a.txt -Value hi", False, "scratch: Set-Content -Path into C:\\tmp allowed"),
    ("x | Out-File src\\real.txt", True, "scratch: Out-File into a real path stays blocked"),
    ("Set-Content -Path src\\real.txt -Value C:\\tmp\\a.txt", True, "scratch: a scratch VALUE does not make the path scratch"),
    ("x | Out-File C:\\tmp\\o.txt; Set-Content src\\real.txt y", True, "scratch: a later real write cmdlet in the same line still blocks"),
    ("x | Out-File C:\\tmp\\o.txt; Copy-Item C:\\tmp\\o.txt src\\real.txt", True, "scratch: Copy-Item laundering stays blocked"),
]


def check(case) -> bool:
    cmd, expect_block, label = case
    result = guard.find_violation(cmd)
    got_block = result is not None
    ok = got_block == expect_block
    print(f"[{'PASS' if ok else 'FAIL'}] {label}: {cmd!r} -> {'BLOCK' if got_block else 'PASS'} ({result})")
    return ok


def check_with_cwd(case) -> bool:
    cmd, expect_block, cwd, label = case
    result = guard.find_violation(cmd, cwd)
    got_block = result is not None
    ok = got_block == expect_block
    print(f"[{'PASS' if ok else 'FAIL'}] {label}: {cmd!r} -> {'BLOCK' if got_block else 'PASS'} ({result})")
    return ok


def run_git_blob_redirect_cases(fails: list) -> None:
    """todo 792: `git show`/`git cat-file` redirects reading a committed
    blob verbatim into a path outside the repo bypass the guard; the same
    read into a tracked path inside the repo (an in-place revert) does not.

    The cases target a tempfile dir, which the scratch carve-out would now allow
    outright, so the carve-out is switched off to keep testing the git-blob rule
    on its own.
    """
    real_is_scratch = guard.is_scratch_target
    guard.is_scratch_target = lambda _target: False
    try:
        _run_git_blob_redirect_cases(fails)
    finally:
        guard.is_scratch_target = real_is_scratch


def _run_git_blob_redirect_cases(fails: list) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        (repo / "f.txt").write_text("hi", encoding="utf-8")
        subprocess.run(["git", "add", "f.txt"], cwd=repo, check=True)
        subprocess.run(
            ["git", "-c", "user.email=t@t.com", "-c", "user.name=t", "commit", "-q", "-m", "x"],
            cwd=repo, check=True,
        )
        outside = str(Path(tmp) / "scratch.txt")
        cwd = str(repo)

        cases = [
            (f"git show HEAD:f.txt > {outside}", False, cwd, "792: blob read to a path outside the repo passes"),
            ("git show HEAD:f.txt > f.txt", True, cwd, "792: same read, target inside the repo still blocks"),
            (f"git cat-file -p HEAD:f.txt > {outside}", False, cwd, "792: cat-file blob read outside the repo passes"),
            (f"git show HEAD:f.txt >> {outside}", True, cwd, "792: append still blocks even outside the repo"),
            (f"git show $(evil) HEAD:f.txt > {outside}", True, cwd, "792: command substitution in the segment still blocks"),
            (
                f"git show HEAD:f.txt > {outside} && echo pwn > f.txt",
                True,
                cwd,
                "792: a genuine write chained after a legit blob read still blocks",
            ),
        ]
        fails.extend(_testlib.run_cases(cases, check_with_cwd))


def run_tool_name_cases(fails: list) -> None:
    """End to end: the escaped-quote commit message exits 0 under both tool
    names and a real redirect exits 2; only a write cmdlet smuggled after the
    escaped quote differs by tool (see below)."""
    import json

    script = str(Path(__file__).resolve().parent / "shell-content-write-guard.py")
    msg = 'bash commit-pathspec.sh -m "text \\"</body>\\" more" file'
    for tool in ("Bash", "PowerShell"):
        for cmd, want_rc, label in (
            (msg, 0, f"1203 e2e: escaped-quote commit message passes under {tool}"),
            ("cat > file.txt", 2, f"1203 e2e: plain redirect still denied under {tool}"),
        ):
            payload = json.dumps({"tool_name": tool, "tool_input": {"command": cmd}, "cwd": ""})
            rc = subprocess.run(
                [sys.executable, script], input=payload, text=True, capture_output=True
            ).returncode
            ok = rc == want_rc
            print(f"[{'PASS' if ok else 'FAIL'}] {label}: rc={rc}")
            if not ok:
                fails.append(label)

    # A `>` inside a string of a python -c script is not a redirect. Under the Bash
    # tool bash's quoting is the only one in play, so the PowerShell pass that
    # mis-paired the escaped quotes is skipped unless the command launches pwsh.
    pyquote = 'python -c "print(c.execute(\\"select 1 where n>10e6\\"))"'
    for tool, want_rc, label in (
        ("Bash", 0, "a > inside a python -c string passes under Bash"),
        ("PowerShell", 2, "the same text is still scanned under PowerShell rules"),
    ):
        payload = json.dumps({"tool_name": tool, "tool_input": {"command": pyquote}, "cwd": ""})
        rc = subprocess.run([sys.executable, script], input=payload, text=True, capture_output=True).returncode
        ok = rc == want_rc
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: rc={rc}")
        if not ok:
            fails.append(label)
    launches_pwsh = 'powershell -Command "a\\" > f.txt \\"b"'
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": launches_pwsh}, "cwd": ""})
    rc = subprocess.run([sys.executable, script], input=payload, text=True, capture_output=True).returncode
    print(f"[{'PASS' if rc == 2 else 'FAIL'}] a powershell launch under the Bash tool keeps the pwsh pass: rc={rc}")
    if rc != 2:
        fails.append("powershell launch under Bash")

    # Under the PowerShell tool the whole line parses by PowerShell rules, so the
    # `\"` closes the string and the Set-Content after it really runs; under the
    # Bash tool the same text is one commit-message string.
    smuggled = 'git commit -m "a \\" ; Set-Content f x ; echo \\""'
    for tool, want_rc in (("PowerShell", 2), ("Bash", 0)):
        label = f"a write cmdlet after an escaped quote in a git command is rc {want_rc} under {tool}"
        payload = json.dumps({"tool_name": tool, "tool_input": {"command": smuggled}, "cwd": ""})
        rc = subprocess.run([sys.executable, script], input=payload, text=True, capture_output=True).returncode
        ok = rc == want_rc
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: rc={rc}")
        if not ok:
            fails.append(label)


def run() -> int:
    fails = _testlib.run_cases(CASES, check)
    run_tool_name_cases(fails)
    run_git_blob_redirect_cases(fails)
    return _testlib.summarize(fails)


if __name__ == "__main__":
    sys.exit(run())
