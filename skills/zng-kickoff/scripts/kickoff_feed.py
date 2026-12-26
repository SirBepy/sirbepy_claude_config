"""feed and handle subcommands of kickoff.py: Shortcut activity since the last run."""
import datetime as dt
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

import kickoff_core
import kickoff_drafts
import kickoff_writes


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


def collect_events(fetch, events, stop_at, before, max_pages=kickoff_core.FEED_MAX_PAGES):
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
        if e.get('member_id') != kickoff_core.DEV_UUID:
            t['last'] = max(t['last'], e.get('changed_at') or '')
        for a in e.get('actions', []):
            if a.get('entity_type') == 'story-comment' and a.get('action') == 'create' and e.get('member_id') == kickoff_core.DEV_UUID:
                t['dev_comment'] = max(t['dev_comment'], e.get('changed_at') or '')
            if a.get('entity_type') == 'story-comment' and a.get('action') == 'create' and e.get('member_id') != kickoff_core.DEV_UUID:
                t['comments'].append((e.get('changed_at'), e.get('actor_name'), kickoff_core.DEV_UUID in (a.get('mention_ids') or []),
                                      (a.get('text') or '')[:200].replace('\n', ' ')))
            ws_change = (a.get('changes') or {}).get('workflow_state_id')
            if a.get('entity_type') == 'story' and ws_change:
                t['states'].append((e.get('changed_at'), e.get('actor_name'), ws_change.get('new')))
                # `moves` keeps who moved it, so a move by the dev can resolve a comment on its own.
                t['moves'].append((e.get('changed_at') or '', e.get('actor_name'), ws_change.get('new'), e.get('member_id') == kickoff_core.DEV_UUID))
    return tickets


def is_noise_only(t):
    return not t['comments'] and t['reasons'] <= {'follower', 'group-assignment-added', 'group-assignment-removed'}


# Moves back to the start of the pipeline by someone else reopen the ticket instead of resolving the comment.
REOPEN_STATE_NAMES = {'Backlog', 'To Do', 'In Progress'}
REOPEN_STATE_IDS = {500018253, kickoff_core.ENG_TODO_STATE_ID, 500018255}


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
    floor = kickoff_writes.parse_ts(commenter[0])
    found, reopened = None, ''
    for at, who, new, by_dev in sorted(t['moves'], key=lambda m: m[0]):
        if not at or kickoff_writes.parse_ts(at) <= floor:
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
        return kickoff_core.state_names(token)
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return {}


def cmd_feed(args):
    vals = kickoff_core.env()
    sid = vals.get('SHORTCUT_SID', '')
    cookie = sid if sid.startswith('sid=') else 'sid=' + sid
    org, ws = vals.get('SHORTCUT_TENANT_ORG'), vals.get('SHORTCUT_TENANT_WS')
    feed = kickoff_core.load('feed.json', {'high_water': None, 'events': {}, 'handled': {}})
    stop_at = feed['high_water'] or kickoff_core.iso(kickoff_core.now_utc() - dt.timedelta(days=args.days))
    # The endpoint 400s on a future `before`, so seed a few minutes in the past.
    before = kickoff_core.iso(kickoff_core.now_utc() - dt.timedelta(minutes=5))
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
        print(f'WARNING: hit the {kickoff_core.FEED_MAX_PAGES}-page cap before reaching {stop_at}; high water not advanced, run feed again to continue from {resume_before}.')
    keep_after = kickoff_core.iso(kickoff_core.now_utc() - dt.timedelta(days=kickoff_core.FEED_KEEP_DAYS))
    feed['events'] = {k: e for k, e in feed['events'].items() if (e.get('changed_at') or '') >= keep_after}
    kickoff_core.save('feed.json', feed)

    tickets = aggregate_tickets(feed['events'].values())
    print(f'fetched {fetched} events, cache holds {len(feed["events"])}, high water {feed["high_water"]}')
    by_ticket = {}
    for d in kickoff_drafts.open_zng_drafts(feed['handled'])[0]:
        for tid in kickoff_drafts.draft_ticket_ids(d['topic']):
            by_ticket.setdefault(tid, []).append(d)
    open_count, answered_hidden, moved_hidden = 0, [], []
    by_draft = kickoff_drafts.answered_by_drafts()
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
            print(f"   DRAFT EXISTS: post it, do not redraft | {kickoff_drafts.when(d['updated'])} | {d['topic']} | from: {d['origin']}")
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
                print(f'   #{sid_} {name} | draft copied {kickoff_drafts.when(at)}')
    if moved_hidden:
        kickoff_core.save('feed.json', feed)
        print(f'({len(moved_hidden)} more hidden: the comment was settled by a later state move; --show-answered lists them)')
        if args.show_answered:
            for sid_, name, last, moved, names in moved_hidden:
                print(f'   #{sid_} {name} | comment {last[0][:10]} from {last[1]}; {moved_text(moved, names)}')


def cmd_handle(args):
    feed = kickoff_core.load('feed.json', {'high_water': None, 'events': {}, 'handled': {}})
    channel = getattr(args, 'channel', None)
    for sid_ in args.story_ids:
        mark = {'at': kickoff_core.iso(kickoff_core.now_utc()), 'note': args.note or ''}
        if channel:
            mark['answered_via'] = channel
        feed['handled'][str(sid_)] = mark
    kickoff_core.save('feed.json', feed)
    print(f'{"answered via " + channel if channel else "handled"}: {", ".join(args.story_ids)}')
