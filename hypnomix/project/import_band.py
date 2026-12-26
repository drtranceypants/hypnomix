"""Read a .band project (directory package or zipped .band archive) into the import model (hypnomix.project.importer).

Supports three real-world .band layouts strictly read-only on the source package:

  1. Modern binary package (`Alternatives/NNN/ProjectData`):
     Reuses `import_logic.Reader` for tracks, mixer strips, automation, tempo map, time signature,
     third-party AU / VST3 twins, Aux reverb return buses & sends, audio regions (gain, mute, fades,
     crossfades, loops), MIDI regions (trimmed lengths and loop unrolling), and Song Start markers,
     with .band stock plug-in stand-ins, compressed-audio transcoding (.m4a / compressed .caf -> WAV),
     and Media/Freeze Files/ handling.

  2. Root-level binary package (`ProjectData` or `projectData` at the bundle root without `Alternatives/`):
     Common in mobile .band packages; detected by the binary project header and decoded through the
     same binary reader with root-level `MetaData.plist` / `ProjectInformation.plist` and `Media/`.

  3. Legacy XML / gzipped-XML package (`projectData` at the bundle root):
     Older .band packages store plain XML or gzip-compressed XML (`\\x1f\\x8b`). Parsed under strict
     byte and element caps with DTD and entity declarations refused by the XML parser. Extracts tempo,
     time signature, song key, tracks (volume, pan, mute, solo, stock effects), audio regions (position
     in beats by default, or seconds when `timeUnit="seconds"` / `startTime` is set; start offset in
     seconds; duration), MIDI notes, and markers. When legacy metadata is minimal or unreadable but
     valid `Output/` bounces or `Media/` audio stems exist inside the bundle, imports them safely with
     clear report notes.
"""
import math
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path, PurePosixPath

import soundfile as sf

from hypnomix.core import gz, netpath, tools
from hypnomix.project import als2ardour as A
from hypnomix.project import import_logic

MAX_XML_BYTES = 64 * 1024 * 1024         # 64 MB cap for legacy XML projectData (plain or unpacked gzip)
MAX_XML_ELEMENTS = 2_000_000             # element cap passed to als2ardour.parse_xml
MAX_ZIP_FILE = 8 << 30                   # max single file unpacked from a zipped .band archive
MAX_ZIP_TOTAL = 32 << 30                 # max total bytes unpacked from a zipped .band archive
MAX_ZIP_RATIO = 200                      # compression ratio guard past ZIP_RATIO_FLOOR
ZIP_RATIO_FLOOR = 16 << 20
_NATIVE_PCM_SUBTYPES = frozenset({
    "PCM_S8", "PCM_U8", "PCM_16", "PCM_24", "PCM_32", "FLOAT", "DOUBLE",
})
_COMPRESSED_CONTAINERS = frozenset({"m4a", "aac", "wma", "matroska"})
_VALID_XML_ROOTS = frozenset({"song", "project", "band", "arrangement", "document", "plist"})
_DRIVE_RE = re.compile(r"^[A-Za-z]:")

# Common built-in .band effect names (both full spellings and the 11-char binary insert field cuts)
# mapped to HypnoDAW's built-in LV2 stand-ins. Stand-ins without verified binary parameter
# layouts arrive switched off at their defaults so nothing unverified alters the sound.
BAND_STOCK_STAND_INS = {
    # EQ
    "Visual EQ": ("urn:ardour:a-eq", "ACE EQ"),
    "Channel EQ": ("urn:ardour:a-eq", "ACE EQ"),
    "Track EQ": ("urn:ardour:a-eq", "ACE EQ"),
    "Master EQ": ("urn:ardour:a-eq", "ACE EQ"),
    "Linear Phase EQ": ("urn:ardour:a-eq", "ACE EQ"),
    "Linear Phas": ("urn:ardour:a-eq", "ACE EQ"),
    # Dynamics
    "Compressor": ("urn:ardour:a-comp#stereo", "ACE Compressor (stereo)"),
    "Track Compressor": ("urn:ardour:a-comp#stereo", "ACE Compressor (stereo)"),
    "Track Compr": ("urn:ardour:a-comp#stereo", "ACE Compressor (stereo)"),
    "Master Compressor": ("urn:ardour:a-comp#stereo", "ACE Compressor (stereo)"),
    "Master Comp": ("urn:ardour:a-comp#stereo", "ACE Compressor (stereo)"),
    "Multipressor": ("urn:ardour:a-comp#stereo", "ACE Compressor (stereo)"),
    "Multipresso": ("urn:ardour:a-comp#stereo", "ACE Compressor (stereo)"),
    "Limiter": ("urn:hypnomix:limiter", "Hypnomix Limiter"),
    "Adaptive Limiter": ("urn:hypnomix:limiter", "Hypnomix Limiter"),
    "Adaptive Li": ("urn:hypnomix:limiter", "Hypnomix Limiter"),
    "AdLimiter": ("urn:hypnomix:limiter", "Hypnomix Limiter"),
    "Noise Gate": ("urn:ardour:a-exp#stereo", "ACE Expander (stereo)"),
    "Expander": ("urn:ardour:a-exp#stereo", "ACE Expander (stereo)"),
    # Reverb
    "Master Reverb": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "Master Reve": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "Track Reverb": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "Track Rever": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "Space Designer": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "Space Desig": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "Space D": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "ChromaVerb": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "SilverVerb": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "PlatinumVerb": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "PlatinumVer": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "EnVerb": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "Reverb": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    "Ambience": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    # Delay / Echo
    "Master Echo": ("urn:ardour:a-delay", "ACE Delay"),
    "Track Echo": ("urn:ardour:a-delay", "ACE Delay"),
    "Stereo Delay": ("urn:ardour:a-delay", "ACE Delay"),
    "Stereo Dela": ("urn:ardour:a-delay", "ACE Delay"),
    "Tape Delay": ("urn:ardour:a-delay", "ACE Delay"),
    "Sample Delay": ("urn:ardour:a-delay", "ACE Delay"),
    "Sample Dela": ("urn:ardour:a-delay", "ACE Delay"),
    "Delay Designer": ("urn:ardour:a-delay", "ACE Delay"),
    "Delay Desig": ("urn:ardour:a-delay", "ACE Delay"),
    "Echo": ("urn:ardour:a-delay", "ACE Delay"),
    "Delay": ("urn:ardour:a-delay", "ACE Delay"),
    # Modulation / Saturation / Filter / Utility
    "Chorus": ("urn:hypnomix:chorus", "HypnoMix Chorus"),
    "Ensemble": ("urn:hypnomix:chorus", "HypnoMix Chorus"),
    "Flanger": ("urn:hypnomix:chorus", "HypnoMix Chorus"),
    "Microphaser": ("urn:hypnomix:chorus", "HypnoMix Chorus"),
    "Exciter": ("urn:hypnomix:saturator", "Hypnomix Saturator"),
    "Overdrive": ("urn:hypnomix:saturator", "Hypnomix Saturator"),
    "Distortion": ("urn:hypnomix:saturator", "Hypnomix Saturator"),
    "Distortion II": ("urn:hypnomix:saturator", "Hypnomix Saturator"),
    "Clip Distortion": ("urn:hypnomix:saturator", "Hypnomix Saturator"),
    "Clip Distor": ("urn:hypnomix:saturator", "Hypnomix Saturator"),
    "Bitcrusher": ("urn:hypnomix:saturator", "Hypnomix Saturator"),
    "Gain": ("urn:hypnomix:utility", "Hypnomix Utility"),
    "AutoFilter": ("urn:hypnomix:filter", "HypnoMix Filter"),
    "Auto Filter": ("urn:hypnomix:filter", "HypnoMix Filter"),
}
_BAND_STOCK_FOLD = {k.casefold(): v for k, v in BAND_STOCK_STAND_INS.items()}


def _find_ffmpeg():
    found = shutil.which("ffmpeg")
    if found:
        return found
    for cand in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _is_unsafe_rel(raw):
    """True when `raw` attempts path traversal (`..` in `/` or `\\` segments), NUL injection, or a drive prefix."""
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        return True
    if _DRIVE_RE.match(raw):
        return True
    parts = [p for p in raw.replace("\\", "/").split("/") if p]
    return ".." in parts


