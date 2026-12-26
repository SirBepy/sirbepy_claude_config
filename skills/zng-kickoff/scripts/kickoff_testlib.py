"""Helpers shared by the kickoff test files."""
import contextlib
import io
import tempfile
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kickoff  # noqa: E402
import kickoff_core  # noqa: E402


def run(fn, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fn(types.SimpleNamespace(**kw))
    return out.getvalue()


def http_error(code):
    return urllib.error.HTTPError('https://x', code, 'err', {}, io.BytesIO(b'{}'))


class FakeResponse(io.BytesIO):
    pass


class StateDirCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig = kickoff_core.STATE_DIR
        kickoff_core.STATE_DIR = self.tmp.name

    def tearDown(self):
        kickoff_core.STATE_DIR = self.orig
        self.tmp.cleanup()
