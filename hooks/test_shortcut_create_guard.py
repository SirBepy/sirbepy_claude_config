"""Self-test for shortcut-create-guard.py.

Run directly: python hooks/test_shortcut_create_guard.py
Exits 0 on all-pass, 1 on any failure, printing a PASS/FAIL line per case.
"""

import contextlib
import io
import os
import sys
import tempfile
import time
from pathlib import Path

import _testlib
from _hooklib import oldest_fresh_marker

guard = _testlib.load_module(
    "guard", Path(__file__).resolve().parent / "shortcut-create-guard.py"
)

URL = "https://api.app.shortcut.com/api/v3/stories"


py = _testlib.py_http


# (tool_name, command, expect_creation, label)
CASES = [
    ("Bash", f'curl -s -X POST "{URL}" -H "Shortcut-Token: $TOKEN" -d @payload.json', True, "curl -X POST to /stories"),
    ("Bash", f'curl -XPOST "{URL}" -d @payload.json', True, "curl -XPOST, no space"),
    ("Bash", f'curl --request POST "{URL}" -d @payload.json', True, "curl --request POST"),
    ("Bash", f'curl -s "{URL}" -d @payload.json', True, "bare -d defaults to POST"),
    ("PowerShell", f'Invoke-RestMethod -Method Post -Uri "{URL}" -Body $json', True, "IRM -Method Post"),
    ("mcp__shortcut__stories-create", None, True, "MCP create tool"),
    # Everything below must pass through untouched.
    ("Bash", 'curl -s -G "https://api.app.shortcut.com/api/v3/search/stories" --data-urlencode "query=biller"', False, "the ground check's own search query"),
    ("Bash", f'curl -X PUT "{URL}/12345" -d @patch.json', False, "PUT to /stories/<id> is an update"),
    ("Bash", f'curl -X POST "{URL}/12345/comments" -d @c.json', False, "POST to /stories/<id>/comments"),
    ("Bash", f'curl -s "{URL}/12345" -H "Shortcut-Token: $TOKEN"', False, "plain GET of one story"),
    ("Bash", f'echo "we POST to {URL} in the skill"', False, "URL mentioned in prose, no data flag"),
    ("Bash", f'echo "curl -X POST {URL} -d x"', False, "echo of a curl create is prose, not a create"),
    ("Bash", f"echo 'curl -X POST {URL} -d x'", False, "single-quoted echo of a curl create"),
    ("Bash", f'git commit -m "DOCS: curl -X POST {URL} -d @p.json files a story" -- f.md', False, "commit message quoting a curl create"),
    ("PowerShell", f'Write-Output "Invoke-RestMethod -Method Post -Uri {URL}"', False, "Write-Output of an IRM create"),
    ("Bash", f'echo go; curl -X POST "{URL}" -d @p.json', True, "a real create after another statement"),
    ("Bash", f'bash -c "curl -X POST {URL} -d @p.json"', True, "a create inside bash -c"),
    ("Bash", f'TOKEN=abc curl -X POST "{URL}" -d @p.json', True, "a create behind an env assignment"),
    ("Bash", f'xargs curl -X POST "{URL}" -d @p.json', True, "a create behind xargs"),
    ("PowerShell", f'$r = Invoke-RestMethod -Method Post -Uri "{URL}" -Body $json', True, "an assigned IRM create"),
    ("PowerShell", f'& curl.exe -X POST "{URL}" -d @p.json', True, "a create behind the call operator"),
    # Shapes an allow-list of command positions missed: anything not plainly display text stays gated.
    ("PowerShell", f'& "C:\\Windows\\System32\\curl.exe" -X POST "{URL}" -d @p.json', True, "a create through a quoted exe path"),
    ("Bash", f'timeout 30 curl -X POST "{URL}" -d @p.json', True, "a create behind timeout"),
    ("Bash", f'cmd /c curl -X POST "{URL}" -d @p.json', True, "a create behind cmd /c"),
    # Bash reads \" as text, PowerShell as an opening quote; neither reading may hide the create.
    ("Bash", f'echo \\"; curl -X POST "{URL}" -d "$B"; echo \\"', True, "pc-review item 5: a create between two escaped quotes"),
    ("Bash", f'echo "say \\"hi\\""; curl -X POST "{URL}" -d @p.json', True, "a create after an echo that holds escaped quotes"),
    ("Bash", f'./post.sh -X POST "{URL}" -d @p.json', True, "a create through a wrapper script"),
    ("Bash", f'eval "curl -X POST {URL} -d x"', True, "a create inside eval"),
    ("Bash", f'echo "curl -X POST {URL} -d x" | bash', True, "display text piped into bash is executed"),
    ("Bash", f"bash <<'EOF'\ncurl -X POST {URL} -d x\nEOF", True, "a create inside a heredoc fed to bash"),
    ("Bash", f'echo "$(curl -X POST {URL} -d x)"', True, "a command substitution inside echo runs"),
    ("Bash", f'cd "x y" && curl -X POST "{URL}" -d x', True, "a create after a quoted cd"),
    ("Bash", f'echo hi & curl -X POST "{URL}" -d x', True, "a create after a background ampersand"),
    ("PowerShell", f'Write-Host (Invoke-RestMethod -Method Post -Uri {URL} -Body $b )', True, "a PowerShell subexpression inside Write-Host runs"),
    ("Bash", f'echo "curl -X POST {URL} -d x" | sudo bash', True, "display text piped into sudo bash"),
    ("Bash", f'echo "curl -X POST {URL} -d x" | timeout 5 bash', True, "display text piped into timeout bash"),
    ("PowerShell", f'Write-Output "irm -Method Post {URL}" | % {{ iex $_ }}', True, "display text piped into a ForEach-Object iex"),
    ("Bash", f'echo "curl -X POST {URL} -d x" > s.sh && ./s.sh', True, "display text written to a script and run"),
    ("Bash", f'echo "curl -X POST {URL} -d x" \\\n| bash', True, "a pipe on the next line after a continuation backslash"),
    ("PowerShell", f'Write-Output "Invoke-RestMethod -Method Post -Uri {URL}"\r\n  | iex', True, "a pipe on the next line, CRLF and indented"),
    ("Bash", f'echo "curl -X POST {URL} -d x" >&1.sh; bash 1.sh', True, ">&1.sh is a file target, not an fd"),
    ("Bash", f'echo "curl -X POST {URL} -d x" >/dev/null.sh; bash null.sh', True, ">/dev/null.sh is a file target"),
    ("Bash", f"rg --pre 'curl -X POST {URL} -d x' foo .", True, "rg --pre runs its argument"),
    ("Bash", f"git grep -O'curl -X POST {URL} -d x' foo", True, "git grep -O runs its argument"),
    ("Bash", f"curl -s {URL} \\\necho -d x", True, "a continuation line starting with echo is a curl argument"),
    ("Bash", f'echo "curl -X POST {URL} -d x" 2>&1', False, "an fd redirect does not make an echo run anything"),
    ("Bash", f'echo "curl -X POST {URL} -d x" > /dev/null', False, "echo to the null device runs nothing"),
    # A python one-liner carries its verb in the call, not in a curl-style flag.
    ("Bash", py(f"u.urlopen(u.Request('{URL}', data=b'{{}}', method='POST'))"), True, "python urllib Request method='POST' to /stories"),
    ("Bash", py(f"u.urlopen(u.Request('{URL}', data=b'{{}}'))"), True, "python urllib Request with data and no method is a POST"),
    ("Bash", py(f"import requests; requests.post('{URL}', json={{'name': 'x'}})"), True, "python requests.post to /stories"),
    ("Bash", py("import kickoff; t = kickoff.env()['SHORTCUT_API_TOKEN']; u.urlopen(u.Request(API + '/stories', data=b'{}', method='POST'))"), True, "python create with the URL assembled from a base"),
    ("Bash", f"python - <<'EOF'\nimport urllib.request as u\nu.urlopen(u.Request('{URL}', data=b'{{}}', method='POST'))\nEOF", True, "python heredoc create"),
    ("PowerShell", f"python -c \"import urllib.request as u; u.urlopen(u.Request('{URL}', data=b'{{}}', method='POST'))\"", True, "python create from the PowerShell tool"),
    ("Bash", py(f"u.urlopen(u.Request('{URL}', b'{{}}'))"), True, "python Request with the body as a positional argument"),
    ("Bash", py("import kickoff; t = kickoff.env(); u.urlopen(req, b'{}'); req = u.Request(API + '/stories')"), True, "python urlopen with the body as a positional argument"),
    ("Bash", py("import kickoff_core; t = kickoff_core.env(); u.urlopen(req, b'{}'); req = u.Request(API + '/stories')"), True, "python urlopen reading the token through kickoff_core"),
    ("Bash", py("import requests, kickoff; s = requests.Session(); s.headers['Shortcut-Token'] = kickoff.env()['SHORTCUT_API_TOKEN']; s.post(API + '/stories', json={})"), True, "python Session.post to /stories"),
    ("Bash", py("import kickoff; kickoff.env(); client.post(f\"{API}/stories\", json={})"), True, "python client.post to an f-string /stories"),
    ("Bash", py("r = u.Request('https://api.app.shortcut.com/api/v3/epics/5/stories', headers={'Shortcut-Token': 'x'}); data = json.load(u.urlopen(r))"), False, "python GET of an epic's stories that stores into a variable named data"),
    ("Bash", py(f"print(u.urlopen(u.Request('{URL}/12345', headers={{'a': 'b'}}, timeout=5)).read())"), False, "python GET with header and timeout kwargs"),
    ("Bash", py(f"print(u.urlopen('{URL}/12345').read())"), False, "python GET of one story stays unblocked"),
    ("Bash", py(f"print(u.urlopen(u.Request('{URL}/search', method='GET')).read())"), False, "python explicit GET stays unblocked"),
    ("Bash", py(f"u.urlopen(u.Request('{URL}/12345', data=b'{{}}', method='PUT'))"), False, "python PUT to /stories/<id> is an update"),
    ("Bash", py(f"u.urlopen(u.Request('{URL}/12345/comments', data=b'{{}}', method='POST'))"), False, "python comment POST is not a create"),
    ("Bash", py("import kickoff; u.urlopen(u.Request(API + '/search/stories', data=b'{}', method='POST'))"), False, "python POST to search/stories is not a create"),
    ("Bash", f"echo \"python -c u.Request('{URL}', method='POST')\"", False, "echo of a python create is prose"),
    # pc-review item 10: an explicit GET on one call must not hide a default POST on another, and /stories/bulk creates.
    ("Bash", py(f"u.urlopen(u.Request('{URL}/12345', method='GET')); u.urlopen(u.Request('{URL}', data=b'{{}}'))"), True, "python GET call then a body-carrying create call"),
    ("Bash", py(f"u.urlopen(u.Request('{URL}/search', headers=h, method='GET')); import kickoff; kickoff.env(); u.urlopen(u.Request(API + '/stories', b'{{}}'))"), True, "python GET call then a positional-body create from a base URL"),
    ("Bash", f'curl -s -X POST "{URL}/bulk" -H "Shortcut-Token: $TOKEN" -d @payload.json', True, "curl POST to /stories/bulk"),
    ("Bash", f'curl -s "{URL}/bulk" -d @payload.json', True, "curl bare -d to /stories/bulk"),
    ("PowerShell", f'Invoke-RestMethod -Method Post -Uri "{URL}/bulk" -Body $json', True, "IRM Post to /stories/bulk"),
    ("Bash", py(f"u.urlopen(u.Request('{URL}/bulk', data=b'{{}}', method='POST'))"), True, "python POST to /stories/bulk"),
    ("Bash", py("import kickoff; kickoff.env(); u.urlopen(u.Request(API + '/stories/bulk', data=b'{}', method='POST'))"), True, "python POST to /stories/bulk from a base URL"),
    # A verb on another statement says nothing about this call.
    ("Bash", f'curl -X POST {URL}/bulk -d @a.json; curl -X PUT {URL}/123 -d @b.json', True, "a bulk POST followed by an id PUT"),
    ("Bash", f'curl -X GET {URL}/123; curl -X POST {URL}/bulk -d @a.json', True, "a GET before a bulk POST"),
    ("Bash", f'curl -X PUT {URL}/bulk -d @a.json && curl -X POST {URL} -d @b.json', True, "a real create after a bulk PUT"),
    ("Bash", f'curl -X POST {URL} -d @b.json; curl -X PUT {URL}/bulk -d @a.json', True, "a real create before a bulk PUT"),
    ("Bash", f'curl -X PUT {URL}/bulk -d @a.json; curl -X DELETE {URL}/bulk -d @b.json', False, "two bulk non-POST calls"),
    ("Bash", f'curl -s -X PUT -H "Content-Type: application/json; charset=utf-8" {URL}/bulk -d @a.json', False, "a semicolon inside a header does not hide the bulk PUT verb"),
    ("Bash", f'curl -s -X PUT -H "Shortcut-Token: $(cat t || echo x)" {URL}/bulk -d @a.json', False, "a || inside a quoted header does not hide the bulk PUT verb"),
    ("Bash", f'curl -X PUT {URL}/bulk -d @a.json & curl -X POST {URL}/bulk -d @b.json', True, "a bulk POST after a backgrounded bulk PUT"),
    ("Bash", f'curl -X PUT \\\r\n {URL}/bulk -d @a.json', False, "a CRLF line continuation keeps the verb on the bulk statement"),
    ("Bash", f'curl -X PUT \\\n {URL}/bulk -d @a.json', False, "an LF line continuation keeps the verb on the bulk statement"),
    # Where the statement scan cannot be trusted, a bulk URL reads as a possible POST.
    ("Bash", f'bash -c "curl -X PUT {URL}/bulk -d @a; curl -X POST {URL}/bulk -d @b"', True, "a bulk POST next to a bulk PUT inside bash -c"),
    ("Bash", f"sh -c 'curl -X PUT {URL}/bulk -d @a && curl -X POST {URL}/bulk -d @b'", True, "a bulk POST next to a bulk PUT inside sh -c"),
    ("Bash", f"curl -X PUT {URL}/bulk -d @a # don't\ncurl -X POST {URL}/bulk -d @b", True, "an apostrophe in a comment desyncs the scan, so the bulk stays gated"),
    ("PowerShell", f'curl.exe -X PUT -o "C:\\x\\" {URL}/bulk -d @a.json', True, "a path ending in a backslash desyncs the scan, so the bulk stays gated"),
    ("Bash", f'curl -s -X PUT "{URL}/bulk" -d @payload.json', False, "PUT to /stories/bulk is a bulk update"),
    ("Bash", f'curl -s -X DELETE "{URL}/bulk" -d @payload.json', False, "DELETE to /stories/bulk is a bulk delete"),
    ("Bash", f'curl -s "{URL}/bulkhead" -d @payload.json', False, "a longer word starting with bulk is not the create"),
    ("Bash", f'curl -s -X POST "{URL}/bulk/extra" -d @payload.json', False, "a path under bulk is not the create"),
    # pc-1340: the verb is the last verb flag of the URL's own request (`--next` cuts one), quoted text and
    # comments name none, and a substitution or a no-space `&` hides a real call.
    ("Bash", f'curl -X POST {URL}/bulk -d @b # was curl -X PUT', True, "a verb in a trailing comment is not the request's"),
    ("Bash", f'curl -X POST {URL}/bulk -H "X-Note: -X PUT" -d @b', True, "a verb inside a quoted header is not the request's"),
    ("Bash", f"curl -X POST {URL}/bulk -d '{{\"description\":\"run curl -X GET\"}}'", True, "a verb inside a quoted payload is not the request's"),
    ("Bash", f'curl -X PUT {URL}/bulk -d @a --next -X POST {URL}/bulk -d @b', True, "--next starts a second request, a POST"),
    ("Bash", f'curl -X PUT {URL}/bulk -d @a -: -X POST {URL}/bulk -d @b', True, "-: is --next"),
    ("Bash", f'curl -X PUT {URL}/bulk -d @a --next -X DELETE {URL}/bulk -d @b', False, "two --next requests, both non-POST"),
    ("Bash", f'curl -X PUT {URL}/bulk -X POST {URL}/bulk -d @b', True, "a later -X POST on the same request wins"),
    ("Bash", f'curl -X POST {URL}/bulk -X PUT -d @a', False, "a later -X PUT wins, as curl reads it"),
    ("Bash", f'curl {URL}/bulk -X PUT -d @a', False, "the verb flag may follow the URL"),
    ("Bash", f'curl -sXPUT {URL}/bulk -d @a', False, "-sXPUT is a PUT"),
    ("Bash", f'curl -X $METHOD {URL}/bulk -d @a', True, "a verb that is a variable is unknown"),
    ("Bash", f'curl -X PUT {URL}/bulk -d "$(curl -X POST {URL}/bulk -d @b)"', True, "a POST inside a double-quoted substitution"),
    ("Bash", f'curl -X PUT {URL}/bulk -d $(curl -X POST {URL}/bulk -d @b)', True, "a POST inside an unquoted substitution"),
    ("Bash", f'curl -X PUT {URL}/bulk -d `curl -X POST {URL}/bulk -d @b`', True, "a POST inside a backtick substitution"),
    ("Bash", f'curl -X PUT {URL}/bulk?x=$(curl -X POST {URL}/bulk -d @b)', True, "a POST inside a substitution in the URL"),
    ("Bash", f'curl -X PUT {URL}/bulk -d "$(cat f)"', False, "a quoted substitution that creates nothing leaves the PUT a PUT"),
    ("Bash", f'curl -X PUT {URL}/bulk -d $(cat f)', True, "a loose substitution can expand into more flags, so it stays gated"),
    ("Bash", f'curl -X PUT {URL}/bulk -d @a&curl -X POST {URL}/bulk -d @b', True, "a & with no whitespace around it ends the statement"),
    ("Bash", f'curl -X PUT {URL}/bulk -d @a\rcurl -X POST {URL}/bulk -d @b', True, "a bare carriage return ends the statement"),
    ("Bash", f'curl -s -X PUT "{URL}/bulk?a=1;b=2" -d @a', False, "a ; inside the URL's own quotes is not a nested command"),
    ("Bash", f'curl -s -X PUT "{URL}/bulk" -d @a 2>&1', False, "a 2>&1 redirect stays inside its statement"),
    # pc-1388: kickoff.py create and describe POST/PUT from inside the script, so the command names no URL.
    ("Bash", "python -I skills/zng-kickoff/scripts/kickoff.py create --title 'x' --body-file /c/tmp/b.md", True, "kickoff.py create"),
    ("Bash", "python -I skills/zng-kickoff/scripts/kickoff.py describe 123 --body-file /c/tmp/b.md", True, "kickoff.py describe"),
    ("PowerShell", "python -I C:\\Users\\tecno\\.claude\\skills\\zng-kickoff\\scripts\\kickoff.py create --title x --body-file C:\\tmp\\b.md", True, "kickoff.py create with a Windows path"),
    ("Bash", "python kickoff.py \\\n  create --title x --body-file b.md", True, "kickoff.py create after a line continuation"),
    ("Bash", "K=skills/zng-kickoff/scripts/kickoff.py; python $K create --title x --body-file b.md", True, "kickoff.py create through a variable"),
    ("Bash", 'bash -c "python kickoff.py create --title x --body-file b.md"', True, "kickoff.py create inside bash -c"),
    ("Bash", 'echo "$(python kickoff.py create --title x --body-file b.md)"', True, "kickoff.py create inside a substitution"),
    ("Bash", "cd skills/zng-kickoff/scripts && python kickoff.py create --title x --body-file b.md", True, "kickoff.py create after a cd"),
    ("Bash", py("import kickoff; kickoff.cmd_create(args)"), True, "python calls kickoff.cmd_create"),
    ("Bash", "python -m kickoff create --title x --body-file b.md", True, "python -m kickoff create"),
    ("Bash", "python $KICKOFF create --title x --body-file b.md", True, "kickoff.py create through a variable named for it"),
    ("Bash", "bash -lc 'cd s && python kickoff.py create --title x --body-file b.md'", True, "kickoff.py create inside bash -lc"),
    ("Bash", "python kickoff.py create --help", False, "kickoff.py create --help writes nothing"),
    ("Bash", 'gh pr create --title x --body "runs python kickoff.py create"', False, "a PR body naming kickoff.py create"),
    ("Bash", 'git commit -m "$(cat <<\'EOF\'\nFIX: kickoff.py create refuses a bad title\nEOF\n)"', False, "a cat heredoc commit message naming kickoff.py create"),
    ("Bash", f'curl -H -XPUT {URL}/bulk -d @a.json', True, "a header value shaped like -XPUT is not the verb"),
    ("Bash", f'curl -d -XPUT {URL}/bulk', True, "a data value shaped like -XPUT is not the verb"),
    ("Bash", "python kickoff.py comment 123 --body-file b.md", False, "kickoff.py comment is not a create"),
    ("Bash", "python kickoff.py story 123", False, "kickoff.py story is a read"),
    ("Bash", "python kickoff.py move 123 --state Done", False, "kickoff.py move is a state change"),
    ("Bash", "grep -n create skills/zng-kickoff/scripts/kickoff.py", False, "a grep for the word create in kickoff.py"),
    ("Bash", "git add skills/zng-kickoff/scripts/kickoff.py skills/zng-kickoff/scripts/test_kickoff.py", False, "git add of the script"),
    ("Bash", "python skills/zng-kickoff/scripts/test_kickoff.py", False, "the script's own test run"),
    ("Bash", 'echo "python kickoff.py create --title x"', False, "echo of a kickoff.py create is prose"),
    ("Bash", 'git commit -m "FIX: kickoff.py create refuses a bad title" -- skills/zng-kickoff/scripts/kickoff.py', False, "commit message naming kickoff.py create"),
    # pc-1406: the verb and body flags are read as shell words, so a quoted or escaped flag, a quoted verb
    # and the body flags `--json`, `-F`/`--form` and `-T`/`--upload-file` still make it a create.
    ("Bash", f"curl '-X' POST {URL}/bulk", True, "a single-quoted -X flag"),
    ("Bash", f'curl "-X" POST {URL}', True, "a double-quoted -X flag"),
    ("Bash", f"curl \\-X POST {URL}", True, "a backslash-escaped -X flag"),
    ("Bash", f'curl -X "POST" {URL} -T p.json', True, "a quoted POST verb"),
    ("Bash", f"curl --request 'POST' {URL}", True, "a quoted verb after --request"),
    ("Bash", f"curl --json @p.json {URL}", True, "--json carries a body"),
    ("Bash", f"curl -F a=b {URL}/bulk", True, "-F carries a body"),
    ("Bash", f"curl --form a=@p.json {URL}", True, "--form carries a body"),
    ("Bash", f"curl -T p.json {URL}", True, "-T carries a body"),
    ("Bash", f"curl --upload-file p.json {URL}", True, "--upload-file carries a body"),
    ("PowerShell", f'Invoke-RestMethod -Method "Post" -Uri "{URL}"', True, "a quoted IRM verb"),
    ("Bash", f"curl -G -F a=b {URL}", False, "-G keeps -F out of the body"),
    ("Bash", f"curl '-X' PUT {URL}/12345 -d @p.json", False, "a quoted -X PUT stays an update"),
    ("Bash", f'curl -X "PUT" {URL}/bulk --json @p.json', False, "a quoted bulk PUT stays an update"),
    ("Bash", f"curl -H '-X' POST {URL}", False, "a header value shaped like -X is not the verb"),
    # pc-1406: kickoff write shapes that dodge the call regex.
    ("Bash", py("from kickoff import cmd_create as c; c(a)"), True, "python imports cmd_create under another name"),
    ("Bash", py("import kickoff; getattr(kickoff,'cmd_create')(a)"), True, "python getattr of cmd_create"),
    ("Bash", py("import kickoff; kickoff.main(['create', '--title', 'x'])"), True, "python kickoff.main with create"),
    ("Bash", py("import kickoff; kickoff.main(['comment', '1'])"), False, "python kickoff.main with comment"),
    ("Bash", "printf 'create\\n' | xargs -n1 python kickoff.py", True, "the subcommand arrives by pipe"),
    ("Bash", "K=kick; python ${K}off.py create --title x --body-file b.md", True, "the script name is split across a variable"),
    ("PowerShell", "Start-Process python -ArgumentList kickoff.py,create,--title,x", True, "Start-Process ArgumentList names create"),
    ("PowerShell", "Start-Process python -ArgumentList 'kickoff.py','describe','1'", True, "Start-Process quoted ArgumentList"),
    ("Bash", "python ${X}.py create --title x", False, "an unrelated variable script is not kickoff"),
    ("Bash", 'rg "kickoff.cmd_describe" skills', False, "rg for a cmd_describe call is a search"),
    ("Bash", 'git commit -F - <<EOF\nFIX: python kickoff.py create refuses a bad title\nEOF', False, "a commit message heredoc naming kickoff.py create"),
    ("Bash", 'bash <<EOF\npython kickoff.py create --title x\nEOF', True, "a heredoc body fed to bash still runs"),
    ("Bash", "cat <<EOF > s.sh\npython kickoff.py create --title x\nEOF\nbash s.sh", True, "a heredoc written to a script file stays gated"),
    ("Bash", 'cat <<EOF\n$(python kickoff.py create --title x)\nEOF', True, "an unquoted heredoc expands $(...) in its body, which runs"),
    ("Bash", 'cat <<EOF\n`python kickoff.py create --title x`\nEOF', True, "an unquoted heredoc expands backticks in its body, which run"),
    ("Bash", "cat <<'EOF'\n$(python kickoff.py create --title x)\nEOF", False, "a quoted heredoc leaves $(...) in its body as text"),
    ("mcp__shortcut__stories-update", None, False, "MCP update tool, shortcut-mutation-guard's job"),
    ("Bash", "git commit -m 'FEAT: stories'", False, "unrelated command"),
    ("Read", None, False, "non-shell tool"),
]


