"""Default drum kit assignment for imported MIDI drum tracks whose original kit cannot be loaded.

When `hypnomix import` or `hypnomix als2ardour` imports a MIDI drum track without a playable instrument,
this module copies the bundled free SoundFont kit (Clean Kit, synthesised by `hypnomix.app.daw_sounds`,
General MIDI drum notes mapped: kick 35/36, rim 37, snare 38/40, clap 39, hats 42/44/46, toms 41/43/45/47/48/50,
crash 49/57, ride 51/53/59, shaker 69/70/82) into the new session's `externals/` folder and attaches
`urn:ardour:a-fluidsynth` with a short label so the track plays right away and the user can swap it in Devices.

If the default kit cannot be generated or loaded, callers fall back to the silent-with-label behaviour and
record why in the track comment and `IMPORT-REPORT.md`.
"""
import os
import re
import shutil
import subprocess
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_KIT_ID = "gen:kit:clean"
DEFAULT_KIT_REL = "externals/default-drum-kit.sf2"
DEFAULT_KIT_LABEL = "Default kit (the original kit could not be loaded)"
KIT_PLAYER_URI = "urn:ardour:a-fluidsynth"
DEFAULT_STATE_DIR = "state1"

DRUM_RE = re.compile(
    r"(^|[^a-z])(drums?|kit|kick|snare|hats?|hi-?hat|claps?|perc(ussion)?|toms?|cymbals?|beat|808|909)([^a-z]|$)",
    re.I,
)


def _device_names(tr):
    names = []
    for key in ("plugins", "devices"):
        for item in tr.get(key) or ():
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict):
                for field in ("name", "type", "title"):
                    val = item.get(field)
                    if isinstance(val, str):
                        names.append(val)
    return names


def _uses_drum_channel(tr):
    for m in tr.get("midi") or ():
        if isinstance(m, dict):
            if 9 in (m.get("channels") or ()):
                return True
            for n in m.get("notes") or ():
                if isinstance(n, dict) and n.get("channel") == 9:
                    return True
    return False


def is_drum_track(tr):
    """True when `tr` is an imported MIDI track that represents drums and has no carried instrument."""
    if not isinstance(tr, dict) or tr.get("kind") != "midi":
        return False
    if tr.get("instrument"):
        return False
    if DRUM_RE.search(tr.get("name") or ""):
        return True
    if any(DRUM_RE.search(n) for n in _device_names(tr)):
        return True
    return _uses_drum_channel(tr)


def _decode_sample_mono_f32(path, target_sr):
    """Decode any audio file (.aif/.wav/.flac/etc.) to mono float32 at `target_sr` Hz (max 8 s)."""
    import numpy as np
    max_frames = int(target_sr * 8)
    # 1. Try soundfile (fastest, pure library when installed)
    try:
        import soundfile as sf
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        if sr != target_sr and len(mono) > 1:
            n_out = max(1, int(round(len(mono) * float(target_sr) / float(sr))))
            xp = np.linspace(0.0, len(mono) - 1, len(mono), dtype=np.float64)
            xq = np.linspace(0.0, len(mono) - 1, n_out, dtype=np.float64)
            mono = np.interp(xq, xp, mono).astype(np.float32)
        return np.clip(mono[:max_frames], -1.0, 1.0)
    except Exception:
        pass
    # 2. Fallback to ffmpeg if available on PATH
    ff = shutil.which("ffmpeg")
    if ff:
        try:
            proc = subprocess.run(
                [ff, "-v", "error", "-i", str(path), "-t", "8", "-ac", "1", "-ar", str(target_sr), "-f", "f32le", "pipe:1"],
                check=True, capture_output=True, timeout=15,
            )
            if proc.stdout:
                arr = np.frombuffer(proc.stdout, dtype="<f4").copy()
                return np.clip(arr[:max_frames], -1.0, 1.0)
        except Exception:
            pass
    return None


def extract_ableton_drum_pads(track_el):
    """Extract [(midi_note, abs_path, rel_path, name)] from an Ableton MidiTrack's DrumGroupDevice, if any."""
    if track_el is None:
        return []
    dg = track_el.find(".//DrumGroupDevice")
    if dg is None:
        return []
    pads = []
    seen = set()
    for br in dg.findall("./Branches/DrumBranch"):
        rec = br.find("./BranchInfo/ReceivingNote")
        if rec is None or rec.get("Value") is None:
            continue
        try:
            midi_note = 128 - int(rec.get("Value"))
        except (TypeError, ValueError):
            continue
        if not (0 <= midi_note <= 127) or midi_note in seen:
            continue
        fr = br.find(".//SampleRef/FileRef")
        if fr is None:
            continue
        p_el = fr.find("./Path")
        r_el = fr.find("./RelativePath")
        abs_p = (p_el.get("Value") or "").strip() if p_el is not None else ""
        rel_p = (r_el.get("Value") or "").strip() if r_el is not None else ""
        if not abs_p and not rel_p:
            continue
        nm_el = br.find("./Name")
        nm = (nm_el.get("Value") or "").strip() if nm_el is not None else ""
        if not nm:
            nm = Path(abs_p or rel_p).stem
        seen.add(midi_note)
        pads.append((midi_note, abs_p, rel_p, nm))
    return pads


