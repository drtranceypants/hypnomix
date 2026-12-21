"""How wide a Max for Live device's text is, for the layout checks in tests/test_m4l_device_layout.py.

Live 12 draws Max for Live text in Ableton Sans Small. WIDTH holds that font's advance widths in thousandths of the
font size: for each character, the wider of its Regular and Bold cuts (measured from the font files inside Live 12.1,
rounded). Arial runs about 5-10 percent narrower, so a string that fits here fits in either font. Characters missing
from the table count as an 'M' (the widest letter) so an unknown glyph can only make the estimate wider.
"""
import math

WIDTH = {
    " ": 230, "!": 357, '"': 510, "#": 590, "$": 590, "%": 909, "&": 755, "'": 285, "(": 433, ")": 433, "*": 462,
    "+": 590, ",": 340, "-": 410, ".": 340, "/": 480, "0": 600, "1": 600, "2": 600, "3": 600, "4": 600, "5": 600,
    "6": 600, "7": 600, "8": 600, "9": 600, ":": 340, ";": 353, "<": 600, "=": 590, ">": 590, "?": 508, "@": 917,
    "A": 704, "B": 629, "C": 704, "D": 719, "E": 601, "F": 589, "G": 747, "H": 745, "I": 324, "J": 574, "K": 690,
    "L": 511, "M": 910, "N": 748, "O": 757, "P": 661, "Q": 757, "R": 671, "S": 605, "T": 632, "U": 722, "V": 700,
    "W": 997, "X": 690, "Y": 641, "Z": 625, "[": 407, "\\": 480, "]": 407, "^": 590, "_": 600, "`": 600, "a": 584,
    "b": 647, "c": 579, "d": 646, "e": 592, "f": 458, "g": 639, "h": 632, "i": 286, "j": 286, "k": 578, "l": 286,
    "m": 917, "n": 632, "o": 618, "p": 647, "q": 646, "r": 475, "s": 512, "t": 470, "u": 630, "v": 564, "w": 789,
    "x": 552, "y": 557, "z": 512, "{": 463, "|": 423, "}": 433, "~": 600, "·": 340, "–": 700,
    "—": 990, "…": 972, "→": 579, "é": 592, "°": 398,
}
LINE = 1.4       # line pitch of a Max comment in font sizes: Live 12 shows 4 lines (not 5) of 8.5 pt in the 52 px CRITIC STATUS box
PAD = 2.0        # Max insets text about 2 px from each side of its box


def text_width(s, size):
    """Width in pixels of one line of `s` at font size `size`."""
    return sum(WIDTH.get(c, WIDTH["M"]) for c in s) * size / 1000.0


def wrap(s, size, width):
    """Lines Max's word wrap makes of `s` in a box `width` pixels wide (a word longer than a line breaks mid-word)."""
    inner = width - 2 * PAD
    lines = []
    for para in str(s).split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = word if not cur else cur + " " + word
            if text_width(cand, size) <= inner:
                cur = cand
                continue
            if cur:
                lines.append(cur)
            cur = word
            while text_width(cur, size) > inner and len(cur) > 1:   # break an over-long word
                k = len(cur)
                while k > 1 and text_width(cur[:k], size) > inner:
                    k -= 1
                lines.append(cur[:k])
                cur = cur[k:]
        lines.append(cur)
    return lines


def lines_fit(size, height):
    """How many lines of text at `size` a box `height` pixels tall shows whole (0 when not even one fits)."""
    return int(math.floor((height + 0.01) / (size * LINE)))
