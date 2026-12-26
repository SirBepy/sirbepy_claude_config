"""Self-test for cc_broker.py. Run: python test_cc_broker.py"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cc_broker  # noqa: E402

# A stand-in for the Conductor repo's cc_api.py: echoes its arguments back as the broker would.
FAKE_CC_API = '''
CALLS = []
ANSWER = {"ok": True, "status": 200, "body": "{}"}
def call(service, path, method=None, body=None, out_file=None, download=False):
    CALLS.append((service, path, method, body))
    return ANSWER
'''


class CcBrokerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        script = Path(self.dir.name) / "cc_api.py"
        script.write_text(FAKE_CC_API, encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"CC_API_PY": str(script)})
        self.env.start()
        cc_broker._cc_api_module = None
        self.fake = cc_broker._cc_api()

    def tearDown(self):
        self.env.stop()
        cc_broker._cc_api_module = None
        self.dir.cleanup()

    def test_forwards_service_path_method_and_body(self):
        self.fake.ANSWER = {"ok": True, "status": 201, "body": '{"id": 7}'}
        self.assertEqual(cc_broker.request("shortcut", "POST", "/api/v3/x", {"a": 1}), (201, '{"id": 7}'))
        self.assertEqual(self.fake.CALLS, [("shortcut", "/api/v3/x", "POST", {"a": 1})])

    def test_upstream_error_returns_its_status(self):
        self.fake.ANSWER = {"ok": False, "status": 404, "error": "upstream answered 404: nope"}
        self.assertEqual(cc_broker.request("shortcut", "GET", "/api/v3/stories/1"), (404, "upstream answered 404: nope"))

    def test_broker_refusal_raises_with_its_code(self):
        self.fake.ANSWER = {"ok": False, "code": "service_not_bound", "error": "add shortcut to broker_services"}
        with self.assertRaisesRegex(cc_broker.BrokerError, r"\[service_not_bound\].*broker_services"):
            cc_broker.request("shortcut", "GET", "/api/v3/members")

    def test_truncated_answer_raises_instead_of_returning_half_a_body(self):
        self.fake.ANSWER = {"ok": True, "status": 200, "body": '{"data": [', "truncated": True}
        with self.assertRaises(cc_broker.BrokerError):
            cc_broker.request("shortcut", "GET", "/api/v3/search/stories")

    def test_missing_cc_api_names_the_override(self):
        cc_broker._cc_api_module = None
        with mock.patch.dict(os.environ, {"CC_API_PY": str(Path(self.dir.name) / "absent.py")}):
            with self.assertRaisesRegex(cc_broker.BrokerError, "CC_API_PY"):
                cc_broker.request("shortcut", "GET", "/api/v3/members")


if __name__ == "__main__":
    unittest.main()
