"""Install HypnoMix Ardour Lua DSP scripts into Ardour's user scripts folder."""
import os
import platform
import shutil
from pathlib import Path

LUA_DSP_DIR = Path(__file__).with_name("lua")
LUA_FILES = ("hypnomix_entrancer.lua",)


def ardour_scripts_dir():
    """Ardour's user Lua scripts folder (overridable via HYPNOMIX_ARDOUR_SCRIPTS)."""
    env = os.environ.get("HYPNOMIX_ARDOUR_SCRIPTS")
    if env:
        return Path(env)
    s = platform.system()
    if s == "Darwin":
        base = Path.home() / "Library" / "Preferences"
        for ver in ("Ardour9", "Ardour8", "Ardour7"):
            cand = base / ver
            if cand.exists():
                return cand / "scripts"
        return base / "Ardour8" / "scripts"
    if s == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        for ver in ("Ardour9", "Ardour8", "Ardour7"):
            cand = base / ver
            if cand.exists():
                return cand / "scripts"
        return base / "Ardour8" / "scripts"
    base = Path.home() / ".config"
    for ver in ("ardour9", "ardour8", "ardour7"):
        cand = base / ver
        if cand.exists():
            return cand / "scripts"
    return base / "ardour8" / "scripts"


def install_lua_dsp(dest=None):
    """Copy bundled Ardour Lua DSP plug-ins into Ardour's scripts folder. Returns the target directory."""
    d = Path(dest) if dest else ardour_scripts_dir()
    d.mkdir(parents=True, exist_ok=True)
    for f in LUA_FILES:
        shutil.copyfile(LUA_DSP_DIR / f, d / f)
    return d
