"""HypnoDAW Remix judges its render the way the HypnoRemix Live device does: the song plus the remix stems at the
faders they will get go through the Release Gate (a section skips the start/end check, a full song runs them all), and
the device critic's bounded moves (at most 3 dB from the start fader) settle the remix tracks' faders offline. Only the
new remix tracks move; the song is never touched."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

from hypnomix.app import daw_remix as DR
from hypnomix.app import daw_render as DREN

SR = 48000          # check 1 wants 44.1 or 48 kHz: at 24 kHz no judge could ever pass
JS = (Path(DR.__file__).resolve().parent / "daw" / "js" / "remix_mode.js").read_text(encoding="utf-8")


def _write(path: Path, arr: np.ndarray) -> str:
    sf.write(str(path), arr.astype("float32"), SR, subtype="FLOAT")
    return str(path)


def _voice(dur: float, amp: float) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    f = 330.0 * (1 + 0.006 * np.sin(2 * np.pi * 5.5 * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    v = sum(np.sin(ph * h) * 0.85 ** h for h in range(1, 10))
    gate = (np.sin(2 * np.pi * 0.5 * t) > -0.6).astype(float)       # phrases with short breaths
    v = v * gate / np.max(np.abs(v))
    return np.stack([v, v], 1) * amp


def _band(dur: float, amp: float, freqs=(110.0, 220.0, 277.0, 330.0)) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    x = sum(np.sin(2 * np.pi * f * t) for f in freqs)
    x = x / np.max(np.abs(x))
    return np.stack([x, x * 0.98], 1) * amp


class JudgeTestBase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def judge(self, host_parts, vocal, stems, **kw):
        host_paths = [_write(self.d / f"host{i}.wav", a) for i, a in enumerate(host_parts)]
        vox_path = _write(self.d / "vocal.wav", vocal)
        st_list = [{"role": role, "name": role, "path": _write(self.d / f"{role}.wav", a)} for role, a in stems.items()]
        out = DR.judge_remix_mix(st_list, render_mod=DREN, host_audio_paths=host_paths + [vox_path],
                                 vocal_paths=[vox_path], sr=SR, **kw)
        return out, st_list


class JudgeUsesTheReleaseGate(JudgeTestBase):
    def test_section_skips_the_start_and_end_check_full_song_runs_it(self):
        dur = 8.0
        sec, _ = self.judge([_band(dur, 0.12)], _voice(dur, 0.3), {"pad": _band(dur, 0.2, (220.0, 330.0))})
        self.assertTrue(sec["ran"])
        self.assertTrue(sec["section"])
        self.assertNotIn("intro_outro_envelope", sec["checks_run"])
        self.assertNotIn(10, sec["failed_checks"])
        self.assertEqual(sec["verdict"], "pass", sec)
        full, _ = self.judge([_band(dur, 0.12)], _voice(dur, 0.3), {"pad": _band(dur, 0.2, (220.0, 330.0))}, full_song=True)
        self.assertFalse(full["section"])
        self.assertIn("intro_outro_envelope", full["checks_run"])
        self.assertIn(10, full["failed_checks"], "a full song that starts and ends at full level fails the start/end check")

    def test_a_quiet_unmastered_song_passes_with_a_loudness_note(self):
        # review #1: a clean song around -21 LUFS failed check 4 as "squashed" and could never pass
        dur = 8.0
        out, _ = self.judge([_band(dur, 0.05)], _voice(dur, 0.12), {"pad": _band(dur, 0.06, (220.0, 330.0))})
        self.assertLess(out["lufs"], -16.0, "the setup must be a quiet, unmastered mix")
        self.assertEqual(out["verdict"], "pass", out)
        self.assertNotIn("loudness_and_crest", out["song_failed_checks"])
        self.assertFalse(any("squashed" in f for f in out["findings"]), out["findings"])

    def test_the_vocal_is_heard_however_many_clips_the_song_has(self):
        # review #2: the host sum keeps 12 sources and the vocal came last, so it dropped out of the mix while its
        # inverse was still subtracted into the backing
        dur = 6.0
        parts = [_band(dur, 0.004, (110.0 * (k + 1),)) for k in range(12)]
        few, _ = self.judge(parts[:11], _voice(dur, 0.35), {"pad": _band(dur, 0.05, (220.0, 330.0))})
        many, _ = self.judge(parts, _voice(dur, 0.35), {"pad": _band(dur, 0.05, (220.0, 330.0))})
        self.assertAlmostEqual(many["lufs"], few["lufs"], delta=1.0)
        self.assertGreater(many["true_peak_dbtp"], -12.0, many)

    def test_an_empty_stem_or_a_silent_mix_is_not_judged(self):
        # review #5: a 0-frame stem crashed; a silent mix said ran=True and "something needs a listen"
        empty = _write(self.d / "empty.wav", np.zeros((0, 2)))
        out = DR.judge_remix_mix([{"role": "pad", "path": empty}], render_mod=DREN, sr=SR)
        self.assertFalse(out["ran"], out)
        silent = _write(self.d / "silent.wav", np.zeros((SR * 2, 2)))
        out = DR.judge_remix_mix([{"role": "pad", "path": silent}], render_mod=DREN, sr=SR)
        self.assertFalse(out["ran"], out)
        self.assertTrue(out.get("reason"))

    def test_the_last_pass_only_checks_it_never_moves_unheard(self):
        # review #9: the last pass's moves were applied after the gate had judged the mix, so the faders it reported
        # were never heard and the verdict described another mix
        dur = 6.0
        out, stems = self.judge([_band(dur, 0.1)], _voice(dur, 0.04), {"pad": _band(dur, 0.6, (220.0, 440.0))},
                                balance="forward", max_passes=1)
        self.assertTrue(out["history"][0]["moves"], "the setup must ask for a move")
        self.assertEqual([st["fader_db"] for st in stems], [st["fader_start_db"] for st in stems])

    def test_buried_vocal_turns_the_remix_down_within_3_db_and_leaves_the_song_alone(self):
        dur = 8.0
        song = _band(dur, 0.1)
        song_before = song.copy()
        out, stems = self.judge([song], _voice(dur, 0.04), {"drums": _band(dur, 0.6, (90.0, 180.0, 2000.0)),
                                                             "pad": _band(dur, 0.6, (220.0, 440.0))}, balance="forward")
        self.assertTrue(out["ran"])
        self.assertIn(9, out["history"][0]["failed_checks"], "the setup must start with a buried vocal")
        for st in stems:
            moved = st["fader_db"] - st["fader_start_db"]
            self.assertLess(moved, -0.1, st["role"])
            self.assertGreaterEqual(moved, -3.0 - 1e-9, st["role"])
        self.assertLessEqual(out["passes"], DR.JUDGE_MAX_PASSES)
        self.assertTrue(np.array_equal(song, song_before))
        host_on_disk, _ = sf.read(str(self.d / "host0.wav"), dtype="float32", always_2d=True)
        self.assertTrue(np.allclose(host_on_disk, song_before.astype("float32")), "the song's file is never rewritten")

    def test_song_already_over_the_ceiling_costs_one_pass_and_no_move(self):
        # before: four passes, each turning every remix track down 0.5 dB, and the peak still over the ceiling
        dur = 6.0
        out, stems = self.judge([_band(dur, 0.75)], _voice(dur, 0.45), {"pad": _band(dur, 0.05, (220.0, 330.0))},
                                balance="forward")
        self.assertIn(3, out["failed_checks"])
        self.assertEqual(out["passes"], 1)
        self.assertEqual([st["fader_db"] for st in stems], [st["fader_start_db"] for st in stems])
        self.assertTrue(any("Your song already has this" in f for f in out["findings"]), out["findings"])

    def test_the_app_import_path_is_left_as_it_was(self):
        # review #7: in-process the critic is usually imported already, so this passed without the restore; a fresh
        # interpreter really imports it
        code = ("import sys; from hypnomix.app import daw_remix as DR; before = list(sys.path); "
                "assert 'hypnomix.app.hypnoremix_m4l.hypnoremix_server' not in sys.modules; "
                "DR._remix_critic_module(); assert 'hypnomix.app.hypnoremix_m4l.hypnoremix_server' in sys.modules; "
                "print(sys.path == before)")
        root = str(Path(DR.__file__).resolve().parents[2])
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8",
                             cwd=root, timeout=120)
        self.assertEqual(out.stdout.strip(), "True", out.stderr[-2000:])


def _same_results_cases():
    """Three songs for the judge-memory check: the buried-vocal mix, a quiet one and a vocal-heavy one in two clips."""
    d = 6.0
    return {
        "buried_vocal": ([_band(d, 0.1)], _voice(d, 0.04),
                         {"drums": _band(d, 0.6, (90.0, 180.0, 2000.0)), "pad": _band(d, 0.6, (220.0, 440.0))},
                         {"balance": "forward"}),
        "quiet": ([_band(d, 0.02)], _voice(d, 0.01), {"pad": _band(d, 0.05, (220.0, 330.0))}, {}),
        "vocal_heavy": ([_band(d, 0.08), _band(d, 0.05, (55.0, 82.5))], _voice(d, 0.45),
                        {"keys": _band(d, 0.2, (262.0, 330.0, 392.0)), "bass": _band(d, 0.3, (55.0,))},
                        {"balance": "forward", "full_song": True}),
    }


# What the judge returned on these cases before its memory work (b6259c85, whole-song float64 copies); the work must
# not change a fader, a verdict or a finding, and no measured value by more than 0.01 dB.
SAME_RESULTS_BEFORE = {'buried_vocal': {'fader_db': {'drums': -4.5, 'pad': -9.5},
                  'failed_checks': [9],
                  'findings': ['[#9 vocal_snr_and_anti_acapella] Buried vocals (stems): median '
                               'vocal-to-backing SNR -22.87 dB is below -9.0 dB threshold.'],
                  'history': [{'failed_checks': [9],
                               'moves': [[0, -2.5], [1, -2.5]],
                               'verdict': 'refine'},
                              {'failed_checks': [9],
                               'moves': [[0, -0.5], [1, -0.5]],
                               'verdict': 'refine'},
                              {'failed_checks': [9], 'moves': [], 'verdict': 'review'}],
                  'lufs': -10.94,
                  'passes': 3,
                  'song_failed_checks': ['tonal_balance_corridor'],
                  'true_peak_dbtp': -3.53,
                  'verdict': 'review'},
 'quiet': {'fader_db': {'pad': -9.5},
           'failed_checks': [4, 6],
           'findings': ['[#4 loudness_and_crest] Integrated loudness -33.48 LUFS is outside '
                        "'remix' target [-16.0, -7.5] LUFS.",
                        "[#4 loudness_and_crest] Global crest factor 7.71 dB is below 'remix' "
                        'minimum 8.5 dB (over-compressed / crushed transients).',
                        '[#6 tonal_balance_corridor] Excessive low-mid mud buildup (250–500 Hz '
                        'is +14.00 dB relative to 500–2000 Hz; maximum +5.5 dB).'],
           'history': [{'failed_checks': [4, 6], 'moves': [[0, -2.5]], 'verdict': 'refine'},
                       {'failed_checks': [4, 6], 'moves': [[0, -0.5]], 'verdict': 'refine'},
                       {'failed_checks': [4, 6], 'moves': [], 'verdict': 'review'}],
           'lufs': -33.48,
           'passes': 3,
           'song_failed_checks': ['tonal_balance_corridor'],
           'true_peak_dbtp': -27.92,
           'verdict': 'review'},
 'vocal_heavy': {'fader_db': {'bass': -7.5, 'keys': -4.5},
                 'failed_checks': [4, 10],
                 'findings': ['[#4 loudness_and_crest] Low-end (< 200 Hz) crest factor 5.90 dB '
                              'is below 6.5 dB minimum.',
                              '[#10 intro_outro_envelope] Abrupt hard-chopped ending: final '
                              '100 ms RMS is -12.99 dBFS (exceeds -22.0 dBFS ceiling for '
                              'non-loop delivery).'],
                 'history': [{'failed_checks': [4, 10],
                              'moves': [[1, -1.5]],
                              'verdict': 'refine'},
                             {'failed_checks': [4, 10],
                              'moves': [[1, -1.5]],
                              'verdict': 'refine'},
                             {'failed_checks': [4, 10], 'moves': [], 'verdict': 'review'}],
                 'lufs': -11.74,
                 'passes': 3,
                 'song_failed_checks': ['intro_outro_envelope'],
                 'true_peak_dbtp': -2.57,
                 'verdict': 'review'}}


class JudgeKeepsItsResultsWithLessMemory(JudgeTestBase):
    """The judge now writes the mix, backing, vocal and song WAVs in blocks and skips the song loudness it never used:
    every file the gate reads must hold exactly the samples the whole-song sums gave, and the summary must not move."""

    def _old_way(self, host_parts, vocal, stems, set_info):
        # the judge before: the song read as float32 and summed in float64, the vocal clip summed on its own and added
        # last, then every stem (float32) times its fader gain added to a float64 copy of the whole song
        song = np.zeros((vocal.shape[0], 2))
        for part in host_parts:
            song += part.astype("float32")
        vox = np.zeros((vocal.shape[0], 2)) + vocal.astype("float32")
        host = song + vox
        mix = host.copy()
        for (a, t) in zip(stems.values(), set_info["tracks"]):
            mix += a.astype("float32") * (10.0 ** (t["volume_db"] / 20.0))
        return host, vox, mix

    def test_gate_inputs_are_bit_identical_and_the_summary_is_unchanged(self):
        from unittest import mock
        critic = DR._remix_critic_module()
        read = lambda p: sf.read(str(p), dtype="float32", always_2d=True)[0]   # noqa: E731
        for name, (host_parts, vocal, stems, kw) in _same_results_cases().items():
            with self.subTest(case=name):
                seen: dict[str, list] = {"song": [], "mix": []}
                real_gate, real_mix = critic.evaluate_audio_release_gate, critic.evaluate_and_recommend_mix

                def gate(path, **k):
                    if not seen["mix"]:                     # the song alone, before the first pass
                        seen["song"].append((read(path), read(k["vocal_stem_path"]) if k.get("vocal_stem_path") else None,
                                             read(k["backing_stem_path"]) if k.get("backing_stem_path") else None))
                    return real_gate(path, **k)

                def mix(set_info, path, config, data):
                    seen["mix"].append((set_info, read(path), read(data["vocal_stem_path"]),
                                        read(data["backing_stem_path"])))
                    return real_mix(set_info, path, config, data)

                with mock.patch.object(critic, "evaluate_audio_release_gate", gate), \
                        mock.patch.object(critic, "evaluate_and_recommend_mix", mix):
                    out, _ = self.judge(host_parts, vocal, stems, **kw)
                self.assertTrue(out["ran"], out)
                self.assertTrue(seen["song"] and seen["mix"])
                host, vox, _ = self._old_way(host_parts, vocal, stems, seen["mix"][0][0])
                s_mix, s_vox, s_back = seen["song"][0]
                self.assertTrue(np.array_equal(s_mix, host.astype("float32")), "song")
                self.assertTrue(np.array_equal(s_vox, vox.astype("float32")), "song vocal")
                self.assertTrue(np.array_equal(s_back, (host - vox).astype("float32")), "song backing")
                for set_info, m_mix, m_vox, m_back in seen["mix"]:
                    _, _, want = self._old_way(host_parts, vocal, stems, set_info)
                    self.assertTrue(np.array_equal(m_mix, want.astype("float32")), "mix")
                    self.assertTrue(np.array_equal(m_vox, vox.astype("float32")), "mix vocal")
                    self.assertTrue(np.array_equal(m_back, (want - vox).astype("float32")), "mix backing")
                got = {k: out[k] for k in ("verdict", "passes", "failed_checks", "findings", "fader_db",
                                           "song_failed_checks")}
                got["history"] = [{"verdict": h["verdict"], "failed_checks": h["failed_checks"],
                                   "moves": [(m["track_index"], m["delta_db"]) for m in h["moves"]]}
                                  for h in out["history"]]
                want = dict(SAME_RESULTS_BEFORE[name])
                for key in ("lufs", "true_peak_dbtp"):
                    self.assertAlmostEqual(float(out[key]), want.pop(key), delta=0.01, msg=key)
                # a finding's wording must match; the numbers in it (two decimals) within 0.01 dB
                num = re.compile(r"-?\d+\.\d+")
                got_f, want_f = got.pop("findings"), want.pop("findings")
                self.assertEqual([num.sub("#", f) for f in got_f], [num.sub("#", f) for f in want_f])
                for g, w in zip(got_f, want_f):
                    for x, y in zip(num.findall(g), num.findall(w)):
                        self.assertAlmostEqual(float(x), float(y), delta=0.0101, msg=g)
                self.assertEqual(json.loads(json.dumps(got)), want)


class RenderCarriesTheGate(unittest.TestCase):
    def test_render_blended_stems_reports_the_gate_and_judged_faders(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            song = _write(d / "Pad Keys.wav", _band(8.0, 0.15))
            vox = _write(d / "Lead Vocal.wav", _voice(8.0, 0.3))
            res = DR.render_blended_stems({
                "genre": "dubstep", "bpm": 120.0, "bars": 4, "sr": SR, "render_engine": "dsp",
                "out_dir": str(d / "stems"), "host_audio_paths": [song, vox], "vocal_paths": [vox],
                "add_to_session_scenes": False, "generate_sample_pads": False, "companion_balance": "balanced",
            })
            gate = res.get("release_gate") or {}
            self.assertTrue(gate.get("ran"), gate)
            self.assertTrue(gate["section"])
            self.assertIn(gate["verdict"], ("pass", "review"), "the judge ends on a verdict, never mid-refine")
            active = [s for s in res["stems"] if not s.get("muted_by_default")]
            self.assertTrue(active)
            for st in active:
                self.assertIn(st["role"], gate["fader_db"])
                expected_start = st["fader_beside_db"] if st.get("fader_beside_db") is not None else DR.remix_stem_start_fader_db(st["role"], "balanced")
                self.assertAlmostEqual(gate["fader_start_db"][st["role"]], expected_start)
                self.assertLessEqual(abs(st["fader_db"] - st["fader_start_db"]), 3.0 + 1e-9)

    def test_judge_can_be_turned_off(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            song = _write(d / "Pad Keys.wav", _band(4.0, 0.15))
            res = DR.render_blended_stems({
                "genre": "dubstep", "bpm": 120.0, "bars": 2, "sr": SR, "render_engine": "dsp",
                "out_dir": str(d / "stems"), "host_audio_paths": [song], "judge_mix": False,
                "add_to_session_scenes": False, "generate_sample_pads": False,
            })
            self.assertNotIn("release_gate", res)


class PanelUsesTheJudgedFaders(unittest.TestCase):
    def test_python_start_faders_match_the_panel_table(self):
        start = JS.index("    const bal = String(prefs.companion_balance || 'tucked');")
        end = JS.index("};", JS.index("const roleFaderDb = {")) + 2
        for bal in ("tucked", "balanced", "forward"):
            script = f"var prefs = {{companion_balance: '{bal}'}};\n" + JS[start:end] + "\nconsole.log(JSON.stringify(roleFaderDb));"
            table = json.loads(self._node(script))
            self.assertGreaterEqual(len(table), 11)
            for role, db in table.items():
                self.assertEqual(DR.remix_stem_start_fader_db(role, bal), float(db), (bal, role))
        self.assertEqual(DR.remix_stem_start_fader_db("anything_new", "tucked"), -4.5)

    def _node(self, script: str) -> str:
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        out = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def test_imported_tracks_get_the_judged_fader(self):
        start = JS.index("    const bal = String(prefs.companion_balance || 'tucked');")
        end = JS.index("\n\n", JS.index("const faderDbFor = (role) =>"))
        script = ("var prefs = {companion_balance: 'tucked'};\n"
                  "var renderRes = {release_gate: {fader_db: {drums: -9.5, pad: -6.5, sub_bass: null}}};\n"
                  + JS[start:end] +
                  "\nconsole.log(JSON.stringify([faderDbFor('drums'), faderDbFor('pad'), faderDbFor('sub_bass'), faderDbFor('zzz')]));")
        # a missing judged value falls back to the start fader (null read as 0 dB before: a 8.5 dB jump)
        self.assertEqual(json.loads(self._node(script)), [-9.5, -6.5, -8.5, -4.5])

    def test_notice_says_what_the_gate_found_in_plain_words(self):
        start = JS.index("  const GATE_PLAIN = {")
        end = JS.index("  async function generateAndAddRemix() {")
        script = JS[start:end] + r"""
