"""The live effects for REAPER (hypnomix_grain, hypnomix_echo, hypnomix_reverb): what can be checked without REAPER.

REAPER compiles and runs the effects; this file only checks what a text parse can: the sections each effect needs, the
slider lines, that the files are plain text with nothing from one computer in them, that no name differs from another only
in case (JSFX names are case-insensitive), that no function is called that is neither built in nor defined, that no name
is read that is never set, and that the sliders start where the offline tools start.

It also RUNS the three effects, without REAPER: a small translator (below, in this file) turns the EEL2 the files use into
C, a C compiler builds each effect, and the tests feed it audio. That checks what the arithmetic does (the echo's repeat
times, the reverb's decay time, the grain cloud's level, silence in and silence out, every slider at both ends staying
finite and under full scale, the memory the code touches against the memory the header states). The translator is not
REAPER: it cannot say whether REAPER compiles a file. When the machine has no C compiler those tests are skipped. The
measurements made inside REAPER are in docs/REAPER.md.
"""
import collections
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

try:
    import numpy as np
except ImportError:                                      # pragma: no cover
    np = None

ROOT = Path(__file__).resolve().parents[1]
JSFX = ROOT / "hypnomix" / "reaper" / "jsfx"
WIKI = ROOT / "hypnomix" / "app" / "wiki" / "articles" / "30-realtime.html"

# file: (sections it needs, slider count)
EFFECTS = {
    "hypnomix_grain.jsfx": (("@init", "@slider", "@block", "@sample"), 17),
    "hypnomix_echo.jsfx": (("@init", "@slider", "@block", "@sample", "@gfx"), 16),
    "hypnomix_reverb.jsfx": (("@init", "@slider", "@block", "@sample"), 14),
}

# the functions and constants of EEL2 that these files use or could use
BUILTIN = set("""abs sign min max sqr sqrt pow exp log log10 sin cos tan asin acos atan atan2 floor ceil rand invsqrt
memset memcpy sprintf strlen while loop if gfx_set gfx_rect gfx_drawstr gfx_drawnumber gfx_line gfx_circle""".split())
PREDEFINED = set("""spl0 spl1 srate tempo gfx_x gfx_y gfx_w gfx_h play_state play_position beat_position samplesblock num_ch""".split())


def clean(text):
    """The code only: no comments, no text in quotes, no slider / desc / pin lines, no section headers."""
    src = re.sub(r"//[^\n]*", "", text)
    src = re.sub(r'"[^"\n]*"', '""', src)
    return "\n".join(l for l in src.splitlines() if not l.startswith(("slider", "desc:", "in_pin", "out_pin", "options:", "@")))


def sliders(text):
    out = []
    for m in re.finditer(r"^slider(\d+):(\w+)=(-?[\d.]+)<(-?[\d.]+),(-?[\d.]+),([\d.]+)(\{[^}]*\})?>(.*)$", text, re.M):
        n, name, d, lo, hi, step, items, label = m.groups()
        out.append(dict(n=int(n), name=name, default=float(d), lo=float(lo), hi=float(hi), step=float(step),
                        items=items[1:-1].split(",") if items else None, label=label.strip()))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# A small EEL2 (JSFX) to C translator, only for checking what the effects' arithmetic does when REAPER is not at hand. It
