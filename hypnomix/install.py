"""`hypnomix install` and `hypnomix doctor`: get Live talking to HypnoMix, and check that it does."""
import filecmp, os, platform, re, shutil, socket, subprocess, sys, time
from pathlib import Path

PKG = Path(__file__).resolve().parent
SCRIPT_SRC = PKG / "remote_script" / "AbletonOSC"
PARAM_LINE = "-_PluginAutoPopulateThreshold=128"


def _windows_documents():
    """The Documents folder Windows says this person has (it may be moved, for example into a synced folder), or None."""
    try:
        import ctypes
        guid = (ctypes.c_ubyte * 16)(*bytes.fromhex("D09AD3FD8F23AF46ADB46C85480369C7"))     # FOLDERID_Documents
        got = ctypes.c_void_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(got)) != 0:
            return None
        try:
            return Path(ctypes.wstring_at(got.value)) if got.value else None
        finally:
            ctypes.windll.ole32.CoTaskMemFree(got)
    except Exception:
        return None


def documents_dir():
    """The person's Documents folder: on Windows the one the system names (a moved Documents folder included), else
    ~/Documents."""
    if platform.system() == "Windows":
        d = _windows_documents()
        if d:
            return d
    return Path.home() / "Documents"


def user_library():
    """Where Live keeps the User Library (where it would be, whether or not it exists yet): ~/Music/Ableton/User
    Library on a Mac, <Documents>/Ableton/User Library on Windows and elsewhere. Only a custom Library location
    chosen inside Live is not followed: use --out for that."""
    if platform.system() == "Darwin":
        return Path.home() / "Music/Ableton/User Library"
    return documents_dir() / "Ableton/User Library"


def user_library_words():
    """The default User Library as the person sees it, for messages ("~/Music/Ableton/User Library")."""
    lib = user_library()
    try:
        return "~/" + lib.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(lib)


def remote_scripts_dir():
    return user_library() / "Remote Scripts"


def backups_dir():
    """Where the previous remote script is kept when it is replaced: under the HypnoMix home, never inside Live's
    Remote Scripts folder (Live lists every folder there as a control surface)."""
    from hypnomix.core import paths
    return paths.HOME / "backups"


def _move_old_backups(scripts, dry):
    """Earlier versions left "AbletonOSC (backup ...)" folders next to the script, where Live lists them as a second
    control surface. Move each one to backups_dir(). Returns the names found."""
    try:
        found = sorted(p for p in scripts.glob("AbletonOSC (backup *)") if p.is_dir()) if scripts.is_dir() else []
    except OSError:
        return []
    done = []
    for old in found:
        if dry:
            done.append(old.name)
            continue
        try:
            dest = backups_dir() / old.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            n = 1
            while dest.exists() or dest.is_symlink():
                n += 1
                dest = backups_dir() / f"{old.name} {n}"
            shutil.move(str(old), str(dest))
        except OSError:
            continue                        # one that cannot be moved (open in another program) stays where it is
        done.append(old.name)
    return done


def live_prefs_dir():
    """The folder that holds Live's Preferences.cfg and Options.txt, newest Live version first. On a Mac that is
    ~/Library/Preferences/Ableton/Live x.y.z; on Windows it is the Preferences folder inside %APPDATA%\\Ableton\\Live x.y.z."""
    win = platform.system() == "Windows"
    if platform.system() == "Darwin":
        base = Path.home() / "Library/Preferences/Ableton"
    else:
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData/Roaming")) / "Ableton"
    inner = (lambda p: p / "Preferences") if win else (lambda p: p)
    try:
        if not base.is_dir():
            return None
        vers = [p for p in base.iterdir() if p.name.startswith("Live ") and p.is_dir()
                and ((inner(p) / "Preferences.cfg").exists() or p.name.startswith("Live 1"))]
    except OSError:                         # a preferences folder this account may not list
        return None
    key = lambda p: [int(x) if x.isascii() and x.isdigit() else 0
                     for x in re.findall(r"\d+|\D+", p.name.replace("Live ", ""))]
    return inner(sorted(vers, key=key)[-1]) if vers else None


# What the copy leaves out; the "is it up to date" check must skip exactly the same things (plus Finder's
# .DS_Store), or Live's own files inside the installed copy (it writes logs/ there) look like a difference.
COPY_IGNORE = ("__pycache__", "*.pyc", "logs")