console.log(JSON.stringify([
  remixGateNote({ran: true, verdict: 'pass', checks_run: [1,2,3,4,5,6,7,8,9], fader_db: {pad: -6.5}, fader_start_db: {pad: -6.5}}),
  remixGateNote({ran: true, verdict: 'review', failed_checks: [9], fader_db: {pad: -9.5}, fader_start_db: {pad: -6.5}}),
  remixGateNote({ran: false}),
  remixGateNote({ran: false, reason: 'The remix stems are empty or too short to judge.'}),
  remixGateNote({ran: true, verdict: 'review', failed_checks: [3]}),
  remixGateNote({ran: true, verdict: 'pass', checks_run: [1,2,3,4,5,6,7,8,9], fader_db: {sub_bass: -6.0}, fader_start_db: {sub_bass: -8.5}}),
  remixGateNote({ran: true, verdict: 'review', failed_checks: [8], fader_db: {sub_bass: -6.0, pad: -8.0}, fader_start_db: {sub_bass: -8.5, pad: -6.5}}),
]));"""
        a, b, c, why, peaks, up, both = json.loads(self._node(script))
        self.assertEqual(a, "Release Gate: all 9 checks passed.")
        self.assertIn("the vocal sits low under the music", b)
        self.assertIn("turned down by up to 3.0 dB", b)
        self.assertEqual(c, "")
        # the HypnoDAW pass: a gate that didn't run said nothing, and +4.5 dBTP peaks read "close to clipping"
        self.assertEqual(why, "Release Gate: not checked. The remix stems are empty or too short to judge.")
        self.assertIn("over it", peaks)
        # review #6: a lift (thin low end, bare a cappella gaps) was announced as "turned down"
        self.assertIn("turned up by up to 2.5 dB", up)
        self.assertNotIn("down", up)
        self.assertIn("adjusted by up to 2.5 dB", both)
        self.assertIn("phase problem", both, "every check has plain words, not a bare number")

    def test_notice_tells_the_songs_own_faults_from_the_remixs(self):
        # the demo song peaks at +4.4 dBFS by itself; the notice blamed the remix laid next to it
        start = JS.index("  const GATE_PLAIN = {")
        end = JS.index("  async function generateAndAddRemix() {")
        script = JS[start:end] + r"""
