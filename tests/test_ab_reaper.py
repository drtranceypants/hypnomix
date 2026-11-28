"""`hypnomix ab` previews for REAPER .rpp projects: clip fixes, timing nudges, ReaComp device/sidechain
changes, masking cuts, repaired recordings, and reasons for findings without a model."""
import base64
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.workflow import ab

SR = 44100


def rms_db(x):
    return 10.0 * np.log10(float(np.mean(np.square(x))) + 1e-12)


def reacomp_vals(thresh_db=-12.0, ratio=4.0, attack_ms=10.0, release_ms=100.0, detector_ch=0):
    vals = [0.0] * 17
    vals[0] = float(10 ** (thresh_db / 20.0))      # thresh
    vals[1] = float((ratio - 1.0) / 99.0)          # ratio
    vals[2] = float(attack_ms / 500.0)             # attack
    vals[3] = float(release_ms / 5000.0)           # release
    vals[6] = 1.0                                  # lowpass off
    vals[7] = 0.0                                  # hipass off
    vals[8] = float(detector_ch / 1084.0)          # detector channel (0 = main, 2 = 3/4)
    vals[10] = 0.0                                 # dry = -inf
    vals[11] = 1.0                                 # wet = 0 dB
    return vals


def reacomp_vst_chunk(thresh_db=-12.0, ratio=4.0, attack_ms=10.0, release_ms=100.0, detector_ch=0):
    """Minimal valid ReaComp VST chunk whose base64 state `sidechain_project.State` reads and writes."""
    vals = reacomp_vals(thresh_db, ratio, attack_ms, release_ms, detector_ch)
    state = bytes.fromhex("efbeadde0df0adde") + struct.pack(f"<{len(vals)}f", *vals)
    # header: 3 ints (0, 0, n_in=0), n_out=0, size, 2 ints, then state
    blob = struct.pack("<6i", 0, 0, 0, 0, len(state), 0) + struct.pack("<i", 0) + state
    b64 = base64.b64encode(blob).decode()
    return "\n".join([
        '      <VST "VST: ReaComp (Cockos)" reacomp.vst.dylib 0 "" 1919247213<5653547265636D726561636F6D700000> ""',
        f"        {b64}",
        "      >",
    ])


