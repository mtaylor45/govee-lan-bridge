"""Tests for version.py and the version surfaced in GET /api/status.

The ``/api/status`` ``"version"`` key is added by the Sprint 5 bridge
patch (``docs/sprint5-patches/worker-d-patch.md``). Until the
coordinator applies it, that test skips; the ``version.py`` tests
run regardless.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridge  # noqa: E402
from version import VERSION  # noqa: E402

SEMVER_LIKE = re.compile(r"^\d+\.\d+\.\d+$")


class VersionConstantTestCase(unittest.TestCase):
    def test_version_is_defined(self):
        self.assertIsInstance(VERSION, str)
        self.assertTrue(VERSION, "VERSION must not be empty")

    def test_version_is_semver_like(self):
        self.assertRegex(VERSION, SEMVER_LIKE,
                         "VERSION must look like X.Y.Z, got %r" % VERSION)

    def test_version_matches_changelog(self):
        changelog = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "CHANGELOG.md")
        with open(changelog) as f:
            text = f.read()
        self.assertIn("## %s " % VERSION, text,
                      "CHANGELOG.md should have a ## %s entry" % VERSION)


class StatusVersionTestCase(unittest.TestCase):
    def setUp(self):
        self.client = bridge.app.test_client()

    def test_status_reports_version(self):
        resp = self.client.get("/api/status")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        if "version" not in body:
            self.skipTest("version key not in /api/status yet "
                          "(Sprint 5 bridge patch not applied)")
        self.assertEqual(body["version"], VERSION)
        self.assertRegex(body["version"], SEMVER_LIKE)


if __name__ == "__main__":
    unittest.main()