# handles the subset these files use (statements, ternary, while, user functions with local(), memory x[i], the common
# built-in functions) and checks every memory access against REAPER's default of 8 million slots. It is NOT REAPER.
# ---------------------------------------------------------------------------------------------------------------------
TOK = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)|(\$[A-Za-z]+)|(#?[A-Za-z_][A-Za-z0-9_.]*)|(\+=|-=|\*=|/=|%=|<=|>=|==|!=|&&|\|\||[-+*/%^<>=!?:;,()\[\]]))")
EEL_C_FUNCS = {"abs": "fabs", "sqrt": "sqrt", "exp": "exp", "log": "log", "log10": "log10", "sin": "sin", "cos": "cos",
           "tan": "tan", "floor": "floor", "ceil": "ceil", "atan": "atan", "atan2": "atan2"}


def tokens(s):
    out, i = [], 0
    s = s.rstrip()
    while i < len(s):
        m = TOK.match(s, i)
        if not m or m.end() == i:
            raise SyntaxError("cannot read: " + s[i:i + 40])
        i = m.end()
        out.append(next(g for g in m.groups() if g is not None))
    return out


class P:
    def __init__(self, toks, funcs):
        self.t, self.i, self.funcs, self.names, self.locals = toks, 0, funcs, set(), [set()]

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def eat(self, x=None):
        v = self.peek()
        if x is not None and v != x:
            raise SyntaxError(f"expected {x!r} got {v!r} near {' '.join(self.t[max(0, self.i - 8):self.i + 4])}")
        self.i += 1
        return v

    def var(self, n):
        n = n.lower()
        if n in self.locals[-1]:
            return "l_" + n
        self.names.add(n)
        return "v_" + n

    # ---- precedence climbing
    BIN = {"^": (12, 1), "*": (10, 0), "/": (10, 0), "%": (10, 0), "+": (9, 0), "-": (9, 0), "<": (7, 0), ">": (7, 0), "<=": (7, 0),
           ">=": (7, 0), "==": (7, 0), "!=": (7, 0), "&&": (4, 0), "||": (3, 0)}

    def expr(self, minp=0):
        lhs = self.unary()
        while True:
            op = self.peek()
            if op in ("=", "+=", "-=", "*=", "/=", "%=") and minp <= 1:
                self.eat()
                rhs = self.expr(1)
                lhs = self.assign(lhs, op, rhs)
                continue
            if op == "?" and minp <= 2:
                self.eat()
                a = self.expr(2)
                if self.peek() == ":":
                    self.eat()
                    b = self.expr(2)
                else:
                    b = "0.0"
                lhs = f"(TRUE({lhs}) ? ({a}) : ({b}))"
                continue
            if op in self.BIN and self.BIN[op][0] >= max(minp, 3):
                pr, right = self.BIN[op]
                self.eat()
                rhs = self.expr(pr if right else pr + 1)
                lhs = self.binop(lhs, op, rhs)
                continue
            return lhs

    def binop(self, a, op, b):
        if op == "^":
            return f"pow({a}, {b})"
        if op == "%":
            return f"((double)((long)({a}) % (long)({b})))"
        if op in ("<", ">", "<=", ">="):
            return f"((double)(({a}) {op} ({b})))"
        if op == "==":
            return f"((double)(fabs(({a}) - ({b})) < 0.00001))"
        if op == "!=":
            return f"((double)(fabs(({a}) - ({b})) >= 0.00001))"
        if op == "&&":
            return f"((double)(TRUE({a}) && TRUE({b})))"
        if op == "||":
            return f"((double)(TRUE({a}) || TRUE({b})))"
        return f"(({a}) {op} ({b}))"

    def assign(self, lhs, op, rhs):
        if not (lhs.startswith("v_") or lhs.startswith("l_") or lhs.startswith("MEM(")):
            raise SyntaxError("cannot assign to " + lhs)
        if op == "%=":
            return f"({lhs} = (double)((long)({lhs}) % (long)({rhs})))"
        return f"({lhs} {op} ({rhs}))"

    def unary(self):
        t = self.peek()
        if t == "-":
            self.eat()
            return f"(-({self.unary()}))"
        if t == "+":
            self.eat()
            return self.unary()
        if t == "!":
            self.eat()
            return f"((double)(!TRUE({self.unary()})))"
        return self.primary()

    def block(self):
        self.eat("(")
        stmts = []
        while self.peek() != ")":
            if self.peek() == ";":
                self.eat()
                continue
            stmts.append(self.expr())
            if self.peek() == ";":
                self.eat()
            elif self.peek() != ")":
                raise SyntaxError("expected ; near " + " ".join(self.t[max(0, self.i - 8):self.i + 4]))
        self.eat(")")
        if not stmts:
            return "0.0"
        return "({ " + "; ".join(stmts[:-1] + ["(double)(" + stmts[-1] + ")"]) + "; })" if len(stmts) > 1 else f"({stmts[0]})"

    def primary(self):
        t = self.peek()
        if t == "(":
            return self.block()
        self.eat()
        if re.match(r"^\d|^\.\d", t):
            return repr(float(t))
        if t == "$pi":
            return "M_PI"
        if t == "$e":
            return "M_E"
        if t.startswith("#"):
            return "0.0"
        name = t.lower()
        nxt = self.peek()
        if nxt == "(" and name == "while":
            self.eat("(")
            cond = self.expr()
            self.eat(")")
            body = self.block()
            return f"({{ long _n = 0; while (TRUE({cond})) {{ {body}; if (++_n > 1048576) die(\"while over 1M\"); }} 0.0; }})"
        if nxt == "(":
            self.eat("(")
            args = []
            while self.peek() != ")":
                args.append(self.expr())
                if self.peek() == ",":
                    self.eat()
            self.eat(")")
            if name in EEL_C_FUNCS:
                return f"{EEL_C_FUNCS[name]}({', '.join(args)})"
            if name == "min":
                return f"fmin({args[0]}, {args[1]})"
            if name == "max":
                return f"fmax({args[0]}, {args[1]})"
            if name == "sqr":
                return f"SQR({args[0]})"
            if name == "memset":
                return f"msetx({', '.join(args)})"
            if name == "sprintf":
                return "0.0"
            if name.startswith("gfx_"):
                return "0.0"
            if name in self.funcs:
                return f"f_{name}({', '.join(args)})"
            raise SyntaxError("unknown function " + name)
        if nxt == "[":
            self.eat("[")
            ix = self.expr()
            self.eat("]")
            return f"MEM({self.var(name)} + ({ix}))"
        return self.var(name)



def parse_sections(text):
    secs, cur, order = {}, None, []
    sliders = []
    for line in text.splitlines():
        m = re.match(r"^slider(\d+):(\w+)=(-?[\d.]+)<", line)
        if m:
            sliders.append((int(m.group(1)), m.group(2).lower(), float(m.group(3))))
        if line.startswith("@"):
            cur = line.split()[0]
            secs[cur] = []
            order.append(cur)
            continue
        if cur is not None:
            secs[cur].append(re.sub(r"//.*", "", line))
    return {k: "\n".join(v) for k, v in secs.items()}, sliders


def translate(path):
    text = Path(path).read_text(encoding="utf-8")
    secs, sliders = parse_sections(text)
    # function names first
    funcs = set()
    for code in secs.values():
        funcs |= {m.lower() for m in re.findall(r"function\s+(\w+)\s*\(", code)}
    out_funcs, names = [], set()
    out_secs = {}
    for sec in ("@init", "@slider", "@block", "@sample"):
        code = secs.get(sec, "")
        # pull the function definitions out
        toks = tokens(code)
        p = P(toks, funcs)
        stmts = []
        while p.peek() is not None:
            if p.peek() == ";":
                p.eat()
                continue
            if p.peek().lower() == "function":
                p.eat()
                name = p.eat().lower()
                p.eat("(")
                params = []
                while p.peek() != ")":
                    t = p.eat()
                    if t != ",":
                        params.append(t.lower())
                p.eat(")")
                loc = []
                if p.peek() and p.peek().lower() == "local":
                    p.eat()
                    p.eat("(")
                    while p.peek() != ")":
                        t = p.eat()
                        if t != ",":
                            loc.append(t.lower())
                    p.eat(")")
                p.locals.append(set(params) | set(loc))
                body = p.block()
                p.locals.pop()
                decl = "".join(f"double l_{l} = 0; " for l in loc)
                out_funcs.append((name, params, f"static double f_{name}({', '.join('double l_' + a for a in params)}) {{ {decl} return (double)({body}); }}"))
                continue
            stmts.append(p.expr())
            if p.peek() == ";":
                p.eat()
        names |= p.names
        out_secs[sec] = stmts
    # the sliders are variables too
    for n, name, d in sliders:
        names.add(name)
    names |= {"spl0", "spl1", "srate", "tempo", "samplesblock", "play_state"}
    c = ["#include <math.h>", "#include <stdio.h>", "#include <stdlib.h>", "#include <string.h>",
         "#define NMEM 8388608", "static double mem[NMEM];", "static long memhi = 0;",
         "static void die(const char*m){ fprintf(stderr, \"DIE %s\\n\", m); exit(3); }",
         "#define TRUE(x) (fabs((double)(x)) >= 0.00001)", "#define SQR(x) ((x)*(x))",
         "static inline long ixf(double a){ long i = (long)(a + 0.00001); if (i < 0 || i >= NMEM) { fprintf(stderr, \"DIE memory index %ld (%g)\\n\", i, a); exit(4); } if (i > memhi) memhi = i; return i; }",
         "#define MEM(a) mem[ixf(a)]",
         "static double msetx(double d, double v, double n){ long a = (long)d, k = (long)n; if (a < 0 || a + k > NMEM) die(\"memset range\"); for (long i = 0; i < k; i++) mem[a + i] = v; if (a + k - 1 > memhi) memhi = a + k - 1; return d; }"]
    for n in sorted(names):
        c.append(f"static double v_{n} = 0;")
    for name, params, _ in out_funcs:
        c.append(f"static double f_{name}({', '.join('double' for _ in params)});")
    for _, _, f in out_funcs:
        c.append(f)
    for sec, stmts in out_secs.items():
        c.append(f"static void s_{sec[1:]}(void) {{ " + "".join(f"{s}; " for s in stmts) + "}")
    sets = "".join(f'  if (!strcmp(nm, "{name}")) {{ v_{name} = val; return 1; }}\n' for n, name, d in sliders)
    defaults = "".join(f"  v_{name} = {d!r};\n" for n, name, d in sliders)
    c.append("static int setslider(const char*nm, double val){\n" + sets + "  return 0; }")
    c.append("static void defaults(void){\n" + defaults + "}")
    c.append(MAIN)
    return "\n".join(c)


MAIN = r"""
/* usage: sim IN.f32 OUT.f32 SRATE TEMPO NSAMPLES [name=value | @T:name=value ...]   (IN is interleaved stereo float32) */
typedef struct { double t; char nm[64]; double v; } Ev;
int main(int argc, char**argv){
  if (argc < 6) return 1;
  FILE*fi = fopen(argv[1], "rb"); FILE*fo = fopen(argv[2], "wb");
  double sr = atof(argv[3]), tempo = atof(argv[4]); long n = atol(argv[5]);
  Ev ev[64]; int nev = 0;
  defaults();
  v_srate = sr; v_tempo = tempo; v_samplesblock = 512; v_play_state = 1;
  for (int a = 6; a < argc; a++) {
    char*s = argv[a]; double t = 0;
    if (s[0] == '@') { t = atof(s + 1); s = strchr(s, ':') + 1; }
    char*eq = strchr(s, '='); *eq = 0; double v = atof(eq + 1);
    if (t == 0) { if (!setslider(s, v)) { fprintf(stderr, "no slider %s\n", s); return 2; } }
    else { ev[nev].t = t; strcpy(ev[nev].nm, s); ev[nev].v = v; nev++; }
  }
  s_init(); s_slider();
  float*in = malloc(sizeof(float) * 2 * n); memset(in, 0, sizeof(float) * 2 * n);
  size_t got = fread(in, sizeof(float), 2 * n, fi); (void)got;
  float*out = malloc(sizeof(float) * 2 * n);
  for (long i = 0; i < n; i++) {
    if (i % 512 == 0) {
      int ch = 0;
      for (int e = 0; e < nev; e++) if (ev[e].t >= 0 && ev[e].t * sr <= i) { setslider(ev[e].nm, ev[e].v); ev[e].t = -1; ch = 1; }
      if (ch) s_slider();
      s_block();
    }
    v_spl0 = in[2 * i]; v_spl1 = in[2 * i + 1];
    s_sample();
    out[2 * i] = (float)v_spl0; out[2 * i + 1] = (float)v_spl1;
  }
  fwrite(out, sizeof(float), 2 * n, fo); fclose(fo);
  fprintf(stderr, "memory used up to slot %ld\n", memhi);
  return 0;
}
"""




def compile_effect(jsfx, exe):
    """Translate one effect to C and build it with the machine's C compiler; returns False when there is no compiler."""
    cc = None
    for cand in ("cc", "clang", "gcc"):
        p = shutil.which(cand)
        if not p:
            continue
        try:
            probe = subprocess.run([p, "--version"], capture_output=True, text=True, encoding="utf-8", timeout=10)
            if probe.returncode == 0:
                cc = p
                break
        except (OSError, subprocess.SubprocessError):
            continue
    if not cc:
        return False
    cpath = str(exe) + ".c"
    Path(cpath).write_text(translate(jsfx), encoding="utf-8")
    r = subprocess.run([cc, "-O1", "-w", "-o", str(exe), cpath, "-lm"], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        msg = (r.stderr or r.stdout or f"exit code {r.returncode}").strip()
        raise RuntimeError(msg[:2000])
    return True


class Files(unittest.TestCase):
    def setUp(self):
        self.text = {f: (JSFX / f).read_text(encoding="utf-8") for f in EFFECTS}

    def test_each_file_has_its_sections_and_pins(self):
        for f, (sections, n) in EFFECTS.items():
            t = self.text[f]
            self.assertTrue(t.startswith("desc:"), f)
            for s in sections:
                self.assertEqual(len(re.findall(r"^%s\b" % re.escape(s), t, re.M)), 1, f"{f} {s}")
            self.assertEqual(len(re.findall(r"^in_pin:", t, re.M)), 2, f)
            self.assertEqual(len(re.findall(r"^out_pin:", t, re.M)), 2, f)
            self.assertIn("//tags:", t)

    def test_slider_lines(self):
        for f, (_, n) in EFFECTS.items():
            t = self.text[f]
            sl = sliders(t)
            self.assertEqual(len(sl), n, f)
            self.assertEqual(len(re.findall(r"^slider\d+:", t, re.M)), n, f"{f}: a slider line that does not parse")
            self.assertEqual([s["n"] for s in sl], list(range(1, n + 1)), f)
            names = [s["name"].lower() for s in sl]
            self.assertEqual(len(set(names)), len(names), f)
            for s in sl:
                self.assertTrue(s["lo"] <= s["default"] <= s["hi"], f"{f} {s['name']}")
                self.assertGreater(s["step"], 0, f)
                self.assertTrue(s["label"], f"{f} {s['name']}: a slider needs a plain name")
                if s["items"]:
                    self.assertEqual(len(s["items"]), int(s["hi"] - s["lo"]) + 1, f"{f} {s['name']}")

    def test_plain_text_and_nothing_from_one_computer(self):
        bad = ("/Us" + "ers/", "/priv" + "ate/", "/home/", "/tmp/", "/var/", "C:\\", "\\\\", "file://")
        for f in EFFECTS:
            raw = (JSFX / f).read_bytes()
            self.assertNotIn(b"\x00", raw, f)
            self.assertNotIn(b"\r", raw, f)
            t = raw.decode("ascii")                      # plain ASCII: no other alphabet, no hidden characters
            for b in bad:
                self.assertNotIn(b, t, f)
            for ch in t:
                self.assertTrue(ch == "\n" or ch >= " ", f"{f}: a control character")

    def test_no_names_of_products_artists_or_this_computer(self):
        """The same list the foundation keeps for the Workshop tools, over these files, the article and the new part of the REAPER notes."""
        notes = (ROOT / "docs" / "REAPER.md").read_text(encoding="utf-8")
        texts = {f: (JSFX / f).read_text(encoding="utf-8") for f in EFFECTS}
        texts["article"] = WIKI.read_text(encoding="utf-8")
        texts["REAPER.md (the live effects)"] = notes[notes.index("## Live versions of the Workshop tools"):]
        for name, t in texts.items():                       # the names are fingerprints in create_fixtures: never text here
            hit = F.names_in(t)
            self.assertIsNone(hit, f"{name}: {hit}")

    def test_balanced(self):
        for f in EFFECTS:
            code = clean(self.text[f])
            self.assertEqual(code.count("("), code.count(")"), f)
            self.assertEqual(code.count("["), code.count("]"), f)

    def test_names_never_collide_by_case(self):
        """JSFX names are case-insensitive: N and n are one variable."""
        for f in EFFECTS:
            names = collections.defaultdict(set)
            for w in re.findall(r"(?<![.\w$])([A-Za-z_]\w*)", clean(self.text[f])):
                names[w.lower()].add(w)
            for s in sliders(self.text[f]):
                names[s["name"].lower()].add(s["name"])
            self.assertEqual({k: v for k, v in names.items() if len(v) > 1}, {}, f)

    def test_every_call_is_a_function_that_exists(self):
        for f in EFFECTS:
            code = clean(self.text[f])
            defined = set(re.findall(r"function\s+(\w+)\s*\(", code))
            called = set(re.findall(r"(?<![\w.$])([A-Za-z_]\w*)\s*\(", code)) - {"function", "local"}
            self.assertEqual(called - defined - BUILTIN - {"if"}, set(), f)
            for fn in defined:
                self.assertGreater(len(re.findall(r"(?<![\w.$])%s\s*\(" % fn, code)), 1, f"{f}: {fn} is defined and never called")

    def test_every_name_read_is_set_somewhere(self):
        """EEL2 reads an unset name as 0 without a word, so a typo is silent. Every name must be set, a slider, a
        parameter, a local, or built in."""
        for f in EFFECTS:
            t = self.text[f]
            code = clean(t)
            known = set(PREDEFINED) | BUILTIN | {s["name"].lower() for s in sliders(t)}
            for m in re.finditer(r"function\s+\w+\s*\(([^)]*)\)\s*(?:local\s*\(([^)]*)\))?", code):
                for grp in m.groups():
                    known |= {x.strip().lower() for x in (grp or "").split(",") if x.strip()}
            setters = {x.lower() for x in re.findall(r"(?<![\w.$])([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*(?:[-+*/%^|&]?=)(?!=)", code)}
            known |= setters
            used = {w.lower() for w in re.findall(r"(?<![\w.$#])([A-Za-z_]\w*)\b(?!\s*\()", code)}
            self.assertEqual(sorted(used - known - {"function", "local"}), [], f)
            once = collections.Counter(w.lower() for w in re.findall(r"(?<![\w.$])([A-Za-z_]\w*)", code))
            single = sorted(w for w, c in once.items() if c == 1 and w not in known - setters)
            self.assertEqual(single, [], f"{f}: a name used once and set nowhere")

    def test_everything_set_in_init_is_not_a_builtin_name(self):
        """Some names are EEL2 functions: a variable called match stopped Hypnomix Main from compiling."""
        reserved = {"match", "matchi", "strlen", "strcpy", "slider", "sliderchange", "rand", "time", "eval", "stack_push",
                    "stack_pop", "trigger", "samplesblock", "tempo", "srate", "ext_noinit", "mem", "gmem"}
        for f in EFFECTS:
            code = clean(self.text[f])
            for w in re.findall(r"(?<![\w.$])([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*[-+*/%^|&]?=(?!=)", code):
                self.assertNotIn(w.lower(), reserved, f"{f}: {w}")

    def test_the_safety_stages_are_there(self):
        """Not a proof of anything: only that the stages the notes promise are in the code."""
        e, r, g = (self.text[f] for f in ("hypnomix_echo.jsfx", "hypnomix_reverb.jsfx", "hypnomix_grain.jsfx"))
        for t in (e, r, g):
            self.assertIn("function wsc(", t)                 # the wet signal's soft clip
            self.assertIn("function dn(", t)                  # flush to zero: no denormals
            self.assertIn("wsc(", re.sub(r"//[^\n]*", "", t).split("\n@sample")[1])
        self.assertIn("min(fb, 95)", e)                       # the feedback cap
        self.assertIn("function lsc(", e)                     # the limiter inside the echo's loop
        self.assertIn("function lsc(", r)
        self.assertIn("0.9999", r)                            # no loop gain at or over 1
        self.assertIn("never read the future", g)

    def test_memory_is_bounded_and_stated(self):
        for f in EFFECTS:
            self.assertIn("Memory, bounded", self.text[f], f)
        # the largest buffer of each, in slots at 192 kHz, against REAPER's default of 8 million slots
        sr = 192000
        self.assertLess(2 * (int(5.25 * sr) + 32) + 100, 8 * 1024 * 1024)                    # echo
        self.assertLess(2 * int(8 * sr) + 1032 + 6 * 64 + 8, 8 * 1024 * 1024)                # grain
        self.assertLess(8 * (int(0.3 * sr) + 32) + 2 * (int(0.6 * sr) + 16) + 6 * (int(0.015 * sr) + 8) + 300, 8 * 1024 * 1024)  # reverb


class StartingValues(unittest.TestCase):
    """The sliders start where the offline tools' parameters start (percent sliders are the offline 0..1 times 100)."""

    def start(self, f):
        return {s["name"]: s for s in sliders((JSFX / f).read_text(encoding="utf-8"))}

    def test_grain(self):
        from hypnomix.create import granulate as G
        s = self.start("hypnomix_grain.jsfx")
        p = {k: v.default for k, v in G.PARAMS.items()}
        pairs = {"gms": ("grain_ms", 1), "sspr": ("size_spray", 100), "ovl": ("overlap", 1), "dens": ("density", 1),
                 "scat": ("scatter", 100), "posn": ("position", 1), "sprms": ("spray_ms", 1), "pitch": ("pitch", 1),
                 "pspr": ("pitch_spray", 1), "pan": ("pan_spread", 100), "lspr": ("level_spray", 1), "revp": ("reverse", 100)}
        for name, (key, k) in pairs.items():
            self.assertAlmostEqual(s[name]["default"], p[key] * k, 6, name)
        self.assertEqual(s["wtype"]["items"][int(s["wtype"]["default"])], p["window"])
        self.assertEqual(s["wtype"]["items"], list(G.WINDOWS))
        self.assertEqual(s["level"]["default"], 0)

    def test_echo(self):
        from hypnomix.create import echo as E
        s = self.start("hypnomix_echo.jsfx")
        p = {k: v.default for k, v in E.PARAMS.items()}
        pairs = {"fb": ("feedback", 100), "pp": ("pingpong", 100), "locut": ("low_cut", 1), "hicut": ("high_cut", 1),
                 "drive": ("drive", 100), "wow": ("wow", 100), "flut": ("flutter", 100), "wowhz": ("wow_hz", 1),
                 "fluthz": ("flutter_hz", 1), "duck": ("duck", 1), "duckatk": ("duck_attack", 1), "duckrel": ("duck_release", 1),
                 "level": ("level", 1)}
        for name, (key, k) in pairs.items():
            self.assertAlmostEqual(s[name]["default"], p[key] * k, 6, name)
        self.assertEqual(s["note"]["items"][int(s["note"]["default"])], "1/8 dotted")     # the offline default, 1/8d

    def test_reverb(self):
        from hypnomix.create import reverb as V
        s = self.start("hypnomix_reverb.jsfx")
        p = {k: v.default for k, v in V.PARAMS.items()}
        pairs = {"size": ("size", 100), "decay": ("decay", 1), "predelay": ("predelay", 1), "damping": ("damping", 100),
                 "damphz": ("damp_hz", 1), "locut": ("low_cut", 1), "hicut": ("high_cut", 1), "modu": ("modulation", 100),
                 "diff": ("diffusion", 100), "width": ("width", 100), "early": ("early", 100), "level": ("level", 1)}
        for name, (key, k) in pairs.items():
            self.assertAlmostEqual(s[name]["default"], p[key] * k, 6, name)
        self.assertEqual(s["freeze"]["default"], 0)

    def test_ranges_hold_the_offline_range(self):
        """A live slider is never narrower than the offline option it copies (where the units are the same)."""
        from hypnomix.create import echo as E, reverb as V, granulate as G
        for f, mod, pairs in (
                ("hypnomix_echo.jsfx", E, {"locut": "low_cut", "hicut": "high_cut", "wowhz": "wow_hz", "fluthz": "flutter_hz",
                                           "duck": "duck", "duckatk": "duck_attack", "duckrel": "duck_release", "level": "level"}),
                ("hypnomix_reverb.jsfx", V, {"decay": "decay", "predelay": "predelay", "damphz": "damp_hz", "locut": "low_cut",
                                             "hicut": "high_cut", "level": "level"}),
                ("hypnomix_grain.jsfx", G, {"gms": "grain_ms", "ovl": "overlap", "dens": "density", "sprms": "spray_ms",
                                            "pitch": "pitch", "pspr": "pitch_spray", "lspr": "level_spray"})):
            s = self.start(f)
            for name, key in pairs.items():
                prm = mod.PARAMS[key]
                self.assertLessEqual(s[name]["lo"], prm.min + 1e-9, f"{f} {name}")
                self.assertGreaterEqual(s[name]["hi"], prm.max - 1e-9, f"{f} {name}")


HAVE_CC = bool(shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")) and np is not None
SR = 48000


def stated_slots(text, rate):
    """The memory the file's header states at the given rate, in slots (from 'N thousand at R kHz' or 'N million at R kHz')."""
    flat = re.sub(r"\n//\s*", " ", text)
    m = re.search(r"([\d.]+) (thousand|million) at %d kHz" % rate, flat)
    assert m, "the header states no memory at %d kHz" % rate
    return float(m.group(1)) * (1e3 if m.group(2) == "thousand" else 1e6)


def rms_db(x):
    return 20 * np.log10(max(float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))), 1e-12))


