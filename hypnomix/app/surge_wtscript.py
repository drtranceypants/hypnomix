"""Wavetable scripts (``.wtscript``) for the free synth Surge XT, 1.4.0 or newer, from a short description.

A ``.wtscript`` is a small XML file around a base64-coded Lua script. Surge XT runs the script's ``init(wt)`` and
``generate(wt)`` itself and turns the answer into a wavetable. Read off Surge XT's source at the tag v1.4.0
(``src/common/dsp/WavetableScriptEvaluator.cpp``, ``src/common/LuaSupport.cpp``, ``src/common/SurgeStorage.cpp``):

    <?xml version="1.0" encoding="UTF-8" standalone="yes" ?>
    <wtscript><script lua="<base64>" frames="<1..256>" samples="<1..8>" /></wtscript>

``samples`` is a step, not a number of samples: 1 is 32 samples a frame, each step doubles it, 5 is 512 (what most of
Surge XT's own scripts use), 7 is 2048 (its "HQ" ones) and 8 is 4096. Outside 1..8 and 1..256 Surge XT takes the
nearest allowed value.

Surge XT shuts ``init`` and ``generate`` off from the computer, but it runs whatever stands outside them with all of
Lua's libraries, so a script from a stranger can start programs. That is why nothing here takes Lua from a web page,
from the Assistant or from the person: only the templates below are written, with numbers worked out here and a name
made of letters, digits, spaces and dashes. HypnoMix never runs Lua itself.

Files go to ``Wavetables/HypnoDAW`` in the folder Surge XT reads its user wavetables from (`user_data_dir`), only
when Surge XT is installed and new enough, and never over a file that is already there.
"""
from __future__ import annotations

import base64
import os
import plistlib
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

MIN_VERSION = "1.4.0"
STORE_ID = "surge-xt"                        # its id in hypnomix/store/catalogue.json
PRODUCT, VENDOR = "Surge XT", "Surge Synth Team"
SUBFOLDER = "HypnoDAW"

RES_BASE_TO_SAMPLES: dict[int, int] = {i: 32 << (i - 1) for i in range(1, 9)}
DEFAULT_RES_BASE, HQ_RES_BASE = 5, 7         # 512 and 2048 samples a frame
DEFAULT_FRAMES, MAX_FRAMES = 64, 256
MAX_PROMPT, MAX_NAME = 2000, 64


class SurgeNotReady(ValueError):
    """Surge XT is missing or too old for these files: `status` says which, the text says it in plain words."""

    def __init__(self, status: dict[str, Any]):
        super().__init__(status["note"])
        self.status = status


# ------------------------------------------------------------------ the eight shapes
# Each is the inside of generate(): it fills `res`, one full wave, from the place in the wave `x` (0 up to, not
# including, 1) and the place in the table `t` (0 at the first frame, 1 at the last). Every part repeats a whole number
# of times in a wave, so its end meets its start; the hard-sync sweep alone jumps, as a synced oscillator does. The
# frame is centred afterwards (no constant offset) and brought to full level. At most 48 overtones, which 512 samples
# a frame hold easily.
_LUA = """-- {title}, made by HypnoDAW for Surge XT 1.4.0 or newer
function init(wt)
    wt.name = "{name}"
    wt.phase = {{}}
    for i = 1, wt.sample_count do
        wt.phase[i] = (i - 1) / wt.sample_count
    end
    return wt
end

function generate(wt)
    local t = (wt.frame - 1) / math.max(1, wt.frame_count - 1)
    local tau = 2 * math.pi
    local res = {{}}
{body}
    -- centre the wave, then bring it to full level
    local mean = 0
    for i = 1, #res do
        mean = mean + res[i] / #res
    end
    for i = 1, #res do
        res[i] = res[i] - mean
    end
    return surge.mod.normalize_peaks(res)
end
"""

