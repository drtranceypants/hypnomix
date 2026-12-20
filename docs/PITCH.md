# Natural pitch correction

How `hypnomix tune` fixes notes so nobody hears the fix: what the well-known tuning tools do, what HypnoMix
copies from them, and how we measure that a fix stayed natural.

## What the well-known tuners teach

**Note-by-note editors.** Every note has three layers: the *pitch centre* (the note you hear), *pitch
modulation* (vibrato and fast wobble) and *pitch drift* (slow wander through the note). Their "correct pitch"
step moves the centre toward the nearest note by a percentage and can flatten drift on its own, leaving the
vibrato alone. Note transitions (the slide from one note into the next) are their own control, so a fix never
turns a scoop into a step.

**Real-time auto-tuners.** A *retune speed* sets how fast a note is pulled to the target (fast = the robot
effect). A *humanize* control slows the pull on long, held notes so they keep their natural movement. A
*flex* control leaves notes alone when they are already close to the target and only works on notes that
wander off. Vibrato depth gets its own knob. *Formant* (and throat) controls keep the voice's tone when the
pitch moves. An automatic key finder listens to the music and sends the key and scale to the tuner.

**Guide-alignment tools.** A guide vocal sets the target: each note's pitch follows the guide's centre, with
separate amounts for centre and variation, so doubles sit with the lead instead of on a grid.

**Channel-strip tuners.** Real-time correction with a speed knob, a note-transition setting, formant handling
and a scale or key. The easy setups use the song's key; the careful ones use the chord.

**Chord and key recognition.** The proven recipe is a chord template matched against the music's *chroma*
(how much of each of the 12 notes is sounding), smoothed over time with a hidden Markov model and Viterbi
decoding so chords don't flicker. That reached roughly 74-81% accuracy in the MIREX evaluations. Deep
networks now do better on big chord vocabularies, but the smoothed template method stays reliable for simple
pop harmony and runs fast with no model download. Key is read over a window of bars so a key change in the
bridge gets its own key.

## What HypnoMix adopts

| idea | from | in HypnoMix |
|---|---|---|
| move only the pitch centre | note-by-note editors | each note's centre (the median of its steady part) is moved; vibrato, wobble, drift and slides ride on top untouched |
| leave close notes alone | the flex control | notes within 20 cents are not touched (`--threshold`) |
| gentle pull | retune speed / humanize | 35% of the way to the target by default (`--amount`), at most 25 cents (`--max`) |
| long notes get the full fix, short ones less | humanize | notes under 0.15 s are left alone (`--ornament`); the amount grows to full at 0.40 s (`--full-length`) |
| smooth edges | note transitions | the fix fades in and out with S-curves, and only the moved notes are replaced |
| keep the tone | formant / throat | Rubber Band with formants preserved |
| target from the harmony | automatic key finders, chord-aware tuners | a chord and key timeline per half bar (below) |
| never change timing | all of them | no time stretch: the fix is pitch only |

### The harmony timeline

`hypnomix harmony INSTRUMENTAL.wav --set SONG.als --out harmony.npz` reads the chord on every half bar and
the key of every section, each with how sure it is. It uses the instrumental's chroma with HMM smoothing,
the key read over 8-bar windows, and the MIDI clips in the set when there are any. It also writes a plain
text list you can read.

Each note's target is picked in this order:

1. a **chord tone** of the chord under the note,
2. else a **scale note** of the section's key,
3. else the nearest note, only when the chord is clear and the note is short and passing.

When the nearest note clashes with a clear chord, the note is **asked about** and left as sung. When the
chord and key are both unclear, the note is **left as sung** and listed. Nothing is guessed. A note that is
up to 45 cents off is fixed (still gently) only when a clear chord or key confirms the target
(`--confirmed-max`). Before this, the notes that were most off were the ones left alone.

The full mix pipeline (`hypnomix fix`) uses the harmony timeline on its own.

## Did it stay natural?

`hypnomix naturalness BEFORE.wav AFTER.wav` (and a line at the top of every tune report) compares the
notes that moved (by more than 3 cents) before and after:

- **in tune**: how far the moved notes were from their target, before and after, in cents
- **vibrato kept**: depth after / before (100% = untouched) and any change in its speed
- **wobble (jitter) and drift kept**: the small fast and slow movements that make a voice sound human
- **slides kept**: how steep the moves between notes are, after / before
- **voice colour moved**: the change in the vocal's tone shape (formants), in dB; under 1 dB is not heard
- **worst dip / worst click**: the biggest level drop and the biggest high-frequency burst at the edits

### Measured on Take Me Back (lead + a harmony) and a synthetic test

Default settings, old against new, moved notes only:

| phrase | old: moved | new: moved | new: in tune | vibrato kept | voice colour |
|---|---|---|---|---|---|
| synthetic | 1 (6 flagged) | 4 | 27 -> 18 c | 100% | 0.08 dB |
| lead 1:00 | 3 | 4 (2 asked) | 31 -> 29 c | 99% | 0.27 dB |
| lead 3:20 | 0 (19 flagged) | 9 | 36 -> 27 c | 101% | 0.26 dB |
| lead 7:00 | 3 | 6 | 28 -> 25 c | 99% | 0.31 dB |
| harmony 3:20 | 2 | 5 | 29 -> 20 c | 99% | 0.28 dB |
| harmony 4:30 | 3 | 3 (3 unclear) | 39 -> 29 c | 99% | 0.42 dB |

Slides were kept at 100% everywhere. On the real vocals the worst level dip at an edit was under 1 dB, and the
worst click was under 2.5 dB. The synthetic test shows one 4 dB dip in a single 20 ms window, where its very sharp
note ending is smeared by a few milliseconds. With `--amount 1` the moved notes land within about 2-18 cents, and the
voice colour moves 0.5-0.75 dB with vibrato kept at 92-108%. That is still natural, but it's for when you
want it tighter.

## Speed

Pitch tracking now uses a faster but exact version of the same smoothing pass. On a 9-minute lead it takes
38 s instead of 119 s, and the result is the same to the last bit. The check after the fix re-reads only
the parts that changed.

## Going back to the old behaviour

| new default | way back |
|---|---|
| targets from the chord and key timeline | `--targets nearest` (or `HYPNOMIX_TUNE_TARGETS=nearest` for `hypnomix fix`) |
| short notes left alone, partial fix up to 0.4 s | `--ornament 0 --full-length 0` |
| confirmed notes fixed up to 45 cents off | `--confirmed-max 0` |
| fast pitch tracking | `HYPNOMIX_TUNE_FAST_VITERBI=0` |
| pitch candidates for all frames at once (same numbers) | `HYPNOMIX_FAST_PYIN=0` |

The tuning guide: [Vocal production](guides/04-vocal-production.md).
