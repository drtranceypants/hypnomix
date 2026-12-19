# HypnoMix review & fix, re-envisioned: "polish the edges, keep the person"

## The one rule
Every fix must be smaller than the problem it solves, and smaller than the listener's threshold of noticing it.
The AI is the second engineer in the room, not the artist: it fixes what the artist would fix if they had the time,
and leaves everything that is a choice.

## Three questions before any change
1. **Is it a mistake or a choice?** A mistake is inconsistent with the player's own habit (one late clip among on-time
   clips; one flat note in a phrase sung in tune). A choice is consistent (a singer who always scoops; a drummer who
   always lays back). Measure each person against *themselves first*, the band second, the grid last.
2. **Would a listener notice the fix?** Pitch: move only the note centre, keep vibrato/scoops/drift; pull partway.
   Timing: move whole clips/phrases partway toward the band; never touch the micro-timing inside them.
   Level: S-curves, small steps. If the fix is audible as a fix, it is too big: shrink it or ask.
3. **Is the harmony certain?** Pitch targets come from the chord under the note (per section, smoothed over time), then
   the section's key, then the nearest note. Not sure → ask, never guess.

## Defaults, by mode
| | Simple ("Improve the mix (measured checks)") | Advanced |
|---|---|---|
| Questions | genre (pre-filled), polish (Keep it raw → Radio polish) | full intake: references, pitch/timing amounts, loudness, vocal level, brightness, "work with me" |
| Fixes applied without asking | technical only: clicks, level jumps at cuts, true-peak, hiss under threshold, clearly displaced clips, clearly off notes with a certain chord | none — every fix kind is offered; "work with me" asks before each kind |
| Ambiguous pitch / timing | left as performed, listed at the end | asked |
| Plug-ins | recommended list per track + Master, all ticked, untick any | same, plus settings per plug-in |
| Your taste | used automatically if trained | shown as traits; each can be kept or dropped |

## Taste: build on it, don't overwrite it
Taste training reads the person's own finished songs and sets, and turns them into ranges (vocal level against the
band, width, reverb, brightness, loudness, how tight their harmonies sit). Fixes move a song *toward the middle of the
person's own range*, never past it and never toward a generic target when the person's range exists. References
are a direction, not a destination: match tone and loudness partway.

## The humanity budget (measured after every fix pass)
A pass is rejected (rolled back, or shrunk) when it costs more humanity than allowed:
- vocal vibrato depth/rate retained ≥ 90 %, pitch jitter retained ≥ 80 %, note transitions retained;
- per-hit timing spread inside a track retained ≥ 85 % (no quantise-by-accident);
- crest factor / dynamics per section within 1.5 dB of the original unless the person chose "Radio polish";
- no new formant shift, no added clicks (re-scan the result).

## Speed
Fast mode is a mix and master *as it is*: read the set, balance, master, recommend plug-ins — no slow repair checks.
The deeper modes run their checks in parallel, cache every render and analysis by content, and re-run only what a
change can affect.

## Reversibility
Original sets are never written. Every fix writes a new version; `hypnomix history` undoes any single item. Every
default changed tonight has a pref that brings the old behaviour back (listed in the morning report).
