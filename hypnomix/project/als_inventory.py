"""Read-only inventory of every device and plug-in parameter in an Ableton Live set (.als).

    hypnomix inventory SET.als [--json OUT] [--md OUT]

Reads the Live set without changing it and lists every track (audio, MIDI, group, return, Main)
with its device chain in order:

  stock devices   every parameter's Manual value, automation target id and whether an envelope exists
  racks           each branch's chain recursively, plus the 16 MacroControls, names, values and mappings
  plug-ins        format (VST2 / VST3 / AU), name, vendor, VST3 class id (32-hex), AU four-char codes,
                  plain XML PluginFloatParameters, and opaque state blobs as {readable: false, bytes, sha256}
  Max for Live    device name, patch file, and any plain parameters Live stored

Outputs JSON (--json OUT) and/or a Markdown report (--md OUT). With neither flag, prints the Markdown
report to stdout.
"""
import argparse
import hashlib
import json
import math
import re
import struct
import sys
from pathlib import Path

from hypnomix.core import atomic
from hypnomix.project import als2ardour as A
from hypnomix.project import als_devices as AD

CARRIED_STOCK = {"Eq8", "GlueCompressor", "Saturator"}
UNSET_PARAM = -1e30
TRACK_KINDS = {
    "AudioTrack": "audio",
    "MidiTrack": "midi",
    "GroupTrack": "group",
    "ReturnTrack": "return",
    "MainTrack": "main",
    "MasterTrack": "main",
}


def _hexbuf(el):
    txt = re.sub(r"\s", "", el.text or "") if el is not None else ""
    if not txt:
        return b""
    try:
        return bytes.fromhex(txt)
    except ValueError:
        return b""


def _fourcc(val):
    try:
        return struct.pack(">I", int(val) & 0xFFFFFFFF).decode("mac_roman")
    except Exception:
        return ""


def _u32(raw):
    """A saved 32-bit field as an unsigned int, or None when the set holds something else (a damaged value)."""
    try:
        return int(raw) & 0xFFFFFFFF
    except (TypeError, ValueError):
        return None


def _parse_value(raw):
    if raw is None:
        return None
    low = str(raw).lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        x = float(raw)
        if math.isfinite(x):
            return x
    except (TypeError, ValueError):
        pass
    return str(raw)


def _automated_ids(track_el):
    """Set of PointeeId strings that have at least one automation event on this track."""
    ids = set()
    if track_el is None:
        return ids
    for env in track_el.findall("./AutomationEnvelopes/Envelopes/AutomationEnvelope"):
        pid = AD._v(env, "./EnvelopeTarget/PointeeId")
        if pid and A.events(env):
            ids.add(pid)
    return ids


def _state_summary(raw):
    return {
        "readable": False,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest() if raw else None,
    }


def _collect_plain_params(el, automated_ids, prefix="", skip_tags=()):
    """Walk an XML subtree and collect every parameter element that has a direct <Manual Value='...'/> child."""
    out = []
    for child in list(el):
        if child.tag in skip_tags:
            continue
        if child.tag.startswith("MacroControls.") or child.tag.startswith("MacroDisplayNames."):
            continue
        path = f"{prefix}.{child.tag}" if prefix else child.tag
        manual = child.find("./Manual")
        if manual is not None and manual.get("Value") is not None:
            tid = AD._aid(el, child.tag)
            out.append({
                "name": path,
                "value": _parse_value(manual.get("Value")),
                "automated": bool(tid and tid in automated_ids),
                "target_id": tid,
            })
        else:
            out.extend(_collect_plain_params(child, automated_ids, prefix=path, skip_tags=skip_tags))
    return out


def _plugin_params(d, automated_ids):
    """Plain XML PluginFloatParameters saved by Live on a third-party plug-in device."""
    out = []
    pl = d.find("./ParameterList")
    if pl is None:
        return out
    for p in list(pl):
        if p.tag != "PluginFloatParameter":
            continue
        nm = AD._v(p, "./ParameterName")
        raw_val = AD._v(p, "./ParameterValue/Manual")
        if not nm or raw_val is None:
            continue
        try:
            x = float(raw_val)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(x) or abs(x - UNSET_PARAM) <= 1e-9:
            continue
        tid = AD._aid(p, "ParameterValue")
        out.append({
            "name": nm,
            "value": x,
            "automated": bool(tid and tid in automated_ids),
            "target_id": tid,
        })
    return out


