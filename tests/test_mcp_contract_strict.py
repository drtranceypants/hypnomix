"""Layer 1 Pre-Deployment QA Gate: Strict JS/Python <-> C++ MCP Contract Verification.

Always runs in CI (pure Python stdlib unittest.TestCase, zero external deps):
  1. Scans ALL `hypnomix/app/daw/js/*.js` and `hypnomix/app/*.py` files.
  2. Extracts static literal calls to:
       - `HX.mcp.call('<tool>', { ... })`, `HX.mcp.call(mcpToolName('<tool>'), { ... })`
       - `step('<tool>', { ... })`, `call('<tool>', { ... })`, `mcpCall('<tool>', { ... })`, `quiet('<tool>', { ... })`
       - Python AST `("tools/call", {"name": "...", "arguments": {...}})` and `*_mcp_call(...)`
       - `HX.live({ ..., param: '<p>' })` and `HX.edit({ ..., param: '<p>' })`
  3. Validates every `HX.live` / `HX.edit` `param` is handled in `store.js` (or `live.js` / `regions.js` / `HX.opHandlers`).
  4. Enforces regression guards for every Tier-0 tool/argument seam bug.
  5. When the engine C++ source tree is available (via `HYPNOMIX_TEST_ENGINE_SRC`, `HYPNOMIX_ENGINE_SRC`,
     or sibling `../hypnomix-daw-v060` / `../hypnomix-daw`), parses `libs/surfaces/mcp_http/tools_json.inc`
     AND every `hx2_unknown_args(...)` allowlist in `mcp_http_server.cc` and asserts that EVERY static JS
     and Python MCP tool name + object-literal top-level key is accepted by the C++ allowlist (catching
     `-32602 Unknown argument` mismatches before deployment).
"""
from __future__ import annotations

import ast
import json
import os
import re
import unittest
from pathlib import Path


