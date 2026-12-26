"""The gain line of a clip as the engine keeps it (app/daw_clip_line.py) and how the page takes it over (js/envelope.js):
after a cut or a trim, or on another computer, the line that is drawn is the line that is heard."""
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW
from hypnomix.app import daw_clip_line as CL
from tests.test_clip_envelope import ClipEnvelopeJS, _run_node

SESSION = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="s" sample-rate="96000">
  <Regions><Region name="a" id="12" envelope-active="1"/></Regions>
  <Playlists><Playlist name="p">
    <Region name="a" id="12" envelope-active="1"><Envelope><AutomationList automation-id="envelope"><events>a0 1
a282240000 0.5
</events></AutomationList></Envelope></Region>
    <Region name="b" id="13" envelope-active="0"><Envelope><AutomationList automation-id="envelope"><events>a0 0.1
</events></AutomationList></Envelope></Region>
  </Playlist></Playlists>
</Session>
"""


class TheLineInTheSong(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.main = self.dir / "s.ardour"
        self.main.write_text(SESSION, encoding="utf-8")

    def test_the_points_of_a_clip(self):
        self.assertEqual(CL.line_in(self.main, "12"), {"active": True, "points": [[0, 1.0], [96000, 0.5]], "fade_in": "", "fade_out": ""})
        self.assertEqual(CL.line_in(self.main, "13"), {"active": False, "points": [], "fade_in": "", "fade_out": ""})     # a line that is off is not heard
        self.assertIsNone(CL.line_in(self.main, "99"))

    def test_the_shape_of_a_fade(self):
        def fade(*points):
            events = "\n".join(f"a{t} {g}" for t, g in points)
            return CL._fade(ET.fromstring(f"<Region><FadeIn><AutomationList><events>{events}</events></AutomationList></FadeIn></Region>"), "FadeIn")
        self.assertEqual(fade((0, 0), (58800000, 1)), "linear")
        self.assertEqual(fade((0, 0), (100, 0.70710678), (200, 1)), "constant_power")
        self.assertEqual(fade((0, 0), (50, 0.004), (100, 0.0972), (200, 1)), "slow")
        self.assertEqual(fade((0, 0), (100, 0.3), (200, 1)), "")          # none that the engine makes by name

    def test_the_order_of_a_track(self):
        self.main.write_text("""<Session><Routes><Route id="7"><IO direction="Input"><Port type="audio"/></IO>
          <Processor type="trim"/><Processor type="intsend"/>
          <Processor type="lv2"><ConfiguredOutput><Channels type="audio" count="2"/></ConfiguredOutput></Processor>
          <Processor type="amp"/><Processor type="intsend"/><Processor type="meter"/><Processor type="main-outs"/></Route>
          <Route id="8"><IO direction="Input"><Port type="audio"/></IO><Processor type="amp"/></Route></Routes></Session>""", encoding="utf-8")
        self.assertEqual(CL.chain_in(self.main, "7"), {"chain": [["send", 0], ["plugin", 0], ["fader", 0], ["send", 1]], "sides": 2})
        self.assertEqual(CL.chain_in(self.main, "8"), {"chain": [["fader", 0]], "sides": 1})
        self.assertIsNone(CL.chain_in(self.main, "9"))

    def test_the_app_reads_a_copy_and_leaves_nothing_behind(self):
        def write(main, copy):
            Path(copy).write_text(SESSION.replace("a282240000 0.5", "a141120000 0.25"), encoding="utf-8")
            return {"saved": True}

        with mock.patch.object(DW.ENGINE, "session", str(self.main)), mock.patch.object(DW, "autosave_write", write):
            code, r = CL.handle_post(CL.ROUTE, {"region_id": "12"})
            self.assertEqual((code, r["points"]), (200, [[0, 1.0], [48000, 0.25]]))
            self.assertEqual(CL.handle_post(CL.ROUTE, {"region_id": "../x"})[0], 400)
            self.assertEqual(CL.handle_post(CL.ROUTE, {"region_id": "99"})[0], 404)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["s.ardour"])
        self.assertEqual(self.main.read_text(encoding="utf-8"), SESSION)


class ThePageTakesItOver(unittest.TestCase):
    def test_a_line_from_the_engine_replaces_one_that_is_not_heard(self):
        script = ClipEnvelopeJS()._harness("""
  const E = HX.envelope;
  const asked = [];
  HX.mcp = { connected: true, call: async () => ({ envelopeActive: true }) };
  const c = { id: '7', real: true, kind: 'audio', len: 8, lenS: 4 * 48000, offS: 96000,
    envelope: [{ t: 0, db: 0 }, { t: 4, db: -12 }], envelopeShape: 'linear', envelopeActive: true };
  let line = E.toEnginePoints(c.envelope, 'linear');
  HX.api = { inApp: true, post: async (u, b) => { asked.push(b.region_id); return { ok: true, points: line }; } };
  return (async () => {
    const same = await E.readLine(c), kept = c.envelope.length;
    c.offS = 0;                                     // trimmed since: the engine's line starts lower
    line = E.toEnginePoints([{ t: 0, db: -6 }, { t: 2, db: -18 }, { t: 4, db: -18 }], 'linear');
    const other = await E.readLine(c), again = await E.readLine(c);
    return { same, kept, other, again, asked, pts: c.envelope, shape: c.envelopeShape };
  })();
""").replace("console.log(JSON.stringify(result));", "Promise.resolve(result).then((r) => console.log(JSON.stringify(r)));")
        r = _run_node(script)
        self.assertEqual((r["same"], r["kept"], r["other"], r["again"]), (False, 2, True, False), json.dumps(r))
        self.assertEqual(r["asked"], ["7", "7"])
        self.assertEqual(r["shape"], "linear")
        self.assertEqual([p["t"] for p in r["pts"]], [0, 2, 4])
        for p, db in zip(r["pts"], (-6, -18, -18)):
            self.assertAlmostEqual(p["db"], db, delta=0.05)


if __name__ == "__main__":
    unittest.main()