console.log(JSON.stringify([
  remixGateNote({ran: true, verdict: 'review', failed_checks: [3], song_failed_checks: ['clicks_clipping_and_true_peak']}),
  remixGateNote({ran: true, verdict: 'review', failed_checks: [3, 9], song_failed_checks: ['clicks_clipping_and_true_peak', 'loudness_and_crest']}),
  remixGateNote({ran: true, verdict: 'review', failed_checks: [9], song_failed_checks: ['clicks_clipping_and_true_peak']}),
  GATE_NAMES,
]));"""
        song, mixed, remix, names = json.loads(self._node(script))
        self.assertTrue(song.startswith("Release Gate: your song has this without the remix too: "), song)
        self.assertEqual(mixed.count("without the remix too"), 1)
        self.assertLess(mixed.index("the vocal sits low under the music"), mixed.index("Your song has this without the remix too"))
        self.assertNotIn("without the remix", remix)
        from hypnomix.ears.release_gate import CHECK_NAMES
        self.assertEqual(names, list(CHECK_NAMES), "the page must count the checks as the gate does")


class EndToEndCeiling(unittest.TestCase):
    def test_soft_knee_leaves_the_quiet_part_alone_and_keeps_peaks_under(self):
        # before: tanh over the whole stem bent a -12 dBFS passage and put a 0 dBFS peak at -2.9 dBFS
        ceiling = 10 ** (-1.0 / 20)
        t = np.arange(SR) / SR
        quiet = 0.25 * np.sin(2 * np.pi * 220 * t)
        loud = 1.0 * np.sin(2 * np.pi * 220 * t)
        x = np.stack([np.concatenate([quiet, loud])] * 2, 1)
        y = DR.soft_knee_ceiling(x, ceiling)
        self.assertTrue(np.array_equal(y[:SR], x[:SR]), "under the knee nothing changes")
        self.assertLessEqual(float(np.max(np.abs(y))), ceiling + 1e-12)
        self.assertGreater(20 * np.log10(float(np.max(np.abs(y)))), -1.6, "peaks land just under the ceiling")


if __name__ == "__main__":
    unittest.main()