def check(case) -> bool:
    tool_name, command, expected, label = case
    tool_input = {"command": command} if command is not None else {}
    got = guard.is_story_creation(tool_name, tool_input)
    ok = got == expected
    print(f"{'PASS' if ok else 'FAIL'}: {label} (expected creation={expected}, got {got})")
    return ok


fails = _testlib.run_cases(CASES, check)

# Marker freshness, per accepted name. `.outbound-marker*` is the shared one written by
# refs/outbound-ground-check.md; `.shortcut-marker*` is the legacy name kept working.
MARKER_NAMES = {".outbound-marker*": ".outbound-marker-abc", ".shortcut-marker*": ".shortcut-marker-abc"}

with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    for glob in guard.MARKER_GLOBS:
        fresh = tmpdir / MARKER_NAMES[glob]
        fresh.touch()
        label = f"fresh {fresh.name} is found"
        if not _testlib.report(
            oldest_fresh_marker(tmpdir, glob, guard.FRESHNESS_SECONDS) is not None, label
        ):
            fails.append(label)

        stale_time = time.time() - (guard.FRESHNESS_SECONDS + 60)
        os.utime(fresh, (stale_time, stale_time))
        label = f"{fresh.name} older than {guard.FRESHNESS_SECONDS}s is ignored"
        if not _testlib.report(
            oldest_fresh_marker(tmpdir, glob, guard.FRESHNESS_SECONDS) is None, label
        ):
            fails.append(label)
        fresh.unlink()

    (tmpdir / ".commit-marker-session-xyz").touch()
    for glob in guard.MARKER_GLOBS:
        label = f"a commit marker never satisfies {glob}"
        if not _testlib.report(
            oldest_fresh_marker(tmpdir, glob, guard.FRESHNESS_SECONDS) is None, label
        ):
            fails.append(label)

