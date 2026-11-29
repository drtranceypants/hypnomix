"""Default drum kit assignment for imported MIDI drum tracks whose original kit cannot be loaded.

When `hypnomix import` or `hypnomix als2ardour` imports a MIDI drum track without a playable instrument,
this module copies the bundled free SoundFont kit (Clean Kit, synthesised by `hypnomix.app.daw_sounds`,
General MIDI drum notes mapped: kick 35/36, rim 37, snare 38/40, clap 39, hats 42/44/46, toms 41/43/45/47/48/50,
crash 49/57, ride 51/53/59, shaker 69/70/82) into the new session's `externals/` folder and attaches
`urn:ardour:a-fluidsynth` with a short label so the track plays right away and the user can swap it in Devices.

If the default kit cannot be generated or loaded, callers fall back to the silent-with-label behaviour and
record why in the track comment and `IMPORT-REPORT.md`.
"""
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_KIT_ID = "gen:kit:clean"
DEFAULT_KIT_REL = "externals/default-drum-kit.sf2"
DEFAULT_KIT_LABEL = "Default kit (the original kit could not be loaded)"
KIT_PLAYER_URI = "urn:ardour:a-fluidsynth"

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


def attach_default_kit(rt, ids, kit_rel=DEFAULT_KIT_REL, label=DEFAULT_KIT_LABEL):
    """Insert an `a-fluidsynth` LV2 instrument Processor loaded with `kit_rel` before `amp` on route `rt`,
    and set the route's Comment to `label` so the user sees why it is there and can swap it in Devices."""
    at = len(rt)
    for i, child in enumerate(rt):
        if child.tag == "Processor" and child.get("type") in ("intsend", "send", "amp"):
            at = i
            break
    p = ET.Element("Processor", {
        "id": str(ids()),
        "name": label,
        "active": "1",
        "user-latency": "0",
        "use-user-latency": "0",
        "type": "lv2",
        "unique-id": KIT_PLAYER_URI,
        "count": "1",
        "custom": "0",
    })
    lv2 = ET.SubElement(p, "lv2", {
        "last-preset-uri": "",
        "last-preset-label": "",
        "parameter-changed-since-last-preset": "1",
    })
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
