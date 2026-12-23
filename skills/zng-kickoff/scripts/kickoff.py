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
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time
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


def git_try(repo, *args):
    """(ok, text): text is stdout on success and trimmed stderr on failure."""
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, encoding='utf-8', errors='replace')
    return (True, r.stdout.strip()) if r.returncode == 0 else (False, r.stderr.strip()[:200])


# ---------------------------------------------------------------- leftovers

def cmd_leftovers(_):
    for name in REPOS:
        repo = f'{PROJECTS}/{name}'
        if not os.path.isdir(repo):
            print(f'== {name}: missing')
            continue
        fetched, fetch_err = git_try(repo, 'fetch', '--quiet')
        _, branch = git_try(repo, 'rev-parse', '--abbrev-ref', 'HEAD')
        has_upstream, _ = git_try(repo, 'rev-parse', '--verify', '--quiet', '@{u}')
        ok, status = git_try(repo, 'status', '--porcelain')
        dirty = [l for l in status.splitlines() if l.strip()] if ok else []
        claims = sorted(os.listdir(f'{repo}/.claude/todos/.claims')) if os.path.isdir(f'{repo}/.claude/todos/.claims') else []
        print(f'== {name} ({branch}): {len(dirty)} dirty, {len(claims)} claims')
        if not fetched:
            print(f'   fetch failed, remote state may be stale: {fetch_err}')
        if not ok:
            print(f'   status failed: {status}')
        for line in dirty[:DIRTY_LIST_CAP]:
            print(f'   dirty {line}')
        if len(dirty) > DIRTY_LIST_CAP:
            print(f'   ... {len(dirty) - DIRTY_LIST_CAP} more dirty')
        if has_upstream:
            ok, unpushed = git_try(repo, 'log', '--oneline', '@{u}..HEAD')
            if not ok:
                print(f'   unpushed check failed: {unpushed}')
            for line in unpushed.splitlines() if ok else []:
                print(f'   unpushed {line}')
        else:
            # Without an upstream, "not on any remote" is the closest honest meaning of unpushed.
            ok, count = git_try(repo, 'rev-list', '--count', 'HEAD', '--not', '--remotes')
            print(f'   no upstream, {count} local commits not on any remote' if ok else '   no upstream')
        for c in claims:
            print(f'   claim {c}')
    print()
    cmd_drafts(_)


# ---------------------------------------------------------------- drafts

def drafts_dir():
    # Conductor's own rule (settings/paths.rs): a non-empty CC_DATA_DIR replaces %APPDATA%\claude-conductor.
    base = os.environ.get('CC_DATA_DIR') or os.path.join(os.environ.get('APPDATA', ''), 'claude-conductor')
    return os.path.join(base, 'message-drafts')


def draft_ticket_ids(text):
    return set(TICKET_ID.findall(text))


def is_open_draft(d):
    # Copied and archived are the app's "dealt with" states; a card whose every variant Claude posted is done too.
    if d.get('state', 'needs-you') != 'needs-you':
        return False
    variants = [v for v in d.get('variants', []) if isinstance(v, dict)]
    return not (variants and all(v.get('sent') for v in variants))


def open_zng_drafts(handled=None):
    """(drafts, note). One store file per Conductor project and the file name is an opaque id, so a
    store counts as ZNG's when any of its drafts names an sc-id or zng. Never reads draft bodies."""
    path = drafts_dir()
    if not os.path.isdir(path):
        return [], f'no drafts store at {path}'
    found, skipped = [], 0
    for name in sorted(os.listdir(path)):
        if not name.endswith('.json'):
            continue
        try:
            with open(os.path.join(path, name), encoding='utf-8') as f:
                store = json.load(f)
            raw = [d for d in store['drafts'] if isinstance(d, dict) and isinstance(d.get('topic'), str)]
        except (OSError, ValueError, KeyError, TypeError):
            skipped += 1
            continue
        if not any(ZNG_DRAFT.search(d['topic'] + str(d.get('brief', ''))) for d in raw):
            continue
        for d in raw:
            ids = draft_ticket_ids(d['topic'])
            # Handled/answered after the draft was last touched means its ticket was dealt with another way.
            if handled and ids and all(handled.get(i, {}).get('at', '') >= str(d.get('updated_at', '')) for i in ids):
                continue
            if is_open_draft(d):
                found.append({'topic': d['topic'], 'origin': ' '.join(str(d.get('origin_label', '')).split())[:60],
                              'updated': str(d.get('updated_at', ''))})
    found.sort(key=lambda d: d['updated'], reverse=True)
    return found, (f'{skipped} store file(s) unreadable or in an unknown format' if skipped else '')


def draft_body_ids(d):
    """Ticket ids named in the draft's message text (not its topic), for every variant's current version."""
    ids = set()
    for v in d.get('variants', []):
        if not isinstance(v, dict):
            continue
        versions = [x for x in v.get('versions', []) if isinstance(x, dict)]
        current = [x for x in versions if str(x.get('n')) == str(v.get('current'))] or versions
        for x in current:
            ids |= draft_ticket_ids(str(x.get('body', '')))
    return ids


def is_dealt_with_draft(d):
    # `copied` is set when the dev presses Copy in the Drafts panel, i.e. the message left for Slack/Shortcut.
    variants = [v for v in d.get('variants', []) if isinstance(v, dict)]
    return d.get('state') == 'copied' or (bool(variants) and all(v.get('sent') for v in variants))


def answered_by_drafts():
    """{ticket_id: latest updated_at} over dealt-with ZNG drafts whose message text names the ticket.
    A topic often lacks the id ('Biller Groups: how to test everything' answered sc-56468), so the body is read."""
    path = drafts_dir()
    out = {}
    if not os.path.isdir(path):
        return out
    for name in os.listdir(path):
        if not name.endswith('.json'):
            continue
        try:
            with open(os.path.join(path, name), encoding='utf-8') as f:
                raw = [d for d in json.load(f)['drafts'] if isinstance(d, dict) and isinstance(d.get('topic'), str)]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not any(ZNG_DRAFT.search(d['topic'] + str(d.get('brief', ''))) for d in raw):
            continue
        for d in raw:
            if not is_dealt_with_draft(d):
                continue
            for tid in draft_body_ids(d) | draft_ticket_ids(d['topic']):
                out[tid] = max(out.get(tid, ''), str(d.get('updated_at', '')))
    return out


def when(updated):
    return updated[:16].replace('T', ' ')


