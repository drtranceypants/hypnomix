# Tempo and variety: five tools

All five read a saved Live set (or an audio file), write only **new** files, run `hypnomix check` on every
set they write, and can be previewed without opening Live. Nothing here snaps a performance to a grid.

| you have | you want | tool |
|---|---|---|
| a take played without a click | to know its tempo, bar by bar | `tempomap TAKE.wav --click CHECK.wav` |
| | the take on Live's steady grid | `tempomap SET.als --track T --conform --apply NEW.als` |
| | the take on a HypnoMix Studio session's steady grid | `tempomap SESSION.ardour --track T --conform --engine` |
| | Live's grid to follow the take | `tempomap SET.als --track T --follow --apply NEW.als` |
| | the best loops in it, lined up to try | `loops SET.als --track T --apply NEW.als` |
| a take played to a click, a bit loose | it tighter, still human | `tighten SET.als --track T --apply NEW.als` |
| a finished song on a rigid click | it to breathe between sections | `breathe SET.als --mix MIX.wav --preview OUT.wav` |
| a song whose loops repeat too much | variety from takes you never used | `variations SET.als` |

## The order that works

1. **Check the map by ear before anything else.** `tempomap --click` writes the take with a click on the
   beats it found. If fewer than half the beats sit on a real hit, the tool says the map is guesswork and
   refuses to write a set from it. Correct it with `--bpm`, `--half`, `--double`, `--downbeat SECONDS`.
   Which beat is "one" is a guess (a kick on 1 and 3 looks the same both ways): the person confirms it.
2. **Preview, then apply.** `tempomap --conform --preview`, `tighten --preview` and `breathe --preview`
   render the result offline (the audio stretched along the same time map, pitch unchanged). It is close
   to what Live will play, not identical: Live's own warp modes do the final stretching.
3. **Open the new set in Live and listen.** Only Live confirms that a written set opens and sounds right.

## What each one changes

- **tempomap --conform**: warp markers on the take's bar lines (or beats); the take starts on a bar line.
  Markers on bar lines keep the feel inside each bar exactly as played.
- **tempomap --follow**: tempo automation, one value per bar; the take is left unwarped. Every warped clip in
  the set follows the new tempo; unwarped clips do not.
- **loops**: adds looping clips to empty Session slots of the take's track. The Arrangement is untouched.
  Windows where the beat was filled in rather than played are never offered. In HypnoMix Studio, `loops
  SESSION.ardour --track T --cues` (or `loops TAKE.wav --cues`) puts them into the clip slots of a track "T
  loops" (a new one, or the empty slots of one already there) in the session the engine has open, over MCP
  (`cue_set_clip`): looping, launched on the bar, stretched to the session tempo from their length in beats (bars
  times the session's own beats per bar; a session whose bar is not a whole number of quarter notes, or whose
  meter changes, needs `--bpb`). While any slot of a track holds a clip (launched or not), that track's
  Arrangement does not play, which is why they never go on the take's own track. `--engine URL` (else
  `HYPNOMIX_ENGINE_URL`, else 127.0.0.1:4820). With a session file, the engine must have that very file open (a
  same-named copy in another folder is refused); a loop that finds no empty slot makes it exit 1. HypnoMix then
  shows the session as unsaved: save it to keep the clips. `--cues` needs the HypnoMix Studio (beta) engine add-on
  (can be added on Apple-silicon Macs; not available on Intel Macs or Windows yet; docs/APP.md, DAW mode); nothing
  written for Studio has been judged by ear.
- **tighten**: a warp marker on every hit. Hits within `--keep-within` ms stay put; the rest move
  `--strength` of the way (0.1 to 0.9, default 0.5; a full snap is refused). Unwarped clips get warp
  switched on first (they play the same). On a REAPER project it writes a stretch marker on every hit instead,
  into a new `.rpp` in the same folder; items that already have stretch markers, loop past their file's end or are
  not audio are skipped and named, and a project with a tempo envelope is refused. Unit-tested on synthetic
  projects only: a run in REAPER is still to do, and it is not judged by ear.
- **breathe**: tempo automation by section (at most -2% to +2.5%), with a glide into each section. Unwarped
  clips would drift, so it lists them and writes nothing unless `--warp-clips` is given. The song's length
  changes: anything cut to the old audio (a video) will no longer line up.
- **variations**: finds parts that repeat the same whole-bar loop, and unused material that fits it: other
  stretches of the same recording, and other takes of the same part in the project's `Samples/Recorded`
  that the set no longer uses (matched by the recording's name, locked to the song's tempo). Each part gets
  a new track next to it, in the same group, with the same devices, **switched off**. Turn it on to hear the
  variation over the mix; delete it to undo. `--mode replace` builds a full alternate part instead.
  Takes that do not lock to the song's tempo are reported, not used: try `loops` on them.
  A HypnoMix Studio session is read the same way (regions pasted again and again are the repeats; regions do not
  loop). Nothing is written into it: `variations SESSION.ardour --cues` puts each proposal's A (the loop) and B
  (the unused take; with `--mode layer`, loop and take together) into clip slot pairs on a track "<Part>
  variations" next to the part (a new one, or the empty slots of one already there), so launching A then B
  switches on the bar line. The engine must have that very session file open, and HypnoMix then shows the
  session as unsaved: save it to keep the clips.