def make_rpp(proj_dir):
    """Build a synthetic 3-track .rpp with generated WAVs (relative paths) and ReaComp FX."""
    t = np.arange(SR * 4) / SR
    # Lead: 440 Hz tone with a burst at 2.0-2.2 s (for dip/cut/fade/reacomp/masking)
    lead = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    lead[int(2.0 * SR):int(2.2 * SR)] *= 2.0
    sf.write(str(proj_dir / "Lead.wav"), lead, SR)

    # Bass: 110 Hz tone (for sidechain + masking)
    bass = (0.35 * np.sin(2 * np.pi * 110 * t) + 0.15 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    sf.write(str(proj_dir / "Bass.wav"), bass, SR)

    # Drums: percussive hits every 0.5 s (for timing nudge + sidechain trigger)
    drums = np.zeros(SR * 4, dtype=np.float32)
    for sec in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5):
        i = int(sec * SR)
        env = np.exp(-np.arange(int(0.15 * SR)) / (0.02 * SR))
        drums[i:i + len(env)] += (0.8 * env * np.sin(2 * np.pi * 80 * np.arange(len(env)) / SR)).astype(np.float32)
    sf.write(str(proj_dir / "Drums.wav"), drums, SR)

    rpp_text = f"""<REAPER_PROJECT 0.1 "7.86/macOS-arm64" 1700000000
  TEMPO 120 4 4
  SAMPLERATE {SR} 0 0
  <TRACK {{11111111-1111-1111-1111-111111111111}}
    NAME "Drums"
    VOLPAN 1 0 -1 -1 1
    MUTESOLO 0 0 0
    IPHASE 0
    ISBUS 0 0
    <ITEM
      POSITION 0
      LENGTH 4
      LOOP 0
      MUTE 0 0
      IGUID {{AAAAAAAA-1111-1111-1111-111111111111}}
      NAME "Drums.wav"
      VOLPAN 1 0 1 -1
      SOFFS 0
      PLAYRATE 1 1 0 -1 0 0.0025
      FADEIN 1 0 0 1 0 0 0
      FADEOUT 1 0 0 1 0 0 0
      <SOURCE WAVE
        FILE "Drums.wav"
      >
    >
  >
  <TRACK {{22222222-2222-2222-2222-222222222222}}
    NAME "Lead"
    VOLPAN 1 0 -1 -1 1
    MUTESOLO 0 0 0
    IPHASE 0
    ISBUS 0 0
    <FXCHAIN
      WNDRECT 0 0 0 0
      SHOW 0
      LASTSEL 0
      DOCKED 0
      BYPASS 0 0 0
{reacomp_vst_chunk(thresh_db=-6.0, ratio=2.0, attack_ms=20.0, release_ms=150.0, detector_ch=0)}
    >
    <ITEM
      POSITION 0
      LENGTH 2
      LOOP 0
      MUTE 0 0
      IGUID {{BBBBBBBB-1111-1111-1111-111111111111}}
      NAME "Lead.wav"
      VOLPAN 1 0 1 -1
      SOFFS 0
      PLAYRATE 1 1 0 -1 0 0.0025
      FADEIN 1 0 0 1 0 0 0
      FADEOUT 1 0 0 1 0 0 0
      <SOURCE WAVE
        FILE "Lead.wav"
      >
    >
    <ITEM
      POSITION 2
      LENGTH 2
      LOOP 0
      MUTE 0 0
      IGUID {{BBBBBBBB-2222-2222-2222-222222222222}}
      NAME "Lead.wav"
      VOLPAN 1 0 1 -1
      SOFFS 2
      PLAYRATE 1 1 0 -1 0 0.0025
      FADEIN 1 0 0 1 0 0 0
      FADEOUT 1 0 0 1 0 0 0
      <SOURCE WAVE
        FILE "Lead.wav"
      >
    >
  >
  <TRACK {{33333333-3333-3333-3333-333333333333}}
    NAME "Bass"
    VOLPAN 1 0 -1 -1 1
    MUTESOLO 0 0 0
    IPHASE 0
    ISBUS 0 0
    NCHAN 4
    AUXRECV 0 0 1 0 0 0 0 0 2 -1:U 0 -1 ''
    <FXCHAIN
      WNDRECT 0 0 0 0
      SHOW 0
      LASTSEL 0
      DOCKED 0
      BYPASS 0 0 0
{reacomp_vst_chunk(thresh_db=-10.0, ratio=2.0, attack_ms=15.0, release_ms=200.0, detector_ch=2)}
    >
    <ITEM
      POSITION 0
      LENGTH 4
      LOOP 0
      MUTE 0 0
      IGUID {{CCCCCCCC-1111-1111-1111-111111111111}}
      NAME "Bass.wav"
      VOLPAN 1 0 1 -1
      SOFFS 0
      PLAYRATE 1 1 0 -1 0 0.0025
      FADEIN 1 0 0 1 0 0 0
      FADEOUT 1 0 0 1 0 0 0
      <SOURCE WAVE
        FILE "Bass.wav"
      >
    >
  >
>
"""
    rpp_path = proj_dir / "Demo.rpp"
    rpp_path.write_text(rpp_text, encoding="utf-8")
    return rpp_path


