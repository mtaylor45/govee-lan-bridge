"""Tests for the service worker's app-shell list (static/sw.js).

``cache.addAll`` rejects when any one path fails, and then the worker
never installs, so a single wrong path silently removes offline
support. These tests request every listed path from the bridge.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bridge  # noqa: E402


def _shell_assets():
    with open(os.path.join(ROOT, "static", "sw.js"), encoding="utf-8") as f:
        source = f.read()
    block = re.search(r"SHELL_ASSETS = \[(.*?)\]", source, re.S).group(1)
    return re.findall(r'"([^"]+)"', block)


class ShellAssetsTestCase(unittest.TestCase):
    def test_every_shell_asset_is_served(self):
        client = bridge.app.test_client()
        assets = _shell_assets()
        self.assertIn("/", assets)
        for path in assets:
            with self.subTest(path=path):
                self.assertTrue(path.startswith("/"), path)
                resp = client.get(path)
                self.assertEqual(resp.status_code, 200)
                resp.close()


if __name__ == "__main__":
    unittest.main()
