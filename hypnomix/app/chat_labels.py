"""What a tool call is called on screen, in plain words ("Measuring loudness"), and the few numbers worth showing when it is
over. Never the raw output: that is for the model. Nothing here can fail a call: an odd argument gives the plain name.

  label(name, inp, daw_tools) -> "Reading the session"
  outcome(name, out, stopped) -> ("ok" | "fail" | "stopped", "12 tracks · 120 BPM")
"""
from __future__ import annotations

import json
import re
from pathlib import PurePath

APP = {
    "list_songs": "Looking up your songs", "read_review": "Reading the review", "run_hypnomix": "Running HypnoMix",
    "read_file": "Reading a file", "listen": "Listening to the bounce", "scan_session": "Scanning the session",
    "measure_mix": "Measuring the mix", "show_in_live": "Showing it in Live", "make_part": "Making a part",
    "daw_render_and_measure": "Measuring loudness", "studio_help": "Looking it up in the help",
    "studio_ui_action": "Changing the view", "studio_control": "Using a control", "memory": "Looking in the memory",
    "knowledge": "Reading a guide", "ask_choice": "Asking you",
}
ENGINE = {
    "session_overview": "Reading the session", "more_tools": "Getting more tools ready", "hello_world": "Checking the engine",
    "session_get_info": "Reading the session", "session_list_snapshots": "Listing snapshots",
    "session_list_templates": "Listing templates", "session_get_card": "Reading the song card",
    "transport_get_state": "Reading the playhead", "markers_list": "Reading the markers", "tracks_list": "Reading the tracks",
    "track_get_info": "Reading a track", "track_get_regions": "Reading a track's clips", "track_get_fader": "Reading a fader",
    "track_get_mpe": "Reading a track's MPE setting", "track_get_latency": "Reading a track's delay",
    "track_get_io": "Reading a track's inputs and outputs", "track_freeze_state": "Checking what is frozen",
    "region_get_info": "Reading a clip", "region_get_peaks": "Reading a clip's waveform", "region_get_warp": "Reading a clip's warp",
    "region_fx_list": "Reading clip effects", "region_fx_get_description": "Reading a clip effect",
    "plugin_get_description": "Reading a plug-in", "plugin_list_available": "Looking through your plug-ins",
    "plugin_scan_status": "Checking the plug-in scan", "plugin_editor_state": "Checking a plug-in window",
    "plugin_editor_open": "Opening a plug-in window", "plugin_editor_close": "Closing a plug-in window",
    "plugin_get_sidechain": "Reading a sidechain", "plugin_get_files": "Reading a plug-in's files",
    "plugin_inline_display": "Reading a plug-in's display", "midi_note_list": "Reading MIDI notes",
    "midi_note_get_json": "Reading MIDI notes", "midi_ports_list": "Listing MIDI ports", "midi_monitor_get": "Watching the MIDI input",
    "midi_capture_status": "Checking the MIDI capture", "midi_map_list": "Reading the MIDI mappings", "meters_get": "Reading the meters",
    "export_status": "Waiting for the bounce", "playlist_list": "Reading the takes", "take_list": "Reading the takes",
    "group_list": "Reading the groups", "cue_list": "Reading the clip slots", "ab_list": "Reading the A/B versions",
    "automation_list": "Reading the automation", "automation_get": "Reading the automation", "tempo_get_map": "Reading the tempo map",
    "warp_status": "Checking the warp cache", "device_watch": "Watching a device's meters", "device_unwatch": "Letting go of a device's meters",
    "device_response": "Reading an EQ curve", "engine_get_latency": "Reading the delay of the engine", "scene/list": "Reading the scenes",
    "vca_list": "Reading the VCA faders", "macro_list": "Reading the macros", "rack_list": "Reading the racks",
    "io_list_hardware": "Listing inputs and outputs",
}
COMMANDS = {
    "scan": "Scanning a song", "check": "Checking the set", "fix": "Working on the fixes", "leadsheet": "Reading the chords",
    "edges": "Checking the clip edges", "master": "Mastering", "measure": "Measuring loudness",
}


def _doing(title):
    """"Change a fader" -> "Changing a fader": the engine's own titles, said as something under way."""
    first, _, rest = title.partition(" ")
    low = first.lower()
    if low in ("undo", "redo"):
        ing = low + "ing"
    elif low.endswith("ie"):
        ing = low[:-2] + "ying"
    elif low.endswith("e") and not low.endswith("ee"):
        ing = low[:-1] + "ing"
    elif low in ("set", "put", "get", "stop", "split", "slip", "map", "unmap", "swap", "wrap", "unwrap", "comp"):
        ing = low + (low[-1] if low != "comp" else "") + "ing"
    else:
        ing = low + "ing"
    return (ing + (" " + rest if rest else "")).capitalize() if not rest else ing.capitalize() + " " + rest