_GROWL = """    local depth = 0.6 + {depth} * math.sin(t * math.pi)
    local formant = 2 + 9 * t * t
    local low = math.floor(formant)
    local mix = formant - low
    for i, x in ipairs(wt.phase) do
        -- the talking peak glides between two whole overtones
        local talk = (1 - mix) * math.sin(tau * low * x) + mix * math.sin(tau * (low + 1) * x)
        local folded = math.sin(math.sin(tau * x + depth * talk) * (1.2 + {fold} * t))
        local raw = 0.55 * math.sin(tau * x) + 0.75 * folded
        res[i] = raw / (1 + 0.45 * math.abs(raw))
    end"""

_SAW_STACK = """    local open = 3 + t * {harmonics}
    for i, x in ipairs(wt.phase) do
        local val = 0
        for n = 1, math.ceil(open) do
            -- the newest overtone fades in, so no frame jumps
            local level = math.min(1, open - n + 1) / n
            val = val + level * math.sin(tau * n * x + {spread} * t * n * n)
        end
        res[i] = val
    end"""

_BELL = """    local depth = 0.15 + {depth} * t
    for i, x in ipairs(wt.phase) do
        local strike = {near} * math.sin(tau * 3 * x) + {far} * math.sin(tau * 7 * x)
        res[i] = math.sin(tau * x + depth * strike) + 0.3 * t * math.sin(tau * 5 * x + 0.5 * strike)
    end"""

_REESE = """    local shift = t * 0.5
    for i, x in ipairs(wt.phase) do
        local val = 0.65 * math.sin(tau * x)
        for n = 2, {harmonics} do
            val = val + (0.5 / n) * (math.sin(tau * n * x) + math.sin(tau * n * (x + shift)))
        end
        val = val * (1 + {drive} * t)
        res[i] = val / (1 + 0.5 * math.abs(val))
    end"""

_SYNC = """    local cycles = 1 + ({cycles} - 1) * t ^ {curve}
    for i, x in ipairs(wt.phase) do
        local place = (x * cycles) % 1
        local val = 0
        for n = 1, 24 do
            val = val + math.sin(tau * n * place) / n
        end
        res[i] = val
    end"""

_PAD = """    for i, x in ipairs(wt.phase) do
        local val = 0
        for n = 1, {harmonics} do
            local level = math.exp(-0.22 * (n - 1) * (1.35 - 0.85 * t)) / n
            if n % 2 == 0 then
                level = level * (0.55 + 0.45 * t)
            end
            val = val + level * math.sin(tau * n * x + 0.08 * n * t)
        end
        res[i] = val / (1 + {warmth} * math.abs(val))
    end"""

_VOWEL = """    local first = 2 + 4.5 * math.sin(t * math.pi)
    local second = 6 + 11 * t
    for i, x in ipairs(wt.phase) do
        local val = 0.35 * math.sin(tau * x)
        for n = 2, {harmonics} do
            local a = (n - first) / {width}
            local b = (n - second) / ({width} * 1.4)
            val = val + (math.exp(-0.5 * a * a) + 0.75 * math.exp(-0.5 * b * b)) * math.sin(tau * n * x)
        end
        res[i] = val
    end"""

_CLOUD = """    for i, x in ipairs(wt.phase) do
        local val = 0.6 * math.sin(tau * x)
        for n = 2, {harmonics} do
            local swell = 0.5 + 0.5 * math.sin(tau * (t * (0.5 + 0.17 * n) + 0.11 * n))
            val = val + swell / n ^ 1.15 * math.sin(tau * n * x + {drift} * math.sin(t * math.pi * n * 0.25))
        end
        res[i] = val
    end"""