def _read_plugin(d, automated_ids):
    params = _plugin_params(d, automated_ids)
    if d.tag == "PluginDevice":
        v3 = d.find("./PluginDesc/Vst3PluginInfo")
        if v3 is not None:
            pre = v3.find("./Preset/Vst3Preset")
            u = v3.find("./Uid")
            if u is None and pre is not None:
                u = pre.find("./Uid")
            vst3_id = None
            if u is not None:
                fields = [_u32(AD._v(u, f"./Fields.{i}", 0)) for i in range(4)]
                if None not in fields:                       # a damaged field: no class id, never a guessed one
                    vst3_id = "".join(f"{x:08X}" for x in fields)
            proc = _hexbuf(pre.find("./ProcessorState")) if pre is not None else b""
            return {
                "format": "VST3",
                "name": AD._v(v3, "./Name") or "?",
                "vendor": AD._v(v3, "./Vendor") or AD._v(v3, "./Manufacturer") or "",
                "vst3_class_id": vst3_id,
                "au": None,
                "params": params,
                "state": _state_summary(proc),
            }
        v2 = d.find("./PluginDesc/VstPluginInfo")
        buf = _hexbuf(v2.find("./Preset/VstPreset/Buffer")) if v2 is not None else b""
        return {
            "format": "VST2",
            "name": (AD._v(v2, "./PlugName") if v2 is not None else None) or "?",
            "vendor": (AD._v(v2, "./Vendor") or AD._v(v2, "./Manufacturer") or "") if v2 is not None else "",
            "vst3_class_id": None,
            "au": None,
            "params": params,
            "state": _state_summary(buf),
        }
    au = d.find("./PluginDesc/AuPluginInfo")
    buf = _hexbuf(au.find("./Preset/AuPreset/Buffer")) if au is not None else b""
    codes = None
    if au is not None:
        codes = {
            "type": _fourcc(AD._v(au, "./ComponentType", 0)),
            "subtype": _fourcc(AD._v(au, "./ComponentSubType", 0)),
            "manufacturer": _fourcc(AD._v(au, "./ComponentManufacturer", 0)),
        }
    return {
        "format": "AU",
        "name": (AD._v(au, "./Name") if au is not None else None) or "?",
        "vendor": (AD._v(au, "./Manufacturer") if au is not None else None) or "",
        "vst3_class_id": None,
        "au": codes,
        "params": params,
        "state": _state_summary(buf),
    }


def _branch_devices(branch_el):
    """Find the Devices element inside a rack branch."""
    for path in (
        "./DeviceChain/AudioToAudioDeviceChain/Devices",
        "./DeviceChain/MidiToAudioDeviceChain/Devices",
        "./DeviceChain/MidiToMidiDeviceChain/Devices",
        "./DeviceChain/Devices",
    ):
        devs = branch_el.find(path)
        if devs is not None:
            return list(devs)
    return []