def cmd_drafts(_):
    found, note = open_zng_drafts(load('feed.json', {}).get('handled'))
    print(f'== unsent drafts (all chats in the project): {len(found)}')
    if note:
        print(f'   {note}')
    for d in found[:DRAFTS_MAX_LISTED]:
        print(f"   draft {when(d['updated'])} | {d['topic']} | from: {d['origin']}")
    if len(found) > DRAFTS_MAX_LISTED:
        print(f'   ... {len(found) - DRAFTS_MAX_LISTED} older drafts')


# ---------------------------------------------------------------- feed

# The trimmed header set can get `401 profile_invalid` for a valid cookie; the full browser set
# (same shape as zng-app's /shortcut-priorities Step 0) is the fallback before the cookie is called dead.
BROWSER_HEADERS = {
    'origin': 'https://app.shortcut.com',
    'referer': 'https://app.shortcut.com/zirtue/',
    'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
    'clubhouse-page': 'stories', 'shortcut-action-context': 'stories',
}


def fetch_page(before, cookie, org, ws, full=False):
    headers = {'accept': '*/*', 'content-type': 'application/json; charset=UTF-8',
               'tenant-organization2': org, 'tenant-workspace2': ws,
               'x-requested-with': 'XMLHttpRequest', 'cookie': cookie}
    if full:
        headers.update(BROWSER_HEADERS)
    req = urllib.request.Request(
        'https://app.shortcut.com/backend/api/private/permission/activity',
        data=json.dumps({'before': before}).encode(), headers=headers, method='POST')
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def fetch_page_auth(before, cookie, org, ws, mode):
    """Trimmed headers first; the first 401/403 retries once with the full set, and a success
    keeps the full set (mode['full']) for the remaining pages."""
    try:
        return fetch_page(before, cookie, org, ws, mode['full'])
    except urllib.error.HTTPError as e:
        if e.code not in (401, 403) or mode['full']:
            raise
    mode['full'] = True
    return fetch_page(before, cookie, org, ws, True)


def collect_events(fetch, events, stop_at, before, max_pages=FEED_MAX_PAGES):
    """Pages backwards from `before` into `events`. Returns (fetched, reached, resume_before):
    reached is False when the page cap ended the walk before it got down to `stop_at`, so older
    events remain, and resume_before is the cursor the next run continues from (None once reached)."""
    fetched = 0
    for _ in range(max_pages):
        page = fetch(before)
        data = page.get('data', [])
        for e in data:
            events[e['id']] = e
        fetched += len(data)
        start = page.get('start')
        if not start or start <= stop_at:
            return fetched, True, None
        before = start
    return fetched, False, before


def story_of(e):
    for a in e.get('actions', []):
        if a.get('entity_type') == 'story':
            return a.get('id'), a.get('name')
    for r in e.get('references', []):
        if r.get('entity_type') == 'story':
            return r.get('id'), r.get('name')
    if isinstance(e.get('primary_id'), int):
        return e['primary_id'], None
    return None, None


def aggregate_tickets(events):
    """Per-ticket activity from feed events. Dev-authored events never count as activity."""
    tickets = {}
    for e in events:
        sid_, name = story_of(e)
        if sid_ is None:
            continue
        t = tickets.setdefault(str(sid_), {'name': name, 'reasons': set(), 'last': '', 'comments': [], 'states': [], 'moves': [], 'dev_comment': ''})
        t['name'] = t['name'] or name
        t['reasons'].update(r.get('reason') for r in (e.get('reasons') or []))
        if e.get('member_id') != DEV_UUID:
            t['last'] = max(t['last'], e.get('changed_at') or '')
        for a in e.get('actions', []):
            if a.get('entity_type') == 'story-comment' and a.get('action') == 'create' and e.get('member_id') == DEV_UUID:
                t['dev_comment'] = max(t['dev_comment'], e.get('changed_at') or '')
            if a.get('entity_type') == 'story-comment' and a.get('action') == 'create' and e.get('member_id') != DEV_UUID:
                t['comments'].append((e.get('changed_at'), e.get('actor_name'), DEV_UUID in (a.get('mention_ids') or []),
                                      (a.get('text') or '')[:200].replace('\n', ' ')))
            ws_change = (a.get('changes') or {}).get('workflow_state_id')
            if a.get('entity_type') == 'story' and ws_change:
                t['states'].append((e.get('changed_at'), e.get('actor_name'), ws_change.get('new')))
                # `moves` keeps who moved it, so a move by the dev can resolve a comment on its own.
                t['moves'].append((e.get('changed_at') or '', e.get('actor_name'), ws_change.get('new'), e.get('member_id') == DEV_UUID))
    return tickets


def is_noise_only(t):
    return not t['comments'] and t['reasons'] <= {'follower', 'group-assignment-added', 'group-assignment-removed'}


# Moves back to the start of the pipeline by someone else reopen the ticket instead of resolving the comment.
REOPEN_STATE_NAMES = {'Backlog', 'To Do', 'In Progress'}
REOPEN_STATE_IDS = {500018253, ENG_TODO_STATE_ID, 500018255}


def resolving_move(t, names):
    """The newest state move after the ticket's latest teammate comment that settles it, or None (newest, so
    the feed can tell nothing newer than the settling move is left to read).
    A move by the dev always settles it (they acted on the ticket). A teammate's move settles it only when
    the commenter made it and it does not send the ticket back to Backlog / To Do / In Progress; someone
    else's move (QA, automation) says nothing about the question. A teammate bounce after the settling move
    reopens it. `names` maps state id -> name (may lack the id)."""
    if not t['comments']:
        return None
    # No slack after the comment: QA approves with a comment and a move to Ready for deploy seconds apart
    # (sc-56846, 56739), and that move is the resolution. A QA bounce moves back to To Do, which never settles it.
    commenter = max(t['comments'])
    floor = parse_ts(commenter[0])
    found, reopened = None, ''
    for at, who, new, by_dev in sorted(t['moves'], key=lambda m: m[0]):
        if not at or parse_ts(at) <= floor:
            continue
        back = names.get(new) in REOPEN_STATE_NAMES or new in REOPEN_STATE_IDS
        if by_dev or (who == commenter[1] and not back):
            found = (at, who, new)
        elif not by_dev and back:
            reopened = at
    return found if found and found[0] > reopened else None


def moved_text(moved, names):
    at, who, new = moved
    return f"resolved by {who}'s move to {names.get(new) or 'state ' + str(new)} on {at[:10]}"


