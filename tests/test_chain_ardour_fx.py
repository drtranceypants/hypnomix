"""`chain strips --ardour` and `--session`: ACE Expander (gentle on noisy vocals/drums), tempo-synced ACE Delay,
and ACE Reverb with a low cut, both written into a new .ardour snapshot and driven over MCP."""
import json
import tempfile
import unittest
from pathlib import Path

from hypnomix import project as PJ
from hypnomix.engineer import chain_ardour as CA
from tests.test_chain_ardour import PARAMS, Server, UNIQUE

FX_PARAMS = dict(PARAMS, **{
    "ACE Expander (stereo)": [("Attack", 0.1, 100), ("Release", 1, 2000), ("Knee", 0, 8), ("Ratio", 1, 100),
                              ("Threshold", -60, 0), ("Makeup", 0, 30), ("Sidechain", 0, 1), ("Enable", 0, 1)],
    "ACE Delay": [("Invert", 0, 1), ("Sync BPM", 0, 1), ("Time", 1, 8000), ("Divisor", 1, 48),
                  ("Dry/Wet", 0, 100), ("Feedback", 0, 100), ("LPF", 20, 20000), ("Output Gain", -60, 20),
                  ("Enable", 0, 1), ("Dotted", 0, 1)],
    "ACE Reverb": [("Blend", 0, 1), ("Room Size", 0.5, 1.0), ("Enable", 0, 1)],
})
FX_UNIQUE = dict(UNIQUE, **{
    "urn:ardour:a-exp#stereo": "ACE Expander (stereo)",
    "urn:ardour:a-delay": "ACE Delay",
    "urn:ardour:a-reverb": "ACE Reverb",
})