def _resolve_pad_path(abs_p, rel_p, als_dir=None):
    cands = []
    if abs_p:
        cands.append(Path(abs_p))
        # Handle ~ or alternate macOS user prefix gracefully
        if "/Music/Ableton/" in abs_p:
            tail = abs_p.split("/Music/Ableton/", 1)[1]
            cands.append(Path.home() / "Music" / "Ableton" / tail)
    if rel_p and als_dir is not None:
        cands.append(Path(als_dir) / rel_p)
    for c in cands:
        try:
            if c.is_file():
                return c
        except OSError:
            continue
    return None


def build_ableton_drum_kit(out_dir, track_name, drum_pads, als_dir=None):
    """Pack real Ableton Drum Rack pad samples found on disk into `externals/<slug>-kit.sf2`.
    Returns `(kit_rel, loaded_count, total_count)` or `None` if no pad samples could be decoded."""
    if not drum_pads:
        return None
    from hypnomix.app import daw_sounds
    voices = []
    for midi_note, abs_p, rel_p, label in sorted(drum_pads, key=lambda x: x[0]):
        resolved = _resolve_pad_path(abs_p, rel_p, als_dir)
        if resolved is None:
            continue
        y = _decode_sample_mono_f32(resolved, daw_sounds.SR)
        if y is None or len(y) < 32:
            continue
        # Mark closed/open hi-hat pads so _sf2 puts them in exclusive choke group 1
        low = (label + " " + resolved.stem).lower()
        is_hat = bool(re.search(r"hi-?hat|\bhat\b|\bhh\b", low)) or midi_note in (42, 44, 46)
        sf_label = ("ohat" if ("open" in low or midi_note == 46) else "hat") if is_hat else re.sub(r"[^A-Za-z0-9 _-]", "", label)[:18] or f"pad{midi_note}"
        voices.append((sf_label, y, (midi_note,), 0.0))
    if not voices:
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", str(track_name or "drum-rack").lower()).strip("-") or "drum-rack"
    kit_rel = f"externals/{slug}-kit.sf2"
    dest = Path(out_dir) / kit_rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    sf2_bytes = daw_sounds._sf2(str(track_name or "Drum Rack")[:30], voices)
    dest.write_bytes(sf2_bytes)
    return kit_rel, len(voices), len(drum_pads)


def ensure_session_kit(out_dir, kit_id=DEFAULT_KIT_ID):
    """Ensure the bundled default kit SoundFont exists in `out_dir/externals/default-drum-kit.sf2`.
    Returns `(dest_path, info_dict)` or raises `RuntimeError` with a short reason."""
    try:
        from hypnomix.app import daw_sounds
        info = daw_sounds.kit_file(kit_id)
        src = Path(info["path"])
        if not src.is_file():
            raise RuntimeError("the bundled default kit file could not be created")
        dest = Path(out_dir) / DEFAULT_KIT_REL
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.is_file():
            shutil.copyfile(src, dest)
        return dest, info
    except Exception as e:
        raise RuntimeError(str(e) or type(e).__name__) from e


def _ttl_path_uri(session_dir, state_dir_path, kit_rel):
    """Turtle URI reference for `kit_rel` resolved relative to `state_dir_path` (portable across moves)."""
    kp = Path(kit_rel)
    if kp.is_absolute():
        return kp.as_uri()
    target = Path(session_dir) / kp
    rel = os.path.relpath(target, state_dir_path).replace(os.sep, "/")
    return urllib.parse.quote(rel, safe="/:@!$&'()*+,;=-._~")


