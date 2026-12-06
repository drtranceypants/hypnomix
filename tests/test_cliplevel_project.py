"""cliplevel_project and clipmatch --project on synthetic REAPER (.rpp) and HypnoMix Studio (.ardour) projects."""
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix import project as PJ
from hypnomix.core import dsp
from hypnomix.project import ardour_edit as AE
from hypnomix.project import rpp_edit as RE
from hypnomix.project.model import render_clip
from hypnomix.session import cliplevel_project as CP
from hypnomix.studio import clipmatch as CM

SR = 44100


def _sine_wav(path, freq, seconds=2.0, amp=0.25):
    t = np.arange(int(seconds * SR)) / SR
    y = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    sf.write(str(path), y, SR)
    return path


def _make_rpp(folder, tracks_spec):
    """Build a minimal valid .rpp. tracks_spec: [(name, [(start, length, wav_name, vol, automated)])]."""
    lines = [
        "<REAPER_PROJECT 0.1 \"7.0\" 1700000000",
        "  TEMPO 120 4 4",
        f"  SAMPLERATE {SR} 0 0",
    ]
    for ti, (tname, items) in enumerate(tracks_spec, 1):
        lines += [
            f"  <TRACK {{{ti:08d}-0000-0000-0000-000000000000}}",
            f"    NAME \"{tname}\"",
            "    VOLPAN 1 0 -1 -1 1",
            "    MUTESOLO 0 0 0",
            "    ISBUS 0 0",
        ]
        for ii, (start, length, wav_name, vol, automated) in enumerate(items, 1):
            lines += [
                "    <ITEM",
                f"      POSITION {start}",
                f"      LENGTH {length}",
                "      LOOP 0",
                "      MUTE 0 0",
                f"      IGUID {{{ti:08d}-{ii:04d}-0000-0000-000000000000}}",
                f"      NAME \"{tname} {ii}\"",
                f"      VOLPAN {vol} 0 1 -1",
                "      SOFFS 0",
                "      PLAYRATE 1 1 0 -1 0 0.0025",
                "      <SOURCE WAVE",
                f"        FILE \"{wav_name}\"",
                "      >",
            ]
            if automated:
                lines += [
                    "      <VOLENV",
                    "        ACT 1 -1",
                    "        PT 0 1 0",
                    f"        PT {length} 0.8 0",
                    "      >",
                ]
            lines.append("    >")
        lines.append("  >")
    lines.append(">")
    p = folder / "Demo.rpp"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def _make_ardour(folder, tracks_spec):
    """Build a minimal valid HypnoMix Studio (.ardour) session folder.
    tracks_spec: [(name, [(start, length, wav_name, gain, automated)])]."""
    audio_dir = folder / "interchange" / folder.name / "audiofiles"
    audio_dir.mkdir(parents=True, exist_ok=True)
    # Copy any wavs from folder into audiofiles so the session reader finds them
    sources_xml = []
    src_ids = {}
    nxt = 100
    for _, items in tracks_spec:
        for _, _, wav_name, _, _ in items:
            if wav_name not in src_ids:
                src_ids[wav_name] = nxt
                nxt += 1
                src_file = folder / wav_name
                dst_file = audio_dir / wav_name
                if src_file.exists() and not dst_file.exists():
                    dst_file.write_bytes(src_file.read_bytes())
                sources_xml.append(
                    f'    <Source name="{wav_name}" type="audio" flags="" id="{src_ids[wav_name]}" '
                    f'channel="0" origin="{wav_name}"/>'
                )

    routes_xml = []
    playlists_xml = []
    for ti, (tname, items) in enumerate(tracks_spec, 1):
        rid = nxt; nxt += 1
        pid = nxt; nxt += 1
        amp_id = nxt; nxt += 1
        gc_id = nxt; nxt += 1
        pan_id = nxt; nxt += 1
        mm_id = nxt; nxt += 1
        pl_name = f"{tname}.1"
        routes_xml.append(
            f'    <Route id="{rid}" name="{tname}" default-type="audio" active="1" '
            f'audio-playlist="{pid}">\n'
            f'      <PresentationInfo order="{ti}" flags="AudioTrack,OrderSet"/>\n'
            f'      <Processor id="{amp_id}" name="Amp" active="1" type="amp">\n'
            f'        <Controllable name="gaincontrol" id="{gc_id}" flags="GainLike" value="1"/>\n'
            f'      </Processor>\n'
            f'      <Pannable>\n'
            f'        <Controllable name="pan-azimuth" id="{pan_id}" flags="" value="0.5"/>\n'
            f'      </Pannable>\n'
            f'      <MuteMaster id="{mm_id}" mute-point="PostFader" muted="0"/>\n'
            f'    </Route>'
        )
        regs = []
        for ii, (start, length, wav_name, gain, automated) in enumerate(items, 1):
            rg_id = nxt; nxt += 1
            sid = src_ids[wav_name]
            s_pos = int(round(start * SR))
            s_len = int(round(length * SR))
            env_attr = 'envelope-active="1"' if automated else 'envelope-active="0"'
            env_child = ""
            if automated:
                al_id = nxt; nxt += 1
                env_child = (
                    f'\n        <Envelope default="no">\n'
                    f'          <AutomationList automation-id="envelope" id="{al_id}" state="Play">\n'
                    f'            <events>\n0 1\n{s_len} 0.8\n</events>\n'
                    f'          </AutomationList>\n'
                    f'        </Envelope>\n      '
                )
            regs.append(
                f'      <Region id="{rg_id}" name="{tname} {ii}" type="audio" '
                f'position="{s_pos}" length="{s_len}" start="0" '
                f'scale-amplitude="{gain}" muted="0" opaque="1" layering-index="0" '
                f'fade-in-active="0" fade-out-active="0" {env_attr} '
                f'source-0="{sid}" master-source-0="{sid}">{env_child}</Region>'
            )
        playlists_xml.append(
            f'    <Playlist id="{pid}" name="{pl_name}" type="audio">\n'
            + "\n".join(regs)
            + "\n    </Playlist>"
        )

    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Session version="6000" name="{folder.name}" sample-rate="{SR}">\n'
        f'  <TempoMap>\n'
        f'    <Tempo start="1|1|0" beats-per-minute="120" note-type="4" movable="0"/>\n'
        f'    <Meter start="1|1|0" note-type="4" divisions-per-bar="4" movable="0"/>\n'
        f'  </TempoMap>\n'
        f'  <Sources>\n' + "\n".join(sources_xml) + "\n  </Sources>\n"
        f'  <Routes>\n' + "\n".join(routes_xml) + "\n  </Routes>\n"
        f'  <Playlists>\n' + "\n".join(playlists_xml) + "\n  </Playlists>\n"
        f'</Session>\n'
    )
    p = folder / f"{folder.name}.ardour"
    p.write_text(xml, encoding="utf-8")
    return p