def _repo_root() -> Path:
    override = os.environ.get("HYPNOMIX_ROOT") or os.environ.get("HYPNOMIX_QA_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[1]


def _find_engine_src(root: Path) -> Path | None:
    for env_key in ("HYPNOMIX_TEST_ENGINE_SRC", "HYPNOMIX_ENGINE_SRC"):
        val = os.environ.get(env_key)
        if val:
            p = Path(val).expanduser().resolve()
            if (p / "libs" / "surfaces" / "mcp_http" / "tools_json.inc").is_file():
                return p
    for sibling in ("hypnomix-daw-v060", "hypnomix-daw"):
        cand = root.parent / sibling
        if (cand / "libs" / "surfaces" / "mcp_http" / "tools_json.inc").is_file():
            return cand
    return None


# Fast C-engine tokenizer for stripping JS comments while preserving strings and line numbers.
_JS_TOK_RE = re.compile(
    r'"(?:\\.|[^"\\\n])*"'
    r"|'(?:\\.|[^'\\\n])*'"
    r"|`(?:\\.|[^`\\])*`"
    r"|//[^\n]*"
    r"|/\*[\s\S]*?\*/"
)

_OBJ_KEY_RE = re.compile(
    r'(?:"([^"]+)"|\'([^\']+)\'|([A-Za-z_$][A-Za-z0-9_$]*))\s*([:,}]|$)'
)

# Matches:
#   HX.mcp.call('tool', { ... })
#   HX.mcp.call(mcpToolName('tool'), { ... })
#   step('tool', { ... }) / call('tool', { ... }) / callTool('tool', { ... }) / mcpCall(...) / quiet(...)
_JS_CALL_RE = re.compile(
    r"\b(HX\.mcp\.call|callTool|step|mcpCall|quiet|call)\s*\(\s*"
    r"(?:mcpToolName\s*\(\s*)?"
    r"['\"]([a-z][a-z0-9_/]+)['\"]\s*\)?\s*"
    r"(?:,\s*(\{|args\b))?"
)

_LIVE_EDIT_RE = re.compile(
    r"\bHX\.(live|edit)\s*\(\s*\{([^{}]*?)\}"
)

_PARAM_KEY_RE = re.compile(r"\bparam\s*:\s*['\"]([A-Za-z0-9_]+)['\"]")

_GUARD_FN_NAMES = (
    "has",
    "includes",
    "hasTool",
    "hasEngineTool",
    "hasDeclaredTool",
    "mcpHasTool",
    "mcpHasExplicit",
    "mcpHas",
)


def strip_js_comments(text: str) -> str:
    """Strip // and /* ... */ comments while keeping string literals and line counts intact."""
    def _repl(m: re.Match[str]) -> str:
        s = m.group(0)
        if s.startswith("//"):
            return ""
        if s.startswith("/*"):
            return "\n" * s.count("\n")
        return s
    return _JS_TOK_RE.sub(_repl, text)


def _extract_balanced_brace_body(code: str, open_brace_idx: int) -> str:
    """Given index right after '{', return contents up to its matching '}'."""
    depth = 1
    i = open_brace_idx
    n = len(code)
    while i < n and depth > 0:
        ch = code[i]
        if ch in "\"'`":
            q = ch
            i += 1
            while i < n and code[i] != q:
                i += 2 if code[i] == "\\" else 1
            i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return code[open_brace_idx:i]
        i += 1
    return code[open_brace_idx:i]


def extract_top_level_object_keys(obj_src: str) -> list[str]:
    """Return top-level property keys from a JS object literal body (without outer braces)."""
    keys: list[str] = []
    depth = 0
    i = 0
    n = len(obj_src)
    while i < n and obj_src[i] in " \t\r\n,":
        i += 1
    while i < n:
        if depth == 0:
            if obj_src.startswith("...", i):
                i += 3
            else:
                m = _OBJ_KEY_RE.match(obj_src, i)
                if m:
                    key = m.group(1) or m.group(2) or m.group(3)
                    delim = m.group(4)
                    if delim == ":" or (
                        delim in (",", "}", "")
                        and key not in ("true", "false", "null", "undefined")
                    ):
                        keys.append(key)
                    i = m.end()
                    if delim in ("}", ""):
                        break
                    if delim == ",":
                        while i < n and obj_src[i] in " \t\r\n,":
                            i += 1
                        continue
        while i < n:
            ch = obj_src[i]
            if ch in "\"'`":
                q = ch
                i += 1
                while i < n and obj_src[i] != q:
                    i += 2 if obj_src[i] == "\\" else 1
                i += 1
            elif ch in "{([":
                depth += 1
                i += 1
            elif ch in "})]":
                if depth == 0:
                    return keys
                depth -= 1
                i += 1
            elif ch == "," and depth == 0:
                i += 1
                while i < n and obj_src[i] in " \t\r\n,":
                    i += 1
                break
            else:
                i += 1
    return keys


def _is_capability_guarded(code: str, match_start: int, tool: str) -> bool:
    """Return True if the call site is guarded by an explicit runtime tool-existence check."""
    ctx = code[max(0, match_start - 400):match_start]
    alt = tool.replace("/", "_") if "/" in tool else tool.replace("_", "/", 1)
    for cand in (tool, alt):
        esc = re.escape(cand)
        if re.search(
            r"(?:" + "|".join(_GUARD_FN_NAMES) + r")\s*\(\s*['\"]" + esc + r"['\"]",
            ctx,
        ):
            return True
    # Local boolean guard like `if (hasSceneCancel) { ... HX.mcp.call('scene_cancel', ...) }`
    if re.search(r"if\s*\(\s*has[A-Z]\w*\s*\)", ctx[-180:]):
        return True
    return False


def extract_js_mcp_calls(js_path: Path) -> list[dict]:
    """Extract static MCP calls from a JS file."""
    code = strip_js_comments(js_path.read_text(encoding="utf-8"))
    out: list[dict] = []
    for m in _JS_CALL_RE.finditer(code):
        callee, tool, arg_tok = m.group(1), m.group(2), m.group(3)
        # Skip method calls like `fn.call('foo_bar', ...)` unless it's `HX.mcp.call`
        if callee != "HX.mcp.call" and m.start() > 0 and code[m.start() - 1] in ".$":
            continue
        if "_" not in tool and "/" not in tool:
            continue
        line = code.count("\n", 0, m.start()) + 1
        keys: list[str] = []
        if arg_tok == "{":
            body = _extract_balanced_brace_body(code, m.end())
            keys = extract_top_level_object_keys(body)
        elif arg_tok == "args":
            # Look back in the same immediate block for `const args = { ... };`
            lookback = code[max(0, m.start() - 400):m.start()]
            am = list(re.finditer(r"\b(?:const|let|var)\s+args\s*=\s*\{", lookback))
            if am:
                body = _extract_balanced_brace_body(lookback, am[-1].end())
                keys = extract_top_level_object_keys(body)
        out.append({
            "file": js_path.name,
            "line": line,
            "callee": callee,
            "tool": tool,
            "keys": keys,
            "guarded": _is_capability_guarded(code, m.start(), tool),
        })
    return out


def extract_py_mcp_calls(py_path: Path) -> list[dict]:
    """Extract static MCP tool calls from a Python file using AST."""
    src = py_path.read_text(encoding="utf-8")
    if not any(tok in src for tok in ("tools/call", "_mcp_call", "mcp_call", "_call_mcp", "call_tool", "_engine_call")):
        return []
    tree = ast.parse(src, filename=str(py_path))
    out: list[dict] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        # Pattern 1: rpc("tools/call", {"name": "...", "arguments": {...}})
        if (
            len(node.args) >= 2
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == "tools/call"
            and isinstance(node.args[1], ast.Dict)
        ):
            kv = {
                k.value: v
                for k, v in zip(node.args[1].keys, node.args[1].values)
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            }
            name_node = kv.get("name")
            if isinstance(name_node, ast.Constant) and isinstance(name_node.value, str):
                arg_keys: list[str] = []
                args_node = kv.get("arguments")
                if isinstance(args_node, ast.Dict):
                    arg_keys = [
                        k.value
                        for k in args_node.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)
                    ]
                out.append({
                    "file": py_path.name,
                    "line": node.lineno,
                    "tool": name_node.value,
                    "keys": arg_keys,
                    "guarded": False,
                })
            continue

        # Pattern 2: helper calls `_mcp_call("tool", {...})` / `mcp_call(...)` / `call_tool(...)`
        fn_name = ""
        if isinstance(node.func, ast.Name):
            fn_name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            fn_name = node.func.attr
        if fn_name in ("_mcp_call", "mcp_call", "_call_mcp", "call_tool", "_engine_call") and node.args:
            if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                tname = node.args[0].value
                if "_" not in tname and "/" not in tname:
                    continue
                arg_keys = []
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Dict):
                    arg_keys = [
                        k.value
                        for k in node.args[1].keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)
                    ]
                out.append({
                    "file": py_path.name,
                    "line": node.lineno,
                    "tool": tname,
                    "keys": arg_keys,
                    "guarded": False,
                })
    return out


