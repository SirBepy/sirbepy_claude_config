import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kickoff  # noqa: E402
import kickoff_core  # noqa: E402
import kickoff_drafts  # noqa: E402
import kickoff_feed  # noqa: E402
from kickoff_testlib import run  # noqa: E402


class TodoCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.todos = os.path.join(root, 'projects', 'zng-app', '.claude', 'todos')
        os.makedirs(self.todos)
        self.orig = (kickoff_core.PROJECTS, kickoff_core.REPOS, kickoff_core.STATE_DIR)
        kickoff_core.PROJECTS = os.path.join(root, 'projects')
        kickoff_core.REPOS = ['zng-app']
        kickoff_core.STATE_DIR = os.path.join(root, 'state')
        self.write('12-thing.md', '# 12 - A thing\nbody\n')
        self.write('PLAN.md', '# Plan\n')

    def tearDown(self):
        kickoff_core.PROJECTS, kickoff_core.REPOS, kickoff_core.STATE_DIR = self.orig
        self.tmp.cleanup()

    def write(self, name, text):
        with open(os.path.join(self.todos, name), 'w', encoding='utf-8') as f:
            f.write(text)

    def test_new_todo_needs_triage_and_plan_is_skipped(self):
        out = run(kickoff.cmd_todos)
        self.assertIn('1 todos | 0 not urgent | 0 urgent | 1 to triage', out)
        self.assertIn('TRIAGE (new) zng-app/12-thing.md', out)

    def test_verdict_sticks_until_the_file_changes(self):
        run(kickoff.cmd_todo_verdict, repo='zng-app', file='12', verdict='not-urgent', reason='old')
        self.assertIn('1 not urgent | 0 urgent | 0 to triage', run(kickoff.cmd_todos))
        self.write('12-thing.md', '# 12 - A thing\nbody, now with a met precondition\n')
        self.assertIn('TRIAGE (changed) zng-app/12-thing.md', run(kickoff.cmd_todos))

    def test_archived_todo_drops_out_of_the_cache(self):
        run(kickoff.cmd_todo_verdict, repo='zng-app', file='12', verdict='urgent', reason='now')
        os.remove(os.path.join(self.todos, '12-thing.md'))
        run(kickoff.cmd_todos)
        self.assertEqual(kickoff_core.load('todos.json', {}), {})

    def test_a_missing_repo_keeps_its_cached_verdicts(self):
        run(kickoff.cmd_todo_verdict, repo='zng-app', file='12', verdict='urgent', reason='now')
        kickoff_core.REPOS = ['zng-app', 'zng-api']
        cache = kickoff_core.load('todos.json', {})
        cache['zng-api/3-other.md'] = {'hash': 'abc', 'verdict': 'not-urgent'}
        kickoff_core.save('todos.json', cache)
        run(kickoff.cmd_todos)
        self.assertIn('zng-api/3-other.md', kickoff_core.load('todos.json', {}))

    def test_stdout_is_utf8_so_a_non_cp1250_title_prints(self):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding='cp1250')
        kickoff.utf8_stdout(stream)
        stream.write('ticket → \U0001f600\n')
        stream.flush()
        self.assertIn('→'.encode('utf-8'), raw.getvalue())


class EnvQuotes(unittest.TestCase):
    def test_surrounding_quotes_are_stripped(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, '.env')
            with open(path, 'w', encoding='utf-8') as f:
                f.write('QUOTED_VALUE="abc-123"\nSHORTCUT_SID=\'sid=xyz\'\nPLAIN=ok\nODD="half\n')
            orig, kickoff_core.ENV_PATH = kickoff_core.ENV_PATH, path
            try:
                vals = kickoff_core.env()
            finally:
                kickoff_core.ENV_PATH = orig
        self.assertEqual(vals['QUOTED_VALUE'], 'abc-123')
        self.assertEqual(vals['SHORTCUT_SID'], 'sid=xyz')
        self.assertEqual(vals['PLAIN'], 'ok')
        self.assertEqual(vals['ODD'], '"half')


