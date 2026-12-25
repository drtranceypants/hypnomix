"""Fast static gate for the HypnoMix Studio page (hypnomix/app/daw): CSS tokens and the Safari 15 floor. No browser.

The Mac app shows the page in the system WebKit (WKWebView), and macOS 12 is supported, so the floor is Safari 15.6.1.
This file reads every stylesheet in hypnomix/app/daw/css, the inline <style> blocks and style="" attributes of the page,
and the CSS written from the page scripts (hypnomix/app/daw/js), and fails on:

  1. color-mix() with no same-property fallback just before it (Safari 16.2+), or carried in a custom property;
  2. @container rules in a file that has no `@supports not (container-type: inline-size)` fallback (Safari 16+);
  3. other CSS that Safari 15 drops without a word: nesting (`&` selectors), light-dark(), @property, @scope,
     @starting-style, subgrid, container-query units (cqw/cqh/cqi/cqb) outside a fallback-guarded file;
  4. var(--token) with no fallback value whose token is defined nowhere: not in any stylesheet, inline style, nor set
     from a script (style.setProperty('--x') or a '--x' string the scripts write);
  5. page-script syntax or APIs past Safari 15.6 (or never in Safari) used without a feature check in the same file:
     structuredClone, Array findLast/findLastIndex, requestIdleCallback, Element.checkVisibility, Array#with,
     class static blocks, Set union/intersection/difference, Array.fromAsync, String isWellFormed, RegExp /v flag,
     top-level await in a classic script.

structuredClone and findLast arrived in Safari 15.4, inside the 15.6.1 floor, but macOS 12.0 to 12.2 shipped an older
WebKit; they must carry a feature check (`typeof structuredClone`) or not be used.

ALLOW lists any accepted exception, each with its reason. The one it found when written (the looper's narrow-card
@container rule) now has its `@supports not` fallback.
"""
from __future__ import annotations

import re
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
CSS_DIR = DAW / "css"
JS_DIR = DAW / "js"
INDEX = DAW / "index.html"

# "file: snippet" -> reason. Keep it empty unless a real, reviewed exception exists.
ALLOW: dict[str, str] = {}


def strip_css_comments(css: str) -> str:
    return re.sub(r"/\*[\s\S]*?\*/", "", css)


def strip_js_comments(js: str) -> str:
    """Comments out, strings kept (a crude scanner: good enough for the patterns below, which never span a comment)."""
    out, i, n = [], 0, len(js)
    while i < n:
        c = js[i]
        if c in "'\"`":
            j = i + 1
            while j < n and js[j] != c:
                j += 2 if js[j] == "\\" else 1
            out.append(js[i:j + 1])
            i = j + 1
        elif js.startswith("//", i):
            j = js.find("\n", i)
            i = n if j < 0 else j
        elif js.startswith("/*", i):
            j = js.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def css_sources() -> list[tuple[str, str]]:
    """(label, css text) for every stylesheet, the page's <style> blocks and its style="" attributes."""
    out = [(str(p.relative_to(ROOT)), strip_css_comments(p.read_text(encoding="utf-8"))) for p in sorted(CSS_DIR.glob("*.css"))]
    html = INDEX.read_text(encoding="utf-8")
    for i, m in enumerate(re.finditer(r"<style[^>]*>([\s\S]*?)</style>", html)):
        out.append((f"{INDEX.relative_to(ROOT)} <style> #{i + 1}", strip_css_comments(m.group(1))))
    attrs = [m.group(1) for m in re.finditer(r"""\sstyle\s*=\s*"([^"]*)\"""", html)]
    if attrs:
        out.append((f"{INDEX.relative_to(ROOT)} style=\"\"", "x{" + ";".join(attrs) + "}"))
    return out


