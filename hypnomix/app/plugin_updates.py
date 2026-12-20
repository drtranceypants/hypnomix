"""The parts HypnoMix puts outside its own app, kept up to date with it: the Max for Live devices, the REAPER effects,
the AbletonOSC remote script and the added HypnoMix Studio engine.

Only what is already installed is looked at, and nothing new is ever added. A part is "outdated" when its files differ
from what this version of the app would write (devices are made into a temporary folder and compared), so no version
stamp is needed on files that are already on disk. Updating copies the old files to ~/.hypnomix/backups first, and
happens only on a click (or after "Update app and plug-ins", on the first start of the new version). A part that a
newer HypnoMix than this one updated is left alone, so an older copy of the app never puts old files back.
"""
import contextlib, importlib, io, json, os, shutil, tempfile, threading, time
from pathlib import Path

from hypnomix.core import paths

LOCK = threading.Lock()
CACHE_S = 60
_cache = {"at": 0.0, "items": None}

AUDIO = ("Presets", "Audio Effects", "Max Audio Effect")
MIDI = ("Presets", "MIDI Effects", "Max MIDI Effect")
# id, name, module that makes it, folder in the User Library, the files whose presence means it is installed
DEVICES = (
    ("live-review", "Hypnomix review device", "hypnomix.app.device", (*AUDIO, "Hypnomix"), ("Hypnomix.amxd",)),
    ("live-probe", "HypnomixProbe and HypnomixMain", "hypnomix.app.probe", (*AUDIO, "Hypnomix"),
     ("HypnomixProbe.amxd", "HypnomixMain.amxd")),
    ("live-align", "Hypnomix Align", "hypnomix.app.aligndevice", (*AUDIO, "Hypnomix Align"), ("Hypnomix Align.amxd",)),
    ("live-turnaround", "HypnoMix Turnaround", "hypnomix.app.turnarounddevice", (*AUDIO, "HypnoMix Turnaround"),
     ("HypnoMix Turnaround.amxd",)),
    ("live-entrancer", "HypnoMix Entrancer", "hypnomix.app.entrancerdevice", (*AUDIO, "HypnoMix Entrancer"),
     ("HypnoMix Entrancer.amxd",)),
    ("live-chat", "HypnoMix AI Chat", "hypnomix.app.m4l_chat_device", (*AUDIO, "HypnoMix AI Chat"), ("HypnoMix AI Chat.amxd",)),
    ("live-arranger", "HypnoMix AI Arranger", "hypnomix.app.m4l_arranger_device", (*AUDIO, "HypnoMix AI Arranger"), ("HypnoMix AI Arranger.amxd",)),
    ("live-remixer", "HypnoRemix", "hypnomix.app.m4l_remixer_device", (*AUDIO, "HypnoRemix"), ("HypnoRemix.amxd",)),
    ("live-ab", "HypnoMix Snapshot A-B", "hypnomix.app.m4l_ab_device", (*AUDIO, "HypnoMix Snapshot A-B"), ("HypnoMix Snapshot A-B.amxd",)),
    ("live-drummer", "HypnoMix Groove Drummer", "hypnomix.app.groovedrummerdevice", (*MIDI, "HypnoMix Groove Drummer"),
     ("HypnoMix Groove Drummer.amxd",)),
)


def _stamps_file():
    return paths.HOME / "plugins.json"