## For an AI agent

- These are taste tools. Offer them, do not run `--apply` unasked. Show the report and the preview files first.
- Say "measured" for fit and steadiness scores; the person decides by ear.
- Before `breathe --apply --warp-clips`, tell the person which clips will have warp switched on, and that
  exposed vocals can pick up warp artefacts.
- `tighten` and `variations` need a constant tempo; run them before `breathe`, not after. `variations` on a HypnoMix Studio
  session also needs one time signature (it stops when the meter changes). Bar numbers count quarter notes per bar
  from the time signature (6/8 is 3 quarters a bar, 5/8 2.5), in HypnoMix Studio sessions, REAPER projects and Live
  sets alike; a session whose meter changes gets a warning, since its bars after the change are not exact, and its
  A/B level match then trusts only positions given in seconds.
- Opened in Live 12: a `tighten` set and a `breathe` set (with `--warp-clips`) load with every sample online,
  and Live reads the new tempo at the right bars. Nobody has judged them by ear yet: listen for warp artefacts.
- Not yet verified in Live (say so): the sets `tempomap`, `loops` and `variations` write. They pass the
  structural check and the offline previews measure as intended; opening them in Live is the remaining test.

## Related tools

- `timing` (first-pass check) fixes only the hits that disagree with the band, on the song's detected grid.
  `tighten` is the whole-take version for when you want a part tighter overall.
- `borrow` offers clips from the song's original project; `motion` offers effect moves for the same
  repetitive stretches; `colour` offers a new timbre (width, grit, space, movement, an octave copy) where a part and the
  mix repeat themselves. Like `variations`, all three arrive switched off or as review items. `colour` has not yet been
  opened in Live or REAPER (see guide 5).

## In HypnoMix Studio

`tempomap --follow` and `breathe` take a HypnoMix Studio session (`.ardour`, or its folder) as well as a Live set. The
map becomes tempo points (`project/ardour_automation.py`): a step is a new point, a glide a tempo **ramp**, which
HypnoMix Studio plays as a tempo changing evenly beat by beat (the same line `breathe` plans), and the last point never
ramps. `--engine [URL]` writes it into the open session (`tempo_set_points`, replace-all: one undo step; the engine
must have this very session open); `--apply NAME.ardour` writes a new snapshot in the session's folder, with each
point's position, BBT and ramp factor computed as the engine stores them, and a structure check (only the tempo
points may differ; music-time regions move with the bars, audio regions must not). A session with meter changes, a
meter that is not x/4, or BBT markers is refused. An audio region keeps its time when the tempo changes, unless it
**follows the tempo** (Follow tempo in the clip detail, or the Assistant, on an engine with live warp): then the engine
re-places and re-stretches it with every new map, heard at once, and undo puts it back exactly; the region's own beats
stay on their bars, so a played part keeps its feel (it is never pulled onto the grid). So: `--follow` (the grid follows
a take played without a click) leaves the take as played, refuses a take that itself follows the tempo, and stretches
the other regions that follow it; `breathe` makes the grid, MIDI and the regions that follow the tempo breathe, and asks
for `--grid-only` only when a region keeps its time (it names how many). A region that follows the tempo is re-placed by
the engine only, so with one in the session the map goes in with `--engine`, not `--apply`; the reply says how many
regions were re-placed. `--conform --engine` (an engine with live warp; `project/ardour_warp.py` reads that from its
tool list, and an older engine is refused with the reason) puts live warp anchors on the take's bar lines (or beats,
`--per beat`) so it plays on the session's steady grid: its first full bar moves to the nearest bar line, one undo step,
heard at once, nothing rendered, the region keeps its id; `--warp-mode crisp` (the default, drums), `mixed` or `smooth`.
A take that is warped already, a session whose tempo changes, or unsaved changes in the open session are refused.
HypnoMix reads a session's ramps exactly too (`project/ardour.py`), so bars and music-time positions after a ramp are
right, and it reads each region's warp: a live warp's anchors are followed in the checks' renders, and a region that
follows the tempo is named in the scan.

## Limits

One time signature per take (`--bpb`). Long silences and free-time passages are bridged at the last tempo.
`variations` skips clips with bent timing (several warp markers at different speeds) and only matches spare
takes by recording name; point it at other folders with `--takes`. "Fits" is a harmony and level measure,
not a judgement of the playing.
