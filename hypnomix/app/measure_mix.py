"""Render and measure, for the Assistant on the HypnoMix engine: bounce up to MAX_SECONDS of the mix to a temporary
file, measure its peaks and loudness, delete it. A few mixer settings can be tried for the second bounce and are put
back whatever happens, so a change can be heard in numbers before it is proposed.

chat.py owns the click: nothing here asks, and nothing here runs before the person approved."""
import json
import math
import tempfile
import time
from pathlib import Path

MAX_SECONDS = 30.0
MIN_SECONDS = 1.0
MAX_CHANGES = 8
WAIT = 300.0                                        # a 30 s bounce that takes longer than this has gone wrong


class NotMeasured(RuntimeError):
    """Why nothing (or not everything) was measured, in words for the model."""


def measure_file(path):
    """{integratedLufs, truePeakDbtp, samplePeakDbfs, rmsDbfs, clips, silent} of an audio file. A figure that does not
    exist (loudness of silence, of less than 0.4 s) is None. clips: the true peak is over 0 dBTP, so a 16- or 24-bit
    export or a lossy copy of this would clip."""
    import soundfile as sf
    from hypnomix.core import dsp
    y, sr = sf.read(str(path), dtype="float64", always_2d=True)
    peak = float(abs(y).max()) if len(y) else 0.0
    if peak < 1e-7:
        return dict(integratedLufs=None, truePeakDbtp=None, samplePeakDbfs=None, rmsDbfs=None, clips=False, silent=True)
    r = lambda v: round(float(v), 1) if math.isfinite(float(v)) else None
    lufs = dsp.lufs(y, sr)
    tp = max(dsp.true_peak(y, sr), dsp.sample_peak(y))
    return dict(integratedLufs=r(lufs) if lufs > -70.0 else None, truePeakDbtp=r(tp), samplePeakDbfs=r(dsp.sample_peak(y)),
                rmsDbfs=r(dsp.rms_db(y)), clips=bool(tp > 0.0), silent=False)


def window(start, seconds, rate, playhead):
    """(start_samples, end_samples): `start` seconds into the session, or from the playhead when negative; never more
    than MAX_SECONDS."""
    try:
        start, seconds = float(start), float(seconds)
    except (TypeError, ValueError):
        raise NotMeasured("start and seconds must be numbers")
    if not (math.isfinite(start) and math.isfinite(seconds)):
        raise NotMeasured("start and seconds must be numbers")
    seconds = MAX_SECONDS if seconds <= 0 else min(MAX_SECONDS, max(MIN_SECONDS, seconds))
    first = int(playhead) if start < 0 else int(round(start * rate))
    first = max(0, first)
    return first, first + int(round(seconds * rate))


def parse_changes(text, allowed, prefix):
    """The try_changes text -> [(tool, arguments)]. allowed: the plain mixer setters."""
    if not str(text or "").strip():
        return []
    try:
        raw = json.loads(text)
    except ValueError:
        raise NotMeasured('try_changes must be JSON: [{"tool": "track_set_fader_db", "arguments": {"id": "...", "db": -3}}]')
    if not isinstance(raw, list) or len(raw) > MAX_CHANGES:
        raise NotMeasured(f"try_changes must be a list of at most {MAX_CHANGES} changes")
    out = []
    for c in raw:
        tool = str((c or {}).get("tool") or "") if isinstance(c, dict) else ""
        tool = tool[len(prefix):] if tool.startswith(prefix) else tool
        args = c.get("arguments") if isinstance(c, dict) else None
        if tool not in allowed or not isinstance(args, dict):
            raise NotMeasured(f"only these can be tried: {', '.join(sorted(allowed))} (each with its arguments); "
                              f"{tool or 'one entry'} cannot")
        out.append((tool, dict(args)))
    return out