def _collect_macro_mappings(rack_el):
    """Collect macro mappings keyed by macro index (0..15) from rack branches and rack-level MacroMappings."""
    by_idx = {i: [] for i in range(16)}

    def _add(idx, entry):
        if isinstance(idx, int) and 0 <= idx < 16:
            by_idx[idx].append(entry)

    # 1. Rack-level <MacroMappings><MacroMapping .../>
    for mm in rack_el.findall("./MacroMappings/MacroMapping"):
        raw_i = AD._v(mm, "./MacroIndex") or mm.get("MacroIndex")
        try:
            idx = int(raw_i)
        except (TypeError, ValueError):
            continue
        entry = {
            "device": AD._v(mm, "./Device") or mm.get("Device") or "",
            "param": AD._v(mm, "./Parameter") or mm.get("Parameter") or "",
        }
        lo = AD._v(mm, "./Min")
        hi = AD._v(mm, "./Max")
        if lo is not None:
            entry["min"] = _parse_value(lo)
        if hi is not None:
            entry["max"] = _parse_value(hi)
        _add(idx, entry)

    # 2. Parameter-level <MacroMapping> or <MappedToMacro Value="i"/> inside branches
    branches = rack_el.find("./Branches")
    if branches is not None:
        for branch in list(branches):
            for dev in _branch_devices(branch):
                dev_name = AD._v(dev, "./UserName") or A.DEVICE_NAMES.get(dev.tag, dev.tag)
                for el in dev.iter():
                    mm = el.find("./MacroMapping")
                    if mm is not None:
                        raw_i = AD._v(mm, "./MacroIndex") or mm.get("MacroIndex")
                        try:
                            idx = int(raw_i)
                        except (TypeError, ValueError):
                            idx = None
                        if idx is not None:
                            entry = {"device": dev_name, "param": el.tag}
                            lo = AD._v(mm, "./Min") or AD._v(el, "./MidiControllerRange/Min")
                            hi = AD._v(mm, "./Max") or AD._v(el, "./MidiControllerRange/Max")
                            if lo is not None:
                                entry["min"] = _parse_value(lo)
                            if hi is not None:
                                entry["max"] = _parse_value(hi)
                            _add(idx, entry)
                    mtm = AD._v(el, "./MappedToMacro")
                    if mtm is not None:
                        try:
                            idx = int(mtm)
                        except (TypeError, ValueError):
                            idx = None
                        if idx is not None:
                            entry = {"device": dev_name, "param": el.tag}
                            lo = AD._v(el, "./MidiControllerRange/Min")
                            hi = AD._v(el, "./MidiControllerRange/Max")
                            if lo is not None:
                                entry["min"] = _parse_value(lo)
                            if hi is not None:
                                entry["max"] = _parse_value(hi)
                            _add(idx, entry)
    return by_idx


def _read_device(d, automated_ids):
    on = AD._on(d, "On", True)
    user = AD._v(d, "./UserName") or ""

    if d.tag in ("PluginDevice", "AuPluginDevice"):
        plug = _read_plugin(d, automated_ids)
        return {
            "kind": "plugin",
            "class": d.tag,
            "name": user or plug["name"],
            "on": on,
            "params": list(plug["params"]),
            "plugin": plug,
            "chains": [],
            "macros": [],
        }

    if d.tag.endswith("GroupDevice"):
        chains = []
        branches = d.find("./Branches")
        if branches is not None:
            for idx, branch in enumerate(list(branches)):
                bname = AD._v(branch, "./Name") or f"Chain {idx + 1}"
                bdevs = [_read_device(bd, automated_ids) for bd in _branch_devices(branch)]
                chains.append({"name": bname, "devices": bdevs})

        mappings = _collect_macro_mappings(d)
        macros = []
        for i in range(16):
            m = d.find(f"./MacroControls.{i}")
            mname = AD._v(d, f"./MacroDisplayNames.{i}") or f"Macro {i + 1}"
            val = AD._man(d, f"MacroControls.{i}", 0.0) if m is not None else 0.0
            tid = AD._aid(d, f"MacroControls.{i}") if m is not None else None
            macros.append({
                "index": i,
                "name": mname,
                "value": val,
                "automated": bool(tid and tid in automated_ids),
                "target_id": tid,
                "mappings": mappings.get(i, []),
            })
        return {
            "kind": "rack",
            "class": d.tag,
            "name": user or A.DEVICE_NAMES.get(d.tag, d.tag),
            "on": on,
            "params": [],
            "plugin": None,
            "chains": chains,
            "macros": macros,
        }

    if d.tag.startswith("MxDevice"):
        patch = AD._v(d, ".//PatchSlot//Path") or AD._v(d, ".//PatchSlot//RelativePath") or ""
        name = user or (Path(patch).stem if patch else "Max for Live device")
        params = _collect_plain_params(d, automated_ids, skip_tags=("On", "PatchSlot", "UserName"))
        return {
            "kind": "m4l",
            "class": d.tag,
            "name": name,
            "patch_file": patch,
            "on": on,
            "params": params,
            "plugin": None,
            "chains": [],
            "macros": [],
        }

    # Stock Live device
    params = _collect_plain_params(d, automated_ids, skip_tags=("On", "UserName"))
    return {
        "kind": "stock",
        "class": d.tag,
        "name": user or A.DEVICE_NAMES.get(d.tag, d.tag),
        "on": on,
        "params": params,
        "plugin": None,
        "chains": [],
        "macros": [],
    }