@unittest.skipUnless(HAVE_CC, "needs numpy and a C compiler")
class Running(unittest.TestCase):
    """The effects run (translated to C) on audio built here: what the arithmetic does, never what REAPER does or what is heard."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hypnomix-jsfx-")
        cls.exe = {}
        for name in ("grain", "echo", "reverb"):
            cls.exe[name] = Path(cls.tmp) / name
            compile_effect(JSFX / ("hypnomix_%s.jsfx" % name), cls.exe[name])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_fx(self, name, y, params=None, events=(), tempo=120.0, sr=SR):
        """y: (n, 2) or (n,) float; params {slider: value}; events [(seconds, slider, value)]. Returns (out (n, 2) float32, slots touched)."""
        y = np.asarray(y, np.float32)
        if y.ndim == 1:
            y = np.stack([y, y], 1)
        fi, fo = os.path.join(self.tmp, "in.f32"), os.path.join(self.tmp, "out.f32")
        y.astype("<f4").tofile(fi)
        args = [str(self.exe[name]), fi, fo, str(sr), str(tempo), str(len(y))]
        args += ["%s=%r" % (k, float(v)) for k, v in (params or {}).items()]
        args += ["@%r:%s=%r" % (float(t), k, float(v)) for t, k, v in events]
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = np.fromfile(fo, "<f4").reshape(-1, 2)
        m = re.search(r"slot (\d+)", r.stderr)
        return out, int(m.group(1)) + 1

    def extremes(self, f, which):
        return {s["name"]: (s["hi"] if which == "max" else s["lo"]) for s in sliders((JSFX / f).read_text(encoding="utf-8"))}

    def noise(self, secs, amp=0.9, seed=1, sr=SR):
        return (amp * np.random.default_rng(seed).uniform(-1, 1, int(secs * sr))).astype(np.float32)

    # ---- memory: read from what the code touches, not recomputed by hand
    def test_memory_touched_is_what_the_header_states_and_under_the_default(self):
        for name in ("grain", "echo", "reverb"):
            text = (JSFX / ("hypnomix_%s.jsfx" % name)).read_text(encoding="utf-8")
            for rate in (48, 192):
                _, slots = self.run_fx(name, np.zeros((1000, 2)), sr=rate * 1000)
                self.assertLess(slots, 8 * 1024 * 1024, "%s at %d kHz" % (name, rate))
                said = stated_slots(text, rate)
                self.assertLess(abs(slots - said) / said, 0.03, "%s at %d kHz: the header says %d, the code touches %d" % (name, rate, said, slots))

    # ---- silence in, silence out; mix 0 leaves the dry sound alone
    def test_silence_in_gives_silence_out_and_mix_zero_is_the_input(self):
        sig = self.noise(2.0, 0.5)
        for name in ("grain", "echo", "reverb"):
            out, _ = self.run_fx(name, np.zeros((SR, 2)), {"mix": 100})
            self.assertEqual(float(np.abs(out).max()), 0.0, name)
            out, _ = self.run_fx(name, sig, {"mix": 0})
            self.assertTrue(np.array_equal(out[:, 0], sig), name)

    # ---- echo
    def test_echo_repeats_land_on_the_note_value_of_the_host_tempo(self):
        click = np.zeros(SR * 3, np.float32)
        click[int(0.1 * SR)] = 0.8
        # note 7 = 1/8 dotted, 5 = 1/4, 2 = 1/2, 13 = 1/32 (see the slider's list)
        for tempo, note, beats in ((120, 7, 0.75), (100, 5, 1.0), (137, 2, 2.0), (120, 13, 0.125)):
            out, _ = self.run_fx("echo", click, {"mix": 100, "note": note, "fb": 0, "locut": 20, "hicut": 20000}, tempo=tempo)
            want = beats * 60.0 / tempo
            lo = int((0.1 + want * 0.5) * SR)
            hi = int((0.1 + want * 1.5) * SR)
            got = (lo + int(np.argmax(np.abs(out[lo:hi, 0])))) / SR - 0.1
            self.assertAlmostEqual(got, want, delta=0.002, msg="%d BPM note %d" % (tempo, note))

    def test_echo_feedback_decays_and_each_repeat_is_the_feedback_of_the_last(self):
        click = np.zeros(SR * 3, np.float32)
        click[int(0.1 * SR)] = 0.5
        out, _ = self.run_fx("echo", click, {"mix": 100, "note": 5, "fb": 40, "drive": 0, "locut": 20, "hicut": 20000})
        peaks = []
        for k in (1, 2, 3):
            c = int((0.1 + 0.5 * k) * SR)
            peaks.append(float(np.abs(out[c - 200:c + 200, 0]).max()))
        self.assertAlmostEqual(peaks[1] / peaks[0], 0.4, delta=0.04)
        self.assertAlmostEqual(peaks[2] / peaks[1], 0.4, delta=0.04)

    def test_echo_at_the_feedback_cap_never_grows_and_dies_away(self):
        loud = np.concatenate([self.noise(1.0, 0.9, 2), np.zeros(SR * 10, np.float32)])
        hot, _ = self.run_fx("echo", loud, {"mix": 100, "fb": 95, "note": 5, "level": 12, "locut": 20, "hicut": 20000})
        self.assertTrue(np.isfinite(hot).all())
        self.assertLess(float(np.abs(hot).max()), 1.0)
        out, _ = self.run_fx("echo", loud, {"mix": 100, "fb": 95, "note": 5, "locut": 20, "hicut": 20000})
        early = rms_db(out[int(1.5 * SR):int(2.5 * SR)])
        mid = rms_db(out[int(5.5 * SR):int(6.5 * SR)])
        late = rms_db(out[int(9.5 * SR):int(10.5 * SR)])
        self.assertLess(mid, early - 3)
        self.assertLess(late, mid - 3)
        # a constant held at the feedback cap settles under full scale
        out, _ = self.run_fx("echo", np.full(SR * 6, 0.9, np.float32), {"mix": 100, "fb": 95, "note": 5, "level": 12, "drive": 0})
        self.assertLess(float(np.abs(out).max()), 1.0)

    def test_echo_note_change_does_not_jump(self):
        tone = (0.5 * np.sin(2 * np.pi * 440 * np.arange(SR * 4) / SR)).astype(np.float32)
        base, _ = self.run_fx("echo", tone, {"mix": 100, "note": 5})
        moved, _ = self.run_fx("echo", tone, {"mix": 100, "note": 5}, events=[(2.0, "note", 8)])
        step0 = float(np.abs(np.diff(base[:, 0])).max())
        step1 = float(np.abs(np.diff(moved[:, 0])).max())
        self.assertLess(step1, 3.5 * step0)

    # ---- reverb
    def decay_seconds(self, h, sr=SR):
        """Backward integration of the squared response: the time from -5 to -35 dB, doubled to 60 dB."""
        e = np.cumsum(np.square(h[::-1].astype(np.float64)))[::-1]
        d = 10 * np.log10(e / e[0] + 1e-30)
        a = int(np.argmax(d <= -5))
        b = int(np.argmax(d <= -35))
        return 2.0 * (b - a) / sr

    def test_reverb_decay_is_the_decay_asked_for(self):
        imp = np.zeros((SR * 12, 2), np.float32)
        imp[100] = 0.8
        for asked in (1.0, 2.2, 4.0):
            h, _ = self.run_fx("reverb", imp, {"mix": 100, "decay": asked, "early": 0, "damping": 0, "locut": 20, "hicut": 20000})
            self.assertAlmostEqual(self.decay_seconds(h[:, 0]) / asked, 1.0, delta=0.10, msg="decay %s" % asked)

    def test_reverb_freeze_holds_the_tail(self):
        burst = np.concatenate([self.noise(0.3, 0.5, 4), np.zeros(SR * 9, np.float32)])
        out, _ = self.run_fx("reverb", burst, {"mix": 100, "decay": 2.0}, events=[(0.6, "freeze", 1)])
        a = rms_db(out[int(1.5 * SR):int(2.5 * SR)])
        b = rms_db(out[int(7.5 * SR):int(8.5 * SR)])
        self.assertLess(abs(a - b), 2.0)
        free, _ = self.run_fx("reverb", burst, {"mix": 100, "decay": 2.0})
        self.assertLess(rms_db(free[int(7.5 * SR):int(8.5 * SR)]), a - 20)

    def test_reverb_every_slider_at_both_ends_is_finite_and_under_full_scale(self):
        sig = self.noise(3.0, 0.9, 5)
        for which in ("max", "min"):
            p = self.extremes("hypnomix_reverb.jsfx", which)
            p["mix"] = 100
            out, _ = self.run_fx("reverb", sig, p)
            self.assertTrue(np.isfinite(out).all(), which)
            self.assertLess(float(np.abs(out).max()), 1.0, which)
        hot = dict(self.extremes("hypnomix_reverb.jsfx", "max"), mix=100, freeze=0, level=12)
        out, _ = self.run_fx("reverb", np.full((SR * 3, 2), 0.5, np.float32), hot)
        self.assertLess(float(np.abs(out).max()), 1.0)

    # ---- echo and grain at every slider extreme
    def test_echo_every_slider_at_both_ends_is_finite_and_under_full_scale(self):
        sig = self.noise(3.0, 0.9, 6)
        cases = [self.extremes("hypnomix_echo.jsfx", "max"), self.extremes("hypnomix_echo.jsfx", "min"),
                 dict(self.extremes("hypnomix_echo.jsfx", "max"), note=14, free_ms=1, mix=100, level=12, duck=0, pp=100)]
        for p in cases:
            p = dict(p, mix=100)
            out, _ = self.run_fx("echo", sig, p)
            self.assertTrue(np.isfinite(out).all())
            self.assertLess(float(np.abs(out).max()), 1.0)

    def test_grain_every_slider_at_both_ends_is_finite_and_under_full_scale(self):
        sig = self.noise(3.0, 0.9, 7)
        cases = [self.extremes("hypnomix_grain.jsfx", "max"), self.extremes("hypnomix_grain.jsfx", "min"),
                 dict(self.extremes("hypnomix_grain.jsfx", "max"), freeze=0, level=12, gms=2000, ovl=48)]
        for p in cases:
            p = dict(p, mix=100)
            out, _ = self.run_fx("grain", sig, p)
            self.assertTrue(np.isfinite(out).all())
            self.assertLess(float(np.abs(out).max()), 1.0)

    # ---- grain
    def test_grain_same_seed_same_samples_and_it_never_reads_the_future(self):
        sig = self.noise(2.0, 0.5, 8)
        a, _ = self.run_fx("grain", sig, {"mix": 100, "seedv": 3})
        b, _ = self.run_fx("grain", sig, {"mix": 100, "seedv": 3})
        c, _ = self.run_fx("grain", sig, {"mix": 100, "seedv": 4})
        self.assertTrue(np.array_equal(a, b))
        self.assertFalse(np.array_equal(a, c))
        self.assertFalse(np.allclose(a[:, 0], sig, atol=1e-3))                 # the cloud is not the input
        imp = np.zeros((SR * 8, 2), np.float32)
        imp[5 * SR] = 0.9
        out, _ = self.run_fx("grain", imp, {"mix": 100})
        self.assertEqual(float(np.abs(out[:5 * SR]).max()), 0.0)               # nothing before the sound arrives

    def cloud_level_db(self, params):
        """The cloud's rms against the input's, over 10 s of three tones and a little noise, skipping the first 2 s."""
        t = np.arange(10 * SR) / SR
        y = (0.25 * np.sin(2 * np.pi * 220 * t) + 0.2 * np.sin(2 * np.pi * 330 * t) + 0.15 * np.sin(2 * np.pi * 550 * t)
             + 0.05 * np.random.default_rng(3).standard_normal(len(t))).astype(np.float32)
        out, _ = self.run_fx("grain", y, dict(params, mix=100))
        self.assertLess(float(np.abs(out).max()), 1.0)
        return rms_db(out[2 * SR:, 0]) - rms_db(y[2 * SR:])

    def test_grain_level_holds_near_two_db_under_the_input_when_the_grains_fill_the_time(self):
        """The loudness claim of the article. Before the repair a 2 s grain at 600 a second came out 13 dB under (the level
        rule counted the grains wanted, 64 at most sound)."""
        for params, lo, hi in (({}, -3.5, -0.5), ({"gms": 2000, "dens": 600}, -4.5, 0.0), ({"ovl": 1}, -3.5, -0.5),
                               ({"ovl": 48}, -3.5, -0.5), ({"gms": 5}, -3.5, 0.0), ({"pitch": 12}, -3.5, -0.5),
                               ({"gms": 2000, "ovl": 48, "pitch": 36}, -4.5, 0.0), ({"gms": 2000, "dens": 600, "pitch": 12}, -5.0, 0.0)):
            db = self.cloud_level_db(params)
            self.assertTrue(lo <= db <= hi, "%s: %.2f dB" % (params, db))

    def test_grain_a_very_sparse_cloud_is_quieter_as_the_article_says(self):
        db = self.cloud_level_db({"gms": 20, "ovl": 0.1})
        self.assertTrue(-8.5 <= db <= -4.5, "%.2f dB" % db)


class Notes(unittest.TestCase):
    def test_the_notes_state_the_sparse_cloud_exception(self):
        header = re.sub(r"\n//\s*", " ", (JSFX / "hypnomix_grain.jsfx").read_text(encoding="utf-8"))
        self.assertIn("overlap under about 0.25", header)
        self.assertIn("under an overlap of about 0.25", WIKI.read_text(encoding="utf-8"))


class Article(unittest.TestCase):
    def test_the_article_is_there_and_names_the_effects(self):
        t = WIKI.read_text(encoding="utf-8")
        head = t.split("-->")[0]
        for key in ("title:", "sub:", "group: Workshop", "teaser:"):
            self.assertIn(key, head)
        for name in ("hypnomix_grain", "hypnomix_echo", "hypnomix_reverb"):
            self.assertIn("<code>%s</code>" % name, t)
        self.assertNotIn("/Us" + "ers/", t)


if __name__ == "__main__":
    unittest.main()
