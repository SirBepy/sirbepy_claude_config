import contextlib
import io
import json
import os
import sys
import tempfile
import types
import urllib.error
import urllib.parse
import urllib.request
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kickoff  # noqa: E402
import kickoff_core  # noqa: E402
import kickoff_writes  # noqa: E402
from kickoff_testlib import http_error, FakeResponse  # noqa: E402


def skip_stale_guard(case):
    """The posting tests below are about payloads; StaleGuard covers the refusal with the real functions."""
    for name in ('approval_time', 'refuse_if_stale'):
        patcher = mock.patch.object(kickoff_writes, name)
        patcher.start()
        case.addCleanup(patcher.stop)


class WriteCommands(unittest.TestCase):
    """comment / describe / move, with urlopen mocked: nothing here reaches Shortcut."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sent = []
        skip_stale_guard(self)

    def tearDown(self):
        self.tmp.cleanup()

    def body_file(self, raw, name='body.md'):
        path = os.path.join(self.tmp.name, name)
        with open(path, 'wb') as f:
            f.write(raw)
        return path

    def call(self, fn, responses=None, gets=None, story=None, **kw):
        """Runs fn(**kw); returns (stdout or 'EXIT n: stdout'). Writes land in self.sent as (method, path, json).
        `story` replaces the fake GET /stories/<id> body; stderr lands in self.warned."""
        responses = responses or {}
        self.warned = io.StringIO()

        def urlopen(req, timeout=None):
            self.sent.append((req.get_method(), req.full_url.replace(kickoff_core.API, ''),
                              json.loads(req.data.decode('utf-8')), req.get_header('Shortcut-token'),
                              req.get_header('Content-type')))
            return FakeResponse(json.dumps(responses.get(req.get_method(), {})).encode())

        def api_get(path, token):
            if path == '/workflows':
                return [{'states': [{'id': 1, 'name': 'To Do '}, {'id': 2, 'name': 'Testing'}]},
                        {'states': [{'id': 3, 'name': 'Testing'}, {'id': 4, 'name': 'Done'}]}]
            if story is not None:
                return story
            return {'workflow_state_id': (gets or {}).get(path.split('/')[2], 1)}
        buf = io.StringIO()
        with mock.patch.object(urllib.request, 'urlopen', urlopen), \
                mock.patch.object(kickoff_core, 'api_get', api_get), \
                mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 'sekrit-token'}), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(self.warned):
            try:
                fn(types.SimpleNamespace(**kw))
            except SystemExit as e:
                return f'EXIT {e.code}: {buf.getvalue()}'
        return buf.getvalue()

    def test_comment_posts_the_file_text_exactly_and_prints_the_id(self):
        text = 'Pozdrav → emoji \U0001f600\n\n  indented line\n'
        out = self.call(kickoff.cmd_comment, {'POST': {'id': 777}}, story_id='56709', parent=None,
                        body_file=self.body_file(text.encode('utf-8')))
        self.assertEqual(self.sent, [('POST', '/stories/56709/comments', {'text': text}, 'sekrit-token',
                                      'application/json; charset=utf-8')])
        self.assertIn('comment 777 on #56709', out)
        self.assertNotIn('sekrit-token', out)

    def test_comment_reply_sends_the_parent_id_as_an_int(self):
        self.call(kickoff.cmd_comment, {'POST': {'id': 1}}, story_id='5', parent='999',
                  body_file=self.body_file(b'a reply that is long enough'))
        self.assertEqual(self.sent[0][2], {'text': 'a reply that is long enough', 'parent_id': 999})

    def test_a_utf8_bom_is_not_sent(self):
        self.call(kickoff.cmd_comment, {'POST': {'id': 1}}, story_id='5', parent=None,
                  body_file=self.body_file(b'\xef\xbb\xbfhello there'))
        self.assertEqual(self.sent[0][2]['text'], 'hello there')

    def test_empty_missing_and_non_digit_inputs_fail_before_any_request(self):
        for kw in ({'story_id': '5', 'body_file': self.body_file(b' \n', 'empty.md')},
                   {'story_id': '5', 'body_file': os.path.join(self.tmp.name, 'nope.md')},
                   {'story_id': '5', 'body_file': self.body_file(b'\xff\xfe not utf-8 \x80', 'latin.md')},
                   {'story_id': '../members', 'body_file': self.body_file(b'text')},
                   {'story_id': '5', 'parent': 'x', 'body_file': self.body_file(b'text')}):
            kw.setdefault('parent', None)
            self.assertIn('EXIT 1', self.call(kickoff.cmd_comment, **kw))
        self.assertEqual(self.sent, [])

    def test_http_error_exits_nonzero_with_the_status(self):
        def urlopen(req, timeout=None):
            raise http_error(403)
        with mock.patch.object(urllib.request, 'urlopen', urlopen), \
                mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}), \
                contextlib.redirect_stdout(io.StringIO()) as buf, self.assertRaises(SystemExit):
            kickoff.cmd_describe(types.SimpleNamespace(story_id='5', body_file=self.body_file(b'text')))
        self.assertIn('HTTP 403', buf.getvalue())

    def test_describe_puts_only_the_description(self):
        out = self.call(kickoff.cmd_describe, {'PUT': {'id': 56709, 'updated_at': '2026-11-16T10:00:00Z'}},
                        story_id='56709', body_file=self.body_file('Opis č\n'.encode('utf-8')))
        self.assertEqual(self.sent[0][:3], ('PUT', '/stories/56709', {'description': 'Opis č\n'}))
        self.assertIn('#56709 description updated, updated_at 2026-11-16T10:00:00Z', out)

    def test_move_by_id_prints_old_and_new_state_names(self):
        out = self.call(kickoff.cmd_move, story_ids=['11', '12'], state='2', gets={'12': 4})
        self.assertEqual([s[:3] for s in self.sent], [('PUT', '/stories/11', {'workflow_state_id': 2}),
                                                      ('PUT', '/stories/12', {'workflow_state_id': 2})])
        self.assertIn('#11: To Do -> Testing', out)
        self.assertIn('#12: Done -> Testing', out)

    def test_move_by_exact_name_and_a_story_already_there_is_left_alone(self):
        out = self.call(kickoff.cmd_move, story_ids=['11', '12'], state='To Do', gets={'12': 2})
        self.assertEqual([s[1] for s in self.sent], ['/stories/12'])
        self.assertIn('#11: already To Do, left alone', out)

    def test_move_refuses_an_ambiguous_or_unknown_state_without_writing(self):
        for state in ('Testing', 'Nowhere', '999', 'testing'):
            self.assertIn('EXIT 1', self.call(kickoff.cmd_move, story_ids=['11'], state=state))
        self.assertEqual(self.sent, [])

    def test_move_rejects_non_digit_ids(self):
        self.assertIn('EXIT 1', self.call(kickoff.cmd_move, story_ids=['11', 'x'], state='4'))
        self.assertEqual(self.sent, [])

    THREAD = {'comments': [
        {'id': 56838, 'author_id': 'uuid-stevan', 'text': 'Root comment', 'created_at': '2026-11-20T10:00:00Z'},
        {'id': 56857, 'parent_id': 56838, 'author_id': 'uuid-johanna', 'text': 'Is this live yet?', 'created_at': '2026-11-20T21:32:00Z'}]}

    def reply(self, reply_to, story=None, **kw):
        return self.call(kickoff.cmd_comment, {'POST': {'id': 99}}, story=story or self.THREAD, story_id='56680', parent=None,
                         reply_to=reply_to, body_file=self.body_file(b'an answer that is long enough'), **kw)

    def test_reply_to_a_reply_lands_under_the_thread_root(self):
        out = self.reply('56857')
        self.assertEqual(self.sent[0][:3], ('POST', '/stories/56680/comments',
                                            {'text': 'an answer that is long enough', 'parent_id': 56838}))
        self.assertIn('comment 99 on #56680', out)

    def test_reply_to_a_root_comment_uses_that_comment(self):
        self.reply('56838')
        self.assertEqual(self.sent[0][2]['parent_id'], 56838)

    def test_reply_to_an_unknown_comment_posts_nothing(self):
        self.assertIn('EXIT 1', self.reply('1'))
        self.assertEqual(self.sent, [])

    def test_reply_to_skips_a_deleted_comment(self):
        story = {'comments': [dict(self.THREAD['comments'][0], deleted=True)]}
        self.assertIn('EXIT 1', self.reply('56838', story=story))
        self.assertEqual(self.sent, [])

    def test_reply_to_and_parent_together_are_refused(self):
        out = self.call(kickoff.cmd_comment, story=self.THREAD, story_id='56680', parent='56838', reply_to='56857',
                        body_file=self.body_file(b'text'))
        self.assertIn('EXIT 1', out)
        self.assertEqual(self.sent, [])

    def test_reply_to_rejects_a_non_digit_id(self):
        self.assertIn('EXIT 1', self.reply('x'))
        self.assertEqual(self.sent, [])

    def top_level(self, story, **kw):
        return self.call(kickoff.cmd_comment, {'POST': {'id': 99}}, story=story, story_id='56680', parent=None,
                         body_file=self.body_file(b'a new topic that is long enough'), **kw)

    def test_top_level_after_a_question_warns_on_stderr_but_still_posts(self):
        out = self.top_level(self.THREAD)
        self.assertIn('comment 99 on #56680', out)
        self.assertEqual(len(self.sent), 1)
        self.assertIn('--reply-to 56857', self.warned.getvalue())

    def test_top_level_after_a_statement_in_the_main_flow_does_not_warn(self):
        self.top_level({'comments': [{'id': 5, 'author_id': 'uuid-x', 'text': 'Deployed.', 'created_at': '2026-11-20T10:00:00Z'}]})
        self.assertEqual(self.warned.getvalue(), '')

    def test_top_level_after_a_thread_reply_warns_even_without_a_question_mark(self):
        story = {'comments': [{'id': 5, 'author_id': 'uuid-x', 'text': 'Root', 'created_at': '2026-11-20T10:00:00Z'},
                              {'id': 6, 'parent_id': 5, 'author_id': 'uuid-x', 'text': 'Reply', 'created_at': '2026-11-20T11:00:00Z'}]}
        self.top_level(story)
        self.assertIn('--reply-to 6', self.warned.getvalue())

    def test_the_devs_own_newest_question_does_not_warn(self):
        story = {'comments': [{'id': 5, 'author_id': kickoff_core.DEV_UUID, 'text': 'Can you check?', 'created_at': '2026-11-20T10:00:00Z'}]}
        self.top_level(story)
        self.assertEqual(self.warned.getvalue(), '')

    def test_a_reply_does_not_warn_and_a_failed_story_read_does_not_block_a_top_level_post(self):
        self.reply('56857')
        self.assertEqual(self.warned.getvalue(), '')
        self.sent.clear()
        with mock.patch.object(kickoff_core, 'api_get', side_effect=http_error(500)), \
                mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}), \
                mock.patch.object(urllib.request, 'urlopen',
                                  lambda req, timeout=None: FakeResponse(b'{"id": 7}')), \
                contextlib.redirect_stdout(io.StringIO()) as buf, contextlib.redirect_stderr(io.StringIO()):
            kickoff.cmd_comment(types.SimpleNamespace(story_id='5', parent=None, reply_to=None,
                                                      body_file=self.body_file(b'a new topic that is long enough')))
        self.assertIn('comment 7 on #5', buf.getvalue())

    def test_cli_registers_reply_to(self):
        with mock.patch.object(sys, 'argv', ['kickoff.py', 'comment', '5', '--body-file', 'b.md', '--reply-to', '9']), \
                mock.patch.object(kickoff, 'cmd_comment') as called:
            kickoff.main()
        self.assertEqual(called.call_args[0][0].reply_to, '9')
        self.assertIsNone(called.call_args[0][0].parent)

    def test_an_abbreviated_body_flag_is_rejected_so_the_hook_sees_every_text(self):
        for sub in ('comment', 'describe'):
            with mock.patch.object(sys, 'argv', ['kickoff.py', sub, '5', '--body', 'b.md']), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                kickoff.main()

    def test_non_ascii_digits_are_not_ids(self):
        self.assertIn('EXIT 1', self.call(kickoff.cmd_comment, story_id='5', parent='²', body_file=self.body_file(b'text')))
        self.assertIn('EXIT 1', self.call(kickoff.cmd_move, story_ids=['٥'], state='4'))
        self.assertEqual(self.sent, [])

    def test_a_timeout_warns_that_the_write_may_have_landed(self):
        def urlopen(req, timeout=None):
            raise TimeoutError('timed out')
        with mock.patch.object(urllib.request, 'urlopen', urlopen), \
                mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}), \
                contextlib.redirect_stdout(io.StringIO()) as buf, self.assertRaises(SystemExit):
            kickoff.cmd_comment(types.SimpleNamespace(story_id='5', parent=None, body_file=self.body_file(b'text')))
        self.assertIn('may have gone through', buf.getvalue())

    def test_cli_registers_the_three_commands(self):
        for argv, fn, attrs in (
                (['comment', '5', '--body-file', 'b.md', '--parent', '9'], 'cmd_comment', {'story_id': '5', 'parent': '9'}),
                (['describe', '5', '--body-file', 'b.md'], 'cmd_describe', {'story_id': '5', 'body_file': 'b.md'}),
                (['move', '5', '6', '--state', 'Testing'], 'cmd_move', {'story_ids': ['5', '6'], 'state': 'Testing'})):
            with mock.patch.object(sys, 'argv', ['kickoff.py'] + argv), mock.patch.object(kickoff, fn) as called:
                kickoff.main()
            for k, v in attrs.items():
                self.assertEqual(getattr(called.call_args[0][0], k), v)


class CreateCommand(unittest.TestCase):
    """create, with urlopen mocked: no story is ever created for real."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sent = []
        skip_stale_guard(self)
        self.body = os.path.join(self.tmp.name, 'body.md')
        with open(self.body, 'wb') as f:
            f.write('Opis → č\n'.encode('utf-8'))

    def tearDown(self):
        self.tmp.cleanup()

    def run_create(self, fail_on=None, **kw):
        """Returns stdout, or 'EXIT n: stdout'. Writes land in self.sent as (method, path, json)."""
        def urlopen(req, timeout=None):
            path = req.full_url.replace(kickoff_core.API, '')
            self.sent.append((req.get_method(), path, json.loads(req.data.decode('utf-8')), req.get_header('Shortcut-token')))
            if path == fail_on:
                raise http_error(422)
            reply = {'id': 99001, 'app_url': 'https://app.shortcut.com/zirtue/story/99001'} if path == '/stories' else {}
            return FakeResponse(json.dumps(reply).encode())

        def api_get(path, token):
            if path == '/workflows':
                return [{'states': [{'id': 7, 'name': 'Backlog'}, {'id': 8, 'name': 'Testing'}]},
                        {'states': [{'id': 9, 'name': 'Testing'}]}]
            return [{'id': 'uuid-dev', 'profile': {'mention_name': 'josipmui'}}, {'id': 'uuid-p', 'profile': {'mention_name': 'peter'}}]
        args = dict(title='FE: Add the thing', body_file=self.body, owner=None, state=None, epic=None,
                    type='feature', label=[], relates=[])
        args.update(kw)
        buf = io.StringIO()
        with mock.patch.object(urllib.request, 'urlopen', urlopen), \
                mock.patch.object(kickoff_core, 'api_get', api_get), \
                mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 'sekrit-token'}), \
                contextlib.redirect_stdout(buf):
            try:
                kickoff.cmd_create(types.SimpleNamespace(**args))
            except SystemExit as e:
                return f'EXIT {e.code}: {buf.getvalue()}'
        return buf.getvalue()

    def test_minimal_create_posts_the_pinned_team_and_default_state_and_prints_id_and_url(self):
        out = self.run_create()
        self.assertEqual(self.sent, [('POST', '/stories', {
            'name': 'FE: Add the thing', 'description': 'Opis → č\n', 'story_type': 'feature',
            'group_id': kickoff_core.ENG_TEAM_ID, 'workflow_state_id': kickoff_core.ENG_TODO_STATE_ID}, 'sekrit-token')])
        self.assertIn('#99001 created: https://app.shortcut.com/zirtue/story/99001', out)
        self.assertNotIn('sekrit-token', out)

    def test_every_option_lands_in_the_payload_and_each_relates_becomes_a_link(self):
        out = self.run_create(owner='josipmui', state='Backlog', epic='53696', type='bug',
                              label=['fe', 'urgent'], relates=['56709', '56710'])
        story = self.sent[0][2]
        self.assertEqual((story['owner_ids'], story['workflow_state_id'], story['epic_id'], story['story_type'], story['labels']),
                         (['uuid-dev'], 7, 53696, 'bug', [{'name': 'fe'}, {'name': 'urgent'}]))
        self.assertEqual([s[:3] for s in self.sent[1:]], [
            ('POST', '/story-links', {'subject_id': 99001, 'object_id': 56709, 'verb': 'relates to'}),
            ('POST', '/story-links', {'subject_id': 99001, 'object_id': 56710, 'verb': 'relates to'})])
        self.assertIn('#99001 relates to #56710', out)

    def test_bad_input_fails_before_any_request(self):
        for kw in ({'title': '  '}, {'title': 'two\nlines'}, {'relates': ['x']}, {'epic': '5a'},
                   {'state': 'Testing'}, {'state': 'Nowhere'}, {'owner': 'nobody'},
                   {'body_file': os.path.join(self.tmp.name, 'nope.md')}):
            self.assertIn('EXIT 1', self.run_create(**kw), kw)
        self.assertEqual(self.sent, [])

    def test_duplicate_relates_ids_link_once(self):
        self.run_create(relates=['56709', '56709', '056709'])
        self.assertEqual([s[1] for s in self.sent], ['/stories', '/story-links'])

    def test_an_unreachable_relates_story_stops_everything_before_the_post(self):
        def api_get(path, token):
            raise http_error(404)
        with mock.patch.object(kickoff_core, 'api_get', api_get), mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}), \
                mock.patch.object(urllib.request, 'urlopen', side_effect=AssertionError('posted')), \
                contextlib.redirect_stdout(io.StringIO()) as buf, self.assertRaises(SystemExit):
            kickoff.cmd_create(types.SimpleNamespace(title='T', body_file=self.body, owner=None, state=None, epic=None,
                                                     type='feature', label=[], relates=['5']))
        self.assertIn('nothing created', buf.getvalue())

    def test_a_failed_story_post_exits_nonzero_and_links_nothing(self):
        out = self.run_create(fail_on='/stories', relates=['56709'])
        self.assertIn('HTTP 422', out)
        self.assertEqual([s[1] for s in self.sent], ['/stories'])

    def test_a_failed_link_keeps_the_created_id_in_the_output(self):
        out = self.run_create(fail_on='/story-links', relates=['56709'])
        self.assertIn('#99001 created', out)
        self.assertIn('EXIT 1', out)

    def test_cli_registers_create_and_rejects_an_abbreviated_flag(self):
        argv = ['kickoff.py', 'create', '--title', 'T', '--body-file', 'b.md', '--label', 'a', '--label', 'b',
                '--relates', '5', '--relates', '6', '--epic', '9', '--type', 'chore', '--owner', 'peter', '--state', 'Backlog']
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(kickoff, 'cmd_create') as called:
            kickoff.main()
        a = called.call_args[0][0]
        self.assertEqual((a.title, a.label, a.relates, a.epic, a.type, a.owner, a.state),
                         ('T', ['a', 'b'], ['5', '6'], '9', 'chore', 'peter', 'Backlog'))
        with mock.patch.object(sys, 'argv', ['kickoff.py', 'create', '--ti', 'T', '--body-file', 'b.md']), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            kickoff.main()
        with mock.patch.object(sys, 'argv', ['kickoff.py', 'create', '--title', 'T', '--body-file', 'b.md', '--type', 'epic']), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            kickoff.main()


