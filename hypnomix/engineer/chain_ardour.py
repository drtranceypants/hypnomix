"""`hypnomix chain --ardour`: the same mastering chain as in Live, built in the open HypnoMix Studio session over
MCP, from its own ACE plug-ins and the two HypnoMix Studio devices (all free, all built into HypnoMix Studio).

    Live device          HypnoMix Studio                      set by
    EQ Eight             ACE EQ                               low cut / high cut on its High Pass / Low Pass bands
                                                              (12 or 48 dB/oct, as EQ Eight's Low Cut 12 / 48; the
                                                              cut is Butterworth, Q 0.71), low shelf (L), up to 4
                                                              bells (1-4, width in octaves from Q), high shelf (H);
                                                              unused bands switched off. More than 4 bells: a second
                                                              ACE EQ. An older ACE EQ without the cut bands: the cuts
                                                              go on a separate ACE High/Low Pass Filter (said so)
    Glue Compressor      ACE Compressor (stereo)              threshold, ratio, attack, release, knee 6 dB (Knee 1:
                                                              ACE's knee is 6 x Knee dB wide); Range, Release Auto
                                                              and Dry/Wet on its Range, Auto Release and Mix when the
                                                              plan has them
    Utility              Hypnomix Utility                     Bass Mono + its frequency (Linkwitz-Riley side
                                                              high-pass, mid all-pass: the highs keep their image),
                                                              Width %
    Saturator            Hypnomix Saturator                   Drive, Curve, Output, Mix (Dry/Wet). Curves: Soft Sine,
                                                              Analog Clip, Digital Clip (as Hard Clip); the plan's
                                                              offline warmth is a tanh curve, which is Analog Clip.
                                                              Any other curve is not built and is listed. An older
                                                              HypnoMix Studio without it: left out and listed
    Limiter              Hypnomix Limiter                     Gain, Ceiling (true peak, 4x oversampled), Release

The chain goes on the master bus, before HypnoMix Main if it is there (Main measures what the chain makes),
otherwise just before the fader. Values are set in the plug-in's own units (Hz, dB, ms, %), clamped to the
control's range, so they read in HypnoMix Studio exactly as planned.

If a step fails part-way, the build is taken back out: the plug-ins this run added are removed again, and (with
--existing bypass, which is done only after the whole chain is built) yours are switched back on; the message says what
was undone and, if something could not be, exactly what is left to check. The plug-in tools are not part of the
session's undo history, so Edit > Undo is not how to take a chain out: remove it from the master strip. The plan table
shows only what was really built and set: a stage that could not be added reads "NOT BUILT", a control that could not be
set reads "NOT SET", a value the plug-in's range moved reads "CLAMPED" with planned -> set (for Gain, Ceiling, Threshold
and Makeup, which change the loudness, it also counts as NOT SET), and the command then exits with an error. A failed run leaves nothing
behind; an incomplete one leaves what it built (the table says what), to be removed from the master strip before running
again. A plug-in whose add was applied but whose answer was lost is found by its position, never its name.

The connection: HypnoMix Studio's MCP server (switched on in Preferences → Control Surfaces → MCPHttp) or hypnomix-engine, at $HYPNOMIX_MCP_URL or
http://127.0.0.1:4820/mcp. The address must be on this computer (http://127.0.0.1, localhost or [::1]): the client uses
no proxy, follows no redirect and refuses any other address (core/loopback.py). Tools used: session_get_info,
tracks_list, track_get_info, plugin_add_by_unique_id, plugin_list_available + plugin_add_by_plugin_id (the Lua filter),
plugin_get_description, plugin_set_parameter_by_control_value, plugin_set_enabled, plugin_remove.
"""
import http.client
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from hypnomix.core import loopback

from hypnomix.engineer.chain_reaper import q_to_octaves

URL = os.environ.get("HYPNOMIX_MCP_URL", "http://127.0.0.1:4820/mcp")

# (type, uniqueId or catalogue name, shown name)
HPF = ("lua", "ACE High/Low Pass Filter", "ACE High/Low Pass Filter")
AEQ = ("lv2", "urn:ardour:a-eq", "ACE EQ")
ACOMP = ("lv2", "urn:ardour:a-comp#stereo", "ACE Compressor (stereo)")
AEXP = ("lv2", "urn:ardour:a-exp#stereo", "ACE Expander (stereo)")
ADELAY = ("lv2", "urn:ardour:a-delay", "ACE Delay")
AREVERB = ("lv2", "urn:ardour:a-reverb", "ACE Reverb")
UTILITY = ("lv2", "urn:hypnomix:utility", "Hypnomix Utility")
LIMITER = ("lv2", "urn:hypnomix:limiter", "Hypnomix Limiter")
SATURATOR = ("lv2", "urn:hypnomix:saturator", "Hypnomix Saturator")
LEVEL_CONTROLS = ("Ceiling", "Gain", "Threshold", "Makeup", "Drive", "Output")     # a clamp here changes the loudness: the stage counts as not set
METERS = ("HypnoMix Main", "HypnoMix Probe")          # measuring devices: never bypassed, the chain goes before Main (matched in any case)
STEEP = {"lowcut12": 1, "lowcut48": 4, "highcut12": 1, "highcut48": 4}
SLOPE = {"lowcut12": 12, "lowcut48": 48, "highcut12": 12, "highcut48": 48}     # ACE EQ's High / Low Pass Slope, dB/oct
BUTTERWORTH_Q = 0.7071
CURVES = {"soft sine": 0, "analog clip": 1, "hard clip": 2, "digital clip": 2}  # Hypnomix Saturator's Curve
CURVE_NAMES = {0: "Soft Sine", 1: "Analog Clip", 2: "Hard Clip"}
ACE_RANGE_OFF = 60.0                  # ACE Compressor's Range at its top is off (no cap on the gain reduction)
EXPANDER_MAX_RANGE_DB = 10.0          # gentle gate/expander rule: at most 10 dB down at the noise floor. ACE Expander has
EXPANDER_FLOOR_DB = -60.0             # no Range port: its reduction is (ratio - 1) x (dB under the threshold), so the ratio
                                      # is set from the span threshold -> noise floor (-60 dBFS when the recipe gives none)
EXPANDER_MAX_RATIO = 2.0
EXPANDER_ROLES = {"vocal", "vocals", "lead_vocal", "backing_vocal", "drums", "drum", "kick", "snare", "toms", "percussion"}
DELAY_DIVISORS = {"1/1": 1, "whole": 1, "1/2": 2, "half": 2, "1/4": 4, "quarter": 4, "1/8": 8, "eighth": 8,
                  "1/16": 16, "sixteenth": 16, "1/32": 32, "1/4t": 6, "1/8t": 12, "1/16t": 24, "1/32t": 48}
LIVE_EQ_NAMES = {"Low Cut 12": "lowcut12", "Low Cut 48": "lowcut48", "High Cut 12": "highcut12",
                 "High Cut 48": "highcut48", "Bell": "bell", "Low Shelf": "lowshelf", "High Shelf": "highshelf",
                 "Notch": "notch"}

# LV2 port indices for snapshot XML writing, as libs/plugins/a-*.lv2 and hx-*.lv2 number them (the engine restores
# a control by this number, so a wrong one sets a different control)
LV2_PORTS = {
    "urn:ardour:a-eq": {
        "Frequency L": 0, "Gain L": 1, "Frequency 1": 2, "Gain 1": 3, "Bandwidth 1": 4,
        "Frequency 2": 5, "Gain 2": 6, "Bandwidth 2": 7, "Frequency 3": 8, "Gain 3": 9, "Bandwidth 3": 10,
        "Frequency 4": 11, "Gain 4": 12, "Bandwidth 4": 13, "Frequency H": 14, "Gain H": 15,
        "Master Gain": 16, "Filter L": 17, "Filter 1": 18, "Filter 2": 19, "Filter 3": 20, "Filter 4": 21,
        "Filter H": 22, "Enable": 23, "High Pass": 26, "High Pass Frequency": 27, "High Pass Slope": 28,
        "Low Pass": 29, "Low Pass Frequency": 30, "Low Pass Slope": 31,
    },
    "urn:ardour:a-comp#stereo": {
        "Attack": 0, "Release": 1, "Knee": 2, "Ratio": 3, "Threshold": 4, "Makeup": 5,
        "Sidechain": 9, "Enable": 10, "Range": 16, "Auto Release": 17, "Mix": 18,
    },
    "urn:ardour:a-exp#stereo": {
        "Attack": 0, "Release": 1, "Knee": 2, "Ratio": 3, "Threshold": 4, "Makeup": 5,
        "Sidechain": 9, "Enable": 10,
    },
    "urn:ardour:a-delay": {
        "Invert": 3, "Sync BPM": 4, "Time": 5, "Divisor": 6, "Dry/Wet": 7, "Feedback": 8,
        "LPF": 9, "Output Gain": 10, "Enable": 12, "Dotted": 13,
    },
    "urn:ardour:a-reverb": {
        "Blend": 4, "Room Size": 5, "Enable": 6,
    },
    "urn:hypnomix:utility": {
        "Gain": 0, "Width": 1, "Mono": 2, "Bass Mono": 3, "Bass Mono Frequency": 4, "Enable": 10,
    },
}
LV2_TOGGLES = {"Enable", "Filter L", "Filter 1", "Filter 2", "Filter 3", "Filter 4", "Filter H", "High Pass",
               "Low Pass", "Sidechain", "Auto Release", "Invert", "Sync BPM", "Dotted", "Mono", "Bass Mono"}


class MCPError(RuntimeError):
    """The engine could not be asked, or answered with something that is not MCP."""


class MCPToolError(MCPError):
    """The engine answered, and said no (an unknown plug-in, a refused value): a normal answer, not a broken link."""


