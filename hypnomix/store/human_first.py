"""What the app starts with: the one table of its starting taste, read by every feature and every agent.

These are defaults of the app, not something it learned. They are no signals and no evidence, nothing in Taste Memory
counts them, and whatever the person says, chose or taught the app goes before them. Each line can be switched off under
Memory & Tastes ("What the app starts with"); the switch is kept with the other switches in Taste Memory's state file.

A line says what it means in the person's words (`say`), why (`why`), what it sets (`sets`) and what the same settings are
when the line is off (`off`). `agent` is the rule for an AI agent, with the command that does it: AGENTS.md carries `say`
and `agent` word for word, and a test keeps the two the same.
"""

from __future__ import annotations

from pathlib import Path

from hypnomix.store import taste_memory as TM

LINES = (
    {
        "id": "own_parts_stay",
        "say": "The song's own parts stay and are heard. New things go around them.",
        "why": "You played them. A remix or a new part should let people hear that, not hide it.",
        "sets": {
            "structure_mode": "keep_structure",
            "instrument_actions": {"vocals": "keep", "guitars": "layer_overdub", "strings": "layer_overdub",
                                   "keys_pads": "layer_overdub", "bass": "keep", "drums": "layer_overdub"},
            "keep_stems": {"vocals": True, "other": True, "bass": True, "drums": True},
        },
        "off": {
            "structure_mode": "keep_structure",
            "instrument_actions": {"vocals": "keep", "guitars": "sample_flip", "strings": "sample_flip",
                                   "keys_pads": "sample_flip", "bass": "replace", "drums": "replace"},
            "keep_stems": {"vocals": True, "other": True, "bass": False, "drums": False},
        },
        "agent": "Look at the tracks first (`hypnomix name Song.als`), add to them, and replace one only when they ask.",
    },
    {
        "id": "no_separated_stems",
        "say": "Separated stems are for measuring, never for the sound of the result.",
        "why": "Splitting a finished mix leaves traces: smeared cymbals, a watery voice. Your own tracks have none.",
        "sets": {"use_separated_stems": False},
        "off": {"use_separated_stems": True},
        "agent": "`hypnomix separate` is for listening and measuring. With only a finished mix, ask once, and say what it "
                 "does to the sound, before a separated stem goes into anything.",
    },
    {
        "id": "natural",
        "say": "Natural and organic: played or sampled before synthetic, a room before an effect, few effects.",
        "why": "One good sound in a real space says more than a stack of processing.",
        "sets": {
            "allowed_new_instruments": ["drums", "strings", "vocal_chops"],
            "techniques": ["reverse_pad_swells", "reverse_guitar_swells", "guitar_chops", "beat_shifted_layers", "vocal_chops",
                           "strings_violin_loops", "longer_phrase_loops", "match_reverb_fx"],
            "selective_fx": ["shimmer_breakdown"],
            "fx_sparsity": "subtle",
        },
        "off": {
            "allowed_new_instruments": ["drums", "sub_bass", "synth_bass", "pads", "strings", "vocal_chops", "fx_risers"],
            "techniques": ["reverse_pad_swells", "reverse_guitar_swells", "guitar_chops", "beat_shifted_layers", "vocal_chops",
                           "strings_violin_loops", "longer_phrase_loops", "match_reverb_fx", "ratchet_buildups",
                           "filter_sweeps", "sidechain_pump"],
            "selective_fx": ["washout_riser", "filter_sweep", "tape_stop", "dub_delay_throws", "shimmer_breakdown"],
            "fx_sparsity": "balanced",
        },
        "agent": "Before you add an effect, read what is on the track already (`hypnomix devices Song.als`).",
    },
    {
        "id": "players_are_the_grid",
        "say": "The players' timing is the grid. Nothing that was played is quantized.",
        "why": "The push and the pull are the feel. New parts take their timing from what was played, not from the click.",
        "sets": {"drum_groove_mode": "match_user_drums", "follow_players": True, "humanized_pitch_timing": False},
        "off": {"drum_groove_mode": "ai_sets_groove", "follow_players": False, "humanized_pitch_timing": False},
        "agent": "Take the groove from the recording (`hypnomix groove extract`) for anything new. Help with timing or "
                 "tuning only when they ask for it, and gently.",
    },
    {
        "id": "level_beside",
        "say": "Added parts sit level with the song's own parts, or a little under them.",
        "why": "A new guitar belongs beside yours, not in front of it, and never over the singer.",
        "sets": {"level_rule": "beside", "companion_balance": "tucked"},
        "off": {"level_rule": "table", "companion_balance": "tucked"},
        "agent": "Measure both where they play together (`hypnomix levels NEW.wav --beside YOURS.wav --lead VOICE.wav`): from "
                 "equal to 3 dB under, never over.",
    },
    {
        "id": "nothing_lost",
        "say": "Nothing is changed for good. The original is always one click away.",
        "why": "You should be able to try anything without being afraid for the song.",
        "sets": {"placement_mode": "append_after"},
        "off": {"placement_mode": "overlay_existing"},
        "agent": "Write new files with new names, and say how to go back to the one before.",
    },
)
IDS = tuple(x["id"] for x in LINES)
BY_ID = {x["id"]: x for x in LINES}


def on(line: str, home: Path | None = None) -> bool:
    """Whether this line is in use. An unknown name is a mistake in the code, not a switch that is off."""
    if line not in BY_ID:
        raise ValueError(f"unknown line {line!r}")
    return line not in TM.first_off(home)


def view(home: Path | None = None) -> list[dict]:
    """The table for the page: what each line says, why, and whether it is on."""
    off = TM.first_off(home)
    return [{"id": x["id"], "say": x["say"], "why": x["why"], "on": x["id"] not in off} for x in LINES]


def switch(line: str, state: bool, home: Path | None = None) -> list[dict]:
    if line not in BY_ID:
        raise ValueError(f"unknown line {line!r}")
    if not isinstance(state, bool):
        raise ValueError("a switch is true or false")
    TM.set_first(line, state, home)
    return view(home)


def settings(home: Path | None = None, *, all_on: bool = False) -> dict:
    """Every setting the table stands for, as it is with the lines on or off now. Fresh copies: safe to change.
    all_on: the table as it comes, without reading anything."""
    off = set() if all_on else TM.first_off(home)
    out: dict = {}
    for x in LINES:
        for k, v in x["off" if x["id"] in off else "sets"].items():
            out[k] = dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v
    return out


def prompt_line(home: Path | None = None) -> str:
    """What the Assistant's prompt needs beside AGENTS.md, which carries the whole table: only the lines the person switched
    off. "" while every line is on, so the table costs nothing twice."""
    off = TM.first_off(home)
    said = [x["say"] for x in LINES if x["id"] in off]
    return ("The person switched these starting rules off (Memory & Tastes): do not follow them. " + " ".join(said)) if said else ""