class FakeStudioMulti:
    """Multi-route stand-in MCP server for testing `chain strips --ardour` across tracks and return buses."""

    def __init__(self, routes, fail_on=None, old_eq=False):
        # routes: list of dict(id=..., name=..., type="audio"|"bus"|"master")
        self.routes = list(routes)
        self.plugins = {r["id"]: [] for r in self.routes}
        self.sends = {r["id"]: [] for r in self.routes}
        self._next_id = 100
        self.values = {}
        self.calls = []
        self.fail_on = fail_on
        self.old_eq = old_eq

    def _sends_json(self, rid):
        """A route's sends as the engine lists them (send_list_json): index, targetRouteId, db, postFader."""
        return [dict(index=x["index"], targetRouteId=x["targetId"], db=x["db"], postFader=x["postFader"])
                for x in self.sends[rid]]

    def tool(self, name, a):
        self.calls.append((name, a))
        if self.fail_on and self.fail_on(name, a, len(self.calls)):
            raise RuntimeError("simulated engine failure")
        if name == "session_get_info":
            return {"name": "Demo", "sampleRate": 48000}
        if name == "tracks_list":
            return {"tracks": self.routes}
        if name == "buses_add":
            created = []
            for _ in range(int(a.get("count", 1))):
                self._next_id += 1
                rid = str(self._next_id)
                r = {"id": rid, "name": a.get("name") or f"Bus {rid}", "type": "bus",
                     "inputChannels": a.get("inputChannels", 2), "outputChannels": a.get("outputChannels", 2)}
                self.routes.append(r)
                self.plugins[rid] = []
                self.sends[rid] = []
                created.append(r)
            return {"kind": "bus", "type": a.get("type", "audio"),           # the engine's shape (route_list_json)
                    "created": {"count": len(created), "routes": [dict(id=r["id"], name=r["name"], type="bus")
                                                                  for r in created]}}
        if name == "track_remove":
            if set(a) != {"track_id", "confirm"} or a["confirm"] is not True:
                raise RuntimeError("track_remove takes track_id and confirm:true")
            rid = a["track_id"]
            self.routes = [r for r in self.routes if r["id"] != rid]
            self.plugins.pop(rid, None)
            self.sends.pop(rid, None)
            return {"id": rid, "removed": True}
        if name == "track_add_send":
            rid = a["id"]
            old = next((x for x in self.sends[rid] if x["targetId"] == a["targetId"]), None)
            if old is not None:                      # the engine only updates an existing send's state
                old["db"] = a.get("db", old["db"])
                return {"created": False, "send": dict(sendIndex=old["index"], targetRouteId=old["targetId"], db=old["db"]),
                        "sends": self._sends_json(rid)}
            idx = len(self.sends[rid])
            s = {"index": idx, "targetId": a["targetId"], "db": a.get("db", 0.0),
                 "postFader": bool(a.get("postFader", True)), "enabled": bool(a.get("enabled", True))}
            self.sends[rid].append(s)
            return {"created": True, "send": dict(sendIndex=idx, targetRouteId=a["targetId"], db=s["db"],
                                                  postFader=s["postFader"]), "sends": self._sends_json(rid)}
        if name == "track_remove_send":
            rid, si = a["id"], int(a["sendIndex"])
            cur = self.sends[rid][si]
            if a.get("targetId") and cur["targetId"] != a["targetId"]:
                raise RuntimeError(f"targetId mismatch: expected {a['targetId']}, got {cur['targetId']}")
            self.sends[rid].pop(si)
            for i, x in enumerate(self.sends[rid]):
                x["index"] = i
            return {"id": rid, "removed": si}
        if name == "track_get_info":
            rid = a["id"]
            return {"id": rid, "plugins": [dict(index=i, **p) for i, p in enumerate(self.plugins[rid])],
                    "sends": self._sends_json(rid)}
        if name == "plugin_list_available":
            return {"plugins": [{"pluginId": "lua-hpf", "name": "ACE High/Low Pass Filter"}]}
        if name == "plugin_add_by_plugin_id":
            rid = a["id"]
            pos = a.get("position", len(self.plugins[rid]))
            self.plugins[rid].insert(pos, dict(name="ACE High/Low Pass Filter", enabled=True))
            return {"id": rid, "pluginIndex": pos, "plugins": []}
        if name == "plugin_add_by_unique_id":
            uid = a["uniqueId"]
            if uid not in FX_UNIQUE:
                raise LookupError("Plugin not found")
            shown = FX_UNIQUE[uid]
            rid = a["id"]
            pos = a.get("position", len(self.plugins[rid]))
            self.plugins[rid].insert(pos, dict(name=shown, enabled=True))
            return {"id": rid, "pluginIndex": pos, "plugins": []}
        if name == "plugin_remove":
            rid, pi = a["id"], a["pluginIndex"]
            self.plugins[rid].pop(pi)
            return {"id": rid, "removed": pi}
        if name == "plugin_set_enabled":
            rid, pi = a["id"], a["pluginIndex"]
            self.plugins[rid][pi]["enabled"] = bool(a["enabled"])
            return {"id": rid, "pluginIndex": pi, "enabled": bool(a["enabled"])}
        if name == "plugin_get_description":
            rid, pi = a["id"], a["pluginIndex"]
            p = self.plugins[rid][pi]
            plist = FX_PARAMS[p["name"]]
            if self.old_eq and p["name"] == "ACE EQ":
                plist = [x for x in plist if not x[0].startswith(("High Pass", "Low Pass"))]
            ps = [dict(index=i, controlId=100 + i, label=lab, lower=lo, upper=hi, isInput=True, isOutput=False)
                  for i, (lab, lo, hi) in enumerate(plist)]
            return {"plugin": {"index": pi, "name": p["name"]}, "parameters": ps}
        if name == "plugin_set_parameter_by_control_value":
            rid, pi = a["id"], a["pluginIndex"]
            p = self.plugins[rid][pi]
            plist = FX_PARAMS[p["name"]]
            if self.old_eq and p["name"] == "ACE EQ":
                plist = [x for x in plist if not x[0].startswith(("High Pass", "Low Pass"))]
            lab = plist[a["controlId"] - 100][0]
            self.values[(rid, pi, lab)] = a["value"]
            return {"id": rid, "pluginIndex": pi, "controlId": a["controlId"], "value": a["value"]}
        raise LookupError(f"unknown tool {name}")

    def value(self, rid, shown, label):
        idx = next(i for i, p in enumerate(self.plugins[rid]) if p["name"] == shown)
        return self.values.get((rid, idx, label))