class Leftovers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig = (kickoff_core.PROJECTS, kickoff_core.REPOS)
        kickoff_core.PROJECTS = self.tmp.name
        kickoff_core.REPOS = ['zng-app']
        os.makedirs(os.path.join(self.tmp.name, 'zng-app'))

    def tearDown(self):
        kickoff_core.PROJECTS, kickoff_core.REPOS = self.orig
        self.tmp.cleanup()

    def leftovers(self, answers):
        def git_try(repo, *args):
            return answers.get(args[0] if args[0] != 'rev-parse' else ' '.join(args), (True, ''))
        with mock.patch.object(kickoff_core, 'git_try', git_try):
            return run(kickoff.cmd_leftovers)

    def test_no_upstream_says_so_instead_of_printing_a_git_error(self):
        out = self.leftovers({'rev-parse --abbrev-ref HEAD': (True, 'feat'),
                              'rev-parse --verify --quiet @{u}': (False, ''),
                              'log': (False, 'fatal: no upstream configured'),
                              'rev-list': (True, '3')})
        self.assertIn('no upstream, 3 local commits', out)
        self.assertNotIn('git error', out)
        self.assertNotIn('fatal', out)

    def test_dirty_paths_and_unpushed_commits_are_listed(self):
        out = self.leftovers({'rev-parse --abbrev-ref HEAD': (True, 'main'),
                              'rev-parse --verify --quiet @{u}': (True, 'abc'),
                              'status': (True, 'M a.py\n?? b.py'),
                              'log': (True, 'abc1234 do a thing')})
        self.assertIn('2 dirty', out)
        self.assertIn('   dirty M a.py', out)
        self.assertIn('   dirty ?? b.py', out)
        self.assertIn('   unpushed abc1234 do a thing', out)

    def test_a_failed_fetch_is_reported(self):
        out = self.leftovers({'fetch': (False, 'could not resolve host'),
                              'rev-parse --verify --quiet @{u}': (True, 'abc')})
        self.assertIn('fetch failed', out)
        self.assertIn('could not resolve host', out)


def draft(topic, state='needs-you', origin='the hub chat', updated='2026-11-02T10:00:00+00:00', sent=(False,), brief=''):
    return {'id': topic, 'topic': topic, 'brief': brief, 'state': state, 'origin_label': origin,
            'updated_at': updated, 'variants': [{'recipient': 'x', 'sent': s} for s in sent]}