class ReaperABTests(unittest.TestCase):
    def test_reaper_ab_builds_level_matched_pairs_and_leaves_project_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj_dir = root / "project"
            proj_dir.mkdir()
            rpp_path = make_rpp(proj_dir)
            orig_bytes = rpp_path.read_bytes()
            orig_mtime = rpp_path.stat().st_mtime

            sd = root / "scan"
            sd.mkdir()
            (sd / "scan.json").write_text(json.dumps({
                "mode": "reaper",
                "set": str(rpp_path),
                "set_mtime": orig_mtime,
            }), encoding="utf-8")

            findings = [
                # 1. Clip fix: fade
                {
                    "id": "cl-1", "tool": "clips", "kind": "click", "track": "Lead",
                    "where": "1.1.00 (0.00 s)", "applies": "set",
                    "edit": {
                        "op": "fade", "which": "in", "seconds": 0.02,
                        "item": {"guid": "{BBBBBBBB-1111-1111-1111-111111111111}", "track": "Lead", "start": 0.0},
                    },
                },
                # 2. Clip fix: cut
                {
                    "id": "cl-2", "tool": "clips", "kind": "cut", "track": "Lead",
                    "where": "2.1.00 (2.00 s)", "applies": "set",
                    "edit": {
                        "op": "cut", "t": 2.0, "size": 6.0, "fade": 0.01, "ease": 0.3, "amount": 0.5,
                        "item": {"guid": "{BBBBBBBB-2222-2222-2222-222222222222}", "track": "Lead", "start": 2.0},
                        "prev": {"guid": "{BBBBBBBB-1111-1111-1111-111111111111}", "track": "Lead", "start": 0.0},
                    },
                },
                # 3. Clip fix: dip
                {
                    "id": "cl-3", "tool": "clips", "kind": "spike", "track": "Lead",
                    "where": "2.1.00 (2.00 s)", "applies": "set",
                    "edit": {"op": "dip", "t0": 2.0, "t1": 2.2, "db": 4.0, "ramp": 0.02},
                },
                # 4. Timing nudge (stretch markers)
                {
                    "id": "tm-1", "tool": "timing", "kind": "timing", "track": "Drums",
                    "where": "2.1.00 (2.00 s)", "applies": "set",
                    "edit": {
                        "op": "timing", "src": 2.0, "move": -0.025,
                        "prev": 1.5, "next": 2.5,
                        "item": {"guid": "{AAAAAAAA-1111-1111-1111-111111111111}", "track": "Drums", "start": 0.0},
                    },
                },
                # 5. Device change with model: ReaComp
                {
                    "id": "dv-1", "tool": "devices", "kind": "compression", "track": "Lead",
                    "where": "", "applies": "set",
                    "edit": {
                        "op": "reacomp", "track": "Lead", "index": 1, "fx": 0,
                        "cur": reacomp_vals(thresh_db=-6.0, ratio=2.0, attack_ms=20.0, release_ms=150.0, detector_ch=0),
                        "settings": {"threshold_db": -12.0, "ratio": 3.0, "attack": 5.0, "release": 80.0},
                    },
                },
                # 6. Sidechain change with model: ReaComp
                {
                    "id": "sc-1", "tool": "sidechain", "kind": "sidechain", "track": "Bass",
                    "where": "", "applies": "set",
                    "edit": {
                        "op": "sidechain", "track": "Bass", "index": 2, "fx": 0,
                        "vals": reacomp_vals(thresh_db=-22.0, ratio=6.0, attack_ms=2.0, release_ms=90.0, detector_ch=2),
                    },
                },
                # 7. Masking cut (ReaEQ band model)
                {
                    "id": "mk-1", "tool": "masking", "kind": "masking", "track": "Bass",
                    "where": "", "applies": "set",
                    "eq": {"freq": 440.0, "gain_db": -3.0, "q": 1.4, "keep": "Lead"},
                    "edit": {"op": "masking"},
                },
                # 8. Repaired recording (run)
                {
                    "id": "rec-1", "tool": "dehiss", "kind": "hiss", "track": "Lead",
                    "where": "", "applies": "audio",
                    "run": ["dehiss", str(proj_dir / "Lead.wav"), "--out", "{out}"],
                },
                # 9. Clip fix: edges, in the scan's shape (targets are [item locator, edge], 'where' is a bar)
                {
                    "id": "ed-1", "tool": "edges", "kind": "fades", "track": "Lead",
                    "where": "bar 1", "applies": "set",
                    "edit": {"op": "edges", "targets": [[{"guid": "{BBBBBBBB-1111-1111-1111-111111111111}",
                                                          "track": "Lead", "start": 0.0}, "out"]]},
                },
                # 10. Unsupported finding (organisation: rename)
                {
                    "id": "nm-1", "tool": "names", "kind": "rename", "track": "Track 1",
                    "where": "", "applies": "set", "old": "Drums", "new": "Kick",
                    "edit": {"op": "rename", "index": 0},
                },
            ]
            (sd / "findings.json").write_text(json.dumps({
                "set": str(rpp_path),
                "findings": findings,
            }), encoding="utf-8")

            def fake_hx(*args, timeout=0):
                # Stands in for `dehiss` so the test stays fast and deterministic
                args = [str(x) for x in args]
                out_dir = Path(args[args.index("--out") + 1])
                y, sr = sf.read(args[1], dtype="float32")
                sf.write(str(out_dir / "Lead (repaired).wav"), (y * 0.9).astype(np.float32), sr)
                return 0, ""

            with mock.patch.object(ab, "hx", side_effect=fake_hx), \
                 mock.patch.object(sys, "argv", ["hypnomix ab", str(sd), "--pre", "1.0", "--post", "1.0"]):
                ab.main()

            od = sd / "ab"
            manifest = json.loads((od / "ab.json").read_text(encoding="utf-8"))

            # Supported findings all have pairs, level-matched within 0.1 dB
            for fid in ("cl-1", "cl-2", "cl-3", "ed-1", "tm-1", "dv-1", "sc-1", "mk-1", "rec-1"):
                self.assertIn(fid, manifest, f"missing {fid} in ab.json")
                row = manifest[fid]
                self.assertIn("a", row, f"{fid} did not build a pair: {row}")
                self.assertIn("b", row, f"{fid} did not build a pair: {row}")
                fa, fb = od / row["a"], od / row["b"]
                self.assertTrue(fa.exists(), f"missing {fa}")
                self.assertTrue(fb.exists(), f"missing {fb}")
                ya, _ = sf.read(str(fa), dtype="float32")
                yb, _ = sf.read(str(fb), dtype="float32")
                self.assertLessEqual(abs(rms_db(ya) - rms_db(yb)), 0.1,
                                     f"{fid} not level-matched within 0.1 dB")

            # Modelled device/masking pairs are labelled as models
            for fid in ("dv-1", "sc-1", "mk-1"):
                self.assertTrue(manifest[fid].get("model"), f"{fid} should be marked model=True")
                self.assertIn("REAPER", manifest[fid].get("note", ""))

            # Unsupported finding is listed with a reason and no pair
            self.assertIn("nm-1", manifest)
            self.assertNotIn("a", manifest["nm-1"])
            self.assertIn("no offline preview", manifest["nm-1"].get("note", ""))

            # Temporary directories inside scan_dir/ab are cleaned up
            leftovers = list(od.glob("hypnomix-ab-tmp-*"))
            self.assertEqual(leftovers, [], f"leftover temp dirs: {leftovers}")

            # Nothing in the project changed
            self.assertEqual(rpp_path.read_bytes(), orig_bytes)
            self.assertEqual(rpp_path.stat().st_mtime, orig_mtime)