# id: name, what it does, the words that pick it, the shape, and its numbers from brightness and grit (0..1)
WTSCRIPT_STYLES: dict[str, dict[str, Any]] = {s["id"]: s for s in (
    dict(id="dubstep_growl", name="Dubstep Growl",
         description="A talking peak over a firm low end that folds harder along the table, for heavy basses.",
         words=("dubstep", "growl", "wobble", "riddim", "brostep", "filthy", "tearout", "talking bass"), body=_GROWL,
         numbers=lambda b, g: dict(depth=0.8 + 2.4 * g, fold=0.8 + 1.6 * b)),
    dict(id="trance_supersaw", name="Trance Saw Stack",
         description="Opens from a soft pluck to a full, bright saw whose overtones drift apart.",
         words=("trance", "supersaw", "saw", "lead", "euphoric", "pluck", "edm", "progressive"), body=_SAW_STACK,
         numbers=lambda b, g: dict(harmonics=17 + round(28 * b), spread=0.02 + 0.05 * g)),
    dict(id="glassy_bell", name="Glassy Bell",
         description="From a pure tone to bright, metallic bell overtones.",
         words=("glass", "glassy", "bell", "crystal", "metallic", "fm", "chime", "keys"), body=_BELL,
         numbers=lambda b, g: dict(depth=0.8 + 1.6 * b, near=0.9 - 0.4 * g, far=0.1 + 0.4 * g)),
    dict(id="reese_morph", name="Reese Bass",
         description="Two copies of one wave slide apart and thin each other out over a warm low end.",
         words=("reese", "dnb", "drum and bass", "neuro", "sub", "bass"), body=_REESE,
         numbers=lambda b, g: dict(harmonics=10 + round(18 * b), drive=0.8 + 1.4 * g)),
    dict(id="acid_sync", name="Acid Sync Sweep",
         description="A hard-sync sweep: the wave restarts faster and faster along the table.",
         words=("acid", "sync", "hard sync", "squelch", "squelchy", "electro", "techno"), body=_SYNC,
         numbers=lambda b, g: dict(cycles=2.5 + 3.5 * b, curve=0.55 + 0.35 * g)),
    dict(id="analog_warm_pad", name="Warm Pad",
         description="A soft, round wave that slowly opens up, for lush chords.",
         words=("analog", "analogue", "warm", "pad", "vintage", "chord", "chords", "lush", "lofi", "lo-fi"), body=_PAD,
         numbers=lambda b, g: dict(harmonics=8 + round(14 * b), warmth=0.1 + 0.15 * g)),
    dict(id="vocal_formant", name="Vowel Morph",
         description="Two peaks move like a mouth going from \"oo\" through \"ah\" to \"ee\".",
         words=("vocal", "formant", "vowel", "choir", "voice", "talking"), body=_VOWEL,
         numbers=lambda b, g: dict(harmonics=20 + round(16 * b), width=1.8 - 0.7 * g)),
    dict(id="ambient_drone", name="Ambient Cloud",
         description="Overtones swell and fade one after another, for drones and slow textures.",
         words=("ambient", "drone", "cinematic", "evolving", "texture", "atmosphere", "shimmer"), body=_CLOUD,
         numbers=lambda b, g: dict(harmonics=10 + round(14 * b), drift=0.4 + 0.8 * g)),
)}
DEFAULT_STYLE = "trance_supersaw"

_BRIGHT = ("bright", "glassy", "sharp", "crisp", "metallic", "harsh")
_DARK = ("dark", "warm", "sub", "deep", "soft", "mellow", "lofi", "lo-fi")
_GRITTY = ("heavy", "dirty", "gritty", "aggressive", "filthy", "distorted", "raw")
_CLEAN = ("clean", "pure", "smooth", "gentle", "soft")


def _has(text: str, word: str) -> bool:
    """`word` stands in `text` as a word of its own ("sub" is not in "subtle")."""
    return re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text) is not None


def list_wtscript_styles() -> list[dict[str, str]]:
    return [{"id": s["id"], "name": s["name"], "description": s["description"]} for s in WTSCRIPT_STYLES.values()]


