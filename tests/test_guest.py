"""Guest view + accessibility tests — Sprint 4, worker C.

``static/guest.html`` is the read-only guest page (served at
``GET /guest`` by the backend worker's route — see the note on
``test_guest_route_returns_html`` below) and ``static/index.html``
is audited here for the accessibility properties Sprint 4 promises:
the reduced-motion toggle id, and text labels (not colour alone)
for the dashboard state.

Run from the project root:  python3 -m unittest discover -s tests -v

Stdlib unittest only; the route test drives ``bridge.app`` through
Flask's test client with no lights, network, or Music Assistant.
The static-file tests read the HTML from disk, so they run even
without the bridge import.
"""

import os
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUEST_PATH = os.path.join(ROOT, "static", "guest.html")
INDEX_PATH = os.path.join(ROOT, "static", "index.html")

# The only endpoints the guest page may call. It must never call a
# mutating route, and it must never call an endpoint outside this set.
ALLOWED_GUEST_ENDPOINTS = {
    "/api/status",
    "/api/schedule/next",
    "/api/shows/status",
    "/api/sequences/status",
    "/api/preview",
}

# Matches a fetch() whose options carry a mutating HTTP method, e.g.
# fetch(url, {method: "POST"}) — the guest page must contain none.
MUTATING_FETCH_RE = re.compile(
    r"fetch\s*\([^)]*method\s*:\s*[\"'](POST|PUT|PATCH|DELETE)[\"']",
    re.IGNORECASE | re.DOTALL)
# Matches a <form> whose method mutates state.
MUTATING_FORM_RE = re.compile(
    r"<form[^>]*method\s*=\s*[\"'](POST|PUT|PATCH|DELETE)[\"']",
    re.IGNORECASE)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class TestGuestPageStatic(unittest.TestCase):
    """Static guarantees on static/guest.html (no server needed)."""

    def setUp(self):
        self.html = _read(GUEST_PATH)

    def test_guest_page_exists_and_is_standalone_html(self):
        self.assertIn("<!DOCTYPE html>", self.html)
        self.assertIn("<html lang=\"en\">", self.html)
        self.assertIn("Guest view", self.html)

    def test_guest_page_states_it_is_read_only(self):
        self.assertIn("Read-only", self.html)
        self.assertIn("cannot change the lights", self.html)

    def test_guest_page_has_no_mutating_fetch(self):
        self.assertIsNone(
            MUTATING_FETCH_RE.search(self.html),
            "guest.html must not fetch() with POST/PUT/PATCH/DELETE")

    def test_guest_page_has_no_mutating_form(self):
        self.assertIsNone(
            MUTATING_FORM_RE.search(self.html),
            "guest.html must not contain a form with a mutating method")
        # Stronger: the guest page has no form at all.
        self.assertNotIn("<form", self.html.lower())

    def test_guest_page_has_no_mutating_controls(self):
        # No buttons or inputs of any kind — nothing here can act.
        self.assertNotIn("<button", self.html.lower())
        self.assertNotIn("<input", self.html.lower())

    def test_guest_page_references_only_allowed_get_endpoints(self):
        refs = set(re.findall(r"/api/[a-z0-9/_-]+", self.html))
        self.assertTrue(refs, "guest.html should poll at least one API endpoint")
        self.assertEqual(
            refs, ALLOWED_GUEST_ENDPOINTS,
            "guest.html references endpoints outside the allowed GET set: "
            + ", ".join(sorted(refs - ALLOWED_GUEST_ENDPOINTS)))
        # Each reference must sit in a plain fetch(url) — no options
        # object, so the method can only be the default GET.
        for ref in refs:
            self.assertRegex(self.html, r'fetch\("' + re.escape(ref) + r'"\)')

    def test_guest_page_has_no_external_script_or_style(self):
        self.assertNotIn("<script src", self.html)
        self.assertNotIn("<link", self.html)
        self.assertNotRegex(self.html, r'(?:src|href)\s*=\s*["\']https?://')

    def test_guest_page_handles_the_no_show_case(self):
        self.assertIn("No show running", self.html)
        self.assertIn("No show scheduled", self.html)

    def test_guest_page_state_is_text_not_colour_only(self):
        # The house-state badge carries the state as text ("Show" /
        # "Attract" / "Off"), not just a colour class.
        self.assertIn('id="state-badge"', self.html)
        self.assertIn("The show is on.", self.html)
        self.assertIn("Idle", self.html)


