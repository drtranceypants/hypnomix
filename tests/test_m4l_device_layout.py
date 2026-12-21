"""Layout checks over every Max for Live device the app builds: what Live shows in the device's 169 px strip.

Before 60077b69 HypnoRemix showed five empty cards in Live 12: its jsui backdrop, the patch's first box, was drawn over
all 32 controls and labels, and no test caught it. These checks read the generated patchers of all eleven devices:
  (a) a jsui or panel that covers other presentation objects sits in Max's background layer ("background": 1) or is
      listed after them (Live draws earlier boxes on top, so a canvas listed first hid all 32 controls; Groove Drummer's canvas
      is listed last and shows every control);
  (b) every presentation object fits inside the device (its width, and Live's 169 px device height);
  (c) text fits its box at its font size, measured with Live 12's own font (tests/_m4l_text.py), including the status
      text HypnoRemix sets while it runs;
  (d) no two controls or labels overlap.
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import (
    aligndevice as AD,
    device as D,
    entrancerdevice as ED,
    groovedrummerdevice as GDD,
    m4l_ab_device as MAB,
    m4l_arranger_device as MAD,
    m4l_chat_device as MCD,
    m4l_remixer_device as MRD,
    probe as PR,
    turnarounddevice as TD,
)
from tests._m4l_text import PAD, lines_fit, text_width, wrap
from tests.test_m4l_all_devices import _write_blank_amxd_template

DEVICE_H = 169.0          # a Live device's height
CANVASES = ("jsui", "panel")
MENU_ARROW = 8.0          # live.menu draws its arrow beside the item text
LIVE_FONT = 9.0           # live.* objects' default font size
ROOT = Path(__file__).resolve().parents[1]

# Entrancer menu items wider than their 64 px menus. These names are shared with HypnoDAW's DJ panel, the Ardour
# script and the docs, so renaming them is the owner's call; the test fails if a new one appears, or if one is fixed and
# still listed here.
KNOWN_CLIPPED_MENU_ITEMS = {
    ("HypnoMix Entrancer.amxd", "c-iso_mode"): {"250/2.5k DJ", "180/3.2k Club", "300/2.0k Warm"},
    ("HypnoMix Entrancer.amxd", "c-width_mode"): {"M/S Breathe", "Steady Wide", "Velvet Wide"},
    ("HypnoMix Entrancer.amxd", "c-sat_mode"): {"Triode Tube", "Console Warmth"},
    ("HypnoMix Entrancer.amxd", "c-washout_mode"): {"Space Swell"},
    ("HypnoMix Entrancer.amxd", "c-dist_mode"): {"Tape Crunch"},
    ("HypnoMix Entrancer.amxd", "c-warmth_mode"): {"Transformer"},
}


def _overlap(a, b):
    x1, y1, w1, h1 = a
    x2, y2, w2, h2 = b
    return x1 < x2 + w2 and x2 < x1 + w1 and y1 < y2 + h2 and y2 < y1 + h1


def _rect(bx):
    return tuple(float(v) for v in bx["presentation_rect"])


def _valueof(bx):
    return bx.get("saved_attribute_attributes", {}).get("valueof", {})


def _shown(bx):
    return bx.get("presentation") == 1 and "presentation_rect" in bx and not bx.get("hidden")


class TestM4LDeviceLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="hypnomix-m4l-layout-")
        root = Path(cls._tmp.name)
        tpl = _write_blank_amxd_template(root / "Max Audio Effect.amxd")
        hm = D.build(root / "Hypnomix", tpl)
        PR.build(hm, tpl)
        paths = {
            "HypnoMix Entrancer.amxd": ED.build(root / "Entrancer", tpl),
            "Hypnomix.amxd": hm,
            "HypnomixProbe.amxd": hm,
            "HypnomixMain.amxd": hm,
            "Hypnomix Align.amxd": AD.build(root / "Align", tpl),
            MCD.AMXD_NAME: MCD.build(root / "Chat", tpl),
            MAD.AMXD_NAME: MAD.build(root / "Arranger", tpl),
            MRD.AMXD_NAME: MRD.build(root / "HypnoRemix", tpl),
            MAB.AMXD_NAME: MAB.build(root / "AB", tpl),
            # a missing template makes Groove Drummer use its built-in blank MIDI device, on any machine
            GDD.AMXD_FILE: GDD.build(root / "Groove Drummer", root / "no-template.amxd"),
            TD.DEVICE_FILE: TD.build(root / "Turnaround", tpl),
        }
        cls.patchers = {}
        for name, folder in paths.items():
            _, patch = D.read_amxd(Path(folder) / name)
            cls.patchers[name] = patch["patcher"]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _shown_boxes(self, name):
        return [b["box"] for b in self.patchers[name]["boxes"] if _shown(b["box"])]

    def test_all_eleven_devices_are_checked(self):
        self.assertEqual(len(self.patchers), 11)
        for name, p in self.patchers.items():
            self.assertEqual(p.get("openinpresentation"), 1, name)
            self.assertTrue(self._shown_boxes(name), f"{name} shows nothing in Live")

    def test_a_canvas_over_other_objects_is_behind_them(self):
        for name in self.patchers:
            boxes = self._shown_boxes(name)
            for i, bx in enumerate(boxes):
                if bx.get("maxclass") not in CANVASES or bx.get("background") == 1:
                    continue
                for o in boxes[i + 1:]:
                    if _overlap(_rect(bx), _rect(o)):
                        self.fail(f"{name}: {bx.get('maxclass')} {bx['id']} would hide {o['id']} ({o.get('maxclass')}) "
                                  "in Live; give it \"background\": 1 or list it after the objects it covers")

    def test_hypnoremix_controls_stay_inside_the_card_they_start_in(self):
        """The jsui draws five column cards (drawCard in the device's script). A control that starts inside a card must end
        inside it: the Loudness menu once ended 2 px past its card, over the gap to the next column."""
        src = Path(MRD.__file__).read_text(encoding="utf-8")
        cards = [tuple(float(v) for v in m) for m in re.findall(r"^\s+drawCard\((\d+), (\d+), (\d+), (\d+)\);", src, re.M)]
        self.assertEqual(len(cards), 5, cards)
        checked = 0
        for bx in self._shown_boxes(MRD.AMXD_NAME):
            if bx.get("maxclass") in CANVASES:
                continue
            x, y, w, h = _rect(bx)
            for cx, cy, cw, ch in cards:
                if cx <= x < cx + cw and cy <= y < cy + ch:
                    checked += 1
                    self.assertLessEqual(x + w, cx + cw + 0.01, f"{bx['id']} {bx.get('varname') or bx.get('text')!r} ends at x={x + w}, past its card's {cx + cw}")
                    self.assertLessEqual(y + h, cy + ch + 0.01, f"{bx['id']} ends at y={y + h}, past its card's {cy + ch}")
        self.assertGreater(checked, 20, checked)

    def test_every_presentation_object_fits_inside_the_device(self):
        for name, p in self.patchers.items():
            dev_w = float(p["devicewidth"])
            for bx in self._shown_boxes(name):
                x, y, w, h = _rect(bx)
                with self.subTest(device=name, box=bx["id"]):
                    self.assertTrue(w > 0 and h > 0, f"{bx['id']} has no size")
                    self.assertGreaterEqual(x, 0.0)
                    self.assertGreaterEqual(y, 0.0)
                    self.assertLessEqual(x + w, dev_w + 0.01, f"{bx['id']} ends at x={x + w}, past the device's {dev_w}")
                    self.assertLessEqual(y + h, DEVICE_H + 0.01, f"{bx['id']} ends at y={y + h}, below Live's {DEVICE_H}")

    def test_no_two_controls_or_labels_overlap(self):
        for name in self.patchers:
            items = [bx for bx in self._shown_boxes(name) if bx.get("maxclass") not in CANVASES]
            for i, a in enumerate(items):
                for b in items[i + 1:]:
                    self.assertFalse(_overlap(_rect(a), _rect(b)),
                                     f"{name}: {a['id']} ({a.get('maxclass')} {_rect(a)}) overlaps "
                                     f"{b['id']} ({b.get('maxclass')} {_rect(b)})")

    def _text_problems(self, name, bx):
        """What text in `bx` would not fit its box."""
        cls = bx.get("maxclass")
        x, y, w, h = _rect(bx)
        default = float(self.patchers[name].get("default_fontsize", 12.0))
        size = float(bx.get("fontsize", LIVE_FONT if str(cls).startswith("live.") else default))
        vo = _valueof(bx)
        out = []
        if cls in ("comment", "live.comment", "message"):
            lines = wrap(bx.get("text", ""), size, w)
            if len(lines) > lines_fit(size, h):
                out.append(f"{bx.get('text')!r} needs {len(lines)} lines, the box shows {lines_fit(size, h)}: {lines}")
        elif cls == "live.text":
            if size * 1.2 > h + 0.01:
                out.append(f"box {h} px tall for {size} pt text")
            for t in sorted({str(bx.get("text", "")), str(bx.get("texton", ""))}):
                if text_width(t, size) > w - 2 * PAD:
                    out.append(f"{t!r} is {text_width(t, size):.0f} px in a {w:.0f} px button")
        elif cls == "live.menu":
            known = KNOWN_CLIPPED_MENU_ITEMS.get((name, bx.get("id")), set())
            for t in vo.get("parameter_enum", []):
                clipped = text_width(t, size) > w - 2 * PAD - MENU_ARROW
                if clipped and t not in known:
                    out.append(f"menu item {t!r} is {text_width(t, size):.0f} px in a {w:.0f} px menu")
                if not clipped and t in known:
                    out.append(f"menu item {t!r} fits now: take it out of KNOWN_CLIPPED_MENU_ITEMS")
        elif cls == "live.tab":
            items = vo.get("parameter_enum", [])
            per = w / max(1, len(items)) if bx.get("num_lines_presentation", 1) == 1 else w
            for t in items:
                if text_width(t, size) > per - 2 * PAD:
                    out.append(f"tab {t!r} is {text_width(t, size):.0f} px in a {per:.0f} px tab")
        elif cls in ("live.dial", "live.numbox"):
            t = str(vo.get("parameter_shortname", ""))
            if cls == "live.dial" and text_width(t, size) > w:
                out.append(f"dial name {t!r} is {text_width(t, size):.0f} px over a {w:.0f} px dial")
        return out

    def test_text_fits_its_box_in_every_device(self):
        problems = []
        for name in self.patchers:
            for bx in self._shown_boxes(name):
                problems += [f"{name} {bx['id']}: {p}" for p in self._text_problems(name, bx)]
        self.assertEqual(problems, [], "\n".join(problems))

    def test_every_known_clipped_menu_item_still_exists(self):
        for (name, bid), items in KNOWN_CLIPPED_MENU_ITEMS.items():
            bx = next((bx for bx in self._shown_boxes(name) if bx.get("id") == bid), None)
            self.assertIsNotNone(bx, f"{name} {bid} is gone: update KNOWN_CLIPPED_MENU_ITEMS")
            self.assertLessEqual(items, set(_valueof(bx).get("parameter_enum", [])), f"{name} {bid}")


def _js_messages(js, func):
    """Every message `js` passes to func(...): string literals as written, `${...}` and `" + x + "` parts as '00.0'."""
    out = []
    for m in re.finditer(re.escape(func) + r"\(", js):
        depth, i = 1, m.end()
        while depth and i < len(js):
            depth += {"(": 1, ")": -1}.get(js[i], 0)
            i += 1
        arg = js[m.end():i - 1].strip()
        if not arg or arg[0] not in "'\"`":
            continue
        if arg[0] == "`":
            arg = re.sub(r"\$\{[^`]*?\}", "00.0", arg)
        else:
            arg = re.sub(r"""(["'])\s*\+\s*.*?\s*\+\s*(["'])""", "00.0", arg)
        lit = re.match(r"""(["'`])(.*?)(?<!\\)\1""", arg, re.S)
        if lit:
            out.append(json.loads('"' + lit.group(2).replace('"', '\\"') + '"') if lit.group(1) != "`"
                       else lit.group(2).replace("\\n", "\n").replace("\\u2014", "—"))
    return out


class TestTextFitHelper(unittest.TestCase):
    """lines_fit never calls an under-sized box one line tall, and matches what Live 12 shows."""

    def test_a_box_too_short_for_one_line_shows_none(self):
        self.assertEqual(lines_fit(12.0, 2.0), 0)
        self.assertEqual(lines_fit(9.0, 8.0), 0)
        self.assertEqual(lines_fit(9.0, 14.0), 1)

    def test_the_52_px_status_box_shows_four_lines_not_five(self):
        self.assertEqual(lines_fit(8.5, 52.0), 4)


class TestHypnoRemixRuntimeText(unittest.TestCase):
    """The status, score and bridge lines HypnoRemix sets while it runs fit the boxes the device gives them."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="hypnomix-m4l-layout-")
        cls.addClassCleanup(tmp.cleanup)
        tpl = _write_blank_amxd_template(Path(tmp.name) / "Max Audio Effect.amxd")
        folder = MRD.build(Path(tmp.name) / "HypnoRemix", tpl)
        _, patch = D.read_amxd(folder / MRD.AMXD_NAME)
        cls.boxes = {b["box"].get("text"): b["box"] for b in patch["patcher"]["boxes"]
                     if b["box"].get("maxclass") == "comment"}
        cls.bridge = (ROOT / "hypnomix/app/hypnoremix_m4l/hypnoremix_bridge.js").read_text(encoding="utf-8")
        cls.server = (ROOT / "hypnomix/app/hypnoremix_m4l/hypnoremix_server.py").read_text(encoding="utf-8")

    def _fits(self, box, msg):
        x, y, w, h = _rect(box)
        size = float(box["fontsize"])
        lines = wrap(msg, size, w)
        return len(lines) <= lines_fit(size, h), lines

    def _status_cut(self, msg):
        # hypnoremix_bridge.js fitStatus and the jsui's postStatus: check ids dropped, cut to STATUS_MAX characters
        cap = int(re.search(r"STATUS_MAX = (\d+)", self.bridge).group(1))
        s = re.sub(r"\s+", " ", re.sub(r"\[#\d+ [A-Za-z0-9_]+\]\s*", "", msg)).strip()
        return s if len(s) <= cap else s[:cap - 3].rstrip() + "..."

    def test_the_bridge_line_fits_on_its_one_line(self):
        box = self.boxes["Bridge: Starting..."]
        msgs = _js_messages(self.bridge, "setBridgeLabel")
        self.assertGreaterEqual(len(msgs), 3, msgs)
        for m in msgs:
            ok, lines = self._fits(box, m)
            self.assertTrue(ok, f"{m!r} needs {len(lines)} lines in the one-line bridge box: {lines}")

    def test_every_status_message_fits_the_critic_status_box(self):
        box = self.boxes["Ready - drop on Master"]
        msgs = _js_messages(self.bridge, "setStatus")
        too_short = re.search(r'f"(Too short to judge[^"]*)"\s*\n\s*f"([^"]*)"', self.server)
        self.assertIsNotNone(too_short, "the server's 'Too short to judge' message moved")
        msgs.append((too_short.group(1) + too_short.group(2)).replace("{MIN_CAPTURE_SECONDS:g}", "3")
                    .replace("{cap_seconds:.1f}", "2.4"))
        # the longest status the cut allows, made of real words
        msgs.append("Ratchet done, fix by hand: [#6 tonal_balance_corridor] Excessive sub-bass boom (35–120 Hz is "
                    "+38.75 dB relative to 800–2000 Hz; max +12 dB)")
        # and two more made of wide words (capitals, m and w): Live 12 shows 4 lines of this box, not 5
        msgs.append("Mastering the whole Mix Without Windows Makes Wonderful Memories When Mixing Mellow Moods Again Now")
        msgs.append("Ratchet done, but the Master Bus Limiter Clipped Hard; Reduce Output Gain Immediately Please Now OK")
        self.assertGreaterEqual(len(msgs), 15, msgs)
        for m in msgs:
            shown = self._status_cut(m)
            ok, lines = self._fits(box, shown)
            self.assertTrue(ok, f"{shown!r} needs {len(lines)} lines in the CRITIC STATUS box: {lines}")

    def test_every_score_message_fits_the_score_box(self):
        box = self.boxes["Score --/10\nLUFS --"]
        msgs = [m.replace("00.0/10", "10.0/10") for m in _js_messages(self.bridge, "setScore")]
        self.assertGreaterEqual(len(msgs), 2, msgs)
        for m in msgs + [box["text"]]:
            ok, lines = self._fits(box, m.replace("00.0", "-14.2"))
            self.assertTrue(ok, f"{m!r} needs {len(lines)} lines in the score box: {lines}")


if __name__ == "__main__":
    unittest.main()