class ReaperTimeTests(unittest.TestCase):
    def test_spot_is_the_nudge_or_fade_not_the_item_start(self):
        proj = mock.Mock(beats_per_bar=4, tempo=120.0)
        item = {"guid": "{X}", "track": "Drums", "start": 0.0}
        # a timing nudge's 'where' is a bar position (bar 5 at 120 bpm = 8 s), its item starts at 0 s
        nudge = {"where": "5.1.00", "edit": {"op": "timing", "src": 8.0, "move": -0.02, "item": item}}
        self.assertAlmostEqual(ab.reaper_time_s(nudge, proj), 8.0)
        # a fade-out sits at the item's end, given in seconds in 'where'
        fade = {"where": "3.1.00 (4.00 s)", "edit": {"op": "fade", "which": "out", "item": item}}
        self.assertAlmostEqual(ab.reaper_time_s(fade, proj), 4.0)
        # a nudge's bar.beat counts four quarter notes a bar even in 3/4 (bar 3, beat 2 at 120 bpm = 4.5 s)
        waltz = mock.Mock(beats_per_bar=3, tempo=120.0)
        self.assertAlmostEqual(ab.reaper_time_s({"where": "3.2.00", "edit": {"op": "timing", "item": item}}, waltz), 4.5)
        # an edge fix ('where' is only a bar): the item edge it names, from its locator
        edge = {"where": "bar 1", "edit": {"op": "edges", "targets": [[item, "in"]]}}
        self.assertAlmostEqual(ab.reaper_time_s(edge, proj), 0.0)
        # with no spot at all, the item's start
        self.assertAlmostEqual(ab.reaper_time_s({"where": "", "edit": {"op": "fade", "item": item}}, proj), 0.0)


if __name__ == "__main__":
    unittest.main()