def check_url(url):
    """The engine is a program on this computer: any other address (a name on the network, https, file:) is refused
    with one plain sentence, so the master plan can never be sent anywhere else."""
    u = urllib.parse.urlparse(str(url or ""))
    if u.scheme != "http" or not loopback.is_loopback(url):
        raise MCPError("the engine address must be on this computer, like http://127.0.0.1:4820/mcp "
                       f"(got {str(url)[:80]!r})")
    return url


class MCP:
    """A minimal MCP-over-HTTP client (JSON-RPC tools/call), standard library only. Loopback only: no proxy, no
    redirect; every reply it cannot use is an MCPError with one plain sentence."""

    def __init__(self, url=URL, timeout=30):
        self.url, self.timeout, self.n = check_url(url), timeout, 0

    def call(self, name, /, **args):
        self.n += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self.n, "method": "tools/call",
                           "params": {"name": name, "arguments": args}}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json",
                                                      "Accept": "application/json, text/event-stream"})
        try:
            with loopback.urlopen(req, timeout=self.timeout) as r:      # this computer only: no proxy, no redirect
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise MCPError(f"{name}: the engine answered HTTP {e.code} ({e.reason})") from e
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
            raise MCPError(f"{name}: no answer from {self.url} ({e})") from e
        d = self._message(name, raw)
        try:
            return self._result(name, d)
        except MCPError:
            raise
        except (KeyError, TypeError, IndexError, AttributeError) as e:
            raise MCPError(f"{name}: the engine's answer is not what HypnoMix Studio sends ({type(e).__name__}); "
                           "it is not MCP") from e

    @staticmethod
    def _text(res):
        """The text of a result's first content item ("" when there is none or the shape is not a list of objects)."""
        content = res.get("content")
        first = content[0] if isinstance(content, list) and content else None
        txt = first.get("text") if isinstance(first, dict) else first
        return txt if isinstance(txt, str) else ""

    def _result(self, name, d):
        if d.get("error") is not None:
            err = d["error"]
            msg = err.get("message") if isinstance(err, dict) else err
            raise MCPToolError(f"{name}: {msg or 'the engine reported an error without saying what'}")
        res = d.get("result", {})
        if not isinstance(res, dict):
            raise MCPError(f"{name}: the engine's answer has no result (it is not MCP)")
        if res.get("isError"):
            raise MCPToolError(f"{name}: {self._text(res) or 'the engine refused it without saying why'}")
        if "structuredContent" in res:
            return res["structuredContent"]
        txt = self._text(res)
        try:
            return json.loads(txt)
        except (TypeError, ValueError):
            return txt

    def _message(self, name, raw):
        """The JSON-RPC message that answers this call: a plain JSON reply, or the matching event of an event
        stream (progress notifications and other events around it are skipped)."""
        text = raw.strip()
        cands = []
        try:
            if text.startswith(("event:", "data:", "id:", ":")):                # SSE framing, event by event
                for block in re.split(r"\r?\n\r?\n", text):
                    data = "\n".join(ln[5:][1:] if ln[5:].startswith(" ") else ln[5:]
                                     for ln in block.splitlines() if ln.startswith("data:"))
                    if data.strip():
                        cands.append(json.loads(data))
            else:
                cands.append(json.loads(text))
        except ValueError as e:
            raise MCPError(f"{name}: the engine answered with something that is not MCP (not JSON: {text[:40]!r})") from e
        flat = [x for c in cands for x in (c if isinstance(c, list) else [c]) if isinstance(x, dict)]
        answers = [x for x in flat if "result" in x or "error" in x]
        mine = [x for x in answers if x.get("id") == self.n]
        # an answer that carries a different id belongs to another call: never taken. One that carries no id at all is
        # taken only when it is the only answer in the reply
        mine = mine or ([x for x in answers if x.get("id") is None] if len(answers) == 1 else [])
        if not mine:
            raise MCPError(f"{name}: the engine's reply held no answer to the call (it is not MCP)")
        return mine[-1]

    def ping(self):
        return self.call("session_get_info")


def obj(m, name, /, **args):
    """`m.call`, for tools whose answer is an object: anything else is an MCPError, not a crash further on."""
    r = m.call(name, **args)
    if not isinstance(r, dict):
        raise MCPError(f"{name}: the engine's answer was not what HypnoMix Studio sends ({str(r)[:60]!r})")
    return r


def master_route(m):
    # Hypnomix's tracks_list reports the master as type "bus" (route_type_string has no "master") and Ardour names
    # it "Master": take an explicit flag when the server has one, else the bus named Master
    routes = [r for r in obj(m, "tracks_list", includeHidden=True).get("tracks", []) if isinstance(r, dict)]
    for r in routes:
        if r.get("type") == "master" or r.get("isMaster"):
            return r
    for r in routes:
        if r.get("type") == "bus" and r.get("name") == "Master":
            return r
    raise MCPError('the session has no master bus (no bus in tracks_list is named "Master")')


class Builder:
    def __init__(self, m, route_id, dry=False, position=None):
        self.m, self.rid, self.dry, self.notes = m, route_id, dry, []
        self.position = position          # insert here (and after each insert, one further); None = before the fader
        self.start = position             # where the first insert went (an add whose reply is lost sits here once the rest are out)
        self.added = []                   # (pluginIndex, shown name)
        self.unset = []                   # (pluginIndex, label) of controls that could not be set (as planned)
        self.clamps = []                  # (pluginIndex, label, planned, set) where the plug-in's range moved the value
        self._desc = {}

    def add(self, dev):
        kind, uid, shown = dev
        if self.dry:
            self.added.append((None, shown))
            return None
        args = {"id": self.rid}
        if self.position is not None:
            args["position"] = self.position
        try:
            if kind == "lua":
                hits = [p for p in obj(self.m, "plugin_list_available", search=uid, type="lua").get("plugins", [])
                        if isinstance(p, dict) and p.get("name") == uid]
                if not hits:
                    self.notes.append(f"{shown}: not found in this HypnoMix Studio (Lua scripts missing?); add it by hand")
                    return None
                r = obj(self.m, "plugin_add_by_plugin_id", pluginId=hits[0]["pluginId"], **args)
            else:
                r = obj(self.m, "plugin_add_by_unique_id", uniqueId=uid, type=kind, **args)
        except MCPToolError as e:             # the engine said no: a missing or older device. A broken link is fatal
            self.notes.append(f"{shown}: could not be added ({e}); is this HypnoMix Studio older than the device?")
            return None
        try:
            pi = int(r["pluginIndex"])
        except (KeyError, TypeError, ValueError) as e:
            raise MCPError(f"{shown}: the engine added it but did not say where (no pluginIndex)") from e
        if self.position is not None:
            self.position = pi + 1
        self.added.append((pi, shown))
        return pi

    def params(self, pi):
        if pi not in self._desc:
            d = obj(self.m, "plugin_get_description", id=self.rid, pluginIndex=pi)
            self._desc[pi] = {p["label"]: p for p in d.get("parameters", []) if isinstance(p, dict) and "label" in p
                              and p.get("isInput", True) and not p.get("isOutput")}
        return self._desc[pi]

    def set(self, pi, label, value):
        """Set a control by its label in the plug-in's own units, clamped to its range. Returns the value set."""
        if self.dry or pi is None:
            return value
        p = self.params(pi).get(label)
        if p is None:
            self.notes.append(f"{label}: not found on plug-in {pi} (set it by hand to {value})")
            self.unset.append((pi, label))
            return None
        v = float(value)
        lo, hi = p.get("lower"), p.get("upper")
        if lo is not None and hi is not None and lo < hi:
            if v < lo or v > hi:
                self.notes.append(f"{label} {value} is outside {lo:g}..{hi:g}: set to the nearest end")
                self.clamps.append((pi, label, float(value), min(max(v, lo), hi)))
                if label in LEVEL_CONTROLS:          # a different level is a different master: not "as planned"
                    self.unset.append((pi, label))
            v = min(max(v, lo), hi)
        try:
            self.m.call("plugin_set_parameter_by_control_value", id=self.rid, pluginIndex=pi,
                        controlId=int(p["controlId"]), value=v)
        except MCPToolError as e:             # the engine refused this one value
            self.notes.append(f"{label}: the engine refused it ({e}); set it by hand to {value}")
            self.unset.append((pi, label))
            return None
        except (KeyError, TypeError, ValueError) as e:
            raise MCPError(f"{label}: the engine's description of this control is damaged ({type(e).__name__})") from e
        return v

    def take_back(self, pi):
        """Remove plug-in `pi`, the last one this run added (it turned out not to be needed)."""
        if self.dry or pi is None:
            return
        # out of the list first: if the answer is lost, the rollback finds it by position, never removes by a stale index
        self.added = [x for x in self.added if x[0] != pi]
        self._desc.pop(pi, None)
        self.m.call("plugin_remove", id=self.rid, pluginIndex=pi)
        if self.position is not None:
            self.position = pi

    # ------------------------------------------------------------ stages
    def filters(self, bands):
        """Low and high cuts (EQ Eight types lowcut*/highcut*) on one ACE High/Low Pass Filter."""
        lo = next((b for b in bands if b["type"].startswith("lowcut")), None)
        hi = next((b for b in bands if b["type"].startswith("highcut")), None)
        if not lo and not hi:
            return None
        pi = self.add(HPF)
        self.set(pi, "High Pass Steepness", STEEP[lo["type"]] if lo else 0)
        if lo:
            self.set(pi, "High Pass Cut off frequency", lo["freq"])
            self.set(pi, "High Pass Resonance", lo.get("q", 0.7071) or 0.7071)
        self.set(pi, "Low Pass Steepness", STEEP[hi["type"]] if hi else 0)
        if hi:
            self.set(pi, "Low Pass Cut off frequency", hi["freq"])
            self.set(pi, "Low Pass Resonance", hi.get("q", 0.7071) or 0.7071)
        return pi

    def has(self, pi, *labels):
        """Does plug-in `pi` show every one of these controls? (A dry run plans for this build: yes.)"""
        if self.dry or pi is None:
            return True
        have = self.params(pi)
        return all(x in have for x in labels)

    def cuts(self, pi, bands):
        """Low and high cuts on ACE EQ's own High Pass / Low Pass bands (12 or 48 dB/oct, Butterworth). False when this
        ACE EQ has no such bands (an older build): the caller puts them on an ACE High/Low Pass Filter instead."""
        lo = next((x for x in bands if x["type"].startswith("lowcut")), None)
        hi = next((x for x in bands if x["type"].startswith("highcut")), None)
        if not self.has(pi, "High Pass", "High Pass Frequency", "High Pass Slope", "Low Pass", "Low Pass Frequency",
                        "Low Pass Slope"):
            return False
        for word, band in (("High Pass", lo), ("Low Pass", hi)):
            self.set(pi, word, 1 if band else 0)
            if band:
                self.set(pi, f"{word} Frequency", band["freq"])
                self.set(pi, f"{word} Slope", SLOPE[band["type"]])
                q = band.get("q") or BUTTERWORTH_Q
                if abs(float(q) - BUTTERWORTH_Q) > 0.05:
                    self.notes.append(f"{word.lower()} at {band['freq']:g} Hz: Q {float(q):g} is not carried (ACE EQ's "
                                      f"cut is Butterworth, Q 0.71: no resonance peak)")
        return True

    def eq(self, bands):
        """Cuts, shelves and bells onto ACE EQ (high pass, low shelf, 4 bells, high shelf, low pass); a second one if
        there are more bells. Returns (plug-in indexes, whether the cuts are on the first ACE EQ)."""
        tone = [x for x in bands if x["type"] in ("lowshelf", "highshelf", "bell", "notch")]
        cut = [x for x in bands if x["type"].startswith(("lowcut", "highcut"))]
        if not tone and not cut:
            return [], True
        ls = next((x for x in tone if x["type"] == "lowshelf"), None)
        hs = next((x for x in tone if x["type"] == "highshelf"), None)
        bells = [x for x in tone if x["type"] in ("bell", "notch")]
        for x in bells:
            if x["type"] == "notch":
                self.notes.append(f"notch at {x['freq']:g} Hz: ACE EQ has no notch, a narrow -18 dB bell instead")
        out, on_eq = [], True
        for k in range(0, max(1, len(bells)), 4):
            part = bells[k:k + 4]
            pi = self.add(AEQ)
            first = k == 0
            if first and cut:
                on_eq = self.cuts(pi, cut)
            self.set(pi, "Filter L", 1 if first and ls else 0)
            self.set(pi, "Filter H", 1 if first and hs else 0)
            if first and ls:
                self.set(pi, "Frequency L", ls["freq"]); self.set(pi, "Gain L", ls["gain"])
            if first and hs:
                self.set(pi, "Frequency H", hs["freq"]); self.set(pi, "Gain H", hs["gain"])
            for n in range(1, 5):
                if n <= len(part):
                    x = part[n - 1]
                    notch = x["type"] == "notch"
                    self.set(pi, f"Filter {n}", 1)
                    self.set(pi, f"Frequency {n}", x["freq"])
                    self.set(pi, f"Gain {n}", -18.0 if notch else x["gain"])
                    self.set(pi, f"Bandwidth {n}", 0.1 if notch else round(min(4.0, max(0.1, q_to_octaves(x.get("q", 0.9)))), 3))
                else:
                    self.set(pi, f"Filter {n}", 0)
                    self.set(pi, f"Gain {n}", 0)
            self.set(pi, "Master Gain", 0)
            out.append(pi)
        return out, on_eq


