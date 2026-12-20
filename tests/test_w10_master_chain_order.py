"""Master chain order: a new plug-in goes before the TRAILING run of limiters/meters only."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "hypnomix" / "app" / "daw" / "js" / "live.js"


def run(case, expr):
    from tests import _jscheck
    src = LIVE.read_text(encoding="utf-8")
    a = src.index("  L.isLimiterLike = function")
    b = src.index("  /* opts.viaAdd")
    script = "const L = {};\n" + src[a:b] + "\nconsole.log(JSON.stringify(" + expr + "));"
    cmd = _jscheck.need_runner(case)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "t.js"
        p.write_text(script, encoding="utf-8")
        r = subprocess.run(cmd + [str(p)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


def chain(*names):
    return "[" + ",".join("{real:true,index:%d,name:%s}" % (i, json.dumps(n)) for i, n in enumerate(names)) + "]"


class MasterChainOrder(unittest.TestCase):
    def target(self, names, new):
        devs = chain(*names, new)
        return run(self, "L.masterInsertTarget(%s, %d, %s)" % (devs, len(names), json.dumps(new)))

    def test_span_at_top_not_attractor(self):
        self.assertEqual(self.target(["SPAN", "ACE EQ", "Limiter"], "Compressor"), 2)

    def test_trailing_limiter_then_meter(self):
        self.assertEqual(self.target(["EQ", "Limiter", "SPAN"], "Compressor"), 1)

    def test_life_span_delay_not_moved(self):
        self.assertIsNone(self.target(["Life Span Delay", "EQ"], "Compressor"))

    def test_limiter_added_to_plain_chain_not_moved(self):
        self.assertIsNone(self.target(["EQ"], "Limiter"))

    def test_dither_after_the_limiter_stays_at_the_end(self):
        self.assertEqual(self.target(["EQ", "Limiter", "Dither"], "Compressor"), 1)
        self.assertEqual(self.target(["EQ", "Limiter", "Utility"], "Compressor"), 1)

    def test_a_utility_on_its_own_is_not_a_place_to_insert_before(self):
        self.assertIsNone(self.target(["EQ", "Utility"], "Compressor"))
        self.assertIsNone(self.target(["EQ", "Dither"], "Compressor"))

    def test_classifiers(self):
        r = run(self, "{dl:L.isLimiterLike('De-Limiter'),lim:L.isLimiterLike('Pro-L Limiter'),"
                      "ma:L.isMeterLike('MAnalyzer'),bx:L.isMeterLike('bx_meter'),dp:L.isMeterLike('dpMeter5'),"
                      "sa:L.isMeterLike('Spectrum Analyser'),sp:L.isMeterLike('SPAN'),ls:L.isMeterLike('Life Span Delay'),"
                      "me:L.isMeterLike('Multiband Analyzer EQ'),hb:L.isMeterLike('HypnoBalance'),eq:L.isMeterLike('Studio EQ')}")
        self.assertFalse(r["dl"])
        self.assertTrue(r["lim"])
        for k in ("ma", "bx", "dp", "sa", "sp", "hb"):
            self.assertTrue(r[k], k)
        for k in ("ls", "me", "eq"):
            self.assertFalse(r[k], k)


if __name__ == "__main__":
    unittest.main()
