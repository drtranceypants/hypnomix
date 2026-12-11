"""cliptime: clips (and stretches of clips) out of time with the band, on synthetic sets with KNOWN displacements."""
import gzip
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.session import automation as aa
from hypnomix.session import cliptime as CT
from hypnomix.session import smooth as sm

BPM, SR, BARS, CLIP_BARS = 100.0, 22050, 36, 12
SPB = 60.0 / BPM
ROOT_TAG = bytes.fromhex("41626c65746f6e").decode()


def burst(kind, n, rng):
    t = np.arange(n) / SR
    env = np.exp(-t * {"kick": 18, "snare": 25, "hat": 60, "bass": 12, "gtr": 9, "keys": 7, "voice": 6}[kind])
    env = env * np.minimum(1, t / 0.002)
    if kind == "kick":
        return np.sin(2 * np.pi * (45 + 60 * np.exp(-t * 30)) * t) * env
    if kind in ("snare", "hat"):
        return rng.standard_normal(n) * env * (0.5 if kind == "snare" else 0.25)
    f = {"bass": 55.0, "gtr": 196.0, "keys": 262.0, "voice": 220.0}[kind]
    harm = sum(np.sin(2 * np.pi * f * k * t) / k for k in (1, 2, 3, 4))
    return harm * env * 0.3


def pattern(seed, bars, density, rests=()):
    """16th-note slots (bar, slot) with a hit: a fixed random pattern of the given density, with silent bars `rests`."""
    r = np.random.default_rng(seed)
    out = []
    for b in range(bars):
        if b % CLIP_BARS in rests:
            continue
        for s in range(16):
            if s % 4 == 0 and r.random() < 0.9 or r.random() < density:
                out.append((b, s))
    return out


def render(kind, slots, offs_ms, seed):
    """One track's audio: a burst at each slot, plus the offset (ms) given by `offs_ms(bar, slot)`."""
    rng = np.random.default_rng(seed)
    jit = np.random.default_rng(seed + 1000)
    n = int(BARS * 4 * SPB * SR) + SR
    y = np.zeros(n)
    for b, s in slots:
        t = (b * 4 + s / 4.0) * SPB + offs_ms(b, s) / 1000.0 + jit.normal(0, 0.0015)
        i = max(0, int(round(t * SR)))
        seg = burst(kind, int(0.4 * SR), rng)
        y[i:i + len(seg)] += seg[:len(y) - i]
    return (y / max(1e-9, np.abs(y).max()) * 0.5).astype(np.float32)


CLIP_XML = """<AudioClip Id="{i}" Time="{cs}"><Name Value="{name}"/><CurrentStart Value="{cs}"/><CurrentEnd Value="{ce}"/>
<Loop><LoopStart Value="{cs}"/><LoopEnd Value="{ce}"/><LoopOn Value="false"/><StartRelative Value="0"/>
<OutMarker Value="{ce}"/><HiddenLoopStart Value="{cs}"/><HiddenLoopEnd Value="{ce}"/></Loop>
<IsWarped Value="true"/><WarpMarkers><WarpMarker Id="0" SecTime="0" BeatTime="0"/>
<WarpMarker Id="1" SecTime="{secs}" BeatTime="{beats}"/></WarpMarkers><SampleVolume Value="1"/><Disabled Value="false"/>
<Fades><FadeInLength Value="0"/><FadeOutLength Value="0"/><IsDefaultFadeIn Value="true"/><IsDefaultFadeOut Value="true"/></Fades>
<SampleRef><FileRef><Path Value=""/><RelativePath Value="{wav}"/></FileRef></SampleRef></AudioClip>"""