def select_wtscript_style(prompt: str, style: str | None = None, otherwise: str = "") -> dict[str, Any]:
    """The style that is asked for by id, else the one most words of the description point to.

    `otherwise` is a second text, asked only when the description points to no style."""
    if style:
        if style not in WTSCRIPT_STYLES:
            raise ValueError(f"There is no wavetable style {str(style)[:40]!r}. The styles are: {', '.join(WTSCRIPT_STYLES)}.")
        return WTSCRIPT_STYLES[style]
    for text in (prompt, otherwise):
        low = str(text or "").lower()
        score = {sid: sum(1 + (" " in w) for w in s["words"] if _has(low, w)) for sid, s in WTSCRIPT_STYLES.items()}
        best = max(score, key=lambda sid: score[sid])
        if score[best]:
            return WTSCRIPT_STYLES[best]
    return WTSCRIPT_STYLES[DEFAULT_STYLE]


def clean_name(name: Any) -> str:
    """Letters of any script, digits, spaces, dashes and underscores: safe inside the Lua text and as a file name."""
    s = unicodedata.normalize("NFC", str(name or "")[:400])
    s = re.sub(r"\s+", " ", re.sub(r"[^\w\s-]+", " ", s)).strip(" -_")[:MAX_NAME]
    while len(s.encode("utf-8")) > 160:               # a file name holds 255 bytes, not letters
        s = s[:-1]
    s = s.strip(" -_")
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", s):      # names Windows keeps for itself
        s += " Wavetable"
    return s


def encode_wtscript_xml(lua: str, *, frames: int = DEFAULT_FRAMES, res_base: int = DEFAULT_RES_BASE) -> str:
    b64 = base64.b64encode(lua.encode("utf-8")).decode("ascii")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
            f'<wtscript><script lua="{b64}" frames="{frames}" samples="{res_base}" /></wtscript>')


def _whole(value: Any, default: int, low: int, high: int) -> int:
    try:
        n = int(default if value in (None, "") else value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"The number of frames must be a whole number from {low} to {high}.") from None
    return max(low, min(high, n))


def generate_surge_wtscript(prompt: Any, *, name: Any = None, style: str | None = None, frames: Any = None,
                            hq: bool = False) -> dict[str, Any]:
    """The script for a description, as text. Nothing is written (see `save_surge_wtscript`)."""
    text = str(prompt or "")[:MAX_PROMPT].strip()
    low = text.lower()
    spec = select_wtscript_style(text, str(style) if style else None)
    brightness = 0.92 if any(_has(low, w) for w in _BRIGHT) else 0.35 if any(_has(low, w) for w in _DARK) else 0.65
    grit = 0.9 if any(_has(low, w) for w in _GRITTY) else 0.25 if any(_has(low, w) for w in _CLEAN) else 0.55
    title = clean_name(name) or spec["name"]
    res_base = HQ_RES_BASE if hq else DEFAULT_RES_BASE
    nframes = _whole(frames, DEFAULT_FRAMES, 1, MAX_FRAMES)
    numbers = {k: f"{v:.3f}".rstrip("0").rstrip(".") for k, v in spec["numbers"](brightness, grit).items()}
    lua = _LUA.format(title=spec["name"], name=title, body=spec["body"].format(**numbers))
    return {
        "ok": True, "name": title, "style": spec["id"], "style_name": spec["name"], "description": spec["description"],
        "frames": nframes, "res_base": res_base, "sample_count": RES_BASE_TO_SAMPLES[res_base],
        "filename": title + ".wtscript", "lua": lua, "min_version": MIN_VERSION,
        "wtscript_xml": encode_wtscript_xml(lua, frames=nframes, res_base=res_base),
    }


# ------------------------------------------------------------------ is Surge XT here, and new enough?
def _is_dir(p: Path) -> bool:
    try:
        return p.is_dir()
    except OSError:
        return False