def _short(v, n=48):
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def label(name, inp, daw_tools=None):
    try:
        return _label(str(name), inp if isinstance(inp, dict) else {}, daw_tools or {})
    except Exception:
        return _short(str(name).replace("_", " ")).capitalize()


def _engine(tool):
    from hypnomix.app import daw_assist as DA
    if tool in ENGINE:
        return ENGINE[tool]
    if tool in DA.TITLES:
        return _doing(DA.TITLES[tool])
    return _short(tool.replace("_", " ").replace("/", " ")).capitalize()


def _label(name, inp, daw_tools):
    if name == "run_hypnomix":
        c = str(inp.get("command") or "").strip().split(" ")[-1]
        return COMMANDS.get(c) or f"Running {_short(c, 24)}".strip()
    if name == "read_file":
        f = PurePath(str(inp.get("path") or "").replace("\\", "/")).name
        return f"Reading {_short(f)}" if f else APP[name]
    if name == "make_part" and inp.get("action") != "make":
        return "Planning a part"
    if name == "studio_help" and inp.get("query"):
        return f"Looking up “{_short(inp['query'], 32)}”"
    if name == "memory":
        return {"remember": "Saving to the memory", "forget": "Updating the memory",
                "recall_chats": "Looking through older chats"}.get(str(inp.get("action") or "").lower(), APP[name])
    if name == "studio_control":
        act = str(inp.get("action") or "")
        if act in ("list_actions", "engine_list_all_tools"):
            return "Looking up the controls"
        inner = inp.get("params")
        try:
            inner = json.loads(inner) if isinstance(inner, str) and inner.strip() else inner
        except ValueError:
            inner = None
        if act == "engine_call_tool" and isinstance(inner, dict) and (inner.get("tool") or inner.get("name")):
            return _engine(str(inner.get("tool") or inner.get("name")))
        return _short(act.replace("_", " ")).capitalize() or APP[name]
    if name in APP:
        return APP[name]
    if name in daw_tools or name.startswith("daw_"):
        t = daw_tools.get(name) or {}
        return _engine(str(t.get("engine") or name[4:]))
    return _short(name.replace("_", " ")).capitalize()


# ---------------------------------------------------------------- how it ended
FAILED = re.compile(r"^(error\b|not available here|no such command|that engine tool is|only text reports|not run: (?!the person))", re.I)
STOPPED = re.compile(r"^(not run: the person pressed stop|the person (chose not|cancelled)|nobody answered)", re.I)
NUMBERS = (                          # the first few of these that the answer carries, in this order
    ("lufs|integrated_lufs|lufs_i|integrated", "{:.1f} LUFS"), ("true_peak_db|true_peak_dbtp|true_peak|peak_dbtp", "{:.1f} dBTP"),
    ("tempo|bpm", "{:g} BPM"), ("total", "{:g} in all"), ("done", "{:g} done"),
)
LISTS = (("tracks", "track"), ("regions", "clip"), ("findings", "finding"), ("markers", "marker"), ("plugins", "plug-in"),
         ("notes", "note"), ("scenes", "scene"), ("takes", "take"), ("songs", "song"))


FENCE = re.compile(r"</?file-data>")


def _body(out):
    """The answer without its fence, as JSON when it is that."""
    text = FENCE.sub("", str(out or "")).strip()
    a = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if a >= 0:
        try:
            return json.JSONDecoder().raw_decode(text[a:])[0]
        except ValueError:
            pass
    return None


def detail(name, out):
    d = _body(out)
    if isinstance(d, list):
        one = "song" if name == "list_songs" else "row"
        return f"{len(d)} {one}{'' if len(d) == 1 else 's'}"
    if not isinstance(d, dict):
        return ""
    flat = dict(d)
    for v in d.values():                               # one level down: {"measured": {"lufs": ...}}
        if isinstance(v, dict):
            for k, x in v.items():
                flat.setdefault(k, x)
    bits = []
    for key, one in LISTS:
        if isinstance(d.get(key), list):
            n = len(d[key])
            bits.append(f"{n} {one}{'' if n == 1 else 's'}")
    for keys, fmt in NUMBERS:
        v = next((flat[k] for k in keys.split("|") if isinstance(flat.get(k), (int, float)) and not isinstance(flat[k], bool)), None)
        if v is not None and v == v and abs(v) < 1e9:
            bits.append(fmt.format(v))
    return " · ".join(bits[:3])


def outcome(name, out, stopped=False):
    """How a call ended. stopped: Stop was pressed while it ran (an answer it still gave counts as an answer)."""
    try:
        text = str(out or "").strip()
        if STOPPED.match(text):
            return "stopped", ""
        if not text:
            return ("stopped" if stopped else "fail"), ""
        if FAILED.match(text):
            why = re.sub(r"^error( from the engine)?[^:]*:\s*", "", text, flags=re.I)
            why = FENCE.sub("", why).strip().split("\n")[0]
            return "fail", _short(why, 160)
        return "ok", detail(name, text)
    except Exception:
        return "ok", ""