def safe_state_names(vals):
    """State id -> name for the resolution check; {} when the API token is missing or the call fails."""
    token = vals.get('SHORTCUT_API_TOKEN')
    if not token:
        return {}
    try:
        return state_names(token)
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return {}


def cmd_feed(args):
    vals = env()
    sid = vals.get('SHORTCUT_SID', '')
    cookie = sid if sid.startswith('sid=') else 'sid=' + sid
    org, ws = vals.get('SHORTCUT_TENANT_ORG'), vals.get('SHORTCUT_TENANT_WS')
    feed = load('feed.json', {'high_water': None, 'events': {}, 'handled': {}})
    stop_at = feed['high_water'] or iso(now_utc() - dt.timedelta(days=args.days))
    # The endpoint 400s on a future `before`, so seed a few minutes in the past.
    before = iso(now_utc() - dt.timedelta(minutes=5))
    # A capped walk stores where it stopped; the next run continues below that point instead of
    # re-walking the same newest pages and hitting the cap again. The events above the cursor are
    # already cached, so the walk that finally reaches `stop_at` leaves nothing missing.
    before = feed.get('resume_before') or before
    mode = {'full': False}
    try:
        fetched, reached, resume_before = collect_events(lambda b: fetch_page_auth(b, cookie, org, ws, mode), feed['events'], stop_at, before)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors='replace')[:300]
        if e.code in (401, 403):
            print('SHORTCUT_SID is dead. Refresh it per the zng-app /shortcut-priorities "Auth" (DevTools > activity request > Copy as cURL > sid=).')
        else:
            print(f'HTTP {e.code}: {body}')
        sys.exit(1)
    feed['resume_before'] = resume_before
    if reached:
        feed['high_water'] = max((e.get('changed_at') or '' for e in feed['events'].values()), default=feed['high_water'])
    else:
        # Advancing the mark past the unfetched gap would hide those events for good.
        print(f'WARNING: hit the {FEED_MAX_PAGES}-page cap before reaching {stop_at}; high water not advanced, run feed again to continue from {resume_before}.')
    keep_after = iso(now_utc() - dt.timedelta(days=FEED_KEEP_DAYS))
    feed['events'] = {k: e for k, e in feed['events'].items() if (e.get('changed_at') or '') >= keep_after}
    save('feed.json', feed)

    tickets = aggregate_tickets(feed['events'].values())
    print(f'fetched {fetched} events, cache holds {len(feed["events"])}, high water {feed["high_water"]}')
    by_ticket = {}
    for d in open_zng_drafts(feed['handled'])[0]:
        for tid in draft_ticket_ids(d['topic']):
            by_ticket.setdefault(tid, []).append(d)
    open_count, answered_hidden, moved_hidden = 0, [], []
    by_draft = answered_by_drafts()
    names = safe_state_names(vals)
    for sid_, t in sorted(tickets.items(), key=lambda x: x[1]['last'], reverse=True):
        if not t['last']:
            continue
        mark = feed['handled'].get(sid_)
        if mark and mark['at'] >= t['last']:
            continue
        if is_noise_only(t):
            continue
        # Answered outside Shortcut: a copied draft naming the ticket, written after the last activity by someone else.
        if by_draft.get(sid_, '') > t['last']:
            answered_hidden.append((sid_, t['name'], by_draft[sid_]))
            continue
        last = max(t['comments']) if t['comments'] else None
        awaiting = last is not None and last[0] > t['dev_comment']
        # A later state move settles a comment: the ticket was worked, tested or parked after it.
        moved = resolving_move(t, names) if awaiting else None
        # A draft written after the move is a reply to something newer, so the ticket stays listed with it.
        fresh_draft = any(d['updated'] > moved[0] for d in by_ticket.get(sid_, [])) if moved else False
        if moved and t['last'] <= moved[0] and not fresh_draft:
            moved_hidden.append((sid_, t['name'], last, moved, names))
            # Recorded as a handled mark at the move's time, so the unsent-drafts list drops this ticket's older
            # drafts too and a later teammate event resurfaces it like any other handled ticket.
            feed['handled'][sid_] = {'at': moved[0], 'note': moved_text(moved, names), 'resolved_via': 'state move'}
            continue
        open_count += 1
        since = f" (handled {mark['at'][:10]}, new activity since)" if mark else ''
        print(f"\n#{sid_} {t['name']} | reasons={sorted(r for r in t['reasons'] if r)} | last={t['last']}{since}")
        for d in by_ticket.get(sid_, []):
            print(f"   DRAFT EXISTS: post it, do not redraft | {when(d['updated'])} | {d['topic']} | from: {d['origin']}")
        if moved:
            print(f"   RESOLVED: last comment {last[0][:10]} from {last[1]}; {moved_text(moved, names)}")
        elif awaiting:
            print(f"   UNANSWERED: last comment {last[0][:10]} from {last[1]}; checked: no dev comment on the ticket since, "
                  f"no handled/answered mark, no copied draft naming it, no state move since")
        for c in sorted(t['comments'])[-4:]:
            print(f"   C {c[0][:16]} {c[1]}{' @dev' if c[2] else ''}: {c[3]}")
        for s in t['states'][-2:]:
            print(f'   S {s[0][:16]} {s[1]} -> state {s[2]}')
    print(f'\n{open_count} tickets with unhandled activity')
    if answered_hidden:
        print(f'({len(answered_hidden)} more hidden: answered via a copied draft; --show-answered lists them)')
        if args.show_answered:
            for sid_, name, at in answered_hidden:
                print(f'   #{sid_} {name} | draft copied {when(at)}')
    if moved_hidden:
        save('feed.json', feed)
        print(f'({len(moved_hidden)} more hidden: the comment was settled by a later state move; --show-answered lists them)')
        if args.show_answered:
            for sid_, name, last, moved, names in moved_hidden:
                print(f'   #{sid_} {name} | comment {last[0][:10]} from {last[1]}; {moved_text(moved, names)}')


def cmd_handle(args):
    feed = load('feed.json', {'high_water': None, 'events': {}, 'handled': {}})
    channel = getattr(args, 'channel', None)
    for sid_ in args.story_ids:
        mark = {'at': iso(now_utc()), 'note': args.note or ''}
        if channel:
            mark['answered_via'] = channel
        feed['handled'][str(sid_)] = mark
    save('feed.json', feed)
    print(f'{"answered via " + channel if channel else "handled"}: {", ".join(args.story_ids)}')


# ---------------------------------------------------------------- todos

