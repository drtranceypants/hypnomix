"""Every command the HypnoDAW page and the app send to the engine exists in the engine that ships, with arguments it knows.

tests/fixtures/engine_tools_0.6.2.json is the tool list the shipped engine gives (tools/list): names, arguments, the
required ones, the allowed words where an argument takes only certain words, and what an argument that is itself an object
or a list of objects holds ("inside"). A call to a command that isn't there was
often swallowed by an empty catch, so a track came in without its instrument and nobody was told; this finds such a call
without an engine. With a new engine, write the file again from its own tools/list.
"""
import ast
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js"
TOOLS = json.loads((ROOT / "tests" / "fixtures" / "engine_tools_0.6.2.json").read_text(encoding="utf-8"))

# commands of older or later engines. Each use asks first whether the engine has it and does something else when not.
ONLY_WHEN_THERE = {
    "plugin_add": "live.js addPlugin: the shipped engine gets plugin_add_by_plugin_id",
    "region_set_clip_envelope": "clip_envelopes.js: automation_write, region_set_pitch",
    "scene_cancel": "clips.js: the clips are taken back one by one",
    "cue_cancel": "clips.js: cue_unbang",
    "midi_list_ports": "io_routing.js: midi_ports_list",
    "track_set_audio_from": "io_routing.js: track_connect_input",
    "midi_track_connect_output": "io_routing.js: says that this engine can't",
    "midi_track_disconnect_output": "io_routing.js: says that this engine can't",
    "track_set_fader": "mixer.js: track_set_fader_db",
    "session_set_metadata": "mixer.js: the frozen notes are kept by the page",
    "rack_set_chain_gain": "racks.js: rack_set_chain",
    "cue_clear": "session_record.js: cue_set_clip with clear",
    "cue_set_region": "session_record.js: cue_set_clip",
    "track_set_name": "slice_midi.js: track_rename",
    "region_set_color": "store.js: a clip's colour is the page's own",
    "region_rename": "time_ops.js: region/rename",
}
NOT_THE_ENGINE = {"slice_to_sampler"}                               # a tool of the assistant, in chat_core.js
TYPE_GUESSED = {"plugin_add_by_unique_id"}                          # its list says `type` is required; the engine works it out

CALL = re.compile(r"""(?<![\w$])(?:[\w$.]*\.)?(call|callTool|mcpCall|engineCall|tool)\(\s*['"]([a-z][a-z0-9]*(?:_[a-z0-9]+)+)['"]""")
ASK = re.compile(r"""(?:\bhas|\bhasTool|[tT]ools(?:List)?\.includes)\(\s*['"]([a-z][a-z0-9]*(?:_[a-z0-9]+)+)['"]""")


def _parts(s, i):
    """the parts between the bracket at s[i] and the one that closes it, split at the commas (comments left out)"""
    out, cur, depth, quote, j = [], "", 0, None, i
    while j < len(s):
        c = s[j]
        if quote:
            cur += c
            if c == "\\":
                j += 1
                cur += s[j]
            elif c == quote:
                quote = None
        elif s.startswith("/*", j):
            j = s.index("*/", j) + 1
        elif s.startswith("//", j):
            j = s.index("\n", j)
        elif c in "'\"`":
            quote = c
            cur += c
        elif c in "({[":
            depth += 1
            cur += c if depth > 1 else ""
        elif c in ")}]":
            depth -= 1
            if depth == 0:
                return [p.strip() for p in out + [cur] if p.strip()]
            cur += c
        elif c == "," and depth == 1:
            out.append(cur)
            cur = ""
        else:
            cur += c
        j += 1
    raise AssertionError("a bracket that never closes")


def _keys(literal):
    """the names in an object literal, with what they are set to; and whether it also takes in others (...rest)"""
    keys, open_end = {}, False
    for p in _parts(literal, 0):
        k = re.match(r"""['"]?([\w$]+)['"]?\s*(?::\s*(.*))?$""", p, re.S)
        if p.startswith("...") or not k:
            open_end = True
        else:
            keys[k.group(1)] = k.group(2)
    return keys, open_end


def _inside(value, spec, at):
    """faults in an argument that is an object, or a list of them written as [{...}] or as xs.map((x) => ({...}))"""
    value = (value or "").strip()
    start = 0 if value.startswith("{") else next((m.end() - 1 for m in [re.match(r"[\w$.]+\.map\([^=]*=>\s*\(\{|\[\s*\{", value)] if m), None)
    if start is None:                                                 # a variable, a function's answer: not known here
        return []
    keys, open_end = _keys(value[start:])
    out = []
    if set(keys) - set(spec["args"]):
        out.append(f"{at}: does not know {sorted(set(keys) - set(spec['args']))}")
    if set(spec["required"]) - set(keys) and not open_end:
        out.append(f"{at}: needs {sorted(set(spec['required']) - set(keys))}")
    for k, inner in spec.get("inside", {}).items():
        out += _inside(keys.get(k), inner, f"{at}.{k}")
    return out