def _files(root):
    """{relative path: absolute path} of the files a fresh copy would hold."""
    skip = shutil.ignore_patterns(*COPY_IGNORE, ".DS_Store")
    out = {}
    for d, dirs, names in os.walk(root):
        gone = set(skip(d, dirs + names))
        dirs[:] = sorted(x for x in dirs if x not in gone)
        for n in names:
            if n not in gone:
                full = Path(d) / n
                out[str(full.relative_to(root))] = full
    return out


def _same_tree(a, b):
    try:
        fa, fb = _files(a), _files(b)
        return fa.keys() == fb.keys() and all(filecmp.cmp(fa[k], fb[k], shallow=False) for k in fa)
    except OSError:
        return False                        # a file that cannot be read is not "the same": install again


def _remove(path):
    """Take away a folder, file or link this install made. Never raises."""
    try:
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.exists():
            shutil.rmtree(str(path), ignore_errors=True)
    except OSError:
        pass


def _put_script(dest, bak):
    """Put a fresh copy of the remote script at `dest`; the copy that was there (if any) ends up at `bak`.

    The new copy is made in full beside `dest` first, and only then do the old and the new swap places (two renames in
    one folder). So a copy that fails halfway (a full disk, a folder that may not be written) leaves the working script
    exactly as it was, instead of leaving Live with none or with half of one. Raises OSError with everything put back."""
    scripts = dest.parent
    scripts.mkdir(parents=True, exist_ok=True)
    for left in list(scripts.glob(".AbletonOSC.installing-*")) + list(scripts.glob(".AbletonOSC.previous-*")):
        if left.name.startswith(".AbletonOSC.previous-") and not (dest.exists() or dest.is_symlink()):
            os.rename(str(left), str(dest))          # an install that was cut off between its two renames: put it back
        else:
            _remove(left)                            # Live lists every folder here, so nothing of ours stays behind
    tag = f"{os.getpid()}-{int(time.time())}"
    stage, aside = scripts / f".AbletonOSC.installing-{tag}", scripts / f".AbletonOSC.previous-{tag}"
    had = dest.exists() or dest.is_symlink()
    try:
        shutil.copytree(SCRIPT_SRC, stage, ignore=shutil.ignore_patterns(*COPY_IGNORE))
        if had:
            os.rename(str(dest), str(aside))         # fails cleanly while Live holds a file inside it open (Windows)
        try:
            os.rename(str(stage), str(dest))
        except OSError:
            if had:
                os.rename(str(aside), str(dest))
            raise
    except OSError:
        _remove(stage)
        raise
    if had:
        try:
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(aside), str(bak))
        except OSError as e:
            print(f"   the previous copy could not be moved to {bak} ({e.strerror or e}); it is at {aside}")


INSTALL_HELP = """usage: hypnomix install [--dry-run] [--plugin-params]

Copies the bundled AbletonOSC remote script into Live's User Library (an existing copy is backed up first,
under the HypnoMix home, not inside Live's folder)
and prints the remaining setup steps. --plugin-params also adds one line to Live's Options.txt so plug-ins
expose up to 128 parameters. --dry-run shows what would happen and changes nothing."""