def js_sources() -> list[tuple[str, str]]:
    out = [(str(p.relative_to(ROOT)), strip_js_comments(p.read_text(encoding="utf-8"))) for p in sorted(JS_DIR.glob("*.js"))]
    html = INDEX.read_text(encoding="utf-8")
    for i, m in enumerate(re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", html)):
        out.append((f"{INDEX.relative_to(ROOT)} <script> #{i + 1}", strip_js_comments(m.group(1))))
    return out


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def covers(prev: str | None, prop: str) -> bool:
    """True when the declaration `prev` already sets `prop` for a browser that drops the next line: the same property,
    or its shorthand (border: 1px solid X before border-color: color-mix(...); background before background-color)."""
    if prev is None:
        return False
    if prev == prop:
        return True
    parts = prop.split("-")
    return prop.endswith("-color") and any(prev == "-".join(parts[:i]) for i in range(1, len(parts) - 1 + 1))


def unguarded_color_mix(css: str) -> list[str]:
    bad = []
    for m in re.finditer(r"\{([^{}]*)\}", css):
        prev_prop, prev_cm = None, False
        for d in (d.strip() for d in m.group(1).split(";")):
            if not d:
                continue
            mp = re.match(r"^([a-zA-Z_-][a-zA-Z0-9_-]*)\s*:\s*([\s\S]+)$", d)
            if not mp:
                prev_prop, prev_cm = None, False
                continue
            prop, val = mp.group(1), mp.group(2)
            cm = "color-mix(" in val
            if cm and (prop.startswith("--") or not covers(prev_prop, prop) or prev_cm):
                bad.append(f"{prop}: {' '.join(val.split())[:80]}")
            prev_prop, prev_cm = prop, cm
    return bad


SAFARI16_CSS = (
    ("CSS nesting (& selector)", re.compile(r"(?m)^\s*&[\s:.\[#>+~]")),
    ("light-dark()", re.compile(r"\blight-dark\(")),
    ("@property", re.compile(r"@property\b")),
    ("@scope", re.compile(r"@scope\b")),
    ("@starting-style", re.compile(r"@starting-style\b")),
    ("subgrid", re.compile(r":\s*[^;{}]*\bsubgrid\b")),
)
CQ_UNITS = re.compile(r"(?<![\w-])-?\d*\.?\d+cq(?:w|h|i|b|min|max)\b")
CQ_FALLBACK = "@supports not (container-type: inline-size)"

JS_HAZARDS = (
    # (label, use pattern, guard pattern: a feature check anywhere in the same file)
    ("structuredClone", re.compile(r"(?<![\w.$'\"])structuredClone\s*\("), re.compile(r"typeof\s+(?:window\.|globalThis\.|self\.)?structuredClone|['\"]structuredClone['\"]\s+in\b")),
    ("Array findLast/findLastIndex", re.compile(r"\.findLast(?:Index)?\s*\("), re.compile(r"\.prototype\.findLast|['\"]findLast(?:Index)?['\"]\s+in\b")),
    ("requestIdleCallback", re.compile(r"(?<![\w$'\"])(?:window\.)?requestIdleCallback\s*\("), re.compile(r"typeof\s+(?:window\.)?requestIdleCallback|['\"]requestIdleCallback['\"]\s+in\b|window\.requestIdleCallback\s*(?:\|\||&&|\?)")),
    ("Element.checkVisibility", re.compile(r"\.checkVisibility\s*\("), re.compile(r"\.checkVisibility\s*(?:\?|&&|\|\|)|typeof\s+[\w.]+\.checkVisibility")),
    ("Array#with", re.compile(r"\]\s*\.with\s*\(|\barr\w*\.with\s*\(")),
    ("class static block", re.compile(r"(?m)^\s*static\s*\{")),
    ("Set union/intersection/difference", re.compile(r"\.(?:union|intersection|symmetricDifference|isSubsetOf|isSupersetOf|isDisjointFrom)\s*\(\s*new\s+Set\b")),
    ("Array.fromAsync", re.compile(r"\bArray\.fromAsync\b")),
    ("String isWellFormed/toWellFormed", re.compile(r"\.(?:isWellFormed|toWellFormed)\s*\(")),
    ("RegExp v flag", re.compile(r"(?<![\w)\]$])/(?![*/])(?:\\.|\[[^\]\n]*\]|[^/\n\\])+/[dgimsuy]*v[dgimsuy]*\b")),
)


def strip_js_strings(js: str) -> str:
    """Replace string and template-literal text with spaces (keeping newlines and ${...} expressions) so HTML
    markup like `</i></div>` inside strings is not mistaken for a RegExp literal such as `/i></div`."""
    out, i, n = [], 0, len(js)
    tpl_braces: list[int] = []
    while i < n:
        c = js[i]
        if c in "'\"":
            out.append(c)
            i += 1
            while i < n and js[i] != c:
                if js[i] == "\\" and i + 1 < n:
                    out.append(" ")
                    out.append("\n" if js[i + 1] == "\n" else " ")
                    i += 2
                else:
                    out.append("\n" if js[i] == "\n" else " ")
                    i += 1
            if i < n:
                out.append(js[i])
                i += 1
        elif c == "`" or (c == "}" and tpl_braces and tpl_braces[-1] == 0):
            if c == "}":
                tpl_braces.pop()
            out.append(c)
            i += 1
            while i < n and js[i] != "`":
                if js[i] == "\\" and i + 1 < n:
                    out.append(" ")
                    out.append("\n" if js[i + 1] == "\n" else " ")
                    i += 2
                elif js[i] == "$" and i + 1 < n and js[i + 1] == "{":
                    out.append("${")
                    tpl_braces.append(0)
                    i += 2
                    break
                else:
                    out.append("\n" if js[i] == "\n" else " ")
                    i += 1
            else:
                if i < n:
                    out.append(js[i])
                    i += 1
        else:
            if tpl_braces:
                if c == "{":
                    tpl_braces[-1] += 1
                elif c == "}":
                    tpl_braces[-1] -= 1
            out.append(c)
            i += 1
    return "".join(out)


def js_hazards(label: str, js: str) -> list[str]:
    hits = []
    code = strip_js_strings(js)
    for spec in JS_HAZARDS:
        name, use = spec[0], spec[1]
        guard = spec[2] if len(spec) > 2 else None
        if guard is not None and guard.search(js):
            continue
        for m in use.finditer(code):
            hits.append(f"{label}:{line_of(js, m.start())} [{name}] {js[max(0, m.start() - 30):m.end() + 20].strip()!r}")
    return hits


def top_level_await(label: str, js: str) -> list[str]:
    """`await` at brace depth 0 of a classic script is a SyntaxError in every browser (and Safari 15 has no module TLA in WKWebView
    pages loaded as classic scripts). Brace depth counts {} outside strings, which strip_js_comments kept: skip strings here."""
    depth, i, n, hits = 0, 0, len(js), []
    while i < n:
        c = js[i]
        if c in "'\"`":
            j = i + 1
            while j < n and js[j] != c:
                j += 2 if js[j] == "\\" else 1
            i = j + 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth = max(0, depth - 1)
        elif depth == 0 and js.startswith("await", i) and (i == 0 or not (js[i - 1].isalnum() or js[i - 1] in "_$.")) \
                and (i + 5 >= n or not (js[i + 5].isalnum() or js[i + 5] in "_$")):
            hits.append(f"{label}:{line_of(js, i)} [top-level await]")
        i += 1
    return hits


def defined_tokens(css_list, js_list) -> set[str]:
    names = set()
    for _, css in css_list:
        names |= set(re.findall(r"(--[\w-]+)\s*:", css))
    for _, js in js_list:
        names |= set(re.findall(r"""['"`](--[\w-]+)['"`]""", js))           # setProperty('--x', ...), map keys
        names |= set(re.findall(r"(--[\w-]+)\s*:", js))                       # style strings / cssText written by scripts
    return names


def var_uses(text: str):
    """(token, has_fallback, pos) for each var(...) in text, nested var() fallbacks included."""
    for m in re.finditer(r"var\(\s*(--[\w-]+)\s*([,)])", text):
        yield m.group(1), m.group(2) == ",", m.start()


def dynamic_prefixes(js_list) -> set[str]:
    """'--hx-' + name, `--lane-${i}`: token families whose full names are built at run time."""
    pre = set()
    for _, js in js_list:
        pre |= set(re.findall(r"""['"](--[\w-]*-)['"]\s*\+""", js))
        pre |= set(re.findall(r"`(--[\w-]*-)\$\{", js))
    return pre


class CssSafari15(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t = time.time()
        cls.css = css_sources()
        cls.js = js_sources()
        cls.load_s = time.time() - t

    def assertClean(self, found, what):
        found = [f for f in found if not any(f.startswith(k) for k in ALLOW)]
        self.assertEqual(found, [], f"{len(found)} {what}:\n" + "\n".join(found[:80]))

    def test_the_sources_are_all_read(self):
        self.assertGreaterEqual(len([1 for l, _ in self.css if l.endswith(".css")]), 20)
        self.assertGreaterEqual(len([1 for l, _ in self.js if l.endswith(".js")]), 80)
        self.assertTrue(any("index.html <script>" in l for l, _ in self.js), "the page's inline scripts were not read")

    def test_every_color_mix_has_a_fallback_just_before_it(self):
        bad = [f"{label}: {b}" for label, css in self.css for b in unguarded_color_mix(css)]
        # CSS written from scripts (el.style.background = 'color-mix(...)') has no fallback line: Safari 15 drops the whole assignment
        for label, js in self.js:
            for m in re.finditer(r"""(?:style\.\w+\s*=|setProperty\([^,]+,)\s*['"`][^'"`\n]*color-mix\(""", js):
                bad.append(f"{label}:{line_of(js, m.start())} script sets color-mix() with no fallback: {js[m.start():m.start() + 90]!r}")
        self.assertClean(bad, "color-mix() without a Safari 15 fallback")

    def test_container_queries_only_where_the_file_has_a_fallback(self):
        bad = []
        for label, css in self.css:
            uses_cq = "@container" in css or "container-type" in css or CQ_UNITS.search(css)
            if uses_cq and CQ_FALLBACK not in css:
                bad.append(f"{label}: uses container queries/units with no `{CQ_FALLBACK}` fallback block")
        self.assertClean(bad, "container-query uses without a fallback")

    def test_no_css_that_safari_15_drops_silently(self):
        bad = []
        for label, css in self.css:
            for name, rx in SAFARI16_CSS:
                for m in rx.finditer(css):
                    bad.append(f"{label}:{line_of(css, m.start())} [{name}] {css[m.start():m.start() + 60].strip()!r}")
        self.assertClean(bad, "Safari 16+ CSS features")

    def test_every_var_without_a_fallback_names_a_defined_token(self):
        defined = defined_tokens(self.css, self.js)
        prefixes = dynamic_prefixes(self.js)
        self.assertGreater(len(defined), 50, "too few tokens found: the reader is broken")
        bad = []
        for label, text in self.css + self.js:
            for tok, fb, pos in var_uses(text):
                if fb or tok in defined or any(tok.startswith(p) for p in prefixes):
                    continue
                bad.append(f"{label}:{line_of(text, pos)} var({tok}) has no fallback and {tok} is defined nowhere")
        self.assertClean(sorted(set(bad)), "undefined CSS custom properties")

    def test_no_page_script_api_past_safari_15_without_a_feature_check(self):
        bad = []
        for label, js in self.js:
            bad += js_hazards(label, js)
            bad += top_level_await(label, js)
        self.assertClean(bad, "Safari 15 script hazards")

    def test_the_gate_detects_what_it_claims(self):
        """The detectors themselves, on small samples (so a clean result above means clean, not blind)."""
        self.assertEqual(unguarded_color_mix(".a{color:red;color:color-mix(in srgb,red,blue)}"), [])
        self.assertEqual(len(unguarded_color_mix(".a{color:color-mix(in srgb,red,blue)}")), 1)
        self.assertEqual(len(unguarded_color_mix(".a{--x:color-mix(in srgb,red,blue)}")), 1)
        # a shorthand that sets the colour is a fallback too; an unrelated property is not
        self.assertEqual(unguarded_color_mix(".a{border:1px solid red;border-color:color-mix(in srgb,red,blue)}"), [])
        self.assertEqual(unguarded_color_mix(".a{border-top:1px solid red;border-top-color:color-mix(in srgb,red,blue)}"), [])
        self.assertEqual(len(unguarded_color_mix(".a{outline:0;border-color:color-mix(in srgb,red,blue)}")), 1)
        self.assertEqual(len(unguarded_color_mix(".a{border-color:color-mix(in srgb,red,blue)}")), 1)
        self.assertTrue(js_hazards("t", "const b = structuredClone(a);"))
        self.assertFalse(js_hazards("t", "const b = typeof structuredClone === 'function' ? structuredClone(a) : JSON.parse(JSON.stringify(a));"))
        self.assertTrue(js_hazards("t", "x.findLast(f)"))
        self.assertTrue(js_hazards("t", "const r = /[a]/v;"))
        self.assertEqual(js_hazards("t", "const s = `<i></i></div>`;"), [])
        self.assertTrue(js_hazards("t", "requestIdleCallback(go)"))
        self.assertFalse(js_hazards("t", "(window.requestIdleCallback || setTimeout)(go)"))
        self.assertTrue(js_hazards("t", "class A {\n  static {\n    init();\n  }\n}"))
        self.assertTrue(js_hazards("t", "const r = /[\\p{L}--[a-z]]/v;"))
        self.assertFalse(js_hazards("t", "const r = a / b / v;"))
        self.assertTrue(top_level_await("t", "await load();\n"))
        self.assertFalse(top_level_await("t", "async function f(){ await load(); }\n"))
        self.assertFalse(top_level_await("t", "const s = 'await me';\n"))
        self.assertEqual(list(var_uses("a{b:var(--x, var(--y))}")), [("--x", True, 4), ("--y", False, 13)])
        self.assertTrue(SAFARI16_CSS[0][1].search(".a{\n  &:hover{color:red}\n}"))
        self.assertIn("--a", defined_tokens([], [("j", "el.style.setProperty('--a', 1)")]))
        self.assertIn("--lane-", dynamic_prefixes([("j", "el.style.setProperty(`--lane-${i}`, 1)")]))
        self.assertEqual(strip_js_comments("a // b\nc /* d */ e 'f // g'"), "a \nc  e 'f // g'")

    def test_the_gate_is_fast(self):
        self.assertLess(self.load_s, 10.0, f"reading the page sources took {self.load_s:.1f}s")


if __name__ == "__main__":
    unittest.main()