def inventory_root(root):
    """Build the device inventory dict from a parsed Live set XML root."""
    tracks = []
    tracks_el = root.find("./LiveSet/Tracks")
    for idx, t in enumerate(list(tracks_el) if tracks_el is not None else []):
        kind = TRACK_KINDS.get(t.tag)
        if kind is None:
            continue
        name = AD._v(t, "./Name/EffectiveName") or f"Track {idx + 1}"
        auto_ids = _automated_ids(t)
        chain = t.find("./DeviceChain/DeviceChain/Devices")
        devs = [_read_device(d, auto_ids) for d in (list(chain) if chain is not None else [])]
        tracks.append({"name": name, "kind": kind, "devices": devs})

    main = root.find("./LiveSet/MainTrack")
    if main is None:
        main = root.find("./LiveSet/MasterTrack")
    if main is not None:
        auto_ids = _automated_ids(main)
        chain = main.find("./DeviceChain/DeviceChain/Devices")
        devs = [_read_device(d, auto_ids) for d in (list(chain) if chain is not None else [])]
        tracks.append({"name": "Main", "kind": "main", "devices": devs})

    return {"tracks": tracks}


def inventory_set(path):
    """Read a .als file (read-only) and return its device inventory dict."""
    root = A.load_xml(path)
    return inventory_root(root)


def count_devices(inv):
    """Count stock carried, stock not carried, plug-ins with readable params, and opaque plug-ins."""
    counts = {
        "stock_carried": 0,
        "stock_not_carried": 0,
        "plugins_readable": 0,
        "plugins_opaque": 0,
        "racks": 0,
        "m4l": 0,
    }

    def _walk(devs):
        for d in devs:
            k = d["kind"]
            if k == "stock":
                if d["class"] in CARRIED_STOCK:
                    counts["stock_carried"] += 1
                else:
                    counts["stock_not_carried"] += 1
            elif k == "plugin":
                plug = d.get("plugin") or {}
                if plug.get("params"):
                    counts["plugins_readable"] += 1
                else:
                    counts["plugins_opaque"] += 1
            elif k == "rack":
                counts["racks"] += 1
                for ch in d.get("chains") or []:
                    _walk(ch.get("devices") or [])
            elif k == "m4l":
                counts["m4l"] += 1

    for tr in inv.get("tracks") or []:
        _walk(tr.get("devices") or [])
    return counts