def _stamps():
    try:
        d = json.loads(_stamps_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _item(id_, name, restart, outdated, error=""):
    from hypnomix.app import update as UP
    if error:
        status = "unknown"
    elif not outdated:
        status = "current"
    else:
        stamp = _stamps().get(id_, "")
        status = "newer" if stamp and UP.vkey(stamp) > UP.vkey(UP.current()) else "outdated"
    return dict(id=id_, name=name, restart=restart, status=status, error=error)


# ---------------------------------------------------------------- Max for Live devices
def _library():
    from hypnomix.install import user_library
    return user_library()


def _same_file(new, old):
    if not old.is_file():
        return False
    if new.suffix == ".amxd":
        from hypnomix.app.device import read_amxd
        try:
            return read_amxd(new)[1] == read_amxd(old)[1]
        except Exception:                                   # a damaged device file: write it again
            return False
    return new.read_bytes() == old.read_bytes()


def _make(module, out):
    importlib.import_module(module).build(out)
    return sorted(p for p in Path(out).iterdir() if p.is_file())


def _device_items():
    lib, out = _library(), []
    for id_, name, module, rel, markers in DEVICES:
        folder = lib.joinpath(*rel)
        if not any((folder / m).is_file() for m in markers):
            continue
        try:
            with tempfile.TemporaryDirectory(prefix="hypnomix-plugins-") as tmp:
                outdated = not all(_same_file(f, folder / f.name) for f in _make(module, tmp))
            out.append(_item(id_, name, "Live", outdated))
        except Exception as e:
            out.append(_item(id_, name, "Live", False, f"couldn't be checked: {e}"))
    return out


_BACKED = set()                           # (run folder, source folder) already copied: each source once per run


def _backup(folder, run_dir):
    """Copy `folder` into this run's backup folder, once. "Once" is per source folder, not per name: on a disk that
    ignores case (the usual Mac and Windows disk) REAPER's effects folder and Live's device folder
    (one name, two spellings) land on the same backup name, and the second one is added to it instead of being skipped unsaved."""
    key = (str(run_dir), str(folder))
    if key in _BACKED or not folder.is_dir():
        return
    shutil.copytree(folder, run_dir / folder.name, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    _BACKED.add(key)


def _update_device(id_, run_dir):
    _, _, module, rel, _ = next(d for d in DEVICES if d[0] == id_)
    folder = _library().joinpath(*rel)
    with tempfile.TemporaryDirectory(prefix="hypnomix-plugins-") as tmp:             # made in full first: a failure leaves the installed files as they were
        files = _make(module, tmp)
        _backup(folder, run_dir)
        if id_ == "live-remixer":                           # the device was renamed: the old folder would show up as a second device
            from hypnomix.app import m4l_remixer_device as MRD
            MRD.retire_legacy_folder(folder.parent, run_dir)
        for f in files:
            part = folder / (f.name + ".new")
            try:
                shutil.copyfile(f, part)
                os.replace(part, folder / f.name)
            finally:
                try:                                            # a copy that failed half way leaves nothing in the Library
                    part.unlink()
                except OSError:
                    pass


# ---------------------------------------------------------------- REAPER effects
def _reaper_dir():
    from hypnomix.reaper import probes
    return probes.resource_dir() / "Effects" / "hypnomix"


def _reaper_items():
    from hypnomix.reaper import probes
    d = _reaper_dir()
    if not any((d / f).is_file() for f in probes.FILES):
        return []
    outdated = not all(_same_file(probes.JSFX / f, d / f) for f in probes.FILES)
    return [_item("reaper", "REAPER effects", "REAPER", outdated)]


def _update_reaper(run_dir):
    from hypnomix.reaper import probes
    _backup(_reaper_dir(), run_dir)
    probes.install()


# ---------------------------------------------------------------- Live remote script
def _osc_items():
    from hypnomix import install as I
    dest = I.remote_scripts_dir() / "AbletonOSC"
    if not dest.is_dir():
        return []
    return [_item("abletonosc", "AbletonOSC remote script", "Live", not I._same_tree(I.SCRIPT_SRC, dest))]


def _update_osc(run_dir):
    from hypnomix import install as I
    with contextlib.redirect_stdout(io.StringIO()):
        I.install([])                                       # keeps its own backup of the old copy


# ---------------------------------------------------------------- the added Studio engine
def _engine_items():
    from hypnomix.app import engine_addon as EA
    s = EA.state()
    if s.get("bundled") or not s.get("installed"):          # a built-in engine updates with the app
        return []
    outdated = bool(s.get("needs_update") and s.get("available"))
    return [_item("engine", "HypnoMix Studio engine", "", outdated)]


def _update_engine(run_dir):
    from hypnomix.app import engine_addon as EA
    EA.start_install()                                      # a download: it goes on in the background (Setup shows it)


# ---------------------------------------------------------------- HypnoMix's own plug-ins (HypnoBass, HypnoMaster, ...)
def _native_items():
    """Only the ones installed from this app earlier; a newer bundled version makes one outdated. Never adds new ones."""
    from hypnomix.app import native_plugins as NP
    return [dict(id="native:" + r["id"], name=r["name"], restart="your music program", status=r["status"], error="")
            for r in NP.state()["plugins"] if r["status"] in ("outdated", "newer", "current") and r["installed_version"] and r["supported"]]


def _update_native(id_, run_dir):
    from hypnomix.app import native_plugins as NP
    res = NP.install([id_.split(":", 1)[1]])                # keeps its own backup of the old copy in ~/.hypnomix/plugin-backups
    if res["failed"]:
        raise RuntimeError(res["failed"][0]["error"])
    if res.get("partial"):                                  # some formats updated, some not: not a success
        bad = res["partial"][0]["failed_formats"]
        raise RuntimeError("only partly updated; not updated: " + "; ".join(f"{k} ({v})" for k, v in bad.items()))


# ---------------------------------------------------------------- all of them
def items(fresh=False):
    """[{id, name, restart, status: current | outdated | newer | unknown, error}] for what is installed here."""
    if not fresh and _cache["items"] is not None and time.time() - _cache["at"] < CACHE_S:
        return [dict(i) for i in _cache["items"]]
    out = []
    for find in (_device_items, _reaper_items, _osc_items, _engine_items, _native_items):
        try:
            out += find()
        except Exception as e:                              # one part that can't be looked at never hides the others
            print(f"hypnomix: couldn't check {find.__name__[1:-6]} plug-ins: {e}")
    _cache.update(at=time.time(), items=out)
    return [dict(i) for i in out]


def _skip_key(found):
    from hypnomix.app import update as UP
    return UP.current() + ":" + ",".join(sorted(i["id"] for i in found if i["status"] == "outdated"))


def state(fresh=False):
    from hypnomix.app import update as UP
    with LOCK:
        found = items(fresh)
    outdated = [i["id"] for i in found if i["status"] == "outdated"]
    return dict(items=found, outdated=outdated,
                skipped=bool(outdated) and UP.load().get("plugins_skip") == _skip_key(found))


def skip():
    from hypnomix.app import update as UP
    with LOCK:
        found = items()
    UP.change(lambda s: s.__setitem__("plugins_skip", _skip_key(found)))
    return state()


def update_all():
    """Update every outdated part -> {updated: [names], failed: [{name, error}], restart: [apps], items, outdated}."""
    from hypnomix.app import update as UP
    updated, failed, restart = [], [], []
    with LOCK:
        todo = [i for i in items(fresh=True) if i["status"] == "outdated"]
        run_dir = paths.HOME / "backups" / f"plugins {time.strftime('%Y%m%d-%H%M%S')}"
        stamps = _stamps()
        if todo:
            paths.private_dir(run_dir)
        for it in todo:
            try:
                if it["id"] == "reaper":
                    _update_reaper(run_dir)
                elif it["id"] == "abletonosc":
                    _update_osc(run_dir)
                elif it["id"] == "engine":
                    _update_engine(run_dir)
                elif it["id"].startswith("native:"):
                    _update_native(it["id"], run_dir)
                else:
                    _update_device(it["id"], run_dir)
            except Exception as e:
                failed.append(dict(name=it["name"], error=str(e)))
                continue
            updated.append(it["name"])
            stamps[it["id"]] = UP.current()
            if it["restart"] and it["restart"] not in restart:
                restart.append(it["restart"])
        if updated:
            from hypnomix.core import atomic
            paths.private_dir(_stamps_file().parent)
            atomic.write_text(_stamps_file(), json.dumps(stamps, indent=1), backup=False)   # whole or not at all
            try:
                os.chmod(_stamps_file(), 0o600)
            except OSError:
                pass
        found = items(fresh=True)
    return dict(updated=updated, failed=failed, restart=restart, items=found,
                outdated=[i["id"] for i in found if i["status"] == "outdated"], skipped=False)


if __name__ == "__main__":
    import sys
    print(json.dumps(update_all() if sys.argv[1:] == ["update"] else state(fresh=True), indent=1))
