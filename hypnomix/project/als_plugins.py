"""Third-party plug-ins carried from a Live set into a HypnoMix Studio session by `als2ardour`.

A VST3 (`PluginDevice` with a `Vst3PluginInfo`) or AU (`AuPluginDevice`) that is INSTALLED on this machine is written as
the same plug-in on the same route at the same place in the chain, with its saved state, so it loads as it was. The
engine identifies a plug-in by its unique id and keeps its state in the plug-in's own node under the Processor:

    VST3  <Processor type="vst3" unique-id="<32 hex class id>" ...>
            <vst3 ...><chunk>base64</chunk></vst3>
          where the chunk is the .vstpreset container `VST3PI::save_state` writes (header "VST3", int32 1, the class id
          as 32 ASCII hex characters, the int64 offset of the chunk list; then a "Comp" chunk (the component state, Live's
          ProcessorState), a "Cont" chunk (the controller state, Live's ControllerState, when it has one), then "List",
          the int32 count and per chunk: 4-byte id, int64 offset, int64 size; all little-endian).
    AU    <Processor type="audiounit" unique-id="<type>-<subtype>-<manufacturer>" ...>
            <audiounit ...><plist version="1.0">...</plist></audiounit>
          where the plist is the AU's class-info property list (Live's AuPreset Buffer is exactly that XML plist).

A plug-in whose set holds no saved state (Live loads it at its defaults) is written without state. Never guessed: a
plug-in that is not installed here, whose saved state cannot be read, or whose format the engine does not
load (VST2) stays in the report's "rebuild by hand" list with the reason. A device switched off in Live comes across
inactive. Parameter automation is not carried (the saved state is).
"""
import base64
import functools
import json
import os
import plistlib
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.project import als_devices as AD

AU_DIRS = ["/Library/Audio/Plug-Ins/Components", "~/Library/Audio/Plug-Ins/Components",
           "/System/Library/Components"]
