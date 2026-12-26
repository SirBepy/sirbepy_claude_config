"""leftovers and drafts subcommands of kickoff.py."""
import json
import os

import kickoff_core


# ---------------------------------------------------------------- leftovers

def cmd_leftovers(_):
    for name in kickoff_core.REPOS:
        repo = f'{kickoff_core.PROJECTS}/{name}'
        if not os.path.isdir(repo):
            print(f'== {name}: missing')
            continue
        fetched, fetch_err = kickoff_core.git_try(repo, 'fetch', '--quiet')
        _, branch = kickoff_core.git_try(repo, 'rev-parse', '--abbrev-ref', 'HEAD')
        has_upstream, _ = kickoff_core.git_try(repo, 'rev-parse', '--verify', '--quiet', '@{u}')
        ok, status = kickoff_core.git_try(repo, 'status', '--porcelain')
        dirty = [l for l in status.splitlines() if l.strip()] if ok else []
        claims = sorted(os.listdir(f'{repo}/.claude/todos/.claims')) if os.path.isdir(f'{repo}/.claude/todos/.claims') else []
        print(f'== {name} ({branch}): {len(dirty)} dirty, {len(claims)} claims')
        if not fetched:
            print(f'   fetch failed, remote state may be stale: {fetch_err}')
        if not ok:
            print(f'   status failed: {status}')
        for line in dirty[:kickoff_core.DIRTY_LIST_CAP]:
            print(f'   dirty {line}')
        if len(dirty) > kickoff_core.DIRTY_LIST_CAP:
            print(f'   ... {len(dirty) - kickoff_core.DIRTY_LIST_CAP} more dirty')
        if has_upstream:
            ok, unpushed = kickoff_core.git_try(repo, 'log', '--oneline', '@{u}..HEAD')
            if not ok:
                print(f'   unpushed check failed: {unpushed}')
            for line in unpushed.splitlines() if ok else []:
                print(f'   unpushed {line}')
        else:
            # Without an upstream, "not on any remote" is the closest honest meaning of unpushed.
            ok, count = kickoff_core.git_try(repo, 'rev-list', '--count', 'HEAD', '--not', '--remotes')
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
    return set(kickoff_core.TICKET_ID.findall(text))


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
        if not any(kickoff_core.ZNG_DRAFT.search(d['topic'] + str(d.get('brief', ''))) for d in raw):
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
        if not any(kickoff_core.ZNG_DRAFT.search(d['topic'] + str(d.get('brief', ''))) for d in raw):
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
    found, note = open_zng_drafts(kickoff_core.load('feed.json', {}).get('handled'))
    print(f'== unsent drafts (all chats in the project): {len(found)}')
    if note:
        print(f'   {note}')
    for d in found[:kickoff_core.DRAFTS_MAX_LISTED]:
        print(f"   draft {when(d['updated'])} | {d['topic']} | from: {d['origin']}")
    if len(found) > kickoff_core.DRAFTS_MAX_LISTED:
        print(f'   ... {len(found) - kickoff_core.DRAFTS_MAX_LISTED} older drafts')
