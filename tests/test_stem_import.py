"""Tests for 3-mode project import (full, stems-wet, stems-dry) and UI import mode dialog."""
from __future__ import annotations

import io
import os
import shutil
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw
from hypnomix.project import ardour, import_project, stem_import
from tests import test_als2ardour

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_TYPES = {"lv2", "vst3", "lxvst", "macvst", "mac-vst", "windows-vst", "vst", "audiounit", "luaproc"}


def _quiet(*_args, **_kwargs):
    return None


def _wait_job(job_id: str, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        st = daw.import_status(job_id)
        if st.get("state") in ("done", "failed", "unknown"):
            return st
        time.sleep(0.05)
    raise AssertionError(f"import job {job_id} did not finish within {timeout}s")


def _stem_arrays(session_ardour: Path) -> dict[str, np.ndarray]:
    root = ET.parse(session_ardour).getroot()
    sess_name = root.get("name") or session_ardour.stem
    audio_dir = session_ardour.parent / "interchange" / sess_name / "audiofiles"
    sources = {
        s.get("id"): s.get("name")
        for s in (root.find("Sources") or [])
        if s.get("id") and s.get("name")
    }
    playlists = {pl.get("id"): pl for pl in (root.find("Playlists") or []) if pl.get("id")}
    out: dict[str, np.ndarray] = {}
    for rt in root.find("Routes") or []:
        pi = rt.find("PresentationInfo")
        flags = (pi.get("flags") if pi is not None else "") or ""
        if "AudioTrack" not in flags:
            continue
        pl = playlists.get(rt.get("audio-playlist") or "")
        rg = pl.find("Region") if pl is not None else None
        assert rg is not None, f"missing region on stem track {rt.get('name')}"
        l_path = audio_dir / sources[rg.get("source-0")]
        r_path = audio_dir / sources[rg.get("source-1")]
        l_data, _ = sf.read(str(l_path), dtype="float32")
        r_data, _ = sf.read(str(r_path), dtype="float32")
        out[rt.get("name") or ""] = np.stack([l_data, r_data], axis=1)
    return out


class NormalizeModeTest(unittest.TestCase):
    def test_valid_aliases_and_invalid_values(self):
        for raw, want in (
            (None, "full"),
            ("", "full"),
            ("full", "full"),
            ("FULL", "full"),
            ("stems-dry", "stems-dry"),
            ("dry", "stems-dry"),
            ("stems_dry", "stems-dry"),
            ("stems-wet", "stems-wet"),
            ("wet", "stems-wet"),
            ("stems_wet", "stems-wet"),
            ("effected", "stems-wet"),
        ):
            self.assertEqual(stem_import.normalize_mode(raw), want)
        for bad in ("bogus", "stems", "partial", 123):
            with self.assertRaises(ValueError):
                stem_import.normalize_mode(bad)


class OfflineStemImportTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="hx-stem-test-"))
        self.als = test_als2ardour.make_set(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_stems_dry_and_wet_offline_fallback(self):
        with mock.patch.dict(os.environ, {"HYPNOMIX_STEM_NO_ENGINE": "1"}):
            self.assertIsNone(stem_import.find_engine_binary())
            dry_f, dry_rep, dry_sum = import_project.convert(
                self.als, self.d / "out_dry", log=_quiet, mode="stems-dry"
            )
            wet_f, wet_rep, wet_sum = import_project.convert(
                self.als, self.d / "out_wet", log=_quiet, mode="stems-wet"
            )

        self.assertIn("Dry", dry_sum)
        self.assertIn("Wet", wet_sum)

        dry_root = ET.parse(dry_f).getroot()
        wet_root = ET.parse(wet_f).getroot()
        for root_el in (dry_root, wet_root):
            routes = list(root_el.find("Routes") or [])
            non_master = []
            for rt in routes:
                pi = rt.find("PresentationInfo")
                flags = (pi.get("flags") if pi is not None else "") or ""
                if "MasterOut" in flags:
                    continue
                self.assertIn("AudioTrack", flags)
                self.assertNotIn("MidiTrack", flags)
                self.assertNotIn("AudioBus", flags)
                procs = [p for p in rt.findall("Processor") if (p.get("type") or "").lower() in PLUGIN_TYPES]
                self.assertEqual(procs, [])
                amp = rt.find("./Processor[@type='amp']/Controllable[@name='gaincontrol']")
                self.assertIsNotNone(amp)
                self.assertAlmostEqual(float(amp.get("value")), 1.0, places=5)
                pan = rt.find("./Pannable/Controllable[@name='pan-azimuth']")
                self.assertIsNotNone(pan)
                self.assertAlmostEqual(float(pan.get("value")), 0.5, places=5)
                non_master.append(rt)
            self.assertGreaterEqual(len(non_master), 4)

        rb_dry = ardour.read(dry_f)
        rb_wet = ardour.read(wet_f)
        self.assertGreaterEqual(len([t for t in rb_dry.tracks if t.name != "Master"]), 4)
        self.assertGreaterEqual(len([t for t in rb_wet.tracks if t.name != "Master"]), 4)

        dry_audio = _stem_arrays(dry_f)
        wet_audio = _stem_arrays(wet_f)
        self.assertIn("Lead", dry_audio)
        self.assertIn("Lead", wet_audio)
        self.assertGreater(float(np.max(np.abs(dry_audio["Lead"]))), 0.01)
        self.assertGreater(float(np.max(np.abs(wet_audio["Lead"]))), 0.01)

        # Dry has centered pan & unity gain (L == R on mono source), while Wet bakes in fader/pan/FX
        lead_dry = dry_audio["Lead"]
        lead_wet = wet_audio["Lead"][:len(lead_dry)]
        self.assertAlmostEqual(float(np.max(np.abs(lead_dry[:, 0] - lead_dry[:, 1]))), 0.0, places=5)
        self.assertGreater(float(np.max(np.abs(lead_wet[:, 1] - lead_wet[:, 0]))), 0.01)
        self.assertGreater(float(np.sqrt(np.mean((lead_dry - lead_wet) ** 2))), 0.005)

        dry_rep_text = dry_rep.read_text(encoding="utf-8")
        wet_rep_text = wet_rep.read_text(encoding="utf-8")
        self.assertIn("Stems Only — Dry", dry_rep_text)
        self.assertIn("Stems Only — Wet / Effected", wet_rep_text)

    def test_midi_drum_stem_offline_fallback(self):
        import gzip
        notes = (
            '<MidiNoteEvent Time="0" Duration="0.25" Velocity="110" OffVelocity="0" NoteId="0"/>'
            '<MidiNoteEvent Time="1" Duration="0.25" Velocity="105" OffVelocity="0" NoteId="1"/>'
            '<MidiNoteEvent Time="2" Duration="0.25" Velocity="95" OffVelocity="0" NoteId="2"/>'
        )
        drum_als_xml = (
            '<?xml version="1.0" encoding="UTF-8"?><Ableton MajorVersion="5" MinorVersion="12.0_12402" '
            'Creator="Ableton Live 12.4"><LiveSet><Tracks>'
            '<MidiTrack Id="15"><Name><EffectiveName Value="Drums"/></Name><Color Value="14"/>'
            '<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            '<MidiOutputRouting><Target Value="MidiOut/None"/></MidiOutputRouting>'
            + test_als2ardour._mixer(300)
            + '<MainSequencer><ClipTimeable><ArrangerAutomation><Events><MidiClip Id="8" Time="0">'
            '<CurrentStart Value="0"/><CurrentEnd Value="4"/><Loop><LoopStart Value="0"/><LoopEnd Value="4"/>'
            '<StartRelative Value="0"/><LoopOn Value="false"/></Loop><Name Value="beat"/><Disabled Value="false"/>'
            f'<Notes><KeyTracks><KeyTrack Id="0"><Notes>{notes}</Notes><MidiKey Value="36"/></KeyTrack></KeyTracks>'
            '</Notes></MidiClip></Events></ArrangerAutomation></ClipTimeable></MainSequencer>'
            '<DeviceChain><Devices><DrumGroupDevice Id="0"/></Devices></DeviceChain></DeviceChain></MidiTrack>'
            '</Tracks><MainTrack><Name><EffectiveName Value="Main"/></Name><AutomationEnvelopes><Envelopes/>'
            '</AutomationEnvelopes><DeviceChain><Mixer><Volume><Manual Value="1"/><AutomationTarget Id="390"/></Volume>'
            '<Pan><Manual Value="0"/><AutomationTarget Id="391"/></Pan>'
            '<Speaker><Manual Value="true"/><AutomationTarget Id="392"/></Speaker><Sends/>'
            '<Tempo><Manual Value="120"/><AutomationTarget Id="400"/></Tempo>'
            '<TimeSignature><Manual Value="201"/></TimeSignature></Mixer>'
            '<DeviceChain><Devices/></DeviceChain></DeviceChain></MainTrack><SendsPre/></LiveSet></Ableton>'
        )
        drum_proj = self.d / "Drum Project"
        drum_proj.mkdir()
        drum_als = drum_proj / "Drums.als"
        with gzip.open(drum_als, "wb") as fh:
            fh.write(drum_als_xml.encode("utf-8"))
        with mock.patch.dict(os.environ, {"HYPNOMIX_STEM_NO_ENGINE": "1"}):
            out_f, rep, _ = import_project.convert(drum_als, self.d / "midi_stems", log=_quiet, mode="stems-dry")
        arrs = _stem_arrays(out_f)
        self.assertIn("Drums", arrs)
        self.assertGreater(float(np.max(np.abs(arrs["Drums"]))), 0.01)
        self.assertIn("Stems Only — Dry", rep.read_text(encoding="utf-8"))


def _real_engine_binary() -> Path | None:
    cand = Path("~/.hypnomix/engine/0.3.0/bin/hypnomix-engine").expanduser()
    if cand.is_file() and os.access(cand, os.X_OK):
        return cand
    try:
        import pwd
        real_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        cand2 = real_home / ".hypnomix" / "engine" / "0.3.0" / "bin" / "hypnomix-engine"
        if cand2.is_file() and os.access(cand2, os.X_OK):
            return cand2
    except Exception:
        pass
    return None


class LiveEngineStemImportTest(unittest.TestCase):
    ENGINE = _real_engine_binary()

    @unittest.skipUnless(ENGINE is not None, "headless engine binary not installed")
    def test_live_engine_stems_export_dry_vs_wet(self):
        d = Path(tempfile.mkdtemp(prefix="hx-stem-eng-"))
        try:
            als = test_als2ardour.make_set(d)
            with mock.patch.dict(os.environ, {"HYPNOMIX_ENGINE": str(self.ENGINE)}):
                dry_f, dry_rep, _ = import_project.convert(als, d / "eng_dry", log=_quiet, mode="stems-dry")
                wet_f, wet_rep, _ = import_project.convert(als, d / "eng_wet", log=_quiet, mode="stems-wet")

            self.assertIn("headless HypnoMix engine", dry_rep.read_text(encoding="utf-8"))
            self.assertIn("headless HypnoMix engine", wet_rep.read_text(encoding="utf-8"))
            dry_audio = _stem_arrays(dry_f)
            wet_audio = _stem_arrays(wet_f)
            self.assertIn("Lead", dry_audio)
            self.assertIn("Lead", wet_audio)
            lead_dry = dry_audio["Lead"]
            lead_wet = wet_audio["Lead"][:len(lead_dry)]
            self.assertGreater(float(np.max(np.abs(lead_dry))), 0.01)
            self.assertGreater(float(np.max(np.abs(lead_wet))), 0.01)
            self.assertGreater(float(np.sqrt(np.mean((lead_dry - lead_wet) ** 2))), 0.005)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class ApiAndCliModeTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="hx-stem-api-"))
        self.als = test_als2ardour.make_set(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_api_import_modes_and_validation(self):
        with mock.patch.dict(os.environ, {"HYPNOMIX_STEM_NO_ENGINE": "1"}):
            for mode, out_name, phrase in (
                ("stems-dry", "api_dry", "Stems Only — Dry"),
                ("stems-wet", "api_wet", "Stems Only — Wet / Effected"),
                (None, "api_full", "Import report:"),
            ):
                payload = {"path": str(self.als), "out": str(self.d / out_name)}
                if mode is not None:
                    payload["mode"] = mode
                code, res = daw.handle_post("/api/daw/import", payload)
                self.assertEqual(code, 200)
                st = _wait_job(res["job"])
                self.assertEqual(st["state"], "done", st)
                self.assertEqual(st["mode"], mode or "full")
                self.assertIn(phrase, st["report"])

        with self.assertRaises(ValueError):
            daw.import_start(str(self.als), str(self.d / "bad_out"), mode="invalid-mode")

    def test_cli_mode_flag_and_tty_prompt(self):
        with mock.patch.dict(os.environ, {"HYPNOMIX_STEM_NO_ENGINE": "1"}):
            out1 = self.d / "cli_dry"
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                import_project.main([str(self.als), str(out1), "--mode", "stems-dry"])
            self.assertIn("Stems Only — Dry", (out1 / "IMPORT-REPORT.md").read_text(encoding="utf-8"))

            out2 = self.d / "cli_prompt_wet"
            with mock.patch.dict(os.environ, {"HYPNOMIX_FORCE_PROMPT": "1"}), \
                    mock.patch("sys.stdin") as fake_in, mock.patch("builtins.input", return_value="2"), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                fake_in.isatty.return_value = True
                import_project.main([str(self.als), str(out2)])
            self.assertIn("Stems Only — Wet / Effected", (out2 / "IMPORT-REPORT.md").read_text(encoding="utf-8"))

            out3 = self.d / "cli_prompt_dry"
            with mock.patch.dict(os.environ, {"HYPNOMIX_FORCE_PROMPT": "1"}), \
                    mock.patch("sys.stdin") as fake_in, mock.patch("builtins.input", return_value="3"), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                fake_in.isatty.return_value = True
                import_project.main([str(self.als), str(out3)])
            self.assertIn("Stems Only — Dry", (out3 / "IMPORT-REPORT.md").read_text(encoding="utf-8"))


class ImportModeUiPresenceTest(unittest.TestCase):
    def test_js_and_css_contain_three_mode_import_dialog(self):
        js = (ROOT / "hypnomix" / "app" / "daw" / "js" / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "hypnomix" / "app" / "daw" / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn("HX.askImportMode", js)
        for token in ("'full'", "'stems-wet'", "'stems-dry'", "Full Import & Rebuild", "Stems Only — Wet", "Stems Only — Dry"):
            self.assertIn(token, js)
        for cls in (".hx-import-dlg", ".hx-import-cards", ".hx-import-card"):
            self.assertIn(cls, css)


if __name__ == "__main__":
    unittest.main()