def _is_inside(path, root):
    """True when `path` resolves strictly inside `root` (following symlinks)."""
    try:
        rp = Path(path).resolve()
        rr = Path(root).resolve()
        return rp == rr or rr in rp.parents
    except (OSError, RuntimeError):
        return False


def _bundle_stem(path):
    """Human-readable song name for `Song.band` or `Song.band.zip`."""
    p = Path(path)
    name = p.name
    low = name.lower()
    if low.endswith(".band.zip"):
        return name[:-len(".band.zip")] or "Imported"
    if low.endswith(".band") or low.endswith(".zip"):
        return p.stem or "Imported"
    return name or "Imported"


def _carry_band_plugin(x):
    """Map a .band insert record (or XML effect dict) into the import model's plug-in representation."""
    if isinstance(x, str):
        name = x.strip()
        if not name or name == import_logic.METRONOME:
            return None, None
        hit = _BAND_STOCK_FOLD.get(name.casefold())
        if hit is not None:
            uri, label = hit
            return (
                dict(uri=uri, name=label, ports={}, active=False),
                f"{name}: {label} stands in for it, switched off and at its defaults -- settings for this built-in "
                f".band plug-in are not read",
            )
        return name, None
    name = str(x.get("name") or "").strip()
    if not name or name == import_logic.METRONOME:
        return None, None
    if x.get("stock") and name in import_logic.STOCK_STAND_INS:
        return import_logic.carry_stock(x)
    if isinstance(x.get("au"), dict):
        return import_logic.carry_au(x)
    vendor = str(x.get("vendor") or "")
    if x.get("stock") or vendor in ("", import_logic.STOCK_VENDOR, "appl"):
        hit = _BAND_STOCK_FOLD.get(name.casefold())
        if hit is not None:
            uri, label = hit
            return (
                dict(uri=uri, name=label, ports={}, active=False),
                f"{name}: {label} stands in for it, switched off and at its defaults -- settings for this built-in "
                f".band plug-in are not read",
            )
        if x.get("stock"):
            return f"{name} (a built-in .band plug-in with no stand-in here)", None
    return import_logic.carry_au(x)


def _needs_transcode(path, container):
    """True when `path` is valid audio that libsndfile / HypnoDAW cannot open natively (e.g. .m4a, ALAC/AAC .caf)."""
    if container in _COMPRESSED_CONTAINERS:
        return True
    try:
        info = sf.info(str(path))
    except Exception:
        return True
    if info.format == "CAF" and info.subtype not in _NATIVE_PCM_SUBTYPES:
        return True
    return False