def install(argv):
    if set(argv) & {"-h", "--help"}:
        print(INSTALL_HELP); return
    unknown = [x for x in argv if x not in ("--dry-run", "--plugin-params")]
    if unknown:
        sys.exit(f"unknown option(s) {unknown}\n\n{INSTALL_HELP}")
    dry = "--dry-run" in argv
    dest = remote_scripts_dir() / "AbletonOSC"
    print(f"1. Live remote script → {dest}")
    moved = _move_old_backups(dest.parent, dry)
    if moved:
        print(f"   {'would move' if dry else 'moved'} {len(moved)} old backup folder(s) out of Live's Remote Scripts "
              f"folder to {backups_dir()} (Live listed them as extra control surfaces)")
    if dest.exists() and _same_tree(SCRIPT_SRC, dest):
        print("   already up to date")
    else:
        bak = backups_dir() / f"AbletonOSC (backup {time.strftime('%Y%m%d-%H%M%S')})"
        n = 1
        while bak.exists() or bak.is_symlink():      # two installs within one second must not share a backup folder
            n += 1
            bak = bak.with_name(f"AbletonOSC (backup {time.strftime('%Y%m%d-%H%M%S')}) {n}")
        if dest.exists() or dest.is_symlink():       # a link whose target is gone is still in the way of the copy
            print(f"   {'would move the existing copy to' if dry else 'existing copy moved to'} {bak}")
        if not dry:
            try:
                _put_script(dest, bak)
            except OSError as e:
                sys.exit(f"   could not install the remote script at {dest}: {e.strerror or e}. Nothing was changed: "
                         "the copy that was there is still in place. If Live is open, quit it and run "
                         "`hypnomix install` again.")
            print("   installed. Restart Live, then Settings → Link, Tempo & MIDI → Control Surface: AbletonOSC")
        else:
            print("   would install it here (--dry-run: nothing was copied). Without --dry-run: restart Live, then "
                  "Settings → Link, Tempo & MIDI → Control Surface: AbletonOSC")

    prefs = live_prefs_dir()
    if "--plugin-params" in argv:
        if not prefs:
            print("2. couldn't find Live's preferences folder; add this line to Options.txt yourself:", PARAM_LINE)
        else:
            opt = prefs / "Options.txt"
            try:
                text, enc, bom = _read_options(opt)
            except OSError as e:
                text = None
                print(f"2. couldn't read {opt} ({e.strerror or e}); add this line to it yourself:", PARAM_LINE)
            if text is None:
                pass
            elif "PluginAutoPopulateThreshold" in text:
                print(f"2. {opt} already sets the plug-in parameter threshold")
            else:
                print(f"2. {'would add' if dry else 'adding'} {PARAM_LINE} to {opt} "
                      "(Live shows up to 128 parameters of every plug-in to HypnoMix)")
                if not dry:
                    opt.parent.mkdir(parents=True, exist_ok=True)
                    eol = "\r\n" if ("\r\n" in text or (not text and os.name == "nt")) else "\n"   # the new line ends the way the person's own lines do; a new file gets the system's
                    new = text + (eol if text and not text.endswith("\n") else "") + PARAM_LINE + eol
                    try:
                        _write_options(opt, bom + new.encode(enc, "surrogateescape" if enc == "utf-8" else "strict"))
                    except OSError as e:
                        print(f"   couldn't write {opt} ({e.strerror or e}); it is unchanged. Add the line yourself.")
    else:
        print("2. plug-in parameters: run `hypnomix install --plugin-params` to let HypnoMix see up to 128 parameters\n"
              "   of every plug-in without clicking Configure (adds one line to Live's Options.txt)")

    print(loopback_step())
    print("4. Claude Code: open this repo in Claude Code; the skills in skills/ and .mcp.json load automatically.\n"
          "   For the Ableton MCP (building tracks, loading devices) also install its remote script:\n"
          "   https://github.com/ahujasid/ableton-mcp#installation")
    print("\n" + ("That was a dry run: nothing was changed." if dry else "Then run: hypnomix doctor"))


def _read_options(opt):
    """(text, encoding, byte-order mark) of Options.txt; ("", "utf-8", b"") when there is none yet. The person's own
    lines come back byte for byte (text mode would turn CRLF into LF). A file saved as "Unicode" by an older Notepad
    is UTF-16 with a byte-order mark: it is read and written back as that, or the added line would be unreadable
    to Live and the "already set" check would never see the one that is there."""
    if not opt.exists():
        return "", "utf-8", b""
    raw = opt.read_bytes()
    for bom, enc in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
        if raw.startswith(bom):
            try:
                return raw[len(bom):].decode(enc), enc, bom
            except UnicodeDecodeError:
                break
    return raw.decode("utf-8", "surrogateescape"), "utf-8", b""


def _write_options(opt, data):
    """Replace Options.txt in one step: the whole new file is written beside it first, so a write that stops halfway
    (a full disk) never leaves the person's own options cut short. A link is followed, not replaced."""
    target = Path(os.path.realpath(str(opt)))
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        try:
            shutil.copymode(str(target), str(tmp))   # keep the file's own permissions
        except OSError:
            pass
        os.replace(str(tmp), str(target))
    except OSError:
        _remove(tmp)
        raise


def loopback_step():
    """Step 3 of `hypnomix install`, for this operating system: how HypnoMix records what Live plays."""
    if platform.system() == "Windows":
        return ("3. Recording what Live plays (for `hypnomix loop` and `diagnose`): nothing to install on Windows.\n"
                "   HypnoMix records the WASAPI loopback of your default output, so keep Live playing through it\n"
                "   (Live: Settings → Audio → Driver Type: Windows Audio or ASIO with the same device).")
    if platform.system() != "Darwin":
        return ("3. Recording what Live plays (for `hypnomix loop` and `diagnose`): route Live's output to a loopback\n"
                "   input (for example a PulseAudio/PipeWire monitor source) and pass it with --device.")
    return ("3. Recording what Live plays (for `hypnomix loop` and `diagnose`): install BlackHole 2ch\n"
            "   (brew install blackhole-2ch), then in Audio MIDI Setup create a Multi-Output Device = your speakers +\n"
            "   BlackHole 2ch (speakers as clock source) and choose it as Live's audio output.")