def _bundles(platform: str, home: Path) -> list[Path]:
    """The installed copies of Surge XT (the synth, not its effects), in every plug-in format."""
    from hypnomix.session.plugins import system_folders
    ext = {"vst3": ".vst3", "au": ".component", "clap": ".clap", "lv2": ".lv2"}
    out = []
    for fmt, folders in system_folders(platform, home).items():
        for d in folders:
            for p in (d / (PRODUCT + ext[fmt]), d / VENDOR / (PRODUCT + ext[fmt])):
                try:
                    if p.exists():
                        out.append(p)
                except OSError:
                    pass
    return out


def _windows_file_version(path: Path) -> str:
    """The version Windows shows in a file's properties, or ""."""
    try:
        import ctypes
        api = ctypes.WinDLL("version")
        size = api.GetFileVersionInfoSizeW(str(path), None)
        buf = ctypes.create_string_buffer(size)
        block, n = ctypes.c_void_p(), ctypes.c_uint()
        if not size or not api.GetFileVersionInfoW(str(path), 0, size, buf) \
                or not api.VerQueryValueW(buf, "\\", ctypes.byref(block), ctypes.byref(n)):
            return ""
        head = ctypes.cast(block, ctypes.POINTER(ctypes.c_uint32 * 4)).contents          # VS_FIXEDFILEINFO
        return f"{head[2] >> 16}.{head[2] & 0xffff}.{head[3] >> 16}"
    except Exception:
        return ""


def _bundle_version(bundle: Path, platform: str, home: Path) -> str:
    if platform == "darwin":
        try:
            return str(plistlib.loads((bundle / "Contents/Info.plist").read_bytes()).get("CFBundleShortVersionString") or "")
        except Exception:
            return ""
    if platform.startswith("win"):
        files = [bundle] if bundle.is_file() else sorted((bundle / "Contents").glob("*-win/*.vst3"))
        return next((v for v in map(_windows_file_version, files) if v), "")
    # Linux files carry no version, but Surge XT brings scripts of its own since 1.4.0
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    seen = [d for base in (data, Path("/usr/local/share"), Path("/usr/share")) for d in (base / PRODUCT, base / "surge-xt")
            if _is_dir(d / "wavetables")]
    if not seen:
        return ""
    return MIN_VERSION if any(next(d.glob("wavetables/**/*.wtscript"), None) for d in seen) else "0"


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:3])


def surge_status(platform: str | None = None, home: Path | None = None) -> dict[str, Any]:
    """Whether Surge XT on this computer opens these files, in words a person can use.

    `state`: "ready", "missing", "old", or "unknown" when it is installed but its version cannot be read."""
    platform, home = platform or sys.platform, Path(home) if home else Path.home()
    bundles = _bundles(platform, home)
    versions = [v for v in (_bundle_version(b, platform, home) for b in bundles) if v]
    newest = max(versions, key=_numbers, default="")
    shown = "" if newest == "0" else newest
    if not bundles:
        state = "missing"
        note = f"Wavetable scripts need the free synth Surge XT {MIN_VERSION} or newer, and it is not installed here."
    elif not newest:
        state = "unknown"
        note = f"Surge XT is installed, but its version could not be read. The script opens in {MIN_VERSION} or newer."
    elif _numbers(newest) < _numbers(MIN_VERSION):
        state = "old"
        note = (f"Surge XT {shown} is installed; " if shown else "The installed Surge XT is too old: ") \
            + f"wavetable scripts need {MIN_VERSION} or newer."
    else:
        state, note = "ready", ""
    return {"state": state, "usable": state in ("ready", "unknown"), "version": shown, "note": note,
            "store_id": STORE_ID, "min_version": MIN_VERSION}


# ------------------------------------------------------------------ where Surge XT looks for the person's wavetables
def _xdg_documents(home: Path) -> Path | None:
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    try:
        text = (config / "user-dirs.dirs").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    m = re.search(r'^\s*XDG_DOCUMENTS_DIR\s*=\s*"([^"\n]+)"', text, re.M)
    if m:
        d = Path(m[1].replace("$HOME", str(home)))
        if os.path.normpath(d) != os.path.normpath(home):       # set to the home folder means "none"
            return d
    return home / "Documents" if _is_dir(home / "Documents") else None


