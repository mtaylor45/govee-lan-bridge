"""The UI's pixel-strip renderer (static/segments.js) must match
segments.render() frame for frame. Skips when Node.js is not installed.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import segments as seg  # noqa: E402

CASES = []
for eff in seg.EFFECTS:
    for n in (1, 4, 8, 23, 120):
        for t in (0, 0.49, 1.0, 7.3, 61.25):
            for extra in ({}, {"reverse": True, "bounce": True, "size": 3,
                               "gap": 4, "tail": 2, "speed": 0},
                          {"colors": ["#123456"], "speed": 11.5}):
                params = {"colors": ["#ff0000", "#00ff80", "#3020ff"],
                          "pixels": ["#ff0000", "#00ff00"]}
                params.update(extra)
                CASES.append((eff, n, t, params))

JS = """
const S = require(process.argv[process.argv.length - 1]);
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = cases.map(([e, n, t, p]) => S.render(e, n, t, S.normalise(p)));
process.stdout.write(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node not installed")
class JsParityTestCase(unittest.TestCase):
    def test_js_render_matches_python(self):
        res = subprocess.run(
            ["node", "-e", JS, os.path.join(ROOT, "static", "segments.js")],
            input=json.dumps(CASES), capture_output=True, text=True,
            check=True)
        js = json.loads(res.stdout)
        for (eff, n, t, params), got in zip(CASES, js):
            want = [list(c) for c in seg.render(
                eff, n, t, seg.normalise_params(params))]
            self.assertEqual(got, want, (eff, n, t, params))


if __name__ == "__main__":
    unittest.main()