class Drafts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, 'data')
        self.store_dir = os.path.join(self.data, 'message-drafts')
        os.makedirs(self.store_dir)
        self.env = mock.patch.dict(os.environ, {'CC_DATA_DIR': self.data})
        self.env.start()
        self.state = mock.patch.object(kickoff_core, 'STATE_DIR', os.path.join(self.tmp.name, 'state'))
        self.state.start()
        self.zng = [draft('sc-56344 Johanna reply', origin='Oct 23 hub', updated='2026-10-23T09:15:00+00:00'),
                    draft('New FE ticket 1: Team roles'),
                    draft('sc-56160 how to test', state='copied'),
                    draft('sc-56161 old', state='archived'),
                    draft('sc-56162 posted by Claude', sent=(True, True)),
                    draft('Epic 55507 half sent', sent=(True, False))]
        self.write('zng.json', {'drafts': self.zng, 'handles': {}})
        self.write('other.json', {'drafts': [draft('Minecraft server invite')], 'handles': {}})

    def tearDown(self):
        self.state.stop()
        self.env.stop()
        self.tmp.cleanup()

    def write(self, name, obj):
        with open(os.path.join(self.store_dir, name), 'w', encoding='utf-8') as f:
            json.dump(obj, f)

    def test_unsent_zng_drafts_are_listed_with_origin_and_time(self):
        out = run(kickoff.cmd_drafts)
        self.assertIn('sc-56344 Johanna reply', out)
        self.assertIn('Oct 23 hub', out)
        self.assertIn('2026-10-23 09:15', out)
        self.assertIn('New FE ticket 1: Team roles', out)
        self.assertIn('Epic 55507 half sent', out)

    def test_copied_archived_and_fully_sent_drafts_are_hidden(self):
        out = run(kickoff.cmd_drafts)
        for gone in ('sc-56160', 'sc-56161', 'sc-56162'):
            self.assertNotIn(gone, out)

    def test_a_project_with_no_zng_draft_is_not_listed(self):
        self.assertNotIn('Minecraft', run(kickoff.cmd_drafts))

    def test_leftovers_reports_the_drafts_too(self):
        with mock.patch.object(kickoff_core, 'REPOS', []):
            self.assertIn('sc-56344 Johanna reply', run(kickoff.cmd_leftovers))

    def test_only_the_topic_is_printed_never_the_body(self):
        self.zng[0]['variants'][0]['versions'] = [{'body': 'SECRET-BODY-TEXT'}]
        self.zng[0]['brief'] = 'SECRET-BRIEF-TEXT'
        self.write('zng.json', {'drafts': self.zng, 'handles': {}})
        out = run(kickoff.cmd_drafts)
        self.assertNotIn('SECRET', out)

    def test_missing_dir_fails_soft(self):
        os.environ['CC_DATA_DIR'] = os.path.join(self.tmp.name, 'nope')
        out = run(kickoff.cmd_drafts)
        self.assertIn('no drafts store', out)

    def test_unreadable_and_wrong_shaped_files_are_skipped(self):
        with open(os.path.join(self.store_dir, 'bad.json'), 'w') as f:
            f.write('{not json')
        self.write('list.json', [1, 2])
        self.write('nokey.json', {'other': 1})
        self.write('baditem.json', {'drafts': ['x', {'topic': 5}, {}]})
        self.assertIn('sc-56344 Johanna reply', run(kickoff.cmd_drafts))

    def test_ticket_ids_are_found_in_topics(self):
        self.assertEqual(kickoff_drafts.draft_ticket_ids('SC-56344 reply, also 55507 and 2026'), {'56344', '55507'})
        self.assertEqual(kickoff_drafts.draft_ticket_ids('New FE ticket 1'), set())

    def _feed(self, comment_by='someone-else', dev_reply=False):
        now = kickoff_core.now_utc()
        mk = lambda sid, who, at: {'changed_at': kickoff_core.iso(at), 'member_id': who, 'actor_name': 'Lenar',
                                   'actions': [{'entity_type': 'story', 'id': sid, 'name': 'ACH'},
                                               {'entity_type': 'story-comment', 'action': 'create', 'text': 'q?'}]}
        events = {'a': mk(56468, comment_by, now - dt.timedelta(days=7))}
        if dev_reply:
            events['b'] = mk(56468, kickoff_core.DEV_UUID, now - dt.timedelta(days=6))

        def collect(fetch, ev, stop_at, before):
            ev.update(events)
            return len(events), True, None
        with mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_SID': 'x'}), \
                mock.patch.object(kickoff_feed, 'collect_events', collect):
            return run(kickoff.cmd_feed, days=30, show_answered=True)

    def test_a_copied_draft_naming_the_ticket_in_its_body_answers_it_silently(self):
        d = draft('Biller Groups: how to test everything', state='copied', updated=kickoff_core.iso(kickoff_core.now_utc()))
        d['variants'][0]['current'] = '1'
        d['variants'][0]['versions'] = [{'n': 1, 'body': 'ACH is hidden, see https://app.shortcut.com/zirtue/story/56468'}]
        self.write('zng.json', {'drafts': self.zng + [d], 'handles': {}})
        out = self._feed()
        self.assertNotIn('UNANSWERED', out)
        self.assertIn('0 tickets with unhandled activity', out)
        self.assertIn('#56468 ACH | draft copied', out)

    def test_a_question_with_no_reply_anywhere_is_labelled_with_what_was_checked(self):
        out = self._feed()
        self.assertIn('#56468', out)
        self.assertIn('UNANSWERED: last comment', out)
        self.assertIn('no copied draft naming it', out)

    def test_a_dev_comment_on_the_ticket_clears_the_unanswered_label(self):
        self.assertNotIn('UNANSWERED', self._feed(dev_reply=True))

    def test_a_draft_that_is_only_unsent_does_not_answer_the_ticket(self):
        d = draft('how to test', updated=kickoff_core.iso(kickoff_core.now_utc()))
        d['variants'][0]['current'] = '1'
        d['variants'][0]['versions'] = [{'n': 1, 'body': 'story/56468'}]
        self.write('zng.json', {'drafts': self.zng + [d], 'handles': {}})
        self.assertIn('UNANSWERED', self._feed())

    def test_answered_command_records_the_channel_and_hides_the_ticket_draft(self):
        run(kickoff.cmd_handle, story_ids=['56344'], note='told her', channel='slack')
        mark = kickoff_core.load('feed.json', {})['handled']['56344']
        self.assertEqual(mark['answered_via'], 'slack')
        self.assertNotIn('sc-56344 Johanna reply', run(kickoff.cmd_drafts))

    def _timeline(self, steps, names=None, show_answered=False):
        """Feed over one ticket (54462). steps: (days_ago, who, kind) with kind 'comment' or a state id to move to."""
        now = kickoff_core.now_utc()
        events = {}
        for i, (days, who, kind) in enumerate(steps):
            member = kickoff_core.DEV_UUID if who == 'dev' else 'someone-else'
            actions = [{'entity_type': 'story', 'id': 54462, 'name': 'Loan card'}]
            if kind == 'comment':
                actions.append({'entity_type': 'story-comment', 'action': 'create', 'text': 'does this look right?'})
            else:
                actions.append({'entity_type': 'story', 'id': 54462, 'changes': {'workflow_state_id': {'old': 1, 'new': kind}}})
            events[str(i)] = {'changed_at': kickoff_core.iso(now - dt.timedelta(days=days)), 'member_id': member,
                              'actor_name': {'dev': 'Joe', 'other': 'Stevan'}.get(who, 'Lenar'), 'actions': actions}

        def collect(fetch, ev, stop_at, before):
            ev.update(events)
            return len(events), True, None
        with mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_SID': 'x'}), \
                mock.patch.object(kickoff_feed, 'collect_events', collect), \
                mock.patch.object(kickoff_feed, 'safe_state_names', lambda vals: names or {}):
            return run(kickoff.cmd_feed, days=30, show_answered=show_answered)

    def test_a_comment_followed_by_state_moves_is_not_unanswered_and_says_why(self):
        # Shaped like sc-54462: Lenar comments, Joe moves it to Testing, Lenar moves it to Ready for deploy.
        names = {2: 'Testing', 3: 'Ready for deploy'}
        steps = [(7, 'lenar', 'comment'), (5, 'dev', 2), (4, 'lenar', 3)]
        out = self._timeline(steps, names, show_answered=True)
        self.assertNotIn('UNANSWERED', out)
        self.assertIn('0 tickets with unhandled activity', out)
        self.assertIn('settled by a later state move', out)
        self.assertIn("#54462 Loan card | comment", out)
        self.assertIn("resolved by Lenar's move to Ready for deploy", out)

    def test_a_dev_move_alone_resolves_it_even_to_backlog(self):
        out = self._timeline([(7, 'lenar', 'comment'), (5, 'dev', 1)], {1: 'Backlog'})
        self.assertNotIn('UNANSWERED', out)
        self.assertIn('settled by a later state move', out)

    def test_a_teammate_move_back_to_in_progress_does_not_resolve_it(self):
        out = self._timeline([(7, 'lenar', 'comment'), (5, 'lenar', 4)], {4: 'In Progress'})
        self.assertIn('UNANSWERED: last comment', out)
        self.assertIn('no state move since', out)

    def test_qa_approving_with_a_comment_and_a_move_seconds_apart_is_resolved_but_a_bounce_is_not(self):
        now = kickoff_core.now_utc()
        later = kickoff_core.iso(now + dt.timedelta(seconds=20))
        t = {'comments': [(kickoff_core.iso(now), 'Lenar', False, 'looks good')], 'moves': [(later, 'Lenar', 3, False)]}
        self.assertEqual(kickoff_feed.resolving_move(t, {3: 'Ready for deploy'})[2], 3)
        t['moves'] = [(later, 'Lenar', kickoff_core.ENG_TODO_STATE_ID, False)]
        self.assertIsNone(kickoff_feed.resolving_move(t, {}))

    def test_resolution_is_recorded_as_a_handled_mark_so_old_drafts_drop_out_too(self):
        d = draft('sc-54462 reply', updated=kickoff_core.iso(kickoff_core.now_utc() - dt.timedelta(days=6)))
        self.write('zng.json', {'drafts': self.zng + [d], 'handles': {}})
        steps = [(7, 'lenar', 'comment'), (5, 'dev', 2)]
        self._timeline(steps, {2: 'Testing'})
        mark = kickoff_core.load('feed.json', {})['handled']['54462']
        self.assertEqual(mark['resolved_via'], 'state move')
        self.assertNotIn('sc-54462 reply', run(kickoff.cmd_drafts))

    def test_a_draft_newer_than_the_move_keeps_the_ticket_listed(self):
        d = draft('sc-54462 follow-up', updated=kickoff_core.iso(kickoff_core.now_utc() - dt.timedelta(days=1)))
        self.write('zng.json', {'drafts': self.zng + [d], 'handles': {}})
        out = self._timeline([(7, 'lenar', 'comment'), (5, 'dev', 2)], {2: 'Testing'})
        self.assertIn('DRAFT EXISTS', out)
        self.assertIn('RESOLVED', out)

    def test_someone_elses_move_says_nothing_about_the_commenters_question(self):
        out = self._timeline([(7, 'lenar', 'comment'), (5, 'other', 2)], {2: 'Testing'})
        self.assertIn('UNANSWERED: last comment', out)

    def test_a_bounce_after_the_approving_move_reopens_it(self):
        out = self._timeline([(7, 'lenar', 'comment'), (6, 'lenar', 3), (5, 'lenar', kickoff_core.ENG_TODO_STATE_ID)], {3: 'Ready for deploy'})
        self.assertIn('UNANSWERED: last comment', out)
        self.assertNotIn('RESOLVED', out)

    def test_a_missing_state_map_still_treats_a_bounce_to_backlog_as_a_reopen(self):
        out = self._timeline([(7, 'lenar', 'comment'), (5, 'lenar', 500018253)], {})
        self.assertIn('UNANSWERED: last comment', out)

    def test_a_move_before_the_comment_does_not_resolve_it(self):
        out = self._timeline([(9, 'lenar', 3), (7, 'lenar', 'comment')], {3: 'Ready for deploy'})
        self.assertIn('UNANSWERED: last comment', out)

    def test_a_newer_comment_after_the_move_is_unanswered_again(self):
        out = self._timeline([(9, 'lenar', 'comment'), (8, 'dev', 2), (6, 'lenar', 'comment')], {2: 'Testing'})
        self.assertIn('UNANSWERED: last comment', out)

    def test_feed_flags_a_ticket_that_already_has_an_open_draft(self):
        root = self.tmp.name
        event = {'changed_at': kickoff_core.iso(kickoff_core.now_utc()), 'member_id': 'someone-else', 'actor_name': 'Johanna',
                 'actions': [{'entity_type': 'story', 'id': 56344, 'name': 'Q'},
                             {'entity_type': 'story-comment', 'action': 'create', 'text': 'hi'}]}
        other = dict(event, actions=[{'entity_type': 'story', 'id': 77777, 'name': 'R'},
                                     {'entity_type': 'story-comment', 'action': 'create', 'text': 'yo'}])

        def collect(fetch, events, stop_at, before):
            events.update({'a': event, 'b': other})
            return 2, True, None
        with mock.patch.object(kickoff_core, 'STATE_DIR', os.path.join(root, 'state')),                 mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_SID': 'x'}),                 mock.patch.object(kickoff_feed, 'collect_events', collect):
            out = run(kickoff.cmd_feed, days=3)
        flagged = out.split('#56344')[1].split('#77777')[0]
        self.assertIn('DRAFT EXISTS: post it, do not redraft', flagged)
        self.assertIn('Oct 23 hub', flagged)
        self.assertNotIn('DRAFT EXISTS', out.split('#77777')[1])


class ScriptEntryPoint(unittest.TestCase):
    def test_loads_by_path_without_registering_itself(self):
        # hooks/test_outbound_verify_guard.py loads the script this way under another module name.
        import importlib.util
        spec = importlib.util.spec_from_file_location('kick_by_path', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kickoff.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(callable(module.body_key) and callable(module.cmd_comment))

    def test_runs_isolated_with_its_subcommand_modules(self):
        # `python -I` keeps the script's folder off sys.path; SKILL.md runs the script that way.
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kickoff.py')
        r = subprocess.run([sys.executable, '-I', script, '--help'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('sentry-disposition', r.stdout)



if __name__ == '__main__':
    unittest.main()
