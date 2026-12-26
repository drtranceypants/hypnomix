"""The guided first times: one good question at the right moment, and fewer each time.

There are five kinds of session: generate (a new part), remix, fix, mix, master. A session is a result the person got, not a
click. In their first three sessions of a kind the app may ask up to three questions, one at a time, before and during the
work. After that it asks only when something is new: the request touches a taste nobody knows yet, the song has something
no earlier song had, or what they said before goes both ways. The same question never comes twice in one session.

  next_question(kind, request, context)   the one question that matters most now, or None
  answer(id, choice)                      their choice: kept as their own signal, and what to do with it now
  finished(kind, session)                 they got a result: count it, once per session
  remix_moves(project)                    the settings their lessons and earlier answers ask a remix to start from
  chat_line(project)                      the question ready made for the Assistant's prompt
  card(question)                          the one place that makes a question clickable in the chat

Nobody has to answer. The work starts with the recommended option and says which one it is; "You decide" is always there and
teaches nothing. "Stop asking me" is the same switch as "Guide me" in Memory & Tastes ("guide" in store/taste_memory), and
every place reads it: the Assistant, Remix Mode, `hypnomix guide` and MCP.

An answer the person gives in the app is a signal like any other choice. One that comes through another program keeps the
mark `agent`: the question is not asked again, but it teaches the app nothing. "Stop" from another program ends the
questions of that session only; the switch itself is the person's.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import sys

from hypnomix.app import ai_memory as AM
from hypnomix.store import taste_memory as TM

KINDS = ("generate", "remix", "fix", "mix", "master")
GUIDED_SESSIONS = 3               # the guided ones, per kind
PER_SESSION = 3                   # questions in one of them
LATER = 1                         # and in one after them, when something is new
STALE_HOURS = 12                  # a session nobody finished is over by then
DECIDE = "decide"
STOP = "stop"
MAX_KEPT = 60


def _o(oid, label, does, *, way="", sets=None):
    """One option. does: what it does to the sound, and with which tool. way: less or more of the subject, when it says so."""
    return {"id": oid, "label": label, "does": does, "way": way, "sets": sets or {}}


def _q(kind, qid, subject, ask, options, *, best, about, said="", has="", only="", pref=None, weight=0):
    """has: asked only when the song has this. about: words in a request that touch it. said: words that already answer it.
    pref: the saved preference (section, name) that answers it. The option named first in `best` is the recommended one."""
    return {"kind": kind, "id": f"{kind}_{qid}", "subject": subject, "ask": ask, "options": options, "best": best,
            "about": re.compile(rf"\b(?:{about})", re.I), "said": re.compile(rf"\b(?:{said})", re.I) if said else None,
            "has": has, "only": only, "pref": pref, "weight": weight}


_BOLD_FX = ["washout_riser", "filter_sweep", "dub_delay_throws", "shimmer_breakdown"]

QUESTIONS = (
    # ---------------------------------------------------------------- remix
    _q("remix", "one_file", "separated stems",
       "There is one finished mix and no separate tracks. Work with it whole, or split it first?",
       [_o("whole", "Keep it whole", "The sound stays exactly as you made it. New parts go around the song; the voice or the drums "
           "in it can't be turned down on their own.", sets={"use_separated_stems": False}),
        _o("split", "Split it into stems", "Stem separation gives you voice, drums, bass and the rest as tracks. It leaves traces: "
           "cymbals smear, and a voice can sound watery.", sets={"use_separated_stems": True})],
       best="whole", about=r"stems?|split|separat", said=r"no (?:separated |demucs )?stems|split it|separate it", only="one_file", weight=100),
    _q("remix", "dubstep_scope", "dubstep style",
       "For this dubstep remix, add HypnoBass only or build a whole new drop?",
       [_o("bass_only", "Bass only, keep my drums",
           "Adds one of the five HypnoBass styles (Yoi Vowel Growl, FM Call & Response, Riddim Colour Comb, Deep 140 Liquid Reese, "
           "or Neuro Reese Notch Swell) while your own drums keep the groove.",
           sets={"genre": "dubstep", "dubstep_style": "hypnobass_yoi_growl",
                 "instrument_actions": {"drums": "keep", "bass": "layer_overdub"},
                 "allow": ["sub_bass", "synth_bass"]}),
        _o("full_drop", "Whole new drop (bass + built-in drums + riser)",
           "Explicit opt-in: adds a 4-bar stacked riser, a 1.5-beat pause before the drop, built-in half-time drums, "
           "and HypnoBass.",
           sets={"genre": "dubstep", "dubstep_style": "drop_heavy_halftime_growl",
                 "instrument_actions": {"drums": "replace", "bass": "replace"},
                 "allow": ["drums", "sub_bass", "synth_bass", "fx_risers"]})],
       best="bass_only", about=r"dubstep|wobble|growl|riddim|tearout|reese",
       said=r"bass only|keep my drums|whole new drop|full drop|hypnobass_\w+|drop_\w+", only="dubstep", weight=90),
    _q("remix", "drums", "drums",
       "Keep the original drums, or play a new beat along with them?",
       [_o("along", "Keep them, with a light beat along", "You hear your drummer first. New hats and soft hits take their timing from "
           "what was played, so both push and pull together.", sets={"instrument_actions": {"drums": "layer_overdub"}}),
        _o("only_mine", "Only my drums", "No new beat. The remix moves through pieces of your own recording, reversed, chopped and "
           "shifted.", sets={"instrument_actions": {"drums": "keep"}}),
        _o("new_beat", "A new beat instead", "A fresh kit takes over and it feels most like another record. Your drums are left out of "
           "the remix, not deleted.", sets={"instrument_actions": {"drums": "replace"}})],
       best="along", about=r"drums?|beats?|kicks?|snare|groove|percussion",
       said=r"(?:keep|only|just|use) (?:my|the|our)(?: own| original)* (?:drums?|drummer|beat)|(?:new|fresh|different|replace the|replace my) (?:drums?|beat)|no new (?:drums?|beat)",
       has="drums", weight=30),
    _q("remix", "voice", "vocals",
       "May pieces of the voice come back as an effect, or should the singer stay alone?",
       [_o("chops", "Little pieces, in the gaps", "Short cuts of your own singing answer between the lines. They sit under the voice and "
           "never on top of a sung line.", sets={"allow": ["vocal_chops"]}),
        _o("alone", "Leave the voice alone", "Only the singing as it was sung. The song's instruments carry the remix.",
           sets={"without": ["vocal_chops"]})],
       best="chops", about=r"vocals?|voices?|sing(?:er|ing)?|chops?",
       said=r"no (?:vocal |voice )?chops?|(?:vocal|voice) chops?|leave (?:the|my) (?:voice|vocals?)", has="vocals", weight=26),
    _q("remix", "bass", "bass",
       "Is your bass the only bass, or does something go under it?",
       [_o("mine", "Only my bass", "Two basses in the same low notes blur each other, so the low end stays clear with one.",
           sets={"instrument_actions": {"bass": "keep"}, "without": ["sub_bass", "synth_bass"]}),
        _o("sub", "A deep sub under it", "One long, very low note under each chord. You feel it on big speakers; on a phone you won't "
           "hear it.", way="more", sets={"instrument_actions": {"bass": "layer_overdub"}, "allow": ["sub_bass"], "without": ["synth_bass"]}),
        _o("new", "A new bassline instead", "A new line in the same chords takes its place. This changes the character of the song most.",
           sets={"instrument_actions": {"bass": "replace"}, "allow": ["sub_bass", "synth_bass"]})],
       best="mine", about=r"bass|sub\b|low end|808", said=r"(?:keep|only|just) (?:my|the)(?: own| original)* bass|new bass|no (?:new|second) bass|sub bass|808",
       has="bass", weight=24),
    _q("remix", "shape", "song order",
       "Keep the song in its order, or build it up a new way?",
       [_o("same", "Keep the order", "Verse and chorus stay where people know them. What is new comes in around them.",
           sets={"structure_mode": "keep_structure"}),
        _o("new", "Build it up a new way", "Remix Mode puts the sections in a new order, with a quiet middle and a bigger return.",
           sets={"structure_mode": "rearrange_structure"}),
        _o("club", "Longer, for DJs", "Your song with eight bars of beat before and after it, so it can be mixed into another record.",
           sets={"structure_mode": "club_extended"})],
       best="same", about=r"arrang|order|structure|longer|shorter|club|dj\b|extended|intro|outro|build",
       said=r"(?:keep|same) (?:the |its |my )?(?:order|structure|arrangement)|re-?arrange|club|extended|dj\b", weight=20),
    _q("remix", "effects", "effects",
       "Few effects, or more of them on the way into each part?",
       [_o("few", "Few", "A long shimmer in a quiet part, and otherwise your instruments in their own room.", way="less",
           sets={"fx_sparsity": "subtle", "selective_fx": ["shimmer_breakdown"], "without": ["fx_risers"]}),
        _o("some", "More movement", "Filter sweeps, echoes at the end of a line and a rising sound before a chorus tell people that "
           "something is coming.", way="more", sets={"fx_sparsity": "balanced", "selective_fx": _BOLD_FX, "allow": ["fx_risers"]})],
       best="few", about=r"effects?|fx|risers?|sweeps?|echo|delay|filter|impact|energy|organic|natural",
       said=r"(?:no|few|fewer|less|more|lots of|without) (?:effects?|fx|risers?|sweeps?)|organic|natural", weight=16),
    _q("remix", "place", "added parts",
       "Should the new parts stay under yours, or step up beside them?",
       [_o("under", "A little under", "About 2 dB softer than your matching part: you notice when they stop, more than when they start.",
           sets={"companion_balance": "tucked"}),
        _o("level", "Level with mine", "As loud as your own part, never louder. The remix sounds fuller, and your playing has company.",
           sets={"companion_balance": "forward"})],
       best="under", about=r"loud|level|quiet|under|louder|softer|volume|balance|upfront", said=r"(?:under|below|behind|level with|as loud as) (?:my|mine|the)", weight=12),

    # ---------------------------------------------------------------- a new part
    _q("generate", "place", "added parts",
       "Should the new part sit under the song, or step forward?",
       [_o("under", "Under the song", "It fills the space behind you, about 2 dB softer than your matching part.",
           sets={"under": 2.0}),
        _o("forward", "Level with my parts", "It is heard as an instrument of its own: as loud as yours, never louder.", sets={"under": 0.0})],
       best="under", about=r"loud|level|solo|lead|background|behind|under|front|hook",
       said=r"in the background|behind|under(?:neath)? the|up front|in front|solo|lead (?:line|guitar|part|synth)", weight=30),
    _q("generate", "sound", "sound source",
       "Played instruments, or synths?",
       [_o("played", "Played or sampled", "Recordings of real strings, keys and drums. Small differences from note to note let it sit "
           "beside your own playing.", sets={"source": "played"}),
        _o("synth", "Synths", "Made by the computer: clean, steady and as wide or as deep as you like. It stands apart from played parts.",
           sets={"source": "synth"})],
       best="played", about=r"part|instrument|sound|strings?|keys?|piano|pad|melody|chords?",
       said=r"synths?|808|electronic|real|acoustic|sampled|piano|violin|cello|organ|rhodes|guitar", weight=24),
    _q("generate", "busy", "added parts notes",
       "How much should it play?",
       [_o("sparse", "Leave space", "Long notes and rests, so your voice and your playing stay in charge. You can always ask for more.",
           sets={"density": "sparse"}),
        _o("busy", "Keep it moving", "More notes and more rhythm. Good where the song is empty, crowded where someone sings.",
           sets={"density": "busy"})],
       best="sparse", about=r"simple|busy|fill|notes?|rhythm|moving|space|minimal", said=r"simple|sparse|minimal|busy|long notes|arpeggio|fast", weight=20),
    _q("generate", "feel", "added parts timing",
       "Should it follow the way you played, or the click?",
       [_o("played", "Follow my playing", "It leans early and late where you do. `hypnomix feel` measures that from your recording.",
           sets={"follow_players": True}),
        _o("click", "Follow the click", "Every note exactly on the grid. That suits songs made on a grid, and stands out beside a band.",
           sets={"follow_players": False})],
       best="played", about=r"timing|groove|feel|tight|loose|swing|grid|human", said=r"on the grid|quanti[sz]ed?|to the click|human feel|loose|swing", weight=16),

    # ---------------------------------------------------------------- a fix
    _q("fix", "timing", "timing",
       "Some notes are early or late. How much should be moved?",
       [_o("little", "Only what trips you up", "The few hits that really stick out move part of the way (`hypnomix timing`). The feel stays "
           "yours.", way="less", sets={"timing_amount": 50}),
        _o("none", "Leave the timing", "Nothing moves. Often the push and the pull are what makes it sound like you.", sets={"timing_amount": 0}),
        _o("tight", "Tighter", "The outliers move nearly all the way. Cleaner, and a little less like a person.", way="more",
           sets={"timing_amount": 85})],
       best="little", about=r"timing|late|early|sloppy|tight|loose|drags?|rush|groove", said=r"tight(?:er)?|leave the timing|don'?t (?:touch|move) the timing|loose(?:r)?",
       pref=("taste", "timing_amount"), weight=26),
    _q("fix", "tuning", "tuning",
       "Some notes are a little off pitch. How far should they move?",
       [_o("little", "Gently, only the worst", "The centre of a note moves part of the way (`hypnomix tune`). Slides and vibrato stay as they "
           "were sung.", way="less", sets={"tuning_amount": 50}),
        _o("none", "Leave the tuning", "Nothing is tuned. A note a shade low can carry the feeling.", sets={"tuning_amount": 0}),
        _o("firm", "Closer to the note", "Notes land close to the pitch, slides still stay. People start to hear that it was tuned.", way="more",
           sets={"tuning_amount": 85})],
       best="little", about=r"tun(?:e|ing)|pitch|flat|sharp|off.?key|out of key", said=r"leave the tuning|no tuning|don'?t tune|hard.?tune|gentle tuning",
       has="vocals", pref=("taste", "tuning_amount"), weight=24),
    _q("fix", "room", "noise",
       "How clean should it be: hiss, breaths, the sound of the room?",
       [_o("some", "Only what disturbs", "Clicks and hiss you notice go. Breaths and a bit of room stay, because they tell people someone is "
           "there.", sets={"noise": "some"}),
        _o("clean", "Very clean", "Silence between the lines. On a voice alone this can sound cut off, so listen to the ends of words.",
           sets={"noise": "clean"})],
       best="some", about=r"noise|noisy|hiss|breath|clicks?|pops?|room|clean|hum", said=r"very clean|keep the breaths?|remove (?:all )?(?:the )?breaths?", weight=18),

    # ---------------------------------------------------------------- a mix
    _q("mix", "front", "balance",
       "What should people hear first in this song?",
       [_o("voice", "The voice", "The singer in front and everything else around them. The faders of the parts that share their range come "
           "down a little.", sets={"front": "voice"}),
        _o("band", "The band as one", "The voice sits in the band, as on a stage. You lose a few words and win a lot of drive.", sets={"front": "band"}),
        _o("groove", "The drums and the bass", "The beat leads and the rest rides on it. Made for moving, less for listening to the words.",
           sets={"front": "groove"})],
       best="voice", about=r"vocals?|voice|front|balance|loud|hear|buried|focus", said=r"(?:vocals?|voice|singer) (?:in front|up front|louder|on top|forward)|drums? up front",
       weight=30),
    _q("mix", "space", "reverb",
       "Close and dry, or further away in a room?",
       [_o("close", "Close", "Little reverb: it sounds as if they sing right next to you, and small mistakes show.", way="less", sets={"space": "close"}),
        _o("room", "In one room", "A short, shared reverb puts everybody in the same place without anybody noticing it.", sets={"space": "room"}),
        _o("big", "Big and far", "A long reverb with a small gap before it, so words stay clear. Grand in slow songs, a blur in fast ones.",
           way="more", sets={"space": "big"})],
       best="room", about=r"reverb|room|space|wet|dry|far|close|ambien|hall|depth", said=r"dry|no reverb|less reverb|more reverb|lots of reverb|big reverb|wet", weight=24),
    _q("mix", "low", "bass",
       "How much low end should it have?",
       [_o("lean", "Lean", "Less below 100 Hz. Clear on phones and small speakers, and the voice has more room.", way="less", sets={"low_end": "lean"}),
        _o("even", "Even", "Kick and bass each get their own place with a small EQ cut, and neither one leads.", sets={"low_end": "even"}),
        _o("heavy", "Heavy", "Kick and bass carry the song. You feel it in a car; a phone won't play it.", way="more", sets={"low_end": "heavy"})],
       best="even", about=r"bass|low end|kick|sub\b|808|boom|thin|heavy|warm", said=r"(?:less|more|heavy|heavier|big|light) (?:low end|bass)|bass.?heavy", weight=20),

    # ---------------------------------------------------------------- a master
    _q("master", "loud", "loudness",
       "Loud and punchy, or open with room to breathe?",
       [_o("open", "Open", "`hypnomix master --target -14`: quiet parts stay quiet and drums keep their snap. Streaming services play it as loud "
           "as any other song.", sets={"target": -14.0, "limiter": "clean"}),
        _o("between", "In between", "`hypnomix master --target -11`: denser, and still with some air in the loud parts.",
           sets={"target": -11.0, "limiter": "punch"}),
        _o("loud", "Loud", "`hypnomix master --target -9`: the limiter works hard, so it hits at once and tires the ear sooner.",
           sets={"target": -9.0, "limiter": "loud"})],
       best="open", about=r"loud|punch|master|lufs|dynamic|limit|quiet|streaming|spotify|club",
       said=r"-?\d+(?:\.\d+)? ?lufs|(?:very |as )?loud(?:er)?\b|dynamic|open|breathe|quiet(?:er)?", pref=("taste", "target_lufs"), weight=30),
    _q("master", "tone", "brightness",
       "Should the tone stay as it is, or turn warmer or brighter?",
       [_o("same", "As it is", "The master only evens out what sticks out. You already chose this tone in the mix.", sets={"tone": "same"}),
        _o("warm", "Warmer", "A little less on top, a little more in the low middle. Kind to long listening, softer on small speakers.", way="less",
           sets={"tone": "warm"}),
        _o("bright", "Brighter", "More above 8 kHz: cymbals and breath come closer. Too much of it hurts at high volume.", way="more",
           sets={"tone": "bright"})],
       best="same", about=r"tone|bright|warm|dark|dull|harsh|air|treble|top end", said=r"bright(?:er)?|warm(?:er)?|dark(?:er)?|more air|keep the tone", weight=24),
    _q("master", "beside", "reference",
       "Should it sound like itself, or close to a record you love?",
       [_o("itself", "Like itself", "The master follows your mix and nothing else.", sets={"reference": "none"}),
        _o("record", "Close to a record I name", "`hypnomix master --reference SONG.wav` measures that record and moves your tone part of the way "
           "to it. Choose one with the same kind of band.", sets={"reference": "ask"})],
       best="itself", about=r"like|reference|sounds? like|compare|record|artist", said=r"reference|sounds? like", weight=18),
)
BY_ID = {q["id"]: q for q in QUESTIONS}

# Words that say which kind of work a message in the chat asks for. The first that fits, in this order.
_KIND_WORDS = tuple((k, re.compile(rf"\b(?:{w})\b", re.I)) for k, w in (
    ("remix", r"remix(?:es|ed|ing)?|flip (?:it|this|my|the)|club version|radio edit"),
    ("master", r"master(?:ed|ing)?|lufs|ready for (?:release|spotify|streaming)"),
    ("generate", r"(?:add|make|write|create|generate|give me|play|compose) (?:me |us )?(?:an? |some |new |more )*(?:\w+ ){0,3}?"
                 r"(?:part|beat|bassline|bass line|bass|drums|drum part|melody|chords|pad|pads|strings|synth|keys|piano|riff|harmony|harmonies|loop)"),
    ("fix", r"fix(?:es|ed|ing)?|clean up|(?:out of|off) (?:tune|time|key)|too (?:late|early)|timing|tuning|tune|clicks?|hiss|noise"),
    ("mix", r"mix(?:ed|ing)?|balance|levels?|too (?:loud|quiet|soft)|muddy|buried|louder|quieter|reverb|eq|compress(?:ion|or)?"),
))


def kind_of(text: object) -> str:
    s = str(text or "")[:2000]
    return next((k for k, rx in _KIND_WORDS if rx.search(s)), "")


# ---------------------------------------------------------------- the switch, the count, the open session
def _now() -> datetime:
    return datetime.now(timezone.utc)


def on(home: Path | None = None) -> bool:
    """Questions are asked at all. Also off while the app may not remember: an answer it can't keep is asked for nothing."""
    s = TM.settings(home)
    return s["guide"] and s["remember"]