def ffmpeg_how():
    """How to get ffmpeg on this operating system (the installed app carries its own)."""
    if platform.system() == "Darwin":
        return "brew install ffmpeg"
    if platform.system() == "Windows":
        return "reinstall HypnoMix (the installer carries ffmpeg), or from source: winget install ffmpeg"
    return "sudo apt install ffmpeg (or your package manager)"


def _port_open(port):
    try:
        s = socket.socket()
    except OSError:                         # no sockets to be had (a locked-down sandbox): not open, as far as we know
        return False
    try:
        s.settimeout(0.3)
        s.connect(("127.0.0.1", port)); return True
    except OSError:
        return False
    finally:
        s.close()


LIVE_APP_DIRS = (Path("/Applications"), Path("C:/ProgramData/Ableton"), Path("C:/Program Files/Ableton"))


def uses_live():
    """True when this computer looks like it belongs to someone who uses Ableton Live: its User Library or its
    preferences folder exist, or the app is installed. REAPER, HypnoDAW and folder-of-stems users never need the Live parts."""
    try:
        if remote_scripts_dir().parent.exists() or live_prefs_dir() is not None:
            return True
        return any(any(d.glob("Ableton Live*")) or d.name == "Ableton" and d.exists() for d in LIVE_APP_DIRS)
    except OSError:
        return False


def live_mark(found, live_here):
    """The mark for a part only Live needs: ✓ when it is there; ✗ (needed) for someone who uses Live; · (optional)
    for everyone else, so a REAPER or HypnoDAW user is not told something is missing that they never need."""
    return "✓" if found else ("✗" if live_here else "·")


def doctor_exit(rows):
    """1 when something needed is missing: the first four rows (Python, packages, ffmpeg and, for a Live user, the
    remote script). The Live-only rows are marked · for everyone else, so they never count."""
    return 1 if any(r[0] == "✗" for r in rows[:4]) else 0


def _live_answer():
    """(answers, detail): is Live answering on UDP 11000 (the only part of doctor that talks to a running Live)."""
    live_ok, detail = False, "Live not answering on UDP 11000 (open Live; Control Surface: AbletonOSC)"
    try:
        from hypnomix.live.osc import Live, LiveError
        l = Live(timeout=1.0)
        try:
            if l.ping():
                live_ok = True
                detail = f"connected: {l.tempo():.1f} BPM, {len([t for t in l.tracks() if t[0] >= 0])} tracks"
        finally:
            l.close()                       # the port is given back even when Live answers with something unexpected
    except Exception as e:
        detail = f"{detail} ({e})"
    return live_ok, detail


def _live_oscquery_answer():
    """(answers, detail): is LiveOSCQuery answering on HTTP port 7120 (non-blocking, fail-soft)."""
    detail = "not running on port 7120 (optional; Live 12.1+ Control Surface: LiveOSCQuery)"
    try:
        from hypnomix.live.oscquery import LiveOSCQuery
        oq = LiveOSCQuery(timeout=0.5)
        try:
            if oq.is_available():
                bpm = oq.get_tempo()
                tracks = oq.list_tracks()
                bpm_s = f"{bpm:.1f} BPM, " if bpm is not None else ""
                return True, f"connected on port {oq.http_port}: {bpm_s}{len(tracks)} tracks"
        finally:
            oq.close()
    except Exception:
        pass
    return False, detail


def _blackhole():
    """The loopback inputs `hypnomix loop` can record from: BlackHole on a Mac, the WASAPI "[Loopback]" inputs on
    Windows (hypnomix/live/loop.py pick_loopback_device), where BlackHole does not exist."""
    try:
        import sounddevice as sd
        devices = list(sd.query_devices())
        if platform.system() == "Windows":
            return [d["name"] for d in devices if "[loopback]" in d["name"].lower() and d.get("max_input_channels", 0) > 0]
        return [d["name"] for d in devices if "blackhole" in d["name"].lower()]
    except Exception:
        return []


