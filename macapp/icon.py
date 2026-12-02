"""Draw the HypnoMix app icon (continuous wavy rainbow spiral + subwoofer cone on a transparent background) and write an .icns or Windows .ico. Usage: icon.py OUT.icns|OUT.ico"""
import subprocess, sys, tempfile
from pathlib import Path

import numpy as np
import soundfile  # noqa: F401  (proves the HypnoMix environment is the one running this)

try:
    from PIL import Image, ImageDraw
except ImportError:
    sys.exit("Pillow is not installed: skipping the icon")

PALETTE = (
    (0xEB, 0x34, 0x34),  # red
    (0xF5, 0x7C, 0x20),  # orange
    (0xF7, 0xC9, 0x26),  # yellow
    (0x34, 0xC2, 0x64),  # green
    (0x20, 0xBA, 0xD1),  # cyan
    (0x3A, 0x76, 0xF0),  # blue
    (0x9B, 0x4E, 0xE6),  # violet
    (0xE6, 0x3B, 0x94),  # magenta
    (0xEB, 0x34, 0x34),  # loop back to red
)


def _lerp_palette(t):
    x = (float(t) % 1.0) * (len(PALETTE) - 1)
    i = min(int(x), len(PALETTE) - 2)
    f = 0.5 - 0.5 * float(np.cos(np.pi * (x - i)))
    c0, c1 = PALETTE[i], PALETTE[i + 1]
    return (
        int(round(c0[0] * (1.0 - f) + c1[0] * f)),
        int(round(c0[1] * (1.0 - f) + c1[1] * f)),
        int(round(c0[2] * (1.0 - f) + c1[2] * f)),
    )


def draw(n):
    # Supersample so curves and cone rings anti-alias cleanly on a 100% transparent RGBA canvas.
    s = 4 if n <= 256 else 2
    S = max(128, n * s)
    cx = cy = S * 0.5
    small = n <= 28

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # Continuous wavy Archimedean spiral radiating around the center subwoofer cone (generous outer radius, zero plate).
    turns = 2.65 if small else 3.85
    r_in = S * (0.205 if small else 0.165)
    r_out = S * (0.452 if small else 0.476)
    half_w = max(2.2, S * (0.020 if small else 0.0152))
    amp = S * (0.0058 if small else 0.0082)

    n_pts = 900 if small else 2800
    u = np.linspace(0.0, 1.0, n_pts)
    theta = -np.pi * 0.5 + u * (turns * 2.0 * np.pi)
    env = np.sin(np.pi * np.clip(u * 8.0, 0.0, 1.0) * 0.5) * np.sin(
        np.pi * np.clip((1.0 - u) * 8.0, 0.0, 1.0) * 0.5
    )
    r = (r_in + u * (r_out - r_in)) + amp * env * np.sin(13.0 * theta + 0.6 * np.sin(3.0 * theta))
    xs = cx + r * np.cos(theta)
    ys = cy + r * np.sin(theta)

    art = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    edge = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ed = ImageDraw.Draw(edge)
    ew = max(1.0, S * 0.0012)
    for idx in range(0, n_pts, 2 if small else 1):
        x, y = xs[idx], ys[idx]
        ed.ellipse((x - half_w - ew, y - half_w - ew, x + half_w + ew, y + half_w + ew), fill=(28, 22, 20, 115))

    rib = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rib)
    for idx in range(0, n_pts, 2 if small else 1):
        x, y = xs[idx], ys[idx]
        col = _lerp_palette(u[idx] * 1.25)
        rd.ellipse((x - half_w, y - half_w, x + half_w, y + half_w), fill=col + (255,))

    art = Image.alpha_composite(art, edge)
    art = Image.alpha_composite(art, rib)

    # Center cut-paper subwoofer cone (plain domed dust cap, no exterior background halo).
    r_frame = S * (0.145 if small else 0.130)
    cone = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cone)
    lw = max(1, int(round(S * 0.002)))

    # Outer speaker basket rim (#3b2f2b)
    cd.ellipse((cx - r_frame, cy - r_frame, cx + r_frame, cy + r_frame), fill=(0x3B, 0x2F, 0x2B, 255), outline=(0x24, 0x1C, 0x19, 255), width=lw)
    if not small:
        r_screw = r_frame * 0.90
        sr = max(1.5, S * 0.0042)
        for deg in (45, 135, 225, 315):
            a = np.deg2rad(deg)
            sx, sy = cx + r_screw * np.cos(a), cy + r_screw * np.sin(a)
            cd.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(0x24, 0x1C, 0x19, 255))

    # Rubbery surround roll ring
    r_sur_out = r_frame * 0.84
    r_sur_in = r_frame * 0.69
    cd.ellipse((cx - r_sur_out, cy - r_sur_out, cx + r_sur_out, cy + r_sur_out), fill=(0x56, 0x4B, 0x47, 255), outline=(0x24, 0x1C, 0x19, 255), width=lw)
    if not small:
        r_hi = (r_sur_out + r_sur_in) * 0.5
        cd.arc((cx - r_hi, cy - r_hi, cx + r_hi, cy + r_hi), start=200, end=330, fill=(0x76, 0x69, 0x63, 180), width=max(1, int(round(S * 0.0045))))

    # Conical diaphragm + concentric acoustic ridges
    cd.ellipse((cx - r_sur_in, cy - r_sur_in, cx + r_sur_in, cy + r_sur_in), fill=(0x43, 0x37, 0x33, 255), outline=(0x2A, 0x21, 0x1E, 255), width=lw)
    if not small:
        for frac in (0.615, 0.54, 0.465, 0.395):
            rr = r_frame * frac
            cd.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(0x31, 0x27, 0x24, 210), width=max(1, int(round(S * 0.0014))))

    # Plain domed dust cap + crescent highlight
    r_cap = r_frame * (0.38 if small else 0.325)
    if not small:
        cd.ellipse((cx - r_cap + S * 0.002, cy - r_cap + S * 0.003, cx + r_cap + S * 0.002, cy + r_cap + S * 0.003), fill=(0x1F, 0x18, 0x15, 130))
    cd.ellipse((cx - r_cap, cy - r_cap, cx + r_cap, cy + r_cap), fill=(0x35, 0x2A, 0x26, 255), outline=(0x22, 0x1A, 0x17, 255), width=lw)
    r_cres = r_cap * 0.68
    cd.arc((cx - r_cres, cy - r_cres, cx + r_cres, cy + r_cres), start=202, end=262, fill=(0xF2, 0xEE, 0xE6, 235), width=max(2, int(round(S * 0.0068))))

    art = Image.alpha_composite(art, cone)
    canvas = Image.alpha_composite(canvas, art)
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
