"""The sound of a shared song: the open song's audible parts, as files a bandmate's phone can play.

"Share & Mobile Collab" makes a link (daw_collab_bridge). This module makes what is heard behind it:

  1. `read_plan` asks the engine which tracks are heard and how they reach the Master.
  2. The engine itself renders them, one by one, with the same tool as Export Audio (`stems_export`, after the track's
     effects, fader and pan). There is no second renderer here. That tool leaves the song as it is: nothing is soloed,
     nothing is marked as changed, and it refuses to start while the song plays, so it never stops anybody.
  3. `_write_parts` turns the engine's WAV files into the shared ones: all the same length, all starting at the start of
     the song, one common volume for all of them (so the balance stays and the sum does not distort).

The shared files are 16-bit FLAC, written by the sound library the app already has (soundfile), so no ffmpeg is needed.
iPhone and Android browsers play it, it is about half the size of a WAV, and unlike MP3 it adds no silence at the start:
a take recorded over it lands where it was played.

A phone unpacks every part into memory (4 bytes a sample, whatever the file format), so `choose_parts` keeps the total
under MAX_PHONE_BYTES: first the parts become mono, then the quietest ones are put together in "Other parts".

Everything lives in a private folder of the app's own data and is removed with the session, when the app closes, or, after
a crash, at the next start. Paths stay in here and in the bridge: `public` has none.
"""

from __future__ import annotations

import logging
import math
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

MAX_PARTS = 16                             # more faders than this don't fit a phone (the collab site takes 30)
MAX_PHONE_BYTES = 512 * 1024 * 1024        # all parts together, unpacked in the phone's memory
MAX_SONG_SEC = 20 * 60.0
TAIL_SEC = 2.0                             # so the last note can ring out
PHONE_RATE = 48000                         # the phone page plays at this rate, whatever the file has
TARGET_PEAK = 10 ** (-1.0 / 20.0)          # all parts together peak here
MAX_BOOST = 10 ** (12.0 / 20.0)
MONO_BELOW = 1e-3                          # left and right differ by less than -60 dB of the peak: one channel is enough
SILENT_BELOW = 1e-5                        # -100 dBFS
STALL_SEC = 300.0                          # no progress for this long: the engine is stuck
WAIT_FOR_STOP_SEC = 15 * 60.0
KEEP_SEC = 10 * 60.0                       # finished parts wait this long for a second try at their link
POLL_SEC = 0.3
OTHER_PARTS = "Other parts"
OTHER_COLOR = "#8a93a3"
BLOCK = 65536
FOLDER = "collab_audio"

EMPTY_SONG = "There is nothing to hear in this song yet: its timeline is empty, or every track is muted."
NO_ENGINE = "The sound could not be prepared, because no song is open in the audio engine."
LOST_ENGINE = "The sound could not be prepared: the audio engine stopped answering."

_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_PORT_RE = re.compile(r"(?:[^:]*:)?(.+)/audio_in (\d+)")

Tool = Callable[..., dict]                 # tool(name, arguments, timeout) -> the engine's data, or raises


class AudioError(RuntimeError):
    """The parts could not be made. Its message is plain words, safe to show."""


class EngineLost(AudioError):
    """The engine did not answer at all (an engine that says no raises RuntimeError with its reason)."""


class _Cancelled(Exception):
    pass


# ---------------------------------------------------------------------------
# Which tracks are heard, and how
# ---------------------------------------------------------------------------

def _num(value: Any, default: float = 0.0) -> float:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if ok else default


def _destinations(io: dict[str, Any]) -> tuple[set[str], bool]:
    """The names a route's sound goes to ("" for the computer's own outputs), and whether it goes straight, left to left
    and right to right."""
    names, straight = set(), True
    outputs = io.get("outputs") if isinstance(io.get("outputs"), list) else []
    for i, ports in enumerate(outputs):
        for port in ports if isinstance(ports, list) else []:
            m = _PORT_RE.fullmatch(str(port))
            names.add(m.group(1) if m else "")
            straight = straight and bool(m) and int(m.group(2)) == i + 1
    return names, straight and len(outputs) == 2


def _is_plain(info: dict[str, Any]) -> bool:
    """A bus that only adds its tracks up: no effects, sends, automation or pan of its own. Its fader is all it does."""
    automation = info.get("automation") if isinstance(info.get("automation"), dict) else {}
    moves = any(isinstance(a, dict) and a.get("has_events") for a in automation.values())
    pan = info.get("pan") if isinstance(info.get("pan"), dict) else {}
    effects = any(isinstance(p, dict) and p.get("enabled", p.get("active", True)) for p in info.get("plugins") or [])
    return not (moves or effects or info.get("sends")) and abs(_num(pan.get("position"), 0.5) - 0.5) < 1e-3