def _best_documents(platform: str, home: Path, vendor: str) -> Path:
    """Surge XT's own search for its documents folder, with or without the maker's name in the path."""
    sub = Path(vendor, PRODUCT) if vendor else Path(PRODUCT)
    if platform == "darwin":
        for d in (home / "Music" / sub, home / "Documents" / sub):
            if _is_dir(d):
                return d
        return home / "Music" / sub
    if platform.startswith("win"):
        from hypnomix.install import _windows_documents
        return (_windows_documents() or home / "Documents") / sub
    dot = home / ("." + sub.parts[0]) / Path(*sub.parts[1:])
    root = _xdg_documents(home)
    if root is None:
        return dot
    return next((d for d in (root / sub, root / PRODUCT, dot) if _is_dir(d)), root / sub)


def user_data_dir(platform: str | None = None, home: Path | None = None) -> Path:
    """The folder Surge XT keeps the person's own files in, found the way Surge XT 1.4.0 finds it."""
    platform, home = platform or sys.platform, Path(home) if home else Path.home()
    if platform == "darwin":
        local = home / "Library/Application Support"
    elif platform.startswith("win"):
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
    else:
        local = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    try:                                                         # a folder the person chose in Surge XT's own menu
        root = ET.parse(str(local / VENDOR / PRODUCT / "surgeUserDirectoryLocation.xml")).getroot()
        chosen = Path((root.findtext("path") or "").strip()) if root.tag == "surge-user-directory" else Path()
        if chosen.is_absolute() and _is_dir(chosen):
            return chosen
    except (OSError, ET.ParseError, ValueError):
        pass
    if platform != "darwin":                                     # a portable copy keeps them beside the plug-in
        for b in _bundles(platform, home):
            for up in b.parents:
                if _is_dir(up / "SurgeXTUserData"):
                    return up / "SurgeXTUserData"
    plain = _best_documents(platform, home, "")
    return plain if _is_dir(plain) else _best_documents(platform, home, VENDOR)


def _shown(path: Path) -> str:
    try:
        return str(Path("~") / path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def save_surge_wtscript(prompt: Any, **options: Any) -> dict[str, Any]:
    """Make a script and write it where Surge XT lists it. Raises SurgeNotReady when Surge XT could not open it."""
    status = surge_status()
    if not status["usable"]:
        raise SurgeNotReady(status)
    made = generate_surge_wtscript(prompt, **options)
    tables = user_data_dir() / "Wavetables"
    folder = tables / SUBFOLDER
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if folder.resolve().parent != tables.resolve():
            raise ValueError(f"The folder {_shown(folder)} leads somewhere else, so nothing was written.")
        stem = made["name"]
        for n in range(1, 1000):
            path = folder / (f"{stem}.wtscript" if n == 1 else f"{stem} {n}.wtscript")
            try:
                fh = open(path, "xb")                            # never over a file that is there
            except FileExistsError:
                continue
            try:
                with fh:
                    fh.write(made["wtscript_xml"].encode("utf-8"))
            except OSError:
                path.unlink()                                    # only the half-written file made just above
                raise
            break
        else:
            raise ValueError(f"There are too many wavetables named {stem}. Pick another name.")
    except OSError as e:
        raise ValueError(f"The wavetable could not be written to {_shown(folder)}: {e.strerror or e}.") from e
    made.update(saved_path=str(path), filename=path.name, surge=status, summary=(
        f"Saved {path.name} to {_shown(folder)}. In Surge XT, set an oscillator to Wavetable and pick it under "
        f"{SUBFOLDER} in the wavetable menu. If Surge XT is already open, choose Refresh Wavetable List there first."))
    return made