def todo_files():
    for name in REPOS:
        for path in sorted(glob.glob(f'{PROJECTS}/{name}/.claude/todos/*.md')):
            base = os.path.basename(path)
            if base == 'PLAN.md':
                continue
            yield name, base, path


def title_of(text):
    for line in text.splitlines():
        if line.startswith('# '):
            return line[2:].strip()
    return '(no title)'


def cmd_todos(_):
    cache = load('todos.json', {})
    counts, fresh, urgent = {}, [], []
    present = set()
    for repo, base, path in todo_files():
        with open(path, 'rb') as f:
            raw = f.read()
        text = raw.decode('utf-8', errors='replace')
        key = f'{repo}/{base}'
        present.add(key)
        digest = hashlib.sha1(raw).hexdigest()[:12]
        c = counts.setdefault(repo, {'total': 0, 'not-urgent': 0, 'urgent': 0, 'to-triage': 0})
        c['total'] += 1
        hit = cache.get(key)
        if hit and hit['hash'] == digest:
            c[hit['verdict']] += 1
            if hit['verdict'] == 'urgent':
                urgent.append((key, title_of(text), hit.get('reason', '')))
        else:
            c['to-triage'] += 1
            fresh.append((key, title_of(text), path, 'changed' if hit else 'new'))
    # Only a repo whose todos dir is on disk can prove an entry archived; a repo moved or
    # unmounted for a moment keeps its verdicts instead of being re-triaged from scratch.
    readable = {name for name in REPOS if os.path.isdir(f'{PROJECTS}/{name}/.claude/todos')}
    for gone in set(cache) - present:
        if gone.split('/', 1)[0] in readable:
            del cache[gone]
    save('todos.json', cache)
    for repo, c in counts.items():
        print(f"{repo}: {c['total']} todos | {c['not-urgent']} not urgent | {c['urgent']} urgent | {c['to-triage']} to triage")
    for key, title, reason in urgent:
        print(f'URGENT {key}: {title} ({reason})')
    for key, title, path, why in fresh:
        print(f'TRIAGE ({why}) {key}: {title}\n   {path}')


def cmd_todo_verdict(args):
    path = f'{PROJECTS}/{args.repo}/.claude/todos/{args.file}'
    if not os.path.exists(path):
        matches = glob.glob(f'{PROJECTS}/{args.repo}/.claude/todos/{args.file}-*.md')
        if len(matches) != 1:
            print(f'no unique todo for {args.repo}/{args.file}: {matches}')
            sys.exit(1)
        path = matches[0]
    with open(path, 'rb') as f:
        digest = hashlib.sha1(f.read()).hexdigest()[:12]
    cache = load('todos.json', {})
    key = f'{args.repo}/{os.path.basename(path)}'
    cache[key] = {'hash': digest, 'verdict': args.verdict, 'reason': args.reason or '', 'at': iso(now_utc())}
    save('todos.json', cache)
    print(f'{key} -> {args.verdict}')


# ---------------------------------------------------------------- tickets

def search_capped(token, query, cap=100):
    """(hits, truncated): truncated when the walk stopped at `cap` with a next page still on offer."""
    url = f'{API}/search/stories?' + urllib.parse.urlencode({'query': query, 'page_size': 25})
    out = []
    while url and len(out) < cap:
        r = api_get(url, token)
        out += r['data']
        url = ('https://api.app.shortcut.com' + r['next']) if r.get('next') else None
    return out, bool(url)


def search(token, query, cap=100):
    return search_capped(token, query, cap)[0]


def warn_if_truncated(truncated, cap):
    if truncated:
        print(f'WARNING: the search stopped at {cap} stories and Shortcut has more, so this list is incomplete.', file=sys.stderr)


def cmd_tickets(_):
    token = env()['SHORTCUT_API_TOKEN']
    states, members = state_names(token), member_names(token)
    cutoff = (now_utc() - dt.timedelta(days=TICKET_MAX_AGE_DAYS)).strftime('%Y-%m-%d')
    queries = [f'owner:{o} !is:archived is:unstarted' for o in PICKUP_OWNERS]
    queries += [f'title:{t} !is:archived is:unstarted created:{cutoff}..*' for t in ('FE', '"Web App"', 'Frontend')]
    seen, owner_hits = {}, set()
    for i, q in enumerate(queries):
        try:
            for s in search(token, q):
                seen[s['id']] = s
                if i < len(PICKUP_OWNERS):
                    owner_hits.add(s['id'])
        except urllib.error.HTTPError as e:
            print(f'query failed ({e.code}): {q}')
    dismissed = load('tickets.json', {})
    shown = hidden = 0
    for s in sorted(seen.values(), key=lambda s: s['created_at'], reverse=True):
        if states.get(s['workflow_state_id']) not in UNSTARTED_STATES or s['created_at'][:10] < cutoff:
            continue
        owners = [members.get(o) for o in s['owner_ids']]
        name = s['name']
        if 'Implement BE' in name or name.startswith('BE:'):
            continue
        if s['id'] not in owner_hits and not FE_TITLE.search(name):
            continue
        d = dismissed.get(str(s['id']))
        if d and s['updated_at'] <= d['updated_at']:
            hidden += 1
            continue
        shown += 1
        flag = ' (updated since dismissed)' if d else ''
        print(f"{s['created_at'][:10]} #{s['id']} {states.get(s['workflow_state_id'])} owners={','.join(o or '?' for o in owners) or '-'} est={s.get('estimate')} | {name}{flag}")
    print(f'{shown} to review, {hidden} hidden as dismissed and unchanged')


def cmd_mine(args):
    """Read-only: the dev's own stories in one workflow state, oldest update first."""
    token = env()['SHORTCUT_API_TOKEN']
    states = state_names(token)
    wanted = args.state.strip()
    if wanted not in states.values():
        fail(f'no workflow state named {wanted!r}. Known names: {", ".join(sorted(set(states.values())))}')
    # state: is a fuzzy server-side filter, so the state name and owner are re-checked locally.
    found, truncated = search_capped(token, f'owner:{DEV_MENTION} !is:archived state:"{wanted}"', cap=500)
    warn_if_truncated(truncated, 500)
    hits = [s for s in found if states.get(s['workflow_state_id']) == wanted and DEV_UUID in s['owner_ids']]
    for s in sorted(hits, key=lambda s: s['updated_at']):
        print(f"#{s['id']} {s['updated_at'][:10]} | {s['name']}")
    print(f'{len(hits)} stories owned by {DEV_MENTION} in {wanted}')


# ---------------------------------------------------------------- eligible