def run_main(command: str, marker_dir: Path):
    """guard.main() on a Bash payload with `marker_dir` as the marker folder: (exit code, stderr)."""
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "session_id": "s", "cwd": str(marker_dir)}
    saved = (guard.read_payload, guard.MARKER_DIR)
    guard.read_payload, guard.MARKER_DIR = (lambda: payload), marker_dir
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            guard.main()
        return 0, err.getvalue()
    except SystemExit as e:
        return e.code, err.getvalue()
    finally:
        guard.read_payload, guard.MARKER_DIR = saved


# pc-1388 end to end: a kickoff.py create/describe with no fresh marker is refused naming /ticket; with
# one it passes and spends the marker.
KICKOFF_CREATE = "python -I skills/zng-kickoff/scripts/kickoff.py create --title x --body-file /c/tmp/b.md"
KICKOFF_DESCRIBE = "python -I skills/zng-kickoff/scripts/kickoff.py describe 123 --body-file /c/tmp/b.md"
with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    for what, command in (("create", KICKOFF_CREATE), ("describe", KICKOFF_DESCRIBE)):
        code, err = run_main(command, tmpdir)
        label = f"kickoff.py {what} with no marker is denied and names /ticket"
        if not _testlib.report(code == 2 and "/ticket" in err, label):
            fails.append(label)
        (tmpdir / ".outbound-marker-abc").touch()
        code, _err = run_main(command, tmpdir)
        label = f"kickoff.py {what} with a fresh marker passes"
        if not _testlib.report(code == 0, label):
            fails.append(label)
        label = f"kickoff.py {what} spends the marker"
        if not _testlib.report(not (tmpdir / ".outbound-marker-abc").exists(), label):
            fails.append(label)
    code, _err = run_main("python -I skills/zng-kickoff/scripts/kickoff.py comment 123 --body-file /c/tmp/b.md", tmpdir)
    label = "kickoff.py comment needs no marker here"
    if not _testlib.report(code == 0, label):
        fails.append(label)

sys.exit(_testlib.summarize(fails, style="count"))