def _make_session(path):
    """Write a minimal valid HypnoMix Studio session XML with Lead, Drums, Bass, and Master routes."""
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Demo" sample-rate="48000">
  <TempoMap>
    <Tempos>
      <Tempo sclock="0" beats="0" note-type="4" clamped="0" end-beats-per-minute="120" beats-per-minute="120" active="1" locked-to-meter="0"/>
    </Tempos>
    <Meters>
      <Meter sclock="0" beats="0" bbt="1|1|0" beat="0" note-type="4" divisions-per-bar="4"/>
    </Meters>
  </TempoMap>
  <Routes>
    <Route id="10" name="Master" default-type="audio" flags="MasterOut" active="1">
      <Processor id="11" name="Amp" active="1" type="amp">
        <Controllable name="gaincontrol" id="12" flags="" value="1"/>
      </Processor>
    </Route>
    <Route id="20" name="Lead" default-type="audio" active="1">
      <PresentationInfo order="1" flags="AudioTrack"/>
      <Pannable><Controllable name="pan-azimuth" id="21" flags="" value="0.5"/></Pannable>
      <MuteMaster muted="no"/>
      <Controllable name="mute" id="22" flags="" value="0"/>
      <Processor id="23" name="Amp" active="1" type="amp">
        <Controllable name="gaincontrol" id="24" flags="" value="1"/>
      </Processor>
    </Route>
    <Route id="30" name="Drums" default-type="audio" active="1">
      <PresentationInfo order="2" flags="AudioTrack"/>
      <Pannable><Controllable name="pan-azimuth" id="31" flags="" value="0.5"/></Pannable>
      <MuteMaster muted="no"/>
      <Controllable name="mute" id="32" flags="" value="0"/>
      <Processor id="33" name="Amp" active="1" type="amp">
        <Controllable name="gaincontrol" id="34" flags="" value="1"/>
      </Processor>
    </Route>
    <Route id="40" name="Bass" default-type="audio" active="1">
      <PresentationInfo order="3" flags="AudioTrack"/>
      <Pannable><Controllable name="pan-azimuth" id="41" flags="" value="0.5"/></Pannable>
      <MuteMaster muted="no"/>
      <Controllable name="mute" id="42" flags="" value="0"/>
      <Processor id="43" name="Amp" active="1" type="amp">
        <Controllable name="gaincontrol" id="44" flags="" value="1"/>
      </Processor>
    </Route>
  </Routes>
