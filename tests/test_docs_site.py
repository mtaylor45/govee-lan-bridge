"""Tests for the static docs site (docs/site/) and its bridge route.

The docs site is static HTML only — no build step, no dependency —
so it must be readable by opening the files directly (file://).
These tests check the files exist, every internal link resolves to
a real file, no page depends on an external script / stylesheet /
CDN, and (once the Sprint 5 bridge patch lands) the bridge serves
the site at /docs.

The served-docs test skips until the coordinator applies
``docs/sprint5-patches/worker-d-patch.md``; the file/link tests run
regardless.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridge  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.join(ROOT, "docs", "site")

PAGES = ["index.html", "setup.html", "first-show.html",
         "troubleshooting.html"]

HREF_RE = re.compile(r'href="([^"]+)"')

DOCS_ROUTE = any(str(rule).startswith("/docs")
                 for rule in bridge.app.url_map.iter_rules())


def _read(page):
    with open(os.path.join(SITE_DIR, page)) as f:
        return f.read()


class DocsSiteFilesTestCase(unittest.TestCase):
    def test_all_pages_exist(self):
        for page in PAGES:
            path = os.path.join(SITE_DIR, page)
            self.assertTrue(os.path.isfile(path), "missing %s" % path)

    def test_every_internal_link_resolves(self):
        for page in PAGES:
            text = _read(page)
            for href in HREF_RE.findall(text):
                if href.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                target = os.path.normpath(os.path.join(SITE_DIR, href))
                self.assertTrue(
                    os.path.isfile(target),
                    "%s links to %s, which does not exist" % (page, href))

    def test_no_external_scripts_or_stylesheets(self):
        # file:// readability: no CDN, no JS framework, no remote asset.
        # (Plain <a href="https://…"> links are fine; only loaded
        # resources — script/link/img — must be local or absent.)
        asset_re = re.compile(
            r'<(?:script[^>]*\ssrc|link[^>]*\shref|img[^>]*\ssrc)="([^"]+)"')
        for page in PAGES:
            text = _read(page)
            self.assertNotIn("<script", text,
                             "%s must not load scripts" % page)
            for href in asset_re.findall(text):
                self.assertFalse(href.startswith(("http://", "https://")),
                                 "%s loads remote asset %s"
                                 % (page, href))
            self.assertNotIn('rel="stylesheet"', text,
                             "%s must use inline CSS only" % page)

    def test_pages_have_a_title_and_nav(self):
        for page in PAGES:
            text = _read(page)
            self.assertIn("<title>", text, "%s has no <title>" % page)
            for other in PAGES:
                self.assertIn('href="%s"' % other, text,
                              "%s has no nav link to %s" % (page, other))

    def test_no_windows_or_exe_references(self):
        # Docker-only project: no Windows/.exe install path anywhere.
        # "Windows" may still appear in sentences that say it is NOT
        # supported (e.g. "Docker Desktop on macOS and Windows does
        # not support host networking") — those are allowed.
        for page in PAGES:
            text = _read(page)
            self.assertNotIn(".exe", text, "%s mentions .exe" % page)
            for sentence in re.split(r"[.\n]", text):
                if "Windows" in sentence:
                    self.assertTrue(
                        any(neg in sentence for neg in
                            ("does not support", "cannot", "Not ",
                             "is out", "not ")),
                        "%s mentions Windows as a supported host: %r"
                        % (page, sentence.strip()))


@unittest.skipUnless(DOCS_ROUTE,
                     "Sprint 5 bridge patch not applied yet "
                     "(docs/sprint5-patches/worker-d-patch.md)")
class DocsRouteTestCase(unittest.TestCase):
    def setUp(self):
        self.client = bridge.app.test_client()

    def test_docs_index_served(self):
        resp = self.client.get("/docs")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Govee LAN Bridge", resp.get_data(as_text=True))

    def test_docs_pages_served(self):
        for page in PAGES[1:]:
            resp = self.client.get("/docs/" + page)
            self.assertEqual(resp.status_code, 200, "/docs/" + page)
            self.assertIn("Govee LAN Bridge", resp.get_data(as_text=True))

    def test_docs_unknown_page_404s(self):
        self.assertEqual(self.client.get("/docs/nope.html").status_code, 404)


if __name__ == "__main__":
    unittest.main()