def write_lv2_state(session_dir, proc_id, kit_rel=DEFAULT_KIT_REL, state_dir=DEFAULT_STATE_DIR):
    """Write Lilv LV2 state files (`plugins/<proc_id>/<state_dir>/state.ttl` + `manifest.ttl`)
    so the engine restores `urn:ardour:a-fluidsynth:sf2file` on load in both HypnoMix Studio and
    headless export (`hypnomix9-export`). Returns the state directory path."""
    sdir = Path(session_dir) / "plugins" / str(proc_id) / state_dir
    sdir.mkdir(parents=True, exist_ok=True)
    sf2_uri = _ttl_path_uri(session_dir, sdir, kit_rel)
    manifest = (
        "@prefix atom: <http://lv2plug.in/ns/ext/atom#> .\n"
        "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n"
        "@prefix pset: <http://lv2plug.in/ns/ext/presets#> .\n"
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
        "@prefix state: <http://lv2plug.in/ns/ext/state#> .\n"
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n\n"
        "<state.ttl>\n"
        f"\tlv2:appliesTo <{KIT_PLAYER_URI}> ;\n"
        "\ta pset:Preset ;\n"
        "\trdfs:seeAlso <state.ttl> .\n"
    )
    ttl = (
        "@prefix atom: <http://lv2plug.in/ns/ext/atom#> .\n"
        "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n"
        "@prefix pset: <http://lv2plug.in/ns/ext/presets#> .\n"
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
        "@prefix state: <http://lv2plug.in/ns/ext/state#> .\n"
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n\n"
        "<>\n"
        "\ta pset:Preset ;\n"
        f"\tlv2:appliesTo <{KIT_PLAYER_URI}> ;\n"
        "\tstate:state [\n"
        f"\t\t<{KIT_PLAYER_URI}:sf2file> <{sf2_uri}>\n"
        "\t] .\n"
    )
    (sdir / "manifest.ttl").write_text(manifest, encoding="utf-8")
    (sdir / "state.ttl").write_text(ttl, encoding="utf-8")
    return sdir


def attach_default_kit(rt, ids, kit_rel=DEFAULT_KIT_REL, label=DEFAULT_KIT_LABEL, session_dir=None):
    """Insert an `a-fluidsynth` LV2 instrument Processor loaded with `kit_rel` before `amp` on route `rt`,
    write its Lilv `state.ttl` under `session_dir/plugins/<id>/state1/` when `session_dir` is given,
    and set the route's Comment to `label` so the user sees why it is there and can swap it in Devices."""
    at = len(rt)
    for i, child in enumerate(rt):
        if child.tag == "Processor" and child.get("type") in ("intsend", "send", "amp"):
            at = i
            break
    proc_id = str(ids())
    p = ET.Element("Processor", {
        "id": proc_id,
        "name": label,
        "active": "1",
        "user-latency": "0",
        "use-user-latency": "0",
        "type": "lv2",
        "unique-id": KIT_PLAYER_URI,
        "count": "1",
        "custom": "0",
    })
    lv2_attrs = {
        "last-preset-uri": "",
        "last-preset-label": "",
        "parameter-changed-since-last-preset": "1",
    }
    if session_dir is not None:
        write_lv2_state(session_dir, proc_id, kit_rel)
        lv2_attrs["state-dir"] = DEFAULT_STATE_DIR
    lv2 = ET.SubElement(p, "lv2", lv2_attrs)
    state = ET.SubElement(lv2, "State")
    ET.SubElement(state, "Value", {
        "property": "urn:ardour:a-fluidsynth:sf2file",
        "type": "http://lv2plug.in/ns/ext/atom#Path",
        "value": str(kit_rel),
    })
    rt.insert(at, p)
    _set_comment(rt, label)
    return p


def attach_silent_label(rt, reason):
    """Fallback when no default kit can be loaded: leave the MIDI track silent with a clear label saying why."""
    _set_comment(rt, f"Silent: original kit could not be loaded ({reason})")


def _set_comment(rt, text):
    el = rt.find("Comment")
    if el is None:
        el = ET.SubElement(rt, "Comment")
    el.text = text


def report_section(assigned, fallback):
    """Markdown lines for `IMPORT-REPORT.md` describing default drum kit assignments and fallbacks."""
    if not assigned and not fallback:
        return []
    L = ["## Default drum kit", ""]
    if assigned:
        L.append(
            "These imported MIDI drum track(s) had no kit that HypnoMix could load, so each was given the "
            "bundled **Clean Kit** (`a-fluidsynth`, General MIDI drum notes mapped: kick 36, snare 38, "
            "hats 42/44/46, toms, crash, ride) labelled *Default kit (the original kit could not be loaded)*. "
            "Swap or remove it in Devices at any time:"
        )
        L.append("")
        for name in assigned:
            L.append(f"- {name}: {DEFAULT_KIT_LABEL}")
        L.append("")
    if fallback:
        L.append(
            "These imported MIDI drum track(s) were left silent because no default kit could be loaded:"
        )
        L.append("")
        for name, why in fallback:
            L.append(f"- {name}: silent ({why})")
        L.append("")
    return L