def extract_hx_live_edit_params(js_dir: Path) -> list[dict]:
    """Return every static `HX.live({..., param: '<p>'})` and `HX.edit({..., param: '<p>'})` call."""
    hits: list[dict] = []
    for p in sorted(js_dir.glob("*.js")):
        code = strip_js_comments(p.read_text(encoding="utf-8"))
        for m in _LIVE_EDIT_RE.finditer(code):
            pm = _PARAM_KEY_RE.search(m.group(2))
            if not pm:
                continue
            hits.append({
                "file": p.name,
                "line": code.count("\n", 0, m.start()) + 1,
                "kind": m.group(1),
                "param": pm.group(1),
            })
    return hits


def collect_handled_store_params(js_dir: Path) -> set[str]:
    """Collect every `op.param` handled by `store.js`, `live.js`, `regions.js`, or `HX.opHandlers`."""
    handled: set[str] = set()
    store_src = strip_js_comments((js_dir / "store.js").read_text(encoding="utf-8"))
    handled.update(re.findall(r"case\s+['\"]([A-Za-z0-9_]+)['\"]\s*:", store_src))
    handled.update(re.findall(r"op\.param\s*===?\s*['\"]([A-Za-z0-9_]+)['\"]", store_src))

    live_path = js_dir / "live.js"
    if live_path.is_file():
        live_src = strip_js_comments(live_path.read_text(encoding="utf-8"))
        handled.update(re.findall(r"op\.param\s*===?\s*['\"]([A-Za-z0-9_]+)['\"]", live_src))
        handled.update(re.findall(r"case\s+['\"]([A-Za-z0-9_]+)['\"]\s*:", live_src))

    regions_path = js_dir / "regions.js"
    if regions_path.is_file():
        reg_src = strip_js_comments(regions_path.read_text(encoding="utf-8"))
        for m in re.finditer(r"new\s+Set\s*\(\s*\[([^\]]+)\]\s*\)", reg_src):
            handled.update(re.findall(r"['\"](region[A-Za-z0-9_]+)['\"]", m.group(1)))

    for p in sorted(js_dir.glob("*.js")):
        src = strip_js_comments(p.read_text(encoding="utf-8"))
        handled.update(re.findall(r"HX\.opHandlers\.([A-Za-z0-9_]+)\s*=", src))
        handled.update(re.findall(r"HX\.opHandlers\[['\"]([A-Za-z0-9_]+)['\"]\]\s*=", src))
    return handled