def _count_dirs(folder: Path, limit: int) -> int:
    try:
        with os.scandir(folder) as it:
            return sum(1 for _, e in zip(range(limit), (x for x in it if not x.name.startswith("."))))
    except OSError:
        return 0


def _seen_so_far(home: Path | None = None) -> dict:
    """What somebody who used the app before 2.3.0 has finished, as far as the app can see: their remixes and their chats."""
    work = Path(os.environ.get("HYPNOMIX_APP_HOME", "~/Documents/Hypnomix")).expanduser()
    n = GUIDED_SESSIONS
    chats = _count_dirs(AM.chats_dir(work), n)
    rated = len({e["signal"] for e in TM.events(home) if e["subject"] == "remix"})
    remixes = max(rated, _count_dirs(Path.home() / "Documents" / "HypnoMix" / "remix_stems", n))
    return {"generate": chats, "remix": min(n, remixes), "fix": max(chats, _count_dirs(work / "scan", n)), "mix": chats, "master": chats}


def _state(home: Path | None = None) -> dict:
    g = TM.guide_state(home)
    if "sessions" not in g:
        start = _seen_so_far(home)

        def begin(t):
            t.setdefault("sessions", start)
            if any(start.values()):
                t.setdefault("before", True)      # they knew the app when the starting taste arrived
        g = TM.change_guide(begin, home)
    return g


