"""tickets, mine, eligible, ticket-dismiss and sentry-disposition subcommands of kickoff.py."""
import datetime as dt
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import kickoff_core
import kickoff_writes


# ---------------------------------------------------------------- tickets

def search_capped(token, query, cap=100):
    """(hits, truncated): truncated when the walk stopped at `cap` with a next page still on offer."""
    url = f'{kickoff_core.API}/search/stories?' + urllib.parse.urlencode({'query': query, 'page_size': 25})
    out = []
    while url and len(out) < cap:
        r = kickoff_core.api_get(url, token)
        out += r['data']
        url = ('https://api.app.shortcut.com' + r['next']) if r.get('next') else None
    return out, bool(url)


def search(token, query, cap=100):
    return search_capped(token, query, cap)[0]


def warn_if_truncated(truncated, cap):
    if truncated:
        print(f'WARNING: the search stopped at {cap} stories and Shortcut has more, so this list is incomplete.', file=sys.stderr)


def cmd_tickets(_):
    token = kickoff_core.env()['SHORTCUT_API_TOKEN']
    states, members = kickoff_core.state_names(token), kickoff_core.member_names(token)
    cutoff = (kickoff_core.now_utc() - dt.timedelta(days=kickoff_core.TICKET_MAX_AGE_DAYS)).strftime('%Y-%m-%d')
    queries = [f'owner:{o} !is:archived is:unstarted' for o in kickoff_core.PICKUP_OWNERS]
    queries += [f'title:{t} !is:archived is:unstarted created:{cutoff}..*' for t in ('FE', '"Web App"', 'Frontend')]
    seen, owner_hits = {}, set()
    for i, q in enumerate(queries):
        try:
            for s in search(token, q):
                seen[s['id']] = s
                if i < len(kickoff_core.PICKUP_OWNERS):
                    owner_hits.add(s['id'])
        except urllib.error.HTTPError as e:
            print(f'query failed ({e.code}): {q}')
    dismissed = kickoff_core.load('tickets.json', {})
    shown = hidden = 0
    for s in sorted(seen.values(), key=lambda s: s['created_at'], reverse=True):
        if states.get(s['workflow_state_id']) not in kickoff_core.UNSTARTED_STATES or s['created_at'][:10] < cutoff:
            continue
        owners = [members.get(o) for o in s['owner_ids']]
        name = s['name']
        if 'Implement BE' in name or name.startswith('BE:'):
            continue
        if s['id'] not in owner_hits and not kickoff_core.FE_TITLE.search(name):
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
    token = kickoff_core.env()['SHORTCUT_API_TOKEN']
    states = kickoff_core.state_names(token)
    wanted = args.state.strip()
    if wanted not in states.values():
        kickoff_writes.fail(f'no workflow state named {wanted!r}. Known names: {", ".join(sorted(set(states.values())))}')
    # state: is a fuzzy server-side filter, so the state name and owner are re-checked locally.
    found, truncated = search_capped(token, f'owner:{kickoff_core.DEV_MENTION} !is:archived state:"{wanted}"', cap=500)
    warn_if_truncated(truncated, 500)
    hits = [s for s in found if states.get(s['workflow_state_id']) == wanted and kickoff_core.DEV_UUID in s['owner_ids']]
    for s in sorted(hits, key=lambda s: s['updated_at']):
        print(f"#{s['id']} {s['updated_at'][:10]} | {s['name']}")
    print(f'{len(hits)} stories owned by {kickoff_core.DEV_MENTION} in {wanted}')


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
ELIGIBLE_STATES = kickoff_core.UNSTARTED_STATES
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
    return 'zng-app' if kickoff_core.FE_TITLE.search(story['name']) else 'unknown'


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
    token = kickoff_core.env()['SHORTCUT_API_TOKEN']
    states, members = kickoff_core.state_names(token), kickoff_core.member_names(token)
    found, truncated = search_capped(token, f'owner:{kickoff_core.DEV_MENTION} !is:archived is:unstarted', cap=500)
    warn_if_truncated(truncated, 500)
    hits = [s for s in found if kickoff_core.DEV_UUID in s['owner_ids'] and states.get(s['workflow_state_id']) in ELIGIBLE_STATES]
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
                bounce = bounced_at(kickoff_core.api_get(f"/stories/{s['id']}/history", token))
            except (urllib.error.HTTPError, OSError):
                pass
        comments = kickoff_core.live_comments(s)
        last = comments[-1] if comments else None
        waiting = last and last.get('author_id') != kickoff_core.DEV_UUID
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
    token = kickoff_core.env()['SHORTCUT_API_TOKEN']
    dismissed = kickoff_core.load('tickets.json', {})
    for sid_ in args.story_ids:
        s = kickoff_core.api_get(f'/stories/{sid_}', token)
        dismissed[str(sid_)] = {'updated_at': s['updated_at'], 'reason': args.reason, 'at': kickoff_core.iso(kickoff_core.now_utc())}
    kickoff_core.save('tickets.json', dismissed)
    print(f'dismissed: {", ".join(args.story_ids)} ({args.reason})')


def cmd_ticket_undismiss(args):
    # State file only: undoing a mistaken dismissal must not need the token or the network.
    dismissed = kickoff_core.load('tickets.json', {})
    for sid_ in args.story_ids:
        if dismissed.pop(str(sid_), None) is None:
            print(f'not dismissed: {sid_}')
        else:
            print(f'undismissed: {sid_}')
    kickoff_core.save('tickets.json', dismissed)


SENTRY_DISPOSITIONS = ('fixed', 'wont-fix', 'blocked-upstream', 'noise')


def cmd_sentry_disposition(args):
    # Same file Invoke-SentryTriage.ps1 reads (scripts/SentryState.ps1, Get-SentryDispositionPath).
    store = kickoff_core.load('sentry.json', {})
    for pair in args.issues:
        issue_id, sep, count = pair.partition(':')
        if not sep or not issue_id.isdigit() or not count.isdigit():
            sys.exit(f'bad issue spec {pair!r}: expected <numeric issue id>:<event count now>')
        store[issue_id] = {'disposition': args.disposition, 'count': int(count),
                           'reason': args.reason or '', 'at': kickoff_core.iso(kickoff_core.now_utc())}
    kickoff_core.save('sentry.json', store)
    print(f'sentry disposition {args.disposition}: {", ".join(args.issues)}')