def _automated(read, tool, args):
    """The name of an automation lane that would override this change while the bounce plays, or ''."""
    prefix = ("gain" if tool.startswith("track_set_fader") else "pan" if tool == "track_set_pan" else
              "mute" if tool == "track_set_mute" else "send:" if tool.startswith("track_set_send") else
              "plugin:" if tool.startswith("plugin_set_parameter") else None)
    if prefix is None:
        return ""
    facts = read("automation_list", {"track_id": str(args.get("id"))})
    for c in (facts or {}).get("controls") or []:
        if str(c.get("control") or "").startswith(prefix) and str(c.get("state") or "off").lower() not in ("off", "manual"):
            return str(c.get("name") or c.get("control"))
    return ""


def undo_for(read, tool, args):
    """The call that puts back what (tool, args) is about to change, from the engine's current values. NotMeasured when
    that cannot be known (then it is not tried at all)."""
    rid = str(args.get("id") or "")
    info = read("track_get_info", {"id": rid})
    if not info:
        raise NotMeasured(f"track {rid} could not be read, so nothing was tried")
    lane = _automated(read, tool, args)            # an engine without automation answers nothing here
    if lane:
        raise NotMeasured(f"{info.get('name') or rid}: its {lane} has automation playing, which would override the "
                          "tried value during the bounce, so it was not tried")
    value = None
    if tool.startswith("track_set_fader"):
        f = info.get("fader") or {}
        if f.get("position") is not None:          # the position is exact, also for a fader at -inf
            return "track_set_fader_position", {"id": rid, "position": f["position"]}
        value = f.get("db")
        back = ("track_set_fader_db", {"id": rid, "db": value})
    elif tool == "track_set_pan":
        value = (info.get("pan") or {}).get("position")
        back = (tool, {"id": rid, "position": value})
    elif tool in ("track_set_mute", "track_set_solo"):
        value = info.get("mute" if tool == "track_set_mute" else "solo")
        back = (tool, {"id": rid, "value": value})
    elif tool.startswith("track_set_send_level"):
        s = next((x for x in info.get("sends") or [] if x.get("index") == args.get("sendIndex")), {})
        key = "position" if tool.endswith("position") else "db"
        value = s.get(key)
        back = (tool, {"id": rid, "sendIndex": args.get("sendIndex"), key: value})
    elif tool == "plugin_set_enabled":
        p = next((x for x in info.get("plugins") or [] if x.get("index") == args.get("pluginIndex")), {})
        value = p.get("enabled")
        back = (tool, {"id": rid, "pluginIndex": args.get("pluginIndex"), "enabled": value})
    else:                                           # a plug-in parameter
        d = read("plugin_get_description", {"id": rid, "pluginIndex": args.get("pluginIndex")}) or {}
        iface = tool.endswith("interface")
        p = next((x for x in d.get("parameters") or [] if x.get("index") == args.get("parameterIndex")), {})
        value = p.get("currentInterface" if iface else "currentValue")
        back = (tool, {"id": rid, "pluginIndex": args.get("pluginIndex"), "parameterIndex": args.get("parameterIndex"),
                       "interface" if iface else "value": value})
    if value is None:
        raise NotMeasured(f"the value now set could not be read, so it could not be put back: {tool} was not tried")
    return back


def bounce_and_measure(call, first, last, stop=lambda: False):
    """call(tool, args) -> structured reply (RuntimeError on an engine error). The file is gone when this returns."""
    with tempfile.TemporaryDirectory(prefix="hypnomix-measure-") as d:
        path = Path(d) / "measure.wav"
        r = call("session_export_mix", {"path": str(path), "bit_depth": 32, "start_samples": first, "end_samples": last})
        jid, t0 = r.get("jobId"), time.time()
        while r.get("state") == "running":
            if time.time() - t0 > WAIT:
                raise NotMeasured("the bounce took too long")
            time.sleep(0.25)                       # also after Stop: the engine is still writing into this folder
            r = call("export_status", {"job_id": jid})
        if stop():
            raise NotMeasured("stopped")
        if r.get("state") != "done" or not path.exists():
            raise NotMeasured(f"the bounce failed: {r.get('error') or r.get('state')}")
        return measure_file(path)
