"""story subcommand of kickoff.py: read one ticket in full."""
import sys
import urllib.error
import urllib.parse
import urllib.request

import kickoff_core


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
        return f"{kickoff_core.api_get(f'/epics/{epic_id}', token).get('name', '?')} (epic {epic_id})"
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
    comments = kickoff_core.live_comments(s)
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
    token = kickoff_core.env()['SHORTCUT_API_TOKEN']
    states, members = kickoff_core.state_names(token), kickoff_core.member_names(token)
    failed = False
    for sid_ in args.story_ids:
        try:
            s = kickoff_core.api_get(f'/stories/{sid_}', token)
        except urllib.error.HTTPError as e:
            print(f'#{sid_}: HTTP {e.code}')
            failed = True
            continue
        print_story(s, states, members, epic_name(token, s.get('epic_id')))
        print()
    if failed:
        sys.exit(1)
