"""comment, describe, move and create subcommands of kickoff.py, plus the stale-text guard."""
import datetime as dt
import hashlib
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

import kickoff_core
import kickoff_story


# ---------------------------------------------------------------- writes

# The token is read here, never by Claude: a permission rule denies Claude reading ~/.claude/.env.
# `comment`, `describe` and `create` send prose, so hooks/outbound-verify-guard.py gates them on the
# --body-file content (and, for `create`, the --title) matching a 3/3-verified draft; `move` carries no prose and passes.

def api_write(method, path, token, payload):
    req = urllib.request.Request(
        kickoff_core.API + path, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'), method=method,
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
        raw = (kickoff_core.load(f'approvals/{body_key(text)}.json', None) or {}).get('approved_at') or flag
    except (OSError, ValueError):
        raw = flag
    if not raw:
        fail('no record of when this text was approved (the outbound-verify hook writes one when it passes the text). '
             'Pass --approved-at <ISO time> with the moment the text was verified, or verify it again; nothing posted.')
    try:
        approved = parse_ts(raw)
    except ValueError:
        fail(f'--approved-at {raw!r} is not an ISO time, nothing posted')
    if approved > kickoff_core.now_utc():
        fail(f'--approved-at {raw} is in the future; it must be the real time the text was verified, nothing posted')
    return approved


def newer_activity(story, history, approved, members, states):
    """[(time, line)] for every non-dev comment, state move or description edit after `approved`.
    The hook records approval to the millisecond but Shortcut stamps have whole seconds, so the
    approval is floored to its second: activity in that same second counts as newer (re-verify)."""
    approved = approved.replace(microsecond=0)
    found = []
    for c in story.get('comments') or []:
        if c.get('deleted') or c.get('author_id') == kickoff_core.DEV_UUID:
            continue
        # Parsed, not string-compared: Shortcut times have no fractional part, so '...00Z' would outrank '...00.5Z'.
        stamps = [x for x in (c.get('created_at'), c.get('updated_at')) if x]
        when_ = max(stamps, key=parse_ts, default='')
        if when_ and parse_ts(when_) >= approved:
            who = members.get(c.get('author_id')) or '?'
            found.append((when_, f"comment by {who} at {when_[:16].replace('T', ' ')}: {kickoff_story.clip(c.get('text'), 300)!r}"))
    if not isinstance(history, list):
        fail('the ticket history came back in an unexpected shape, so state moves cannot be checked; nothing posted')
    for e in history:
        when_ = e.get('changed_at') or ''
        if e.get('member_id') == kickoff_core.DEV_UUID or not when_ or parse_ts(when_) < approved:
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
        story = kickoff_core.api_get(f'/stories/{story_id}', token)
        history = kickoff_core.api_get(f'/stories/{story_id}/history', token)
        members, states = kickoff_core.member_names(token), kickoff_core.state_names(token)
    except (urllib.error.HTTPError, OSError) as e:
        fail(f'#{story_id}: cannot read the ticket to check it for newer activity ({e}), nothing posted')
    found = newer_activity(story, history, approved, members, states)
    if found:
        lines = '\n'.join(f'   {line}' for _, line in found)
        fail(f"REFUSED: #{story_id} changed after this text was approved ({approved.strftime('%Y-%m-%d %H:%M')} UTC):\n{lines}\n"
             'Re-read the ticket with `story`, fix the text if it is now wrong or redundant, then run a new verifier '
             'round (refs/outbound-verify.md); the hook then records a later approval time and the post goes through. '
             '--approved-at does not override an existing record. Nothing posted.')


def reply_root(story, comment_id):
    """The thread root a reply to `comment_id` belongs under. Shortcut nests one level only, so a
    reply to a reply must name the root, and callers should never have to work that out."""
    hit = next((c for c in kickoff_core.live_comments(story) if str(c.get('id')) == str(int(comment_id))), None)
    if hit is None:
        fail(f'comment {comment_id} is not on this story (or was deleted); read the ids with `story`. Nothing posted.')
    return hit.get('parent_id') or hit['id']


def warn_if_unthreaded(story_id, token):
    """Top-level post: a stray top-level reply to a question was deleted as embarrassing (2026-11-23,
    sc-56680). Warns on stderr, never blocks: a new topic is legitimately top-level."""
    try:
        comments = kickoff_core.live_comments(kickoff_core.api_get(f'/stories/{story_id}', token))
    except (urllib.error.HTTPError, OSError):
        return
    last = comments[-1] if comments else None
    if not last or last.get('author_id') == kickoff_core.DEV_UUID:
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
    token = kickoff_core.env()['SHORTCUT_API_TOKEN']
    refuse_if_stale(args.story_id, approval_time(text, getattr(args, 'approved_at', None)), token)
    payload = {'text': text}
    if reply_to is not None:
        try:
            story = kickoff_core.api_get(f'/stories/{args.story_id}', token)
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
    token = kickoff_core.env()['SHORTCUT_API_TOKEN']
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
    token = kickoff_core.env()['SHORTCUT_API_TOKEN']
    try:
        names = kickoff_core.state_names(token)
    except (urllib.error.HTTPError, OSError) as e:
        fail(f'cannot read the workflow states: {e}')
    new = resolve_state(args.state, names)
    failed = False
    for sid_ in args.story_ids:
        try:
            old = kickoff_core.api_get(f'/stories/{sid_}', token)['workflow_state_id']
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
        members = kickoff_core.member_names(token)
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
    token = kickoff_core.env()['SHORTCUT_API_TOKEN']
    state = kickoff_core.ENG_TODO_STATE_ID
    if args.state is not None:
        try:
            state = resolve_state(args.state, kickoff_core.state_names(token))
        except (urllib.error.HTTPError, OSError) as e:
            fail(f'cannot read the workflow states: {e}')
    approved = approval_time(text, getattr(args, 'approved_at', None)) if args.relates else None
    for rel in args.relates:
        # A bad id found after the POST would leave the story created and only partly linked.
        try:
            kickoff_core.api_get(f'/stories/{rel}', token)
        except urllib.error.HTTPError as e:
            fail(f'--relates #{rel}: HTTP {e.code}, nothing created')
        except OSError as e:
            fail(f'--relates #{rel}: no answer ({e}), nothing created')
        refuse_if_stale(rel, approved, token)
    payload = {'name': title, 'description': text, 'story_type': args.type, 'group_id': kickoff_core.ENG_TEAM_ID,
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