def parse_engine_cpp_contract(engine_src: Path) -> tuple[set[str], dict[str, set[str]], set[str]]:
    """Parse C++ `tools_json.inc` and `mcp_http_server.cc`.

    Returns:
        (known_tools, allowed_args_by_tool, strict_tools)
    where `allowed_args_by_tool[name]` is the union of `inputSchema.properties` and any
    `hx2_unknown_args` allowlist for that tool (normalized across `/` and `_`).
    """
    mcp_dir = engine_src / "libs" / "surfaces" / "mcp_http"
    tj = (mcp_dir / "tools_json.inc").read_text(encoding="utf-8")
    data = json.loads(tj[tj.find("{"):tj.rfind("}") + 1])
    schema_tools: dict[str, set[str]] = {}
    for entry in data.get("tools", []):
        props = set((entry.get("inputSchema") or {}).get("properties", {}).keys())
        schema_tools[entry["name"]] = props

    cc = (mcp_dir / "mcp_http_server.cc").read_text(encoding="utf-8")

    # Map C++ handler function name -> allowed argument keys from hx2_unknown_args(...)
    # AND explicit `params.arguments.<key>` reads inside non-strict handler bodies.
    func_strict_allowed: dict[str, set[str]] = {}
    for m in re.finditer(r"hx2_unknown_args\s*\([^,]+,\s*\{([^}]*)\}", cc):
        keys = set(re.findall(r'"([^"]+)"', m.group(1)))
        prefix = cc[max(0, m.start() - 4000):m.start()]
        fn_matches = list(re.finditer(r"(?m)^([a-zA-Z_][a-zA-Z0-9_]*)\s*\([^;]*\)\s*\{", prefix))
        if fn_matches:
            func_strict_allowed.setdefault(fn_matches[-1].group(1), set()).update(keys)

    func_param_reads: dict[str, set[str]] = {}
    for m in re.finditer(r'"params\.arguments\.([A-Za-z0-9_]+)"', cc):
        key = m.group(1)
        prefix = cc[max(0, m.start() - 5000):m.start()]
        fn_matches = list(re.finditer(r"(?m)^([a-zA-Z_][a-zA-Z0-9_]*)\s*\([^;]*\)\s*\{", prefix))
        if fn_matches:
            func_param_reads.setdefault(fn_matches[-1].group(1), set()).add(key)

    known_tools: set[str] = set(schema_tools.keys())
    allowed_by_tool: dict[str, set[str]] = {t: set(props) for t, props in schema_tools.items()}
    strict_tools: set[str] = set()

    for m in re.finditer(r"if\s*\(([^)]*(?:tool_name|\bname)\s*==[^)]*)\)\s*\{", cc):
        tnames = re.findall(r'(?:tool_name|\bname)\s*==\s*"([^"]+)"', m.group(1))
        body = _extract_balanced_brace_body(cc, m.end())
        matched_strict: set[str] = set()
        matched_reads: set[str] = set(re.findall(r'"params\.arguments\.([A-Za-z0-9_]+)"', body))
        for um in re.finditer(r"hx2_unknown_args\s*\([^,]+,\s*\{([^}]*)\}", body):
            matched_strict.update(re.findall(r'"([^"]+)"', um.group(1)))
        for callee in re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", body):
            if callee in func_strict_allowed:
                matched_strict.update(func_strict_allowed[callee])
            if callee in func_param_reads:
                matched_reads.update(func_param_reads[callee])
        for tn in tnames:
            for variant in (tn, tn.replace("/", "_")):
                known_tools.add(variant)
                if matched_strict:
                    strict_tools.add(variant)
                    allowed_by_tool.setdefault(variant, set()).update(matched_strict)
                else:
                    allowed_by_tool.setdefault(variant, set()).update(matched_reads)

    # Synchronize slash and underscore variants against schema_tools
    for tn in list(allowed_by_tool.keys()):
        u = tn.replace("/", "_")
        if u in schema_tools:
            allowed_by_tool[tn].update(schema_tools[u])
            allowed_by_tool[u].update(allowed_by_tool[tn])

    return known_tools, allowed_by_tool, strict_tools


