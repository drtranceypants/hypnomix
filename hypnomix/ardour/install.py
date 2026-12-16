"""Bundle HypnoMix Studio's Lua DSP plug-ins into the Studio engine kit's scripts folder."""
import os
import secrets
from pathlib import Path

LUA_DSP_DIR = Path(__file__).with_name("lua")
LUA_FILES = ("hypnomix_entrancer.lua", "hypnomix_turnaround.lua", "hypnomix_dubstep.lua", "hypnomix_genre.lua")


def ardour_scripts_dir():
    """HypnoMix Studio's Lua scripts folder (overridable via HYPNOMIX_ARDOUR_SCRIPTS)."""
    env = os.environ.get("HYPNOMIX_ARDOUR_SCRIPTS")
    if env:
        return Path(os.path.expanduser(env))
    hx = Path(os.environ.get("HYPNOMIX_HOME") or (Path.home() / ".hypnomix"))
    return hx / "studio" / "scripts"


def install_lua_dsp(dest=None):
    """Copy bundled HypnoMix Studio Lua DSP plug-ins into a scripts folder. Returns the target directory."""
    d = Path(dest) if dest else ardour_scripts_dir()
    d.mkdir(parents=True, exist_ok=True)
    for f in LUA_FILES:
        _put((LUA_DSP_DIR / f).read_bytes(), d / f)
    return d


def _put(data, dst):
    """Write `data` to `dst` in one step: the whole file is written beside it, then swapped in. The engine reads these
    scripts as it starts, so it must never find one cut short; and a write that fails leaves no temporary file."""
    tmp = dst.with_name(f".{dst.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, dst)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def studio_scripts_dir(kit_or_binary):
    """Resolve a HypnoMix Studio engine kit folder (or its bin/hypnomix-engine binary) to `<kit>/share/scripts`.
    Requires the engine binary and kit markers (`ADDON.json`, or `COPYING` + `SOURCE.txt`) so a dev build tree
    or generic `bin/` prefix is never written into. Returns None when the path is not a Studio engine kit."""
    if not kit_or_binary:
        return None
    try:
        p = Path(kit_or_binary)
        if p.is_dir():
            kit = p
        elif p.parent.name in ("bin", "lib") and p.name in ("hypnomix-engine", "hypnomix-engine.exe"):
            kit = p.parent.parent
        else:
            return None
        has_engine = (kit / "bin" / "hypnomix-engine").exists() or (kit / "bin" / "hypnomix-engine.exe").exists()
        has_kit_marker = (kit / "ADDON.json").is_file() or (
            (kit / "COPYING").is_file() and (kit / "SOURCE.txt").is_file()
        )
    except (OSError, ValueError, TypeError):     # a path the system will not look at is not an engine kit
        return None
    if has_engine and has_kit_marker:
        return kit / "share" / "scripts"
    return None


def sync_studio_scripts(kit_or_binary, *, ignore_errors=False):
    """Copy bundled Studio Lua DSP plug-ins into `<kit>/share/scripts/` when missing or changed.
    The app's copy deliberately wins over the copy CI bundled in the kit (the app and Lua ship together).
    Returns the target scripts directory, or None when `kit_or_binary` is not a Studio engine kit (or read-only with ignore_errors)."""
    d = studio_scripts_dir(kit_or_binary)
    if d is None:
        return None
    try:
        d.mkdir(parents=True, exist_ok=True)
        for name in LUA_FILES:
            src = LUA_DSP_DIR / name
            data = src.read_bytes()
            dst = d / name
            if dst.is_file():
                try:
                    if dst.read_bytes() == data:
                        continue
                except OSError:
                    pass
            _put(data, dst)
        return d
    except OSError:
        if ignore_errors:
            return None
        raise
