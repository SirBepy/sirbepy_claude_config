"""State + fetch helper for /zng-kickoff. Run with `python -I`; it sets its own UTF-8 stdout.

Subcommands:
  leftovers                         unpushed commits, dirty files and todo claims per ZNG repo, then
                                    the unsent drafts every chat in the project left
  drafts                            just the unsent-drafts part of leftovers
  feed [--days N] [--show-answered] fetch Shortcut activity newer than the last run, print tickets
                                    with activity after their handled mark. A teammate comment settled by a later
                                    state move (RESOLVED) is hidden and recorded as a handled mark; --show-answered
                                    lists the hidden ones with the reason
  handle <story_id>... [--note T]   mark tickets handled; they resurface only on newer activity
  answered <story_id>... --channel C [--note T]
                                    handled, plus record that the dev answered outside Shortcut (C: slack,
                                    call, in-person, ...). Copied drafts that name the ticket do this on their own.
  todos                             per-repo counts, plus todos that are new or changed since triage
  todo-verdict <repo> <file> <urgent|not-urgent> [--reason T]
  tickets                           pickable unstarted FE tickets, minus dismissed-and-unchanged ones
  ticket-dismiss <story_id>... --reason T
  ticket-undismiss <story_id>...    undo a dismissal (state file only, no network)
  sentry-disposition <issue_id>:<count>... --disposition D [--reason T]
                                    record a Sentry disposition (D: fixed, wont-fix, blocked-upstream, noise) with
                                    the event count seen now; Invoke-SentryTriage.ps1 hides the issue until it
                                    regresses or its count jumps past that count
  mine --state NAME                 read-only: the dev's own stories in one workflow state, oldest update first;
                                    warns on stderr when the search stopped at 500 with more on offer
  eligible                          read-only: the dev's pickable stories (Backlog / To Do, not blocked, not BE-only) with
                                    repo, priority, bucket and QA-bounce flags, then counts by repo and bucket
  story <story_id>...               read-only: print each ticket with named state, owners, requester,
                                    epic, links, description and every comment with its id, parent id (for
                                    a reply), author and date
  comment <story_id> --body-file P [--reply-to <comment_id> | --parent <comment_id>] [--approved-at ISO]
                                    post P (UTF-8, sent as is) as a comment; prints the new comment id.
                                    --reply-to names the comment being answered and posts under its thread
                                    root; a top-level post warns on stderr when the newest comment (not the
                                    dev's) is a question or a thread reply
  describe <story_id> --body-file P [--approved-at ISO]
                                    replace the description with P; prints the story id and updated_at
                                    comment, describe and create (per --relates story) refuse, exit 1, when anyone but the
                                    dev commented, moved or re-described the story after the text was approved.
                                    The approval time is the outbound-verify hook's record for the text;
                                    --approved-at (never a future time) only fills in when there is no record,
                                    and must be the real verification time. Otherwise verify again.
  move <story_id>... --state <id|exact name>
                                    set the workflow state; prints old -> new per story
  create --title T --body-file P [--owner MENTION] [--state <id|exact name>] [--epic ID]
         [--type feature|bug|chore] [--label NAME]... [--relates STORY_ID]...
                                    create a story in the ZNG ENG team (default state To Do, type feature);
                                    prints the new id and its app URL, then links each --relates
  The token is read inside the script. comment, describe and create are gated by the outbound-verify hook.
  create and describe are transport only: invoke /ticket first (skills/ticket/SKILL.md); a ticket body
  never holds an "Ask" section, an open question, or a "confirm X / ask Y before building" line.

State lives in ~/.claude/state/zng-kickoff/ (gitignored, machine-local).
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

PROJECTS = 'C:/Users/tecno/Desktop/Projects'
REPOS = ['zng-app', 'zng-admin', 'zng-api', 'zng-biller']
# The env override lets the hook tests point the approval records at a temp dir.
STATE_DIR = os.environ.get('ZNG_KICKOFF_STATE_DIR') or os.path.expanduser('~/.claude/state/zng-kickoff')
ENV_PATH = os.path.expanduser('~/.claude/.env')
# Identity and state ids: ~/.claude/refs/shortcut-api.md
DEV_UUID = '699c76fe-9076-4424-ba22-2bb3534f417e'
DEV_MENTION = 'josipmui'
# Pinned in skills/ticket/shortcut.md ("Pinned identity and defaults").
ENG_TEAM_ID = '6880fd7c-2327-429c-9483-f1490a6cfed3'
ENG_TODO_STATE_ID = 500018254
PICKUP_OWNERS = [DEV_MENTION, 'peter']
# Also the eligible set: `eligible` searches `is:unstarted`, so it can only ever hold these two names.
UNSTARTED_STATES = ('Backlog', 'To Do')
OFF_PLATE_STATES = {'Complete', "Won't do", 'Ready for deploy'}
TICKET_MAX_AGE_DAYS = 90
FEED_KEEP_DAYS = 30
FEED_MAX_PAGES = 60
DIRTY_LIST_CAP = 20
# `title:FE` is a fuzzy substring match (it also hits "feedback"), so names are re-checked locally.
DRAFTS_MAX_LISTED = 25
# Shortcut ids are 5 digits; a 4-digit run in a topic is far more likely a year or a count.
TICKET_ID = re.compile(r'(?<![\w-])(?:sc-?)?(\d{5,})(?!\w)', re.I)
ZNG_DRAFT = re.compile(r'\bsc-?\d{5,}\b|zng', re.I)
FE_TITLE = re.compile(r'\bFE\b|(?i:\bWeb App\b|\bFrontend\b)')
API = 'https://api.app.shortcut.com/api/v3'


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def iso(t):
    return t.strftime('%Y-%m-%dT%H:%M:%S.000Z')


def load(name, default):
    path = os.path.join(STATE_DIR, name)
    if not os.path.exists(path):
        return default
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def save(name, data):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = os.path.join(STATE_DIR, name + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, os.path.join(STATE_DIR, name))


def unquote(v):
    # A quoted .env value (SHORTCUT_API_TOKEN="...") would otherwise be sent with the quotes and 401.
    if len(v) >= 2 and v[0] == v[-1] and v[0] in '"\'':
        return v[1:-1]
    return v


def env():
    vals = {}
    with open(ENV_PATH, 'rb') as f:
        for line in f.read().decode('utf-8-sig').splitlines():
            if '=' in line:
                k, v = line.split('=', 1)
                vals[k.strip().lstrip('\ufeff')] = unquote(v.strip())
    return vals


def api_get(path_or_url, token):
    url = path_or_url if path_or_url.startswith('http') else API + path_or_url
    req = urllib.request.Request(url, headers={'Shortcut-Token': token})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def state_names(token):
    names = {}
    for w in api_get('/workflows', token):
        for s in w['states']:
            names[s['id']] = s['name'].strip()
    return names


def member_names(token):
    return {m['id']: m['profile'].get('mention_name') for m in api_get('/members', token)}


def live_comments(story):
    return sorted((c for c in story.get('comments') or [] if not c.get('deleted')), key=lambda c: c.get('created_at') or '')


def git_try(repo, *args):
    """(ok, text): text is stdout on success and trimmed stderr on failure."""
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, encoding='utf-8', errors='replace')
    return (True, r.stdout.strip()) if r.returncode == 0 else (False, r.stderr.strip()[:200])


# The subcommands live in sibling modules that read shared state and helpers as `kickoff.<name>` at
# call time, so tests patch that one module and every subcommand sees it. `python -I` leaves the
# script's folder off sys.path, and a run as __main__ must answer to `import kickoff` as itself, or
# the siblings would load a second copy of this file with its own state.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.modules.setdefault('kickoff', sys.modules[__name__])
from kickoff_drafts import cmd_leftovers, cmd_drafts  # noqa: E402
from kickoff_feed import cmd_feed, cmd_handle  # noqa: E402
from kickoff_todos import cmd_todos, cmd_todo_verdict  # noqa: E402
from kickoff_tickets import (cmd_tickets, cmd_mine, cmd_eligible, cmd_ticket_dismiss,  # noqa: E402
                             cmd_ticket_undismiss, cmd_sentry_disposition)
import kickoff_tickets  # noqa: E402
from kickoff_story import cmd_story  # noqa: E402
from kickoff_writes import cmd_comment, cmd_describe, cmd_move, cmd_create  # noqa: E402


def utf8_stdout(stream):
    # `python -I` ignores PYTHONIOENCODING, and a piped Windows stdout is cp1250 here, so one
    # arrow or emoji in a comment or ticket title would crash the whole run mid-print.
    stream.reconfigure(encoding='utf-8', errors='replace')


def main():
    utf8_stdout(sys.stdout)
    p = argparse.ArgumentParser(allow_abbrev=False)
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('leftovers').set_defaults(fn=cmd_leftovers)
    sub.add_parser('drafts').set_defaults(fn=cmd_drafts)
    f = sub.add_parser('feed')
    f.add_argument('--days', type=int, default=3, help='first-run lookback only')
    f.add_argument('--show-answered', action='store_true')
    f.set_defaults(fn=cmd_feed)
    h = sub.add_parser('handle')
    h.add_argument('story_ids', nargs='+')
    h.add_argument('--note')
    h.set_defaults(fn=cmd_handle)
    a = sub.add_parser('answered')
    a.add_argument('story_ids', nargs='+')
    a.add_argument('--channel', required=True)
    a.add_argument('--note')
    a.set_defaults(fn=cmd_handle)
    sub.add_parser('todos').set_defaults(fn=cmd_todos)
    v = sub.add_parser('todo-verdict')
    v.add_argument('repo', choices=REPOS)
    v.add_argument('file', help='todo filename, or its numeric id')
    v.add_argument('verdict', choices=['urgent', 'not-urgent'])
    v.add_argument('--reason')
    v.set_defaults(fn=cmd_todo_verdict)
    sub.add_parser('tickets').set_defaults(fn=cmd_tickets)
    sub.add_parser('eligible').set_defaults(fn=cmd_eligible)
    mi = sub.add_parser('mine')
    mi.add_argument('--state', required=True, help='exact workflow state name, e.g. "In Progress"')
    mi.set_defaults(fn=cmd_mine)
    st = sub.add_parser('story')
    st.add_argument('story_ids', nargs='+')
    st.set_defaults(fn=cmd_story)
    approved_help = 'ISO time the text was verified; used only when the hook left no approval record for it'
    # allow_abbrev=False: the outbound hook only sees the exact `--body-file`, so `--body` must not alias it.
    c = sub.add_parser('comment', allow_abbrev=False)
    c.add_argument('story_id')
    c.add_argument('--body-file', required=True)
    c.add_argument('--parent', help='id of the thread root to reply under (prefer --reply-to)')
    c.add_argument('--reply-to', help='id of the comment this answers; the script finds its thread root')
    c.add_argument('--approved-at', help=approved_help)
    c.set_defaults(fn=cmd_comment)
    de = sub.add_parser('describe', allow_abbrev=False)
    de.add_argument('story_id')
    de.add_argument('--body-file', required=True)
    de.add_argument('--approved-at', help=approved_help)
    de.set_defaults(fn=cmd_describe)
    mv = sub.add_parser('move', allow_abbrev=False)
    mv.add_argument('story_ids', nargs='+')
    mv.add_argument('--state', required=True, help='workflow state id or exact state name')
    mv.set_defaults(fn=cmd_move)
    cr = sub.add_parser('create', allow_abbrev=False)
    cr.add_argument('--title', required=True)
    cr.add_argument('--body-file', required=True)
    cr.add_argument('--owner', help='mention name, e.g. josipmui')
    cr.add_argument('--state', help='workflow state id or exact state name (default: ENG To Do)')
    cr.add_argument('--epic', help='epic id')
    cr.add_argument('--type', choices=['feature', 'bug', 'chore'], default='feature')
    cr.add_argument('--label', action='append', default=[], help='label name, repeatable')
    cr.add_argument('--relates', action='append', default=[], help='story id to link with "relates to", repeatable')
    cr.add_argument('--approved-at', help=approved_help)
    cr.set_defaults(fn=cmd_create)
    d =sub.add_parser('ticket-dismiss')
    d.add_argument('story_ids', nargs='+')
    d.add_argument('--reason', required=True)
    d.set_defaults(fn=cmd_ticket_dismiss)
    ud = sub.add_parser('ticket-undismiss')
    ud.add_argument('story_ids', nargs='+')
    ud.set_defaults(fn=cmd_ticket_undismiss)
    sd = sub.add_parser('sentry-disposition')
    sd.add_argument('issues', nargs='+', help='<numeric issue id>:<event count now>')
    sd.add_argument('--disposition', required=True, choices=kickoff_tickets.SENTRY_DISPOSITIONS)
    sd.add_argument('--reason')
    sd.set_defaults(fn=cmd_sentry_disposition)
    args = p.parse_args()
    args.fn(args)


if __name__ == '__main__':
    main()