class ClipLevelProjectTest(unittest.TestCase):
    def _build_wavs(self, d):
        _sine_wav(d / "lead.wav", 330.0, 2.0, amp=0.4)
        _sine_wav(d / "harm_hi.wav", 440.0, 2.0, amp=0.25)
        _sine_wav(d / "harm_lo.wav", 220.0, 2.0, amp=0.25)

    def _harmony_spec(self, automated_mid=False):
        quiet = 10 ** (-6.0 / 20.0)
        return [
            ("Lead Vocal", [(0.0, 2.0, "lead.wav", 1.0, False),
                            (4.0, 2.0, "lead.wav", 1.0, False),
                            (8.0, 2.0, "lead.wav", 1.0, False)]),
            ("Harmony High", [(0.0, 2.0, "harm_hi.wav", 1.0, False),
                              (4.0, 2.0, "harm_hi.wav", 1.0, False),
                              (8.0, 2.0, "harm_hi.wav", 1.0, False)]),
            ("Harmony Low", [(0.0, 2.0, "harm_lo.wav", 1.0, False),
                             (4.0, 2.0, "harm_lo.wav", quiet, automated_mid),
                             (8.0, 2.0, "harm_lo.wav", 1.0, False)]),
        ]

    def test_rpp_propose_and_apply(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            self._build_wavs(d)
            src = _make_rpp(d, self._harmony_spec())
            before = src.read_text(encoding="utf-8")

            props, meta = CP.propose(src)
            fs = CP.findings(props)
            self.assertEqual(meta["lower"], ["Harmony Low"])
            self.assertEqual(len(fs), 1)
            self.assertEqual(fs[0]["id"], "cliplevel-1")
            self.assertEqual(fs[0]["track"], "Harmony Low")
            self.assertIn("never applied unless approved", fs[0]["fix"])

            out = d / "Demo (leveled).rpp"
            done = CP.apply(src, out, props, fs, {"cliplevel-1"})
            self.assertEqual(done, 1)
            self.assertEqual(RE.check(src, out), [])
            self.assertEqual(src.read_text(encoding="utf-8"), before)

            p_after = PJ.load(out)
            mid = p_after.track("Harmony Low").clips[1]
            self.assertGreater(mid.gain, 0.9)

    def test_ardour_propose_and_apply(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "DemoSession"
            d.mkdir()
            self._build_wavs(d)
            src = _make_ardour(d, self._harmony_spec())
            before = src.read_text(encoding="utf-8")

            props, meta = CP.propose(src)
            fs = CP.findings(props)
            self.assertEqual(meta["lower"], ["Harmony Low"])
            self.assertEqual(len(fs), 1)
            self.assertEqual(fs[0]["id"], "cliplevel-1")
            self.assertEqual(fs[0]["track"], "Harmony Low")

            out = d / "DemoSession (leveled).ardour"
            done = CP.apply(src, out, props, fs, {"cliplevel-1"})
            self.assertEqual(done, 1)
            self.assertEqual(AE.check(src, out), [])
            self.assertEqual(src.read_text(encoding="utf-8"), before)

            p_after = PJ.load(out)
            mid = p_after.track("Harmony Low").clips[1]
            self.assertGreater(mid.level, 0.9)

    def test_automated_item_volume_never_touched(self):
        with tempfile.TemporaryDirectory() as td:
            d1 = Path(td) / "rpp"
            d1.mkdir()
            self._build_wavs(d1)
            src_rpp = _make_rpp(d1, self._harmony_spec(automated_mid=True))
            props_rpp, _ = CP.propose(src_rpp)
            self.assertEqual(props_rpp, [])

            d2 = Path(td) / "StudioAuto"
            d2.mkdir()
            self._build_wavs(d2)
            src_ar = _make_ardour(d2, self._harmony_spec(automated_mid=True))
            props_ar, _ = CP.propose(src_ar)
            self.assertEqual(props_ar, [])


class ClipMatchProjectTest(unittest.TestCase):
    def _three_clips_spec(self):
        return [
            ("Lead Vocal", [
                (0.0, 2.0, "vox.wav", 1.0, False),
                (4.0, 2.0, "vox.wav", 10 ** (-6.0 / 20.0), False),
                (8.0, 2.0, "vox.wav", 10 ** (4.0 / 20.0), False),
            ]),
        ]

    def _assert_even(self, proj_path):
        p = PJ.load(proj_path)
        t = p.track("Lead Vocal")
        levels = [dsp.active_lufs(render_clip(c, SR, [], t.name), SR) for c in t.clips]
        self.assertLess(max(levels) - min(levels), 1.0, f"clips not evened within 1 dB: {levels}")

    def test_clipmatch_rpp(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            _sine_wav(d / "vox.wav", 300.0, 2.0, amp=0.2)
            src = _make_rpp(d, self._three_clips_spec())
            before = src.read_text(encoding="utf-8")

            p, t, items, sr = CM.project_clips(src, "Lead Vocal")
            rows, _ = CM.analyse([(lbl, seg) for _, lbl, seg, _ in items], sr, None, 0.0)
            out = d / "Demo (matched).rpp"
            CM.apply_project(src, out, p, items, rows)

            self.assertEqual(RE.check(src, out), [])
            self.assertEqual(src.read_text(encoding="utf-8"), before)
            self._assert_even(out)

    def test_clipmatch_ardour(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "MatchSession"
            d.mkdir()
            _sine_wav(d / "vox.wav", 300.0, 2.0, amp=0.2)
            src = _make_ardour(d, self._three_clips_spec())
            before = src.read_text(encoding="utf-8")

            p, t, items, sr = CM.project_clips(src, "Lead Vocal")
            rows, _ = CM.analyse([(lbl, seg) for _, lbl, seg, _ in items], sr, None, 0.0)
            out = d / "MatchSession (matched).ardour"
            CM.apply_project(src, out, p, items, rows)

            self.assertEqual(AE.check(src, out), [])
            self.assertEqual(src.read_text(encoding="utf-8"), before)
            self._assert_even(out)

    def test_clipmatch_command_default_tone(self):
        """The command itself, default --tone (tone curves on rendered mono clips), --apply NEW and bare --apply."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            _sine_wav(d / "vox.wav", 300.0, 2.0, amp=0.2)
            src = _make_rpp(d, self._three_clips_spec())
            before = src.read_text(encoding="utf-8")
            out = d / "Demo (matched).rpp"
            argv = ["clipmatch", "--project", str(src), "--track", "Lead Vocal", "--apply", str(out), "--out", str(d / "o")]
            with mock.patch("sys.argv", argv):
                CM.main()
            self.assertEqual(RE.check(src, out), [])
            self.assertEqual(src.read_text(encoding="utf-8"), before)
            with mock.patch("sys.argv", argv[:5] + ["--apply", "--out", str(d / "o")]), \
                    self.assertRaises(SystemExit) as cm:
                CM.main()
            self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