# Custom field ids from GET /custom-fields (2026-11-25). The search payload carries the value names inline.
FIELD_PRIORITY = '6260361c-cc5f-475f-9758-ea5b740e5b81'
FIELD_SKILL_SET = '6216069e-0b41-45b7-8f1f-7d5e8b9b5983'
FIELD_TECH_AREA = '6216069e-ae53-4892-a4f2-d9cc796f1484'
TECH_AREA_REPO = {'Web App': 'zng-app', 'Admin Portal': 'zng-admin', 'Biller Portal': 'zng-biller', 'Database': 'zng-api'}
TESTING_STATE_ID = 500018257
DONE_STATE_IDS = {500018258, 500019415}
# Testing -> Ready for deploy is QA passing (a "started" state in refs/shortcut-api.md, so not in DONE_STATE_IDS).
NOT_A_BOUNCE_STATE_IDS = DONE_STATE_IDS | {TESTING_STATE_ID, 500018659}
ELIGIBLE_STATES = UNSTARTED_STATES
# One /history call per eligible row: capped and paced so a big backlog cannot hammer the API.
HISTORY_MAX_CALLS = 40
HISTORY_PAUSE_S = 0.25
# Airion's priority notes (2026-11-24) as keyword buckets, first hit wins. A guess from the title and area:
# the triage reader corrects it from the ticket text.
BUCKETS = [
    ('events', r'amplitude|\bevents?\b|analytics'),
    ('Partner/Biller Enablement', r'biller|partner|\bsales\b|enable'),
    ('Revenue & Funnel', r'lender|funnel|why zirtue|accept|\bfund|onboarding|sign.?up|landing'),
    ('notifications', r'notification|\bemail|\bsms\b|\bpush\b'),
    ('repayment UX', r'repay'),
]


def custom_field(story, field_id):
    return next((f.get('value') or '' for f in story.get('custom_fields') or [] if f.get('field_id') == field_id), '')


def repo_of(story):
    area = TECH_AREA_REPO.get(custom_field(story, FIELD_TECH_AREA).strip())
    if area:
        return area
    name = story['name'].lower()
    if re.search(r'\bAP:|admin portal|zng-admin', story['name'], re.I):
        return 'zng-admin'
    if re.search(r'biller|partner portal', name):
        return 'zng-biller'
    return 'zng-app' if FE_TITLE.search(story['name']) else 'unknown'


def bucket_of(story):
    text = f"{story['name']} {custom_field(story, FIELD_TECH_AREA)}".lower()
    for label, pattern in BUCKETS:
        if re.search(pattern, text):
            return label
    if story.get('story_type') == 'bug':
        return 'HP bugs' if custom_field(story, FIELD_PRIORITY) in ('Highest', 'High') else 'MP/LP bugs'
    return 'other'


def exclusion_of(story):
    """Why a story is not pickable now, or None."""
    if story.get('blocked') or story.get('blocker'):
        return 'blocked'
    for link in story.get('story_links') or []:
        # A link without its blocker's state fails open: a wrong "blocked" would hide a workable ticket.
        blocker_state = link.get('subject_workflow_state_id')
        if (link.get('verb') == 'blocks' and link.get('object_id') == story['id']
                and blocker_state is not None and blocker_state not in DONE_STATE_IDS):
            return 'blocked'
    be_title = 'Implement BE' in story['name'] or story['name'].startswith('BE:')
    if be_title or custom_field(story, FIELD_SKILL_SET) == 'Backend' or repo_of(story) == 'zng-api':
        return 'BE-only'
    return None


def bounced_at(history):
    """Date of the latest move out of Testing to anything but done or Ready for deploy (a QA bounce), else ''."""
    found = ''
    for e in history if isinstance(history, list) else []:
        for a in e.get('actions') or []:
            ch = (a.get('changes') or {}).get('workflow_state_id')
            if a.get('entity_type') == 'story' and ch and ch.get('old') == TESTING_STATE_ID and ch.get('new') not in NOT_A_BOUNCE_STATE_IDS:
                found = max(found, (e.get('changed_at') or '')[:10])
    return found


# Comment wording that says the ticket cannot be built yet; a heuristic flag only, never an exclusion.
BLOCKED_HINT = re.compile(
    r"\bblocked\b|\bwaiting (?:on|for)\b|\b(?:no|not|doesn'?t|does not|don'?t) (?:\w+ ){0,4}(?:exists?|implemented|built|available|ready)\b"
    r"|\bnot (?:yet )?(?:implemented|built|available|ready)\b|\bon hold\b", re.I)
BLOCKED_HINT_COMMENTS = 3


def blocked_hint(comments):
    """'date: snippet' of the newest of the last few comments that reads as blocked, else ''."""
    for c in reversed(comments[-BLOCKED_HINT_COMMENTS:]):
        m = BLOCKED_HINT.search(c.get('text') or '')
        if m:
            text = ' '.join((c.get('text') or '').split())
            return f"{(c.get('created_at') or '')[:10]}: {text[max(0, m.start() - 30):m.end() + 50]}"
    return ''