def faults(source, where):
    out = []
    for m in CALL.finditer(source):
        name = m.group(2)
        at = f"{where}:{source.count(chr(10), 0, m.start()) + 1} {name}"
        if name not in TOOLS:
            if name not in ONLY_WHEN_THERE:
                out.append(f"{at}: the engine has no such command")
            continue
        spec = TOOLS[name]
        args = _parts(source, source.index("(", m.start(1)))
        if len(args) < 2:
            if spec["required"]:
                out.append(f"{at}: needs {spec['required']}")
            continue
        if not args[1].startswith("{"):                              # a variable: not known here
            continue
        keys, open_end = _keys(args[1])
        unknown = sorted(set(keys) - set(spec["args"]))
        if unknown:
            out.append(f"{at}: does not know {unknown}")
        missing = sorted(set(spec["required"]) - set(keys))
        if missing and not open_end and not (name in TYPE_GUESSED and missing == ["type"]):
            out.append(f"{at}: needs {missing}")
        for k, words in spec.get("values", {}).items():
            word = re.fullmatch(r"""['"]([^'"]*)['"]""", keys.get(k) or "")
            if word and word.group(1) not in words:
                out.append(f"{at}: {k} can't be {word.group(1)!r}, only {words}")
        for k, inner in spec.get("inside", {}).items():
            out += _inside(keys.get(k), inner, f"{at} {k}")
    return out


# the app's side: older engines' names, tried only when the engine has them or has refused the others
PY_ONLY_WHEN_THERE = {"plugin_add", "plugin_get_params", "export_cancel"}
SENDERS = {"_engine_call", "_tool", "call_tool"}                     # (engine, "command", {...})
CAMEL = {"audio_set_device"}                                         # takes bufferSize as well as buffer_size


def python_faults(source, where):
    out = []
    for n in ast.walk(ast.parse(source)):
        if not isinstance(n, ast.Call):
            continue
        if (n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")) not in SENDERS or len(n.args) < 2:
            continue
        name = n.args[1].value if isinstance(n.args[1], ast.Constant) else None
        if not isinstance(name, str) or name in PY_ONLY_WHEN_THERE:
            continue
        at = f"{where}:{n.lineno} {name}"
        if name not in TOOLS:
            out.append(f"{at}: the engine has no such command")
            continue
        a = n.args[2] if len(n.args) > 2 else None
        if isinstance(a, ast.Dict) and all(isinstance(k, ast.Constant) for k in a.keys) and name not in CAMEL:
            keys = {k.value for k in a.keys}
            unknown, missing = keys - set(TOOLS[name]["args"]), set(TOOLS[name]["required"]) - keys
            if unknown or missing:
                out.append(f"{at}: does not know {sorted(unknown)}, needs {sorted(missing)}")
    return out


class EngineToolCalls(unittest.TestCase):
    def test_the_app_s_own_calls_fit_too(self):
        found, seen = [], 0
        for f in sorted((ROOT / "hypnomix" / "app").glob("*.py")):
            if f.name == "mcp.py":                                   # there _tool describes a tool of ours
                continue
            s = f.read_text(encoding="utf-8")
            seen += s.count("_engine_call(") + s.count("_tool(engine")
            found += python_faults(s, f.name)
        self.assertEqual(found, [])
        self.assertGreater(seen, 40)
        self.assertEqual(len(python_faults('_engine_call(e, "plugin_list", {"search": 1})\n_tool(e, "ab_use_playlist", {"track": 1})', "x.py")), 2)

    def test_every_call_fits_the_engine_that_ships(self):
        found = []
        for f in sorted(JS.glob("*.js")):
            found += faults(f.read_text(encoding="utf-8"), f.name)
        self.assertEqual(found, [])

    def test_a_question_about_a_missing_command_is_a_known_one(self):
        # has('plugins_add') is always "no": what it guards never runs
        found = []
        for f in sorted(JS.glob("*.js")):
            for name in ASK.findall(f.read_text(encoding="utf-8")):
                if name not in TOOLS and name not in ONLY_WHEN_THERE and name not in NOT_THE_ENGINE:
                    found.append(f"{f.name}: {name}")
        self.assertEqual(found, [])

    def test_the_list_of_exceptions_is_up_to_date(self):
        used = set()
        for f in sorted(JS.glob("*.js")):
            s = f.read_text(encoding="utf-8")
            used |= {m.group(2) for m in CALL.finditer(s)} | set(ASK.findall(s))
        self.assertEqual(sorted(set(ONLY_WHEN_THERE) - used), [])
        self.assertEqual(sorted(set(ONLY_WHEN_THERE) & set(TOOLS)), [], "the engine has these now")

    def test_it_finds_the_faults_it_is_for(self):
        for bad, why in (
            ("await M.call('plugins_add', { track: t, plugin: u });", "no such command"),
            ("await HX.mcp.call('tracks_add', { type: 'bus', count: 1 });", "type can't be 'bus'"),
            ("M.call('plugin_set_property', { track: 1, plugin: 0, property: p, value: v })", "does not know"),
            ("M.call('track_set_mute', { id })", "needs ['value']"),
            ("M.call('track_set_mute')", "needs ['id', 'value']"),
            ("M.call('midi_note_import_json_into_region', { regionId: r, midi: { midi_events: n.map((x) => ({ note: x.p, bar: 1 })) } })",
             "midi.midi_events: does not know ['note']"),
            ("M.call('midi_cc_write', { region_id: r, points: [{ beat: 1 }] })", "points: needs ['value']"),
        ):
            got = faults(bad, "x.js")
            self.assertTrue(got and why in " ".join(got), (bad, got))
        self.assertEqual(faults("M.call('track_set_mute', { id: 'a)b', /* , c */ value: f(1, 2) })", "x.js"), [])
        self.assertEqual(faults("M.call('track_set_mute', { id, ...rest })", "x.js"), [])


if __name__ == "__main__":
    unittest.main()