def _existing(m, rid):
    """The plug-ins on a route now: [{index, name, enabled, ...}] in the engine's order."""
    plugins = obj(m, "track_get_info", id=rid).get("plugins", [])
    out = [p for p in plugins if isinstance(p, dict)]
    if len(out) != len(plugins) or any("index" not in p for p in out):
        raise MCPError("track_get_info: the engine's plug-in list is not what HypnoMix Studio sends")
    return out


def _name(p):
    return str(p.get("name", ""))


OURS = {HPF[2], AEQ[2], ACOMP[2], AEXP[2], ADELAY[2], AREVERB[2], UTILITY[2], LIMITER[2], SATURATOR[2]}       # the plug-ins this command adds (never the person's own)


def _unknown_adds(before, now, position, route_name="the master"):
    """The plug-ins now on the route that this run added although the engine's reply never said so. They were put in
    as one block, so they are the run of plug-ins that, taken out, leaves the list as it was. Found by position, never
    by name (the person may have a plug-in named like ours): [] when nothing is extra; a sentence (nothing is removed) when
    the block cannot be told from the person's own plug-ins or holds something that is not ours."""
    names_b, names_n = [_name(p) for p in before], [_name(p) for p in now]
    strip = "the master strip" if route_name == "the master" else f"{route_name}'s strip"
    k = len(now) - len(before)
    if k < 0:
        return f"{route_name} has fewer plug-ins than before this run: look at {strip}"
    if k == 0:
        return []
    starts = [i for i in range(len(before) + 1) if names_n[:i] == names_b[:i] and names_n[i + k:] == names_b[i:]]
    if position is not None and position in starts:
        starts = [position]                         # where the run was inserting when the reply was lost
    if len(starts) != 1:
        return (f"{k} plug-in(s) too many on {route_name} and it cannot be told which are the chain's (plug-ins "
                f"0..{len(now) - 1}: {', '.join(names_n)}); nothing was removed, look at {strip}")
    block = now[starts[0]:starts[0] + k]
    if any(_name(p) not in OURS for p in block):
        return f"plug-ins appeared on {route_name} that are not the chain's: look at {strip}"
    return block


def _rollback(m, rid, before, b, bypassed, route_name="the master"):
    """Put the route back as it was before this run: remove what it added, switch the person's own plug-ins on again.
    Never raises; returns the list of things it could not undo (empty = the route is as it was)."""
    problems = []

    def step(what, tool, **a):
        try:
            m.call(tool, id=rid, **a)
            return True
        except Exception as e:
            problems.append(f"{what}: {e}")
            return False
    for pi, shown in sorted([x for x in b.added if x[0] is not None], reverse=True):     # highest first: indexes hold
        step(f"could not remove {shown} (plug-in {pi}) on {route_name}", "plugin_remove", pluginIndex=pi)
    try:                    # an add whose reply could not be read: find it by where it is, not by its name
        now = _existing(m, rid)
        gone = _unknown_adds(before, now, b.start, route_name)
        if isinstance(gone, str):
            problems.append(gone)
        for p in sorted(gone if not isinstance(gone, str) else [], key=lambda p: -int(p["index"])):
            step(f"could not remove {_name(p)} (plug-in {p['index']}) on {route_name}", "plugin_remove",
                 pluginIndex=int(p["index"]))
    except Exception as e:
        problems.append(f"could not look at {route_name} to check what was added: {e}")
    if bypassed:
        try:
            now = {int(p["index"]): p for p in _existing(m, rid)}
        except Exception as e:
            now = None
            problems.append(f"could not look at {route_name} to switch your plug-ins back on: {e}")
        for orig, name in bypassed:
            if now is not None and _name(now.get(orig, {})) != name:
                problems.append(f"{name} (plug-in {orig}) on {route_name} is not where it was: switch it on again by hand")
            else:
                step(f"could not switch {name} (plug-in {orig}) on {route_name} back on", "plugin_set_enabled",
                     pluginIndex=orig, enabled=True)
    return problems


class Stage:
    """What one stage of the plan really became: the plug-ins added and the controls that could not be set."""

    def __init__(self, b, name, why):
        self.b, self.name, self.why, self.mark, self.pis = b, name, why, len(b.unset), []
        self.cmark = len(b.clamps)

    def done(self, settings, pis=None):
        b = self.b
        pis = self.pis if pis is None else pis
        if not b.dry and (not pis or any(pi is None for pi in pis)):
            return (f"NOT BUILT: {self.name}", "not added (see the notes below)", self.why)
        bad = sorted({label for _, label in b.unset[self.mark:]})
        cut = [f"{label} {planned:g} -> {got:g}" for _, label, planned, got in b.clamps[self.cmark:]]
        text = settings
        if bad:
            text += f" -- NOT SET: {', '.join(bad)}"
        if cut:
            text += f" -- CLAMPED by the plug-in's range (planned -> set): {'; '.join(cut)}"
        return (self.name, text, self.why)


def incomplete(rows):
    """Did anything in the plan fail to be built or set? (A warmth stage left out because the build has no Hypnomix
    Saturator, or the curve is one it does not have, reads "(left out)": said in the notes, not a failure.)"""
    return any(r[0].startswith("NOT BUILT") or "NOT SET" in r[1] for r in rows)


