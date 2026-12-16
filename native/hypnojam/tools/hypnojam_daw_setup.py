#!/usr/bin/env python3
"""
hypnojam_daw_setup.py — Auto-discover live HypnoMix DAW and create/wire
the tracks, plugin, sends, and armed recording track for zero-feedback
live AI jamming with HypnoJam (MRT3).
"""

import argparse
import json
import sys
import urllib.error
import urllib.request


DEFAULT_STUDIO_PORTS = (8791, 8788, 8799, 8765, 8831, 8832)


def http_json(url: str, payload=None, timeout: float = 15.0):
    if payload is None:
        req = urllib.request.Request(url, method="GET")
    else:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def discover_daw(explicit_mcp_url: str = ""):
    if explicit_mcp_url:
        return {"mcp_url": explicit_mcp_url, "session": "", "studio_port": None}
    for port in DEFAULT_STUDIO_PORTS:
        try:
            st = http_json(f"http://127.0.0.1:{port}/api/daw/state", timeout=1.5)
            if st.get("connected") and st.get("url"):
                return {
                    "mcp_url": st["url"],
                    "session": st.get("session", ""),
                    "studio_port": port,
                }
        except Exception:
            continue
    return None


def mcp_call(mcp_url: str, name: str, arguments: dict = None, timeout: float = 30.0):
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    }
    res = http_json(mcp_url, payload=payload, timeout=timeout)
    if "error" in res:
        raise RuntimeError(f"MCP error in {name}: {res['error']}")
    result = res.get("result", {})
    if result.get("isError"):
        txt = ""
        for c in result.get("content", []):
            if c.get("type") == "text":
                txt += c.get("text", "")
        raise RuntimeError(f"Tool {name} failed: {txt or result}")
    if "structuredContent" in result and result["structuredContent"] is not None:
        return result["structuredContent"]
    for c in result.get("content", []):
        if c.get("type") == "text":
            try:
                return json.loads(c["text"])
            except Exception:
                return {"text": c["text"]}
    return result


def list_tracks(mcp_url: str):
    data = mcp_call(mcp_url, "tracks_list", {"includeHidden": False})
    return data.get("tracks", [])


def find_hypnojam_plugin(mcp_url: str):
    res = mcp_call(mcp_url, "plugin_list_available", {"search": "HypnoJam"})
    plugs = res.get("plugins", [])
    if not plugs:
        # Trigger a fast rescan so newly installed HypnoJam bundles are picked up
        try:
            mcp_call(mcp_url, "plugin_rescan", {"force": False, "timeoutSec": 45}, timeout=60.0)
        except Exception:
            pass
        res = mcp_call(mcp_url, "plugin_list_available", {"search": "HypnoJam"})
        plugs = res.get("plugins", [])
    if not plugs:
        return None
    # Prefer AU / CLAP / VST3 in a stable priority order
    for pref in ("AudioUnit", "AU", "CLAP", "VST3"):
        for p in plugs:
            if pref.lower() in str(p.get("type", "")).lower():
                return p
    return plugs[0]