def doctor(argv):
    if set(argv) & {"-h", "--help"}:
        print("usage: hypnomix doctor\n\nChecks Python packages, ffmpeg, the Live remote script, the Live connection "
              "(AbletonOSC and optional LiveOSCQuery on port 7120), BlackHole, plug-in parameter access, your profile "
              "and optional extras. Changes nothing. The Live parts are marked optional (·) on a computer without "
              "Ableton Live and only count as needed (✗) when Live is there."); return
    if argv:   # it takes no options: refuse a typo instead of running every check (and asking Live) anyway
        sys.exit(f"Unknown option: {argv[0]} (`hypnomix doctor` takes no options; run `hypnomix doctor --help`).")
    rows = doctor_rows()
    w = max(len(r[1]) for r in rows)
    for mark, name, d in rows:
        print(f" {mark} {name:<{w}}  {d}")
    print("\n✓ ok   ✗ needed   · optional")
    sys.exit(doctor_exit(rows))


def doctor_rows():
    """[(mark, name, detail)] for every row doctor prints. Nothing is changed."""
    ok = lambda b: "✓" if b else "✗"
    live_here = uses_live()
    rows = []
    py = sys.version_info
    rows.append((ok(py >= (3, 9)), "Python", f"{py.major}.{py.minor}"))
    missing = []
    for m in ("numpy", "scipy", "soundfile", "sounddevice", "pyloudnorm", "librosa", "matplotlib", "pythonosc", "noisereduce"):
        try:
            __import__(m)
        except Exception:
            missing.append(m)
    rows.append((ok(not missing), "Python packages", "all present" if not missing else f"missing: {', '.join(missing)}"))
    rows.append((ok(bool(shutil.which("ffmpeg"))), "ffmpeg", shutil.which("ffmpeg") or f"not found: {ffmpeg_how()}"))

    dest = remote_scripts_dir() / "AbletonOSC"
    try:
        inst = dest.exists() and "volume_string" in (dest / "abletonosc/track.py").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        inst = False
    rows.append((live_mark(inst, live_here), "AbletonOSC remote script", str(dest) if inst else
                 ("not installed (or the unpatched upstream version): hypnomix install" if live_here else
                  "not installed: only needed to talk to an open Ableton Live set (`hypnomix install` puts it there)")))

    live_ok, detail = _live_answer()
    rows.append((live_mark(live_ok, live_here), "Live via AbletonOSC", detail))
    oq_ok, oq_detail = _live_oscquery_answer()
    rows.append(("✓" if oq_ok else "·", "Live via LiveOSCQuery (optional, port 7120)", oq_detail))
    mcp_up = _port_open(9877)               # asked once: two tries could disagree and print "✓ ... not running"
    rows.append(("·" if not mcp_up else "✓", "Ableton MCP (optional, TCP 9877)",
                 "connected" if mcp_up else "not running (only needed for building tracks/devices from Claude)"))

    bh = _blackhole()
    rows.append((live_mark(bool(bh), live_here), "BlackHole (for loop/diagnose)",
                 bh[0] if bh else (("no WASAPI loopback input found (it comes with Windows audio; check the output device "
                                    "in Sound settings)") if platform.system() == "Windows"
                                   else "not found: brew install blackhole-2ch, then restart CoreAudio")
                 + ("" if live_here else " (only for recording what an open Live plays)")))

    prefs = live_prefs_dir()
    opt = prefs / "Options.txt" if prefs else None
    try:
        has = bool(opt and "PluginAutoPopulateThreshold" in _read_options(opt)[0])
    except OSError:                         # there, but not readable by this account: doctor still finishes
        has = False
    rows.append(("✓" if has else "·", "Plug-in parameter access", "Options.txt threshold set" if has else
                 "Live shows a limited set of a big plug-in's parameters: hypnomix install --plugin-params (or click Configure)"))

    from hypnomix.core import tools
    rows.append(("✓" if tools.rubberband_path() else "·", "Rubber Band (tune, vocal alignment)", tools.rubberband_path() or
                 f"not found (optional; tune and vocalign need it): {tools.rubberband_how()}"))

    from hypnomix.core.paths import PROFILE
    rows.append(("✓" if PROFILE.exists() else "·", "Your profile", str(PROFILE) if PROFILE.exists() else
                 "none yet (optional): hypnomix profile build song1.wav song2.wav …"))
    for mod, extra in (("matchering", "reference"), ("audio_separator", "ml"), ("basic_pitch", "ml"), ("dettato", "dettato"), ("openai", "critique")):
        try:
            __import__(mod); have = True
        except Exception:
            have = False
        rows.append(("✓" if have else "·", f"extra [{extra}] ({mod})", "installed" if have else f"not installed (in the app: Setup, then Extras; from source, in the HypnoMix folder: uv pip install -e \".[{extra}]\")"))
    return rows
