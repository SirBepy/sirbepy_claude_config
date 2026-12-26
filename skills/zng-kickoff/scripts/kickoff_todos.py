"""todos and todo-verdict subcommands of kickoff.py."""
import glob
import hashlib
import os
import sys

import kickoff_core


# ---------------------------------------------------------------- todos

def todo_files():
    for name in kickoff_core.REPOS:
        for path in sorted(glob.glob(f'{kickoff_core.PROJECTS}/{name}/.claude/todos/*.md')):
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
    cache = kickoff_core.load('todos.json', {})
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
    readable = {name for name in kickoff_core.REPOS if os.path.isdir(f'{kickoff_core.PROJECTS}/{name}/.claude/todos')}
    for gone in set(cache) - present:
        if gone.split('/', 1)[0] in readable:
            del cache[gone]
    kickoff_core.save('todos.json', cache)
    for repo, c in counts.items():
        print(f"{repo}: {c['total']} todos | {c['not-urgent']} not urgent | {c['urgent']} urgent | {c['to-triage']} to triage")
    for key, title, reason in urgent:
        print(f'URGENT {key}: {title} ({reason})')
    for key, title, path, why in fresh:
        print(f'TRIAGE ({why}) {key}: {title}\n   {path}')


def cmd_todo_verdict(args):
    path = f'{kickoff_core.PROJECTS}/{args.repo}/.claude/todos/{args.file}'
    if not os.path.exists(path):
        matches = glob.glob(f'{kickoff_core.PROJECTS}/{args.repo}/.claude/todos/{args.file}-*.md')
        if len(matches) != 1:
            print(f'no unique todo for {args.repo}/{args.file}: {matches}')
            sys.exit(1)
        path = matches[0]
    with open(path, 'rb') as f:
        digest = hashlib.sha1(f.read()).hexdigest()[:12]
    cache = kickoff_core.load('todos.json', {})
    key = f'{args.repo}/{os.path.basename(path)}'
    cache[key] = {'hash': digest, 'verdict': args.verdict, 'reason': args.reason or '', 'at': kickoff_core.iso(kickoff_core.now_utc())}
    kickoff_core.save('todos.json', cache)
    print(f'{key} -> {args.verdict}')
