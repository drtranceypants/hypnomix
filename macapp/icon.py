"""Draw the HypnoMix app icon (continuous wavy rainbow spiral + plain subwoofer cone on cream craft paper) and write an .icns or Windows .ico. Usage: icon.py OUT.icns|OUT.ico"""
import subprocess, sys, tempfile
from pathlib import Path

import numpy as np
import soundfile  # noqa: F401  (proves the HypnoMix environment is the one running this)

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:
    sys.exit("Pillow is not installed: skipping the icon")

PALETTE = (
    (0x8E, 0x3F, 0x3F),  # wine
    (0xD0, 0x83, 0x7D),  # rose
    (0xC9, 0x9A, 0x3A),  # mustard
    (0x5F, 0x8F, 0x92),  # sea teal
    (0x6F, 0x93, 0xAB),  # dusty blue
    (0xB0, 0x7A, 0xA1),  # mauve
    (0x8E, 0x3F, 0x3F),  # loop back to wine
)


def _lerp_palette(t):
    x = (float(t) % 1.0) * (len(PALETTE) - 1)
    i = min(int(x), len(PALETTE) - 2)
    f = x - i
    c0, c1 = PALETTE[i], PALETTE[i + 1]
    return (
        int(round(c0[0] * (1.0 - f) + c1[0] * f)),
        int(round(c0[1] * (1.0 - f) + c1[1] * f)),
        int(round(c0[2] * (1.0 - f) + c1[2] * f)),
    )


def draw(n):
    # Supersample so curves, cone rings and shadows anti-alias cleanly at every size.
    s = 4 if n <= 256 else 2
    S = max(128, n * s)
    cx = cy = S * 0.5
    small = n <= 28

    # Rounded cream craft-paper tile (standard macOS squircle inset; transparent outside).
    m = int(round(S * 0.085))
    rad = int(round(S * 0.215))

    tile_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(tile_mask).rounded_rectangle([m, m, S - m, S - m], radius=rad, fill=255)

    rng = np.random.default_rng(42)
    base = np.full((S, S, 3), (0xF2, 0xEE, 0xE6), dtype=np.float32)
    if not small:
        gh = max(32, S // 2)
        g = rng.normal(0.0, 3.0, (gh, gh)).astype(np.float32)
        g_img = Image.fromarray(np.clip(g + 128.0, 0, 255).astype(np.uint8)).resize((S, S), Image.BILINEAR)
        g_arr = (np.asarray(g_img, dtype=np.float32) - 128.0)[:, :, None]
        paper_rgb = np.clip(base + g_arr + np.array([1.0, 0.4, -0.7], dtype=np.float32), 0, 255).astype(np.uint8)
    else:
        paper_rgb = base.astype(np.uint8)
        g_arr = None

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    if not small:
        tile_sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        off = max(2, int(round(S * 0.012)))
        ImageDraw.Draw(tile_sh).rounded_rectangle(
            [m, m + off, S - m, S - m + off], radius=rad, fill=(40, 30, 26, 72)
        )
        tile_sh = tile_sh.filter(ImageFilter.GaussianBlur(radius=max(2, S * 0.016)))
        canvas = Image.alpha_composite(canvas, tile_sh)

    tile_rgba = Image.fromarray(paper_rgb).convert("RGBA")
    tile_rgba.putalpha(tile_mask)
    canvas = Image.alpha_composite(canvas, tile_rgba)

    # Continuous wavy Archimedean spiral radiating around the center subwoofer cone.
    turns = 2.65 if small else 3.85
    r_in = S * (0.195 if small else 0.156)
    r_out = S * (0.372 if small else 0.378)
    half_w = max(2.0, S * (0.019 if small else 0.0112))
    amp = S * (0.0055 if small else 0.0074)

    n_pts = 900 if small else 2600
    u = np.linspace(0.0, 1.0, n_pts)
    theta = -np.pi * 0.5 + u * (turns * 2.0 * np.pi)
    env = np.sin(np.pi * np.clip(u * 8.0, 0.0, 1.0) * 0.5) * np.sin(
        np.pi * np.clip((1.0 - u) * 8.0, 0.0, 1.0) * 0.5
    )
    r = (r_in + u * (r_out - r_in)) + amp * env * np.sin(13.0 * theta + 0.6 * np.sin(3.0 * theta))
    xs = cx + r * np.cos(theta)
    ys = cy + r * np.sin(theta)

    art = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    if not small:
        sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        shd = ImageDraw.Draw(sh)
        dx, dy = S * 0.0038, S * 0.0055
        for idx in range(0, n_pts, 4):
            x, y = xs[idx], ys[idx]
            shd.ellipse((x - half_w + dx, y - half_w + dy, x + half_w + dx, y + half_w + dy), fill=(59, 47, 43, 64))
        sh = sh.filter(ImageFilter.GaussianBlur(radius=max(1.5, S * 0.005)))
        art = Image.alpha_composite(art, sh)

    edge = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ed = ImageDraw.Draw(edge)
    ew = max(1.0, S * 0.0011)
    for idx in range(0, n_pts, 2 if small else 1):
        x, y = xs[idx], ys[idx]
        ed.ellipse((x - half_w - ew, y - half_w - ew, x + half_w + ew, y + half_w + ew), fill=(59, 47, 43, 95))

    rib = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rib)
    for idx in range(0, n_pts, 2 if small else 1):
        x, y = xs[idx], ys[idx]
        col = _lerp_palette(u[idx] * 1.65)
        rd.ellipse((x - half_w, y - half_w, x + half_w, y + half_w), fill=col + (255,))

    art = Image.alpha_composite(art, edge)
    art = Image.alpha_composite(art, rib)

    # Center cut-paper subwoofer cone (plain domed dust cap).
    r_frame = S * (0.145 if small else 0.130)
    if not small:
        csh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        off_x, off_y = S * 0.0045, S * 0.0065
        ImageDraw.Draw(csh).ellipse(
            (cx - r_frame + off_x, cy - r_frame + off_y, cx + r_frame + off_x, cy + r_frame + off_y),
            fill=(40, 30, 26, 95),
        )
        csh = csh.filter(ImageFilter.GaussianBlur(radius=max(1.5, S * 0.0065)))
        art = Image.alpha_composite(art, csh)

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

    # Clip artwork cleanly to the tile and draw a subtle warm paper border.
    art_alpha = np.minimum(np.asarray(art)[:, :, 3], np.asarray(tile_mask))
    art_rgb = np.asarray(art)[:, :, :3].astype(np.float32)
    if g_arr is not None:
        art_rgb = np.clip(art_rgb + g_arr * 0.55, 0, 255)
    clipped = np.dstack([art_rgb.astype(np.uint8), art_alpha])
    canvas = Image.alpha_composite(canvas, Image.fromarray(clipped, "RGBA"))

    ImageDraw.Draw(canvas).rounded_rectangle(
        [m, m, S - m, S - m], radius=rad, outline=(59, 47, 43, 62), width=max(1, int(round(S * 0.0035)))
    )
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