def cmd_eligible(_):
    """Read-only: the dev's pickable stories (Backlog / To Do, not blocked, not BE-only), counted by repo and bucket."""
    token = env()['SHORTCUT_API_TOKEN']
    states, members = state_names(token), member_names(token)
    found, truncated = search_capped(token, f'owner:{DEV_MENTION} !is:archived is:unstarted', cap=500)
    warn_if_truncated(truncated, 500)
    hits = [s for s in found if DEV_UUID in s['owner_ids'] and states.get(s['workflow_state_id']) in ELIGIBLE_STATES]
    rows, excluded, history_calls, unchecked = [], {}, 0, 0
    for s in sorted(hits, key=lambda s: s['updated_at'], reverse=True):
        why = exclusion_of(s)
        if why:
            excluded.setdefault(why, []).append(s['id'])
            continue
        bounce = ''
        if history_calls >= HISTORY_MAX_CALLS:
            unchecked += 1
        else:
            if history_calls:
                time.sleep(HISTORY_PAUSE_S)
            history_calls += 1
            try:
                bounce = bounced_at(api_get(f"/stories/{s['id']}/history", token))
            except (urllib.error.HTTPError, OSError):
                pass
        comments = sorted((c for c in s.get('comments') or [] if not c.get('deleted')), key=lambda c: c.get('created_at') or '')
        last = comments[-1] if comments else None
        waiting = last and last.get('author_id') != DEV_UUID
        rows.append({'id': s['id'], 'repo': repo_of(s), 'bucket': bucket_of(s), 'bounce': bounce})
        flags = []
        if bounce:
            flags.append(f'QA-bounced {bounce}')
        if waiting:
            flags.append(f"last comment from {members.get(last.get('author_id')) or '?'} {(last.get('created_at') or '')[:10]}")
        hint = blocked_hint(comments)
        if hint:
            flags.append(f'MAYBE BLOCKED, read before picking ({hint})')
        print(f"#{s['id']} {states[s['workflow_state_id']]} | {rows[-1]['repo']} | prio={custom_field(s, FIELD_PRIORITY) or '-'} | "
              f"{rows[-1]['bucket']} | {s.get('story_type')} | {'; '.join(flags) or '-'} | {s['name']}")
    print(f'\n{len(rows)} eligible (mine, {"/".join(ELIGIBLE_STATES)}, not blocked, not BE-only)')
    for label, key in (('by repo', 'repo'), ('by bucket', 'bucket')):
        tally = {}
        for r in rows:
            tally[r[key]] = tally.get(r[key], 0) + 1
        print(f'{label}: ' + (', '.join(f'{k} {v}' for k, v in sorted(tally.items())) or '-'))
    print(f"QA-bounced among them: {sum(1 for r in rows if r['bounce'])}")
    if unchecked:
        print(f'bounce check skipped for the {unchecked} oldest-updated stories (history capped at {HISTORY_MAX_CALLS} calls): the count above is a floor')
    for why, ids in sorted(excluded.items()):
        print(f"excluded {why}: {len(ids)} (" + ', '.join(f'#{i}' for i in ids) + ')')
    print('buckets are keyword guesses from the title and area; the reader corrects them from the ticket text')


def cmd_ticket_dismiss(args):
    token = env()['SHORTCUT_API_TOKEN']
    dismissed = load('tickets.json', {})
    for sid_ in args.story_ids:
        s = api_get(f'/stories/{sid_}', token)
        dismissed[str(sid_)] = {'updated_at': s['updated_at'], 'reason': args.reason, 'at': iso(now_utc())}
    save('tickets.json', dismissed)
    print(f'dismissed: {", ".join(args.story_ids)} ({args.reason})')


def cmd_ticket_undismiss(args):
    # State file only: undoing a mistaken dismissal must not need the token or the network.
    dismissed = load('tickets.json', {})
    for sid_ in args.story_ids:
        if dismissed.pop(str(sid_), None) is None:
            print(f'not dismissed: {sid_}')
        else:
            print(f'undismissed: {sid_}')
    save('tickets.json', dismissed)


SENTRY_DISPOSITIONS = ('fixed', 'wont-fix', 'blocked-upstream', 'noise')


def cmd_sentry_disposition(args):
    # Same file Invoke-SentryTriage.ps1 reads (scripts/SentryState.ps1, Get-SentryDispositionPath).
    store = load('sentry.json', {})
    for pair in args.issues:
        issue_id, sep, count = pair.partition(':')
        if not sep or not issue_id.isdigit() or not count.isdigit():
            sys.exit(f'bad issue spec {pair!r}: expected <numeric issue id>:<event count now>')
        store[issue_id] = {'disposition': args.disposition, 'count': int(count),
                           'reason': args.reason or '', 'at': iso(now_utc())}
    save('sentry.json', store)
    print(f'sentry disposition {args.disposition}: {", ".join(args.issues)}')


# ---------------------------------------------------------------- story

STORY_DESC_MAX = 1500
STORY_COMMENT_MAX = 1200


def clip(text, cap):
    text = (text or '').strip()
    return text if len(text) <= cap else text[:cap] + f' ...[+{len(text) - cap} chars]'


def indent(text):
    return '\n'.join('      ' + l for l in text.splitlines()) or '      -'


def epic_name(token, epic_id):
    if not epic_id:
        return '-'
    try:
        return f"{api_get(f'/epics/{epic_id}', token).get('name', '?')} (epic {epic_id})"
    except urllib.error.HTTPError:
        return f'epic {epic_id}'


def print_story(s, states, members, epic):
    who = lambda ids: ', '.join(members.get(i) or '?' for i in ids) or '-'
    print(f"#{s['id']} {s['name']}")
    print(f"   state: {states.get(s['workflow_state_id'], s['workflow_state_id'])} | owners: {who(s.get('owner_ids') or [])} | "
          f"requester: {members.get(s.get('requested_by_id')) or '?'} | est: {s.get('estimate')}")
    print(f"   epic: {epic} | created {(s.get('created_at') or '')[:10]} | updated {(s.get('updated_at') or '')[:10]}")
    print(f"   blocked: {bool(s.get('blocked'))} | blocker: {bool(s.get('blocker'))}")
    for l in s.get('story_links') or []:
        print(f"   link: #{l.get('subject_id')} {l.get('verb')} #{l.get('object_id')}")
    print('   description:')
    print(indent(clip(s.get('description'), STORY_DESC_MAX)))
    comments = sorted((c for c in s.get('comments') or [] if not c.get('deleted')), key=lambda c: c.get('created_at') or '')
    print(f'   comments: {len(comments)}')
    for c in comments:
        ref = f"{c['id']} " if c.get('id') else ''
        if c.get('parent_id'):
            ref += f"(reply to {c['parent_id']}) "
        print(f"   C {ref}{(c.get('created_at') or '')[:16].replace('T', ' ')} {members.get(c.get('author_id')) or '?'}:")
        print(indent(clip(c.get('text'), STORY_COMMENT_MAX)))


def cmd_story(args):
    bad = [i for i in args.story_ids if not i.isdigit()]
    if bad:
        print(f'story ids are digits only, got: {", ".join(bad)}')
        sys.exit(1)
    token = env()['SHORTCUT_API_TOKEN']
    states, members = state_names(token), member_names(token)
    failed = False
    for sid_ in args.story_ids:
        try:
            s = api_get(f'/stories/{sid_}', token)
        except urllib.error.HTTPError as e:
            print(f'#{sid_}: HTTP {e.code}')
            failed = True
            continue
        print_story(s, states, members, epic_name(token, s.get('epic_id')))
        print()
    if failed:
        sys.exit(1)


# ---------------------------------------------------------------- writes

# The token is read here, never by Claude: a permission rule denies Claude reading ~/.claude/.env.
# `comment`, `describe` and `create` send prose, so hooks/outbound-verify-guard.py gates them on the
# --body-file content (and, for `create`, the --title) matching a 3/3-verified draft; `move` carries no prose and passes.

