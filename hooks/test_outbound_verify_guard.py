"""Self-test for outbound-verify-guard.py.

Run directly: python hooks/test_outbound_verify_guard.py
Exits 0 on all-pass, 1 on any failure, printing a PASS/FAIL line per case.

Two halves: detection (which calls are outbound prose at all, and what text they send), and
the transcript tally (whether 3 independent PASS verdicts cover that exact text). Every
end-to-end case runs the real script on a synthetic transcript written to a temp dir, in the
three delivery shapes the harness actually uses (checked against live transcripts
2026-10-05): the report inline in the tool_result, an async `<agent-message>` hand-back, and
a sync hand-back enqueued BEFORE the tool_result that names its agentId.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import _testlib

HOOK = Path(__file__).resolve().parent / "outbound-verify-guard.py"
guard = _testlib.load_module("guard", HOOK)

SC = "https://api.app.shortcut.com/api/v3/stories"
LIN = "https://api.linear.app/graphql"
CLAIM = "The biller address field in CreateLoan.tsx skips validation when the country is empty."
OTHER = "Totally different claim about the payments service retry loop and its backoff."
TITLE = "Validate biller address on the CreateLoan screen"
# The canonical token extraction from refs/shortcut-api.md: its `cut -d=` and `tr -d` carry
# -d flags that are not curl data flags.
TOKEN_RECIPE = "TOKEN=$(grep -a '^SHORTCUT_API_TOKEN=' ~/.claude/.env | cut -d= -f2 | tr -d '\\r\"'); "



def py(body: str) -> str:
    return _testlib.py_http(body, "urllib.request as u, json")


# (tool_name, tool_input, expect_detected, label)
DETECT_CASES = [
    ("Bash", {"command": f"curl -X POST {SC} -d '{{\"name\": \"{TITLE}\", \"description\": \"{CLAIM}\"}}'"}, True, "Shortcut REST create"),
    ("Bash", {"command": f"curl -X POST {SC}/123/comments -d '{{\"text\": \"{CLAIM}\"}}'"}, True, "Shortcut REST comment"),
    ("Bash", {"command": f"curl -X PUT {SC}/123 -d '{{\"description\": \"{CLAIM}\"}}'"}, True, "Shortcut REST description rewrite"),
    ("Bash", {"command": f"curl -X PUT {SC}/123 -d '{{\"workflow_state_id\": 500000011}}'"}, False, "Shortcut state move stays ungated"),
    ("Bash", {"command": f"curl -G {SC}/search -d query=biller"}, False, "Shortcut search read"),
    ("Bash", {"command": f"for id in 1 2; do curl -s \"{SC}/$id\" -H \"Shortcut-Token: $TOKEN\" -o /c/tmp/s_$id.json; done"}, False, "GET loop with a $id URL passes"),
    ("Bash", {"command": f"for id in 1 2; do curl -s \"{SC}/${{id}}\" -o /c/tmp/s.json; done"}, False, "GET loop with a ${id} URL passes"),
    ("Bash", {"command": TOKEN_RECIPE + f"for s in 54369 54384; do curl -s -H \"Shortcut-Token: $TOKEN\" {SC}/$s | python -c \"import sys,json; print(json.load(sys.stdin)['id'])\"; done"}, False, "cut -d= token recipe plus a GET loop passes"),
    ("Bash", {"command": TOKEN_RECIPE + f"curl -s -H \"Shortcut-Token: $TOKEN\" {SC}/54369"}, False, "cut -d= token recipe plus a literal GET passes"),
    ("Bash", {"command": TOKEN_RECIPE + f"curl -s -H \"Shortcut-Token: $TOKEN\" \"{SC}?archived=false\""}, False, "cut -d= recipe is not a data flag on a bare /stories read"),
    ("PowerShell", {"command": f"foreach ($id in 1, 2) {{ Invoke-RestMethod -Uri \"{SC}/$id\" -Headers $h }}"}, False, "PowerShell GET loop with a $id URL passes"),
    ("Bash", {"command": f"for id in 1 2; do curl -X POST {SC}/$id/comments -d '{{\"text\": \"{CLAIM}\"}}'; done"}, True, "comment POST in a loop with literal text stays gated"),
    ("Bash", {"command": f"for id in 1 2; do curl -X POST {SC}/$id/comments -d \"$BODY\"; done"}, True, "comment POST to $id with a variable body stays gated"),
    ("Bash", {"command": f"curl -X POST {SC}/${{id}}/comments -d \"$BODY\""}, True, "comment POST to ${id} with a variable body stays gated"),
    ("PowerShell", {"command": f"Invoke-RestMethod -Uri \"{SC}/$($s.id)/comments\" -Method Post -Body $b"}, True, "PowerShell comment POST to $($s.id) stays gated"),
    ("PowerShell", {"command": f"Invoke-RestMethod -Uri \"{SC}/$($a + 1)/comments\" -Method Post -Body $b"}, True, "PowerShell comment POST to a spaced $(...) id stays gated"),
    ("Bash", {"command": TOKEN_RECIPE + f"curl -X POST {SC} -d \"$BODY\""}, True, "create via -X POST after the cut -d= recipe stays gated"),
    ("Bash", {"command": TOKEN_RECIPE + f"curl -s {SC} -d '{{\"name\": \"{TITLE}\", \"description\": \"{CLAIM}\"}}'"}, True, "create via -d with no -X after the recipe stays gated"),
    ("Bash", {"command": TOKEN_RECIPE + f"for id in 1 2; do curl -sd '{{\"description\": \"{CLAIM}\"}}' {SC}/$id; done"}, True, "clustered -sd description rewrite in a loop stays gated"),
    ("Bash", {"command": f"for id in 1 2; do curl --data-raw '{{\"description\": \"{CLAIM}\"}}' {SC}/$id; done"}, True, "--data-raw description rewrite in a loop stays gated"),
    ("Bash", {"command": f"bash -c \"curl -d '{{\\\"name\\\": \\\"{TITLE}\\\"}}' {SC}\""}, True, "curl write hidden in a bash -c string stays gated"),
    ("Bash", {"command": f"xargs curl -d \"$BODY\" {SC}"}, True, "curl behind xargs with a data flag stays gated"),
    # An unquoted newline separates statements: a leading NON_HTTP command on line 1 must not
    # hide the data flag of the curl on line 2.
    ("Bash", {"command": f"ls\ncurl -d \"$BODY\" {SC}/12/comments"}, True, "ls newline curl -d comment stays gated"),
    ("Bash", {"command": f"date\ncurl -s -d \"$BODY\" {SC}/12/comments"}, True, "date newline curl -s -d comment stays gated"),
    ("Bash", {"command": f"cut -d= -f2 .env\ncurl -d \"$BODY\" {SC}/12/comments"}, True, "cut -d= newline curl -d comment stays gated"),
    ("Bash", {"command": f"ls\r\ncurl -d \"$BODY\" {SC}/12/comments"}, True, "CRLF line break separates statements too"),
    ("Bash", {"command": f"curl -s \\\n  -d \"$BODY\" {SC}/12/comments"}, True, "backslash-newline continuation keeps the data flag on the curl"),
    ("PowerShell", {"command": f"Get-Date\nInvoke-RestMethod -Uri {SC}/12/comments -Method Post -Body $b"}, True, "PowerShell newline then a comment POST stays gated"),
    ("Bash", {"command": TOKEN_RECIPE.replace("; ", "\n") + f"for id in 1 2\ndo\n  curl -s -H \"Shortcut-Token: $TOKEN\" \"{SC}/$id\"\ndone"}, False, "multi-line cut -d= recipe plus a GET loop passes"),
    ("Bash", {"command": f"curl -s {SC}/5 -H \"X-Note: a\nb\" -d x -G"}, False, "a quoted newline does not split and -G keeps it a read"),
    # Fail closed on an expansion the id pattern cannot classify.
    ("Bash", {"command": f"curl -X POST \"{SC}/$(echo $(date))/comments\" -d \"$B\""}, True, "nested $(...) id with a variable comment body stays gated"),
    ("Bash", {"command": f"curl -X POST {SC}/$id/$kind -d \"$B\""}, True, "variable segment after the id with a variable body is gated"),
    ("Bash", {"command": f"curl -X POST {SC}/123/$kind -d \"$B\""}, True, "variable segment after a literal id is gated"),
    ("Bash", {"command": f"curl -X POST \"{SC}/`date`/comments\" -d \"$B\""}, True, "backtick id with a variable comment body stays gated"),
    ("Bash", {"command": f"curl -X POST \"{SC}/$(echo $(date)\" -d \"$B\""}, True, "unbalanced $( in the id path is gated"),
    ("Bash", {"command": f"curl -s \"{SC}/$(echo $(date))\" -H \"Shortcut-Token: $TOKEN\" -d x -G"}, False, "nested $(...) id on a GET passes"),
    ("Bash", {"command": f"curl -X PUT {SC}/$id/history -d '{{\"workflow_state_id\": 5}}'"}, False, "literal non-comment path after a $id stays ungated"),
    ("PowerShell", {"command": f"$b = @{{ text = \"{CLAIM}\" }} | ConvertTo-Json; Invoke-RestMethod -Uri {SC}/9/comments -Method Post -Body $b"}, True, "PowerShell hashtable comment"),
    ("Bash", {"command": f"curl -X POST {LIN} -d '{{\"query\": \"mutation($i: IssueCreateInput!) {{ issue" "Create(input: $i) {{ success }} }}\", \"variables\": {{\"i\": {{\"title\": \"{TITLE}\", \"description\": \"{CLAIM}\"}}}}}}'"}, True, "Linear GraphQL create via variables"),
    ("Bash", {"command": f"curl -X POST {LIN} -d '{{\"query\": \"mutation {{ issue" "Update(id: \\\"x\\\", input: {{stateId: \\\"s\\\"}}) {{ success }} }}\"}}'"}, False, "Linear state move stays ungated"),
    ("Bash", {"command": f"gh pr create --title \"{TITLE}\" --body \"{CLAIM}\""}, True, "gh pr create"),
    ("Bash", {"command": f"gh pr comment 12 -b \"{CLAIM}\""}, True, "gh pr comment"),
    ("Bash", {"command": f"gh pr review 12 --approve --body \"{CLAIM}\""}, True, "gh pr review with a body"),
    ("Bash", {"command": "gh pr review 12 --approve"}, False, "bare approve says nothing"),
    ("Bash", {"command": "gh pr edit 12 --add-label bug"}, False, "label edit says nothing"),
    ("Bash", {"command": "gh pr view 12 --json body"}, False, "gh pr view is a read"),
    ("Bash", {"command": f"gh api repos/o/r/issues/12/comments -f body=\"{CLAIM}\""}, True, "gh api PR conversation comment"),
    ("Bash", {"command": f"gh api repos/o/r/pulls/12/reviews -f body=\"{CLAIM}\" -f event=COMMENT"}, True, "gh api review"),
    ("Bash", {"command": "gh api repos/o/r/pulls/12/comments"}, False, "gh api GET is a read"),
    ("Bash", {"command": "gh api -X PUT repos/o/r/pulls/12/merge"}, False, "merge carries no prose"),
    ("mcp__shortcut__stories-create-comment", {"storyPublicId": 1, "text": CLAIM}, True, "Shortcut MCP comment"),
    ("mcp__shortcut__stories-update", {"storyPublicId": 1, "workflow_state_id": 5}, False, "Shortcut MCP state move"),
    ("mcp__claude_ai_Linear__create_comment", {"issueId": "x", "body": CLAIM}, True, "Linear MCP comment"),
    ("mcp__github__add_issue_comment", {"owner": "o", "repo": "r", "issue_number": 1, "body": CLAIM}, True, "GitHub MCP comment"),
    ("mcp__github__get_pull_request", {"owner": "o", "repo": "r", "pullNumber": 1}, False, "GitHub MCP read"),
    ("Bash", {"command": "git commit -m 'FEAT: post a comment to shortcut'"}, False, "unrelated command"),
    ("Read", {"file_path": "x"}, False, "non-shell tool"),
    # Quoted text that merely NAMES a request sends nothing; only a program in command position does.
    ("Bash", {"command": f"echo \"curl -X POST {SC} -d '{{\\\"name\\\": \\\"{TITLE}\\\"}}'\""}, False, "echo of a curl create is prose"),
    ("Bash", {"command": f"git commit -m \"DOCS: note that curl -X POST {SC} -d x creates a story\" -- f.md"}, False, "commit message quoting a curl create"),
    ("Bash", {"command": f"grep -n \"curl -X PUT {SC}/123 -d\" notes.md"}, False, "grep pattern naming a curl rewrite"),
    ("PowerShell", {"command": f"Write-Host \"Invoke-RestMethod -Method Post -Uri {SC} -Body x\""}, False, "Write-Host of an IRM create is prose"),
    ("Bash", {"command": f"echo ok; curl -X POST {SC} -d \"$BODY\""}, True, "a real create after an echo statement stays gated"),
    ("PowerShell", {"command": f"$r = Invoke-RestMethod -Method Post -Uri {SC} -Body $b"}, True, "an assigned IRM create stays gated"),
    ("Bash", {"command": f"echo go\ncurl -H \"A: b\" {SC} \\\n  -d '{{\"name\": \"{TITLE}\", \"description\": \"{CLAIM}\"}}'"}, True, "a continued curl -d create next to an echo stays gated"),
    ("Bash", {"command": f"curl {SC} \\\n  -d \"$BODY\"\necho done"}, True, "a continued curl -d create before an echo stays gated"),
    ("PowerShell", {"command": f"& \"C:\\Windows\\System32\\curl.exe\" -X POST {SC} -d \"$BODY\""}, True, "a create through a quoted exe path stays gated"),
    ("Bash", {"command": f"timeout 30 curl -X POST {SC} -d \"$BODY\""}, True, "a create behind timeout stays gated"),
    ("Bash", {"command": f"echo \"curl -X POST {SC} -d x\" | bash"}, True, "display text piped into bash is executed"),
    ("Bash", {"command": f"bash <<'EOF'\ncurl -X POST {SC} -d \"$BODY\"\nEOF"}, True, "a create inside a heredoc fed to bash stays gated"),
    ("PowerShell", {"command": f"Start-Process -FilePath curl.exe -ArgumentList \"-X POST {SC} -d x\""}, True, "Start-Process -FilePath curl.exe stays gated"),
    ("Bash", {"command": f"echo \"$(curl -X POST {SC} -d \\\"$BODY\\\")\""}, True, "a curl inside a command substitution in a string stays gated"),
    ("Bash", {"command": f"echo 'it'\"'\"'s'; curl -X POST {SC} -d \"$BODY\""}, True, "odd quoting that desyncs the mask keeps the create gated"),
    # pc-1329: an inline python script names its verb in the call, not in a curl-style flag.
    ("Bash", {"command": py(f"u.urlopen(u.Request('{SC}', data=json.dumps({{'name': '{TITLE}', 'description': '{CLAIM}'}}).encode(), method='POST'))")}, True, "python urllib story create"),
    ("Bash", {"command": py(f"u.urlopen(u.Request('{SC}/123/comments', data=json.dumps({{'text': '{CLAIM}'}}).encode(), method='POST'))")}, True, "python urllib comment POST"),
    ("Bash", {"command": py(f"u.urlopen(u.Request('{SC}/123/comments/456', data=json.dumps({{'text': '{CLAIM}'}}).encode(), method='PUT'))")}, True, "python urllib comment edit"),
    ("Bash", {"command": py(f"u.urlopen(u.Request('{SC}/123', data=json.dumps({{'description': '{CLAIM}'}}).encode(), method='PUT'))")}, True, "python urllib description rewrite"),
    ("Bash", {"command": py(f"u.urlopen(u.Request('{SC}/123', data=json.dumps({{'description': '{CLAIM}'}}).encode()))")}, True, "python urllib data with no method is a POST"),
    ("Bash", {"command": py(f"import requests; requests.post('{SC}/123/comments', json={{'text': '{CLAIM}'}})")}, True, "python requests.post comment"),
    ("Bash", {"command": py(f"import kickoff; t = kickoff.env()['SHORTCUT_API_TOKEN']; u.urlopen(u.Request(API + '/stories/123/comments', data=json.dumps({{'text': '{CLAIM}'}}).encode(), method='POST'))")}, True, "python comment POST with the URL assembled from a base"),
    ("Bash", {"command": py("import kickoff; t = kickoff.env(); u.urlopen(u.Request(API + '/stories', data=body, method='POST'))")}, True, "python create with an opaque body is gated"),
    ("Bash", {"command": f"python -c \"import urllib.request as u, json; u.urlopen(u.Request('{SC}/123/comments', data=json.dumps({{\\\"text\\\": \\\"{CLAIM}\\\"}}).encode(), method='POST'))\""}, True, "python comment POST with backslash-escaped quotes"),
    ("PowerShell", {"command": f"python -c \"import urllib.request as u; u.urlopen(u.Request('{SC}/123/comments', data=json.dumps({{'text': '{CLAIM}'}}).encode(), method='POST'))\""}, True, "python comment POST from the PowerShell tool"),
    ("Bash", {"command": py(f"u.urlopen(u.Request('{SC}/123/comments', json.dumps({{'text': '{CLAIM}'}}).encode()))")}, True, "python Request with the body as a positional argument"),
    ("Bash", {"command": py(f"import requests, kickoff; s = requests.Session(); s.headers['Shortcut-Token'] = kickoff.env()['SHORTCUT_API_TOKEN']; s.post(API + '/stories/123/comments', json={{'text': '{CLAIM}'}})")}, True, "python Session.post comment"),
    ("Bash", {"command": py(f"import kickoff; kickoff.env(); client.put(f\"{{API}}/stories/123\", json={{'description': '{CLAIM}'}})")}, True, "python client.put description rewrite"),
    ("Bash", {"command": py("r = u.Request('https://api.github.com/repos/o/r/pulls'); data = json.load(u.urlopen(r))")}, False, "python GitHub GET storing into a variable named data"),
    ("Bash", {"command": py("r = u.Request('https://api.app.shortcut.com/api/v3/epics/5/stories', headers={'Shortcut-Token': 'x'}); data = json.load(u.urlopen(r))")}, False, "python GET of an epic's stories storing into data"),
    ("Bash", {"command": py(f"print(u.urlopen('{SC}/123').read())")}, False, "python GET passes"),
    ("Bash", {"command": py(f"print(u.urlopen(u.Request('{SC}/123/comments', method='GET')).read())")}, False, "python explicit GET of comments passes"),
    ("Bash", {"command": py("import kickoff; t = kickoff.env()['SHORTCUT_API_TOKEN']; print(u.urlopen(u.Request(API + '/stories/123', headers={'Shortcut-Token': t})).read())")}, False, "python GET with the token plumbing passes"),
    ("Bash", {"command": py(f"u.urlopen(u.Request('{SC}/123', data=json.dumps({{'workflow_state_id': 500000011}}).encode(), method='PUT'))")}, False, "python state move stays ungated"),
    ("Bash", {"command": py("u.urlopen(u.Request(API + '/stories/123', data=b'{}', method='PUT'))")}, False, "python id-only PUT from a base URL stays ungated"),
    ("Bash", {"command": f"echo \"python -c u.Request('{SC}/123/comments', method='POST')\""}, False, "echo of a python comment POST is prose"),
    # pc-review item 10: per-call method inference, and /stories/bulk is a create.
    ("Bash", {"command": py(f"u.urlopen(u.Request('{SC}/123', method='GET')); u.urlopen(u.Request('{SC}', data=body))")}, True, "python GET call then a body-carrying create call is gated"),
    ("Bash", {"command": f"curl -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}'"}, True, "curl POST to /stories/bulk with no visible prose is gated"),
    ("Bash", {"command": f"curl -s {SC}/123 -o /c/tmp/s.json; curl -X POST {SC} -d '{{\"project_id\": 5}}'"}, True, "a read of one story ahead of a bare create does not hide it"),
    ("Bash", {"command": py("import kickoff; kickoff.env(); u.urlopen(u.Request(API + '/stories/bulk', data=body, method='POST'))")}, True, "python POST to /stories/bulk from a base URL is gated"),
    ("Bash", {"command": py("import kickoff; kickoff.env(); u.urlopen(u.Request(API + '/stories/bulk', data=b'{\"story_ids\": [1]}', method='PUT'))")}, False, "python bulk PUT with no prose stays ungated"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -H 'Content-Type: application/json' -d '{{\"story_ids\": [1, 2], \"workflow_state_id\": 500}}'"}, False, "a bulk state move stays ungated"),
    ("Bash", {"command": f"curl -X DELETE {SC}/bulk -d '{{\"story_ids\": [1, 2]}}'"}, False, "a bulk delete stays ungated"),
    ("Bash", {"command": f"curl -X PUT {SC}/12 -d '{{\"workflow_state_id\": 500}}' && curl -s {SC}/12/comments"}, False, "a state move followed by a comment read stays ungated"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -d '{{\"story_ids\": [1]}}'; curl -X POST {SC} -d '{{\"project_id\": 5}}'"}, True, "a bare create after a bulk PUT is gated"),
    ("Bash", {"command": f"curl -X PUT {SC}/12 -d '{{\"workflow_state_id\": 5}}'; curl -X POST {SC}/12/comments -d \"$BODY\""}, True, "a comment POST after a state move is gated"),
    ("Bash", {"command": f"curl -s {SC}/12 -o /c/tmp/s.json; curl -X POST {SC}/12/comments -d \"$BODY\""}, True, "a comment POST after a read is gated"),
    ("Bash", {"command": f"curl -X PUT -H 'Content-Type: application/json; charset=utf-8' -H 'Shortcut-Token: x' {SC}/bulk -d '{{\"story_ids\": [1], \"workflow_state_id\": 5}}'"}, False, "a semicolon inside a header does not hide the bulk PUT verb"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -d '{{\"story_ids\": [1]}}' & curl -X POST {SC}/bulk -d '{{\"story_ids\": [2]}}'"}, True, "a bulk POST after a backgrounded bulk PUT is gated"),
    ("Bash", {"command": f"curl -X PUT \\\r\n {SC}/bulk -d '{{\"story_ids\": [1]}}'"}, False, "a CRLF line continuation keeps the verb on the bulk statement"),
    # pc-1340: the verb is the last verb flag of the URL's own request; quoted text, comments, a substitution and a no-space `&` cannot move it.
    ("Bash", {"command": f"curl -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}' # was curl -X PUT"}, True, "a verb in a trailing comment does not make a bulk create an update"),
    ("Bash", {"command": f"curl -X POST {SC}/bulk -H 'X-Note: -X PUT' -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}'"}, True, "a verb inside a quoted header does not make a bulk create an update"),
    ("Bash", {"command": f"curl -X POST {SC}/bulk -d '{{\"note\": \"run curl -X GET\"}}'"}, True, "a verb inside a quoted payload does not make a bulk create an update"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -d '{{\"story_ids\": [1]}}' --next -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}'"}, True, "--next starts a second request, a bulk POST"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}'"}, True, "a later -X POST on the same line wins"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -d \"$(curl -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}')\""}, True, "a bulk POST inside a double-quoted substitution"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -d $(curl -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}')"}, True, "a bulk POST inside an unquoted substitution"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -d `curl -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}'`"}, True, "a bulk POST inside a backtick substitution"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk?x=$(curl -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}')"}, True, "a bulk POST inside a substitution in the URL"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -d '{{\"story_ids\": [1]}}'&curl -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}'"}, True, "a bulk POST after a & with no whitespace"),
    ("Bash", {"command": f"curl -X PUT {SC}/bulk -d '{{\"story_ids\": [1]}}'\rcurl -X POST {SC}/bulk -d '{{\"stories\": [{{\"workflow_state_id\": 5}}]}}'"}, True, "a bulk POST after a bare carriage return"),
    ("Bash", {"command": f"curl -s -X PUT \"{SC}/bulk?a=1;b=2\" -d '{{\"story_ids\": [1]}}'"}, False, "a ; inside the bulk URL's own quotes stays an update"),
]


def check_detect(case) -> bool:
    tool_name, tool_input, expect, label = case
    got = guard.detect(tool_name, tool_input, None) is not None
    return _testlib.report(got == expect, f"detect: {label} (got {got})")


# (url tail after /stories, expected `rest` capture): a shell variable in the id slot is part of
# the path, so it must not truncate `rest` to "" (the shape of a bare create).
REST_CASES = [
    ("/$id", "/$id"),
    ("/${id}", "/${id}"),
    ("/$id/comments", "/$id/comments"),
    ("/$($s.id)/comments", "/$($s.id)/comments"),
    ("/123/comments", "/123/comments"),
    ("", ""),
    ("?archived=false", ""),
]


# (url tail after /stories, whether the write must carry visible prose). /bulk creates many
# stories at once, so it is gated like a bare create; an id-only update is not.
REQUIRES_CASES = [
    ("/bulk", True),
    ("/bulk/", True),
    ("/123", False),
    ("/123/comments", True),
    ("", True),
]


def check_requires(case) -> bool:
    tail, expect = case
    command = "curl -X POST https://api.app.shortcut.com/api/v3/stories" + tail
    got = guard.shortcut_requires_prose(command, guard.SHORTCUT_URL_RE.search(command))
    return _testlib.report(got == expect, f"requires prose: stories{tail} (got {got})")


def check_rest(case) -> bool:
    tail, expect = case
    m = guard.SHORTCUT_URL_RE.search("https://api.app.shortcut.com/api/v3/stories" + tail)
    got = m.group("rest") if m else None
    return _testlib.report(got == expect, f"rest capture: stories{tail} (got {got!r})")


def draft_prompt(text: str) -> str:
    return (
        "READ-ONLY DISPATCH\nVerify every claim.\n<<<OUTBOUND-DRAFT\n"
        + text
        + "\nOUTBOUND-DRAFT>>>\nEnd with OUTBOUND-VERDICT: PASS or OUTBOUND-VERDICT: FAIL on its own line.\n"
    )


def dispatch(n: int, text: str, subagent_type: str = "general-purpose") -> dict:
    return {
        "type": "assistant",
        "message": {"content": [{
            "type": "tool_use", "id": f"toolu_{n}", "name": "Agent",
            "input": {"prompt": draft_prompt(text), "model": "sonnet", "subagent_type": subagent_type},
        }]},
    }


def inline_result(n: int, verdict: str) -> dict:
    return {
        "type": "user",
        "toolUseResult": {"status": "completed", "agentId": f"a{n}"},
        "message": {"content": [{
            "type": "tool_result", "tool_use_id": f"toolu_{n}",
            "content": [{"type": "text", "text": f"Claim 1: CONFIRMED.\nOUTBOUND-VERDICT: {verdict}"}],
        }]},
    }


def launched_result(n: int) -> dict:
    return {
        "type": "user",
        "toolUseResult": {"isAsync": True, "status": "async_launched", "agentId": f"a{n}"},
        "message": {"content": [{
            "type": "tool_result", "tool_use_id": f"toolu_{n}",
            "content": [{"type": "text", "text": "Async agent launched successfully."}],
        }]},
    }


def handback(n: int, verdict: str) -> dict:
    body = f'<agent-message from="a{n}">\n[Subagent hand-back] The report follows:\n  Claim 1: checked.\n  OUTBOUND-VERDICT: {verdict}\n</agent-message>'
    return {"type": "attachment", "attachment": {"type": "queued_command", "prompt": body}}


def queued(n: int, verdict: str) -> dict:
    body = f'<agent-message from="a{n}">\n  OUTBOUND-VERDICT: {verdict}\n</agent-message>'
    return {"type": "queue-operation", "operation": "enqueue", "content": body}


def three_inline(text: str, verdicts=("PASS", "PASS", "PASS"), start: int = 1) -> list:
    out = []
    for i, v in enumerate(verdicts, start):
        out += [dispatch(i, text), inline_result(i, v)]
    return out


def run_hook(tool_input: dict, entries: list | None, env_extra: dict | None = None, tool_name: str = "Bash") -> int:
    with tempfile.TemporaryDirectory() as tmp:
        payload = {"tool_name": tool_name, "tool_input": tool_input, "cwd": tmp}
        if entries is not None:
            transcript = Path(tmp) / "t.jsonl"
            transcript.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
            payload["transcript_path"] = str(transcript)
        env = {k: v for k, v in os.environ.items() if k != guard.OVERRIDE_ENV}
        # Approval records land in the temp dir, never in the real ~/.claude/state.
        env["ZNG_KICKOFF_STATE_DIR"] = str(Path(tmp) / "state")
        env.update(env_extra or {})
        proc = subprocess.run(
            [sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True,
            text=True, encoding="utf-8", env=env, timeout=30,
        )
        return proc.returncode


COMMENT = {"command": f"gh pr comment 12 --body \"{CLAIM}\""}
PY_COMMENT = {"command": py(f"u.urlopen(u.Request('{SC}/12/comments', data=json.dumps({{'text': '{CLAIM}'}}).encode(), method='POST'))")}
BATCH = {"command": f"gh pr create --title \"{TITLE}\" --body \"{CLAIM}\""}

# (tool_input, transcript entries or None, env, expected exit code, label)
E2E_CASES = [
    (COMMENT, [], None, 2, "no verifiers at all blocks"),
    (COMMENT, three_inline(CLAIM), None, 0, "3 inline PASS clears"),
    (COMMENT, three_inline(CLAIM, ("PASS", "PASS")), None, 2, "2 PASS is not enough"),
    (COMMENT, three_inline(CLAIM, ("PASS", "PASS", "FAIL")), None, 2, "one FAIL blocks (unanimous)"),
    (COMMENT, three_inline(CLAIM, ("PASS", "PASS", "FAIL", "PASS")), None, 2, "re-rolling past a FAIL never clears that text"),
    (
        {"command": f"gh pr comment 12 --body \"{CLAIM.replace('skips', 'skip')}\""},
        three_inline(CLAIM), None, 2, "an edit after verification needs a new round",
    ),
    (
        {"command": f"gh pr comment 12 --body \"{CLAIM}\""},
        three_inline(f"{OTHER}\n\n{CLAIM}"), None, 0, "one verified draft can hold a batch of comments",
    ),
    (COMMENT, three_inline("  " + CLAIM.replace(" ", "\n  ", 3) + "  "), None, 0, "whitespace differences are ignored"),
    (COMMENT, three_inline(OTHER), None, 2, "verifying different text does not count"),
    (
        COMMENT,
        [dispatch(i, CLAIM, "fork") for i in (1, 2, 3)] + [inline_result(i, "PASS") for i in (1, 2, 3)],
        None, 2, "fork dispatches are not independent",
    ),
    (
        COMMENT,
        sum(([dispatch(i, CLAIM), launched_result(i)] for i in (1, 2, 3)), []) + [handback(i, "PASS") for i in (1, 2, 3)],
        None, 0, "async hand-backs clear",
    ),
    (
        COMMENT,
        sum(([dispatch(i, CLAIM), queued(i, "PASS"), launched_result(i)] for i in (1, 2, 3)), []),
        None, 0, "sync hand-back enqueued before its tool_result clears",
    ),
    (
        COMMENT,
        sum(([dispatch(i, CLAIM), launched_result(i)] for i in (1, 2, 3)), []) + [handback(1, "PASS"), handback(2, "PASS"), handback(3, "FAIL"), handback(3, "PASS")],
        None, 0, "a resumed verifier's latest report wins",
    ),
    (BATCH, three_inline(f"Title: {TITLE}\n\nBody:\n{CLAIM}"), None, 0, "one draft covers title and body"),
    (BATCH, three_inline(CLAIM), None, 2, "an unverified long title blocks"),
    ({"command": f"gh pr create --title \"WIP\" --body \"{CLAIM}\""}, three_inline(CLAIM), None, 0, "short title is skipped"),
    ({"command": f"ls\ncurl -d @body.json {SC}/12/comments"}, [], None, 2, "ls newline curl -d @file comment is denied (unreadable body)"),
    ({"command": f"curl -X POST \"{SC}/$(echo $(date))/comments\" -d \"$B\""}, [], None, 2, "nested substitution id comment POST is denied"),
    ({"command": f"curl -s \"{SC}/$(echo $(date))\" -G"}, [], None, 0, "nested substitution id GET is allowed"),
    (PY_COMMENT, [], None, 2, "python comment POST without verifiers is denied (pc-1329)"),
    (PY_COMMENT, three_inline(CLAIM), None, 0, "python comment POST clears after 3 PASS"),
    (PY_COMMENT, three_inline(OTHER), None, 2, "python comment POST of unverified text is denied"),
    ({"command": py(f"print(u.urlopen('{SC}/12').read())")}, [], None, 0, "python GET passes untouched"),
    (COMMENT, [], {guard.OVERRIDE_ENV: "1"}, 0, "bypass env"),
    (COMMENT, None, None, 0, "no transcript_path fails open"),
    ({"command": "gh pr comment 12 --body-file -"}, [], None, 2, "stdin body is unverifiable"),
    ({"command": "gh pr create --fill"}, [], None, 2, "--fill hides the text"),
    ({"command": "gh pr view 12"}, [], None, 0, "reads pass untouched"),
]


def check_e2e(case) -> bool:
    tool_input, entries, env, expect, label = case
    got = run_hook(tool_input, entries, env)
    return _testlib.report(got == expect, f"e2e: {label} (exit {got})")


def check_body_file() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        body = Path(tmp) / "pr.md"
        body.write_text("## Why\n\n" + CLAIM + "\n", encoding="utf-8")
        hit = guard.detect("PowerShell", {"command": f"gh pr create --title WIP --body-file \"{body}\""}, tmp)
        ok = hit is not None and any(CLAIM in v for v in hit.values)
    return _testlib.report(ok, "body file content is what gets checked, Windows path intact")


def check_body_file_msys() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        body = Path(tmp) / "sc.json"
        body.write_text(json.dumps({"text": CLAIM}), encoding="utf-8")
        drive = body.drive.rstrip(":").lower()
        msys_path = "/" + drive + str(body)[len(body.drive):].replace("\\", "/")
        command = f"curl -X POST {SC}/123/comments -d @{msys_path}"
        hit = guard.detect("Bash", {"command": command}, tmp)
        ok = hit is not None and any(CLAIM in v for v in hit.values)
    return _testlib.report(ok, "MSYS /c/... body file path is read on Windows")


def check_infile_trailing_punct() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        body = Path(tmp) / "sc.json"
        body.write_text(json.dumps({"text": CLAIM}), encoding="utf-8")
        ok = True
        for tail in (";", ",", ")"):
            command = (f"Invoke-RestMethod -Method Post -Uri {SC}/123/comments "
                       f"-InFile {body}{tail} \"done\"")
            try:
                hit = guard.detect("PowerShell", {"command": command}, tmp)
            except guard.Unverifiable:
                hit = None
            ok = ok and hit is not None and any(CLAIM in v for v in hit.values)
        # A path the guard cannot read stays Unverifiable, punctuation or not.
        missing = Path(tmp) / "missing.json"
        try:
            guard.detect("PowerShell", {"command": (f"Invoke-RestMethod -Method Post -Uri {SC}/123/comments "
                                                    f"-InFile {missing}; \"done\"")}, tmp)
            denied = False
        except guard.Unverifiable:
            denied = True
    return _testlib.report(ok and denied, "-InFile path drops trailing ; , ) and a missing file is still Unverifiable")


def check_mcp_e2e() -> bool:
    tool_input = {"storyPublicId": 1, "text": CLAIM}
    blocked = run_hook(tool_input, [], tool_name="mcp__shortcut__stories-create-comment") == 2
    cleared = run_hook(tool_input, three_inline(CLAIM), tool_name="mcp__shortcut__stories-create-comment") == 0
    return _testlib.report(blocked and cleared, "MCP comment blocks, then clears after 3 PASS")


def stamped(entries: list, times: list) -> list:
    """Gives each verifier dispatch (in order) a transcript timestamp, like a real session has."""
    it = iter(times)
    for e in entries:
        if e["type"] == "assistant":
            e["timestamp"] = next(it)
    return entries


def check_kickoff_approval_record() -> bool:
    """A passing kickoff.py call leaves the time its text was approved for kickoff.py's stale-ticket check."""
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp) / "state"
        env = {"ZNG_KICKOFF_STATE_DIR": str(state)}
        body = Path(tmp) / "reply.md"
        body.write_text(CLAIM + "\n", encoding="utf-8")
        cmd = {"command": f"python -I C:/Users/tecno/.claude/skills/zng-kickoff/scripts/kickoff.py comment 56709 --body-file {body.as_posix()}"}
        record = state / "approvals" / (hashlib.sha256(guard.normalize(CLAIM).encode("utf-8")).hexdigest() + ".json")
        t = ["2026-11-17T08:00:00.000Z", "2026-11-17T08:00:01.000Z", "2026-11-17T08:00:02.000Z"]
        # kickoff.py's body_key must agree with the hook's key, or every record silently stops matching.
        kick = _testlib.load_module("kick", Path(__file__).resolve().parent.parent / "skills" / "zng-kickoff" / "scripts" / "kickoff.py")
        results.append(("the hook and kickoff.py hash a text to the same key",
                        kick.body_key("  " + CLAIM + "\r\n") == hashlib.sha256(guard.normalize(CLAIM).encode("utf-8")).hexdigest()))
        results.append(("a passing post exits 0", run_hook(cmd, stamped(three_inline(CLAIM), t), env) == 0))
        results.append(("the record holds the third-latest verifier dispatch time",
                        record.is_file() and json.loads(record.read_text(encoding="utf-8")) == {"approved_at": t[0]}))
        later = ["2026-11-17T09:00:00.000Z", "2026-11-17T09:00:01.000Z", "2026-11-17T09:00:02.000Z"]
        rerun = stamped(three_inline(CLAIM, start=1), t) + stamped(three_inline(CLAIM, start=4), later)
        results.append(("a second round of the same text moves the time forward", run_hook(cmd, rerun, env) == 0
                        and json.loads(record.read_text(encoding="utf-8")) == {"approved_at": later[0]}))
        record.unlink()
        pending = stamped(three_inline(CLAIM), t) + stamped([dispatch(4, CLAIM), launched_result(4)], later[:1])
        results.append(("a fresh round still without a verdict passes on the old one and writes no record",
                        run_hook(cmd, pending, env) == 0 and not record.exists()))
        results.append(("a transcript without timestamps passes and writes no record", run_hook(cmd, three_inline(CLAIM), env) == 0 and not record.exists()))
        results.append(("a blocked post writes no record", run_hook(cmd, stamped(three_inline(CLAIM, ("PASS", "PASS", "FAIL")), t), env) == 2 and not record.exists()))
        short = Path(tmp) / "short.md"
        short.write_text("Thanks, merged.\n", encoding="utf-8")
        short_cmd = {"command": cmd["command"].replace(body.as_posix(), short.as_posix())}
        fresh = Path(tmp) / "fresh-state"
        results.append(("a text under the verified-length floor passes and writes no record",
                        run_hook(short_cmd, [], {"ZNG_KICKOFF_STATE_DIR": str(fresh)}) == 0 and not fresh.exists()))
    ok = True
    for label, passed in results:
        ok = _testlib.report(passed, f"kickoff approval record: {label}") and ok
    return ok