class _AudioPreparer:
    """Safely transcodes compressed in-bundle audio (.m4a, compressed .caf, etc.) into staging WAVs inside `media_dir`.

    Never touches any file outside `bundle_root`, preserves the source file's native sample rate so sample-based
    region offsets remain exact, and caches one WAV per unique source file.
    """

    def __init__(self, bundle_root, media_dir, warnings):
        self.bundle_root = Path(bundle_root).resolve()
        self.media_dir = Path(media_dir) if media_dir is not None else None
        self.owned_dir = None
        self.warnings = warnings
        self._cache = {}
        self._used_names = set()
        self._warned_missing_ffmpeg = False

    def _stage_dir(self):
        if self.media_dir is None:
            self.owned_dir = Path(tempfile.mkdtemp(prefix="hypnomix-band-media-"))
            self.media_dir = self.owned_dir
        out = self.media_dir / "_transcoded"
        out.mkdir(parents=True, exist_ok=True)
        return out

    def _unique_wav(self, stem):
        base = A.short_stem(re.sub(r'[\\/:*?"<>|%\x00-\x1f\x7f]', "-", stem).strip() or "audio", limit=80)
        cand, idx = f"{base}.wav", 2
        while cand.lower() in self._used_names:
            cand, idx = f"{base}-{idx}.wav", idx + 1
        self._used_names.add(cand.lower())
        return self._stage_dir() / cand

    def prepare(self, path):
        """Return `path` if natively readable, or a staging WAV path if compressed audio inside the bundle was transcoded."""
        if path is None:
            return None
        p = Path(path)
        if not p.is_file() or not _is_inside(p, self.bundle_root):
            return p
        rp = p.resolve()
        key = str(rp)
        if key in self._cache:
            return self._cache[key]
        container = A.audio_container(rp)
        if container is None:
            self._cache[key] = rp
            return rp
        if not _needs_transcode(rp, container):
            self._cache[key] = rp
            return rp

        exe = _find_ffmpeg()
        if exe is None:
            if not self._warned_missing_ffmpeg:
                self._warned_missing_ffmpeg = True
                self.warnings.append(
                    f"{p.name}: compressed audio ({container}) needs ffmpeg to transcode for HypnoDAW playback, "
                    f"but ffmpeg was not found"
                )
            self._cache[key] = rp
            return rp

        secs = A._probe_seconds(rp)
        if secs is not None and secs > A.MAX_FILE_SECONDS:
            self.warnings.append(
                f"{p.name}: is {secs / 3600:.1f} hours long; compressed files in .band packages are transcoded up to "
                f"{A.MAX_FILE_SECONDS // 3600} hours"
            )
            self._cache[key] = rp
            return rp

        dest = self._unique_wav(p.stem)

        def limit():
            import resource
            soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
            cap = A.MAX_CONVERT_FILE if hard == resource.RLIM_INFINITY else min(A.MAX_CONVERT_FILE, hard)
            if soft != resource.RLIM_INFINITY:
                cap = min(cap, soft)
            resource.setrlimit(resource.RLIMIT_FSIZE, (cap, hard))

        try:
            cp = subprocess.run(
                [exe, "-nostdin", "-y", "-loglevel", "error", "-i", str(rp), "-vn",
                 "-t", str(A.MAX_FILE_SECONDS), "-c:a", "pcm_f32le", "-rf64", "auto", str(dest)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=A.FFMPEG_TIMEOUT,
                preexec_fn=limit if os.name == "posix" else None,
                **tools.no_window_kwargs(),
            )
            if cp.returncode != 0 or not dest.is_file():
                dest.unlink(missing_ok=True)
                self.warnings.append(f"{p.name}: could not transcode compressed audio ({container}) with ffmpeg")
                self._cache[key] = rp
                return rp
            info = sf.info(str(dest))
            if info.duration >= A.MAX_FILE_SECONDS - 1:
                dest.unlink(missing_ok=True)
                self.warnings.append(f"{p.name}: decoded longer than {A.MAX_FILE_SECONDS // 3600} hours; skipped")
                self._cache[key] = rp
                return rp
        except subprocess.TimeoutExpired:
            dest.unlink(missing_ok=True)
            self.warnings.append(f"{p.name}: transcoding took longer than {A.FFMPEG_TIMEOUT // 60} minutes; skipped")
            self._cache[key] = rp
            return rp
        except Exception as e:
            dest.unlink(missing_ok=True)
            self.warnings.append(f"{p.name}: could not transcode compressed audio ({type(e).__name__})")
            self._cache[key] = rp
            return rp

        self.warnings.append(
            f"{p.name}: transcoded from compressed audio ({container}) to WAV for playback in HypnoDAW"
        )
        self._cache[key] = dest
        return dest


def _norm_track_key(s):
    s = re.sub(r"(?:[_\-\s]*(?:freeze|frozen|bip)|\s*\(freeze\)|\s*\(frozen\))+$", "", str(s or "").strip(), flags=re.I)
    s = re.sub(r"^\d+[\s._-]+", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return s


def _attach_freeze_files(bundle_root, tracks, preparer, budget, warnings, not_carried):
    """Carry or report rendered freeze audio from `Media/Freeze Files/` for tracks with no audio regions."""
    freeze_dir = bundle_root / "Media" / "Freeze Files"
    if not freeze_dir.is_dir() or not _is_inside(freeze_dir, bundle_root):
        return tracks
    freeze_files, seen_n = [], 0
    for p in sorted(freeze_dir.rglob("*"), key=lambda x: str(x).lower()):
        seen_n += 1
        if seen_n > import_logic.SEARCH_LIMIT:
            break
        if not p.is_file() or not _is_inside(p, bundle_root):
            continue
        if A.audio_container(p) is not None:
            freeze_files.append(p.resolve())
    if not freeze_files:
        return tracks

    # Collect source paths already referenced by any audio region (including pre-transcode sources).
    used = set()
    for tr in tracks:
        for r in tr.get("regions", []):
            fp = r.get("file")
            if fp:
                try:
                    used.add(str(Path(fp).resolve()))
                except (OSError, RuntimeError):
                    pass
    for src_key, dst_path in preparer._cache.items():
        if str(dst_path) in used:
            used.add(src_key)

    unused = [p for p in freeze_files if str(p) not in used]
    if not unused:
        return tracks

    candidates = [tr for tr in tracks if tr.get("kind") != "bus" and not tr.get("regions")]
    matched = {}                                        # id(track) -> freeze Path
    taken_tracks = set()
    unmatched = []

    # Pass 1: exact normalized stem match against an eligible track name.
    for fp in unused:
        f_norm = _norm_track_key(fp.stem)
        if not f_norm:
            unmatched.append(fp)
            continue
        exact = [tr for tr in candidates if id(tr) not in taken_tracks and _norm_track_key(tr.get("name")) == f_norm]
        if len(exact) == 1:
            matched[id(exact[0])] = fp
            taken_tracks.add(id(exact[0]))
            continue
        # Pass 2: unambiguous prefix / word containment match.
        fuzzy = [
            tr for tr in candidates
            if id(tr) not in taken_tracks
            and len(_norm_track_key(tr.get("name"))) >= 2
            and (_norm_track_key(tr.get("name")) in f_norm or f_norm in _norm_track_key(tr.get("name")))
        ]
        if len(fuzzy) == 1:
            matched[id(fuzzy[0])] = fp
            taken_tracks.add(id(fuzzy[0]))
        else:
            unmatched.append(fp)

    out_tracks = []
    for tr in tracks:
        out_tracks.append(tr)
        fp = matched.get(id(tr))
        if fp is None:
            continue
        prepared = preparer.prepare(fp)
        try:
            dur = float(sf.info(str(prepared)).duration)
        except Exception:
            warnings.append(f"Media/Freeze Files/{fp.name}: could not read freeze audio duration; skipped")
            continue
        if dur <= 0:
            continue
        if not tr.get("midi"):
            budget.add(regions=1)
            tr["kind"] = "audio"
            tr["regions"].append(dict(
                name=f"{tr['name']} (Freeze)", file=prepared, position=0.0, start=0.0, length=dur,
                gain=1.0, muted=False, fade_in=0.0, fade_out=0.0,
            ))
            tr.setdefault("notes", []).append(f"carried rendered freeze audio from Media/Freeze Files/{fp.name}")
        else:
            has_inst = any(
                isinstance(x, dict) and (
                    (isinstance(x.get("au"), dict) and x["au"].get("type") == "aumu")
                    or (x.get("vst3") and x.get("instrument"))
                )
                for x in tr.get("plugins", [])
            )
            if has_inst:
                tr.setdefault("notes", []).append(
                    f"rendered freeze file Media/Freeze Files/{fp.name} is in the source bundle (instrument was carried directly)"
                )
            else:
                budget.add(tracks=1, regions=1)
                comp_name = f"{tr['name']} (Freeze)"
                tr.setdefault("notes", []).append(
                    f"rendered instrument freeze audio carried on companion track {comp_name!r} "
                    f"(from Media/Freeze Files/{fp.name})"
                )
                out_tracks.append(dict(
                    name=comp_name,
                    kind="audio",
                    key=f"{tr.get('key') or tr['name']}_freeze",
                    volume=tr.get("volume", 1.0),
                    pan=tr.get("pan", 0.0),
                    muted=tr.get("muted", False),
                    solo=tr.get("solo", False),
                    output=tr.get("output"),
                    sends=list(tr.get("sends") or []),
                    plugins=[],
                    regions=[dict(
                        name=comp_name, file=prepared, position=0.0, start=0.0, length=dur,
                        gain=1.0, muted=False, fade_in=0.0, fade_out=0.0,
                    )],
                    midi=[],
                    notes=[f"rendered instrument freeze audio for {tr['name']!r} from Media/Freeze Files/{fp.name}"],
                ))

    for fp in unmatched:
        not_carried.append(
            f"Media/Freeze Files/{fp.name}: rendered freeze file in the .band bundle could not be matched "
            f"unambiguously to a track (left out; import manually if needed)"
        )
    return out_tracks


# ---------------------------------------------------------------- Variant 1 & 2: Binary .band reader
class BandBinaryReader(import_logic.Reader):
    """Reads modern macOS (`Alternatives/NNN/ProjectData`) and mobile/root-level (`projectData`/`ProjectData`) binary .band bundles."""

    def __init__(self, bundle, project_data=None, meta_path=None, media_dir=None, source=None, song_name=None):
        self._media_dir = media_dir
        self._source = Path(source) if source is not None else Path(bundle)
        self._song_name = song_name or _bundle_stem(self._source)
        self._bundle_resolved = Path(bundle).resolve()
        self._refused_names = []
        super().__init__(Path(bundle), project_data=project_data, meta_path=meta_path)
        self._preparer = _AudioPreparer(self._bundle_resolved, media_dir, self.warn)
        self._has_meta_sr = isinstance(self.meta, dict) and self.meta.get("SampleRate") is not None

    def _extra_media_dirs(self):
        return (self.bundle / "Media" / "Freeze Files", self.bundle / "Output")

    def _carry_plugin(self, x):
        return _carry_band_plugin(x)

    def _prepare_audio(self, p):
        return self._preparer.prepare(p)

    def locate(self, name):
        if _is_unsafe_rel(name):
            self._refused_names.append(name)
            return None
        name = str(netpath.local(name, self.bundle))              # another computer is never asked
        p_in = Path(name)
        if p_in.is_absolute():
            return p_in                                       # never opened here; importer._outside enforces policy
        norm = name.replace("\\", "/").lstrip("/")
        for d in (self.bundle / "Media" / "Audio Files", self.bundle / "Media", self.bundle / "Media" / "Freeze Files",
                  self.bundle / "Audio Files", self.bundle / "Output", self.bundle):
            cand = d / norm
            if cand.exists() or cand.is_symlink():
                if not _is_inside(cand, self._bundle_resolved):
                    self._refused_names.append(name)
                    return None
                if cand.is_file():
                    return cand.resolve()
        if self._index is None:
            self._index, n = {}, 0
            for cand in self.bundle.rglob("*"):
                n += 1
                if n > import_logic.SEARCH_LIMIT:
                    break
                if cand.is_file() and _is_inside(cand, self._bundle_resolved):
                    self._index.setdefault(cand.name.lower(), cand.resolve())
        hit = self._index.get(Path(norm).name.lower())
        if hit is not None:
            return hit
        # Fall back to sibling Audio Files beside the bundle (still gated by importer._outside).
        for d in (self.bundle.parent / "Audio Files", self.bundle.parent):
            cand = d / norm
            if cand.is_file():
                return cand
        return None

    def files(self):
        out = {}
        for r in self.recs:
            if r.tag != "AuFl":
                continue
            n = import_logic._u16(r.data, 8)
            name = r.data[0x0a:0x0a + 2 * n].decode("utf-16-le", "replace")
            if not name:
                out[r.group] = (name, None)
                continue
            if _is_unsafe_rel(name):
                self.warn.append(f"refused unsafe audio file path outside the .band bundle: {name!r}")
                continue                                      # omitted so no region can ever point to traversal target
            found = self.locate(name)
            if name in self._refused_names:
                self.warn.append(f"refused unsafe audio file path or symlink outside the .band bundle: {name!r}")
                continue
            out[r.group] = (name, found)
        return out

    def last_saved(self):
        for plist_path in (
            self.bundle / "Resources" / "ProjectInformation.plist",
            self.bundle / "ProjectInformation.plist",
            self.alt / "ProjectInformation.plist",
        ):
            try:
                info = plistlib.loads(plist_path.read_bytes())
                if isinstance(info, dict):
                    val = info.get("LastSavedFrom") or info.get("Version") or info.get("BundleVersion")
                    if val:
                        return str(val)
            except import_logic.PLIST_ERRORS:
                continue
        if isinstance(self.meta, dict):
            val = self.meta.get("LastSavedFrom") or self.meta.get("Version")
            if val:
                return str(val)
        return "version unknown"

    def read(self):
        model = super().read()
        saved = self.last_saved()
        model["name"] = self._song_name
        model["source"] = self._source
        model["daw"] = f"{saved} (.band)"
        if not self._has_meta_sr:
            model["rate"] = None                              # let importer.session_rate pick from the audio files
        model["not_carried"] = [line.replace(".logicx", ".band") for line in model.get("not_carried") or []]
        from hypnomix.project.importer import Budget
        budget = Budget(self._source.name)
        budget.add(
            tracks=len(model.get("tracks") or []),
            regions=sum(len(t.get("regions") or []) + len(t.get("midi") or []) for t in model.get("tracks") or []),
            notes=sum(len(m.get("notes") or []) for t in model.get("tracks") or [] for m in t.get("midi") or []),
        )
        model["tracks"] = _attach_freeze_files(
            self._bundle_resolved, model["tracks"], self._preparer, budget, model["warnings"], model["not_carried"]
        )
        if self._preparer.owned_dir is not None:
            model["media_dir"] = str(self._preparer.owned_dir)
        roots = [self._bundle_resolved]
        if self._preparer.media_dir is not None:
            roots.append(Path(self._preparer.media_dir))
        model["roots"] = roots + list(model.get("roots") or [])
        return model


# ---------------------------------------------------------------- Variant 3: Legacy XML / Gzipped-XML .band reader
def _tag_low(el):
    tag = el.tag or ""
    if "}" in tag:
        tag = tag.rsplit("}", 1)[-1]
    return tag.lower()


def _attr(el, *names, default=None):
    if el is None:
        return default
    low_map = {k.lower(): v for k, v in el.attrib.items()}
    for name in names:
        val = low_map.get(name.lower())
        if val is not None and str(val).strip() != "":
            return str(val).strip()
    return default


def _child(el, *names):
    if el is None:
        return None
    want = {n.lower() for n in names}
    for c in el:
        if _tag_low(c) in want:
            return c
    return None


def _children(el, *names):
    if el is None:
        return []
    want = {n.lower() for n in names}
    return [c for c in el if _tag_low(c) in want]


def _field(el, *names, default=None):
    """Read a value from matching attributes first, then direct child elements' `value` attr or text."""
    v = _attr(el, *names)
    if v is not None:
        return v
    c = _child(el, *names)
    if c is not None:
        cv = _attr(c, "value", "val", "name")
        if cv is not None:
            return cv
        if c.text and c.text.strip():
            return c.text.strip()
    return default


def _float(val, default=None):
    if val is None or isinstance(val, bool):
        return default
    try:
        v = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    return v if math.isfinite(v) else default


def _bool(val, default=False):
    if val is None:
        return default
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def _parse_volume(el):
    """Parse linear, decibel, or 0..127 fader volume from a track/region/master element."""
    db_raw = _field(el, "volumeDb", "gainDb", "db")
    if db_raw is not None:
        db = _float(db_raw)
        if db is not None:
            return 0.0 if db <= -120.0 else 10.0 ** (db / 20.0)
    vol_el = _child(el, "volume", "gain", "level")
    unit = (_attr(vol_el, "unit", "scale") or _attr(el, "volumeUnit", "gainUnit") or "").lower()
    raw = _field(el, "volume", "gain", "level")
    v = _float(raw)
    if v is None:
        return 1.0
    if unit in ("db", "decibel", "decibels") or v < 0.0:
        return 0.0 if v <= -120.0 else 10.0 ** (v / 20.0)
    if unit in ("fader", "midi", "127"):
        return import_logic.fader_gain(v)
    return max(0.0, v)


def _parse_pan(el):
    pan_el = _child(el, "pan", "balance")
    unit = (_attr(pan_el, "unit", "scale") or _attr(el, "panUnit") or "").lower()
    raw = _field(el, "pan", "balance")
    v = _float(raw)
    if v is None:
        return 0.0
    if unit == "percent":
        return max(-1.0, min(1.0, v / 100.0))
    if unit == "normalized":
        return max(-1.0, min(1.0, v * 2.0 - 1.0))
    if unit in ("midi", "127") or (1.0 < v <= 127.0):
        return max(-1.0, min(1.0, (v - 64.0) / 63.0))
    if -100.0 <= v < -1.0:
        return max(-1.0, min(1.0, v / 100.0))
    return max(-1.0, min(1.0, v))


def _load_meta_plist(bundle_root):
    for cand in (bundle_root / "MetaData.plist", bundle_root / "Resources" / "ProjectInformation.plist",
                 bundle_root / "ProjectInformation.plist"):
        if cand.is_file() and _is_inside(cand, bundle_root):
            try:
                data = plistlib.loads(cand.read_bytes())
                if isinstance(data, dict):
                    return data
            except import_logic.PLIST_ERRORS:
                continue
    return {}


def _find_fallback_audio(bundle_root):
    """Collect valid Output/ bounces first, else valid Media/ audio files strictly inside `bundle_root`."""
    outputs = []
    out_dir = bundle_root / "Output"
    if out_dir.is_dir() and _is_inside(out_dir, bundle_root):
        for p in sorted(out_dir.iterdir(), key=lambda x: x.name.lower()):
            if p.is_file() and _is_inside(p, bundle_root) and A.audio_container(p) is not None:
                outputs.append(p.resolve())
    if outputs:
        return "output", outputs

    media_files, seen = [], 0
    for d in (bundle_root / "Media" / "Audio Files", bundle_root / "Media", bundle_root / "Audio Files"):
        if not d.is_dir() or not _is_inside(d, bundle_root):
            continue
        for p in sorted(d.rglob("*"), key=lambda x: str(x).lower()):
            seen += 1
            if seen > import_logic.SEARCH_LIMIT:
                break
            if p.is_file() and _is_inside(p, bundle_root) and A.audio_container(p) is not None:
                rp = p.resolve()
                if rp not in media_files:
                    media_files.append(rp)
    return ("media", media_files) if media_files else (None, [])


def _fallback_media_model(bundle_root, source, song_name, media_dir, reason, bpm=120.0, num=4, den=4, key=None,
                          rate=None, extra_warnings=None, extra_not_carried=None):
    """Build a clean fallback session from Output/ bounce or Media/ audio stems when legacy XML is minimal or unreadable."""
    from hypnomix.project.importer import Budget
    kind_found, audio_files = _find_fallback_audio(bundle_root)
    if not audio_files:
        raise SystemExit(f"{source.name}: {reason}; no usable audio files were found inside Output/ or Media/")
    warnings = list(extra_warnings or [])
    not_carried = list(extra_not_carried or [])
    preparer = _AudioPreparer(bundle_root, media_dir, warnings)
    budget = Budget(source.name)
    tracks = []
    for idx, fp in enumerate(audio_files, 1):
        prepared = preparer.prepare(fp)
        try:
            dur = float(sf.info(str(prepared)).duration)
        except Exception:
            warnings.append(f"{fp.name}: could not read duration; left out")
            continue
        if dur <= 0:
            continue
        budget.add(tracks=1, regions=1)
        tname = "Output Bounce" if kind_found == "output" and len(audio_files) == 1 else fp.stem
        note = (
            f"imported preview bounce from Output/{fp.name} because {reason}"
            if kind_found == "output"
            else f"imported stem from Media ({fp.name}) placed at bar 1 because {reason}"
        )
        tracks.append(dict(
            name=tname,
            kind="audio",
            key=f"fb{idx}",
            volume=1.0,
            pan=0.0,
            muted=False,
            solo=False,
            regions=[dict(
                name=fp.stem, file=prepared, position=0.0, start=0.0, length=dur,
                gain=1.0, muted=False, fade_in=0.0, fade_out=0.0,
            )],
            midi=[],
            sends=[],
            plugins=[],
            notes=[note],
        ))
    if not tracks:
        raise SystemExit(f"{source.name}: {reason}; audio files in Output/ or Media/ could not be decoded")
    warnings.append(
        f"{reason}: imported {len(tracks)} {'Output/ bounce' if kind_found == 'output' else 'Media/ audio stem'}(s) instead"
    )
    not_carried.append(
        "legacy .band timeline arrangement, mixer levels, MIDI tracks, and effects could not be recovered from metadata"
    )
    model = dict(
        name=song_name,
        source=source,
        daw="legacy XML fallback (.band)",
        rate=rate,
        bpm=bpm,
        tempo=[],
        num=num,
        den=den,
        markers=[],
        tracks=tracks,
        not_carried=not_carried,
        warnings=warnings,
        key=key,
        roots=[bundle_root] + ([preparer.media_dir] if preparer.media_dir is not None else []),
    )
    if preparer.owned_dir is not None:
        model["media_dir"] = str(preparer.owned_dir)
    return model


class BandXmlReader:
    """Reads legacy plain XML or gzipped-XML `projectData` inside a .band package."""

    def __init__(self, bundle_root, pd_path, media_dir=None, source=None, song_name=None):
        self.bundle = Path(bundle_root).resolve()
        self.pd_path = Path(pd_path)
        self.media_dir = media_dir
        self.source = Path(source) if source is not None else self.bundle
        self.song_name = song_name or _bundle_stem(self.source)
        self.meta = _load_meta_plist(self.bundle)
        self.warn = []
        self.not_carried = []
        self._index = None
        self._preparer = _AudioPreparer(self.bundle, media_dir, self.warn)

    def _read_xml_bytes(self):
        with open(self.pd_path, "rb") as fh:
            head = fh.read(2)
        if head == b"\x1f\x8b":
            try:
                return gz.read_gz(self.pd_path, cap=MAX_XML_BYTES), True
            except ValueError as e:
                raise SystemExit(f"{self.source.name}: projectData exceeds size limit ({e})") from e
            except (OSError, EOFError, zlib.error) as e:       # a damaged gzip stream raises zlib.error too
                return None, f"compressed projectData could not be decompressed ({e})"
        size = self.pd_path.stat().st_size
        if size > MAX_XML_BYTES:
            raise SystemExit(f"{self.source.name}: projectData is larger than {MAX_XML_BYTES >> 20} MB; refused")
        return self.pd_path.read_bytes(), False

    def _resolve_media(self, raw_ref, media_map):
        if not raw_ref:
            return None, False
        ref = str(netpath.local(media_map.get(raw_ref, raw_ref), self.bundle))    # another computer is never asked
        if _is_unsafe_rel(ref):
            self.warn.append(f"refused unsafe audio file path outside the .band bundle: {ref!r}")
            return None, True
        p_in = Path(ref)
        if p_in.is_absolute():
            if _is_inside(p_in, self.bundle) and p_in.is_file():
                return p_in.resolve(), False
            return p_in, False                                # never touched here; importer._outside enforces policy
        norm = ref.replace("\\", "/").lstrip("/")
        if norm.startswith("./"):
            norm = norm[2:]
        candidates = [
            self.bundle / norm,
            self.bundle / "Media" / norm,
            self.bundle / "Media" / "Audio Files" / norm,
            self.bundle / "Media" / "Freeze Files" / norm,
            self.bundle / "Audio Files" / norm,
            self.bundle / "Output" / norm,
        ]
        base_name = Path(norm).name
        if base_name != norm:
            candidates.extend([
                self.bundle / "Media" / base_name,
                self.bundle / "Media" / "Audio Files" / base_name,
            ])
        for cand in candidates:
            if cand.exists() or cand.is_symlink():
                if not _is_inside(cand, self.bundle):
                    self.warn.append(f"refused symlink pointing outside the .band bundle: {ref!r}")
                    return None, True
                if cand.is_file():
                    return cand.resolve(), False
        if self._index is None:
            self._index, n = {}, 0
            for p in self.bundle.rglob("*"):
                n += 1
                if n > import_logic.SEARCH_LIMIT:
                    break
                if p.is_file() and _is_inside(p, self.bundle):
                    self._index.setdefault(p.name.lower(), p.resolve())
        hit = self._index.get(base_name.lower())
        return hit, False

    def _tempo_and_meter(self, root):
        bpm = None
        tempo_segs = []
        t_el = _child(root, "tempo", "tempoMap", "tempoChanges", "transport")
        if t_el is not None:
            if _tag_low(t_el) == "transport":
                t_el = _child(t_el, "tempo") or t_el
            pts_els = _children(t_el, "event", "point", "tempoEvent", "change")
            for pe in pts_els:
                b = _float(_field(pe, "beat", "position", "time"), 0.0)
                v = _float(_field(pe, "bpm", "tempo", "value"))
                if v is not None:
                    if 50000.0 <= v <= 9990000.0:
                        v = v / 10000.0
                    if 5.0 <= v <= 999.0:
                        tempo_segs.append((max(0.0, b), v))
            if not tempo_segs:
                v = _float(_attr(t_el, "bpm", "value", "tempo") or (t_el.text.strip() if t_el.text else None))
                if v is not None:
                    if 50000.0 <= v <= 9990000.0:
                        v = v / 10000.0
                    if 5.0 <= v <= 999.0:
                        bpm = v
        if bpm is None:
            v = _float(_attr(root, "tempo", "bpm"))
            if v is not None:
                if 50000.0 <= v <= 9990000.0:
                    v = v / 10000.0
                if 5.0 <= v <= 999.0:
                    bpm = v
        if bpm is None and tempo_segs:
            tempo_segs.sort(key=lambda x: x[0])
            bpm = tempo_segs[0][1]
        if bpm is None:
            mbpm = _float(self.meta.get("BeatsPerMinute"))
            bpm = mbpm if (mbpm is not None and 5.0 <= mbpm <= 999.0) else 120.0

        num, den = 4, 4
        sig_el = _child(root, "timeSignature", "signature", "meter")
        if sig_el is not None:
            txt = (sig_el.text or "").strip()
            if "/" in txt:
                a, b = txt.split("/", 1)
                n_v, d_v = _float(a), _float(b)
                if n_v and d_v:
                    num, den = int(round(n_v)), int(round(d_v))
            else:
                n_v = _float(_field(sig_el, "numerator", "num"))
                d_v = _float(_field(sig_el, "denominator", "den"))
                if n_v:
                    num = int(round(n_v))
                if d_v:
                    den = int(round(d_v))
        else:
            n_v = _float(_attr(root, "timeSignatureNumerator", "numerator", "num") or self.meta.get("SongSignatureNumerator"))
            d_v = _float(_attr(root, "timeSignatureDenominator", "denominator", "den") or self.meta.get("SongSignatureDenominator"))
            if n_v:
                num = int(round(n_v))
            if d_v:
                den = int(round(d_v))
        num = num if 1 <= num <= 64 else 4
        den = den if den in (1, 2, 4, 8, 16, 32) else 4
        return bpm, tempo_segs, num, den

    def _to_seconds(self, val, unit, tempo, file_sr=None):
        u = (unit or "beats").lower()
        if u in ("seconds", "second", "sec", "s"):
            return max(0.0, val)
        if u in ("ticks", "tick"):
            return tempo.seconds(max(0.0, val) / import_logic.PPQ)
        if u in ("samples", "sample", "frames"):
            return max(0.0, val) / float(file_sr or 44100)
        return tempo.seconds(max(0.0, val))

    def _to_beats(self, val, unit, tempo):
        u = (unit or "beats").lower()
        if u in ("ticks", "tick"):
            return max(0.0, val) / import_logic.PPQ
        if u in ("seconds", "second", "sec", "s"):
            target = max(0.0, val)
            lo, hi = 0.0, max(1.0, target * 8.0)
            for _ in range(50):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if tempo.seconds(mid) < target else (lo, mid)
            return 0.5 * (lo + hi)
        return max(0.0, val)

    def _parse_plugins(self, el):
        out, notes = [], []
        containers = _children(el, "effects", "plugins", "inserts", "devices")
        items = []
        for cont in containers:
            items.extend(_children(cont, "effect", "plugin", "insert", "device"))
        items.extend(_children(el, "effect", "plugin"))
        for item in items:
            name = _attr(item, "name", "title") or (item.text.strip() if item.text else "")
            if not name:
                continue
            got, note = _carry_band_plugin(dict(name=name, stock=False, vendor="", bypassed=_bool(_attr(item, "bypassed", "bypass"))))
            if got is not None:
                out.append(got)
            if note:
                notes.append(note)
        return out, notes

    def read(self):
        from hypnomix.project import importer
        from hypnomix.project.importer import Budget

        raw, gz_info = self._read_xml_bytes()
        if raw is None:
            return _fallback_media_model(
                self.bundle, self.source, self.song_name, self.media_dir, reason=str(gz_info),
                bpm=_float(self.meta.get("BeatsPerMinute"), 120.0),
                key=self.meta.get("SongKey"),
            )
        is_gz = bool(gz_info)
        try:
            root = A.parse_xml(raw, max_elements=MAX_XML_ELEMENTS)
        except A.XMLRefused as e:
            raise SystemExit(f"{self.source.name}: projectData XML is refused: {e}") from e
        except ET.ParseError as e:
            return _fallback_media_model(
                self.bundle, self.source, self.song_name, self.media_dir,
                reason=f"legacy projectData XML could not be parsed ({e})",
                bpm=_float(self.meta.get("BeatsPerMinute"), 120.0),
                key=self.meta.get("SongKey"),
            )

        root_tag = _tag_low(root)
        if root_tag not in _VALID_XML_ROOTS:
            return _fallback_media_model(
                self.bundle, self.source, self.song_name, self.media_dir,
                reason=f"legacy projectData has unexpected top XML element <{root.tag}>",
                bpm=_float(self.meta.get("BeatsPerMinute"), 120.0),
                key=self.meta.get("SongKey"),
            )

        bpm, tempo_segs, num, den = self._tempo_and_meter(root)
        pts = importer.tempo_points(bpm, tempo_segs)
        tempo = A.Tempo(bpm, pts)
        song_key = _field(root, "key", "songKey") or self.meta.get("SongKey")
        sr_val = _float(_field(root, "sampleRate", "samplerate") or self.meta.get("SampleRate"))
        rate = int(round(sr_val)) if (sr_val is not None and 8000 <= sr_val <= 384000) else None
        root_unit = (_attr(root, "timeUnit", "unit") or "beats").lower()

        # Media lookup table (`<media><file id="..." path="..."/>` or `<files>` / `<audioFiles>`).
        media_map = {}
        for mcont in _children(root, "media", "files", "audioFiles"):
            for f_el in _children(mcont, "file", "audioFile", "item", "mediaFile"):
                fid = _attr(f_el, "id", "fileId", "ref")
                fpath = _attr(f_el, "path", "file", "filename", "fileName", "src", "name") or (
                    f_el.text.strip() if f_el.text else ""
                )
                if fpath:
                    if fid:
                        media_map[fid] = fpath
                    fname = _attr(f_el, "name")
                    if fname:
                        media_map.setdefault(fname, fpath)

        # Markers
        markers = []
        for mcont in _children(root, "markers", "arrangementMarkers", "locators"):
            for m_el in _children(mcont, "marker", "locator"):
                mname = _attr(m_el, "name", "title") or (m_el.text.strip() if m_el.text else "Marker")
                m_unit = _attr(m_el, "timeUnit", "unit") or root_unit
                pos_s = _float(_field(m_el, "startTime", "positionSec", "timeSec"))
                if pos_s is None:
                    raw_p = _float(_field(m_el, "position", "beat", "start", "time"), 0.0)
                    pos_s = self._to_seconds(raw_p, m_unit, tempo)
                markers.append(dict(name=mname, time=max(0.0, pos_s), end=None))

        # Master strip
        master_volume = 1.0
        master_plugins = []
        m_el = _child(root, "master", "masterTrack")
        if m_el is not None:
            master_volume = _parse_volume(m_el)
            mp, mnotes = self._parse_plugins(m_el)
            master_plugins.extend(mp)
            for mn in mnotes:
                self.not_carried.append(f"Master: {mn}")

        # Tracks
        track_els = []
        for tcont in _children(root, "tracks"):
            track_els.extend(_children(tcont, "track", "audioTrack", "midiTrack", "instrumentTrack", "bus"))
        track_els.extend(_children(root, "track", "audioTrack", "midiTrack", "instrumentTrack"))

        budget = Budget(self.source.name)
        tracks = []
        total_placed = 0
        for idx, t_el in enumerate(track_els, 1):
            budget.add(tracks=1)
            tname = _field(t_el, "name", "title") or f"Track {idx}"
            raw_kind = (_field(t_el, "kind", "type") or _tag_low(t_el)).lower()
            if any(k in raw_kind for k in ("midi", "software", "instrument", "synth")):
                kind = "midi"
            elif "bus" in raw_kind or "aux" in raw_kind:
                kind = "bus"
            else:
                kind = "audio"
            t_unit = (_attr(t_el, "timeUnit", "unit") or root_unit).lower()
            plugs, pnotes = self._parse_plugins(t_el)
            tr = dict(
                name=tname,
                kind=kind,
                key=f"xml{idx}",
                volume=_parse_volume(t_el),
                pan=_parse_pan(t_el),
                muted=_bool(_field(t_el, "muted", "mute"), False),
                solo=_bool(_field(t_el, "solo", "soloed"), False),
                regions=[],
                midi=[],
                sends=[],
                plugins=plugs,
                notes=list(pnotes),
            )

            reg_els = []
            for rcont in _children(t_el, "regions", "clips", "events"):
                rcont_unit = (_attr(rcont, "timeUnit", "unit") or t_unit).lower()
                for r_el in _children(rcont, "region", "clip", "audioRegion", "midiRegion"):
                    reg_els.append((r_el, rcont_unit))
            for r_el in _children(t_el, "region", "clip", "audioRegion", "midiRegion"):
                reg_els.append((r_el, t_unit))

            for r_el, p_unit in reg_els:
                rtag = _tag_low(r_el)
                rtype = (_attr(r_el, "type", "kind") or "").lower()
                r_unit = (_attr(r_el, "timeUnit", "unit") or p_unit).lower()
                rname = _field(r_el, "name", "title") or ""
                rmuted = _bool(_field(r_el, "muted", "mute"), False)

                # Gather MIDI notes if present on this region
                note_els = []
                for ncont in _children(r_el, "notes"):
                    note_els.extend(_children(ncont, "note"))
                note_els.extend(_children(r_el, "note"))
                file_ref = _field(r_el, "fileId", "mediaId", "mediaRef", "file", "filename", "fileName", "path", "src", "audioFile")

                if rtag == "midiregion" or rtype == "midi" or (note_els and not file_ref):
                    n_unit = (_attr(_child(r_el, "notes") or r_el, "timeUnit", "unit") or "beats").lower()
                    notes = []
                    for n_el in note_els:
                        nt = _float(_field(n_el, "time", "start", "beat", "position"), 0.0)
                        nd = _float(_field(n_el, "duration", "length"), 0.25)
                        nk = int(round(_float(_field(n_el, "key", "pitch", "note"), 60.0)))
                        nv = _float(_field(n_el, "velocity", "vel"), 100.0)
                        if 0.0 < nv <= 1.0:
                            nv *= 127.0
                        nb = self._to_beats(nt, n_unit, tempo)
                        nd_b = max(1e-3, self._to_beats(nt + nd, n_unit, tempo) - nb) if n_unit in ("seconds", "second", "sec", "s") else (
                            nd / import_logic.PPQ if n_unit in ("ticks", "tick") else max(1e-3, nd)
                        )
                        if 0 <= nk <= 127:
                            notes.append((max(0.0, nb), nd_b, nk, max(1.0, min(127.0, nv))))
                    if not notes:
                        continue
                    pos_b_raw = _float(_field(r_el, "startBeat", "beat", "positionBeat", "positionBeats"))
                    if pos_b_raw is not None:
                        pos_b = max(0.0, pos_b_raw)
                    else:
                        pos_s_raw = _float(_field(r_el, "startTime", "positionSec", "positionSeconds"))
                        if pos_s_raw is not None:
                            pos_b = self._to_beats(pos_s_raw, "seconds", tempo)
                        else:
                            pos_b = self._to_beats(_float(_field(r_el, "position", "start", "time"), 0.0), r_unit, tempo)
                    dur_b_raw = _float(_field(r_el, "durationBeats", "lengthBeats"))
                    if dur_b_raw is not None:
                        dur_b = max(0.0, dur_b_raw)
                    else:
                        dur_raw = _float(_field(r_el, "duration", "length"))
                        dur_b = (
                            self._to_beats(dur_raw, r_unit, tempo)
                            if dur_raw is not None and dur_raw > 0
                            else max(a + d for a, d, _, _ in notes)
                        )
                    budget.add(regions=1, notes=len(notes))
                    tr["midi"].append(dict(name=rname or tname, position=pos_b, length=dur_b, notes=notes, muted=rmuted))
                    total_placed += 1
                    continue

                if not file_ref:
                    continue
                resolved, refused = self._resolve_media(file_ref, media_map)
                if refused:
                    continue
                if resolved is None:
                    resolved = self.bundle / "Media" / Path(file_ref.replace("\\", "/")).name
                else:
                    resolved = self._preparer.prepare(resolved)
                file_sr, file_dur = None, None
                in_safe_root = _is_inside(resolved, self.bundle) or (
                    self._preparer.media_dir is not None and _is_inside(resolved, self._preparer.media_dir)
                )
                if resolved.is_file() and in_safe_root:
                    try:
                        info = sf.info(str(resolved))
                        file_sr, file_dur = info.samplerate, float(info.duration)
                    except Exception:
                        pass

                # Position
                pos_s = _float(_field(r_el, "startTime", "positionSec", "positionSeconds"))
                if pos_s is not None:
                    pos = max(0.0, pos_s)
                else:
                    pos_b = _float(_field(r_el, "startBeat", "beat", "positionBeat", "positionBeats"))
                    if pos_b is not None:
                        pos = tempo.seconds(max(0.0, pos_b))
                    else:
                        pos_raw = _float(_field(r_el, "position", "start", "time"), 0.0)
                        pos = self._to_seconds(pos_raw, r_unit, tempo, file_sr)

                # Start offset inside file (defaults to seconds)
                off_unit = (_attr(r_el, "contentTimeUnit", "offsetUnit") or "seconds").lower()
                off_samples = _float(_field(r_el, "offsetSamples", "startSample"))
                if off_samples is not None:
                    start_off = max(0.0, off_samples) / float(file_sr or rate or 44100)
                else:
                    off_raw = _float(_field(r_el, "startOffset", "offset", "fileOffset", "playStart", "sourceStart"), 0.0)
                    start_off = self._to_seconds(off_raw, off_unit, tempo, file_sr)

                # Duration
                dur_s = _float(_field(r_el, "durationSec", "lengthSec", "durationSeconds", "lengthSeconds"))
                if dur_s is not None:
                    length = max(0.0, dur_s)
                else:
                    dur_b = _float(_field(r_el, "durationBeats", "lengthBeats"))
                    if dur_b is not None:
                        start_beat = self._to_beats(pos, "seconds", tempo)
                        length = max(0.0, tempo.seconds(start_beat + max(0.0, dur_b)) - pos)
                    else:
                        dur_raw = _float(_field(r_el, "duration", "length"))
                        if dur_raw is not None and dur_raw > 0:
                            if r_unit in ("beats", "beat"):
                                start_beat = self._to_beats(pos, "seconds", tempo)
                                length = max(0.0, tempo.seconds(start_beat + dur_raw) - pos)
                            else:
                                length = self._to_seconds(dur_raw, r_unit, tempo, file_sr)
                        elif file_dur is not None:
                            length = max(0.0, file_dur - start_off)
                        else:
                            length = 0.0

                rgain = _parse_volume(r_el)
                fade_in = max(0.0, _float(_field(r_el, "fadeIn", "fade_in", "fadeInTime"), 0.0))
                fade_out = max(0.0, _float(_field(r_el, "fadeOut", "fade_out", "fadeOutTime"), 0.0))
                budget.add(regions=1)
                tr["regions"].append(dict(
                    name=rname or Path(file_ref.replace("\\", "/")).stem,
                    file=resolved,
                    position=pos,
                    start=start_off,
                    length=length,
                    gain=rgain,
                    muted=rmuted,
                    fade_in=fade_in,
                    fade_out=fade_out,
                ))
                total_placed += 1
            tracks.append(tr)

        tracks = _attach_freeze_files(self.bundle, tracks, self._preparer, budget, self.warn, self.not_carried)
        total_placed = sum(len(t.get("regions") or []) + len(t.get("midi") or []) for t in tracks)

        # Clean fallback when legacy XML is minimal (no tracks or no placed regions) but Output/ or Media/ holds valid audio.
        if total_placed == 0:
            fb_kind, fb_files = _find_fallback_audio(self.bundle)
            if fb_files:
                return _fallback_media_model(
                    self.bundle, self.source, self.song_name, self.media_dir,
                    reason="legacy XML metadata held no decodable arrangement regions",
                    bpm=bpm, num=num, den=den, key=song_key, rate=rate,
                    extra_warnings=self.warn, extra_not_carried=self.not_carried,
                )

        self.not_carried.append(
            "software instruments, automation lanes, and settings of built-in .band effects are not read from legacy "
            "XML projectData (known effects arrive as switched-off stand-ins)"
        )
        fmt_tag = "legacy gzipped-XML (.band)" if is_gz else "legacy XML (.band)"
        model = dict(
            name=self.song_name,
            source=self.source,
            daw=fmt_tag,
            rate=rate,
            bpm=bpm,
            tempo=[],
            tempo_points=pts,
            num=num,
            den=den,
            markers=markers,
            tracks=tracks,
            master_volume=master_volume,
            master_plugins=master_plugins,
            not_carried=self.not_carried,
            warnings=self.warn,
            key=song_key,
            roots=[self.bundle] + ([self._preparer.media_dir] if self._preparer.media_dir is not None else []),
        )
        if self._preparer.owned_dir is not None:
            model["media_dir"] = str(self._preparer.owned_dir)
        return model


# ---------------------------------------------------------------- Zipped .band support (Windows/Mac)
def _zip_safe_parts(member_name):
    """Validate a zip entry path against zip-slip, backslashes, drives, and `__MACOSX` junk."""
    if not member_name or "\\" in member_name or ":" in member_name or "\x00" in member_name:
        return None
    parts = PurePosixPath(member_name.lstrip("/")).parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        return None
    if parts[0] == "__MACOSX":
        return None
    return parts


# what a damaged zip member raises while it unpacks: a broken deflate stream (zlib.error), a failed CRC check
# (BadZipFile), a stream cut short (EOFError), a method or encryption zipfile cannot read
ZIP_MEMBER_ERRORS = (zlib.error, zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError)


def is_zip_band(path):
    """True when regular zip file `path` holds a .band package (`Alternatives/*/ProjectData` or `projectData`)."""
    p = Path(path)
    low_name = p.name.lower()
    hint_band = low_name.endswith(".band") or low_name.endswith(".band.zip")
    try:
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
    except (zipfile.BadZipFile, OSError):
        return False
    for raw in names:
        parts = _zip_safe_parts(raw)
        if not parts:
            continue
        low = [x.lower() for x in parts]
        in_band_dir = len(low) >= 2 and low[0].endswith(".band")
        if in_band_dir:
            if len(low) == 2 and low[1] == "projectdata":
                return True
            if len(low) >= 4 and low[1] == "alternatives" and low[-1] == "projectdata":
                return True
        elif hint_band:
            if len(low) == 1 and low[0] == "projectdata":
                return True
            if len(low) >= 3 and low[0] == "alternatives" and low[-1] == "projectdata":
                return True
    return False


def _unpack_zip_band(zip_path, media_dir):
    """Safely extract a zipped .band archive into `media_dir/_unpacked` with size, ratio, symlink, and zip-slip guards."""
    owned = None
    if media_dir is None:
        owned = Path(tempfile.mkdtemp(prefix="hypnomix-band-zip-"))
        media_dir = owned
    dest_root = Path(media_dir) / "_unpacked"
    dest_root.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_root.resolve()
    try:
        free = shutil.disk_usage(dest_root).free
    except OSError:
        free = MAX_ZIP_TOTAL
    total_budget = min(MAX_ZIP_TOTAL, int(free * 0.4))
    unpacked, packed, entries = 0, 0, 0
    damaged = []
    max_entries = 2000
    try:
        with zipfile.ZipFile(zip_path) as z:
            infolist = z.infolist()
            if len(infolist) > max_entries:
                raise SystemExit(f"{zip_path.name}: archive has too many entries (limit {max_entries})")
            for info in infolist:
                if info.is_dir():
                    continue
                entries += 1
                if entries > max_entries:
                    raise SystemExit(f"{zip_path.name}: archive has too many entries (limit {max_entries})")
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    continue                                  # never extract symlinks from a zip
                parts = _zip_safe_parts(info.filename)
                if parts is None:
                    continue
                target = dest_root.joinpath(*parts)
                if not _is_inside(target, dest_resolved):
                    continue
                if info.file_size > MAX_ZIP_FILE:
                    raise SystemExit(f"{zip_path.name}: archive member {parts[-1]!r} exceeds size limit")
                if info.file_size > ZIP_RATIO_FLOOR and info.file_size > MAX_ZIP_RATIO * max(1, info.compress_size):
                    raise SystemExit(f"{zip_path.name}: archive member {parts[-1]!r} exceeds compression ratio limit")
                if unpacked + info.file_size > total_budget:
                    raise SystemExit(f"{zip_path.name}: archive unpacks past the disk space limit")
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                try:
                    with z.open(info) as src, open(target, "wb") as out:
                        while True:
                            blk = src.read(1 << 20)
                            if not blk:
                                break
                            written += len(blk)
                            if written > info.file_size or written > MAX_ZIP_FILE or unpacked + written > total_budget:
                                raise SystemExit(f"{zip_path.name}: archive member {parts[-1]!r} unpacked past its "
                                                 f"declared size")
                            out.write(blk)
                except ZIP_MEMBER_ERRORS as e:                # one damaged member: left out (and said), the rest unpack
                    target.unlink(missing_ok=True)
                    damaged.append(f"{'/'.join(parts)} is damaged inside the zip ({type(e).__name__}); left out")
                    continue
                unpacked += written
                packed += info.compress_size
                if unpacked > ZIP_RATIO_FLOOR and unpacked > MAX_ZIP_RATIO * max(1, packed):
                    raise SystemExit(f"{zip_path.name}: archive exceeds total compression ratio limit")
    except zipfile.BadZipFile as e:
        if owned is not None:
            shutil.rmtree(owned, ignore_errors=True)
        raise SystemExit(f"{zip_path.name}: not a valid zipped .band archive ({e})") from e
    except BaseException:
        if owned is not None:
            shutil.rmtree(owned, ignore_errors=True)
        raise

    top = [p for p in dest_root.iterdir() if p.name != "__MACOSX"]
    bundle_dir = top[0] if (len(top) == 1 and top[0].is_dir()) else dest_root
    return bundle_dir, media_dir, owned, damaged


# ---------------------------------------------------------------- Entry point & variant dispatch
def _find_root_project_data(bundle_dir):
    """Locate root-level `ProjectData` or `projectData` (case-insensitively) inside `bundle_dir`, or None."""
    try:
        for entry in sorted(bundle_dir.iterdir(), key=lambda p: p.name):
            if entry.is_file() and entry.name.lower() == "projectdata":
                return entry
    except OSError:
        return None
    return None


def _peek_head(path, n=32):
    try:
        with open(path, "rb") as fh:
            return fh.read(n)
    except OSError:
        return b""


def read(path, media_dir=None):
    """Read a .band directory package or zipped .band archive into the shared importer model."""
    src = Path(path).expanduser().resolve()
    song_name = _bundle_stem(src)
    owned_zip_dir = None
    damaged = []

    def finish(model):
        if owned_zip_dir is not None:
            model["media_dir"] = str(owned_zip_dir)
        if damaged and isinstance(model, dict):       # members of a zipped .band that would not unpack
            model.setdefault("not_carried", []).extend(damaged)
        return model

    if src.is_file():
        if not zipfile.is_zipfile(src):
            raise SystemExit(f"{src.name}: a .band project is a folder (package) or zipped .band archive")
        bundle_dir, media_dir, owned_zip_dir, damaged = _unpack_zip_band(src, media_dir)
    elif src.is_dir():
        bundle_dir = src
    else:
        raise SystemExit(f"{src.name}: a .band project is a folder (package) or zipped .band archive")

    try:
        # Variant 1: Modern macOS .band (`Alternatives/NNN/ProjectData`).
        alts_dir = bundle_dir / "Alternatives"
        if alts_dir.is_dir():
            alt_pds = sorted(
                (p / "ProjectData" for p in alts_dir.glob("*") if (p / "ProjectData").is_file()),
                key=lambda p: p.parent.name,
            )
            if alt_pds:
                alt = import_logic.pick_alternative(bundle_dir)
                pd = alt / "ProjectData"
                head = _peek_head(pd)
                if head[:4] == import_logic.MAGIC:
                    model = BandBinaryReader(
                        bundle_dir, project_data=pd, meta_path=alt / "MetaData.plist",
                        media_dir=media_dir, source=src, song_name=song_name,
                    ).read()
                    return finish(model)
                if head[:2] == b"\x1f\x8b" or head.lstrip().startswith(b"<"):
                    model = BandXmlReader(
                        bundle_dir, pd, media_dir=media_dir, source=src, song_name=song_name
                    ).read()
                    return finish(model)
                raise SystemExit(
                    f"{src.name}: Alternatives/{alt.name}/ProjectData is damaged or in an unsupported format"
                )

        # Variant 2 (root-level binary) & Variant 3 (legacy XML / gzipped-XML).
        root_pd = _find_root_project_data(bundle_dir)
        if root_pd is not None:
            head = _peek_head(root_pd)
            if head[:4] == import_logic.MAGIC:
                model = BandBinaryReader(
                    bundle_dir, project_data=root_pd, meta_path=bundle_dir / "MetaData.plist",
                    media_dir=media_dir, source=src, song_name=song_name,
                ).read()
                return finish(model)
            if head[:2] == b"\x1f\x8b" or head.lstrip().startswith(b"<"):
                model = BandXmlReader(
                    bundle_dir, root_pd, media_dir=media_dir, source=src, song_name=song_name
                ).read()
                return finish(model)
            # Corrupted non-binary / non-XML projectData: fall back only if valid Output/ or Media/ audio exists.
            meta = _load_meta_plist(bundle_dir)
            model = _fallback_media_model(
                bundle_dir, src, song_name, media_dir,
                reason="projectData is unreadable or in an unrecognized format",
                bpm=_float(meta.get("BeatsPerMinute"), 120.0),
                key=meta.get("SongKey"),
            )
            return finish(model)

        # Neither Alternatives/*/ProjectData nor root projectData found.
        raise SystemExit(
            f"{src.name}: not a readable .band project (no Alternatives/*/ProjectData or root projectData found)"
        )
    except BaseException:
        if owned_zip_dir is not None:
            shutil.rmtree(owned_zip_dir, ignore_errors=True)
        raise