def api_write(method, path, token, payload):
    req = urllib.request.Request(
        API + path, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'), method=method,
        headers={'Shortcut-Token': token, 'Content-Type': 'application/json; charset=utf-8'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def fail(msg):
    print(msg)
    sys.exit(1)


def require_digits(ids, what='story ids'):
    # isdigit() also accepts characters like a superscript two, which int() then rejects.
    bad = [i for i in ids if not (str(i).isascii() and str(i).isdecimal())]
    if bad:
        fail(f'{what} are digits only, got: {", ".join(bad)}')


def read_body(path):
    # utf-8-sig matches how the outbound hook reads the same file, so the text sent is the text verified.
    try:
        with open(path, encoding='utf-8-sig') as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        fail(f'cannot read the body file {path}: {e}')
    if not text.strip():
        fail(f'the body file {path} is empty')
    return text


def write_or_fail(method, path, token, payload):
    try:
        return api_write(method, path, token, payload)
    except urllib.error.HTTPError as e:
        fail(f'{method} {path}: HTTP {e.code}: {e.read().decode(errors="replace")[:300]}')
    except OSError as e:
        # A timeout can land after Shortcut accepted the write, so a blind retry may duplicate it.
        fail(f'{method} {path}: no answer ({e}); check the story before retrying, the write may have gone through')


# ---------------------------------------------------------------- stale-text guard

# Approved text goes stale when someone else comments or moves the ticket after the verifiers read it
# (2026-11-17: a "merged, ready to test" comment was posted after the tester had already tested and
# commented). The outbound-verify hook records when it passed the text, keyed by the text's hash;
# a post is refused when anyone but the dev touched the ticket after that moment.

def body_key(text):
    return hashlib.sha256(' '.join(text.split()).encode('utf-8')).hexdigest()


def parse_ts(s):
    t = dt.datetime.fromisoformat(s.strip().replace('Z', '+00:00'))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def approval_time(text, flag):
    """When the text was approved: the hook's record for it, else --approved-at (a hook that failed
    open, was bypassed, or skipped a text under 25 characters leaves no record)."""
    try:
        raw = (load(f'approvals/{body_key(text)}.json', None) or {}).get('approved_at') or flag
    except (OSError, ValueError):
        raw = flag
    if not raw:
        fail('no record of when this text was approved (the outbound-verify hook writes one when it passes the text). '
             'Pass --approved-at <ISO time> with the moment the text was verified, or verify it again; nothing posted.')
    try:
        approved = parse_ts(raw)
    except ValueError:
        fail(f'--approved-at {raw!r} is not an ISO time, nothing posted')
    if approved > now_utc():
        fail(f'--approved-at {raw} is in the future; it must be the real time the text was verified, nothing posted')
    return approved


def newer_activity(story, history, approved, members, states):
    """[(time, line)] for every non-dev comment, state move or description edit after `approved`.
    The hook records approval to the millisecond but Shortcut stamps have whole seconds, so the
    approval is floored to its second: activity in that same second counts as newer (re-verify)."""
    approved = approved.replace(microsecond=0)
    found = []
    for c in story.get('comments') or []:
        if c.get('deleted') or c.get('author_id') == DEV_UUID:
            continue
        # Parsed, not string-compared: Shortcut times have no fractional part, so '...00Z' would outrank '...00.5Z'.
        stamps = [x for x in (c.get('created_at'), c.get('updated_at')) if x]
        when_ = max(stamps, key=parse_ts, default='')
        if when_ and parse_ts(when_) >= approved:
            who = members.get(c.get('author_id')) or '?'
            found.append((when_, f"comment by {who} at {when_[:16].replace('T', ' ')}: {clip(c.get('text'), 300)!r}"))
    if not isinstance(history, list):
        fail('the ticket history came back in an unexpected shape, so state moves cannot be checked; nothing posted')
    for e in history:
        when_ = e.get('changed_at') or ''
        if e.get('member_id') == DEV_UUID or not when_ or parse_ts(when_) < approved:
            continue
        who = members.get(e.get('member_id')) or e.get('actor_name') or 'automation'
        for a in e.get('actions') or []:
            ch = a.get('changes') or {}
            if a.get('entity_type') == 'story' and ch.get('workflow_state_id'):
                new, old = ch['workflow_state_id'].get('new'), ch['workflow_state_id'].get('old')
                found.append((when_, f"state move by {who} at {when_[:16].replace('T', ' ')}: "
                                     f"{states.get(old, old)} -> {states.get(new, new)}"))
            if a.get('entity_type') == 'story' and 'description' in ch:
                found.append((when_, f"description edit by {who} at {when_[:16].replace('T', ' ')}"))
    return sorted(found)


def refuse_if_stale(story_id, approved, token):
    """Exits 1, printing what happened, when anyone but the dev commented on, moved or re-described
    the story after `approved`. No flag skips it: a new verification (a later approval time) does."""
    try:
        story = api_get(f'/stories/{story_id}', token)
        history = api_get(f'/stories/{story_id}/history', token)
        members, states = member_names(token), state_names(token)
    except (urllib.error.HTTPError, OSError) as e:
        fail(f'#{story_id}: cannot read the ticket to check it for newer activity ({e}), nothing posted')
    found = newer_activity(story, history, approved, members, states)
    if found:
        lines = '\n'.join(f'   {line}' for _, line in found)
        fail(f"REFUSED: #{story_id} changed after this text was approved ({approved.strftime('%Y-%m-%d %H:%M')} UTC):\n{lines}\n"
             'Re-read the ticket with `story`, fix the text if it is now wrong or redundant, then run a new verifier '
             'round (refs/outbound-verify.md); the hook then records a later approval time and the post goes through. '
             '--approved-at does not override an existing record. Nothing posted.')


def live_comments(story):
    return sorted((c for c in story.get('comments') or [] if not c.get('deleted')), key=lambda c: c.get('created_at') or '')


def reply_root(story, comment_id):
    """The thread root a reply to `comment_id` belongs under. Shortcut nests one level only, so a
    reply to a reply must name the root, and callers should never have to work that out."""
    hit = next((c for c in live_comments(story) if str(c.get('id')) == str(int(comment_id))), None)
    if hit is None:
        fail(f'comment {comment_id} is not on this story (or was deleted); read the ids with `story`. Nothing posted.')
    return hit.get('parent_id') or hit['id']


def warn_if_unthreaded(story_id, token):
    """Top-level post: a stray top-level reply to a question was deleted as embarrassing (2026-11-23,
    sc-56680). Warns on stderr, never blocks: a new topic is legitimately top-level."""
    try:
        comments = live_comments(api_get(f'/stories/{story_id}', token))
    except (urllib.error.HTTPError, OSError):
        return
    last = comments[-1] if comments else None
    if not last or last.get('author_id') == DEV_UUID:
        return
    why = 'a reply in a thread' if last.get('parent_id') else 'a question' if '?' in (last.get('text') or '') else None
    if why:
        print(f'WARNING: posting top-level on #{story_id}, but the newest comment ({last.get("id")}) is {why}. '
              f'If this answers it, post with --reply-to {last.get("id")} instead. Posting anyway.', file=sys.stderr)


def cmd_comment(args):
    require_digits([args.story_id])
    reply_to = getattr(args, 'reply_to', None)
    if args.parent is not None:
        require_digits([args.parent], 'comment ids')
    if reply_to is not None:
        require_digits([reply_to], 'comment ids')
        if args.parent is not None:
            fail('--reply-to resolves the thread root itself; pass it or --parent, not both. Nothing posted.')
    text = read_body(args.body_file)
    token = env()['SHORTCUT_API_TOKEN']
    refuse_if_stale(args.story_id, approval_time(text, getattr(args, 'approved_at', None)), token)
    payload = {'text': text}
    if reply_to is not None:
        try:
            story = api_get(f'/stories/{args.story_id}', token)
        except (urllib.error.HTTPError, OSError) as e:
            fail(f'#{args.story_id}: cannot read the story to find the thread root ({e}), nothing posted')
        payload['parent_id'] = int(reply_root(story, reply_to))
    elif args.parent is not None:
        payload['parent_id'] = int(args.parent)
    else:
        warn_if_unthreaded(args.story_id, token)
    c = write_or_fail('POST', f'/stories/{args.story_id}/comments', token, payload)
    print(f"comment {c['id']} on #{args.story_id}")


def cmd_describe(args):
    require_digits([args.story_id])
    text = read_body(args.body_file)
    token = env()['SHORTCUT_API_TOKEN']
    refuse_if_stale(args.story_id, approval_time(text, getattr(args, 'approved_at', None)), token)
    s = write_or_fail('PUT', f'/stories/{args.story_id}', token, {'description': text})
    print(f"#{s['id']} description updated, updated_at {s.get('updated_at')}")


def resolve_state(wanted, names):
    if wanted.isascii() and wanted.isdecimal():
        if int(wanted) not in names:
            fail(f'no workflow state with id {wanted}')
        return int(wanted)
    hits = [i for i, n in names.items() if n == wanted]
    if len(hits) != 1:
        known = ', '.join(sorted({n for n in names.values()}))
        fail(f'state name {wanted!r} matches {len(hits)} states ({hits}); pass the id. Known names: {known}')
    return hits[0]


def cmd_move(args):
    require_digits(args.story_ids)
    token = env()['SHORTCUT_API_TOKEN']
    try:
        names = state_names(token)
    except (urllib.error.HTTPError, OSError) as e:
        fail(f'cannot read the workflow states: {e}')
    new = resolve_state(args.state, names)
    failed = False
    for sid_ in args.story_ids:
        try:
            old = api_get(f'/stories/{sid_}', token)['workflow_state_id']
            if old == new:
                print(f'#{sid_}: already {names.get(new, new)}, left alone')
                continue
            api_write('PUT', f'/stories/{sid_}', token, {'workflow_state_id': new})
        except urllib.error.HTTPError as e:
            print(f'#{sid_}: HTTP {e.code}: {e.read().decode(errors="replace")[:300]}')
            failed = True
            continue
        except OSError as e:
            print(f'#{sid_}: no answer ({e}); check its state before retrying')
            failed = True
            continue
        print(f'#{sid_}: {names.get(old, old)} -> {names.get(new, new)}')
    if failed:
        sys.exit(1)


def resolve_owner(mention, token):
    try:
        members = member_names(token)
    except (urllib.error.HTTPError, OSError) as e:
        fail(f'cannot read the members: {e}')
    hits = [i for i, m in members.items() if m == mention]
    if len(hits) != 1:
        known = ', '.join(sorted(m for m in members.values() if m))
        fail(f'owner {mention!r} matches {len(hits)} members; pass a mention name. Known: {known}')
    return hits[0]


def cmd_create(args):
    title = args.title.strip()
    if not title or '\n' in title or '\r' in title:
        fail('--title must be one non-empty line')
    require_digits(args.relates, 'story ids')
    args.relates = list(dict.fromkeys(str(int(r)) for r in args.relates))
    if args.epic is not None:
        require_digits([args.epic], 'epic ids')
    text = read_body(args.body_file)
    token = env()['SHORTCUT_API_TOKEN']
    state = ENG_TODO_STATE_ID
    if args.state is not None:
        try:
            state = resolve_state(args.state, state_names(token))
        except (urllib.error.HTTPError, OSError) as e:
            fail(f'cannot read the workflow states: {e}')
    approved = approval_time(text, getattr(args, 'approved_at', None)) if args.relates else None
    for rel in args.relates:
        # A bad id found after the POST would leave the story created and only partly linked.
        try:
            api_get(f'/stories/{rel}', token)
        except urllib.error.HTTPError as e:
            fail(f'--relates #{rel}: HTTP {e.code}, nothing created')
        except OSError as e:
            fail(f'--relates #{rel}: no answer ({e}), nothing created')
        refuse_if_stale(rel, approved, token)
    payload = {'name': title, 'description': text, 'story_type': args.type, 'group_id': ENG_TEAM_ID,
               'workflow_state_id': state}
    if args.owner:
        payload['owner_ids'] = [resolve_owner(args.owner, token)]
    if args.epic is not None:
        payload['epic_id'] = int(args.epic)
    if args.label:
        payload['labels'] = [{'name': n} for n in args.label]
    s = write_or_fail('POST', '/stories', token, payload)
    print(f"#{s['id']} created: {s.get('app_url')}")
    for rel in args.relates:
        write_or_fail('POST', '/story-links', token, {'subject_id': s['id'], 'object_id': int(rel), 'verb': 'relates to'})
        print(f"#{s['id']} relates to #{rel}")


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
    sd.add_argument('--disposition', required=True, choices=SENTRY_DISPOSITIONS)
    sd.add_argument('--reason')
    sd.set_defaults(fn=cmd_sentry_disposition)
    args = p.parse_args()
    args.fn(args)


if __name__ == '__main__':
    main()
