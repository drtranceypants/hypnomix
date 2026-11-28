"""Live warp in a HypnoMix Studio session, through the open engine.

An engine with live warp stretches a warped region while it plays, from the original files (nothing is rendered
first, the region keeps its id), and can make a region follow the tempo map (region_set_follow_tempo): a tempo
change then re-places and re-stretches it so each of its beats stays on its bar and beat. An older engine renders a
warp into new files (phase A: a new region) and has no follow tempo. What an engine can do is read from its tool
list (tools/list), never assumed:

  live(eng)        region_set_follow_tempo is listed and region_set_warp takes `engine`
  set_anchors(..)  region_set_warp with engine "live" when the engine has it (the region keeps its id), else the
                   engine's own (render) path, which gives a new region id
  following(p)     the audio regions of a loaded session (project.load) that follow the tempo, and those that keep
                   their time when it changes

Unmoved audio stays sample for sample: a span that plays at normal speed is the original samples, live or rendered.
"""
from hypnomix.project import ardour_groups as AG


def tool_schemas(eng):
    """{tool name: input schema} from the engine's tools/list ({} when it does not answer)."""
    return eng.tool_schemas()


def live(eng, schemas=None):
    """True when the engine warps while it plays (live warp, follow tempo)."""
    s = tool_schemas(eng) if schemas is None else schemas
    if "region_set_follow_tempo" not in s or "region_set_warp" not in s:
        return False
    props = ((s.get("region_set_warp") or {}).get("properties") or {})
    return "engine" in props


def audio_clips(p):
    """[(track, clip)] for every audio region of a loaded session."""
    return [(t, c) for t in p.tracks if t.kind == "audio" for c in t.clips
            if c.take is not None and c.take.path is not None]


def following(p):
    """(following, fixed): the audio regions that follow the tempo map, and those that keep their time."""
    fol, fixed = [], []
    for t, c in audio_clips(p):
        (fol if (c.warp or {}).get("follow") else fixed).append((t, c))
    return fol, fixed


def region_id(c):
    """The engine's id of a loaded session's region (its id in the session file)."""
    rg = getattr(c, "native", None)
    rid = rg.get("id") if rg is not None else None
    if not rid:
        raise ValueError(f"region {c.name!r} has no id in the session file")
    return str(rid)


def set_anchors(eng, rid, anchors, mode=None, is_live=None):
    """Warp one region through anchors [(source seconds, session seconds)]: live when the engine can (same region,
    heard at once), else rendered into files (a new region id). Returns (region id now, "live" | "render", reply)."""
    if is_live is None:
        is_live = live(eng)
    args = {"region_id": str(rid), "anchors": [{"source_time": float(s), "timeline_time": float(t)} for s, t in anchors]}
    if is_live:
        args["engine"] = "live"
        if mode:
            args["mode"] = mode
    r = eng.call("region_set_warp", args) or {}
    now = str(r.get("regionId") or r.get("region_id") or rid)
    return now, ("live" if is_live else "render"), r


__all__ = ["AG", "audio_clips", "following", "live", "region_id", "set_anchors", "tool_schemas"]