</Session>
"""
    Path(path).write_text(xml, encoding="utf-8")
    return Path(path)


RECIPE = {
    "song": "Demo",
    "sample_rate": 48000,
    "tracks": [
        {
            "stem": "Lead",
            "role": "vocal",
            "noisy": True,
            "noise_floor_db": -46.0,
            "live_devices": [
                {"device": "EQ Eight", "bands": [
                    {"type": "Low Cut 12", "freq_hz": 90, "gain_db": 0, "q": 0.71},
                    {"type": "Bell", "freq_hz": 300, "gain_db": -2.0, "q": 1.2},
                ]},
                {"device": "Compressor", "threshold_db": -18.0, "ratio": 3.0, "attack_ms": 15, "release_ms": 120, "knee_db": 6},
                {"device": "Utility", "gain_db": -1.5},
            ],
            "pan": 0.0,
            "send_a_db": -12.0,
            "send_b_db": -16.0,
        },
        {
            "stem": "Drums",
            "role": "drums",
            "noisy": True,
            "live_devices": [
                {"device": "Compressor", "threshold_db": -14.0, "ratio": 4.0, "attack_ms": 10, "release_ms": 80, "knee_db": 6},
            ],
            "pan": 0.0,
            "send_a_db": -18.0,
        },
        {
            "stem": "Bass",
            "role": "bass",
            "live_devices": [
                {"device": "Utility", "gain_db": -2.0},
            ],
            "pan": 0.0,
        },
    ],
    "returns": [
        {"name": "A-Plate", "device": "Hybrid Reverb or Reverb", "decay_s": 1.8, "lowcut_hz": 250, "highcut_hz": 7000},
        {"name": "B-Delay", "device": "Delay", "division": "1/8", "feedback_pct": 25.0, "lpf_hz": 5000.0},
    ],
}


class ChainStudioFX(unittest.TestCase):
    def test_snapshot_writes_strips_expander_delay_reverb_and_reads_back(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            sess = _make_session(td / "Demo.ardour")
            orig_bytes = sess.read_bytes()
            rec = td / "recipe.json"
            rec.write_text(json.dumps(RECIPE), encoding="utf-8")

            snap, lines = CA.write_strips_snapshot(sess, rec)
            self.assertEqual(snap, td / "Demo-chain.ardour")
            self.assertEqual(sess.read_bytes(), orig_bytes)          # original untouched

            # second run makes a numbered new snapshot
            snap2, _ = CA.write_strips_snapshot(sess, rec)
            self.assertEqual(snap2, td / "Demo-chain-2.ardour")

            # read back through hypnomix.project.load
            p = PJ.load(snap)
            lead = p.track("Lead")
            drums = p.track("Drums")
            bass = p.track("Bass")
            reverb = p.track("A-Plate")
            delay = p.track("B-Delay")
            self.assertIsNotNone(reverb)
            self.assertIsNotNone(delay)

            # Lead: ACE EQ, ACE Compressor, gentle ACE Expander, Hypnomix Utility
            lead_devs = {d.name: d for d in lead.devices}
            self.assertIn("ACE EQ", lead_devs)
            self.assertEqual(lead_devs["ACE EQ"].params["High Pass"], 1.0)
            self.assertEqual(lead_devs["ACE EQ"].params["High Pass Frequency"], 90.0)
            self.assertIn("ACE Compressor (stereo)", lead_devs)
            self.assertEqual(lead_devs["ACE Compressor (stereo)"].params["Threshold"], -18.0)
            self.assertIn("ACE Expander (stereo)", lead_devs)
            exp = lead_devs["ACE Expander (stereo)"].params
            self.assertLessEqual(exp["Ratio"], 2.0)                  # gentle: <= 2:1
            self.assertEqual(exp["Threshold"], -40.0)                # noise_floor_db (-46) + 6
            self.assertEqual(exp["Knee"], 2.0)
            self.assertIn("Hypnomix Utility", lead_devs)
            self.assertEqual(lead_devs["Hypnomix Utility"].params["Gain"], -1.5)

            # Drums: gentle ACE Expander added; Bass (clean): no expander
            self.assertIn("ACE Expander (stereo)", {d.name for d in drums.devices})
            self.assertNotIn("ACE Expander (stereo)", {d.name for d in bass.devices})

            # Reverb return: ACE EQ low cut >= 180 Hz + ACE Reverb 100% wet
            rev_devs = {d.name: d for d in reverb.devices}
            self.assertIn("ACE EQ", rev_devs)
            self.assertEqual(rev_devs["ACE EQ"].params["High Pass"], 1.0)
            self.assertGreaterEqual(rev_devs["ACE EQ"].params["High Pass Frequency"], 180.0)
            self.assertEqual(rev_devs["ACE EQ"].params["High Pass Slope"], 12.0)
            self.assertIn("ACE Reverb", rev_devs)
            self.assertEqual(rev_devs["ACE Reverb"].params["Blend"], 1.0)
            self.assertGreaterEqual(rev_devs["ACE Reverb"].params["Room Size"], 0.5)
            self.assertLessEqual(rev_devs["ACE Reverb"].params["Room Size"], 1.0)

            # Delay return: tempo-synced ACE Delay 100% wet
            del_devs = {d.name: d for d in delay.devices}
            self.assertIn("ACE Delay", del_devs)
            dp = del_devs["ACE Delay"].params
            self.assertEqual(dp["Sync BPM"], 1.0)
            self.assertEqual(dp["Divisor"], 8.0)
            self.assertEqual(dp["Dry/Wet"], 100.0)
            self.assertEqual(dp["Feedback"], 25.0)
            self.assertEqual(dp["LPF"], 5000.0)

    def test_engine_mcp_path_builds_strips_and_returns(self):
        with tempfile.TemporaryDirectory() as td:
            rec = Path(td) / "recipe.json"
            rec.write_text(json.dumps(RECIPE), encoding="utf-8")
            fake = FakeStudioMulti([
                {"id": "10", "name": "Master", "type": "master"},
                {"id": "20", "name": "Lead", "type": "audio"},
                {"id": "30", "name": "Drums", "type": "audio"},
                {"id": "40", "name": "Bass", "type": "audio"},
                {"id": "50", "name": "A-Plate", "type": "bus"},
                {"id": "60", "name": "B-Delay", "type": "bus"},
            ])
            srv = Server(fake)
            try:
                m = CA.MCP(srv.url, timeout=5)
                rows, notes = CA.build_strips(m, rec)
            finally:
                srv.close()

            self.assertFalse(CA.incomplete(rows))
            # Expander sits before Compressor so the compressor does not lift the noise floor first
            self.assertEqual([p["name"] for p in fake.plugins["20"]],
                             ["ACE EQ", "ACE Expander (stereo)", "ACE Compressor (stereo)", "Hypnomix Utility"])
            self.assertLessEqual(fake.value("20", "ACE Expander (stereo)", "Ratio"), 2.0)
            self.assertEqual(fake.value("20", "ACE Expander (stereo)", "Threshold"), -40.0)
            self.assertEqual([p["name"] for p in fake.plugins["30"]],
                             ["ACE Expander (stereo)", "ACE Compressor (stereo)"])
            self.assertEqual([p["name"] for p in fake.plugins["40"]], ["Hypnomix Utility"])
            self.assertEqual([p["name"] for p in fake.plugins["50"]], ["ACE EQ", "ACE Reverb"])
            self.assertEqual(fake.value("50", "ACE EQ", "High Pass"), 1)
            self.assertEqual(fake.value("50", "ACE EQ", "High Pass Frequency"), 250)
            self.assertEqual(fake.value("50", "ACE Reverb", "Blend"), 1.0)
            self.assertEqual([p["name"] for p in fake.plugins["60"]], ["ACE Delay"])
            self.assertEqual(fake.value("60", "ACE Delay", "Sync BPM"), 1)
            self.assertEqual(fake.value("60", "ACE Delay", "Divisor"), 8)
            self.assertEqual(fake.value("60", "ACE Delay", "Dry/Wet"), 100.0)
            # Post-fader aux sends at the recipe's dB
            self.assertEqual([(s["targetId"], s["db"], s["postFader"]) for s in fake.sends["20"]],
                             [("50", -12.0, True), ("60", -16.0, True)])
            self.assertEqual([(s["targetId"], s["db"], s["postFader"]) for s in fake.sends["30"]],
                             [("50", -18.0, True)])
            self.assertEqual(fake.sends["40"], [])
            self.assertTrue(any("ACE Expander" in r[0] for r in rows))
            self.assertTrue(any("send -> A-Plate" in r[0] for r in rows))
            self.assertTrue(any("send -> B-Delay" in r[0] for r in rows))

    def test_mcp_creates_missing_return_buses_and_sends_and_rolls_back(self):
        # Normal session with no return buses yet
        base_routes = [
            {"id": "10", "name": "Master", "type": "master"},
            {"id": "20", "name": "Lead", "type": "audio"},
            {"id": "30", "name": "Drums", "type": "audio"},
            {"id": "40", "name": "Bass", "type": "audio"},
        ]
        with tempfile.TemporaryDirectory() as td:
            rec = Path(td) / "recipe.json"
            rec.write_text(json.dumps(RECIPE), encoding="utf-8")

            # 1) Missing return buses are created stereo via buses_add and sends are added post-fader
            fake = FakeStudioMulti(base_routes)
            srv = Server(fake)
            try:
                m = CA.MCP(srv.url, timeout=5)
                rows, notes = CA.build_strips(m, rec)
            finally:
                srv.close()

            self.assertFalse(CA.incomplete(rows))
            bus_by_name = {r["name"]: r for r in fake.routes if r["type"] == "bus"}
            self.assertIn("A-Plate", bus_by_name)
            self.assertIn("B-Delay", bus_by_name)
            self.assertEqual(bus_by_name["A-Plate"]["inputChannels"], 2)
            self.assertEqual(bus_by_name["B-Delay"]["outputChannels"], 2)
            rev_id = bus_by_name["A-Plate"]["id"]
            del_id = bus_by_name["B-Delay"]["id"]
            self.assertEqual([p["name"] for p in fake.plugins[rev_id]], ["ACE EQ", "ACE Reverb"])
            self.assertEqual([p["name"] for p in fake.plugins[del_id]], ["ACE Delay"])
            self.assertEqual([(s["targetId"], s["db"], s["postFader"]) for s in fake.sends["20"]],
                             [(rev_id, -12.0, True), (del_id, -16.0, True)])
            self.assertEqual([(s["targetId"], s["db"], s["postFader"]) for s in fake.sends["30"]],
                             [(rev_id, -18.0, True)])
            self.assertTrue(any("Return A-Plate: bus" in r[0] for r in rows))
            self.assertTrue(any("Return B-Delay: bus" in r[0] for r in rows))

            # 2) Failure after buses and sends are added rolls back sends, plugins, and created buses
            send_count = [0]
            def fail_second_send(name, a, c):
                if name == "track_add_send":
                    send_count[0] += 1
                    return send_count[0] == 2
                return False
            fake2 = FakeStudioMulti(base_routes, fail_on=fail_second_send)
            srv2 = Server(fake2)
            try:
                m2 = CA.MCP(srv2.url, timeout=5)
                with self.assertRaises(CA.MCPError) as cm:
                    CA.build_strips(m2, rec)
            finally:
                srv2.close()
            self.assertIn("send(s) removed", str(cm.exception))
            self.assertIn("return bus(es) removed", str(cm.exception))
            self.assertEqual([r["name"] for r in fake2.routes], ["Master", "Lead", "Drums", "Bass"])
            self.assertEqual(fake2.plugins["20"], [])
            self.assertEqual(fake2.plugins["30"], [])
            self.assertEqual(fake2.sends["20"], [])
            self.assertEqual(fake2.sends["30"], [])

            # 3) Rollback problem message names the actual strip, not "the master"
            def fail_build_and_remove(name, a, c):
                if name == "plugin_add_by_unique_id" and a.get("id") == "30":
                    return True
                if name == "plugin_remove" and a.get("id") == "20":
                    return True
                return False
            fake3 = FakeStudioMulti(base_routes, fail_on=fail_build_and_remove)
            srv3 = Server(fake3)
            try:
                m3 = CA.MCP(srv3.url, timeout=5)
                with self.assertRaises(CA.MCPError) as cm3:
                    CA.build_strips(m3, rec)
            finally:
                srv3.close()
            self.assertIn("Lead", str(cm3.exception))
            self.assertNotIn("the master", str(cm3.exception).lower())

    def test_mcp_keeps_the_persons_own_send_and_never_removes_it(self):
        routes = [
            {"id": "10", "name": "Master", "type": "master"},
            {"id": "20", "name": "Lead", "type": "audio"},
            {"id": "30", "name": "Drums", "type": "audio"},
            {"id": "40", "name": "Bass", "type": "audio"},
            {"id": "50", "name": "A-Plate", "type": "bus"},
            {"id": "60", "name": "B-Delay", "type": "bus"},
        ]

        made = []

        def run(refuse_drums_send):
            fake = FakeStudioMulti(routes, fail_on=None if refuse_drums_send else
                                   (lambda n, a, c: n == "track_add_send" and a.get("id") == "30"))
            fake.sends["20"].append(dict(index=0, targetId="50", db=-7.0, postFader=True, enabled=True))
            made.append(fake)
            if refuse_drums_send:
                orig = fake.tool

                def tool(name, a):
                    if name == "track_add_send" and a.get("id") == "30":
                        raise LookupError("Failed to add send")      # an engine refusal: that send is NOT BUILT
                    return orig(name, a)
                fake.tool = tool
            srv = Server(fake)
            try:
                return fake, CA.build_strips(CA.MCP(srv.url, timeout=5), rec)
            finally:
                srv.close()

        with tempfile.TemporaryDirectory() as td:
            rec = Path(td) / "recipe.json"
            rec.write_text(json.dumps(RECIPE), encoding="utf-8")
            # Lead already sends to the reverb bus at the person's own level: it is left alone, level too
            fake, (rows, notes) = run(refuse_drums_send=True)
            self.assertEqual([(s["targetId"], s["db"]) for s in fake.sends["20"]], [("50", -7.0), ("60", -16.0)])
            self.assertTrue(any("already there" in r[1] for r in rows if r[0] == "Lead: send -> A-Plate"))
            self.assertTrue(any(r[0].startswith("NOT BUILT: Drums send") for r in rows))
            # a lost connection later on takes out only the send this run added, never the person's own
            with self.assertRaises(CA.MCPError) as cm:
                run(refuse_drums_send=False)
            self.assertIn("1 send(s) removed", str(cm.exception))
            self.assertEqual([(s["targetId"], s["db"]) for s in made[-1].sends["20"]], [("50", -7.0)])
            self.assertEqual(made[-1].plugins["20"], [])

    def test_mcp_existing_guard_rollback_and_old_eq_fallback(self):
        routes = [
            {"id": "10", "name": "Master", "type": "master"},
            {"id": "20", "name": "Lead", "type": "audio"},
            {"id": "30", "name": "Drums", "type": "audio"},
            {"id": "40", "name": "Bass", "type": "audio"},
            {"id": "50", "name": "A-Plate", "type": "bus"},
            {"id": "60", "name": "B-Delay", "type": "bus"},
        ]
        with tempfile.TemporaryDirectory() as td:
            rec = Path(td) / "recipe.json"
            rec.write_text(json.dumps(RECIPE), encoding="utf-8")

            # 1) --existing refuse stops before changing anything
            fake = FakeStudioMulti(routes)
            fake.plugins["20"].append(dict(name="User EQ", enabled=True))
            srv = Server(fake)
            try:
                m = CA.MCP(srv.url, timeout=5)
                with self.assertRaises(SystemExit):
                    CA.build_strips(m, rec, existing="refuse")
                self.assertEqual([p["name"] for p in fake.plugins["20"]], ["User EQ"])
                self.assertEqual(fake.plugins["30"], [])
                # --existing bypass builds and switches User EQ off
                rows, _ = CA.build_strips(m, rec, existing="bypass")
                self.assertFalse(CA.incomplete(rows))
                self.assertFalse(fake.plugins["20"][0]["enabled"])
            finally:
                srv.close()

            # 2) mid-build failure rolls back every route
            fake2 = FakeStudioMulti(routes, fail_on=lambda n, a, c: n == "plugin_add_by_unique_id" and a.get("id") == "30")
            srv2 = Server(fake2)
            try:
                m2 = CA.MCP(srv2.url, timeout=5)
                with self.assertRaises(CA.MCPError):
                    CA.build_strips(m2, rec)
                self.assertEqual(fake2.plugins["20"], [])
                self.assertEqual(fake2.plugins["30"], [])
            finally:
                srv2.close()

            # 3) older ACE EQ without cut bands falls back to ACE High/Low Pass Filter
            fake3 = FakeStudioMulti(routes, old_eq=True)
            srv3 = Server(fake3)
            try:
                m3 = CA.MCP(srv3.url, timeout=5)
                rows3, notes3 = CA.build_strips(m3, rec)
                self.assertFalse(CA.incomplete(rows3))
                self.assertIn("ACE High/Low Pass Filter", [p["name"] for p in fake3.plugins["20"]])
                self.assertIn("ACE High/Low Pass Filter", [p["name"] for p in fake3.plugins["50"]])
            finally:
                srv3.close()

    def test_stem_name_fallback_uses_word_boundaries(self):
        for stem in ("Bottom", "Custom", "Lead Guitar", "Lead Synth"):
            self.assertFalse(CA._is_noisy_vocal_or_drum({"stem": stem, "noisy": True}), stem)
        for stem in ("Lead Vocal", "Vox", "Drums", "Snare", "HiHat"):
            self.assertTrue(CA._is_noisy_vocal_or_drum({"stem": stem, "noisy": True}), stem)

    def test_snapshot_xml_reuses_als2ardour_and_als_devices(self):
        import xml.etree.ElementTree as ET
        from hypnomix.project import ardour_edit as AE
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            sess = _make_session(td / "Demo.ardour")
            rec = td / "recipe.json"
            rec.write_text(json.dumps(RECIPE), encoding="utf-8")
            snap, _ = CA.write_strips_snapshot(sess, rec)
            root = ET.parse(snap).getroot()
            # unique IDs and well-formed structure
            p = PJ.load(snap)
            self.assertEqual(AE._problems(p, p.native), [])
            # return bus has intreturn, polarity, trim, meter, main-outs, Slavable, Input IO ports, PresentationInfo order
            rev = next(r for r in root.findall("./Routes/Route") if r.get("name") == "A-Plate")
            ptypes = [pr.get("type") for pr in rev.findall("Processor")]
            for needed in ("intreturn", "polarity", "trim", "amp", "meter", "main-outs"):
                self.assertIn(needed, ptypes)
            self.assertIsNotNone(rev.find("Slavable"))
            self.assertTrue((rev.find("PresentationInfo").get("order") or "").isdigit())
            in_io = next(io for io in rev.findall("IO") if io.get("direction") == "Input")
            self.assertEqual(len(in_io.findall("Port")), 2)
            # intsend has bitslot, PannerShell, Pannable, allow-feedback, and sits after amp
            lead = next(r for r in root.findall("./Routes/Route") if r.get("name") == "Lead")
            l_procs = lead.findall("Processor")
            amp_i = next(i for i, pr in enumerate(l_procs) if pr.get("type") == "amp")
            sends = [(i, pr) for i, pr in enumerate(l_procs) if pr.get("type") == "intsend"]
            self.assertEqual(len(sends), 2)
            self.assertGreater(sends[0][0], amp_i)
            self.assertEqual(sends[0][1].get("bitslot"), "0")
            self.assertEqual(sends[1][1].get("bitslot"), "1")
            self.assertEqual(sends[0][1].get("allow-feedback"), "0")
            self.assertIsNotNone(sends[0][1].find("PannerShell"))
            self.assertIsNotNone(sends[0][1].find("Pannable"))
            # LV2 processors have <lv2><Port symbol> and mono plug-ins (ACE EQ, ACE Delay) have count="2" on stereo routes
            eq_pr = next(pr for pr in root.iter("Processor") if pr.get("unique-id") == "urn:ardour:a-eq")
            self.assertEqual(eq_pr.get("count"), "2")
            self.assertIsNotNone(eq_pr.find("lv2/Port"))
            del_pr = next(pr for pr in root.iter("Processor") if pr.get("unique-id") == "urn:ardour:a-delay")
            self.assertEqual(del_pr.get("count"), "2")
            self.assertIsNotNone(del_pr.find("lv2/Port"))

    def test_broken_inputs_exit_code_2(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            bad_rec = td / "bad.json"
            bad_rec.write_text("{not json", encoding="utf-8")
            sess = _make_session(td / "Demo.ardour")
            with self.assertRaises(SystemExit) as cm:
                CA.write_strips_snapshot(sess, bad_rec)
            self.assertEqual(cm.exception.code, 2)
            with self.assertRaises(SystemExit) as cm2:
                CA.write_strips_snapshot(td / "missing.ardour", bad_rec)
            self.assertEqual(cm2.exception.code, 2)
            # usable JSON that this command cannot use: refused before anything is written or built
            for broken in ({"tracks": [{"name": "Lead"}]},
                           {"tracks": [{"stem": "Lead", "live_devices": [{"device": "Compressor", "ratio": 2}]}]},
                           {"tracks": [{"stem": "Lead", "live_devices": [{"device": "Utility", "gain_db": "loud"}]}]}):
                bad_rec.write_text(json.dumps(broken), encoding="utf-8")
                with self.assertRaises(SystemExit) as cm3:
                    CA.write_strips_snapshot(sess, bad_rec)
                self.assertEqual(cm3.exception.code, 2, broken)
                with self.assertRaises(SystemExit) as cm4:
                    CA.build_strips(None, bad_rec)
                self.assertEqual(cm4.exception.code, 2, broken)
            self.assertEqual(sorted(x.name for x in td.glob("*.ardour")), ["Demo.ardour"])

    def test_expander_never_takes_the_noise_floor_down_more_than_10_db(self):
        cases = [dict(role="vocal", noise_floor_db=-46.0), dict(role="drums", noise_floor_db=-64.0),
                 dict(role="vocal", noisy=True), dict(role="vocal", noise_floor_db=-90.0)]
        for t in cases:
            for dev in (None, {"ratio": 4.0}, {"ratio": 2.0, "threshold_db": -20.0}):
                ep = CA._expander_params(t, dev)
                floor = t.get("noise_floor_db", CA.EXPANDER_FLOOR_DB)
                self.assertLessEqual(ep["Ratio"], 2.0)
                self.assertGreaterEqual(ep["Ratio"], 1.0)
                self.assertLessEqual((ep["Ratio"] - 1.0) * max(0.0, ep["Threshold"] - floor), 10.0 + 1e-6, (t, dev, ep))

    def test_snapshot_port_numbers_are_the_plugins_own(self):
        """The engine restores a control by its port number: every one written must be the plug-in's own (the .ttl
        files in the engine; ACE EQ and ACE Compressor as `als_devices` has them)."""
        from hypnomix.project import als_devices as AD
        ttl = {
            "urn:ardour:a-exp#stereo": {"Attack": 0, "Release": 1, "Knee": 2, "Ratio": 3, "Threshold": 4, "Makeup": 5,
                                        "Sidechain": 9, "Enable": 10},
            "urn:ardour:a-delay": {"Invert": 3, "Sync BPM": 4, "Time": 5, "Divisor": 6, "Dry/Wet": 7, "Feedback": 8,
                                   "LPF": 9, "Output Gain": 10, "Enable": 12, "Dotted": 13},
            "urn:ardour:a-reverb": {"Blend": 4, "Room Size": 5, "Enable": 6},
            "urn:hypnomix:utility": {"Gain": 0, "Width": 1, "Mono": 2, "Bass Mono": 3, "Bass Mono Frequency": 4,
                                     "Enable": 10},
            "urn:ardour:a-eq": {name: idx for idx, _, name, *_ in AD.ACE_EQ_PORTS},
            "urn:ardour:a-comp#stereo": {name: idx for idx, _, name, *_ in AD.ACE_COMP_PORTS},
        }
        for uid, ports in CA.LV2_PORTS.items():
            for label, idx in ports.items():
                self.assertEqual(ttl[uid].get(label), idx, (uid, label))
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            sess = _make_session(td / "Demo.ardour")
            rec = td / "recipe.json"
            rec.write_text(json.dumps(RECIPE), encoding="utf-8")
            snap, _ = CA.write_strips_snapshot(sess, rec)
            import xml.etree.ElementTree as ET
            util = next(p for p in ET.parse(snap).iter("Processor") if p.get("unique-id") == "urn:hypnomix:utility")
            got = {c.get("name"): (c.get("parameter"), c.get("flags")) for c in util.findall("Controllable")}
            self.assertEqual(got["Gain"], ("0", ""))
            self.assertEqual(got["Enable"], ("10", "Toggle"))


if __name__ == "__main__":
    unittest.main()
