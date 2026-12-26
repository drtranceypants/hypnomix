"""Run a piece of JavaScript in node against the page's real scripts and tests/_fakeengine.js.

`run(case, body)` writes `body` (which has `P` = the page with `P.E` the fake engine, `P.HX`, `P.load([...scripts])`, and
`out(value)` to hand back JSON) into a temporary folder, runs it with the engine found by tests/_jscheck.py and returns
the JSON the script gave. It skips (visibly) when no JavaScript engine is here, and fails with the script's own output."""
import json
import subprocess
import tempfile
from pathlib import Path

from tests import _jscheck, _timeouts

REPO = Path(__file__).resolve().parent.parent
DAW_JS = REPO / "hypnomix" / "app" / "daw" / "js"
FIXTURE = REPO / "tests" / "fixtures" / "engine_tools_0.6.2.json"
FAKE = REPO / "tests" / "_fakeengine.js"

PRELUDE = """'use strict';
const FE = require(%(fake)s);
const P = FE.page(%(fixture)s, %(js)s);
const E = P.E, HX = P.HX;
let __out;
const out = (v) => { __out = v; };
const run = async (f) => { try { await f(); } catch (e) { console.log('FAIL ' + (e && e.stack || e)); process.exit(2); }
  console.log('RESULT ' + JSON.stringify(__out)); };
"""


def run(case, body, timeout=60):
    cmd = _jscheck.need_runner(case)
    head = PRELUDE % {"fake": json.dumps(FAKE.as_posix()), "fixture": json.dumps(FIXTURE.as_posix()), "js": json.dumps(DAW_JS.as_posix())}
    with tempfile.TemporaryDirectory(prefix="hypnomix-pagejs-") as td:
        f = Path(td) / "case.js"
        f.write_text(head + body + "\n", encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(timeout), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")]
    case.assertTrue(lines, r.stdout + "\n" + r.stderr)
    return json.loads(lines[-1][len("RESULT "):])