class StaleGuard(unittest.TestCase):
    """comment / describe / create refuse to post text approved before someone else touched the ticket."""
    BOB = 'uuid-bob'
    APPROVED = '2026-11-17T08:00:00.000Z'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sent = []
        self.orig_state = kickoff_core.STATE_DIR
        kickoff_core.STATE_DIR = os.path.join(self.tmp.name, 'state')
        self.body = os.path.join(self.tmp.name, 'body.md')
        with open(self.body, 'wb') as f:
            f.write(b'Merged and ready to be tested.\n')
        self.story = {'workflow_state_id': 1, 'comments': []}
        self.history = []

    def tearDown(self):
        kickoff_core.STATE_DIR = self.orig_state
        self.tmp.cleanup()

    def approve(self, at, text='Merged and ready to be tested.'):
        os.makedirs(os.path.join(kickoff_core.STATE_DIR, 'approvals'), exist_ok=True)
        kickoff_core.save(f'approvals/{kickoff_writes.body_key(text)}.json', {'approved_at': at})

    def comment(self, by, at, text='tested, it fails'):
        return {'author_id': by, 'created_at': at, 'updated_at': at, 'text': text}

    def call(self, fn, **kw):
        def urlopen(req, timeout=None):
            self.sent.append((req.get_method(), req.full_url.replace(kickoff_core.API, '')))
            return FakeResponse(json.dumps({'id': 99001, 'updated_at': 'x'}).encode())

        def api_get(path, token):
            if path == '/workflows':
                return [{'states': [{'id': 1, 'name': 'To Do'}, {'id': 2, 'name': 'Testing'}]}]
            if path == '/members':
                return [{'id': self.BOB, 'profile': {'mention_name': 'lenar'}},
                        {'id': kickoff_core.DEV_UUID, 'profile': {'mention_name': 'josipmui'}}]
            if path.endswith('/history'):
                return self.history
            return self.story
        args = dict(story_id='56709', parent=None, body_file=self.body, approved_at=None)
        args.update(kw)
        buf = io.StringIO()
        with mock.patch.object(urllib.request, 'urlopen', urlopen), mock.patch.object(kickoff_core, 'api_get', api_get), \
                mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}), contextlib.redirect_stdout(buf):
            try:
                fn(types.SimpleNamespace(**args))
            except SystemExit as e:
                return f'EXIT {e.code}: {buf.getvalue()}'
        return buf.getvalue()

    def test_a_comment_by_someone_else_after_approval_refuses_the_post_and_names_it(self):
        self.approve(self.APPROVED)
        self.story['comments'] = [self.comment(self.BOB, '2026-11-17T09:30:00Z', 'Tested: modal is off on desktop')]
        out = self.call(kickoff.cmd_comment)
        self.assertIn('EXIT 1', out)
        self.assertIn('REFUSED', out)
        self.assertIn('lenar', out)
        self.assertIn('2026-11-17 09:30', out)
        self.assertIn('modal is off on desktop', out)
        self.assertEqual(self.sent, [])

    def test_the_same_comment_posts_when_it_came_before_the_approval(self):
        self.approve(self.APPROVED)
        self.story['comments'] = [self.comment(self.BOB, '2026-11-17T07:59:00Z')]
        self.assertIn('comment 99001 on #56709', self.call(kickoff.cmd_comment))
        self.assertEqual(self.sent, [('POST', '/stories/56709/comments')])

    def test_a_later_approval_lets_the_post_through(self):
        self.story['comments'] = [self.comment(self.BOB, '2026-11-17T09:30:00Z')]
        self.approve('2026-11-17T09:31:00.000Z')
        self.assertIn('comment 99001', self.call(kickoff.cmd_comment))

    def test_a_comment_in_the_same_second_as_a_millisecond_approval_counts_as_newer(self):
        # Shortcut stamps have whole seconds; the hook's record has milliseconds, so a later comment in
        # that second reads as '...:00Z' and must not look older than '...:00.500Z'.
        self.approve('2026-11-17T08:00:00.500Z')
        self.story['comments'] = [self.comment(self.BOB, '2026-11-17T08:00:00Z')]
        self.assertIn('REFUSED', self.call(kickoff.cmd_comment))
        self.assertEqual(self.sent, [])

    def test_the_dev_own_comment_and_a_deleted_one_do_not_count(self):
        self.approve(self.APPROVED)
        self.story['comments'] = [self.comment(kickoff_core.DEV_UUID, '2026-11-17T09:30:00Z'),
                                  dict(self.comment(self.BOB, '2026-11-17T09:40:00Z'), deleted=True)]
        self.assertIn('comment 99001', self.call(kickoff.cmd_comment))

    def test_a_state_move_by_someone_else_refuses_describe_with_the_old_and_new_state(self):
        self.approve(self.APPROVED)
        self.history = [{'changed_at': '2026-11-17T09:00:00Z', 'member_id': self.BOB, 'actions': [
            {'entity_type': 'story', 'changes': {'workflow_state_id': {'old': 1, 'new': 2}}}]}]
        out = self.call(kickoff.cmd_describe)
        self.assertIn('state move by lenar', out)
        self.assertIn('To Do -> Testing', out)
        self.assertEqual(self.sent, [])

    def test_a_description_edit_by_someone_else_refuses_and_a_memberless_event_counts_as_automation(self):
        # Shape read live from /stories/56709/history on 2026-11-17: story/update with changes.description.
        self.approve(self.APPROVED)
        self.history = [{'changed_at': '2026-11-17T09:00:00Z', 'member_id': self.BOB, 'actions': [
            {'entity_type': 'story', 'action': 'update', 'changes': {'description': {'old': 'a', 'new': 'b'}}}]}]
        self.assertIn('description edit by lenar', self.call(kickoff.cmd_comment))
        self.history[0].pop('member_id')
        self.assertIn('description edit by automation', self.call(kickoff.cmd_comment))
        self.assertEqual(self.sent, [])

    def test_a_follower_or_link_change_does_not_refuse(self):
        self.approve(self.APPROVED)
        self.history = [{'changed_at': '2026-11-17T09:00:00Z', 'member_id': self.BOB, 'actions': [
            {'entity_type': 'story', 'action': 'update', 'changes': {'follower_ids': {'adds': ['x']}}}]}]
        self.assertIn('comment 99001', self.call(kickoff.cmd_comment))

    def test_the_hash_matches_the_one_the_outbound_hook_computes(self):
        import hashlib
        text = '  Merged,\r\n  ready   to test.\n'
        self.assertEqual(kickoff_writes.body_key(text), hashlib.sha256(b'Merged, ready to test.').hexdigest())

    def test_a_state_move_by_the_dev_does_not_count(self):
        self.approve(self.APPROVED)
        self.history = [{'changed_at': '2026-11-17T09:00:00Z', 'member_id': kickoff_core.DEV_UUID, 'actions': [
            {'entity_type': 'story', 'changes': {'workflow_state_id': {'old': 1, 'new': 2}}}]}]
        self.assertIn('description updated', self.call(kickoff.cmd_describe))

    def test_no_record_and_no_flag_refuses_and_the_flag_supplies_the_time(self):
        self.story['comments'] = [self.comment(self.BOB, '2026-11-10T09:30:00Z')]
        out = self.call(kickoff.cmd_comment)
        self.assertIn('EXIT 1', out)
        self.assertIn('--approved-at', out)
        self.assertIn('EXIT 1', self.call(kickoff.cmd_comment, approved_at='2026-11-10T08:00:00Z'))
        self.assertIn('EXIT 1', self.call(kickoff.cmd_comment, approved_at='not a time'))
        self.assertIn('comment 99001', self.call(kickoff.cmd_comment, approved_at='2026-11-11T00:00:00Z'))
        self.assertEqual(len(self.sent), 1)

    def test_a_future_approved_at_cannot_skip_the_check(self):
        self.story['comments'] = [self.comment(self.BOB, '2026-11-10T09:30:00Z')]
        out = self.call(kickoff.cmd_comment, approved_at='2099-01-01T00:00:00Z')
        self.assertIn('future', out)
        self.assertEqual(self.sent, [])

    def test_a_history_in_an_unexpected_shape_refuses_instead_of_assuming_no_activity(self):
        self.approve(self.APPROVED)
        self.history = {'message': 'oops'}
        self.assertIn('EXIT 1', self.call(kickoff.cmd_comment))
        self.assertEqual(self.sent, [])

    def test_a_comment_edited_after_approval_counts_by_its_updated_at(self):
        self.approve(self.APPROVED)
        c = self.comment(self.BOB, '2026-11-17T07:00:00Z')
        c['updated_at'] = '2026-11-17T09:00:00Z'
        self.story['comments'] = [c]
        self.assertIn('REFUSED', self.call(kickoff.cmd_comment))

    def test_create_without_relates_checks_nothing(self):
        self.story['comments'] = [self.comment(self.BOB, '2026-11-17T09:30:00Z')]
        out = self.call(kickoff.cmd_create, title='T', owner=None, state=None, epic=None, type='feature', label=[], relates=[])
        self.assertIn('#99001 created', out)

    def test_an_unreadable_ticket_refuses_instead_of_posting_blind(self):
        self.approve(self.APPROVED)
        with mock.patch.object(kickoff_core, 'api_get', side_effect=http_error(500)), \
                mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}), \
                mock.patch.object(urllib.request, 'urlopen', side_effect=AssertionError('posted')), \
                contextlib.redirect_stdout(io.StringIO()) as buf, self.assertRaises(SystemExit):
            kickoff.cmd_comment(types.SimpleNamespace(story_id='5', parent=None, body_file=self.body, approved_at=None))
        self.assertIn('nothing posted', buf.getvalue())

    def test_create_checks_each_relates_story_before_creating(self):
        self.approve(self.APPROVED)
        self.story['comments'] = [self.comment(self.BOB, '2026-11-17T09:30:00Z')]
        out = self.call(kickoff.cmd_create, title='T', owner=None, state=None, epic=None, type='feature', label=[],
                        relates=['56709'])
        self.assertIn('REFUSED', out)
        self.assertEqual(self.sent, [])

    def test_cli_accepts_approved_at_on_the_three_posting_commands(self):
        for argv, fn in ((['comment', '5', '--body-file', 'b.md', '--approved-at', 'T'], 'cmd_comment'),
                         (['describe', '5', '--body-file', 'b.md', '--approved-at', 'T'], 'cmd_describe'),
                         (['create', '--title', 'T', '--body-file', 'b.md', '--approved-at', 'T'], 'cmd_create')):
            with mock.patch.object(sys, 'argv', ['kickoff.py'] + argv), mock.patch.object(kickoff, fn) as called:
                kickoff.main()
            self.assertEqual(called.call_args[0][0].approved_at, 'T')


if __name__ == '__main__':
    unittest.main()