def check_kickoff_e2e() -> bool:
    """`kickoff.py comment|describe` read the token themselves, so the gate is the --body-file text."""
    with tempfile.TemporaryDirectory() as tmp:
        body = Path(tmp) / "reply.md"
        body.write_text(CLAIM + "\n", encoding="utf-8")
        script = "python -I C:/Users/tecno/.claude/skills/zng-kickoff/scripts/kickoff.py"
        path = body.as_posix()
        results = []
        for sub, extra in (("comment", ""), ("comment", " --parent 12345"), ("describe", "")):
            cmd = {"command": f"{script} {sub} 56709 --body-file {path}{extra}"}
            results.append((f"{sub}{extra}: unverified is blocked", run_hook(cmd, []) == 2))
            results.append((f"{sub}{extra}: 3 PASS clears", run_hook(cmd, three_inline(CLAIM)) == 0))
            results.append((f"{sub}{extra}: another text verified still blocks", run_hook(cmd, three_inline(OTHER)) == 2))
            results.append((f"{sub}{extra}: one FAIL blocks", run_hook(cmd, three_inline(CLAIM, ("PASS", "PASS", "FAIL"))) == 2))
        ps = {"command": f"python -I {script.split(' ')[-1].replace('/', chr(92))} comment 56709 --body-file '{body}'"}
        results.append(("PowerShell backslash paths: unverified is blocked", run_hook(ps, [], tool_name="PowerShell") == 2))
        results.append(("PowerShell backslash paths: 3 PASS clears", run_hook(ps, three_inline(CLAIM), tool_name="PowerShell") == 0))
        body.write_text(CLAIM.replace("skips", "skip") + "\n", encoding="utf-8")
        results.append(("an edit of the body file after verification blocks", run_hook({"command": f"{script} comment 1 --body-file {path}"}, three_inline(CLAIM)) == 2))
        results.append(("no --body-file blocks", run_hook({"command": f"{script} comment 56709"}, three_inline(CLAIM)) == 2))
        results.append(("an abbreviated flag the hook cannot read blocks", run_hook({"command": f"{script} comment 56709 --body {path}"}, three_inline(CLAIM)) == 2))
        results.append(("a missing body file blocks", run_hook({"command": f"{script} comment 56709 --body-file {tmp}/nope.md"}, []) == 2))
        results.append(("a second ungated-looking call cannot hide behind a verified one", run_hook(
            {"command": f"{script} comment 1 --body-file {path} && {script} describe 2"}, three_inline(CLAIM.replace("skips", "skip"))) == 2))
        verified = three_inline(CLAIM.replace("skips", "skip"))
        results.append(("a trailing ; after the path is not part of the path", run_hook({"command": f"{script} comment 1 --body-file {path}; echo done"}, verified) == 0))
        results.append(("--body-file=PATH form is read", run_hook({"command": f"{script} comment 1 --body-file={path}"}, []) == 2))
        results.append(("a real --body-file cannot hide an abbreviated second flag", run_hook(
            {"command": f"{script} comment 1 --body-file {path} --body {tmp}/evil.md"}, verified) == 2))
        results.append(("a relative body path is refused (the script reads it from its own cwd)", run_hook(
            {"command": f"cd {tmp}/.. && {script} comment 1 --body-file reply.md"}, verified) == 2))
        results.append(("a variable in the subcommand slot is gated", run_hook({"command": f"c=comment; {script} $c 1 --body-file {path}"}, []) == 2))
        results.append(("a variable subcommand with verified text clears", run_hook({"command": f"c=comment; {script} $c 1 --body-file {path}"}, verified) == 0))
        results.append(("bash -c wrapping is read", run_hook({"command": f"bash -c '{script} comment 1 --body-file {path}'"}, []) == 2))
        results.append(("bash -c wrapping clears with verified text", run_hook({"command": f"bash -c '{script} comment 1 --body-file {path}'"}, verified) == 0))
        results.append(("a kickoff hit does not mask a curl write in the same command", run_hook(
            {"command": f"{script} comment 1 --body-file {path} ; curl -X POST {SC}/1/comments -d '{{\"text\": \"{OTHER}\"}}'"}, verified) == 2))
        results.append(("the same command clears when both texts are verified", run_hook(
            {"command": f"{script} comment 1 --body-file {path} ; curl -X POST {SC}/1/comments -d '{{\"text\": \"{OTHER}\"}}'"},
            verified + three_inline(OTHER, start=10)) == 0))
        gh_ok = {"command": f"gh pr comment 1 --body \"{OTHER}\" && {script} comment 1 --body-file {path}"}
        results.append(("a verified gh hit does not hide an unverified kickoff call", run_hook(gh_ok, three_inline(OTHER)) == 2))
        results.append(("both clear when both texts are verified", run_hook(gh_ok, three_inline(OTHER) + three_inline(CLAIM.replace("skips", "skip"), start=10)) == 0))
        planted = Path(tmp) / "reply.md,"
        planted.write_text("A planted file with different unverified claims about the loan screen.", encoding="utf-8")
        results.append(("a glued comma reads the real name too, so a planted file cannot hide", run_hook(
            {"command": f"{script} comment 1 --body-file '{path},'"}, verified) == 2))
        results.append(("a ~ path is refused", run_hook({"command": f"{script} comment 1 --body-file ~/reply.md"}, verified) == 2))
        for label, command in (
            ("git add of the script and its test", f"git add skills/zng-kickoff/scripts/kickoff.py skills/zng-kickoff/scripts/test_kickoff.py"),
            ("a glued pipe after a read", f"{script} story|cat"),
            ("a glued semicolon after a read", f"{script} leftovers;echo hi"),
            ("--help", f"{script} --help"),
        ):
            results.append((f"{label} passes", run_hook({"command": command}, []) == 0))
        results.append(("`--` before the subcommand is still gated", run_hook({"command": f"{script} -- comment 1 --body-file {path}"}, []) == 2))
        results.append(("a glued redirect after the body path is read", run_hook({"command": f"{script} comment 1 --body-file {path}>/dev/null"}, verified) == 0))
        for label, command in (
            ("a commit message naming the command", 'git commit -m "ADD: kickoff.py comment and describe commands"'),
            ("a grep pattern naming the command", 'grep -rn "kickoff.py comment" skills'),
            ("an echo naming the command", 'echo "run kickoff.py comment 1 --body-file x.md"'),
            ("a gh PR body naming the command and a REST write", f'gh pr create --title Fix --body "see kickoff.py comment and curl -X POST {SC}/1/comments -d x"'),
        ):
            results.append((f"{label} is not a call", run_hook({"command": command}, three_inline('see kickoff.py comment and curl -X POST ' + SC + '/1/comments -d x')) == 0))
        inner = f"{script} comment 1 --body-file {path}"
        for label, command in (
            ("bash -ec", f'bash -ec "{inner}"'),
            ("eval", f'eval "{inner}"'),
            ("an echo piped into bash", f'echo "{inner}" | bash'),
            ("a command substitution assigned to a variable", f'r="$({inner})"'),
            ("a command substitution inside a commit message", f'git commit -m "$({inner})"'),
            ("a command substitution inside an echo", f'echo "$({inner})"'),
        ):
            results.append((f"{label} is gated", run_hook({"command": command}, []) == 2))
        for label, command in (
            ("bash -c with the script as a path", f"bash -c '{script.split(' ')[-1]} comment 1 --body-file {path}'"),
            ("bash -c with a statement-leading bare script", f"bash -c 'cd /c/x && ./kickoff.py comment 1 --body-file {path}'"),
            ("Start-Process -ArgumentList", f"Start-Process python -ArgumentList '{script.split(' ')[-1]} comment 1 --body-file {path}'"),
            ("a versioned interpreter", f"bash -c 'python3.12 {script.split(' ')[-1]} comment 1 --body-file {path}'"),
        ):
            results.append((f"{label} is gated", run_hook({"command": command}, []) == 2))
        results.append(("a direct script call inside an assignment substitution is gated", run_hook(
            {"command": f"r=$({script.split(' ')[-1]} comment 1 --body-file {path})"}, []) == 2))
        for label, command in (
            ("git describe with a variable", 'git -C "$R" describe --tags; gh run list'),
            ("gh issue with a variable", "gh issue $A comment 1"),
        ):
            results.append((f"{label} is not a kickoff call", run_hook({"command": command}, []) == 0))
        results.append(("a nested call clears with verified text", run_hook({"command": f'eval "{inner}"'}, verified) == 0))
        for label, command in (
            ("a heredoc commit message naming the command", "git commit -m \"$(cat <<'EOF'\nFIX: kickoff.py describe now rejects an empty body\nEOF\n)\""),
            ("a single-quoted message with backticks", "git commit -m 'FIX: kickoff.py comment now prints `id`'"),
            ("a PR body with a code span naming the command", "gh pr create --title Fix --body 'kickoff.py comment now `works`'"),
        ):
            results.append((f"{label} is prose, not a call", run_hook({"command": command}, three_inline("kickoff.py comment now `works`")) == 0))
        for label, command in (
            ("a script path held in a variable", f"K={script.split(' ')[-1]}; python $K comment 1 --body-file {path}"),
            ("a quoted variable", f'export K={script.split(" ")[-1]} && python "$K" describe 1 --body-file {path}'),
        ):
            results.append((f"{label} is gated", run_hook({"command": command}, []) == 2))
        results.append(("a $ in the body path is refused", run_hook({"command": f"{script} comment 1 --body-file {tmp}/$X.md"}, verified) == 2))
        results.append(("a later -h in another statement does not un-gate the post", run_hook(
            {"command": f"{script} comment 123 --body-file {path}; ls -h"}, []) == 2))
        results.append(("a later -h on the next line does not un-gate the post", run_hook(
            {"command": f"{script} comment 123 --body-file {path}\ndf -h"}, []) == 2))
        results.append(("--help on a gated subcommand sends nothing", run_hook({"command": f"{script} comment --help"}, []) == 0))
        results.append(("a glued redirect cannot hide the subcommand", run_hook({"command": f"{script} comment>/dev/null 1 --body-file {path}"}, []) == 2))
        results.append(("move passes untouched", run_hook({"command": f"{script} move 56709 56710 --state 500018257"}, []) == 0))
        results.append(("move by state name passes untouched", run_hook({"command": f"{script} move 56709 --state Testing"}, []) == 0))
        results.append(("story read passes untouched", run_hook({"command": f"{script} story 56709"}, []) == 0))
        # create: the title and the body file must sit inside ONE verified draft.
        body.write_text(CLAIM + "\n", encoding="utf-8")
        both = f"Title: {TITLE}\n\n{CLAIM}"
        create = f'{script} create --title "{TITLE}" --body-file {path} --owner josipmui --label fe --relates 56709'
        results.append(("create: unverified is blocked", run_hook({"command": create}, []) == 2))
        results.append(("create: title and body in one verified draft clears", run_hook({"command": create}, three_inline(both)) == 0))
        results.append(("create: the body verified alone does not cover the title", run_hook({"command": create}, three_inline(CLAIM)) == 2))
        results.append(("create: title and body in two separate verified drafts is blocked", run_hook(
            {"command": create}, three_inline(TITLE) + three_inline(CLAIM, start=10)) == 2))
        results.append(("create: one FAIL on the shared draft blocks", run_hook({"command": create}, three_inline(both, ("PASS", "PASS", "FAIL"))) == 2))
        results.append(("create: a different title than the verified one blocks", run_hook(
            {"command": create.replace(TITLE, TITLE + " now")}, three_inline(both)) == 2))
        results.append(("create: a short title is still checked against the draft", run_hook(
            {"command": f'{script} create --title "WIP" --body-file {path}'}, three_inline(CLAIM)) == 2))
        results.append(("create: a short title inside the verified draft clears", run_hook(
            {"command": f'{script} create --title "WIP" --body-file {path}'}, three_inline(f"WIP\n\n{CLAIM}")) == 0))
        results.append(("create: --title=VALUE form is read", run_hook(
            {"command": f'{script} create --title="{TITLE}" --body-file {path}'}, three_inline(both)) == 0))
        results.append(("create: no --title blocks", run_hook({"command": f"{script} create --body-file {path}"}, three_inline(both)) == 2))
        results.append(("create: no --body-file blocks", run_hook({"command": f'{script} create --title "{TITLE}"'}, three_inline(both)) == 2))
        results.append(("create: an abbreviated --title blocks", run_hook(
            {"command": f'{script} create --ti "{TITLE}" --body-file {path}'}, three_inline(both)) == 2))
        results.append(("create: a short title in a variable is not found in the draft", run_hook(
            {"command": f"T=x; {script} create --title $T --body-file {path}"}, three_inline(both)) == 2))
        results.append(("create: a relative body path is refused", run_hook(
            {"command": f'{script} create --title "{TITLE}" --body-file reply.md'}, three_inline(both)) == 2))
        for label, command, tool in (
            ("a trailing variable that could override --title", f'A="--title EVIL"; {create} $A', "Bash"),
            ("a trailing array expansion", f'A=(--title EVIL); {create} "${{A[@]}}"', "Bash"),
            ("a trailing substitution", f'{create} $(echo --title EVIL)', "Bash"),
            ("a PowerShell splat in the subcommand slot", f"$a=@('create','--title','EVIL','--body-file','{path}'); python -I {script.split(' ')[-1]} @a", "PowerShell"),
            ("a PowerShell splat after the flags", f"{create} @extra", "PowerShell"),
        ):
            results.append((f"create: {label} is blocked even with the real text verified", run_hook({"command": command}, three_inline(both), tool_name=tool) == 2))
        evil = f'{create} --label ";" --title EVIL --body-file {tmp}/evil.md'
        for sep in (";", "&&", "|", "&"):
            results.append((f"create: a quoted {sep} cannot hide a later --title from the hook", run_hook(
                {"command": evil.replace('";"', f'"{sep}"')}, three_inline(both)) == 2))
        for label, command in (
            ("a quoted ; then a variable that holds flags", f'A="--title EVIL --body-file {tmp}/evil.md"; {create} --label ";" $A'),
            ("a quoted ; then a substitution", f'{create} --label ";" $(echo --title EVIL --body-file {tmp}/evil.md)'),
            ("a quoted > skips nothing", f'A="--title EVIL --body-file {tmp}/evil.md"; {create} --label ">" $A'),
            ("a quoted 2> skips nothing", f'A="--title EVIL --body-file {tmp}/evil.md"; {create} --label "2>" $A'),
            ("a brace expansion that adds flags", f'{create} {{--title,EVIL}} {{--body-file,{tmp}/evil.md}}'),
            ("a glob in an argument", f'{create} --label x* --body-file {tmp}/e*.md'),
            ("a flag name split by a backslash-newline", f'{create} --ti\\\ntle EVIL --body-fi\\\nle {tmp}/evil.md'),
        ):
            results.append((f"create: {label} is blocked even with the real text verified", run_hook({"command": command}, three_inline(both)) == 2))
        results.append(("create: a backslash-newline between flags is still read and clears", run_hook(
            {"command": f'{script} create \\\n  --title "{TITLE}" \\\n  --body-file {path}'}, three_inline(both)) == 0))
        results.append(("create: a trailing real statement after the call still clears", run_hook(
            {"command": f'{create}; echo done $HOME'}, three_inline(both)) == 0))
        ps_script = f"python -I {script.split(' ')[-1]}"
        for label, command in (
            ("a flag name spliced with empty quotes", f'{ps_script} create --title "{TITLE}" --body-file {path} --ti""tle EVIL'),
            ("a body flag spliced with empty quotes", f"{ps_script} create --title \"{TITLE}\" --body-file {path} --body-fi''le {tmp}/evil.md"),
            ("a parenthesised expression that builds a flag", f"{ps_script} create --title \"{TITLE}\" --body-file {path} ('--ti'+'tle') EVIL"),
        ):
            results.append((f"PowerShell create: {label} is blocked even with the real text verified", run_hook(
                {"command": command}, three_inline(both), tool_name="PowerShell") == 2))
        results.append(("PowerShell comment: a parenthesised flag is blocked", run_hook(
            {"command": f"{ps_script} comment 1 --body-file {path} ('--body'+'-file') {tmp}/evil.md"}, three_inline(CLAIM), tool_name="PowerShell") == 2))
        for label, command in (
            ("a boolean flag before a pipe on a read", f"{script} feed --show-answered | head -5"),
            ("a boolean flag before && on a read", f"{script} feed --show-answered && echo ok"),
            ("git diff naming the script before a flag and a pipe", "git diff HEAD -- a/kickoff.py b/other.py --stat | head"),
        ):
            results.append((f"{label} is not denied", run_hook({"command": command}, []) == 0))
        for title in ("Why does it fail?", "[FE] Fix x"):
            results.append((f"create: --title=\"{title}\" (the = form) with a glob character clears", run_hook(
                {"command": f'{script} create --title="{title}" --body-file {path}'}, three_inline(f"{title}\n\n{CLAIM}")) == 0))
        for label, command, tool in (
            ("a redirect where the title value should be", f"{script} create --title 2>&1 '{TITLE}' --body-file {path}", "Bash"),
            ("a /dev/null redirect as the title", f"{script} create --title >/dev/null {TITLE} --body-file {path}", "Bash"),
            ("a brace expansion as the title", f"{script} create --body-file {path} --title {{{TITLE},--body-file,{tmp}/evil.md}}", "Bash"),
            ("a stop-parsing token as the title", f"{ps_script} create --title --% {TITLE} --body-file {path}", "PowerShell"),
            ("a splat as the title", f"{ps_script} create --body-file {path} --title @a", "PowerShell"),
            ("a doubled apostrophe that PowerShell reads as a quote", f"{ps_script} create --title 'Validate biller'' EVIL ''x' --body-file {path}", "PowerShell"),
        ):
            results.append((f"create: {label} is blocked even with the real text verified", run_hook(
                {"command": command}, three_inline(f"{TITLE}\n\n{CLAIM}\n2>&1 >/dev/null --% @a Validate biller' EVIL 'x"), tool_name=tool) == 2))
        results.append(("create: a title starting with ( clears in both forms", all(run_hook(
            {"command": f'{script} create {form} --body-file {path}'}, three_inline(f"(WIP) Fix biller\n\n{CLAIM}")) == 0
            for form in ('--title "(WIP) Fix biller"', '--title="(WIP) Fix biller"'))))
        results.append(("create --help | head sends nothing", run_hook({"command": f"{script} create --help | head"}, []) == 0))
        results.append(("comment -h | head sends nothing", run_hook({"command": f"{script} comment -h | head"}, []) == 0))
        results.append(("comment: a < input redirect with a variable clears", run_hook(
            {"command": f"{script} comment 1 --body-file {path} < $IN"}, three_inline(CLAIM)) == 0))
        results.append(("comment: a quoted ; cannot hide a later --body-file", run_hook(
            {"command": f'{script} comment 1 --body-file {path} --parent ";" --body-file {tmp}/evil.md'}, three_inline(CLAIM)) == 2))
        results.append(("create: a $ in a double-quoted title is not verified as literal text", run_hook(
            {"command": f'{script} create --title "Fix $HOME path" --body-file {path}'}, three_inline(f"Fix $HOME path\n\n{CLAIM}")) == 2))
        results.append(("create: an @ in the title value is fine", run_hook(
            {"command": f'{script} create --title "@josipmui check this" --body-file {path}'}, three_inline(f"@josipmui check this\n\n{CLAIM}")) == 0))
        for label, command, tool in (
            ("a bash redirect to /dev/null", f"{script} comment 1 --body-file {path} 2>&1 >/dev/null", "Bash"),
            ("a bash redirect to a variable", f"{script} comment 1 --body-file {path} > $LOG", "Bash"),
            ("a PowerShell redirect", f"python -I {script.split(' ')[-1]} comment 1 --body-file {path} 2>$null", "PowerShell"),
            ("a PowerShell spaced redirect", f"python -I {script.split(' ')[-1]} comment 1 --body-file {path} *> $null", "PowerShell"),
            ("a variable story id", f"{script} describe $id --body-file {path}", "Bash"),
        ):
            results.append((f"comment/describe still clear with {label}", run_hook({"command": command}, three_inline(CLAIM), tool_name=tool) == 0))
        results.append(("create --help sends nothing", run_hook({"command": f"{script} create --help"}, []) == 0))
        # A UTF-16 body file (PowerShell 5.1 redirect) must be refused, not crash the hook open.
        utf16 = Path(tmp) / "utf16.md"
        utf16.write_text(CLAIM, encoding="utf-16")
        results.append(("a non-UTF-8 body file is refused", run_hook({"command": f"{script} comment 1 --body-file {utf16.as_posix()}"}, three_inline(CLAIM)) == 2))
        results.append(("a non-UTF-8 body file cannot un-gate a chained unverified post", run_hook(
            {"command": f"{script} comment 1 --body-file {utf16.as_posix()}; {script} comment 2 --body-file {path}"}, []) == 2))
        # rg -c / git grep -c count matches; only a shell's or interpreter's -c runs its argument.
        for label, command in (
            ("rg -c naming the command", 'rg -c "kickoff.py comment" skills'),
            ("git grep -c naming the command", 'git grep -c "kickoff.py comment 1 --body-file x.md" -- skills'),
            ("grep -n with a plain word after the script", "grep -n pattern skills/zng-kickoff/scripts/kickoff.py skills"),
        ):
            results.append((f"{label} is not a call", run_hook({"command": command}, []) == 0))
        results.append(("bash -lc still runs its string", run_hook({"command": f"bash -lc '{script} comment 1 --body-file {path}'"}, []) == 2))
        # A variable script with a variable subcommand could be a prose post.
        results.append(("a variable script with a variable subcommand is gated", run_hook(
            {"command": f'K={script.split(" ")[-1]}; python -I $K "$SUB" 1 --body-file {path}'}, []) == 2))
        # A literal subcommand that is run but unknown is gated, so a new prose subcommand cannot pass ungated.
        results.append(("an unknown subcommand that is run is gated", run_hook({"command": f"{script} newprose 1 --body-file {path}"}, []) == 2))
        results.append(("an unknown subcommand run as a bare path is gated", run_hook({"command": f"./kickoff.py newprose 1 --body-file {path}"}, []) == 2))
        bare = script.split(" ")[-1]
        for label, command in (
            ("time", f"time {bare} newprose 1"),
            ("env", f"env X=1 {bare} newprose"),
            ("sudo", f"sudo {bare} newprose"),
            ("xargs", f"xargs {bare} newprose"),
            ("nohup", f"nohup {bare} newprose &"),
            ("a then branch", f"if true; then {bare} newprose; fi"),
            ("a leading assignment", f"FOO=1 {bare} newprose"),
        ):
            results.append((f"an unknown subcommand behind {label} is gated", run_hook({"command": command}, []) == 2))
        results.append(("a variable script run on its own is gated", run_hook({"command": f"K={bare}; $K comment 1 --body-file {tmp}/nope.md"}, []) == 2))
        for label, command in (
            ("a glued ; after a reader", f"git stash; python3 {bare} newprose 1"),
            ("a glued ; after ls", f"ls {bare}; python3 {bare} newprose"),
            ("find -exec", f"find . -maxdepth 0 -exec python3 {bare} newprose 1 ';'"),
            ("vim -c", f"vim -c '!python3 {bare} newprose 1'"),
            ("a variable script with an unknown word", f"K={bare}; python $K newprose 1"),
            ("a bare variable script with an unknown word", f"K={bare}; $K newprose 1"),
        ):
            results.append((f"an unknown subcommand: {label} is gated", run_hook({"command": command}, []) == 2))
        for label, command in (
            ("ruff on the script and a dir", f"ruff check {bare} tests"),
            ("git log naming the script", f"git log -- {bare} HEAD"),
            ("a variable script with a prose-free read", f"K={bare}; python $K story 1"),
        ):
            results.append((f"{label} passes", run_hook({"command": command}, []) == 0))
        for label, command in (
            ("time before a variable script", f"K={bare}; time $K comment 1 --body-file {tmp}/nope.md"),
            ("env before a variable script", f"K={bare}; env $K comment 1 --body-file {tmp}/nope.md"),
            ("xargs before a variable script", f"K={bare}; echo 1 | xargs $K comment --body-file {tmp}/nope.md"),
        ):
            results.append((f"{label} is gated", run_hook({"command": command}, []) == 2))
        results.append(("a NUL in the body path is refused, not a crash", run_hook(
            {"command": f"{script} comment 1 --body-file {tmp}/a\x00b"}, []) == 2))
        results.append(("a prose-free read behind time passes", run_hook({"command": f"time {bare} story 1"}, []) == 0))
        for label, command in (
            ("script -c", f"script -c 'python {bare} comment 1 --body-file {tmp}/nope.md' /dev/null"),
            ("flock -c", f"flock l -c 'python {bare} comment 1 --body-file {tmp}/nope.md'"),
        ):
            results.append((f"{label} runs its string, so it is gated", run_hook({"command": command}, []) == 2))
        results.append(("an su word before rg -c is still a reader", run_hook({"command": 'rg su -c "kickoff.py comment" skills'}, []) == 0))
        kick_src = (Path(__file__).resolve().parent.parent / "skills" / "zng-kickoff" / "scripts" / "kickoff.py").read_text(encoding="utf-8")
        real_subs = set(re.findall(r"sub\.add_parser\('([\w-]+)'", kick_src))
        known = guard.KICKOFF_PROSE_COMMANDS | guard.KICKOFF_PROSE_FREE_COMMANDS
        results.append(("every kickoff.py subcommand is classified as prose or prose-free", bool(real_subs) and real_subs <= known))
        results.append(("the prose-free list names only real subcommands", guard.KICKOFF_PROSE_FREE_COMMANDS <= real_subs))
        for free in sorted(guard.KICKOFF_PROSE_FREE_COMMANDS):
            results.append((f"prose-free {free} passes", run_hook({"command": f"{script} {free} 1"}, []) == 0))
        results.append(("create: a second create cannot hide behind a verified one", run_hook(
            {"command": f'{create} && {script} create --title "{TITLE}" --body-file {tmp}/nope.md'}, three_inline(both)) == 2))
        # pc-1410 item 1: a script held in a variable and run inside a nested shell string.
        run_var = f"K='python {bare}'"
        for label, command in (
            ("bash -c", f'{run_var}; bash -c "$K comment 1 --body-file {path}"'),
            ("sh -c", f"{run_var}; sh -c '$K comment 1 --body-file {path}'"),
            ("eval", f'{run_var}; eval "$K comment 1 --body-file {path}"'),
            ("bash -c with braces", f'{run_var}; bash -c "${{K}} describe 1 --body-file {path}"'),
        ):
            results.append((f"a variable script inside {label} is gated", run_hook({"command": command}, []) == 2))
        results.append(("a variable script inside bash -c clears with verified text", run_hook(
            {"command": f'{run_var}; bash -c "$K comment 1 --body-file {path}"'}, three_inline(CLAIM)) == 0))
        results.append(("a variable script inside bash -c with a prose-free read passes", run_hook(
            {"command": f'{run_var}; bash -c "$K story 1"'}, []) == 0))
        results.append(("a variable script only echoed passes", run_hook(
            {"command": f'{run_var}; echo "$K comment 1 --body-file {path}"'}, []) == 0))
        # pc-1410 item 2: argparse prints help for -h/--help anywhere before `--`, so nothing is sent.
        for label, command in (
            ("--help after the story id", f"{script} comment 1 --help"),
            ("-h after the story id", f"{script} describe 1 -h"),
            ("--help after the body file", f"{script} comment 1 --body-file {path} --help"),
        ):
            results.append((f"{label} sends nothing", run_hook({"command": command}, []) == 0))
        results.append(("--help after a bare -- is a value, so it stays gated", run_hook(
            {"command": f"{script} comment 1 --body-file {path} -- --help"}, []) == 2))
        # pc-1410 item 3: a heredoc that only feeds text to `cat` inside a substitution is prose.
        results.append(("a cat heredoc naming the call inside a commit message is prose", run_hook(
            {"command": f"git commit -m \"$(cat <<'EOF'\npython {bare} comment 1 --body-file {path}\nEOF\n)\""}, []) == 0))
        results.append(("a cat heredoc fed to bash still runs the call", run_hook(
            {"command": f"cat <<'EOF' | bash\npython {bare} comment 1 --body-file {path}\nEOF"}, []) == 2))
        results.append(("an unquoted cat heredoc runs the $(...) call in its body", run_hook(
            {"command": f"cat <<EOF\n$(python {bare} comment 1 --body-file {path})\nEOF"}, []) == 2))
    ok = True
    for label, passed in results:
        ok = _testlib.report(passed, f"kickoff e2e: {label}") and ok
    return ok


def main() -> int:
    fails = _testlib.run_cases(DETECT_CASES, check_detect)
    if not check_kickoff_e2e():
        fails.append("kickoff e2e")
    if not check_kickoff_approval_record():
        fails.append("kickoff approval record")
    fails += _testlib.run_cases(REST_CASES, check_rest)
    fails += _testlib.run_cases(REQUIRES_CASES, check_requires)
    fails += _testlib.run_cases(E2E_CASES, check_e2e)
    if not check_body_file():
        fails.append("body file")
    if not check_body_file_msys():
        fails.append("body file msys")
    if not check_infile_trailing_punct():
        fails.append("infile trailing punctuation")
    if not check_mcp_e2e():
        fails.append("mcp e2e")
    return _testlib.summarize(fails)


if __name__ == "__main__":
    sys.exit(main())
