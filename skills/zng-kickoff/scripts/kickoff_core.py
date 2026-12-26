"""Shared state and helpers for the kickoff.py subcommand modules. They read these as `kickoff_core.<name>`
at call time, so a test patches this one module and every subcommand sees it."""
import datetime as dt
import json
import os
import re
import subprocess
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
