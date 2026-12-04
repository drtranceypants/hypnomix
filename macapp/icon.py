"""Draw the HypnoMix app icon (Solar Spectrum Glow wavy rainbow spiral + large subwoofer speaker cone on a dark macOS squircle) and write an .icns or Windows .ico. Usage: icon.py OUT.icns|OUT.ico"""
import math, subprocess, sys, tempfile
from pathlib import Path

import numpy as np
import soundfile  # noqa: F401  (proves the HypnoMix environment is the one running this)

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:
    sys.exit("Pillow is not installed: skipping the icon")

# Solar Spectrum Glow palette (matches HypnoMix Studio UI rainbow spectrum)
PALETTE = (
    (0xF4, 0x3F, 0x5E),  # ruby rose
    (0xFB, 0x92, 0x3C),  # tangerine
    (0xFB, 0xBF, 0x24),  # warm gold
    (0x34, 0xD3, 0x99),  # emerald mint
    (0x38, 0xBD, 0xF8),  # sapphire cyan
    (0x81, 0x8C, 0xF8),  # indigo
    (0xC0, 0x84, 0xFC),  # electric violet
    (0xF4, 0x3F, 0x5E),  # loop back to ruby rose
)
BG_PLATE = (13, 14, 21, 255)


def _lerp_palette(t):
    x = (float(t) % 1.0) * (len(PALETTE) - 1)
    i = min(int(x), len(PALETTE) - 2)
    f = 0.5 - 0.5 * math.cos(math.pi * (x - i))
    c0, c1 = PALETTE[i], PALETTE[i + 1]
    return (
        int(round(c0[0] * (1.0 - f) + c1[0] * f)),
        int(round(c0[1] * (1.0 - f) + c1[1] * f)),
        int(round(c0[2] * (1.0 - f) + c1[2] * f)),
    )


def draw(n):
    s = 4 if n <= 256 else 2
    S = max(128, n * s)
    cx = cy = S * 0.5
    small = n <= 28

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # Dark obsidian macOS squircle plate with subtle rim highlight
    pad = int(S * 0.055)
    rad = int(S * 0.215)
    plate = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pd = ImageDraw.Draw(plate)
    pd.rounded_rectangle(
        (pad, pad, S - pad, S - pad),
        radius=rad,
        fill=BG_PLATE,
        outline=(255, 255, 255, 42),
        width=max(1, S // 190),
    )
    canvas = Image.alpha_composite(canvas, plate)

    # Continuous wavy Solar Spectrum spiral radiating around the large subwoofer cone
    turns = 2.45 if small else 3.15
    r_in = S * (0.225 if small else 0.215)
    r_out = S * 0.425
    half_w = max(2.2, S * (0.022 if small else 0.0155))
    amp = S * (0.0055 if small else 0.0080)

    n_pts = 800 if small else 2400
    u = np.linspace(0.0, 1.0, n_pts)
    theta = -np.pi * 0.5 + u * (turns * 2.0 * np.pi)
    env = np.sin(np.pi * np.clip(u * 7.0, 0.0, 1.0) * 0.5) * np.sin(
        np.pi * np.clip((1.0 - u) * 7.0, 0.0, 1.0) * 0.5
    )
    r = (r_in + u * (r_out - r_in)) + amp * env * np.sin(13.0 * theta + 0.6 * np.sin(3.0 * theta))
    xs = cx + r * np.cos(theta)
    ys = cy + r * np.sin(theta)

    rib = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rib)
    for idx in range(0, n_pts, 2 if small else 1):
        x, y = xs[idx], ys[idx]
        col = _lerp_palette(u[idx] * 1.12)
        rd.ellipse((x - half_w, y - half_w, x + half_w, y + half_w), fill=col + (255,))

    if not small:
        glow = rib.filter(ImageFilter.GaussianBlur(radius=S * 0.015))
        canvas = Image.alpha_composite(canvas, glow)
    canvas = Image.alpha_composite(canvas, rib)

    # Large, unmistakable center subwoofer speaker cone
    rf = S * (0.225 if small else 0.212)
    if not small:
        sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        sd.ellipse((cx - rf * 1.06, cy - rf * 1.06, cx + rf * 1.06, cy + rf * 1.06), fill=(0, 0, 0, 185))
        sh = sh.filter(ImageFilter.GaussianBlur(radius=S * 0.014))
        canvas = Image.alpha_composite(canvas, sh)

    cone = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cone)

    # 1. Outer machined metal speaker basket + 4 mounting bolts
    cd.ellipse((cx - rf, cy - rf, cx + rf, cy + rf), fill=(44, 48, 60, 255), outline=(140, 148, 170, 160), width=max(1, S // 180))
    if not small:
        r_bolt = rf * 0.89
        br = max(1.5, S * 0.0115)
        for deg in (45, 135, 225, 315):
            a = math.radians(deg)
            bx, by = cx + r_bolt * math.cos(a), cy + r_bolt * math.sin(a)
            cd.ellipse((bx - br, by - br, bx + br, by + br), fill=(18, 20, 28, 255), outline=(150, 158, 180, 150), width=max(1, S // 300))

    # 2. Thick rubber surround roll + top highlight arc
    r_sur = rf * 0.81
    cd.ellipse((cx - r_sur, cy - r_sur, cx + r_sur, cy + r_sur), fill=(26, 29, 38, 255), outline=(74, 80, 98, 220), width=max(2, S // 120))
    if not small:
        cd.arc((cx - r_sur * 0.94, cy - r_sur * 0.94, cx + r_sur * 0.94, cy + r_sur * 0.94), 205, 335, fill=(175, 185, 210, 110), width=max(2, S // 160))

    # 3. Recessed woofer cone with concentric acoustic ribs
    r_cone = rf * 0.66
    cd.ellipse((cx - r_cone, cy - r_cone, cx + r_cone, cy + r_cone), fill=(36, 40, 52, 255), outline=(16, 18, 25, 240), width=max(1, S // 200))
    if not small:
        for frac in (0.56, 0.46):
            rr = rf * frac
            cd.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(66, 72, 92, 135), width=max(1, S // 280))

    # 4. Domed center dust cap + glossy specular highlight
    r_cap = rf * (0.40 if small else 0.36)
    cd.ellipse((cx - r_cap, cy - r_cap, cx + r_cap, cy + r_cap), fill=(22, 24, 34, 255), outline=(110, 120, 148, 175), width=max(1, S // 220))
    r_cap_in = r_cap * 0.80
    cd.ellipse((cx - r_cap_in, cy - r_cap_in, cx + r_cap_in, cy + r_cap_in), fill=(32, 36, 48, 255))
    cd.arc((cx - r_cap * 0.72, cy - r_cap * 0.72, cx + r_cap * 0.72, cy + r_cap * 0.72), 205, 295, fill=(255, 255, 255, 205), width=max(2, S // 170))

    canvas = Image.alpha_composite(canvas, cone)
    return canvas.resize((n, n), Image.LANCZOS)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    if out.suffix.lower() == ".ico":  # Windows installer: one .ico with adaptive multi-size frames
        sizes = [16, 24, 32, 48, 64, 128, 256]
        frames = [draw(sz) for sz in sizes]
        frames[-1].save(out, format="ICO", append_images=frames[:-1], sizes=[(sz, sz) for sz in sizes])
        print("icon", out)
        sys.exit(0)
    with tempfile.TemporaryDirectory() as td:
        iconset = Path(td) / "Hypnomix.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            draw(size).save(iconset / f"icon_{size}x{size}.png")
            draw(size * 2).save(iconset / f"icon_{size}x{size}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)
    print("icon", out)
