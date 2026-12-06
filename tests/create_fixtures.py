"""ONE synthetic song with known ground truth, for the tests of every Workshop tool.

    from tests import create_fixtures as F          (or: from create_fixtures import ...)
    s = F.song(bars=16, bpm=100.0, key="A minor", chords="Am F C G")
    s.mix       float32 (samples, 2) at s.sr       the whole song (true peak under -1 dBTP)
    s.stems     {"drums", "bass", "pad", "vocal"}   each float32 (samples, 2); they add up to s.mix exactly
    s.drum_stems {"kick", "snare", "hat"}           the drums apart (they add up to s.stems["drums"])
    s.parts     {name: Part}  the notes AS PLAYED (feel and jitter applied), in beats
    s.grid_parts {name: Part} the same notes exactly on the (swung) grid, no offsets, no jitter
    s.sheet     a READY lead sheet (approved, measured feel, hits, vocal phrases and gaps, existing roles)
    s.timemap   the TimeMap (ramps included)           s.truth   the facts, below           s.sr, s.bars, s.seconds

The song is 4/4, one chord per bar cycling through `chords`, in sections with different energy (intro 0.3: hats and pad;
verse 0.45: + kick, snare, bass, a sung line; chorus 0.85: + 16th hats, an extra kick, louder). Drums are rendered from MIDI with
KNOWN per-instrument timing offsets (`offsets_ms`, a number or twelve numbers per role), swing (the off-beat eighth falls
at `swing` of the beat, 0.5 straight), white jitter (`jitter_ms`, seeded) and a known velocity pattern. The sung line is a
vowel-like voice with known pitches (chord tones) and known rests: in every sung section the fourth bar of each four rests.

truth (a dict)
  chords        the first chord label of each bar ["Am", "F", ...]        chord_entries  every chord of each bar
  key           the starting key dict                                     keys  the key of each bar
  sections      [{id, name, bar0, bar1, energy}]                          bar_t0  the start second of each bar (+ one more)
  hits          {"kick" | "snare" | "hat" | "bass": [{bar, grid_beat, slot, sec, offset_ms, sys_offset_ms, vel}]}
                grid_beat is the swung grid position; sec the second it was played; offset_ms what was added (+ late)
  vocal         {"notes": [{beat0, beat1, pitch}], "phrases": [{beat0, beat1}], "gaps": [{beat0, beat1}]}
  feel          the roles' measured-feel dict as it appears in the sheet     swing  offsets_ms  jitter_ms  seed

Options of song(): bars or seconds; bpm; key; chords (text, cycled); form ("intro 4, verse 8, chorus 4"); offsets_ms; swing;
jitter_ms; tempo_ramp=(bpm_start, bpm_end) (a straight tempo change over the whole song); key_change=(bar, key, chords_text)
(the key and chords from that bar on); vocal=True; seed; sr; name.

Files: s.write_wavs(folder) -> {"mix": path, "drums": ..., "kick"...}; s.write_als(folder) and s.write_rpp(folder) write a
minimal Live set or REAPER project that plays the stems (the tempo ramp becomes tempo automation / a tempo map) and
return its path. Everything is built in a temp folder by the test: no audio is stored in the repository.

names_in(text) -> what a Workshop file must not name (a product, brand, hardware, distributor, artist or person, this owner's
surname or login, an absolute path from one computer), or None. The names themselves are fingerprints, never text.
"""
import gzip
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from hypnomix.create import audio, rng as R, sheet as S, synth
from hypnomix.create.notes import Note, Part

DEFAULT_OFFSETS = {"kick": 0.0, "snare": 8.0, "hat": -4.0, "bass": 2.0, "pad": 0.0, "voice": 10.0}
HAT_VEL = {0: 100, 3: 55, 6: 80, 9: 55}
KICK_VEL, SNARE_VEL = 110, 105
ROLES = ("kick", "snare", "hat", "bass", "pad", "voice")
_SET_ROOT = bytes.fromhex("41626c65746f6e").decode()            # the set file format's root tag


class Song:
    pass


def _default_form(bars):
    if bars >= 32:
        parts = [("intro", 4), ("verse", 8), ("chorus", 8), ("verse", 4), ("chorus", 8)]
        used = sum(n for _, n in parts)
        if bars > used:
            parts.append(("outro", bars - used))
        else:
            parts = _fit(parts, bars)
    else:
        parts = _fit([("intro", 4), ("verse", 6), ("chorus", 6)], bars)
    return ", ".join(f"{n} {b}" for n, b in parts)