def sessions(kind: str, home: Path | None = None) -> int:
    n = (_state(home).get("sessions") or {}).get(_kind(kind))
    return n if isinstance(n, int) and not isinstance(n, bool) else 0


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"kind is one of: {', '.join(KINDS)}")
    return kind


def _table(t: dict, name: str) -> dict:
    if not isinstance(t.get(name), dict):
        t[name] = {}
    return t[name]


def _open(t: dict, kind: str, session: str) -> dict:
    """The open session of this kind in the table, a new one when it is another song or chat, or an old one nobody finished."""
    rows = _table(t, "open")
    cur = rows.get(kind)
    fresh = isinstance(cur, dict) and str(cur.get("t") or "") > (_now() - timedelta(hours=STALE_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not fresh or (session and cur.get("session") and cur["session"] != session):
        cur = rows[kind] = {"session": session, "asked": [], "answers": {}}
    if session and not cur.get("session"):
        cur["session"] = session
    for k, empty in (("asked", list), ("answers", dict)):
        if not isinstance(cur.get(k), empty):
            cur[k] = empty()
    cur["t"] = _now().strftime("%Y-%m-%dT%H:%M:%SZ")
    return cur


def finished(kind: str, session: str = "", has: list | tuple = (), home: Path | None = None, asked: str = "") -> int:
    """The person got a result. Counted once per session name; without a name it is one of its own. Returns the new count.
    asked: the question that was in view all the while without an answer (a page shows it with mark=False), so the next
    session begins with another one."""
    _kind(kind)
    _state(home)
    session = str(session or "")[:120]
    q = BY_ID.get(asked)
    if q is not None and q["kind"] == kind:
        _mark(q, session, home)

    def count(t):
        done = [str(x) for x in t.get("done") or []] if isinstance(t.get("done"), list) else []
        key = f"{kind}:{session}"
        if not session or key not in done:
            n = _table(t, "sessions")
            n[kind] = min(9999, int(n.get(kind) or 0) + 1)
            if session:
                t["done"] = (done + [key])[-MAX_KEPT:]
        _table(t, "open").pop(kind, None)
        seen = _table(t, "had")
        seen[kind] = sorted({str(x) for x in seen.get(kind) or []} | {str(x)[:20] for x in has})[:20]
    TM.change_guide(count, home)
    return sessions(kind, home)


# ---------------------------------------------------------------- what is known already
def _answers(home: Path | None = None) -> dict:
    """{question id: its newest event} of everything that was answered, through whichever door."""
    out = {}
    for e in TM.events(home):
        if e["ref"].startswith("guide:"):
            out[e["ref"][6:]] = e
    return out


def _reads(q: dict, text: str) -> bool:
    """Whether somebody's words already answer this question."""
    if q["said"] is not None and q["said"].search(text):
        return True
    ways = {o["way"] for o in q["options"] if o["way"]}
    return any(s == q["subject"] and d in ways for s, d in TM.read_words(text))


def _facts(kind: str, request: str, project: str, home: Path | None) -> dict:
    """Read once, for all questions."""
    mem = AM.load_memory(home)
    notes = [e["text"] for e in mem["global"]] + [e["text"] for e in mem["projects"].get(project, [])]
    lessons = {}
    for x in TM.lessons(home):
        if x["project"] in ("", project):
            lessons.setdefault(x["subject"], x)
    prefs = {}
    if any(q["pref"] for q in QUESTIONS if q["kind"] == kind):
        from hypnomix.core import atomic
        prefs = atomic.load_json((Path(home) if home else AM._home_dir()) / "preferences.json", {}, warn=False) or {}
    return {"answers": _answers(home), "notes": notes, "lessons": lessons, "prefs": prefs, "request": request, "project": project}


def _known(q: dict, f: dict) -> str:
    """How this question is answered already ("request", "answer", "lesson", "note", "preference"), "mixed" when what they said
    goes both ways, "" when nobody knows."""
    if f["request"] and _reads(q, f["request"]):
        return "request"
    ways = {o["way"] for o in q["options"] if o["way"]}
    lesson, got = f["lessons"].get(q["subject"]), f["answers"].get(q["id"])
    if ways and lesson and lesson["state"] == "mixed":
        return "mixed"
    if got and (not q["only"] or got["project"] == f["project"]):       # a finished mix is asked about song by song
        return "answer"
    if ways and lesson and lesson["used"] and lesson["direction"] in ways:
        return "lesson"
    if any(_reads(q, n) for n in f["notes"]):
        return "note"
    if q["pref"]:
        part = f["prefs"].get(q["pref"][0]) if isinstance(f["prefs"], dict) else None
        if isinstance(part, dict) and part.get(q["pref"][1]) not in (None, ""):
            return "preference"
    return ""


def _context(context: dict | None) -> dict:
    c = context if isinstance(context, dict) else {}
    has = c.get("has")
    return {"has": None if has is None else {str(x) for x in has}, "one_file": c.get("one_file") is True,
            "dubstep": c.get("dubstep") is True}


def _fits(q: dict, c: dict, request: str = "") -> bool:
    if q["only"] == "one_file":
        return c["one_file"]
    if q["only"] == "dubstep":
        return bool(c["dubstep"] or (request and q["about"].search(request)))
    if c["one_file"] and q["has"]:
        return False                              # a part inside a finished mix can't be kept, changed or left out alone
    return not q["has"] or c["has"] is None or q["has"] in c["has"]


def _pick(kind: str, request: str, context: dict | None, g: dict, cur: dict, project: str, home: Path | None) -> dict | None:
    asked, count = cur["asked"], sessions(kind, home)
    guided = count < GUIDED_SESSIONS
    if len(asked) >= (PER_SESSION if guided else LATER):
        return None
    c, f = _context(context), _facts(kind, request, project, home)
    shown = g.get("shown") if isinstance(g.get("shown"), dict) else {}
    had = {str(x) for x in ((g.get("had") or {}).get(kind) or [])} if isinstance(g.get("had"), dict) else set()
    best = None
    for q in QUESTIONS:
        if q["kind"] != kind or q["id"] in asked or not _fits(q, c, request):
            continue
        how, touched = _known(q, f), bool(request and q["about"].search(request))
        if how not in ("", "mixed"):
            continue
        times = int(shown.get(q["id"]) or 0)
        new_here = bool(q["has"] and c["has"] and q["has"] in c["has"] and had and q["has"] not in had) or bool(q["only"])
        if not (touched or new_here or (guided and not (how == "mixed" and not touched))):
            continue
        # "You decide" twice is an answer too: leave it until they bring it up
        if times >= 2 and not touched and not q["only"]:
            continue
        score = q["weight"] + (200 if touched else 0) + (50 if how == "mixed" else 0) - 40 * times
        if best is None or score > best[0]:
            best = (score, q)
    return best[1] if best else None


def _tell(q: dict, nth: int) -> dict:
    """What a page, a command or an agent shows. nth: how many were asked before it in this session."""
    options = [{"id": o["id"], "label": o["label"], "does": o["does"], "recommended": o["id"] == q["best"]} for o in q["options"]]
    options.sort(key=lambda o: not o["recommended"])
    best = next(o for o in q["options"] if o["id"] == q["best"])
    return {"id": q["id"], "kind": q["kind"], "ask": q["ask"], "options": options, "decide": "You decide", "stop": "Stop asking me",
            "when": "before the work" if nth == 0 else "while the work goes on, or after the first result",
            "meanwhile": f"No answer yet? Start with \"{best['label']}\" and say so.", "sets": dict(best["sets"])}


def next_question(kind: str, request: str = "", context: dict | None = None, *, session: str = "", project: str = "",
                  mark: bool = True, home: Path | None = None) -> dict | None:
    """The one question to ask now, or None. context: {"has": the song's parts (vocals, drums, bass, guitars, keys_pads,
    strings), "one_file": there is only a finished mix}; without "has" nothing is assumed missing. mark=False looks without
    counting it as asked."""
    _kind(kind)
    if not on(home):
        return None
    g = _state(home)
    request, session = str(request or "")[:2000], str(session or "")[:120]
    cur = _open(g, kind, session)                 # on a copy of the table: nothing is written for a question that isn't there
    q = _pick(kind, request, context, g, cur, project, home)
    if q is None:
        return None
    nth = len(cur["asked"])
    if mark:
        _mark(q, session, home)
    return _tell(q, nth)


def _mark(q: dict, session: str, home: Path | None) -> None:
    def note(t):
        cur = _open(t, q["kind"], session)
        if q["id"] not in cur["asked"]:
            cur["asked"].append(q["id"])
            shown = _table(t, "shown")
            shown[q["id"]] = int(shown.get(q["id"]) or 0) + 1
    TM.change_guide(note, home)


def stop(home: Path | None = None) -> None:
    """"Stop asking me": the switch in Memory & Tastes, so it holds everywhere at once."""
    TM.set_setting("guide", False, home)


def answer(qid: str, choice: str, *, source: str = "person", project: str = "", session: str = "", where: str = "",
           home: Path | None = None) -> dict:
    """The person's choice: {"chosen", "label", "say", "sets", "kept"}. "decide" takes the recommended option and keeps nothing.
    "stop" switches the questions off everywhere when the person says it here; passed on by another program (source is not
    "person") it ends them for this session, because a program must not change a setting of the app unseen."""
    q = BY_ID.get(str(qid or ""))
    if q is None:
        raise ValueError(f"there is no question {str(qid)[:60]!r}")
    choice = str(choice or "").strip().lower()
    best = next(o for o in q["options"] if o["id"] == q["best"])
    if choice == STOP and source != "person":
        _state(home)
        _mark(q, str(session or "")[:120], home)

        def enough(t):
            cur = _open(t, q["kind"], str(session or "")[:120])
            cur["asked"] += [x["id"] for x in QUESTIONS if x["kind"] == q["kind"] and x["id"] not in cur["asked"]]
        TM.change_guide(enough, home)
        return {"chosen": STOP, "label": best["label"], "sets": dict(best["sets"]), "kept": False,
                "say": f"No more questions in this session. Going on with \"{best['label']}\". To switch them off for good, the "
                       "person turns off \"Guide me\" in Memory & Tastes."}
    if choice == STOP:
        stop(home)
        return {"chosen": STOP, "label": best["label"], "sets": dict(best["sets"]), "kept": False,
                "say": f"I won't ask any more. Going on with \"{best['label']}\". Memory & Tastes, \"Guide me\", brings the questions back."}
    o = best if choice == DECIDE else next((x for x in q["options"] if x["id"] == choice), None)
    if o is None:
        raise ValueError(f"the answer is one of: {', '.join([x['id'] for x in q['options']] + [DECIDE, STOP])}")
    _state(home)
    _mark(q, str(session or "")[:120], home)

    def note(t):
        _open(t, q["kind"], str(session or "")[:120])["answers"][q["id"]] = choice
    TM.change_guide(note, home)
    kept = False
    if choice != DECIDE:
        song = project or session
        kept = AM.learn("choice", q["subject"], o["way"] or o["id"], home=home, source=source, where=where or "guide",
                        project=project, about=f"{q['ask']} {o['label']}", ref=f"guide:{q['id']}",
                        signal=f"guide:{q['id']}:{song or _now().strftime('%Y-%m-%d')}") is not None
    say = f"Going with \"{o['label']}\", because you left it open." if choice == DECIDE else f"\"{o['label']}\" it is."
    return {"chosen": o["id"], "label": o["label"], "sets": dict(o["sets"]), "kept": kept, "say": say}


def earlier(kind: str, home: Path | None = None) -> list[str]:
    """What was answered before about this kind of work, in one line each, for whoever helps the person now."""
    out = []
    for qid, e in _answers(home).items():
        q = BY_ID.get(qid)
        if q and q["kind"] == kind:
            o = _option(q, e)
            if o:
                out.append(f"{q['ask']} {o['label']}" + (" (passed on by another program)" if e["source"] != "person" else ""))
    return out


def _option(q: dict, e: dict) -> dict | None:
    """The option an event stands for: its label is written out in it, because two options can point the same way."""
    return next((o for o in q["options"] if e["about"].endswith(" " + o["label"])), None) or \
        next((o for o in q["options"] if e["value"] in (o["id"], o["way"]) and e["value"]), None)


# ---------------------------------------------------------------- where a remix starts for this person
_LESSON_MOVES = {
    ("bass", "more"): ({"instrument_actions": {"bass": "layer_overdub"}, "allow": ["sub_bass"]}, "Started with a deep sub under your bass"),
    ("effects", "more"): ({"fx_sparsity": "balanced", "selective_fx": _BOLD_FX, "allow": ["fx_risers"]}, "Started with more effects"),
    ("effects", "less"): ({"fx_sparsity": "subtle", "selective_fx": [], "without": ["fx_risers"]}, "Started without added effects"),
    ("pads", "more"): ({"allow": ["pads"]}, "Started with a soft pad"),
}


# Answers about one song: the shape of its file, and which dubstep remix it gets. They never start another song.
_ONE_SONG = frozenset({"remix_one_file", "remix_dubstep_scope"})
# What a remix IS stays with the request: an earlier answer changes how the parts are treated, never the style.
_NOT_REPLAYED = frozenset({"genre", "dubstep_style"})


def remix_moves(project: str | None = None, home: Path | None = None) -> list[dict]:
    """[{"sets", "text", "key"}], the oldest first, so what they said last is laid on top. Only the person's own answers and
    the lessons in use; what another program passed on moves nothing."""
    if not (TM.events_path(home).exists() or TM.state_path(home).exists()):
        return []
    got = []
    for x in TM.used(project or "", home):
        move = _LESSON_MOVES.get((x["subject"], x["direction"]))
        if move:
            got.append((x["last"], {"sets": move[0], "key": x["key"],
                                    "text": f"{move[1]}, because you asked for {x['direction']} {x['subject']} {TM.times(x['count'])}."}))
    for qid, e in _answers(home).items():
        q = BY_ID.get(qid)
        o = _option(q, e) if q and q["kind"] == "remix" and e["source"] == "person" and qid not in _ONE_SONG else None
        sets = {k: v for k, v in o["sets"].items() if k not in _NOT_REPLAYED} if o else {}
        if sets:
            got.append((e["t"], {"sets": sets, "key": f"guide:{qid}", "text": f"Started with \"{o['label']}\", as you chose before."}))
    got.sort(key=lambda x: x[0])
    return [m for _, m in got]


NEWS = ("Remix Mode starts another way now: every part of your song stays, and new layers go around it. The bold choices are "
        "all still here, one click away.")


def news(home: Path | None = None) -> str:
    """The one line for people who knew Remix Mode before the starting taste. Until told() it is given again."""
    g = _state(home)
    return NEWS if g.get("before") is True and not g.get("told") else ""


def told(home: Path | None = None) -> None:
    TM.change_guide(lambda t: t.update(told=True), home)


# ---------------------------------------------------------------- the Assistant
def _chat() -> dict:
    """The open chat, without starting one: this module is also used where there is no chat."""
    return getattr(sys.modules.get("hypnomix.app.chat"), "CHAT", None) or {}


def _turns(items: list) -> list[tuple[str, list]]:
    """[(what the person said, everything after it until they spoke again)]"""
    out: list = []
    for it in items or []:
        if isinstance(it, dict):
            if it.get("kind") == "user":
                out.append((str(it.get("text") or ""), []))
            elif out:
                out[-1][1].append(it)
    return out


def _chat_kind(turns: list) -> str:
    """The work this chat is about: what the newest message that names one asks for."""
    return next((k for k in (kind_of(t) for t, _ in reversed(turns[-4:])) if k), "")


def _clickable(chat: dict) -> bool:
    """Whether the page this chat is on shows the options of a question as buttons. The chat page does; the panel in the DAW
    will with the `choices` card."""
    return not chat.get("in_studio") or "hypnomix.app.chat_cards" in sys.modules


_READY: dict = {}
_ROLES = {"vocals": "vocals", "harmonies": "vocals", "drums": "drums", "bass": "bass", "guitars": "guitars", "keys": "keys_pads",
          "pads": "keys_pads"}


def _song_has(chat: dict) -> dict:
    """What the open session has, from the newest map of it in the conversation; {} without one, or when it does not list
    every track: then nothing is taken for missing."""
    for m in reversed(chat.get("history") or []):
        text = m.get("content") if isinstance(m, dict) and m.get("role") == "user" else None
        found = re.search(r"^Track map: (.+)$", text, re.M) if isinstance(text, str) else None
        if found:
            names = [re.sub(r"\[[MS/]+\]\]?$", "", x.partition(":")[2]) for x in found.group(1).split(", ")]
            if re.search(r"\+\d+ more", found.group(1)):
                return {}
            has = {_ROLES[r] for r in (TM.role_subject(n) for n in names) if r in _ROLES}
            return {"has": has} if has else {}
    return {}


def chat_line(project: str = "", home: Path | None = None) -> str:
    """The next question, ready made, for the tail of the Assistant's prompt. "" when there is none, which is most of the time:
    a message that asks for none of the five kinds costs nothing."""
    chat = _chat()
    turns = _turns(chat.get("items") or [])
    kind = _chat_kind(turns)
    if not kind or not on(home):
        return ""
    said = "\n".join(str(x.get("text") or "") for _, after in turns for x in after if x.get("kind") == "assistant")
    request, session = turns[-1][0], f"chat:{chat.get('id')}"
    kept = _READY.get((session, kind))            # the same words while it still fits: every change re-reads the whole chat
    q = None
    if kept and kept["ask"] not in said:
        g = _state(home)
        if kept["id"] not in _open(g, kind, session)["asked"] and _known(BY_ID[kept["id"]], _facts(kind, request, project, home)) in ("", "mixed"):
            q = kept
    if q is None:
        q = next_question(kind, request, _song_has(chat), session=session, project=project, mark=False, home=home)
        if q is None or q["ask"] in said:         # just asked in words: heard() notes it when the answer comes
            return ""
        _READY.clear()
        _READY[(session, kind)] = q
    best = q["options"][0]
    how = (f"with memory(action='guide', arg='{q['id']}'), which shows it as buttons" if _clickable(chat) else
           "in these words at the end of your reply, as a short list, with \"You decide\" and \"Stop asking me\" as the last two")
    return (f"One question fits this {kind} and nobody knows the answer yet. Ask it once, {q['when']}, {how}: \"{q['ask']}\" "
            + " ".join(f"({i}) {o['label']}{' (recommended)' if o['recommended'] else ''}: {o['does']}" for i, o in enumerate(q["options"], 1))
            + f" Don't wait for it: until they answer, go on with \"{best['label']}\" and say so. Ask no other question about taste with it.")


def card(q: dict, ask_ok) -> object:
    """Show a question in the chat and wait for the click: an option's id, "decide", "stop", or None. THE place to put the
    `choices` card in when the chat has it: this uses the ask card every page has today."""
    lines = [q["ask"], ""] + [f"{o['label']}{' (recommended)' if o['recommended'] else ''}\n  {o['does']}" for o in q["options"]]
    buttons = [(o["id"], o["label"] + (" (recommended)" if o["recommended"] else "")) for o in q["options"]]
    return ask_ok("guide", [q["id"]], text="\n".join(lines), what="guide", options=buttons + [(DECIDE, q["decide"]), (STOP, q["stop"])],
                  timeout=600, title=q["ask"])


def chat_tool(arg: object, ask_ok, project: str = "") -> str:
    """The memory tool's action 'guide': ask the question the prompt gave, and hand back what to do with the answer."""
    qid = str(arg or "").strip()
    q = BY_ID.get(qid)
    if q is None:
        return "There is no such question. The memory notes name the one to ask, when there is one."
    chat = _chat()
    session = f"chat:{chat.get('id')}"
    if not on() or qid in _open(_state(), q["kind"], session)["asked"]:
        return "Don't ask this now. Go on with the work."
    nth = len(_open(_state(), q["kind"], session)["asked"])
    _mark(q, session, None)
    got = card(_tell(q, nth), ask_ok)
    res = answer(qid, got if isinstance(got, str) else DECIDE, project=project, session=session, where="chat")
    return f"{res['say']} Do it that way: {_plain(res['sets'])}. Ask nothing else about taste now."


def _plain(sets: dict) -> str:
    return ", ".join(f"{k}={'/'.join(map(str, v)) if isinstance(v, list) else v}" for k, v in sets.items()) or "as it is"


_WORDS = re.compile(r"[a-z0-9']+")


def _match(q: dict, text: str) -> str:
    """The option a typed reply names: its number, its label, or "you decide" / "stop asking". "" when it says something else."""
    s = " ".join(_WORDS.findall(text.lower()))
    if not s or len(s) > 160:
        return ""
    if re.search(r"\b(?:stop asking|don'?t ask|no more questions)\b", s):
        return STOP
    if re.search(r"\b(?:you decide|your choice|up to you|don'?t care|whatever you think|surprise me)\b", s):
        return DECIDE
    order = _tell(q, 0)["options"]
    m = re.match(r"(?:option |number |nr )?([1-9])\b", s)
    if m and int(m.group(1)) <= len(order) and len(s) <= 24:
        return order[int(m.group(1)) - 1]["id"]
    hits = [o["id"] for o in order if re.search(r"\b" + re.escape(" ".join(_WORDS.findall(o["label"].lower()))) + r"\b", s)]
    return hits[0] if len(hits) == 1 else ""


def heard(text: str, chat_id: str = "", project: str = "") -> bool:
    """A message of the person arrived. When the Assistant's last reply asked the question of this session in words, see whether
    this answers it; and when the last turn changed something, that was a finished session of its kind. True when the message
    was an answer: then it is kept as that, and not a second time as words."""
    turns = _turns(_chat().get("items") or [])
    if turns and turns[-1][0].strip() == str(text or "").strip():
        turns = turns[:-1]                        # the message itself is in the list already
    if not turns or not on():
        return False
    session, kind, last = f"chat:{chat_id}", _chat_kind(turns), turns[-1][1]
    if not kind:
        return False
    said = "\n".join(str(x.get("text") or "") for x in last if x.get("kind") == "assistant")
    took = False
    for q in QUESTIONS:
        if q["kind"] == kind and q["ask"] in said:
            _mark(q, session, None)
            choice = _match(q, str(text or ""))
            if choice:
                answer(q["id"], choice, project=project, session=session, where="chat")
                took = True
            break
    if any(x.get("kind") == "ask" and x.get("what") not in ("guide", "budget", "listen", "scan", "measure") and x.get("answer") == "ran" for x in last):
        _count_chat(kind, session)
    return took


def _count_chat(kind: str, session: str) -> None:
    """A chat counts once per kind, and stays the open session: a second question may still come in it."""
    def count(t):
        done = [str(x) for x in t.get("done") or []] if isinstance(t.get("done"), list) else []
        if f"{kind}:{session}" not in done:
            n = _table(t, "sessions")
            n[kind] = int(n.get(kind) or 0) + 1
            t["done"] = (done + [f"{kind}:{session}"])[-MAX_KEPT:]
    _state()
    TM.change_guide(count)


# ---------------------------------------------------------------- the command (`hypnomix guide`)
def _parser():
    import argparse
    p = argparse.ArgumentParser(
        prog="hypnomix guide",
        description="One taste question at a time on a person's first few sessions, tapering off as the app learns.",
    )
    sub = p.add_subparsers(dest="act", required=True, metavar="next|answer|finished|stop")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print one JSON document")
    nx = sub.add_parser("next", parents=[common], help="the one question that fits now, or none")
    nx.add_argument("--kind", required=True, choices=KINDS, help="kind of work")
    nx.add_argument("--request", default="", help="what the person asked for")
    nx.add_argument("--has", default="", help="comma-separated parts the song has (vocals,drums,bass,guitars,keys_pads,strings)")
    nx.add_argument("--one-file", action="store_true", help="there is only a finished stereo mix, no separate tracks")
    nx.add_argument("--session", default="", help="session id so the same question is not asked twice")
    nx.add_argument("--project", default="", help="song or project name")
    nx.add_argument("--peek", action="store_true", help="look without counting the question as asked")
    an = sub.add_parser("answer", parents=[common], help="record the person's answer (or 'decide' / 'stop')")
    an.add_argument("id", help="question id from `guide next`")
    an.add_argument("choice", help="the word in brackets beside an option, 'decide' (you decide), or 'stop' (no more questions this time)")
    an.add_argument("--session", default="", help="session id")
    an.add_argument("--project", default="", help="song or project name")
    fn = sub.add_parser("finished", parents=[common], help="count a finished session of this kind")
    fn.add_argument("--kind", required=True, choices=KINDS)
    fn.add_argument("--session", default="", help="session id (counted once)")
    fn.add_argument("--has", default="", help="comma-separated parts the song had")
    sub.add_parser("stop", parents=[common], help="stop asking guided questions everywhere")
    return p


def _split_has(raw: str) -> list[str] | None:
    if not raw or not raw.strip():
        return None
    parts = [x.strip().lower() for x in raw.split(",") if x.strip()]
    return parts or None


def main(argv=None) -> int:
    import json
    a = _parser().parse_args(argv)
    try:
        if a.act == "next":
            ctx = {}
            has = _split_has(a.has)
            if has is not None:
                ctx["has"] = has
            if a.one_file:
                ctx["one_file"] = True
            q = next_question(a.kind, a.request, ctx or None, session=a.session, project=a.project, mark=not a.peek)
            if a.json:
                print(json.dumps({"ok": True, "question": q, "guide": on()}, indent=1, ensure_ascii=False))
            elif q is None and not on():
                need = " and ".join(f'"{label}"' for k, label in (("remember", "Remember what I do"), ("guide", "Guide me")) if not TM.settings()[k])
                print(f"Guided questions are off. To turn them on, switch on {need} in Memory & Tastes, in the Assistant.")
            elif q is None:
                print("No question right now.")
            else:
                lines = [f"{q['id']}: {q['ask']}"]
                for i, o in enumerate(q["options"], 1):
                    rec = " (recommended)" if o["recommended"] else ""
                    lines.append(f"  {i}. [{o['id']}] {o['label']}{rec} — {o['does']}")
                lines.append(f"  [{DECIDE}] {q['decide']}  |  [{STOP}] {q['stop']}")
                lines.append(q["meanwhile"])
                lines.append(f"To answer: hypnomix guide answer {q['id']} {q['options'][0]['id']}   (or another word in brackets)")
                print("\n".join(lines))
            return 0
        if a.act == "answer":
            res = answer(a.id, a.choice, source="agent", project=a.project, session=a.session, where="cli")
            if a.json:
                print(json.dumps({"ok": True, **res}, indent=1, ensure_ascii=False))
            else:
                print(res["say"])
            return 0
        if a.act == "finished":
            n = finished(a.kind, a.session, _split_has(a.has) or ())
            if a.json:
                print(json.dumps({"ok": True, "kind": a.kind, "sessions": n}, indent=1))
            else:
                print(f"{a.kind}: {n} finished")
            return 0
        stop()
        if a.json:
            print(json.dumps({"ok": True, "guide": False}, indent=1))
        else:
            print("Stopped asking guided questions everywhere. Turn \"Guide me\" back on in Memory & Tastes.")
        return 0
    except (ValueError, OSError) as e:
        if a.json:
            print(json.dumps({"ok": False, "error": str(e)}, indent=1, ensure_ascii=False))
        else:
            print(str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