def _format_device_md(d, indent=0):
    pad = "  " * indent
    state_tag = "" if d.get("on", True) else " (off)"
    lines = [f"{pad}- **{d['name']}** (`{d['class']}`, {d['kind']}){state_tag}"]

    if d["kind"] == "plugin":
        plug = d.get("plugin") or {}
        meta = [plug.get("format") or "plug-in"]
        if plug.get("vendor"):
            meta.append(plug["vendor"])
        if plug.get("vst3_class_id"):
            meta.append(f"VST3 UID `{plug['vst3_class_id']}`")
        if plug.get("au"):
            au = plug["au"]
            meta.append(f"AU `{au['type']}/{au['subtype']}/{au['manufacturer']}`")
        lines.append(f"{pad}  - Plug-in: " + ", ".join(meta))
        st = plug.get("state") or {}
        if st.get("bytes"):
            lines.append(f"{pad}  - State blob: opaque ({st['bytes']} bytes, sha256 `{st['sha256']}`)")
        for p in plug.get("params") or []:
            auto = " [automated]" if p.get("automated") else ""
            lines.append(f"{pad}  - `{p['name']}` = {p['value']}{auto}")
    elif d["kind"] == "rack":
        mapped_macros = [m for m in (d.get("macros") or []) if m.get("mappings") or not m["name"].startswith("Macro ")]
        for m in mapped_macros:
            auto = " [automated]" if m.get("automated") else ""
            maps = ", ".join(f"{x['device']}.{x['param']}" for x in m.get("mappings") or [])
            map_str = f" -> {maps}" if maps else ""
            lines.append(f"{pad}  - Macro {m['index'] + 1} ({m['name']}): {m['value']}{auto}{map_str}")
        for ch in d.get("chains") or []:
            lines.append(f"{pad}  - Chain: **{ch['name']}**")
            for cd in ch.get("devices") or []:
                lines.extend(_format_device_md(cd, indent + 2))
    elif d["kind"] == "m4l":
        if d.get("patch_file"):
            lines.append(f"{pad}  - Patch: `{d['patch_file']}`")
        for p in d.get("params") or []:
            auto = " [automated]" if p.get("automated") else ""
            lines.append(f"{pad}  - `{p['name']}` = {p['value']}{auto}")
    else:
        for p in d.get("params") or []:
            auto = " [automated]" if p.get("automated") else ""
            lines.append(f"{pad}  - `{p['name']}` = {p['value']}{auto}")
    return lines


def format_markdown(inv, title=None):
    """Render the inventory dict as a Markdown report grouped by track with summary counts."""
    lines = [f"# Device inventory{': ' + title if title else ''}", ""]
    for tr in inv.get("tracks") or []:
        lines.append(f"## {tr['name']} ({tr['kind']})")
        lines.append("")
        if not tr.get("devices"):
            lines.append("_No devices._")
            lines.append("")
            continue
        for d in tr["devices"]:
            lines.extend(_format_device_md(d, indent=0))
        lines.append("")

    c = count_devices(inv)
    lines.extend([
        "## Summary counts",
        "",
        f"- Stock carried today: {c['stock_carried']}",
        f"- Stock not carried: {c['stock_not_carried']}",
        f"- Plug-ins with readable params: {c['plugins_readable']}",
        f"- Opaque plug-ins: {c['plugins_opaque']}",
    ])
    if c["racks"]:
        lines.append(f"- Racks: {c['racks']}")
    if c["m4l"]:
        lines.append(f"- Max for Live devices: {c['m4l']}")
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix inventory", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("set_path", metavar="SET.als", help="Live set (.als) to inspect (read-only)")
    ap.add_argument("--json", dest="json_out", metavar="OUT", help="Write JSON inventory to OUT (or - for stdout)")
    ap.add_argument("--md", dest="md_out", metavar="OUT", help="Write Markdown report to OUT (or - for stdout)")
    args = ap.parse_args(argv)

    p = Path(args.set_path)
    if not p.exists():
        print(f"Cannot read {p}: file not found.", file=sys.stderr)
        sys.exit(2)

    for out in (args.json_out, args.md_out):
        if out and out != "-" and Path(out).resolve() == p.resolve():
            print(f"{out}: that is the Live set itself; choose another output file.", file=sys.stderr)
            sys.exit(2)

    try:
        inv = inventory_set(p)
    except SystemExit as e:
        msg = str(e).strip() or f"Cannot read {p}: not a readable Live set."
        print(msg, file=sys.stderr)
        sys.exit(2)
    except RecursionError:
        print(f"Cannot read {p}: its racks are nested deeper than any real Live set.", file=sys.stderr)
        sys.exit(2)

    md_text = format_markdown(inv, title=p.name)
    json_text = json.dumps(inv, indent=2) + "\n"

    if not args.json_out and not args.md_out:
        sys.stdout.write(md_text)
        return

    for out, text in ((args.json_out, json_text), (args.md_out, md_text)):
        if not out:
            continue
        if out == "-":
            sys.stdout.write(text)
            continue
        try:
            atomic.write_text(Path(out), text)
        except OSError as e:
            print(f"Cannot write {out}: {e.strerror or e}.", file=sys.stderr)
            sys.exit(2)


if __name__ == "__main__":
    main()