class TestGuestRoute(unittest.TestCase):
    """GET /guest served by bridge.app (Flask test client)."""

    def test_guest_route_returns_html(self):
        # BLOCKED until the backend worker (Sprint 4) adds the route:
        #   @app.route("/guest")
        #   def guest():
        #       return send_from_directory(STATIC_DIR, "guest.html")
        # mirroring the existing "/" route in bridge.py. Until then
        # this returns 404 and the failure is the backend patch
        # being unapplied, not a fault in guest.html.
        import bridge
        client = bridge.app.test_client()
        resp = client.get("/guest")
        self.assertEqual(resp.status_code, 200,
                         "GET /guest must return 200 once the backend "
                         "worker's route is applied (404 until then)")
        self.assertIn("text/html", resp.content_type)
        self.assertIn(b"Guest view", resp.data)
        self.assertIn(b"Read-only", resp.data)


class TestIndexAccessibility(unittest.TestCase):
    """Accessibility properties of static/index.html (Sprint 4).

    These assert on strings that must exist in the file as shipped.
    The reduce-motion toggle is owned by another Sprint 4 worker;
    until that worker's patch lands, test_index_has_reduce_motion_toggle
    fails — that failure means the toggle is not yet in the file,
    not that this audit is wrong.
    """

    def setUp(self):
        self.html = _read(INDEX_PATH)

    def test_index_has_reduce_motion_toggle(self):
        self.assertTrue('id="reduce-motion-toggle"' in self.html,
                      "reduced-motion toggle (id=reduce-motion-toggle) "
                      "not in index.html yet — owned by the Sprint 4 "
                      "accessibility worker; re-run after integration")

    def test_index_dashboard_state_has_text_labels(self):
        # The show-state badge carries the state as visible text.
        self.assertIn('id="showstate-badge">off<', self.html)
        # The connection indicator has a text sibling, not just a dot.
        self.assertIn('id="conn-text"', self.html)
        # The show-state note and the schedule next-run line are text.
        self.assertIn('id="showstate-note"', self.html)
        self.assertIn('id="sched-next"', self.html)

    def test_index_emergency_stop_is_one_tap(self):
        # The header button calls the stop directly, with no arming step.
        self.assertRegex(self.html,
                         r'id="estop-btn" onclick="emergencyStop\(\)"')
        self.assertNotIn("Tap again to confirm stop", self.html)

    def test_index_schedule_days_match_the_scheduler(self):
        # scheduler.py counts from Monday (Mon=0). The page once counted
        # from Sunday, so a run set for Friday played on Saturday.
        for value, day in enumerate(("Mon", "Tue", "Wed", "Thu",
                                     "Fri", "Sat", "Sun")):
            self.assertIn('<input type="checkbox" value="%d"> %s</label>'
                          % (value, day), self.html)
        self.assertIn('const DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", '
                      '"Fri", "Sat", "Sun"]', self.html)

    def test_index_reads_schedule_entries(self):
        # GET /api/schedule answers {"entries": [...]}, not a bare list.
        self.assertIn("(r && r.entries)", self.html)

    def test_index_theme_choices_and_default(self):
        for value in ("auto", "day", "night"):
            self.assertIn('role="radio" data-value="%s"' % value, self.html)
        ui = _read(os.path.join(ROOT, "static", "lightwright-ui.js"))
        self.assertIn('theme: "night"', ui)   # dark unless chosen otherwise

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_scripts_parse(self):
        # One stray character stops the whole page, and nothing else here
        # runs the scripts.
        blocks = re.findall(r"<script>(.*?)</script>", self.html, re.S)
        blocks += [_read(os.path.join(ROOT, "static", n))
                   for n in ("lightwright-ui.js", "house.js", "sw.js")]
        self.assertGreater(len(blocks), 5)
        for code in blocks:
            r = subprocess.run(["node", "--check", "-"], input=code,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[:400])

    def test_index_uses_icons_not_emoji(self):
        # Emoji look different on every device and are read aloud.
        found = re.findall("[\u2600-\u27bf\ufe0f"
                           "\U0001f000-\U0001faff]", self.html)
        self.assertEqual(found, [])
        icons = _read(os.path.join(ROOT, "static", "icons.svg"))
        used = set(re.findall(r'icons\.svg#([a-z]+)"', self.html))
        used |= set(re.findall(r'\bic\("([a-z]+)"\)', self.html))
        for name in used:
            self.assertIn('<symbol id="%s"' % name, icons)

    def test_index_strobe_warnings_exist_before_strobe_can_start(self):
        # Strobe is labelled opt-in with its caps in the preset form,
        # the auto-DJ form, and the sequence step editor, and the
        # pattern picker marks strobe as flashing.
        self.assertIn("Enable strobe (opt-in; capped at 4 Hz, 8 Hz hard)",
                      self.html)
        self.assertIn("Allow strobe in auto-DJ (opt-in; capped at 4 Hz, 8 Hz hard)",
                      self.html)
        self.assertIn("Strobe — flash on the beat", self.html)
        self.assertIn("flashing, strobe off", self.html)


if __name__ == "__main__":
    unittest.main()