def build_master(m, plan, existing="refuse", dry=False, route_id=None):
    """Build the plan's chain on the master bus. Returns (rows for the report, notes). The rows say what was really
    built and set. If a call fails part-way the build is taken back out and an MCPError says what was done and what was
    not (the person's own plug-ins are only switched off once the whole chain is in, and switched on again on failure)."""
    position = None
    rid = route_id
    before, others = [], []
    if not dry:
        try:
            rid = rid or master_route(m)["id"]
            have = before = _existing(m, rid)
        except MCPError as e:
            raise MCPError(f"Nothing was changed: {e}") from e
        meters = [p for p in have if any(_name(p).lower().startswith(n.lower()) for n in METERS)]
        others = [p for p in have if p not in meters]
        if others:
            names = [_name(p) for p in others]
            if existing not in ("bypass", "keep"):
                raise SystemExit(f"the master already has plug-ins {names}; use --existing bypass or --existing keep")
        main = next((p for p in meters if _name(p).lower().startswith("hypnomix main")), None)
        if main is not None:
            position = int(main["index"])
    b = Builder(m, rid, dry, position)
    bypassed = []                                    # [(original index, name)] of the person's plug-ins switched off here
    try:
        rows = _build_stages(b, plan)
        if not dry and others and existing == "bypass" and incomplete(rows):
            b.notes.append("Your own plug-ins on the master were NOT bypassed, because the chain above is "
                           "incomplete: switch them off by hand once the chain is finished.")
        elif not dry and others and existing == "bypass":
            # now that the chain is in: find the person's plug-ins again (the new ones shifted the indexes) and bypass them
            now = _existing(m, rid)
            new_idx = {pi for pi, _ in b.added if pi is not None}
            old_now = [p for p in now if int(p["index"]) not in new_idx]
            if len(old_now) != len(before):
                raise MCPError("the master changed while the chain was being built (plug-ins you did not ask for "
                               "appeared or went)")
            for was, cur in zip(before, old_now):
                if was in others and cur.get("enabled", True):
                    bypassed.append((int(was["index"]), _name(was), int(cur["index"])))       # noted first: on failure it is put back
                    m.call("plugin_set_enabled", id=rid, pluginIndex=int(cur["index"]), enabled=False)
    except BaseException as e:
        if dry or isinstance(e, SystemExit):
            raise
        problems = _rollback(m, rid, before, b, [(o, n) for o, n, _ in bypassed])
        raise MCPError(_failure_text(e, b, before, problems)) from e
    return rows, b.notes


def _failure_text(e, b, before, problems):
    """One complete message: why, what was undone, what is left to look at."""
    why = str(e) if isinstance(e, MCPError) else f"{type(e).__name__}: {e}"
    if isinstance(e, KeyboardInterrupt):
        why = "interrupted"
    made = [f"{shown} (plug-in {pi})" for pi, shown in b.added if pi is not None]
    if not problems:
        return (f"The chain was NOT built: {why}. Everything this run had changed was taken back out "
                f"({len(made)} plug-in(s) removed, your own plug-ins as they were): the master is as it was.")
    return (f"The chain was NOT built: {why}. This run had added: {', '.join(made) or 'nothing it could name'}. "
            f"It could not take everything back out: " + "; ".join(problems) + ". Look at the master strip in "
            "HypnoMix Studio: remove any plug-in of the chain that is still there and switch your own back on if they "
            "are off.")


def _build_stages(b, plan):
    """The plan's stages, built; the rows describe what each really became."""
    rows = []
    for step in plan:
        d = step["device"]
        if d == "EQ Eight":
            bands = step["bands"]
            cuts = [x for x in bands if x["type"].startswith(("lowcut", "highcut"))]
            tone = [x for x in bands if x["type"] in ("lowshelf", "highshelf", "bell", "notch")]
            cut_text = "; ".join(f"{'high-pass' if x['type'].startswith('lowcut') else 'low-pass'} {x['freq']:g} Hz, "
                                 f"{SLOPE[x['type']]} dB/oct" for x in cuts)
            tone_text = "; ".join(f"{x['type']} {x['freq']:g} Hz {x['gain']:+.1f} dB" for x in tone)
            if cuts or tone:
                st = Stage(b, "ACE EQ", step["why"])
                eqs, on_eq = b.eq(bands)
                st.name = "ACE EQ" + (f" x{len(eqs)}" if len(eqs) > 1 else "")
                if not on_eq and not tone:
                    b.take_back(eqs[0])           # nothing but the cuts, and this ACE EQ cannot make them
                elif on_eq:
                    rows.append(st.done("; ".join(t for t in (cut_text, tone_text) if t), eqs))
                else:
                    rows.append(st.done(tone_text, eqs))
                if not on_eq:
                    # an older ACE EQ without the cut bands: the cuts on their own filter (filters in a row commute, so
                    # it sounds the same after the EQ as before it)
                    b.notes.append("this HypnoMix Studio's ACE EQ has no High Pass / Low Pass bands (an older build): "
                                   "the cuts are on a separate ACE High/Low Pass Filter")
                    st = Stage(b, "ACE High/Low Pass Filter", step["why"])
                    st.pis = [b.filters(bands)]
                    rows.append(st.done(cut_text))
        elif d == "Glue Compressor":
            st = Stage(b, "ACE Compressor (stereo)", step["why"])
            pi = b.add(ACOMP)
            auto = bool(step.get("release_auto"))
            b.set(pi, "Attack", step["attack_ms"])
            b.set(pi, "Release", step["release_s"] * 1000)
            b.set(pi, "Knee", 1)                  # ACE's knee is 6 x Knee dB wide: 1 is the plan's 6 dB
            b.set(pi, "Ratio", step["ratio"])
            b.set(pi, "Threshold", step["threshold_db"])
            b.set(pi, "Makeup", step.get("makeup_db", 0))
            b.set(pi, "Sidechain", 0)
            extra = []
            rng = step.get("range_db")
            if rng is not None and float(rng) < ACE_RANGE_OFF:          # Glue's Range: at most this much reduction
                b.set(pi, "Range", float(rng))
                extra.append(f"range {float(rng):g} dB")
            if auto:                                                     # Glue's Release "A": program-dependent
                b.set(pi, "Auto Release", 1)
                extra.append("release Auto")
            mix = step.get("dry_wet_pct")
            if mix is not None and float(mix) < 100:                     # Glue's Dry/Wet
                b.set(pi, "Mix", float(mix))
                extra.append(f"mix {float(mix):g}%")
            rows.append(st.done(f"threshold {step['threshold_db']} dB, {step['ratio']}:1, attack "
                                f"{step['attack_ms']} ms, " + ("release Auto" if auto else
                                f"release {step['release_s'] * 1000:.0f} ms") + ", knee 6 dB"
                                + "".join(f", {x}" for x in extra if x != "release Auto"), [pi]))
        elif d == "Utility":
            st = Stage(b, "Hypnomix Utility", step["why"])
            pi = b.add(UTILITY)
            parts = []
            hz = step.get("bass_mono_hz")
            b.set(pi, "Bass Mono", 1 if hz else 0)
            if hz:
                b.set(pi, "Bass Mono Frequency", hz)
                parts.append(f"bass mono below {hz:g} Hz")
            w = step.get("width_pct", 100)
            b.set(pi, "Width", w)
            if w != 100:
                parts.append(f"width {w}%")
            if step.get("gain_db"):
                b.set(pi, "Gain", step["gain_db"])
                parts.append(f"gain {step['gain_db']:+.1f} dB")
            rows.append(st.done(", ".join(parts) or "neutral", [pi]))
        elif d == "Saturator":
            curve = str(step.get("curve") or "Analog Clip")             # the plan's offline warmth is tanh: Analog Clip
            drive, mix = float(step["drive_db"]), float(step.get("dry_wet_pct", 100))
            out_db = float(step.get("output_db", -drive * 0.6))          # the same output trim the Live chain sets
            said = f"Saturator {curve}, drive {drive:g} dB, output {out_db:+.1f} dB, {mix:g}% wet"
            if curve.lower() not in CURVES:
                b.notes.append(f"{said}: Hypnomix Saturator has no {curve} curve (it has Soft Sine, Analog Clip and Hard "
                               "Clip), so the warmth stage is left out")
                rows.append(("(left out)", said, step["why"]))
                continue
            st = Stage(b, SATURATOR[2], step["why"])
            pi = b.add(SATURATOR)
            if pi is None and not b.dry:
                if b.notes and b.notes[-1].startswith(f"{SATURATOR[2]}: could not be added"):
                    b.notes.pop()                 # said once, below, in this stage's own words
                b.notes.append(f"{said}: this HypnoMix Studio has no Hypnomix Saturator (an older build), so the warmth "
                               "stage is left out")
                rows.append(("(left out)", said, step["why"]))
                continue
            b.set(pi, "Drive", drive)
            b.set(pi, "Curve", CURVES[curve.lower()])
            b.set(pi, "Output", out_db)
            b.set(pi, "Mix", mix)
            rows.append(st.done(f"{CURVE_NAMES[CURVES[curve.lower()]]}, drive {drive:g} dB, output {out_db:+.1f} dB, "
                                f"mix {mix:g}%", [pi]))
        elif d == "Limiter":
            st = Stage(b, "Hypnomix Limiter", step["why"])
            pi = b.add(LIMITER)
            b.set(pi, "Gain", step["gain_db"])
            b.set(pi, "Ceiling", step["ceiling_db"])
            if step.get("release_ms"):
                b.set(pi, "Release", step["release_ms"])
            b.set(pi, "Lookahead", step.get("lookahead_ms", 1.5))
            b.set(pi, "True Peak", 1)
            step["_pi"] = pi
            rows.append(st.done(f"gain {step['gain_db']:+.1f} dB, ceiling {step['ceiling_db']} dBTP "
                                f"(true peak)" + (f", release {step['release_ms']:g} ms" if step.get("release_ms") else ""),
                                [pi]))
    return rows


# ---------------------------------------------------------------- strips & returns (mix chain)
def _load_recipe(recipe):
    """Read and validate an automix recipe.json; exit code 2 on a missing or broken file."""
    import sys
    from pathlib import Path
    p = Path(recipe)
    if not p.is_file():
        print(f"recipe not found: {p}", file=sys.stderr)
        raise SystemExit(2)
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except ValueError as e:
        print(f"recipe is not valid JSON ({e}): {p}", file=sys.stderr)
        raise SystemExit(2)
    if not isinstance(data, dict) or not isinstance(data.get("tracks"), list):
        print(f"recipe has no tracks list: {p}", file=sys.stderr)
        raise SystemExit(2)
    problem = _recipe_problem(data)
    if problem:                        # checked before anything is built, so a broken recipe changes nothing
        print(f"recipe is broken ({problem}): {p}", file=sys.stderr)
        raise SystemExit(2)
    return data


RECIPE_NUMBERS = {"Compressor": ("threshold_db", "ratio", "attack_ms", "release_ms"), "Utility": ("gain_db",)}