class TestMcpContractParserSelfChecks(unittest.TestCase):
    """Prove the static contract parser itself catches bad keys and unknown params."""

    def test_top_level_object_key_extractor_ignores_nested_keys(self) -> None:
        src = "id: t.id, nested: { bad_inner: 1, arr: [{ deeper: 2 }] }, 'quoted_key': x, shorthand"
        self.assertEqual(
            extract_top_level_object_keys(src),
            ["id", "nested", "quoted_key", "shorthand"],
        )

    def test_comment_stripper_preserves_strings_and_removes_comments(self) -> None:
        js = "const a = '// keep'; // drop HX.mcp.call('fake_tool', { bad: 1 })\n/* block\ncomment */\nconst b = 1;"
        cleaned = strip_js_comments(js)
        self.assertIn("'// keep'", cleaned)
        self.assertNotIn("fake_tool", cleaned)
        self.assertEqual(cleaned.count("\n"), js.count("\n"))


class TestStoreParamContract(unittest.TestCase):
    """Verify every HX.live / HX.edit `param` is handled by store.js (no dead `'vol'` or typos)."""

    def test_every_hx_live_and_edit_param_is_handled_in_store(self) -> None:
        root = _repo_root()
        js_dir = root / "hypnomix" / "app" / "daw" / "js"
        handled = collect_handled_store_params(js_dir)
        self.assertIn("fader", handled, "store.js must handle 'fader'")
        self.assertIn("pan", handled, "store.js must handle 'pan'")
        self.assertIn("trackDelay", handled, "store.js must handle 'trackDelay'")

        calls = extract_hx_live_edit_params(js_dir)
        self.assertGreater(len(calls), 10, "expected HX.live/HX.edit calls in daw/js")
        unhandled = [
            f"{c['file']}:{c['line']} HX.{c['kind']} param={c['param']!r}"
            for c in calls
            if c["param"] not in handled
        ]
        self.assertEqual(
            unhandled,
            [],
            "HX.live/HX.edit emitted param names not handled in store.js/live.js/opHandlers:\n"
            + "\n".join(unhandled),
        )


