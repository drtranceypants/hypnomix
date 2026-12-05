"""takefiles: which file is the take. The one rule `hear` and `land` share, so they can never disagree about it.

    choose(folder, entries) -> TakeFiles
        `entries` are the file records of ONE take in a tool's manifest.json ({"name", "kind", "detail"}), or the loose files
        of a folder (entries_of_folder). The take is:
          mids      every MIDI file of the take (played, or landed, as notes)
          audio     its rendered audio, as the tool wrote it. For a stack that is the SUM of the voices, never voice 1: a
                    single-voice file (a tool marks it with detail.voice, or its name ends -voiceNN) is left out when the
                    take also has a file that is not a single voice. A take whose files are all single voices keeps them all.
                    An impulse response (a file ending -ir.wav) is not a part, and a sketch rendering is not rendered audio.
          sketches  the take's own sketch renderings (a file whose name says "sketch"); they are used only when nothing else is
                    left, or when the person asks for them
          left_out  [(name, why)] for what was not chosen, so a report can say so

Which bar a note belongs to is the foundation's rule, in hypnomix.create.notes (bar_of, last_bar, in_bars): a downbeat played a
hair early is in its own bar. hear and land both use it; there is no second copy of it here.
"""
from pathlib import Path

MIDI_EXT = (".mid", ".midi")
AUDIO_EXT = (".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg")


def is_sketch(name):
    return "sketch" in str(name).lower()


def is_impulse_response(name):
    return str(name).lower().endswith("-ir.wav")


def kind_of(path):
    """"mid" or "wav": by the extension, else by what the file starts with."""
    ext = Path(path).suffix.lower()
    if ext in MIDI_EXT:
        return "mid"
    if ext in AUDIO_EXT:
        return "wav"
    try:
        with open(path, "rb") as fh:
            return "mid" if fh.read(4) == b"MThd" else "wav"
    except OSError:
        return "wav"


def is_single_voice(entry):
    """A file that holds ONE voice of a stack: the tool marks it (detail.voice), or its name ends -voiceNN."""
    import re
    if "voice" in (entry.get("detail") or {}):
        return True
    return re.search(r"-voice\d+\.[a-z0-9]+$", str(entry.get("name", "")).lower()) is not None


class TakeFiles:
    """The result of choose(): lists of manifest entries (dicts), in the order they were given."""

    def __init__(self):
        self.mids, self.audio, self.sketches, self.left_out = [], [], [], []

    def only_sketch(self):
        """True when the take has nothing but its sketch rendering."""
        return bool(self.sketches) and not self.mids and not self.audio


def entries_of_folder(folder):
    """The loose audio and MIDI files of a folder as entries (a folder with no manifest.json)."""
    return [{"name": p.name, "kind": kind_of(p), "detail": {}} for p in sorted(Path(folder).iterdir())
            if p.is_file() and p.suffix.lower() in MIDI_EXT + AUDIO_EXT]


def choose(folder, entries):
    """Which files are the take (see the module docstring). A file that is not there is ignored."""
    folder = Path(folder)
    r = TakeFiles()
    files = [e for e in entries if (folder / e["name"]).is_file()
             and (e.get("kind") in ("mid", "wav") or str(e["name"]).lower().endswith(MIDI_EXT + AUDIO_EXT))]
    r.mids = [e for e in files if kind_of(folder / e["name"]) == "mid"]
    wavs = [e for e in files if kind_of(folder / e["name"]) == "wav"]
    for e in [e for e in wavs if is_impulse_response(e["name"])]:
        r.left_out.append((e["name"], "an impulse response, not a part"))
    wavs = [e for e in wavs if not is_impulse_response(e["name"])]
    real = [e for e in wavs if not is_sketch(e["name"])]
    r.sketches = [e for e in wavs if is_sketch(e["name"])]
    voiced = [e for e in real if is_single_voice(e)]
    if voiced and len(voiced) < len(real):
        for e in voiced:
            r.left_out.append((e["name"], "a single voice: the summed file is the take"))
        real = [e for e in real if e not in voiced]
    r.audio = real
    return r
