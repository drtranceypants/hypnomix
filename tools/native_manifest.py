#!/usr/bin/env python3
"""Write manifest.json into a build/native-plugins folder: which plug-ins are in it and their versions.

    python3 tools/native_manifest.py build/native-plugins

Reads native/plugins.json (the catalogue) and each plug-in's CMake `project(... VERSION x.y.z)`, and lists the bundle files
that were really built (CLAP/, VST3/, Components/). Standard library only. The app reads this file to offer the install.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENDINGS = {"CLAP": ".clap", "VST3": ".vst3", "Components": ".component"}


def cmake_version(plugin_dir):
    text = (ROOT / "native" / plugin_dir / "CMakeLists.txt").read_text(encoding="utf-8")
    m = re.search(r"project\([^)]*?\bVERSION\s+([0-9]+(?:\.[0-9]+){1,3})", text, re.I | re.S)
    if not m:
        raise SystemExit(f"no project VERSION in native/{plugin_dir}/CMakeLists.txt")
    return m.group(1)


def build(out, allow_missing=False):
    """`allow_missing`: a plug-in that wasn't built is left out and named in "not_built" (Windows can't build every one)."""
    cat = json.loads((ROOT / "native" / "plugins.json").read_text(encoding="utf-8"))
    plugins, not_built = [], []
    for p in cat["plugins"]:
        files = {}
        for folder, ending in ENDINGS.items():
            f = out / folder / (p["bundle"] + ending)
            if f.exists():
                files[folder] = f.name
        if not files:
            if allow_missing:
                not_built.append(p["name"])
                continue
            raise SystemExit(f"{p['name']} was not built into {out}")
        plugins.append({k: p[k] for k in ("id", "name", "description") }
                       | ({"needs_optional": p["needs_optional"]} if p.get("needs_optional") else {})
                       | ({"platform": p["platform"]} if p.get("platform") else {})
                       | {"version": cmake_version(p["dir"]), "files": files})
    if not plugins:
        raise SystemExit(f"no plug-in was built into {out}")
    return {"schema": 1, "plugins": plugins, "optional": cat.get("optional", [])} | ({"not_built": not_built} if not_built else {})


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--allow-missing"]
    out = Path(args[0] if args else ROOT / "build" / "native-plugins")
    m = build(out, allow_missing="--allow-missing" in sys.argv[1:])
    (out / "manifest.json").write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
    print(f"manifest: {len(m['plugins'])} plug-ins -> {out / 'manifest.json'}"
          + (f" (not built: {', '.join(m['not_built'])})" if m.get("not_built") else ""))