class TestKnownLegacyToolAndArgRegressions(unittest.TestCase):
    """Pin every known-bad legacy tool/arg/ordering bug so none can ever regress."""

    def setUp(self) -> None:
        self.root = _repo_root()
        self.js_dir = self.root / "hypnomix" / "app" / "daw" / "js"

    def _read_js(self, name: str) -> str:
        return strip_js_comments((self.js_dir / name).read_text(encoding="utf-8"))

    def test_time_ops_never_sends_legacy_plural_sample_keys(self) -> None:
        src = self._read_js("time_ops.js")
        calls = extract_js_mcp_calls(self.js_dir / "time_ops.js")
        ins_calls = [c for c in calls if c["tool"] in ("session_insert_time", "session/insert_time")]
        del_calls = [c for c in calls if c["tool"] in ("session_delete_time", "session/delete_time")]

        # Also catch dynamic `const toolName = ... 'session_insert_time' ...; await step(toolName, { ... })`
        for pat_tool, bucket in (("session_insert_time", ins_calls), ("session_delete_time", del_calls)):
            for m in re.finditer(
                r"['\"]" + pat_tool + r"['\"][\s\S]{0,160}?\b(?:step|HX\.mcp\.call)\s*\(\s*[A-Za-z_$][A-Za-z0-9_$]*\s*,\s*\{",
                src,
            ):
                body = _extract_balanced_brace_body(src, m.end())
                bucket.append({
                    "file": "time_ops.js",
                    "line": src.count("\n", 0, m.start()) + 1,
                    "tool": pat_tool,
                    "keys": extract_top_level_object_keys(body),
                })

        self.assertTrue(ins_calls, "time_ops.js must call session_insert_time")
        self.assertTrue(del_calls, "time_ops.js must call session_delete_time")
        for c in ins_calls:
            self.assertNotIn("start_samples", c["keys"], f"time_ops.js:{c['line']} must use at_sample, not start_samples")
            self.assertIn("at_sample", c["keys"], f"time_ops.js:{c['line']} missing at_sample")
        for c in del_calls:
            self.assertNotIn("start_samples", c["keys"], f"time_ops.js:{c['line']} must use start_sample")
            self.assertNotIn("end_samples", c["keys"], f"time_ops.js:{c['line']} must use end_sample")
            self.assertIn("start_sample", c["keys"], f"time_ops.js:{c['line']} missing start_sample")
            self.assertIn("end_sample", c["keys"], f"time_ops.js:{c['line']} missing end_sample")

    def test_store_track_delay_uses_ms_not_delay_ms(self) -> None:
        src = self._read_js("store.js")
        self.assertIn("track_set_delay", src)
        # Check every object literal passed to or describing track_set_delay
        for m in re.finditer(r"track_set_delay[\s\S]{0,160}", src):
            snippet = m.group(0)
            self.assertNotIn("delay_ms", snippet, "store.js must send `ms`, never `delay_ms`, to track_set_delay")
        self.assertRegex(src, r"track_set_delay[^;]{0,160}\bms\b", "store.js must pass `ms` to track_set_delay")

    def test_sync_uses_midi_ports_list_not_legacy_midi_list_ports(self) -> None:
        src = self._read_js("sync.js")
        self.assertNotIn("midi_list_ports", src, "sync.js must not call legacy midi_list_ports")
        calls = extract_js_mcp_calls(self.js_dir / "sync.js")
        self.assertTrue(
            any(c["tool"] == "midi_ports_list" for c in calls),
            "sync.js must call midi_ports_list",
        )
        self.assertNotRegex(
            src,
            r"io_list_hardware\s*\(\s*\{[^}]*type\s*:\s*['\"]midi['\"]",
            "sync.js must not call io_list_hardware({ type: 'midi' })",
        )

    def test_push_bridge_and_controller_companion_never_emit_vol_param(self) -> None:
        for fname in ("push_bridge.js", "controller_companion.js"):
            p = self.js_dir / fname
            self.assertTrue(p.is_file(), f"missing {fname}")
            src = strip_js_comments(p.read_text(encoding="utf-8"))
            self.assertNotRegex(
                src,
                r"HX\.(?:live|edit)\s*\([^)]*param\s*:\s*['\"]vol['\"]",
                f"{fname} must emit param: 'fader', never 'vol'",
            )
            self.assertRegex(
                src,
                r"param\s*:\s*['\"]fader['\"]",
                f"{fname} should emit param: 'fader'",
            )

    def test_cue_monitor_calls_monitor_section_before_solo_mode(self) -> None:
        src = self._read_js("cue_monitor.js")
        idx_mon = src.find("session_set_monitor_section")
        idx_solo = src.find("session_set_solo_mode")
        self.assertGreaterEqual(idx_mon, 0, "cue_monitor.js must call session_set_monitor_section")
        self.assertGreaterEqual(idx_solo, 0, "cue_monitor.js must call session_set_solo_mode")
        self.assertLess(
            idx_mon,
            idx_solo,
            "cue_monitor.js must call session_set_monitor_section BEFORE session_set_solo_mode",
        )

    def test_export_dialog_uses_session_sample_rate_for_sample_bounds(self) -> None:
        src = self._read_js("export_dialog.js")
        # Must read S.session.sampleRate (or HX.S.session.sampleRate) for start_samples / end_samples conversion
        self.assertRegex(
            src,
            r"\bsession\.sampleRate\b",
            "export_dialog.js must use S.session.sampleRate when computing sample bounds",
        )
        # Ensure start_samples / end_samples do not multiply directly by o.sampleRate
        self.assertNotRegex(
            src,
            r"(?:start_samples|end_samples)\s*:\s*[^,\n]*\bo\.sampleRate\b",
            "export_dialog.js must not use target o.sampleRate for start_samples/end_samples",
        )

    def test_devices_clip_tune_has_zero_mock_log_stub(self) -> None:
        src = self._read_js("devices.js")
        # Locate Clip Tune section and assert zero HX.log('mock'...) stub and real pitch tool call
        m = re.search(r"region_set_pitch", src)
        self.assertIsNotNone(m, "devices.js Clip Tune must call engine region_set_pitch")
        tune_block = src[max(0, m.start() - 1200):min(len(src), m.end() + 2500)]
        self.assertNotRegex(
            tune_block,
            r"HX\.log\s*\(\s*['\"]mock['\"]\s*,[^)]*(?:tune|pitch)",
            "devices.js Clip Tune must not have an HX.log('mock', ...) stub",
        )

    def test_capture_midi_calls_engine_midi_capture_and_status(self) -> None:
        calls = extract_js_mcp_calls(self.js_dir / "capture_midi.js")
        tools = {c["tool"] for c in calls}
        self.assertIn("midi_capture", tools, "capture_midi.js must call engine midi_capture")
        self.assertIn("midi_capture_status", tools, "capture_midi.js must call engine midi_capture_status")

    def test_midi_map_uses_engine_learn_without_requiring_web_midi(self) -> None:
        src = self._read_js("midi_map.js")
        calls = extract_js_mcp_calls(self.js_dir / "midi_map.js")
        tools = {c["tool"] for c in calls}
        self.assertIn("midi_map_learn_start", tools, "midi_map.js must call engine midi_map_learn_start")
        self.assertIn("midi_map_set", tools, "midi_map.js must call engine midi_map_set")
        # Must check engine capability independently of navigator.requestMIDIAccess
        self.assertNotRegex(
            src,
            r"if\s*\(\s*!\s*(?:navigator\.requestMIDIAccess|midiSupported)\s*\)\s*return\s*;",
            "midi_map.js must not early-return solely because Web MIDI is absent (WKWebView support)",
        )


