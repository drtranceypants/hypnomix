"""Install HypnoMix Studio Lua DSP scripts into HypnoMix Studio's scripts folder."""
import os
import shutil
from pathlib import Path

LUA_DSP_DIR = Path(__file__).with_name("lua")
LUA_FILES = ("hypnomix_entrancer.lua",)


def ardour_scripts_dir():
    """HypnoMix Studio's Lua scripts folder (overridable via HYPNOMIX_ARDOUR_SCRIPTS)."""
    env = os.environ.get("HYPNOMIX_ARDOUR_SCRIPTS")
    if env:
        return Path(env)
    hx = Path(os.environ.get("HYPNOMIX_HOME") or (Path.home() / ".hypnomix"))
    return hx / "studio" / "scripts"


def install_lua_dsp(dest=None):
    """Copy bundled HypnoMix Studio Lua DSP plug-ins into HypnoMix Studio's scripts folder. Returns the target directory."""
    d = Path(dest) if dest else ardour_scripts_dir()
    d.mkdir(parents=True, exist_ok=True)
    for f in LUA_FILES:
        shutil.copyfile(LUA_DSP_DIR / f, d / f)
    return d