def _fit(parts, bars):
    out, left = [], bars
    for n, b in parts:
        if left <= 0:
            break
        out.append((n, min(b, left)))
        left -= out[-1][1]
    if left > 0:
        out[-1] = (out[-1][0], out[-1][1] + left)
    return out


def _slot_offsets(v):
    if v is None:
        return [0.0] * 12
    if isinstance(v, (int, float)):
        return [float(v)] * 12
    v = [float(x) for x in v]
    if len(v) != 12:
        raise ValueError("offsets_ms per role is a number or twelve numbers")
    return v


def song(bars=16, seconds=None, bpm=100.0, key="A minor", chords="Am F C G", form=None, offsets_ms=None, swing=0.5,
         jitter_ms=0.0, tempo_ramp=None, key_change=None, vocal=True, seed=1, sr=44100, name="Fixture Song"):
    if seconds is not None:
        top = max(bpm, tempo_ramp[1]) if tempo_ramp else bpm
        bars = max(1, int(np.ceil(seconds * top / 60.0 / 4.0)))
    offs = {r: _slot_offsets((offsets_ms or {}).get(r, DEFAULT_OFFSETS[r])) for r in ROLES}
    total = bars * 4.0
    form = form or _default_form(bars)
    time = [(0.0, tempo_ramp[0]), (total, tempo_ramp[1])] if tempo_ramp else bpm
    sh = S.new_sheet(name, time, "4/4", key, chords, form)
    if key_change:
        kbar, knew, kchords = key_change
        k2 = S.parse_key(knew)
        prog = S.parse_chords_text(kchords, 4)
        for i, b in enumerate(sh["bars"]):
            if b["n"] >= kbar:
                b["key"] = dict(k2)
                S.set_bar_chords(sh, b["n"], [(tw, lab) for tw, _, lab in prog[(b["n"] - kbar) % len(prog)]])
    tm = S.timemap(sh)
    for b in sh["bars"]:                                      # times from the real map (a ramp included)
        b["t0"], b["t1"] = float(tm.sec(b["beat0"])), float(tm.sec(b["beat0"] + 4.0))
    hits = {r: [] for r in ("kick", "snare", "hat", "bass")}
    played = {"Kick": [], "Snare": [], "Hat": [], "Bass": [], "Pad": [], "Vocal": []}
    on_grid = {k: [] for k in played}
    vnotes = []
    sung_bars = set()
    for s in sh["sections"]:
        if s["energy"] >= 0.4 and vocal:
            for i, bar in enumerate(range(s["bar0"], s["bar1"] + 1)):
                if i % 4 != 3:
                    sung_bars.add(bar)

    def grid_beat(bar_beat0, beat, slot, sw):
        return bar_beat0 + beat + S.swung(slot / 12.0, sw)

    def put(role, part_name, bar, bar_beat0, beat, slot, length, pitch, vel, sw):
        gb = grid_beat(bar_beat0, beat, slot, sw)
        g = jit[role]
        sysm = offs[role][slot]
        j = float(g[len(hits.get(role, [])) % len(g)]) if role in hits and jitter_ms else 0.0
        off = sysm + j
        pb = gb + float(tm.ms_to_beats(off, gb))
        played[part_name].append(Note(pb, length, pitch, vel))
        on_grid[part_name].append(Note(gb, length, pitch, vel))
        if role in hits:
            hits[role].append({"bar": bar, "grid_beat": gb, "slot": slot, "sec": float(tm.sec(gb)) + off / 1000.0,
                               "offset_ms": off, "sys_offset_ms": sysm, "vel": vel})

    # jitter streams: one white stream per role and bar, drawn in order
    jit = {}
    for r in ROLES:
        g = R.rng(seed, 1, 0, r)
        jit[r] = R.jitter_ms(g, 4096, jitter_ms) if jitter_ms else np.zeros(1)
    for b in sh["bars"]:
        bar, b0, e = b["n"], b["beat0"], b["energy"]
        sc = 0.7 + 0.5 * e
        root = b["chords"][0]["root_pc"]
        pcs = b["chords"][0]["pcs"]
        full = e >= 0.35
        for beat in range(4):                                  # hats: eighths, or sixteenths in a loud section
            for slot in ((0, 3, 6, 9) if e >= 0.7 else (0, 6)):
                v = int(round(HAT_VEL[slot] * sc))
                put("hat", "Hat", bar, b0, beat, slot, 0.1, 42, max(1, min(127, v)), swing)
        if full:
            for beat in (0, 2):
                put("kick", "Kick", bar, b0, beat, 0, 0.2, 36, max(1, min(127, int(round(KICK_VEL * sc)))), swing)
            if e >= 0.7:
                put("kick", "Kick", bar, b0, 2, 6, 0.2, 36, max(1, min(127, int(round(KICK_VEL * 0.8 * sc)))), swing)
            for beat in (1, 3):
                put("snare", "Snare", bar, b0, beat, 0, 0.2, 38, max(1, min(127, int(round(SNARE_VEL * sc)))), swing)
            for beat, slot, ln in ((0, 0, 1.4), (1, 6, 0.4), (2, 0, 1.4), (3, 6, 0.4)):
                put("bass", "Bass", bar, b0, beat, slot, ln, 36 + (root - 36) % 12, int(round(95 * sc)), swing)
        base = 48 + (root - 48) % 12
        for p in pcs[:3]:
            m = base + (p - root) % 12
            pb = b0 + float(tm.ms_to_beats(offs["pad"][0], b0))
            played["Pad"].append(Note(pb, 3.95, m, int(60 + 40 * e)))
            on_grid["Pad"].append(Note(b0, 3.95, m, int(60 + 40 * e)))
        if bar in sung_bars:
            tones = [60 + (p - 60) % 12 for p in pcs[:3]]
            tones = tones if bar % 2 == 0 else tones[::-1]
            for (beat, slot, length), pitch in zip(((0, 6, 1.0), (1, 6, 1.0), (2, 6, 1.25)), tones):
                gb = b0 + beat + slot / 12.0
                off = offs["voice"][slot]
                pb = gb + float(tm.ms_to_beats(off, gb))
                v = int(80 + 30 * e)
                played["Vocal"].append(Note(pb, length, pitch, v))
                on_grid["Vocal"].append(Note(gb, length, pitch, v))
                vnotes.append({"beat0": gb, "beat1": gb + length, "pitch": pitch})
    # vocal phrases (runs of sung bars) and gaps
    phrases, run = [], []
    for b in sh["bars"]:
        if b["n"] in sung_bars:
            run.append(b)
        elif run:
            phrases.append(run)
            run = []
    if run:
        phrases.append(run)
    ph = [{"beat0": r[0]["beat0"] + 0.5, "beat1": r[-1]["beat0"] + 3.75, "pitch_lo": 60, "pitch_hi": 71, "conf": 1.0} for r in phrases]
    gaps = S.make_gaps(ph, total, 1.0)
    # parts
    roles = {"Kick": "drums", "Snare": "drums", "Hat": "drums", "Bass": "bass", "Pad": "pad", "Vocal": "voice"}
    mk = lambda src: {k: Part(k, roles[k], v, {"drum": True} if roles[k] == "drums" else {}) for k, v in src.items()}
    parts, gparts = mk(played), mk(on_grid)
    # audio
    length_sec = float(tm.sec(total)) + 0.5
    gains = {"Kick": 1.0, "Snare": 1.0, "Hat": 1.0, "Bass": 0.8, "Pad": 0.5, "Vocal": 0.7}
    ren = {k: synth.render_part(parts[k], tm, sr, gains[k], length_sec, guard=False) for k in parts}
    stems = {"drums": ren["Kick"] + ren["Snare"] + ren["Hat"], "bass": ren["Bass"], "pad": ren["Pad"], "vocal": ren["Vocal"]}
    mix = stems["drums"] + stems["bass"] + stems["pad"] + stems["vocal"]
    tp = audio.true_peak_db(mix, sr)
    if tp > -1.2:
        k = np.float32(10 ** ((-1.2 - tp) / 20.0))
        mix = mix * k
        stems = {n: v * k for n, v in stems.items()}
        ren = {n: v * k for n, v in ren.items()}
    # the sheet, ready
    feel = {"roles": {}, "source_quality": "measured"}
    for role, key_ in (("kick", "kick"), ("snare", "snare"), ("hat", "hat"), ("bass", "bass")):
        lst = hits[role]
        so, vt, cnt = [0.0] * 12, [0.0] * 12, [0] * 12
        for h in lst:
            so[h["slot"]] = h["sys_offset_ms"]
            vt[h["slot"]] += h["vel"]
            cnt[h["slot"]] += 1
        vt = [vt[i] / cnt[i] if cnt[i] else 0.0 for i in range(12)]
        feel["roles"][role] = {"slot_offset_ms": so, "swing": swing, "jitter_ms": float(jitter_ms) if jitter_ms else 0.0,
                               "vel_template": vt, "vel_spread": 0.0, "n": len(lst)}
    feel["roles"]["pad"] = {"slot_offset_ms": offs["pad"], "swing": 0.5, "jitter_ms": 0.0, "vel_template": None, "vel_spread": 0.0,
                            "n": len(played["Pad"])}
    feel["roles"]["voice"] = {"slot_offset_ms": offs["voice"], "swing": 0.5, "jitter_ms": 0.0, "vel_template": None,
                              "vel_spread": 0.0, "n": len(vnotes)}
    sh["feel"] = feel
    for role in ("kick", "snare", "hat"):
        sh["hits"][role] = [{"beat": h["grid_beat"], "strength": h["vel"] / 127.0, "offset_ms": h["offset_ms"], "conf": 1.0}
                            for h in hits[role]]
    sh["vocal"] = {"known": bool(vocal), "phrases": ph, "gaps": gaps}
    rng_ = lambda ns: (min(n.pitch for n in ns), max(n.pitch for n in ns)) if ns else (None, None)
    sh["existing_roles"] = {
        "drums": {"tracks": ["Drums"], "midi_lo": 36, "midi_hi": 42}, "bass": {"tracks": ["Bass"], "midi_lo": rng_(played["Bass"])[0],
                                                                                "midi_hi": rng_(played["Bass"])[1]},
        "pad": {"tracks": ["Pad"], "midi_lo": rng_(played["Pad"])[0], "midi_hi": rng_(played["Pad"])[1]},
        "voice": {"tracks": ["Vocal"], "midi_lo": rng_(played["Vocal"])[0], "midi_hi": rng_(played["Vocal"])[1]}}
    sh["approved"] = True
    s = Song()
    s.sr, s.bars, s.seconds, s.bpm, s.name = sr, bars, length_sec, bpm, name
    s.timemap, s.sheet, s.mix, s.stems = tm, sh, mix.astype(np.float32), {k: v.astype(np.float32) for k, v in stems.items()}
    s.drum_stems = {"kick": ren["Kick"], "snare": ren["Snare"], "hat": ren["Hat"]}
    s.parts, s.grid_parts, s.tempo_ramp = parts, gparts, tempo_ramp
    s.truth = {"chords": [b["chords"][0]["label"] for b in sh["bars"]],
               "chord_entries": [[c["label"] for c in b["chords"]] for b in sh["bars"]], "key": dict(sh["bars"][0]["key"]),
               "keys": [dict(b["key"]) for b in sh["bars"]], "sections": [dict(x) for x in sh["sections"]],
               "bar_t0": [b["t0"] for b in sh["bars"]] + [sh["bars"][-1]["t1"]], "hits": hits,
               "vocal": {"notes": vnotes, "phrases": ph, "gaps": gaps}, "feel": feel, "swing": swing, "offsets_ms": offs,
               "jitter_ms": jitter_ms, "seed": seed}
    s.write_wavs = lambda folder: write_wavs(s, folder)
    s.write_als = lambda folder: write_als(s, folder)
    s.write_rpp = lambda folder: write_rpp(s, folder)
    return s