def run_setup(mcp_url: str, source_track: str, arm_record: bool):
    steps = []
    tracks = list_tracks(mcp_url)
    by_name = {t["name"]: t for t in tracks}
    by_id = {str(t["id"]): t for t in tracks}

    # 1. Resolve source track(s) that will feed HypnoJam (never Master / AI / Rec)
    source_ids = []
    if source_track == "new":
        if "Jam Input" in by_name:
            src_id = str(by_name["Jam Input"]["id"])
            steps.append(f"Reused existing 'Jam Input' track (id {src_id})")
        else:
            r = mcp_call(
                mcp_url,
                "tracks_add",
                {"type": "audio", "count": 1, "name": "Jam Input", "inputChannels": 2, "outputChannels": 2},
            )
            created = r.get("tracks") or r.get("created") or []
            if created:
                src_id = str(created[0].get("id"))
            else:
                tracks = list_tracks(mcp_url)
                src_id = str([t for t in tracks if t["name"] == "Jam Input"][-1]["id"])
            try:
                mcp_call(mcp_url, "track_set_monitoring", {"track_id": src_id, "mode": "in"})
            except Exception:
                pass
            steps.append(f"Created stereo audio track 'Jam Input' (id {src_id})")
        source_ids = [src_id]
    elif source_track == "all_music":
        for t in tracks:
            nm = t.get("name", "")
            tp = t.get("type", "")
            if nm in ("Master", "HypnoJam AI", "HypnoJam Rec"):
                continue
            if tp in ("audio_track", "midi_track"):
                source_ids.append(str(t["id"]))
        steps.append(f"Selected {len(source_ids)} music track(s) to feed HypnoJam")
    else:
        if source_track in by_id:
            source_ids = [source_track]
            steps.append(f"Using source track '{by_id[source_track]['name']}' (id {source_track})")
        else:
            raise RuntimeError(f"Source track id '{source_track}' not found in session.")

    # 2. Create or reuse 'HypnoJam AI' stereo bus
    tracks = list_tracks(mcp_url)
    by_name = {t["name"]: t for t in tracks}
    if "HypnoJam AI" in by_name:
        ai_bus_id = str(by_name["HypnoJam AI"]["id"])
        steps.append(f"Reused existing 'HypnoJam AI' bus (id {ai_bus_id})")
    else:
        r = mcp_call(
            mcp_url,
            "buses_add",
            {"type": "audio", "count": 1, "name": "HypnoJam AI", "inputChannels": 2, "outputChannels": 2},
        )
        created = r.get("buses") or r.get("tracks") or r.get("created") or []
        if created:
            ai_bus_id = str(created[0].get("id"))
        else:
            tracks = list_tracks(mcp_url)
            ai_bus_id = str([t for t in tracks if t["name"] == "HypnoJam AI"][-1]["id"])
        steps.append(f"Created stereo aux bus 'HypnoJam AI' (id {ai_bus_id})")

    # 3. Ensure HypnoJam plugin is inserted on 'HypnoJam AI'
    bus_info = mcp_call(mcp_url, "track_get_info", {"id": ai_bus_id})
    existing_plugs = bus_info.get("plugins", [])
    jam_plug_idx = None
    for idx, p in enumerate(existing_plugs):
        if "hypnojam" in str(p.get("name", "")).lower():
            jam_plug_idx = idx
            break

    if jam_plug_idx is not None:
        steps.append(f"HypnoJam plugin already on 'HypnoJam AI' (slot {jam_plug_idx})")
    else:
        plug = find_hypnojam_plugin(mcp_url)
        if not plug:
            steps.append("WARNING: HypnoJam plugin not yet visible to engine — restart DAW or click Rescan Plugins, then insert HypnoJam on 'HypnoJam AI'")
        else:
            uid = plug.get("uniqueId") or plug.get("unique_id")
            ptype = plug.get("type")
            pid = plug.get("pluginId") or plug.get("id")
            if uid and ptype:
                mcp_call(
                    mcp_url,
                    "plugin_add_by_unique_id",
                    {"id": ai_bus_id, "uniqueId": uid, "type": ptype, "position": 0, "enabled": True},
                )
            elif pid:
                mcp_call(
                    mcp_url,
                    "plugin_add_by_plugin_id",
                    {"id": ai_bus_id, "pluginId": pid, "position": 0, "enabled": True},
                )
            jam_plug_idx = 0
            steps.append(f"Inserted '{plug.get('name', 'HypnoJam')}' ({ptype or 'plugin'}) on 'HypnoJam AI'")

    # Configure HypnoJam plugin: Wet Mix (idx 2)=1.0, Dry Mix (idx 3)=0.0, Input Source (idx 4)=0 (Main In)
    if jam_plug_idx is not None:
        for pidx, val in ((2, 1.0), (3, 0.0), (4, 0.0)):
            try:
                mcp_call(
                    mcp_url,
                    "plugin_set_parameter_by_index_value",
                    {"id": ai_bus_id, "pluginIndex": jam_plug_idx, "parameterIndex": pidx, "value": val},
                )
            except Exception:
                pass
        steps.append("Configured HypnoJam: Wet=100%, Dry=0% (zero double-monitoring), Input=Main In")

    # 4. Add 0 dB sends from source track(s) -> 'HypnoJam AI'
    sends_added = 0
    for sid in source_ids:
        if sid == ai_bus_id:
            continue
        try:
            mcp_call(
                mcp_url,
                "track_add_send",
                {"id": sid, "targetId": ai_bus_id, "db": 0.0, "enabled": True, "postFader": True},
            )
            sends_added += 1
        except Exception:
            pass
    if sends_added:
        steps.append(f"Routed {sends_added} post-fader 0 dB send(s) -> 'HypnoJam AI'")

    # 5. Create or reuse 'HypnoJam Rec' stereo audio track & connect HypnoJam AI outputs -> Rec inputs
    tracks = list_tracks(mcp_url)
    by_name = {t["name"]: t for t in tracks}
    if "HypnoJam Rec" in by_name:
        rec_id = str(by_name["HypnoJam Rec"]["id"])
        steps.append(f"Reused existing 'HypnoJam Rec' track (id {rec_id})")
    else:
        r = mcp_call(
            mcp_url,
            "tracks_add",
            {"type": "audio", "count": 1, "name": "HypnoJam Rec", "inputChannels": 2, "outputChannels": 2},
        )
        created = r.get("tracks") or r.get("created") or []
        if created:
            rec_id = str(created[0].get("id"))
        else:
            tracks = list_tracks(mcp_url)
            rec_id = str([t for t in tracks if t["name"] == "HypnoJam Rec"][-1]["id"])
        steps.append(f"Created stereo audio track 'HypnoJam Rec' (id {rec_id})")

    # Wire HypnoJam AI bus outputs -> HypnoJam Rec inputs
    try:
        bus_io = mcp_call(mcp_url, "track_get_io", {"track_id": ai_bus_id})
        out_ports = bus_io.get("output_ports") or bus_io.get("outputs") or []
        wired = 0
        for ch, port in enumerate(out_ports[:2]):
            pname = port if isinstance(port, str) else (port.get("name") or port.get("port"))
            if pname:
                mcp_call(
                    mcp_url,
                    "track_connect_input",
                    {"track_id": rec_id, "channel": ch, "port": pname, "exclusive": True},
                )
                wired += 1
        if wired:
            steps.append(f"Wired 'HypnoJam AI' stereo output ({wired} ch) -> 'HypnoJam Rec' input")
    except Exception as e:
        steps.append(f"Note: connect 'HypnoJam Rec' input from 'HypnoJam AI' manually ({e})")

    # Prevent double monitoring on Rec track (you already hear 'HypnoJam AI') and arm for recording
    try:
        mcp_call(mcp_url, "track_set_monitoring", {"track_id": rec_id, "mode": "disk"})
    except Exception:
        pass

    if arm_record:
        try:
            mcp_call(mcp_url, "track_set_rec_enable", {"id": rec_id, "value": True})
            steps.append("Armed 'HypnoJam Rec' for recording — press Record in your DAW to capture the jam!")
        except Exception as e:
            steps.append(f"Note: arm 'HypnoJam Rec' manually ({e})")

    return {
        "ok": True,
        "ai_bus_id": ai_bus_id,
        "rec_track_id": rec_id,
        "source_ids": source_ids,
        "steps": steps,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--daw-url", default="", help="Explicit HypnoMix engine MCP URL")
    ap.add_argument("--list-tracks", action="store_true")
    ap.add_argument("--setup", action="store_true")
    ap.add_argument("--source-track", default="new", help="Track ID, 'new', or 'all_music'")
    ap.add_argument("--no-arm", action="store_true")
    args = ap.parse_args()

    daw = discover_daw(args.daw_url)
    if not daw:
        print(json.dumps({"ok": False, "connected": False, "error": "HypnoMix DAW not detected on local ports."}))
        sys.exit(0)

    try:
        if args.list_tracks:
            tracks = list_tracks(daw["mcp_url"])
            simple = [
                {"id": str(t["id"]), "name": t.get("name", ""), "type": t.get("type", "")}
                for t in tracks
                if t.get("name") not in ("Master",)
            ]
            print(json.dumps({
                "ok": True,
                "connected": True,
                "session": daw["session"],
                "studio_port": daw["studio_port"],
                "tracks": simple,
            }))
            return
        if args.setup:
            res = run_setup(daw["mcp_url"], args.source_track, arm_record=not args.no_arm)
            res["connected"] = True
            res["session"] = daw["session"]
            print(json.dumps(res))
            return
    except Exception as e:
        print(json.dumps({"ok": False, "connected": True, "error": str(e)}))
        sys.exit(0)


if __name__ == "__main__":
    main()