class TestEngineCppMcpAllowlistContract(unittest.TestCase):
    """Cross-check EVERY static JS & Python MCP tool + arg key against C++ tools_json.inc & hx2_unknown_args."""

    def test_all_static_js_and_python_mcp_calls_match_cpp_engine_allowlist(self) -> None:
        root = _repo_root()
        engine_src = _find_engine_src(root)
        if engine_src is None:
            if os.environ.get("HYPNOMIX_REQUIRE_LIVE_QA") == "1":
                self.fail(
                    "HYPNOMIX_REQUIRE_LIVE_QA=1 set, but engine C++ source tree was not found "
                    "(set HYPNOMIX_TEST_ENGINE_SRC or place hypnomix-daw-v060 beside the repo)"
                )
            self.skipTest("SKIPPED: engine C++ source tree not present (set HYPNOMIX_TEST_ENGINE_SRC to enable)")

        known_tools, allowed_by_tool, strict_tools = parse_engine_cpp_contract(engine_src)
        self.assertGreater(len(known_tools), 200, "expected > 200 engine MCP tools in tools_json.inc")
        self.assertGreater(len(strict_tools), 50, "expected > 50 hx2_unknown_args allowlists in mcp_http_server.cc")

        js_dir = root / "hypnomix" / "app" / "daw" / "js"
        app_dir = root / "hypnomix" / "app"

        all_calls: list[dict] = []
        for js_file in sorted(js_dir.glob("*.js")):
            all_calls.extend(extract_js_mcp_calls(js_file))
        for py_file in sorted(app_dir.glob("*.py")):
            all_calls.extend(extract_py_mcp_calls(py_file))

        self.assertGreater(len(all_calls), 100, "expected > 100 static MCP calls across JS & Python")

        unknown_tools: list[str] = []
        bad_args: list[str] = []

        for c in all_calls:
            tool = c["tool"]
            norm = tool.replace("/", "_")
            if tool not in known_tools and norm not in known_tools:
                if not c["guarded"]:
                    unknown_tools.append(f"{c['file']}:{c['line']} unknown unguarded tool {tool!r}")
                continue
            allowed = allowed_by_tool.get(tool) or allowed_by_tool.get(norm) or set()
            if not allowed or not c["keys"]:
                continue
            bad = [k for k in c["keys"] if k not in allowed]
            if bad:
                kind = "STRICT(-32602)" if (tool in strict_tools or norm in strict_tools) else "SCHEMA"
                bad_args.append(
                    f"{c['file']}:{c['line']} [{kind}] {tool} unexpected key(s) {bad} "
                    f"(allowed: {sorted(allowed)})"
                )

        failures: list[str] = []
        if unknown_tools:
            failures.append("Unknown unguarded MCP tool calls:\n  " + "\n  ".join(unknown_tools))
        if bad_args:
            failures.append("MCP argument key mismatches against C++ allowlist:\n  " + "\n  ".join(bad_args))
        self.assertEqual(failures, [], "\n\n".join(failures))


if __name__ == "__main__":
    unittest.main()