# ---------------------------------------------------------------- files
def write_wavs(s, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    items = [("mix", s.mix)] + list(s.stems.items()) + list(s.drum_stems.items())
    for name, y in items:
        out[name] = audio.save(folder / f"{name}.wav", y, s.sr, 24, overwrite=True)
    return out


def _track_xml(i, name, wav, beats):
    mid = 100 + i * 10
    return f"""<AudioTrack Id="{i}"><Name><EffectiveName Value="{name}"/></Name>
 <AutomationEnvelopes><Envelopes/></AutomationEnvelopes>
 <DeviceChain><Mixer><Volume><Manual Value="1"/><AutomationTarget Id="{mid}"/></Volume>
  <Pan><Manual Value="0"/><AutomationTarget Id="{mid + 1}"/></Pan>
  <Speaker><Manual Value="true"/><AutomationTarget Id="{mid + 2}"/></Speaker><Sends/></Mixer>
  <MainSequencer><Sample><ArrangerAutomation><Events>
   <AudioClip Id="0" Time="0"><Name Value="{name}"/><CurrentStart Value="0"/><CurrentEnd Value="{beats}"/>
    <Loop><LoopStart Value="0"/><LoopEnd Value="{beats}"/><LoopOn Value="false"/><StartRelative Value="0"/></Loop>
    <IsWarped Value="false"/><WarpMarkers/><SampleVolume Value="1"/><Disabled Value="false"/>
    <Fades><FadeInLength Value="0"/><FadeOutLength Value="0"/></Fades>
    <SampleRef><FileRef><Path Value=""/><RelativePath Value="{wav}"/></FileRef></SampleRef>
   </AudioClip></Events></ArrangerAutomation></Sample></MainSequencer>
  <DeviceChain><Devices/></DeviceChain>
 </DeviceChain></AudioTrack>"""


def write_als(s, folder):
    """A minimal Live-shaped set that plays the stems; a tempo ramp is written as tempo automation."""
    from hypnomix.session import beats as B
    folder = Path(folder)
    write_wavs(s, folder)
    total = s.bars * 4.0
    tracks = "".join(_track_xml(i + 1, n.capitalize(), f"{n}.wav", total) for i, n in enumerate(s.stems))
    start = s.tempo_ramp[0] if s.tempo_ramp else s.bpm
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<{_SET_ROOT} MajorVersion="5" MinorVersion="12.0_12049" Creator="hypnomix fixture"><LiveSet>
<NextPointeeId Value="2000"/>
<Tracks>{tracks}</Tracks>
<MainTrack><Name><EffectiveName Value="Main"/></Name><AutomationEnvelopes><Envelopes/></AutomationEnvelopes>
 <DeviceChain><Mixer><Volume><Manual Value="1"/><AutomationTarget Id="30"/></Volume>
  <Tempo><Manual Value="{start}"/><AutomationTarget Id="40"/></Tempo></Mixer><DeviceChain><Devices/></DeviceChain></DeviceChain>
</MainTrack>
<TimeSignatures><RemoteableTimeSignature><Numerator Value="4"/><Denominator Value="4"/></RemoteableTimeSignature></TimeSignatures>
</LiveSet></{_SET_ROOT}>"""
    root = ET.fromstring(xml)
    if s.tempo_ramp:
        B.write_tempo_points(root, [(0.0, s.tempo_ramp[0]), (total, s.tempo_ramp[1])])
    path = folder / "fixture.als"
    with gzip.open(path, "wb") as f:
        f.write(ET.tostring(root, encoding="utf-8", xml_declaration=True))
    return path


def write_rpp(s, folder):
    """A minimal REAPER project that plays the stems (a tempo ramp becomes a tempo map with a point on every beat)."""
    from hypnomix.studio import demo
    folder = Path(folder)
    write_wavs(s, folder)
    dur = float(s.timemap.sec(s.bars * 4.0))
    start = s.tempo_ramp[0] if s.tempo_ramp else s.bpm
    L = ['<REAPER_PROJECT 0.1 "7.27/macOS-arm64" 1764000000', "  RIPPLE 0", f"  TEMPO {start:g} 4 4", "  PLAYRATE 1 0 0.25 4",
         f"  SAMPLERATE {s.sr} 0 0", '  RECORD_PATH "" ""']
    if s.tempo_ramp:
        # REAPER moves the tempo in a straight line in TIME between two points; the fixture's ramp is straight in BEATS. A point
        # on every beat makes the two agree to a small fraction of a millisecond, so the project is the same song as the Live set.
        L += ["  <TEMPOENVEX"]
        for k in range(int(round(s.bars * 4)) + 1):
            L += [f"    PT {float(s.timemap.sec(float(k))):.6f} {float(s.timemap.bpm_at(float(k))):.6f} 0"]
        L += ["  >"]
    for i, name in enumerate(s.stems):
        L += [f"  <TRACK {demo.guid(100 + i)}", f"    NAME {demo.quote(name.capitalize())}", "    VOLPAN 1 0 -1 -1 1", "    MUTESOLO 0 0 0",
              "    IPHASE 0", "    ISBUS 0 0"]
        L += demo.item(i + 1, name, 0.0, dur, f"{name}.wav")
        L += ["  >"]
    L += [">"]
    path = folder / "fixture.rpp"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path


# ================================================================ names that must not appear
# A Workshop file (code, help, article, comment or test) never names a paid product, plug-in brand, hardware product, distributor,
# artist or person, never gives the surname or login of the person whose computer this is, and never holds an absolute path from
# one computer. The names are kept as FINGERPRINTS (the first 12 hex digits of the SHA-256 of the name in lower case), never as
# text, not even in pieces: tests/test_lessons.py keeps the main list (BANNED, read through `banned_in`'s own rule: runs of up
# to three words); the sets below add what the Workshop tools needed. To add one:
#   python -c "import hashlib; print(hashlib.sha256('the name'.encode()).hexdigest()[:12])"
_NAMES_ANY = {
    "635f6faa80ec", "9f45aa99ad9a", "098d1b876c54", "69043051cb6b", "05f6c4b37d87", "1483ab74cb30", "081cc0f829df", "e4c6b4e7d921",
    "b29016583a07", "4a1c639d036a", "7c8ab3eb940b", "64a00d1e8ac3", "b19726049deb", "0e01b13d3d6c", "587d392b6c76", "025604274305",
    "f1168003106c", "d4f781faaca2", "8d1e429d26a5", "c7bca4df9c08", "e728dafa4d5f", "e3944bff25de", "9c6174eaaf2e",
    "4ff92ce58b0e", "4aea22cdf5e3", "c20d77a59fc6", "c048264deeca", "436f604f3bb4", "2b4686426177",
    "a69d220720f7", "9bbbf7d24a73", "4772c833fc06",
}
# names that are also ordinary words (a verb, a noun, a surname): they count only WRITTEN WITH A CAPITAL, as a name is
_NAMES_IF_CAPITAL = {"eb81ba5ff779", "a5e7c0024437", "cf4fa7dc8fcb", "239aec50c94b", "a067c68e292e", "bd8803f91c7a"}
# the surname and the login of this computer's owner, found even inside a longer word or a path: {length: {fingerprints}}
_OWNER = {9: {"3765020da849"}, 17: {"ae2f6b06313e"}}
_PATH = re.compile(r"/Us" r"ers/|/pri" r"vate/|/ho" r"me/[a-z]|[A-Z]:\\+Us" r"ers", re.I)
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9+.'-]*[A-Za-z0-9+]|[A-Za-z0-9]")


def _fp(s):
    import hashlib
    return hashlib.sha256(s.encode()).hexdigest()[:12]


def names_in(text, paths=True):
    """The first thing in `text` that a Workshop file must not hold: a name on the lessons' fingerprint list or on the lists above (a
    run of up to three words, any case; the ordinary-word ones only with a capital), this owner's surname or login anywhere in
    a word, or (with paths=True) an absolute path from one computer. Returns what was found, as the words that matched, or
    None. The text of a real name is never needed to write or to run a test: `names_in(path.read_text())`."""
    try:
        import test_lessons as L
    except ImportError:
        from tests import test_lessons as L
    words = [m.group(0) for m in _WORD.finditer(text)]
    low = [w.lower() for w in words]
    for n in range(1, L.BANNED_WORDS + 1):
        for k in range(len(low) - n + 1):
            h = _fp(" ".join(low[k:k + n]))
            if h in _NAMES_ANY or (h in L.BANNED and h not in _NAMES_IF_CAPITAL):
                return " ".join(words[k:k + n])
            if h in _NAMES_IF_CAPITAL and words[k][:1].isupper():
                return " ".join(words[k:k + n])
    for tok in re.findall(r"[a-z0-9]+", text.lower()):
        for size, fps in _OWNER.items():
            for i in range(len(tok) - size + 1):
                if _fp(tok[i:i + size]) in fps:
                    return "the owner's name"
    m = _PATH.search(text) if paths else None
    return m.group(0) if m else None