def mentions(names: list[str]) -> str:
    quoted = [f"“{n}”" for n in names[:4]]
    if len(names) > 4:
        quoted.append(f"{len(names) - 4} more")
    return quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " and " + quoted[-1]


def read_plan(tool: Tool) -> dict[str, Any]:
    """{"routes": [{"id", "name", "gain"}], "end": last sample, "rate", "session", "notes", "looks"}: what to render.

    A part is a track (or bus) that goes to the Master. A bus that only groups tracks is replaced by those tracks with
    its fader applied, so they stay separate; a bus with effects on it stays one part, because the effects belong to the
    group. So the parts together are the song as it sounds, without the effects on the Master."""
    session = tool("session_get_info", {}, 20.0)
    routes: dict[str, dict[str, Any]] = {}
    for t in (tool("tracks_list", {"includeHidden": False}, 20.0).get("tracks") or []):
        if isinstance(t, dict) and t.get("id") is not None:
            rid = str(t["id"])
            routes[rid] = {"id": rid, "name": _CTRL_RE.sub(" ", str(t.get("name") or "")).strip() or "Track",
                           "bus": "track" not in str(t.get("type") or "")}
    master = next((r["name"] for r in routes.values() if r["bus"] and r["name"].lower() == "master"), "Master")
    heard = [r for r in routes.values() if not (r["bus"] and r["name"] in (master, "Monitor"))]
    end = 0
    for r in heard:
        r["info"] = tool("track_get_info", {"id": r["id"]}, 20.0)
        try:
            r["to"], r["straight"] = _destinations(tool("track_get_io", {"track_id": r["id"]}, 20.0))
        except RuntimeError:                                 # an older engine: take it that everything goes to the Master
            r["to"], r["straight"] = {master}, True
        r["empty"] = False
        if not r["bus"]:
            r["regions"] = tool("track_get_regions", {"id": r["id"]}, 20.0).get("regions") or []
            regions = [g for g in r["regions"] if isinstance(g, dict) and not g.get("muted")]
            r["empty"] = not regions
            if regions and not r["info"].get("mute"):
                end = max(end, int(max(_num(g.get("endSample")) for g in regions)))
    by_name = {r["name"]: r for r in heard}
    soloed = any(r["info"].get("solo") for r in heard)
    send_targets = {str(s.get("targetRouteId")) for r in heard for s in r["info"].get("sends") or [] if isinstance(s, dict)}

    def into_solo(r: dict[str, Any], seen: frozenset = frozenset()) -> bool:
        return any(n in by_name and n not in seen
                   and (by_name[n]["info"].get("solo") or into_solo(by_name[n], seen | {n})) for n in r["to"])

    def unheard(r: dict[str, Any]) -> bool:
        info = r["info"]
        if info.get("mute") or r["empty"]:
            return True
        return bool(soloed and not r["bus"] and not info.get("solo") and not info.get("soloIsolate")
                    and not info.get("sends") and not into_solo(r))

    out: list[dict[str, Any]] = []
    grouped: list[str] = []

    def add(r: dict[str, Any], gain: float, seen: frozenset) -> None:
        if unheard(r):
            return
        if r["bus"]:
            feeders = [f for f in heard if r["name"] in f["to"]]
            apart = (feeders and r["name"] not in seen and r["id"] not in send_targets and _is_plain(r["info"])
                     and all(f["to"] == {r["name"]} and f["straight"] for f in feeders))
            if apart:
                fader = r["info"].get("fader") if isinstance(r["info"].get("fader"), dict) else {}
                level = 10 ** (_num(fader.get("db")) / 20.0)
                for f in feeders:
                    add(f, gain * level, seen | {r["name"]})
                return
            if feeders and not all(f["bus"] or f["empty"] for f in feeders):
                grouped.append(r["name"])
        if not any(p["id"] == r["id"] for p in out):
            out.append({"id": r["id"], "name": r["name"], "gain": gain})

    for r in heard:
        if master in r["to"] or "" in r["to"]:
            add(r, 1.0, frozenset())
    order = {rid: i for i, rid in enumerate(routes)}
    out.sort(key=lambda p: order[p["id"]])

    notes = []
    if soloed:
        notes.append("Something is soloed, so only that is shared.")
    if grouped:
        notes.append(f"{mentions(grouped)} {'is one part' if len(grouped) == 1 else 'are one part each'}, "
                     "because the tracks in there share effects.")
    rate = int(_num(session.get("sampleRate"), PHONE_RATE))
    if end > MAX_SONG_SEC * rate:
        end = int(MAX_SONG_SEC * rate)
        notes.append(f"Only the first {int(MAX_SONG_SEC // 60)} minutes are shared.")
    return {"routes": out if end else [], "end": end, "rate": rate, "session": str(session.get("sessionName") or ""),
            "notes": notes, "looks": [(r["id"], r["info"], sorted(r["to"]), r.get("regions")) for r in heard]}