if sys.platform == "win32":
    VST3_DIRS = [
        str(Path(os.environ.get("CommonProgramFiles", r"C:\Program Files\Common Files")) / "VST3"),
        str(Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")) / "Programs" / "Common" / "VST3"),
    ]
else:
    VST3_DIRS = ["/Library/Audio/Plug-Ins/VST3", "~/Library/Audio/Plug-Ins/VST3"]


class PluginPlan(AD.Plan):
    """One third-party plug-in to write: format (VST3 | AU), the engine's unique id, the state to restore."""

    def __init__(self, name, fmt, unique_id, state, active=True, instrument=False, state_bytes=0):
        super().__init__(name, {}, active)
        self.fmt, self.unique_id, self.state = fmt, unique_id, state
        self.instrument, self.state_bytes = instrument, state_bytes


# ---------------------------------------------------------------- what is installed
def _dirs(dirs):
    return [Path(os.path.expanduser(d)) for d in dirs]


@functools.lru_cache(maxsize=None)
def _au_index(dirs=tuple(AU_DIRS)):
    out = {}
    for base in _dirs(dirs):
        try:
            comps = sorted(base.glob("*.component"))
        except OSError:
            continue
        for c in comps:
            try:
                info = plistlib.loads((c / "Contents" / "Info.plist").read_bytes())
            except Exception:
                continue
            for ac in info.get("AudioComponents") or []:
                key = (str(ac.get("type", "")), str(ac.get("subtype", "")), str(ac.get("manufacturer", "")))
                out.setdefault(key, str(c))
    return out


@functools.lru_cache(maxsize=None)
def _vst3_index(dirs=tuple(VST3_DIRS)):
    """({class id: bundle}, {bundle name: bundle}) from the bundles' moduleinfo.json."""
    by_cid, by_name = {}, {}
    for base in _dirs(dirs):
        try:
            bundles = sorted(base.rglob("*.vst3"))
        except OSError:
            continue
        for b in bundles:
            by_name.setdefault(b.stem, str(b))
            for rel in ("Contents/moduleinfo.json", "Contents/Resources/moduleinfo.json"):
                try:
                    mi = json.loads((b / rel).read_text(encoding="utf-8", errors="replace"))
                except Exception:
                    continue
                for c in mi.get("Classes") or []:
                    cid = str(c.get("CID", "")).upper()
                    if cid:
                        by_cid.setdefault(cid, str(b))
                break
    return by_cid, by_name


@functools.lru_cache(maxsize=None)
def _au_by_name(dirs=tuple(AU_DIRS)):
    """{lower_name: (codes_dict, uid_str, is_instrument)} for installed macOS AU components."""
    out = {}
    for base in _dirs(dirs):
        try:
            comps = sorted(base.glob("*.component"))
        except OSError:
            continue
        for c in comps:
            try:
                info = plistlib.loads((c / "Contents" / "Info.plist").read_bytes())
            except Exception:
                continue
            for ac in info.get("AudioComponents") or []:
                t = str(ac.get("type", ""))
                s = str(ac.get("subtype", ""))
                m = str(ac.get("manufacturer", ""))
                if not (len(t) == 4 and len(s) == 4 and len(m) == 4):
                    continue
                codes = {"type": t, "subtype": s, "manufacturer": m}
                uid = f"{t}-{s}-{m}"
                val = (codes, uid, t == "aumu")
                ac_name = str(ac.get("name") or "").strip()
                keys = [c.stem.strip().lower()]
                if ac_name:
                    keys.append(ac_name.lower())
                    if ": " in ac_name:
                        keys.append(ac_name.split(": ", 1)[1].strip().lower())
                for k in keys:
                    if k:
                        out.setdefault(k, val)
    return out


def _au_twin_for_name(name):
    """Return (codes, uid, is_instrument) for an installed AU twin matching `name`, else None."""
    if not name:
        return None
    hit = _au_by_name().get(name.strip().lower())
    if hit and au_installed(hit[0]):
        return hit
    return None


def _vst3_twin_for_name(name):
    """Return VST3 class id for an installed VST3 twin matching `name`, else None."""
    cid = _vst3_cid_for_name(name)
    if cid and vst3_installed(cid, name):
        return cid
    return None


_JUCE_PRIVATE_DATA_TRAILER = (
    b"JUCEPrivateData\x00\x01\x01Bypass\x00\x01\x01\x03\x00"
    b"\x1d\x00\x00\x00\x00\x00\x00\x00JUCEPrivateData"
)


def _vst3_state_from_au_raw(fb_cid, raw):
    """Extract JUCE VST3 processor state from an AU plist buffer when present.
    Appends JUCE VST3's `JUCEPrivateData` trailer when absent so JUCE VST3 plug-ins (e.g. Equator2)
    accept the converted AU chunk instead of rejecting it and resetting to a blank init state."""
    if not raw:
        return None, 0
    try:
        pl_obj = plistlib.loads(raw)
        jstate = pl_obj.get("jucePluginState") if isinstance(pl_obj, dict) else None
        if isinstance(jstate, (bytes, bytearray)) and len(jstate) > 0:
            raw_bytes = bytes(jstate)
            if not raw_bytes.endswith(b"JUCEPrivateData"):
                raw_bytes = raw_bytes + _JUCE_PRIVATE_DATA_TRAILER
            return vst3_chunk(fb_cid, raw_bytes), len(raw_bytes)
    except Exception:
        pass
    return None, 0


def _read_au_preset_ref(au, als_path=None):
    """When `<AuPreset><Buffer />` is empty, try loading the referenced `.aupreset` file from
    `<PresetRef><FilePresetRef><FileRef>` (e.g. iZotope Ozone 12 / Nectar 5)."""
    fref = au.find("./Preset/AuPreset/PresetRef/FilePresetRef/FileRef")
    if fref is None:
        return b"", None
    cands = []
    abs_p = AD._v(fref, "./Path") or ""
    if abs_p:
        cands.append(Path(abs_p))
    rel_p = AD._v(fref, "./RelativePath") or ""
    if rel_p and als_path is not None:
        cands.append((Path(als_path).parent / rel_p).resolve())
    for p in cands:
        try:
            if p.is_file() and p.stat().st_size > 0:
                return p.read_bytes(), p
        except OSError:
            continue
    return b"", None


def au_installed(codes):
    """The component's path when an AU with these type / subtype / manufacturer codes is installed, else None."""
    return _au_index().get((codes["type"], codes["subtype"], codes["manufacturer"]))


_MAC_VST3_CACHES = ["~/Library/Caches/Hypnomix9", "~/Library/Caches/Ardour9", "~/Library/Caches/Ardour8"]
if sys.platform == "win32":
    _local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    VST3_CACHES = [str(Path(_local) / Path(p).name) for p in _MAC_VST3_CACHES]
else:
    VST3_CACHES = _MAC_VST3_CACHES


@functools.lru_cache(maxsize=None)
def _vst3_scanned(dirs=tuple(VST3_CACHES)):
    """{class id: bundle} from the engine's own VST3 scan cache (`<cache>/vst-*/*.v3i`): it covers bundles
    that ship no moduleinfo.json, once HypnoMix Studio has scanned them."""
    out = {}
    for base in _dirs(dirs):
        for f in sorted(base.glob("vst-*/*.v3i")):
            try:
                root = ET.parse(f).getroot()
            except Exception:
                continue
            for i in root.iter("VST3Info"):
                cid = (i.get("uid") or "").upper()
                if cid and root.get("bundle"):
                    out.setdefault(cid, root.get("bundle"))
    return out


@functools.lru_cache(maxsize=None)
def _au_scanned(dirs=tuple(VST3_CACHES)):
    """Set of AU unique-ids (`<type>-<subtype>-<manufacturer>`) present in the engine's AUv2 scan cache."""
    out = set()
    for base in _dirs(dirs):
        for f in sorted(base.glob("auv2-*/*.a2i")):
            try:
                root = ET.parse(f).getroot()
            except Exception:
                continue
            for i in root.iter("AUv2Info"):
                uid = i.get("id")
                if uid:
                    out.add(uid)
    return frozenset(out)


def _vst3_cid_for_name(name):
    """Find a VST3 class id by plugin name (from moduleinfo.json or the engine's VST3 cache), else None."""
    if not name:
        return None
    want = name.strip().lower()
    by_cid, by_name = _vst3_index()
    for bname, bpath in by_name.items():
        if bname.strip().lower() == want:
            for cid, p in by_cid.items():
                if p == bpath:
                    return cid
            for cid, p in _vst3_scanned().items():
                if p == bpath or Path(p).stem.strip().lower() == want:
                    return cid
    for cid, p in _vst3_scanned().items():
        if Path(p).stem.strip().lower() == want:
            return cid
    return None


@functools.lru_cache(maxsize=None)
def _vst3_unindexed(dirs=tuple(VST3_DIRS)):
    """Installed bundles with no moduleinfo.json (their class ids cannot be read without loading them)."""
    out = []
    for base in _dirs(dirs):
        try:
            bundles = sorted(base.rglob("*.vst3"))
        except OSError:
            continue
        out += [str(b) for b in bundles if not any((b / r).is_file() for r in
                ("Contents/moduleinfo.json", "Contents/Resources/moduleinfo.json"))]
    return tuple(out)


def vst3_installed(cid, name):
    """(bundle path, how it was matched) when a VST3 with this class id is installed, else None.
    The id is matched against the bundles' moduleinfo.json, then the engine's scan cache. Many bundles ship no
    moduleinfo.json and may not be scanned yet: when any such bundle is installed the plug-in is carried
    unverified (path None); the engine finds it by class id when the session opens, or keeps it as a stub."""
    by_cid, by_name = _vst3_index()
    if cid and cid in by_cid:
        return by_cid[cid], "class id"
    hit = _vst3_scanned().get(cid) if cid else None
    if hit:
        return hit, "engine scan"
    if cid and _vst3_unindexed():
        return None, "unverified"
    return None


# ---------------------------------------------------------------- the saved state
def _hex(el):
    txt = re.sub(r"\s", "", el.text or "") if el is not None else ""
    try:
        return bytes.fromhex(txt) if txt else b""
    except ValueError:
        return b""


def vst3_chunk(cid, component, controller=b""):
    """The engine's saved VST3 state (`VST3PI::save_state`), as bytes."""
    head = 4 + 4 + 32 + 8
    body = bytearray()
    entries = []
    for cid4, data in ((b"Comp", component), (b"Cont", controller)):
        if data:
            entries.append((cid4, head + len(body), len(data)))
            body += data
    lst = head + len(body)
    out = bytearray(b"VST3" + struct.pack("<i", 1) + cid.encode("ascii") + struct.pack("<q", lst) + bytes(body))
    out += b"List" + struct.pack("<i", len(entries))
    for cid4, off, size in entries:
        out += cid4 + struct.pack("<qq", off, size)
    return bytes(out)


def _squeeze(el):
    """No whitespace between a plist's container elements (the engine's reader keeps it as child nodes)."""
    if len(el):
        el.text = None
        for c in el:
            c.tail = None
            _squeeze(c)


def au_plist(raw):
    """The AU's saved class-info property list as an XML element (`plist`), or None when it is not one."""
    try:
        if raw[:6] == b"bplist":                       # a binary plist: write it as the XML the engine stores
            raw = plistlib.dumps(plistlib.loads(raw), fmt=plistlib.FMT_XML)
        txt = re.sub(rb"<!DOCTYPE[^>]*>", b"", raw, count=1)
        el = ET.fromstring(txt)
    except Exception:
        return None
    if el.tag != "plist" or len(el) != 1 or el[0].tag != "dict":
        return None
    _squeeze(el)
    return el


# ---------------------------------------------------------------- the plan
def _fourcc(v):
    try:
        return struct.pack(">I", int(v) & 0xFFFFFFFF).decode("mac_roman")
    except Exception:
        return ""


def _class_id(v3, pre):
    u = v3.find("./Uid")
    if u is None and pre is not None:
        u = pre.find("./Uid")
    if u is None:
        return None
    try:
        f = [int(AD._v(u, f"./Fields.{i}", 0)) & 0xFFFFFFFF for i in range(4)]
    except (TypeError, ValueError):
        return None
    return "".join(f"{x:08X}" for x in f)


def _automated(d, automated):
    names = []
    for p in d.findall("./ParameterList/PluginFloatParameter"):
        if AD._aid(p, "ParameterValue") in automated:
            names.append(AD._v(p, "./ParameterName") or "?")
    return names


def plan(d, automated=(), als_path=None):
    """A PluginDevice / AuPluginDevice -> (PluginPlan or None, summary, notes). None = not carried, notes say why."""
    on = AD._on(d)
    pre_notes = []
    if d.tag == "AuPluginDevice":
        au = d.find("./PluginDesc/AuPluginInfo")
        if au is None:
            return None, "", ["its AU description is missing from the set"]
        name = AD._v(au, "./Name") or "?"
        codes = {"type": _fourcc(AD._v(au, "./ComponentType", 0)), "subtype": _fourcc(AD._v(au, "./ComponentSubType", 0)),
                 "manufacturer": _fourcc(AD._v(au, "./ComponentManufacturer", 0))}
        if not all(len(c) == 4 for c in codes.values()):
            return None, "", ["its AU type, subtype or manufacturer code is unreadable"]
        uid = f"{codes['type']}-{codes['subtype']}-{codes['manufacturer']}"
        path = au_installed(codes)
        raw = _hex(au.find("./Preset/AuPreset/Buffer"))
        if not raw:
            ref_raw, ref_path = _read_au_preset_ref(au, als_path=als_path)
            if ref_raw:
                raw = ref_raw
                pre_notes.append(f"loaded AU state from referenced preset file ({ref_path.name})")
        if not path:
            fb_cid = _vst3_twin_for_name(name)
            if fb_cid:
                fb_state, fb_bytes = _vst3_state_from_au_raw(fb_cid, raw)
                p = PluginPlan(name, "VST3", fb_cid, fb_state, on, codes["type"] == "aumu", fb_bytes)
                fmt = "VST3"
                how = f"with carried JUCE patch ({fb_bytes} bytes)" if fb_bytes else "at defaults"
                pre_notes.append(f"{name} (AU {uid}) is not installed on this computer; loaded the installed VST3 twin {how}")
            else:
                return None, "", [f"{name} (AU {uid}) is not installed on this computer"]
        else:
            pl = au_plist(raw) if raw else None
            if raw and pl is None:
                return None, "", [f"{name}: its saved state is not a property list the engine can load"]
            scanned_au = _au_scanned()
            if scanned_au and uid not in scanned_au:
                fb_cid = _vst3_twin_for_name(name)
                if fb_cid:
                    fb_state, fb_bytes = _vst3_state_from_au_raw(fb_cid, raw)
                    p = PluginPlan(name, "VST3", fb_cid, fb_state, on, codes["type"] == "aumu", fb_bytes)
                    fmt = "VST3"
                    how = f"with carried JUCE patch ({fb_bytes} bytes)" if fb_bytes else "at defaults"
                    pre_notes.append(f"{name} (AU {uid}) is not in HypnoMix Studio's AU scan cache; loaded the installed VST3 twin {how}")
                else:
                    p = PluginPlan(name, "AU", uid, pl, on, codes["type"] == "aumu", len(raw))
                    fmt = "AU"
            else:
                p = PluginPlan(name, "AU", uid, pl, on, codes["type"] == "aumu", len(raw))
                fmt = "AU"
    else:
        v3 = d.find("./PluginDesc/Vst3PluginInfo")
        if v3 is None:
            v2 = d.find("./PluginDesc/VstPluginInfo")
            n = AD._v(v2, "./PlugName") or "?"
            v2_inst = AD._v(v2, "./Category") == "2" or AD._v(v2, "./IsInstrument") == "true"
            fb_cid = _vst3_twin_for_name(n)
            if fb_cid:
                p = PluginPlan(n, "VST3", fb_cid, None, on, v2_inst, 0)
                fmt = "VST3"
                pre_notes = [f"{n} (VST2) loaded via the installed VST3 twin ({fb_cid}) at defaults"]
            else:
                au_hit = _au_twin_for_name(n)
                if au_hit:
                    _, au_uid, au_inst = au_hit
                    p = PluginPlan(n, "AU", au_uid, None, on, v2_inst or au_inst, 0)
                    fmt = "AU"
                    pre_notes = [f"{n} (VST2) loaded via the installed AU twin ({au_uid}) at defaults"]
                else:
                    return None, "", [f"{n} is a VST2 plug-in: HypnoMix Studio loads VST3 and AU only"]
        else:
            name = AD._v(v3, "./Name") or "?"
            pre = v3.find("./Preset/Vst3Preset")
            cid = _class_id(v3, pre)
            if not cid:
                return None, "", [f"{name}: its VST3 class id is unreadable"]
            comp = _hex(pre.find("./ProcessorState")) if pre is not None else b""
            cont = _hex(pre.find("./ControllerState")) if pre is not None else b""
            is_inst = AD._v(v3, "./DeviceType") == "1"
            found = vst3_installed(cid, name)
            if not found:
                fb_cid = _vst3_twin_for_name(name)
                if fb_cid:
                    chunk = vst3_chunk(fb_cid, comp, cont) if comp else None
                    p = PluginPlan(name, "VST3", fb_cid, chunk, on, is_inst, len(comp) + len(cont))
                    fmt = "VST3"
                    pre_notes = [f"{name} (VST3 {cid}) was not matched by class id; loaded the installed VST3 twin ({fb_cid})"]
                else:
                    au_hit = _au_twin_for_name(name)
                    if au_hit:
                        _, au_uid, au_inst = au_hit
                        p = PluginPlan(name, "AU", au_uid, None, on, is_inst or au_inst, 0)
                        fmt = "AU"
                        pre_notes = [f"{name} (VST3 {cid}) is not installed; loaded the installed AU twin ({au_uid}) at defaults"]
                    else:
                        return None, "", [f"{name} (VST3 {cid}) is not installed on this computer"]
            else:
                pre_notes = ([f"no installed bundle lists class id {cid} (some ship no moduleinfo.json and HypnoMix Studio "
                              "has not scanned them yet): carried anyway; if it is missing, the session keeps it as a "
                              "stub with its state"] if found[1] == "unverified" else [])
                chunk = vst3_chunk(cid, comp, cont) if comp else None
                p = PluginPlan(name, "VST3", cid, chunk, on, is_inst, len(comp) + len(cont))
                fmt = "VST3"
    notes = pre_notes
    if not p.state_bytes:
        notes.append("the set holds no saved state (Live loads it at its defaults): it loads at its defaults here too")
    if not on:
        notes.append("switched off in Live: carried switched off")
    auto = _automated(d, set(automated or ()))
    if AD._aid(d, "On") in set(automated or ()):
        auto.append("On")
    if auto:
        notes.append(f"its automation ({', '.join(auto[:6])}{', ...' if len(auto) > 6 else ''}) is not carried: "
                     "the plug-in keeps the device's saved state")
    return p, f"{fmt}, " + (f"{p.state_bytes} state bytes" if p.state_bytes else "no saved state, defaults"), notes


# ---------------------------------------------------------------- the session XML
def write(rt, p, ids):
    """The plug-in as a session Processor under route element `rt` (appended)."""
    el = ET.SubElement(rt, "Processor", {
        "id": str(ids()), "name": p.name, "active": "1" if p.active else "0", "user-latency": "0",
        "use-user-latency": "0", "type": "vst3" if p.fmt == "VST3" else "audiounit", "unique-id": p.unique_id,
        "count": "1", "custom": "0"})
    node = ET.SubElement(el, "vst3" if p.fmt == "VST3" else "audiounit",
                         {"last-preset-uri": "", "last-preset-label": "", "parameter-changed-since-last-preset": "0"})
    if p.state is None:
        pass
    elif p.fmt == "VST3":
        ET.SubElement(node, "chunk").text = base64.b64encode(p.state).decode("ascii")
    else:
        node.append(p.state)
    return el