def write_set(folder, tracks):
    """tracks: {name: wav array}. Each is three contiguous clips of CLIP_BARS bars over one file."""
    folder = Path(folder)
    xml_tracks = ""
    beats_all = BARS * 4
    for k, (name, y) in enumerate(tracks.items(), 1):
        wav = f"{k}.wav"
        sf.write(str(folder / wav), y, SR, subtype="FLOAT")
        clips = "".join(CLIP_XML.format(i=c, name=f"{name} {c}", cs=c * CLIP_BARS * 4.0, ce=(c + 1) * CLIP_BARS * 4.0,
                                        secs=beats_all * SPB, beats=beats_all, wav=wav) for c in range(BARS // CLIP_BARS))
        xml_tracks += f"""<AudioTrack Id="{k}"><Name><EffectiveName Value="{name}"/></Name>
<DeviceChain><Mixer><Volume><Manual Value="1"/></Volume><Pan><Manual Value="0"/></Pan>
<Speaker><Manual Value="true"/></Speaker><Sends/></Mixer>
<MainSequencer><Sample><ArrangerAutomation><Events>{clips}</Events></ArrangerAutomation></Sample></MainSequencer>
</DeviceChain></AudioTrack>"""
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<{ROOT_TAG} MajorVersion="5" MinorVersion="12.0_12049" Creator="test"><LiveSet><Tracks>{xml_tracks}</Tracks>
<MainTrack><Name><EffectiveName Value="Main"/></Name><DeviceChain><Mixer><Volume><Manual Value="1"/></Volume>
<Tempo><Manual Value="{BPM}"/></Tempo></Mixer></DeviceChain></MainTrack></LiveSet></{ROOT_TAG}>"""
    path = folder / "song.als"
    with gzip.open(path, "wb") as f:
        f.write(xml.encode())
    return path


def clip_of(bar):
    return bar // CLIP_BARS


def build(folder, displaced=True, drift=True):
    """A band whose players have their own steady feel: bass +20 ms, guitar +14 ms, vocals +8/+4/+12 ms. With
    `displaced`: guitar's 2nd clip is 30 ms later than its player's feel, vocal C's 2nd clip 35 ms earlier. With `drift`:
    the keys' 3rd clip slides 28 ms later across its 12 bars."""
    sync = pattern(1, BARS, 0.35)
    tr = {}
    tr["Kick"] = render("kick", [(b, s) for b, s in sync if s % 4 == 0 or s == 10], lambda b, s: 0.0, 11)
    tr["Snare"] = render("snare", [(b, s) for b, s in pattern(2, BARS, 0.0) if s in (4, 12)] +
                         [(b, 15) for b in range(1, BARS, 2)], lambda b, s: 2.0, 12)
    tr["Hats"] = render("hat", [(b, s) for b in range(BARS) for s in range(0, 16, 2) if (b * 7 + s) % 5], lambda b, s: -3.0, 13)
    tr["Bass"] = render("bass", pattern(3, BARS, 0.3), lambda b, s: 20.0, 14)
    tr["Guitar"] = render("gtr", pattern(4, BARS, 0.3), lambda b, s: 14.0 + (30.0 if displaced and clip_of(b) == 1 else 0.0), 15)
    rests = (3, 7)

    def keys_off(b, s):
        if not drift or clip_of(b) != 2:
            return 0.0
        return 28.0 * ((b % CLIP_BARS) + s / 16.0) / CLIP_BARS
    tr["Keys"] = render("keys", pattern(5, BARS, 0.25, rests), keys_off, 16)
    vox = pattern(6, BARS, 0.3, (11,))
    for k, (name, lag) in enumerate((("Voice A", 8.0), ("Voice B", 4.0), ("Voice C", 12.0))):
        tr[name] = render("voice", vox, lambda b, s, lag=lag, k=k: lag + (-35.0 if displaced and k == 2 and clip_of(b) == 1 else 0.0), 20 + k)
    return write_set(folder, tr)


def run(path, vocals=("Voice A", "Voice B", "Voice C")):
    root = aa.load(path).getroot()
    tempo, fs, notes = CT.analyse(root, Path(path).parent, [], list(vocals))
    return root, tempo, fs, notes


class Synthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ["HYPNOMIX_HOME"] = str(Path(cls.tmp.name) / "hm")
        d = Path(cls.tmp.name)
        cls.path = build(d)
        cls.root, cls.tempo, cls.fs, cls.notes = run(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def find(self, track, clip=None, kind=None):
        out = [f for f in self.fs if f["track"] == track and (kind is None or f["kind"] == kind)
               and (clip is None or abs(f["start_beat"] - clip * CLIP_BARS * 4) < 1.0)]
        return out

    def test_displaced_guitar_clip_found_within_2_ms(self):
        f = self.find("Guitar", 1, "clip-offset")
        self.assertEqual(len(f), 1, [x["problem"] for x in self.fs])
        self.assertAlmostEqual(f[0]["dev_ms"], 30.0, delta=2.0)
        self.assertAlmostEqual(f[0]["usual_ms"], self.guitar_usual(), delta=2.0)

    def guitar_usual(self):
        return self.notes["usual"]["Guitar|band"]["usual_ms"]

    def test_displaced_vocal_part_found_against_the_stack(self):
        f = self.find("Voice C", 1, "clip-offset")
        self.assertEqual(len(f), 1, [x["problem"] for x in self.fs])
        self.assertAlmostEqual(f[0]["dev_ms"], -35.0, delta=2.0)
        self.assertEqual(f[0]["ref"], "stack")
        self.assertIn("vocal stack", f[0]["problem"])

    def test_drifting_clip_found_with_its_slope(self):
        f = self.find("Keys", 2, "clip-drift")
        self.assertEqual(len(f), 1, [x["problem"] for x in self.fs])
        self.assertAlmostEqual(f[0]["slide_ms"], 28.0, delta=3.0)

    def test_steady_lay_back_is_never_flagged(self):
        for name in ("Bass", "Hats", "Kick", "Snare", "Voice A", "Voice B"):
            self.assertEqual(self.find(name), [], f"{name} is a steady player: {[x['problem'] for x in self.find(name)]}")
        # the guitar and voice C are flagged only on their own displaced clip, not on the other two
        self.assertEqual({round(f["start_beat"]) for f in self.find("Guitar")}, {CLIP_BARS * 4})
        self.assertEqual({round(f["start_beat"]) for f in self.find("Voice C")}, {CLIP_BARS * 4})

    def test_few_findings_and_each_has_a_reason(self):
        self.assertLessEqual(len(self.fs), 4, [x["problem"] for x in self.fs])
        for f in self.fs:
            self.assertTrue(f["problem"] and f["fix"] and f["id"].startswith("timing-clip-"))

    def test_clean_session_has_no_findings(self):
        with tempfile.TemporaryDirectory() as td:
            p = build(td, displaced=False, drift=False)
            _, _, fs, _ = run(p)
            self.assertEqual(fs, [], [x["problem"] for x in fs])

    def test_apply_moves_partway_and_cuts_the_drifting_clip(self):
        with tempfile.TemporaryDirectory() as td:
            src = build(td)
            tree = aa.load(src)
            root = tree.getroot()
            tempo, fs, _ = CT.analyse(root, Path(td), [], ["Voice A", "Voice B", "Voice C"])
            g = [f for f in fs if f["track"] == "Guitar"][0]
            done, skipped = CT.apply(fs, tempo)
            self.assertEqual(len(done), len(fs), skipped)
            out = Path(td) / "song (clips).als"
            aa.save(tree, src, out)
            self.assertTrue(src.exists())                                    # the original is untouched
            r2 = aa.load(out).getroot()
            gtr = [t for t in r2.find(".//Tracks") if t.find("./Name/EffectiveName").get("Value") == "Guitar"][0]
            clips = sorted((sm.clip_info(c, Path(td), tempo) for c in gtr.iter("AudioClip")), key=lambda c: c["start"])
            self.assertEqual(len(clips), 3)
            c = clips[1]
            # the sound at the old start now plays 60% of 30 ms earlier (the neighbour's end limits the clip's edge)
            played_at = c["start"] + (CLIP_BARS * 4.0 - c["ls"])              # arrangement beat of content beat 48
            self.assertAlmostEqual((played_at - CLIP_BARS * 4.0) * SPB * 1000, -18.0, delta=0.6)
            # the keys' drifting clip is cut into pieces that play the same file straight through
            keys = [t for t in r2.find(".//Tracks") if t.find("./Name/EffectiveName").get("Value") == "Keys"][0]
            kc = sorted((sm.clip_info(c, Path(td), tempo) for c in keys.iter("AudioClip")), key=lambda c: c["start"])
            self.assertGreaterEqual(len(kc), 4)
            self.assertEqual(len({c["el"].get("Id") for c in kc}), len(kc))
            pieces = [c for c in kc if c["start"] >= 2 * CLIP_BARS * 4.0 - 1]
            self.assertGreaterEqual(len(pieces), 2)
            for a, b in zip(pieces[:-1], pieces[1:]):
                gap = b["ls"] - a["le"]                                      # the pieces' sound is the original, in order:
                self.assertTrue(-1e-9 <= gap <= CT.TRIM_MAX * 100 / 60 + 1e-6, gap)   # nothing repeated, at most a trim lost


class Command(unittest.TestCase):
    def test_timing_clips_finds_writes_json_and_applies_only_the_chosen_ids(self):
        import contextlib, io, json, os, sys
        from hypnomix.session import timing as T
        with tempfile.TemporaryDirectory() as td:
            os.environ["HYPNOMIX_HOME"] = str(Path(td) / "hm")
            src = build(td)
            js, out = Path(td) / "t.json", Path(td) / "song (clip fix).als"
            base = ["timing", str(src), "--clips", "--vocal", "Voice A", "--vocal", "Voice B", "--vocal", "Voice C",
                    "--list", "0", "--json", str(js)]
            buf = io.StringIO()
            old = sys.argv
            try:
                sys.argv = base
                with contextlib.redirect_stdout(buf):
                    T.main()
                d = json.loads(js.read_text(encoding="utf-8"))
                clip = [f for f in d["findings"] if f["kind"].startswith("clip-")]
                self.assertTrue(d["clips"] and {f["track"] for f in clip} >= {"Guitar", "Voice C", "Keys"})
                self.assertIn("clip placement", buf.getvalue())
                g = next(f for f in clip if f["track"] == "Guitar")
                sys.argv = base + ["--apply", str(out), "--ids", g["id"], "--strength", "0.5"]
                with contextlib.redirect_stdout(io.StringIO()):
                    T.main()
            finally:
                sys.argv = old
            tempo = 100.0
            before = aa.load(src).getroot()
            after = aa.load(out).getroot()

            def starts(root, name):
                t = next(t for t in root.find(".//Tracks") if t.find("./Name/EffectiveName").get("Value") == name)
                return sorted(sm.clip_info(c, Path(td), tempo)["start"] for c in t.iter("AudioClip"))
            gb, ga = starts(before, "Guitar"), starts(after, "Guitar")
            moved = [(a - b) * SPB * 1000 for a, b in zip(ga, gb)]
            self.assertAlmostEqual(moved[1], 0.0, delta=0.6)        # the clip's edge is trimmed against its neighbour (it plays earlier)
            self.assertEqual(starts(before, "Voice C"), starts(after, "Voice C"))     # other ids untouched
            self.assertEqual(starts(before, "Keys"), starts(after, "Keys"))


class Preview(unittest.TestCase):
    def test_ab_pair_for_a_clip_move_and_scan_options_reach_the_commands(self):
        import contextlib, io, json, os, sys
        from hypnomix.session import timing as T
        from hypnomix.workflow import ab as AB
        with tempfile.TemporaryDirectory() as td:
            os.environ["HYPNOMIX_HOME"] = str(Path(td) / "hm")
            src = build(td)
            sd = Path(td) / "scan"
            (sd / "raw").mkdir(parents=True)
            old = sys.argv
            try:
                sys.argv = ["timing", str(src), "--clips", "--vocal", "Voice A", "--vocal", "Voice B", "--vocal", "Voice C",
                            "--list", "0", "--json", str(sd / "raw" / "timing.json")]
                with contextlib.redirect_stdout(io.StringIO()):
                    T.main()
            finally:
                sys.argv = old
            d = json.loads((sd / "raw" / "timing.json").read_text(encoding="utf-8"))
            g = next(f for f in d["findings"] if f["track"] == "Guitar" and f["kind"] == "clip-offset")
            self.assertTrue(g["ref_tracks"])
            args = AB.timing_args(sd, src, Path(td) / "x.als", [g["id"]], False, 100)      # the options the scan used
            self.assertIn("--clips", args)
            self.assertEqual([args[i + 1] for i, x in enumerate(args) if x == "--vocal"], ["Voice A", "Voice B", "Voice C"])
            manifest = {}
            AB.preview_clips([g], src, {}, sd, 2.0, 4.0, manifest, 22050)
            row = manifest[g["id"]]
            self.assertIn("a", row, row)
            self.assertTrue((sd / "ab" / row["a"]).exists() and (sd / "ab" / row["b"]).exists())
            self.assertIn("the hits inside it are the same", row["note"])


class ScanOptions(unittest.TestCase):
    def _run(self, **opts):
        import json
        from hypnomix.workflow import scan as S
        seen = []
        with tempfile.TemporaryDirectory() as td:
            od = Path(td)
            (od / "raw").mkdir()
            role = {"Gtr": dict(kind="Audio", label="Guitar"), "Lead": dict(kind="Audio", label="Vocal lead"),
                    "Harm": dict(kind="Audio", label="Vocal harmony")}
            rows = [dict(id="timing-clip-1", tool="timing", kind="clip-offset", severity="medium", track="Lead", where="5.1.00",
                         problem="p", fix="f", applies="set")]

            def fake_hx(*args, **kw):
                seen.append([str(x) for x in args])
                (od / "raw" / "timing.json").write_text(json.dumps(dict(findings=rows, looseness_ms=9, tracks=["Gtr"], grid=[],
                                                                       clips=True, vocals=["Lead", "Harm"])), encoding="utf-8")
                return 0, ""
            real = S.hx
            S.hx = fake_hx
            try:
                a = type("A", (), dict(timing_track=["Gtr"], **opts))()
                found, notes = S.g_timing(Path("S.als"), od, a, role)
            finally:
                S.hx = real
        return seen[0], found, notes

    def test_the_scan_asks_for_clip_placement_with_the_vocal_parts(self):
        args, found, notes = self._run()
        self.assertIn("--clips", args)
        self.assertEqual([args[i + 1] for i, x in enumerate(args) if x == "--vocal"], ["Lead", "Harm"])
        self.assertTrue(any("clip placement" in n for n in notes))
        self.assertEqual([f["id"] for f in found], ["timing-clip-1"])

    def test_fix_and_recheck_repeat_the_scans_clip_options(self):
        import json
        from hypnomix.workflow import fix as F
        with tempfile.TemporaryDirectory() as td:
            sd = Path(td)
            (sd / "raw").mkdir()
            (sd / "raw" / "timing.json").write_text(json.dumps(dict(clips=True, vocals=["Lead", "Harm"], tracks=["Gtr"])),
                                                    encoding="utf-8")
            args = [str(x) for x in F.apply_args("timing", "a.als", "b.als", ["timing-clip-1"], [], sd, {}, {}, "a.als",
                                                  ["Gtr"], [], [])]
            self.assertIn("--clips", args)
            self.assertEqual([args[i + 1] for i, x in enumerate(args) if x == "--vocal"], ["Lead", "Harm"])

    def test_no_clip_timing_is_the_way_back(self):
        args, _, _ = self._run(no_clip_timing=True)
        self.assertNotIn("--clips", args)


class Core(unittest.TestCase):
    def test_best_offset_is_exact_to_a_millisecond(self):
        rng = np.random.default_rng(0)
        n = 6000
        x = np.zeros(n, dtype=np.float32)
        x[rng.integers(100, n - 100, 160)] = rng.random(160) + 0.5
        x = CT._norm(x)
        for shift in (-9, -3, 0, 4, 12):                                      # frames
            ref = np.roll(x, shift)
            r = CT.best_offset(x, ref, 500, 3500, 36)
            self.assertIsNotNone(r)
            self.assertAlmostEqual(r[0] / CT.FRAME, -shift, delta=0.35)


if __name__ == "__main__":
    unittest.main()