# ---------------------------------------------------------------------------
# What fits a phone
# ---------------------------------------------------------------------------

def choose_parts(parts: list[dict[str, Any]], seconds: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """(shared one by one, put together as "Other parts", everything in mono?). `parts` have "rms" and "mono".
    The loudest parts stay separate, in the song's order."""
    channel = seconds * PHONE_RATE * 4.0

    def fits(keep: int, mono: bool) -> bool:
        kept = loudest[:keep]
        size = sum(1 if mono or p["mono"] else 2 for p in kept)
        if keep < len(parts):
            size += 1 if mono or all(p["mono"] for p in loudest[keep:]) else 2
        return size * channel <= MAX_PHONE_BYTES

    loudest = sorted(parts, key=lambda p: -p["rms"])
    keep = len(parts) if len(parts) <= MAX_PARTS else MAX_PARTS - 1
    mono = not fits(keep, False)
    while mono and keep > 0 and not fits(keep, True):
        keep -= 1 if keep < len(parts) else 2                # the first step also needs room for "Other parts"
    kept = {id(p) for p in loudest[:max(0, keep)]}
    return [p for p in parts if id(p) in kept], [p for p in parts if id(p) not in kept], mono


# ---------------------------------------------------------------------------
# The files
# ---------------------------------------------------------------------------

def _blocks(sf: Any, np: Any, path: Path, frames: int) -> Any:
    """The file as stereo blocks, exactly `frames` long whatever the engine wrote."""
    left = frames
    with sf.SoundFile(str(path)) as f:
        while left > 0:
            n = min(BLOCK, left)
            x = f.read(n, dtype="float32", always_2d=True)
            x = np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x[:, :2]
            if len(x) < n:
                x = np.concatenate([x, np.zeros((n - len(x), 2), dtype="float32")])
            yield np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
            left -= n


def _measure(path: Path, frames: int, gain: float) -> dict[str, Any]:
    import numpy as np
    import soundfile as sf
    peak = differ = energy = 0.0
    for x in _blocks(sf, np, path, frames):
        peak = max(peak, float(np.max(np.abs(x))))
        differ = max(differ, float(np.max(np.abs(x[:, 0] - x[:, 1]))))
        energy += float(np.sum(np.square(x, dtype="float64")))
    return {"peak": peak * gain, "rms": gain * math.sqrt(energy / max(1, 2 * frames)), "mono": differ <= peak * MONO_BELOW}


def _add_up(files: list[tuple[Path, float]], out: Path, frames: int, rate: int, check: Callable[[], None]) -> None:
    """One float WAV with all the files added together. A few at a time: a program may only open so many."""
    import numpy as np
    import soundfile as sf
    n = 0
    while len(files) > 24:
        n += 1
        partial = out.with_name(f"{out.stem}-{n}.wav")
        _add_up(files[:24], partial, frames, rate, check)
        files = [(partial, 1.0)] + files[24:]
    readers = [(_blocks(sf, np, p, frames), g) for p, g in files]
    try:
        with sf.SoundFile(str(out), "w", samplerate=rate, channels=2, format="WAV", subtype="FLOAT") as w:
            for _ in range(0, frames, BLOCK):
                check()
                w.write(sum(next(r) * g for r, g in readers))
    finally:
        for r, _ in readers:
            r.close()


def _write_parts(parts: list[dict[str, Any]], folder: Path, frames: int, rate: int, check: Callable[[], None],
                 step: Callable[[int, int], None]) -> tuple[list[dict[str, Any]], list[str]]:
    """The engine's WAVs (each part's "wav") -> the shared files. Returns (what is shared, notes)."""
    import numpy as np
    import soundfile as sf
    kept, rest, mono = choose_parts(parts, frames / float(rate))
    notes = []
    work = parts[0]["wav"].parent
    if rest:
        other = work / "other.wav"
        _add_up([(p["wav"], p["gain"]) for p in rest], other, frames, rate, check)
        name = OTHER_PARTS if kept else "Song"
        kept = kept + [{"name": name, "color": OTHER_COLOR, "wav": other, "gain": 1.0,
                        "mono": all(p["mono"] for p in rest)}]
        notes.append(f"{mentions([p['name'] for p in rest])} {'is' if len(rest) == 1 else 'are'} together in "
                     f"“{name}”, because a phone can't hold more separate parts of this song.")
    if mono and not all(p["mono"] for p in kept):
        notes.append("The parts are in mono, so the whole song fits in a phone's memory.")
    peak = 0.0
    readers = [(_blocks(sf, np, p["wav"], frames), p["gain"]) for p in kept]
    try:
        for _ in range(0, frames, BLOCK):
            check()
            peak = max(peak, float(np.max(np.abs(sum(next(r) * g for r, g in readers)))))
    finally:
        for r, _ in readers:
            r.close()
    level = min(MAX_BOOST, TARGET_PEAK / peak) if peak > 0 else 1.0
    kind, ext = ("FLAC", "flac") if sf.check_format("FLAC", "PCM_16") else ("WAV", "wav")
    out = []
    for i, p in enumerate(kept):
        step(i, len(kept))
        one = mono or p["mono"]
        path = folder / f"part_{i + 1:02d}.{ext}"
        with sf.SoundFile(str(path), "w", samplerate=rate, channels=1 if one else 2, format=kind, subtype="PCM_16") as w:
            for x in _blocks(sf, np, p["wav"], frames):
                check()
                x = np.clip(x * (p["gain"] * level), -1.0, 1.0)
                w.write(x.mean(axis=1) if one else x)
        out.append({"name": p["name"], "color": p.get("color") or "", "path": str(path), "durationSec": frames / float(rate)})
    return out, notes


# ---------------------------------------------------------------------------
# The jobs
# ---------------------------------------------------------------------------

def _private_folder(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(path, 0o700)
    return path


class SongAudio:
    """Prepares the parts in the background, one song at a time, and looks after their files."""

    def __init__(self, state_dir: Path) -> None:
        self.root = state_dir / FOLDER
        self.mine = self.root / f"{os.getpid()}-{secrets.token_hex(4)}"
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._remove_later: set[Path] = set()
        self._remove_leftovers()

    # -- files -----------------------------------------------------------------

    def _remove_leftovers(self) -> None:
        """What an app that crashed left behind. Another copy that is still open keeps its files."""
        try:
            old = [d for d in self.root.iterdir() if d.is_dir()]
        except OSError:
            return
        from hypnomix.app.engine_addon import _pid_alive
        for d in old:
            pid = d.name.split("-")[0]
            if pid.isdigit() and int(pid) != os.getpid() and not _pid_alive(int(pid)):
                shutil.rmtree(d, ignore_errors=True)

    def remove(self, folder: Path | None) -> None:
        """Remove a session's or a job's folder. On Windows a file a phone is still loading can't go: tried again later."""
        with self._lock:
            if folder is not None:
                self._remove_later.add(folder)
            for d in list(self._remove_later):
                shutil.rmtree(d, ignore_errors=True)
                if not d.exists():
                    self._remove_later.discard(d)

    def close(self) -> None:
        """The app is quitting."""
        with self._lock:
            jobs = list(self._jobs.values())
            for job in jobs:
                job["stop"].set()
        for job in jobs:
            thread = job["thread"]
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=3.0)
        with self._lock:
            self._jobs.clear()
        self.remove(self.mine)

    # -- jobs --------------------------------------------------------------------

    def start(self, tool: Tool | None, colors: Any = None, edits: Any = None) -> dict[str, Any]:
        """Begin, or join what is already there for this song as it is now. `colors` is {track id: "#rrggbb"}."""
        now = time.monotonic()
        with self._lock:
            waiting = next((j for j in self._jobs.values() if j["state"] == "done" and edits is not None and j["edits"] == edits
                            and now - j["at"] < KEEP_SEC), None)
        looks = None
        if waiting and tool:
            try:                                             # `edits` misses what another program changed in the engine
                looks = read_plan(tool)
            except (RuntimeError, OSError, ValueError):
                pass
        with self._lock:
            for jid, job in list(self._jobs.items()):
                if job["state"] == "running" and not job["stop"].is_set():
                    return self.public(jid)
                if job is waiting and looks is not None and job["plan"] == looks:
                    return self.public(jid)
            for jid, job in list(self._jobs.items()):        # one that was cancelled cleans up after itself
                if job["state"] != "running":
                    self._forget(jid)
            jid = secrets.token_hex(8)
            colors = colors if isinstance(colors, dict) else {}
            job = {
                "id": jid, "state": "running", "phase": "preparing", "message": "Preparing the parts…", "progress": 0.0,
                "parts": [], "notes": [], "error": "", "edits": edits, "at": now, "stop": threading.Event(),
                "thread": None, "folder": self.mine / jid, "plan": None,
                "colors": {str(k): v for k, v in list(colors.items())[:1000] if isinstance(v, str) and _COLOR_RE.fullmatch(v)},
            }
            self._jobs[jid] = job
            job["thread"] = threading.Thread(target=self._run, args=(job, tool), name="hx-collab-audio", daemon=True)
            job["thread"].start()
            return self.public(jid)

    def public(self, job_id: str) -> dict[str, Any] | None:
        """What the panel may see: no folders."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            out = {k: job[k] for k in ("id", "state", "phase", "message", "error")}
            out.update(progress=round(job["progress"], 3), notes=list(job["notes"]),
                       parts=[{"name": p["name"], "color": p["color"]} for p in job["parts"]])
            return out

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        """Stop. The track the engine is on is finished first (it has no way to stop one), behind the scenes."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job["stop"].set()
                if job["state"] == "running":
                    job.update(phase="cancelled", message="")
            return self.public(job_id)

    def finished(self, job_id: str) -> dict[str, Any]:
        """The finished job (its folder and parts), for making the link. It stays here until `hand_over`."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job["state"] != "done":
                raise AudioError("The parts for this link are not ready any more. Make the link again.")
            job["stop"].clear()
            return job

    def progress(self, job_id: str, message: str, progress: float) -> None:
        """Making the link has news too (the upload): the panel reads it from the same place."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job.update(phase="uploading", message=message, progress=progress)

    def hand_over(self, job_id: str) -> None:
        """The session looks after the folder from here on."""
        with self._lock:
            self._jobs.pop(job_id, None)

    def _forget(self, job_id: str) -> None:
        job = self._jobs.pop(job_id, None)
        if job:
            self.remove(job["folder"])

    def _run(self, job: dict[str, Any], tool: Tool | None) -> None:
        state, error = "done", ""
        try:
            if tool is None:
                raise AudioError(NO_ENGINE)
            parts, notes = self._render(job, tool)
            with self._lock:
                job.update(parts=parts, notes=notes)
        except _Cancelled:
            state = "cancelled"
        except AudioError as exc:
            state, error = "failed", str(exc)
        except OSError:
            log.exception("collab audio")                    # the details name folders: log only
            state, error = "failed", "The parts could not be saved. Check this computer's free disk space."
        except Exception:                                    # noqa: BLE001 - the engine said no, or its files can't be read
            log.exception("collab audio")
            state, error = "failed", LOST_ENGINE
        with self._lock:
            if job["stop"].is_set():
                state = "cancelled"
            job.update(state=state, error=error, message="", phase=state, at=time.monotonic(), thread=None)
            if state == "done":
                job["progress"] = 1.0
            else:
                job["parts"] = []
                self.remove(job["folder"])

    def _render(self, job: dict[str, Any], tool: Tool) -> tuple[list[dict[str, Any]], list[str]]:
        stop = job["stop"]

        def check() -> None:
            if stop.is_set():
                raise _Cancelled

        def say(message: str, progress: float) -> None:
            with self._lock:
                if not stop.is_set():
                    job.update(message=message, progress=max(job["progress"], min(1.0, progress)))

        plan = job["plan"] = read_plan(tool)
        check()
        routes, notes = plan["routes"], list(plan["notes"])
        if not routes:
            return [], [EMPTY_SONG]
        rate = plan["rate"] if plan["rate"] in (44100, 48000) else PHONE_RATE
        end = plan["end"] + int(TAIL_SEC * plan["rate"])
        frames = int(round(end * rate / float(plan["rate"])))
        _private_folder(self.root)
        _private_folder(self.mine)
        folder = _private_folder(job["folder"])
        work = _private_folder(folder / "work")
        needed = (len(routes) + 3) * frames * 8 + 200 * 1024 * 1024
        if shutil.disk_usage(str(work)).free < needed:
            raise AudioError(f"This computer needs about {needed / 1e9:.1f} GB of free disk space to prepare the parts.")

        parts, failed = [], []
        for i, r in enumerate(routes):
            def told(p: float, i: int = i, r: dict[str, Any] = r) -> None:
                say(f"Preparing “{r['name']}” ({i + 1} of {len(routes)})", 0.9 * (i + p) / len(routes))
            told(0.0)
            args = {"tracks": [r["id"]], "tap": "post_fader", "folder": str(work), "name_pattern": f"render_{i + 1}",
                    "bit_depth": 32, "start_samples": 0, "end_samples": end}
            if rate != plan["rate"]:
                args["sample_rate"] = rate
            wav = self._bounce(tool, args, stop, told, lambda why: say(why, 0.0))
            check()
            if wav is None:
                failed.append(r["name"])
                continue
            try:
                heard = _measure(wav, frames, r["gain"])
            except RuntimeError:                             # not a sound file after all
                log.exception("collab audio: unreadable render")
                failed.append(r["name"])
                continue
            if heard["peak"] < SILENT_BELOW:
                wav.unlink()
                continue
            parts.append({"name": r["name"][:80], "color": job["colors"].get(r["id"], ""), "wav": wav, "gain": r["gain"], **heard})
        now = tool("session_get_info", {}, 20.0)
        if str(now.get("sessionName") or "") != plan["session"]:
            raise AudioError("Another song was opened while the parts were being prepared. Make the link again.")
        if failed:
            if not parts:
                raise AudioError(f"The audio engine could not render {mentions(failed)}.")
            notes.append(f"Left out, because the audio engine could not render it: {mentions(failed)}.")
        if not parts:
            return [], [EMPTY_SONG]
        shared, more = _write_parts(parts, folder, frames, rate, check,
                                    lambda k, n: say("Making the parts small enough for a phone", 0.9 + 0.1 * k / n))
        shutil.rmtree(work, ignore_errors=True)
        return shared, notes + more

    @staticmethod
    def _bounce(tool: Tool, args: dict[str, Any], stop: threading.Event, told: Callable[[float], None],
                waiting: Callable[[str], None]) -> Path | None:
        """One track through the engine's own export. Its WAV, or None when the engine could not make it."""
        t0 = time.monotonic()
        while True:
            try:
                r = tool("stems_export", args, 45.0)
                break
            except EngineLost:
                raise
            except RuntimeError as exc:
                why = str(exc).lower()
                playing = "stop the transport" in why
                if not playing and not any(w in why for w in ("running", "already", "busy")):
                    log.warning("collab audio: a track was refused (%s)", exc)
                    return None
                if time.monotonic() - t0 > WAIT_FOR_STOP_SEC:
                    raise AudioError("The parts can only be prepared while the song is stopped. Stop it and try again.") from None
                # the song plays or records: never stop it for this
                waiting("Waiting for the song to stop playing" if playing else "Waiting for another export to finish")
                if stop.wait(1.0):
                    raise _Cancelled from None
        jid = r.get("jobId") or r.get("job_id")
        last, moved, misses = -1.0, time.monotonic(), 0
        while r.get("state") == "running":
            time.sleep(POLL_SEC)                             # not stop.wait: its file is only ours to delete once it is done
            try:
                r = tool("export_status", {"job_id": jid} if jid else {}, 20.0)
                misses = 0
            except RuntimeError:
                misses += 1
                if misses >= 6:
                    raise
                continue
            jobs = r.get("jobs")
            if isinstance(jobs, list):
                r = next((j for j in jobs if isinstance(j, dict) and jid in (j.get("jobId"), j.get("job_id"))), {})
            p = _num(r.get("progress"))
            if p != last:
                last, moved = p, time.monotonic()
                told(min(1.0, max(0.0, p)))
            elif time.monotonic() - moved > STALL_SEC:
                raise AudioError(LOST_ENGINE)
        stem = next((s for s in r.get("stems") or [] if isinstance(s, dict)), {})
        path = Path(str(stem.get("path") or ""))
        done = r.get("state") == "done" and stem.get("state") in (None, "done") and path.is_file()
        if not done or path.resolve().parent != Path(args["folder"]).resolve():
            log.warning("collab audio: a track was not rendered (%s)", r.get("error") or r.get("state"))
            return None
        return path