def _recipe_problem(data):
    """The first thing in the recipe this command cannot use, in a few words; None when it is all usable."""
    def number(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    for i, t in enumerate(data["tracks"], 1):
        if not isinstance(t, dict) or not isinstance(t.get("stem"), str) or not t["stem"].strip():
            return f"track {i} has no stem name"
        devs = t.get("live_devices", [])
        if not isinstance(devs, list) or not all(isinstance(d, dict) for d in devs):
            return f"{t['stem']}: live_devices is not a list of devices"
        for d in devs:
            for key in RECIPE_NUMBERS.get(d.get("device"), ()):
                if not number(d.get(key)):
                    return f"{t['stem']}: {d['device']} has no number for {key}"
            if d.get("device") == "EQ Eight":
                for b in d.get("bands") or []:
                    if not isinstance(b, dict) or (b.get("type") in LIVE_EQ_NAMES and not all(
                            number(b.get(k)) for k in ("freq_hz", "gain_db", "q"))):
                        return f"{t['stem']}: an EQ Eight band has no frequency, gain or Q"
    rets = data.get("returns") or []
    if not isinstance(rets, list) or not all(isinstance(r, dict) for r in rets):
        return "returns is not a list of return buses"
    return None


def _track_key(name):
    return re.sub(r"^\d+\s*", "", str(name or "")).strip().lower()


def _match_track(stem, names):
    key = _track_key(stem)
    if key in names:
        return names[key]
    hits = [v for k, v in names.items() if key and k and (key in k or k in key)]
    return hits[0] if len(hits) == 1 else None


_STEM_VOCAL_WORDS = {"vocal", "vocals", "vox"}
_STEM_DRUM_WORDS = {"drum", "drums", "kick", "snare", "tom", "toms", "hat", "hats", "hihat", "perc", "percussion"}


def _stem_words(name):
    return set(re.findall(r"[a-z]+", _track_key(name)))


def _is_noisy_vocal_or_drum(track):
    """True when a vocal or drum track is marked noisy (or has a raised noise floor) and benefits from gentle expansion."""
    role = str(track.get("role") or "").strip().lower()
    words = _stem_words(track.get("stem", ""))
    is_vd = role in EXPANDER_ROLES or bool(words & (_STEM_VOCAL_WORDS | _STEM_DRUM_WORDS))
    if not is_vd:
        return False
    if track.get("noisy") or track.get("expander"):
        return True
    nf = track.get("noise_floor_db")
    return isinstance(nf, (int, float)) and float(nf) > -65.0


def _expander_params(track, dev=None):
    """Gentle ACE Expander (stereo) settings: ratio <= 2:1 and low enough that the noise floor comes down at most
    10 dB (the floor from noise_floor_db, else -60 dBFS), soft knee."""
    dev = dev or {}
    role = str(track.get("role") or "").strip().lower()
    is_drum = role in ("drums", "drum", "kick", "snare", "toms", "percussion") or bool(
        _stem_words(track.get("stem", "")) & _STEM_DRUM_WORDS)
    nf = track.get("noise_floor_db")
    default_th = max(-50.0, min(-24.0, float(nf) + 6.0)) if isinstance(nf, (int, float)) else -38.0
    th = max(-60.0, min(0.0, float(dev.get("threshold_db", default_th))))
    floor = float(nf) if isinstance(nf, (int, float)) else EXPANDER_FLOOR_DB
    span = th - floor                                 # dB between the threshold and the quietest the track gets
    cap = EXPANDER_MAX_RATIO if span <= 0 else min(EXPANDER_MAX_RATIO, 1.0 + EXPANDER_MAX_RANGE_DB / span)
    ratio = math.floor(max(1.0, min(cap, float(dev.get("ratio", 1.8)))) * 1000) / 1000     # down, never past the cap
    attack = max(0.1, min(100.0, float(dev.get("attack_ms", 2.0 if is_drum else 5.0))))
    release = max(1.0, min(2000.0, float(dev.get("release_ms", 80.0 if is_drum else 120.0))))
    knee = max(0.0, min(8.0, float(dev.get("knee", 2.0))))
    return {
        "Attack": attack, "Release": release, "Knee": knee, "Ratio": ratio,
        "Threshold": th, "Makeup": 0.0, "Sidechain": 0, "Enable": 1,
    }


def _delay_params(ret):
    """Tempo-synced ACE Delay settings for a return bus (100% wet, warm LPF, bounded feedback)."""
    ret = ret or {}
    raw_div = ret.get("division", ret.get("divisor", "1/8"))
    if isinstance(raw_div, (int, float)) and int(raw_div) in (1, 2, 4, 6, 8, 12, 16, 24, 32, 48):
        div = int(raw_div)
    else:
        div = DELAY_DIVISORS.get(str(raw_div).strip().lower(), 8)
    dotted = 1 if ret.get("dotted") else 0
    fb = max(0.0, min(75.0, float(ret.get("feedback_pct", 25.0))))
    lpf = max(20.0, min(20000.0, float(ret.get("highcut_hz", ret.get("lpf_hz", 5000.0)))))
    return {
        "Invert": 0, "Sync BPM": 1, "Divisor": div, "Dotted": dotted,
        "Dry/Wet": 100.0, "Feedback": fb, "LPF": lpf, "Output Gain": 0.0, "Enable": 1,
    }


def _reverb_params(ret):
    """Return (eq_bands, ace_reverb_params) for a reverb return bus: low cut >= 180 Hz + 100% wet ACE Reverb."""
    ret = ret or {}
    lowcut = max(180.0, float(ret.get("lowcut_hz", 250.0)))
    bands = [dict(type="lowcut12", freq=lowcut, gain=0.0, q=BUTTERWORTH_Q)]
    if ret.get("highcut_hz"):
        bands.append(dict(type="highcut12", freq=float(ret["highcut_hz"]), gain=0.0, q=BUTTERWORTH_Q))
    decay = float(ret.get("decay_s", 1.8))
    room = round(max(0.5, min(0.95, 0.5 + (decay - 0.8) * 0.15)), 3)
    return bands, {"Blend": 1.0, "Room Size": room, "Enable": 1}


def _plan_returns(rec):
    """Normalise the recipe's return buses into reverb and tempo-synced delay specs."""
    rets = list(rec.get("returns") or [])
    has_delay = any("delay" in str(r.get("device", "")).lower() or "delay" in str(r.get("name", "")).lower() for r in rets)
    wants_delay = any(t.get("send_b_db") is not None or t.get("delay_send_db") is not None for t in rec.get("tracks", []))
    if wants_delay and not has_delay:
        rets.append(dict(name="B-Delay", device="Delay", division="1/8", feedback_pct=25.0, lpf_hz=5000.0))
    out = []
    for r in rets:
        tag = f"{r.get('name', '')} {r.get('device', '')}".lower()
        kind = "delay" if ("delay" in tag or "echo" in tag) else "reverb"
        out.append((kind, r))
    return out


def _eq_params_list(bands):
    """Convert plan EQ bands to [{label: value}] dicts for one or more ACE EQ instances (used for snapshot XML)."""
    tone = [x for x in bands if x["type"] in ("lowshelf", "highshelf", "bell", "notch")]
    cut = [x for x in bands if x["type"].startswith(("lowcut", "highcut"))]
    if not tone and not cut:
        return []
    ls = next((x for x in tone if x["type"] == "lowshelf"), None)
    hs = next((x for x in tone if x["type"] == "highshelf"), None)
    bells = [x for x in tone if x["type"] in ("bell", "notch")]
    lo = next((x for x in cut if x["type"].startswith("lowcut")), None)
    hi = next((x for x in cut if x["type"].startswith("highcut")), None)
    out = []
    for k in range(0, max(1, len(bells)), 4):
        part = bells[k:k + 4]
        first = k == 0
        ps = {"Enable": 1, "Master Gain": 0.0}
        if first:
            ps["High Pass"] = 1 if lo else 0
            if lo:
                ps["High Pass Frequency"] = float(lo["freq"])
                ps["High Pass Slope"] = SLOPE[lo["type"]]
            ps["Low Pass"] = 1 if hi else 0
            if hi:
                ps["Low Pass Frequency"] = float(hi["freq"])
                ps["Low Pass Slope"] = SLOPE[hi["type"]]
            ps["Filter L"] = 1 if ls else 0
            if ls:
                ps["Frequency L"] = float(ls["freq"]); ps["Gain L"] = float(ls["gain"])
            ps["Filter H"] = 1 if hs else 0
            if hs:
                ps["Frequency H"] = float(hs["freq"]); ps["Gain H"] = float(hs["gain"])
        else:
            ps["High Pass"] = 0; ps["Low Pass"] = 0; ps["Filter L"] = 0; ps["Filter H"] = 0
        for n in range(1, 5):
            if n <= len(part):
                x = part[n - 1]
                notch = x["type"] == "notch"
                ps[f"Filter {n}"] = 1
                ps[f"Frequency {n}"] = float(x["freq"])
                ps[f"Gain {n}"] = -18.0 if notch else float(x["gain"])
                ps[f"Bandwidth {n}"] = 0.1 if notch else round(min(4.0, max(0.1, q_to_octaves(x.get("q", 0.9)))), 3)
            else:
                ps[f"Filter {n}"] = 0; ps[f"Gain {n}"] = 0.0
        out.append(ps)
    return out


def _add_eq_stage(b, rows, label, bands, why):
    """Build ACE EQ (with ACE High/Low Pass Filter fallback on older builds) and append Stage row(s)."""
    cuts = [x for x in bands if x["type"].startswith(("lowcut", "highcut"))]
    tone = [x for x in bands if x["type"] in ("lowshelf", "highshelf", "bell", "notch")]
    cut_text = "; ".join(f"{'high-pass' if x['type'].startswith('lowcut') else 'low-pass'} {x['freq']:g} Hz, "
                         f"{SLOPE[x['type']]} dB/oct" for x in cuts)
    tone_text = "; ".join(f"{x['type']} {x['freq']:g} Hz {x['gain']:+.1f} dB" for x in tone)
    if not cuts and not tone:
        return
    st = Stage(b, f"{label}: ACE EQ", why)
    eqs, on_eq = b.eq(bands)
    st.name = f"{label}: ACE EQ" + (f" x{len(eqs)}" if len(eqs) > 1 else "")
    if not on_eq and not tone:
        if eqs:
            b.take_back(eqs[0])
    elif on_eq:
        rows.append(st.done("; ".join(t for t in (cut_text, tone_text) if t), eqs))
    else:
        rows.append(st.done(tone_text, eqs))
    if not on_eq:
        b.notes.append(f"{label}: this HypnoMix Studio's ACE EQ has no High Pass / Low Pass bands (an older build): "
                       "the cuts are on a separate ACE High/Low Pass Filter")
        st_f = Stage(b, f"{label}: ACE High/Low Pass Filter", why)
        st_f.pis = [b.filters(bands)]
        rows.append(st_f.done(cut_text))


def _ordered_devices(track):
    """Return the track's live_devices with an auto-inserted gentle ACE Expander placed before the first Compressor
    (so the compressor does not lift the noise floor before the expander sees it) when the track is a noisy vocal/drum."""
    devs = list(track.get("live_devices", []))
    has_exp = any(d.get("device") in ("Expander", "Gate") for d in devs)
    if not has_exp and _is_noisy_vocal_or_drum(track):
        exp = {"device": "Expander", "_auto": True}
        idx = next((i for i, d in enumerate(devs) if d.get("device") == "Compressor"), None)
        if idx is None:
            idx = next((i for i, d in enumerate(devs) if d.get("device") == "Utility"), len(devs))
        devs.insert(idx, exp)
    return devs


def build_strips(m, recipe, existing="refuse", dry=False):
    """Build channel strips (ACE EQ, gentle ACE Expander on noisy vocals/drums, ACE Compressor, HypnoMix Utility),
    return buses (tempo-synced ACE Delay, ACE EQ low cut + ACE Reverb), and post-fader aux sends in the open
    HypnoMix Studio session over MCP. Returns (rows, notes) with the same NOT BUILT / NOT SET / CLAMPED reporting,
    --existing guard, and full rollback on failure as build_master."""
    rec = _load_recipe(recipe)
    routes = []
    if not dry:
        try:
            routes = [r for r in obj(m, "tracks_list", includeHidden=True).get("tracks", []) if isinstance(r, dict)]
        except MCPError as e:
            raise MCPError(f"Nothing was changed: {e}") from e
    tracks = {_track_key(r.get("name")): r["id"] for r in routes if r.get("type") == "audio"}
    buses = {_track_key(r.get("name")): r["id"] for r in routes if r.get("type") == "bus" and r.get("name") != "Master"}
    name_by_rid = {r["id"]: r.get("name") or r["id"] for r in routes if "id" in r}
    planned_returns = _plan_returns(rec)

    # Resolve all target routes and check --existing BEFORE changing anything
    track_rids = {}
    ret_rids = {}
    before_by_rid = {}
    others_by_rid = {}
    pos_by_rid = {}
    if not dry:
        for i, t in enumerate(rec["tracks"]):
            rid = _match_track(t["stem"], tracks)
            if rid is not None:
                track_rids[i] = rid
        for i, (kind, ret) in enumerate(planned_returns):
            rname = ret.get("name") or ("Delay" if kind == "delay" else "Reverb")
            rid = _match_track(rname, buses) or _match_track(kind, buses)
            if rid is not None:
                ret_rids[i] = rid
        all_rids = list(dict.fromkeys(list(track_rids.values()) + list(ret_rids.values())))
        occupied = []
        try:
            for rid in all_rids:
                have = _existing(m, rid)
                before_by_rid[rid] = have
                meters = [p for p in have if any(_name(p).lower().startswith(n.lower()) for n in METERS)]
                others = [p for p in have if p not in meters]
                others_by_rid[rid] = others
                if others:
                    rname = name_by_rid.get(rid, rid)
                    occupied.append(f"{rname} ({[_name(p) for p in others]})")
                main = next((p for p in meters if _name(p).lower().startswith("hypnomix main")), None)
                pos_by_rid[rid] = int(main["index"]) if main is not None else None
        except MCPError as e:
            raise MCPError(f"Nothing was changed: {e}") from e
        if occupied and existing not in ("bypass", "keep"):
            raise SystemExit(f"tracks/buses already have plug-ins: {', '.join(occupied)}; use --existing bypass or --existing keep")

    rows, notes = [], []
    builders = []                                    # [(rid, rname, before, Builder)]
    bypassed = []                                    # [(rid, orig_idx, name, cur_idx)]
    created_buses = []                               # [(bus_rid, rname)]
    added_sends = []                                 # [(rid, stem, send_idx, target_rid, target_name)]
    ret_by_kind = {}                                 # kind -> (rid, rname)

    try:
        # 1) Channel strips on tracks
        for i, t in enumerate(rec["tracks"]):
            rid = "0" if dry else track_rids.get(i)
            if rid is None:
                rows.append((f"NOT BUILT: {t['stem']}", "no track with that name in the session (name the track after the stem)", "channel strip"))
                continue
            rname = t["stem"] if dry else name_by_rid.get(rid, t["stem"])
            b = Builder(m, rid, dry, pos_by_rid.get(rid))
            builders.append((rid, rname, before_by_rid.get(rid, []), b))
            for dev in _ordered_devices(t):
                if dev.get("device") == "EQ Eight" and dev.get("bands"):
                    bands = [dict(type=LIVE_EQ_NAMES[x["type"]], freq=x["freq_hz"], gain=x["gain_db"], q=x["q"])
                             for x in dev["bands"] if x["type"] in LIVE_EQ_NAMES]
                    if bands:
                        _add_eq_stage(b, rows, t["stem"], bands, "channel EQ")
                elif dev.get("device") == "Compressor":
                    st = Stage(b, f"{t['stem']}: ACE Compressor (stereo)", "channel compression")
                    pi = b.add(ACOMP)
                    b.set(pi, "Threshold", dev["threshold_db"])
                    b.set(pi, "Ratio", dev["ratio"])
                    b.set(pi, "Attack", dev["attack_ms"])
                    b.set(pi, "Release", dev["release_ms"])
                    b.set(pi, "Knee", round(float(dev.get("knee_db", 6)) / 6.0, 3))
                    b.set(pi, "Makeup", dev.get("makeup_db", 0.0))
                    b.set(pi, "Sidechain", 0)
                    rows.append(st.done(f"threshold {dev['threshold_db']} dB, {dev['ratio']}:1, attack {dev['attack_ms']} ms, release {dev['release_ms']} ms", [pi]))
                elif dev.get("device") in ("Expander", "Gate"):
                    ep = _expander_params(t, None if dev.get("_auto") else dev)
                    st = Stage(b, f"{t['stem']}: ACE Expander (stereo)", "gentle noise control")
                    pi = b.add(AEXP)
                    for k, v in ep.items():
                        b.set(pi, k, v)
                    rows.append(st.done(f"{ep['Ratio']:g}:1 @ {ep['Threshold']:g} dB (gentle, <= {EXPANDER_MAX_RANGE_DB:g} dB)", [pi]))
                elif dev.get("device") == "Utility":
                    st = Stage(b, f"{t['stem']}: Hypnomix Utility", "channel trim")
                    pi = b.add(UTILITY)
                    b.set(pi, "Gain", dev["gain_db"])
                    rows.append(st.done(f"gain {dev['gain_db']:+.1f} dB", [pi]))
            notes.extend(b.notes)

        # 2) Return buses (create missing ones with buses_add)
        for i, (kind, ret) in enumerate(planned_returns):
            rname = ret.get("name") or ("Delay" if kind == "delay" else "Reverb")
            rid = f"ret-{i}" if dry else ret_rids.get(i)
            if rid is None:
                try:
                    res = obj(m, "buses_add", type="audio", count=1, name=rname, inputChannels=2, outputChannels=2)
                except MCPToolError as e:
                    notes.append(f"Return {rname}: could not create {kind} bus ({e})")
                    rows.append((f"NOT BUILT: Return {rname}", f"could not create {kind} bus ({e})", "return bus"))
                    continue
                created = res.get("created")                 # the engine answers {"count": n, "routes": [{id, name, ...}]}
                if isinstance(created, dict):
                    created = created.get("routes")
                if not isinstance(created, list) or not created or not isinstance(created[0], dict) or not created[0].get("id"):
                    raise MCPError(f"buses_add: the engine's reply has no id for the new bus '{rname}', so it may be "
                                   "left in the session: look for it and remove it by hand")
                rid = str(created[0]["id"])
                actual_name = str(created[0].get("name") or rname)
                created_buses.append((rid, actual_name))
                name_by_rid[rid] = actual_name
                before_by_rid[rid] = []
                others_by_rid[rid] = []
                rows.append((f"Return {actual_name}: bus", "created (stereo)", "return bus"))
            ret_by_kind[kind] = (rid, name_by_rid.get(rid, rname))
            b = Builder(m, rid, dry, pos_by_rid.get(rid))
            builders.append((rid, name_by_rid.get(rid, rname), before_by_rid.get(rid, []), b))
            if kind == "delay":
                dp = _delay_params(ret)
                st = Stage(b, f"Return {rname}: ACE Delay", "tempo-synced delay return")
                pi = b.add(ADELAY)
                for k, v in dp.items():
                    b.set(pi, k, v)
                rows.append(st.done(f"tempo-synced, divisor {dp['Divisor']}, feedback {dp['Feedback']:g}%, LPF {dp['LPF']:g} Hz, 100% wet", [pi]))
            else:
                eq_bands, rp = _reverb_params(ret)
                _add_eq_stage(b, rows, f"Return {rname}", eq_bands, "reverb return low cut")
                st = Stage(b, f"Return {rname}: ACE Reverb", "reverb return")
                pi = b.add(AREVERB)
                for k, v in rp.items():
                    b.set(pi, k, v)
                rows.append(st.done(f"room size {rp['Room Size']:g}, 100% wet", [pi]))
            notes.extend(b.notes)

        # 3) Post-fader aux sends from tracks to return buses
        for i, t in enumerate(rec["tracks"]):
            rid = "0" if dry else track_rids.get(i)
            if rid is None:
                continue
            send_specs = []
            if t.get("send_a_db") is not None:
                send_specs.append(("reverb", float(t["send_a_db"])))
            delay_send = t.get("send_b_db", t.get("delay_send_db"))
            if delay_send is not None:
                send_specs.append(("delay", float(delay_send)))
            for kind, send_db in send_specs:
                target = ret_by_kind.get(kind)
                if target is None:
                    rows.append((f"NOT BUILT: {t['stem']} send -> {kind}", "return bus was not built", f"{kind} send"))
                    continue
                target_rid, target_name = target
                if dry:
                    rows.append((f"{t['stem']}: send -> {target_name}", f"{send_db:g} dB (post-fader)", f"{kind} send"))
                    continue
                have = obj(m, "track_get_info", id=rid).get("sends") or []
                if any(isinstance(x, dict) and str(x.get("targetRouteId")) == str(target_rid) for x in have):
                    # the person's own send: the engine would only change its level, and a rollback would remove it
                    rows.append((f"{t['stem']}: send -> {target_name}", f"already there, its level left as it is "
                                 f"(the recipe says {send_db:g} dB)", f"{kind} send"))
                    continue
                try:
                    res = obj(m, "track_add_send", id=rid, targetId=target_rid, db=send_db, postFader=True, enabled=True)
                except MCPToolError as e:
                    notes.append(f"{t['stem']} send -> {target_name}: could not add send ({e})")
                    rows.append((f"NOT BUILT: {t['stem']} send -> {target_name}", f"could not add send ({e})", f"{kind} send"))
                    continue
                send_obj = res.get("send") if isinstance(res.get("send"), dict) else {}
                send_idx = send_obj.get("sendIndex", send_obj.get("index"))     # the engine names it sendIndex
                if send_idx is None:
                    raise MCPError(f"track_add_send: added send from {t['stem']} to {target_name} without returning "
                                   "its index, so it may be left in place: look at the track's sends")
                if res.get("created") is False:          # appeared since the check above: it is not ours to remove
                    rows.append((f"{t['stem']}: send -> {target_name}", f"already there, set to {send_db:g} dB",
                                 f"{kind} send"))
                    continue
                added_sends.append((rid, name_by_rid.get(rid, t["stem"]), int(send_idx), target_rid, target_name))
                rows.append((f"{t['stem']}: send -> {target_name}", f"{send_db:g} dB (post-fader)", f"{kind} send"))

        if not dry and existing == "bypass":
            any_others = any(others_by_rid.get(rid) for rid, _, _, _ in builders)
            if any_others and incomplete(rows):
                notes.append("Your own plug-ins were NOT bypassed, because the strips above are incomplete: "
                             "switch them off by hand once the strips are finished.")
            elif any_others:
                for rid, rname, before_r, b_r in builders:
                    others = others_by_rid.get(rid, [])
                    if not others:
                        continue
                    now = _existing(m, rid)
                    new_idx = {pi for pi, _ in b_r.added if pi is not None}
                    old_now = [p for p in now if int(p["index"]) not in new_idx]
                    if len(old_now) != len(before_r):
                        raise MCPError(f"{rname} changed while the strips were being built")
                    for was, cur in zip(before_r, old_now):
                        if was in others and cur.get("enabled", True):
                            bypassed.append((rid, int(was["index"]), _name(was), int(cur["index"])))
                            m.call("plugin_set_enabled", id=rid, pluginIndex=int(cur["index"]), enabled=False)
    except BaseException as e:
        if dry or isinstance(e, SystemExit):
            raise
        all_problems = []
        total_added = sum(1 for _, _, _, b_r in builders for pi, _ in b_r.added if pi is not None)
        for rid, stem_name, send_idx, target_rid, target_name in reversed(added_sends):
            try:
                m.call("track_remove_send", id=rid, sendIndex=send_idx, targetId=target_rid)
            except Exception as e2:
                all_problems.append(f"could not remove send {send_idx} on {stem_name} -> {target_name}: {e2}")
        for rid, rname, before_r, b_r in reversed(builders):
            bp_r = [(o, n) for r2, o, n, _ in bypassed if r2 == rid]
            all_problems.extend(_rollback(m, rid, before_r, b_r, bp_r, route_name=rname))
        for bus_rid, bus_name in reversed(created_buses):
            try:
                m.call("track_remove", track_id=bus_rid, confirm=True)
            except Exception as e2:
                all_problems.append(f"created return bus {bus_name} ({bus_rid}) was left in place: {e2}")
        why = str(e) if isinstance(e, MCPError) else ("interrupted" if isinstance(e, KeyboardInterrupt) else f"{type(e).__name__}: {e}")
        summary_parts = [f"{total_added} plug-in(s) removed"]
        if added_sends:
            summary_parts.append(f"{len(added_sends)} send(s) removed")
        if created_buses:
            summary_parts.append(f"{len(created_buses)} return bus(es) removed")
        summary_parts.append("your own plug-ins as they were")
        if not all_problems:
            raise MCPError(f"The strips were NOT built: {why}. Everything this run had changed was taken back out "
                           f"({', '.join(summary_parts)}).") from e
        raise MCPError(f"The strips were NOT built: {why}. It could not take everything back out: "
                       + "; ".join(all_problems)) from e
    return rows, notes


def _numbered_snapshot(session_path, out_path=None):
    """A new .ardour snapshot path beside the original (never overwriting the original or earlier snapshots)."""
    from pathlib import Path
    src = Path(session_path)
    base = Path(out_path) if out_path else src.with_name(f"{src.stem}-chain.ardour")
    if base.resolve() != src.resolve() and not base.exists():
        return base
    stem = base.stem
    for n in range(2, 1000):
        cand = base.with_name(f"{stem}-{n}.ardour")
        if cand.resolve() != src.resolve() and not cand.exists():
            return cand
    raise RuntimeError(f"could not find a free snapshot name beside {base}")


def _snapshot_writer(root, sr):
    """Build an als2ardour.Writer whose ID counter starts past every existing ID in `root`."""
    from pathlib import Path
    from hypnomix.project import als2ardour as A2A
    from hypnomix.project import ardour_edit as AE
    w = A2A.Writer({"tempo": None}, Path("."), int(sr), [], name=root.get("name", "Session"))
    w.ids.n = AE._next_id(root) - 1
    return w


def _route_channels(route_el):
    """Channel count of a route from its Output IO audio ports (defaults to 2)."""
    for io in route_el.findall("IO"):
        if io.get("direction") == "Output":
            n = sum(1 for p in io.findall("Port") if p.get("type") == "audio")
            if n > 0:
                return n
    return 2


def _append_lv2_processor(writer, route_el, dev, params):
    """Insert an LV2 <Processor> element on `route_el` before the fader (amp) or HypnoMix meter using als_devices.write."""
    import xml.etree.ElementTree as ET
    from hypnomix.project import als_devices as AD
    _, _, shown = dev
    tmp = ET.Element("_tmp")
    pr = AD.write(tmp, AD.Plan(shown, params, active=True), writer.ids, channels=_route_channels(route_el))
    children = list(route_el)
    idx = len(children)
    for i, ch in enumerate(children):
        if ch.tag == "Processor" and (ch.get("type") == "amp" or any(
                str(ch.get("name", "")).lower().startswith(n.lower()) for n in METERS)):
            idx = i
            break
    route_el.insert(idx, pr)
    return pr


def _ensure_return_bus(writer, root, name):
    """Find an existing bus matching `name` or create a new stereo return bus in <Routes> using als2ardour.Writer.route."""
    import xml.etree.ElementTree as ET
    routes_el = root.find("Routes")
    if routes_el is None:
        routes_el = ET.SubElement(root, "Routes")
    key = _track_key(name)
    max_order = 0
    for rt in routes_el.findall("Route"):
        pi = rt.find("PresentationInfo")
        if pi is not None and (pi.get("order") or "").isdigit():
            max_order = max(max_order, int(pi.get("order")))
        if rt.get("name") == "Master":
            continue
        if _track_key(rt.get("name")) == key:
            return rt
    tr = {"ardour_name": name, "is_return": True, "solo": False, "muted": False,
          "pan": 0.0, "volume": 1.0, "auto": {}}
    return writer.route(routes_el, tr, "bus", order=max_order + 1, out_to="Master", n_in=2)


def _append_intsend(writer, route_el, target_route_el, send_db):
    """Insert a post-fader internal aux send (<Processor type='intsend'>) right after Amp using als2ardour.Writer.send."""
    import xml.etree.ElementTree as ET
    from hypnomix.project import ardour_edit as AE
    used = [int(p.get("bitslot")) for p in route_el.findall("Processor")
            if p.get("type") == "intsend" and (p.get("bitslot") or "").isdigit()]
    bitslot = max(used, default=-1) + 1
    tmp = ET.Element("_tmp")
    writer.send(tmp, {
        "target_name": target_route_el.get("name", ""),
        "target_id": target_route_el.get("id", ""),
        "bitslot": bitslot,
        "value": AE.lin(float(send_db)),
    })
    pr = tmp[0]
    children = list(route_el)
    idx = len(children)
    for i, ch in enumerate(children):
        if ch.tag == "Processor" and ch.get("type") == "amp":
            idx = i + 1
            while idx < len(children) and children[idx].tag == "Processor" and children[idx].get("type") == "intsend":
                idx += 1
            break
    route_el.insert(idx, pr)
    return pr


def write_strips_snapshot(session_path, recipe, out_path=None, dry=False):
    """Write channel strips (ACE EQ, ACE Compressor, gentle ACE Expander on noisy vocals/drums, HypnoMix Utility)
    and return buses (tempo-synced ACE Delay, ACE EQ low cut + ACE Reverb) into a NEW .ardour snapshot."""
    import sys
    from pathlib import Path
    from hypnomix import project as PJ
    from hypnomix.project import ardour_edit as AE
    src = Path(session_path)
    if not src.is_file() or src.suffix.lower() != ".ardour":
        print(f"not a HypnoMix Studio session file (.ardour): {src}", file=sys.stderr)
        raise SystemExit(2)
    rec = _load_recipe(recipe)
    try:
        p = PJ.load(src)
    except (Exception, SystemExit) as e:
        print(f"could not read session {src}: {e}", file=sys.stderr)
        raise SystemExit(2)
    root = p.native
    writer = None if dry else _snapshot_writer(root, p.sample_rate)
    tracks = {_track_key(t.name): t for t in p.tracks if t.kind == "audio"}
    # create/locate return buses first so tracks can send to them
    ret_buses = {}
    out_lines = []
    for kind, ret in _plan_returns(rec):
        rname = ret.get("name") or ("Delay" if kind == "delay" else "Reverb")
        if not dry:
            rt_el = _ensure_return_bus(writer, root, rname)
            ret_buses[kind] = rt_el
        if kind == "delay":
            dp = _delay_params(ret)
            if not dry:
                _append_lv2_processor(writer, rt_el, ADELAY, dp)
            out_lines.append(f"- Return {rname}: ACE Delay (tempo-synced, divisor {dp['Divisor']}, "
                             f"feedback {dp['Feedback']:g}%, LPF {dp['LPF']:g} Hz, 100% wet)")
        else:
            eq_bands, rp = _reverb_params(ret)
            if not dry:
                for eqp in _eq_params_list(eq_bands):
                    _append_lv2_processor(writer, rt_el, AEQ, eqp)
                _append_lv2_processor(writer, rt_el, AREVERB, rp)
            out_lines.append(f"- Return {rname}: ACE EQ (high-pass {eq_bands[0]['freq']:g} Hz) + "
                             f"ACE Reverb (room size {rp['Room Size']:g}, 100% wet)")
    track_lines = []
    for t in rec["tracks"]:
        tr = _match_track(t["stem"], tracks)
        if tr is None:
            track_lines.append(f"- {t['stem']}: no track with that name in the session (name the track after the stem)")
            continue
        rt_el = tr.native
        done = []
        for dev in _ordered_devices(t):
            if dev.get("device") == "EQ Eight" and dev.get("bands"):
                bands = [dict(type=LIVE_EQ_NAMES[x["type"]], freq=x["freq_hz"], gain=x["gain_db"], q=x["q"])
                         for x in dev["bands"] if x["type"] in LIVE_EQ_NAMES]
                if bands:
                    if not dry:
                        for eqp in _eq_params_list(bands):
                            _append_lv2_processor(writer, rt_el, AEQ, eqp)
                    done.append(f"ACE EQ ({len(bands)} bands)")
            elif dev.get("device") == "Compressor":
                cp = {
                    "Threshold": float(dev["threshold_db"]), "Ratio": float(dev["ratio"]),
                    "Attack": float(dev["attack_ms"]), "Release": float(dev["release_ms"]),
                    "Knee": round(float(dev.get("knee_db", 6)) / 6.0, 3),
                    "Makeup": float(dev.get("makeup_db", 0.0)), "Sidechain": 0, "Enable": 1,
                }
                if not dry:
                    _append_lv2_processor(writer, rt_el, ACOMP, cp)
                done.append(f"ACE Compressor {dev['ratio']}:1 @ {dev['threshold_db']} dB")
            elif dev.get("device") in ("Expander", "Gate"):
                ep = _expander_params(t, None if dev.get("_auto") else dev)
                if not dry:
                    _append_lv2_processor(writer, rt_el, AEXP, ep)
                done.append(f"ACE Expander {ep['Ratio']:g}:1 @ {ep['Threshold']:g} dB (gentle, <= {EXPANDER_MAX_RANGE_DB:g} dB)")
            elif dev.get("device") == "Utility":
                if not dry:
                    _append_lv2_processor(writer, rt_el, UTILITY, {"Gain": float(dev["gain_db"]), "Enable": 1})
                done.append(f"Hypnomix Utility {dev['gain_db']:+.1f} dB")
        if not dry and isinstance(t.get("pan"), (int, float)):
            try:
                AE.pan(tr, t["pan"])
            except ValueError:
                pass
        if not dry and t.get("send_a_db") is not None and "reverb" in ret_buses:
            _append_intsend(writer, rt_el, ret_buses["reverb"], t["send_a_db"])
        delay_send = t.get("send_b_db", t.get("delay_send_db"))
        if not dry and delay_send is not None and "delay" in ret_buses:
            _append_intsend(writer, rt_el, ret_buses["delay"], delay_send)
        track_lines.append(f"- {t['stem']}: " + (", ".join(done) or "nothing to add")
                           + (f"; pan {t['pan']}" if isinstance(t.get("pan"), (int, float)) else "")
                           + (f"; reverb send {t['send_a_db']} dB" if t.get("send_a_db") is not None else "")
                           + (f"; delay send {delay_send} dB" if delay_send is not None else ""))
    written = None
    if not dry:
        written = AE.save(p, _numbered_snapshot(src, out_path))
    return written, track_lines + out_lines


def main_ardour(a, plan_master):
    """`hypnomix chain master BOUNCE --ardour` or `hypnomix chain strips recipe.json --ardour [--session S.ardour]`."""
    import sys
    from pathlib import Path
    if a.cmd == "strips":
        if getattr(a, "session", None):
            written, lines = write_strips_snapshot(a.session, a.recipe, getattr(a, "out", None), a.dry_run)
            if written is not None:
                print(f"New snapshot written: {written}", file=sys.stderr)
            print("\n".join(lines))
            return written, lines
        m = None
        if not a.dry_run:
            try:
                m = MCP(getattr(a, "mcp_url", None) or URL)
                info = m.ping()
            except MCPError as e:
                sys.exit(f"HypnoMix Studio isn't answering at {getattr(a, 'mcp_url', None) or URL}: open the session in HypnoMix Studio "
                         f"(its MCP server is switched on in Preferences → Control Surfaces → MCPHttp) or start hypnomix-engine. ({e})")
            name = info.get("name") if isinstance(info, dict) else None
            print(f"HypnoMix Studio session {name or '(open)'}: building channel strips and return buses over MCP; "
                  f"if a step fails, what this run added is taken back out.", file=sys.stderr)
        try:
            rows, notes = build_strips(m, a.recipe, getattr(a, "existing", "refuse"), a.dry_run)
        except MCPError as e:
            sys.exit(str(e))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            sys.exit(f"The engine's answer was not what HypnoMix Studio sends ({type(e).__name__}: {e}); nothing was changed.")
        md = [f"# Channel strips and return buses in HypnoMix Studio{' (plan only)' if a.dry_run else ''}", "",
              "| strip / plug-in | settings | why |", "|---|---|---|", *[f"| {d} | {s} | {w} |" for d, s, w in rows]]
        if notes:
            md += ["", "Notes:", *[f"- {n}" for n in notes]]
        print("\n".join(md))
        if incomplete(rows):
            sys.exit("The strips are incomplete: the rows marked NOT BUILT or NOT SET above were not done (see the notes). "
                     "Remove any plug-ins this run added before running again, or finish the missing parts by hand.")
        return rows, notes
    m = None
    if not a.dry_run:
        try:
            m = MCP(getattr(a, "mcp_url", None) or URL)
            info = m.ping()
        except MCPError as e:
            sys.exit(f"HypnoMix Studio isn't answering at {getattr(a, 'mcp_url', None) or URL}: open the session in HypnoMix Studio "
                     f"(its MCP server is switched on in Preferences → Control Surfaces → MCPHttp) or start hypnomix-engine. ({e})")
        name = info.get("name") if isinstance(info, dict) else None
        print(f"HypnoMix Studio session {name or '(open)'}: the chain is built on the master bus; if a step fails, what this "
              f"run added is taken back out.", file=sys.stderr)
    print(f"analysing {Path(a.bounce).name} …", file=sys.stderr)
    plan, ctx = plan_master(a.bounce, a.target, a.ceiling, a.reference, a.match, a.warmth, a.width)
    try:
        rows, notes = build_master(m, plan, a.existing, a.dry_run)
    except MCPError as e:
        sys.exit(str(e))
    except (KeyError, TypeError, ValueError, AttributeError) as e:      # a reply that is not what Hypnomix sends, before any change
        sys.exit(f"The engine's answer was not what HypnoMix Studio sends ({type(e).__name__}: {e}); nothing was changed.")
    md = [f"# Mastering chain on the HypnoMix Studio master bus{' (plan only)' if a.dry_run else ''}", "",
          "| plug-in | settings | why |", "|---|---|---|", *[f"| {d} | {s} | {w} |" for d, s, w in rows]]
    if notes:
        md += ["", "Notes:", *[f"- {n}" for n in notes]]
    if getattr(a, "verify", False):
        md += ["", "--verify isn't available in HypnoMix Studio yet (it needs an export over MCP). HypnoMix Main's "
               "Match target turns the chain to the song card's loudness while the song plays."]
    print("\n".join(md))
    if incomplete(rows):
        sys.exit("The chain is incomplete: the rows marked NOT BUILT or NOT SET above were not done (see the notes). "
                 "What was built is on the master bus and your own plug-ins were left as they were. Finish the missing "
                 "parts by hand; or, to build it again once the cause is fixed, first remove the plug-ins this run "
                 "added from the master strip (every row above that is not marked NOT BUILT), because running it again "
                 "on top of them would build the chain twice.")
    return rows, notes
