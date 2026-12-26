"""How plug-ins are called on the page: ours are "HypnoMix …" whatever the engine's file spells, by HypnoMix; everybody
else's keep their own name and maker. The name and identifier the engine is asked with stay the engine's."""
import unittest

from tests import _pagejs

ROWS = [
    # name, creator, uniqueId spelled as the shipped engine (0.6.2) lists them (its stock credit reworded) -> the name and the maker a person reads
    ({"name": "Hypnomix Bass Mono", "creator": "hypnomix", "uniqueId": "4b27"}, "HypnoMix Bass Mono", "HypnoMix"),
    ({"name": "Hypnomix Chorus", "creator": "HypnoMix", "uniqueId": "urn:hypnomix:chorus"}, "HypnoMix Chorus", "HypnoMix"),
    ({"name": "Hypnomix Limiter", "creator": "Engine Community", "uniqueId": "urn:hypnomix:limiter"}, "HypnoMix Limiter", "HypnoMix"),
    ({"name": "HypnoMix Simpler", "creator": "Unknown", "uniqueId": "urn:hypnomix:simpler"}, "HypnoMix Simpler", "HypnoMix"),
    ({"name": "ACE EQ", "creator": "Engine Community", "uniqueId": "urn:ardour:a-eq"}, "ACE EQ", "Engine Community"),
    ({"name": "LTC Reader", "creator": "Engine Team", "uniqueId": "4065"}, "LTC Reader", "Engine Team"),
    ({"name": "Some Synth", "creator": "Unknown", "uniqueId": "x"}, "Some Synth", ""),
]


class PluginNames(unittest.TestCase):
    def test_our_plugins_read_hypnomix_and_others_keep_their_maker(self):
        import json
        got = _pagejs.run(self, """
P.load(['util.js']);
const rows = %s;
run(async () => out(rows.map((p) => [HX.plugName(p.name), HX.plugMaker(p), p.name])));
""" % json.dumps([r[0] for r in ROWS]))
        self.assertEqual(got, [[name, maker, p["name"]] for p, name, maker in ROWS])

    def test_the_lists_and_the_device_titles_use_it(self):
        def js(name):
            return (_pagejs.DAW_JS / name).read_text(encoding="utf-8")
        self.assertIn("h('span', null, plugName(p.name)), h('small', null, entry.sub)", js("devices.js"))
        self.assertIn("plugMaker(p) ? ' · ' + plugMaker(p)", js("devices.js"))
        self.assertIn("h('span.br-name', null, plugName(p.name))", js("browser.js"))
        self.assertIn("h('span.ins-lbl', null, plugName(d.name))", js("mixer.js"))


if __name__ == "__main__":
    unittest.main()
