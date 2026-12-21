# Working inside Live: the probe, the song card and A/B

Everything in this guide happens in Ableton Live with three small Max for Live devices, while the HypnoMix app
runs in the background. Nothing is rendered or exported to make a measurement or a comparison, and the set you
work in is never changed by HypnoMix: every change still goes through the review and lands in a new set.

| device | where | what it does |
|---|---|---|
| **HypnomixProbe** | last on every track (and on returns, groups) | measures the track after all its plug-ins; you say what the track is, its priority, and whether it is protected |
| **HypnomixMain** | on Main | measures the mix; the song card (genre, key, scale, chords, loudness target, ceiling, limiter character, amount); a mastering chain of Live's own devices (build, match the target, save as a template); Record and review before export |
| **Hypnomix** | on any track | follows the review in the app: jumps Live to each finding, Approve / Skip, and A / B / Blind in an A/B set |

Make them once:

```bash
hypnomix probe device      # HypnomixProbe + HypnomixMain
hypnomix device            # Hypnomix (the review device)
hypnomix app               # keep it running while you work
```

They appear in Live's browser under User Library → Presets → Audio Effects → Max Audio Effect → Hypnomix.
Max for Live is needed (Live Suite, or the add-on). All three are pass-through: audio is untouched (the probe on
Main changes level only while you A/B with loudness matching on).

## 1. Put the probes in

No dragging needed. Tick **Live devices** when you start the first pass in the app (it's on by default for a Live
set), or run:

```bash
hypnomix probe insert "Song.als"        # → "Song (hypnomix devices).als"
hypnomix scan "Song.als" --devices      # or the same as part of the first pass
```

The new set has HypnomixProbe last on every track, group and return, and the Hypnomix review device and HypnomixMain
on Main; your set is not touched, and a copy made earlier is never overwritten ("… 2", "… 3"). Every probe starts at
"auto". Install the devices once first (`hypnomix device` and `hypnomix probe device`), then open the new set.
`--probes-only` puts just the probes in (one on Main too). A probe you already placed is copied as it is.

## 2. Tell it what things are

On each probe:

- **What it is:** lead vocal, harmony, double, backing vocals, kick, snare, drums, percussion, bass, guitar,
  acoustic guitar, piano, keys, synth, strings, pad, brass, fx, other, or **auto** (the scan works it out by sound).
- **Priority:** *focus* (others give way to it in a frequency fight), *background* (it gives way), or normal.
- **Protect:** on means no change to this track is applied without asking again.

On HypnomixMain (the song card):

- **Genre**, **Key** and **Scale**. Tuning and harmony tools use this key as confirmed by you. Modes are tuned with
  the notes of the major key they share (A dorian = the notes of G major).
- **Chords:** type them and press Enter (for example `| Am | F | C | G |`). They are kept by the app, matched to
  the song by its track names, so they come back when you open the set again.
- **Target LUFS**, **Ceiling dBTP**, **Limiter** (clean, punch, loud) and **Amount %**: the loudness checks and the
  mastering proposals use these instead of your general preferences.

The menus are Live parameters, so they are saved in the set and can even be automated. `hypnomix scan` reads them
from the saved set; `hypnomix probe cards SET.als` shows what it reads.

## 3. Measure while you play

In the app's **Live** tab every probe shows its loudness, peak, tone and stereo width as Live plays. Press
**Record**, play the song or a section, press **Stop**: a review is made from what was heard:

- frequency fights between tracks while they play together (band, how often, who gives way: your priority wins)
- the lead vocal's level against the band section by section
- a low end that is not mono; a mix that is too wide
- Main's loudness and sample peak against the song card
- tracks running over 0 dBFS into what comes next

From a terminal: `hypnomix probe listen --bars 49-64 --play` (Live plays those bars through AbletonOSC), or
`hypnomix probe status`.

How it measures: K-weighted loudness with the BS.1770 filters at Live's sample rate (checked against a
reference meter within 0.04 LU), sample peak per channel, 8 bands (the same as `match`), L/R correlation overall
and below 120 Hz. Ten blocks a second, with the song position, so each number has a bar. The probe sits before
the fader; the fader is read and added.

## 4. A/B every fix inside Live

```bash
hypnomix abset "hypnomix-out/scan/Song"       # or: Build A/B set for Live, in the app's review
```

writes `Song (A-B).als` next to the original. In it, each proposed fix sits next to what you have, switched off:

- a device change: a copy of the device with the new settings, named `B · <finding id>`, off
- a clip or mixer change: a copy of the track with the fix, named `<track> · B <finding id>`, muted
- a track the fix adds: muted; a track it removes: muted in B

Close the original, open the A/B set, put the Hypnomix device on any track. For the finding you are on:

- **A · now** / **B · fix** switch instantly, with every plug-in playing
- **Match on**: with HypnomixMain on Main, B is turned up or down to A's loudness while it plays
- **Blind**: X and Y are A and B in random order; choose with **I like X / Y**, then it tells you which was which.
  Choices are kept (`blind.json`) and shown in the review.

Moving to another finding puts the last one back to A. The A/B set is for listening; approving happens in the
review and Apply writes the real new set from the original.

You do not need Live to hear most fixes first: `hypnomix ab` writes level-matched before / after clips for clip fixes,
tuning, timing nudges, frequency-fight cuts and changes to a Compressor, Glue Compressor, Gate, EQ Eight, Utility,
Limiter, Saturator, Delay or Reverb. For a device those clips are HypnoMix's **model of the device, not Live itself**,
and say so (Saturator, Delay and Reverb are simple approximations). The A/B set above plays the real devices, so use
it for anything `ab` could not preview (a rack, another Live device, a plug-in, a return track) and to confirm the rest.

## 5. The mastering chain on HypnomixMain

HypnomixMain has a **Mastering chain** column. It builds the chain out of Live's own devices, in an Audio Effect
Rack called **HypnoMix Master** just before HypnomixMain on Main, so the meters and Record and review hear the
mastered sound. Open the rack and change anything: move, swap, add, remove or switch off devices.

| Stage | Device | Starts as |
|---|---|---|
| Tone | EQ Eight | low cut 12 dB/oct at 25 Hz; low shelf 90 Hz, bells 300 Hz and 3 kHz, high shelf 10 kHz, all at 0 dB |
| Glue | Glue Compressor | 2:1, attack 30 ms, release Auto, threshold -12 dB, Range 3 dB (never more than 3 dB) |
| Tame | Multiband Dynamics | off: switch on when one band jumps out in places |
| Warmth | Saturator | off: Soft Sine, 1.5 dB drive, 30 % wet |
| Width | Utility | bass mono below 120 Hz, width 100 %, DC filter |
| Limiter | Limiter | ceiling from the song card (true peak where offered), gain 0 dB until Match target |

- **Build chain**: builds the template chosen in the menu (the stock one above, or one you saved). If a Hypnomix
  Master rack is already there, it asks you to press again before replacing it.
- **Match target**: play the loudest part; it listens after the chain and turns the Limiter's Gain until Main
  lands on the card's Target LUFS (up to four rounds of about 8 s). It works with any chain before HypnomixMain
  that has a Limiter, yours included.
- **Save**: type a name and press Save. Whatever is before HypnomixMain is kept as a template, your edited
  HypnoMix Master or a rack of your own, with every setting of Live's own devices and racks. Plug-ins, Max for
  Live devices and macro mappings cannot be rebuilt through Live's API, so they are listed as left out. Templates
  are files in `~/.hypnomix/master-chains/` (the app must be running); `hypnomix probe chains` lists and shows them.
- While the rack is the one HypnoMix built, it follows the song card: Ceiling sets the Limiter's ceiling, and the
  Limiter character sets lookahead and release (clean 6 ms, punch 3 ms, loud 1.5 ms with manual release) and the
  Glue attack (loud: 10 ms). A rack of your own is never changed, except the Limiter Gain by Match target.

Building needs Live 12.3 or later (Max for Live can insert devices from then on).

## 6. Review before export

Press **Record and review before export** on HypnomixMain. Live plays; the device records Main exactly as you
hear it (32-bit float, a real-time bounce) while every probe listens. When Live stops (or you press Stop) the app
runs: the live findings, loudness and true peak of the recording against the song card, `qc`, `translate`, and
`master --plan` with the card's target, ceiling, limiter character and amount. The review opens in the app.

Live's own Export makes the final file: no device can start an export in Live.

## 7. Device and plug-in inventory (read-only)

To inspect every device and plug-in parameter in a saved `.als` without opening Live, run:

```bash
hypnomix inventory "Song.als" --json inventory.json --md inventory.md
```

It reads every track (audio, MIDI, group, return, Main) in chain order: stock device parameters with automation flags, rack chains and 16 macro controls with mappings, Max for Live patch paths, and third-party plug-ins (format, vendor, VST3 class id, AU four-char codes, plain XML parameters, and opaque state blobs reported only as byte count and SHA-256).

## 8. Companion Max for Live Suite Devices

Four additional Max for Live Audio Effects integrate HypnoMix directly into Ableton Live's track strip (drag from **User Library -> Presets -> Audio Effects -> Max Audio Effect**):

- **HypnoMix AI Chat** (`hypnomix chatdevice`): floating AI assistant chat window inside Live with 3-tier permissions and per-turn undo.
- **HypnoMix AI Arranger** (`hypnomix arrangerdevice`): AI part generation and loop redo inside Live.
- **HypnoRemix** (`hypnomix remixerdevice`): 19-control remix strip, autonomous critic ratchet, HypnoMaster export, and 64-pad micro-sample slicer. A new kit is built in a temporary folder and only then replaces the old pads, so a failed build leaves your last kit alone; sources longer than 15 minutes are skipped and listed.
- **HypnoMix Snapshot A-B** (`hypnomix abdevice`): standalone A/B/C/D whole-set mix snapshots with loudness-matched trim. Press Store A (or B, C, D) to save the mix, then press a slot to bring it back. Recall follows each track by identity, so inserting a track in between is safe; a track that was deleted or renamed is skipped and counted. Snapshots last until the Live set is closed.

### HypnoRemix in plain words

- **Generate** adds new tracks named `[HypnoRemix] ...` and never touches your own clips. The first time you press Generate or Ratchet, HypnoRemix saves your mix (levels, pans, mutes). **Restore Mix** puts every track back to that saved mix, even if you have moved or deleted tracks since, and the next change saves a fresh copy.
- **Ratchet** listens to a short capture, then nudges levels. Across all its passes a track never moves more than 3 dB from the saved mix, and pad or reverb moves only touch HypnoRemix's own tracks. If a vocal group and its tracks inside both match, only the group moves. Plain "Lead Guitar" or "Lead Synth" tracks are not treated as vocals.
- **Capture first**: play the song while it captures. A silent capture is refused ("Capture was silent - play the song while capturing") instead of adding quiet stems.
- **Master** captures the whole song (the loop region if looping is on), then runs HypnoMaster and shows the measured loudness and true peak. If HypnoMaster is not available it says "Quick master" and the file is named `..._QuickMaster`. The WAV and MP3 share one version number, nothing in `~/Desktop/HypnoMix/Ableton_Live_M4L/` is ever overwritten, and the MP3 is reported only if it really exists.
- **Tuning** is gentle by default: 35 percent, only notes more than 20 cents off, never more than 25 cents of shift.
- **Release Gate**: the critic runs all 10 Release Gate checks for everyone, and the report says how many really ran. Each pass nudges only HypnoRemix's own layers and your vocals, about halfway toward the target, and never more than 3 dB in total from your saved mix. Loudness is left to the master, so a loud or quiet capture is reported but no fader moves for it. Some checks only point to places to listen ("Listen at 1:03 - ..."); those never block a pass. When nothing a fader can fix is left, the critic stops instead of capturing again, shows the first thing to fix by hand ("Ratchet done, fix by hand: ..."), and writes every note to the Max console. A message too long for the device is shortened there; the Max console has all of it. If the full gate can't be loaded it says "2 basic checks passed - full Release Gate not installed" instead of claiming all 10. The critic listens to a 20-second section, so it skips the check on how the song starts and ends; Master runs that one on the whole song. The critic also remembers what it measured on the last pass: if changing the remix level changed nothing for a problem (say the mud comes from your own tracks), it stops moving faders for that problem for the rest of the run and tells you, instead of capturing again for nothing. Each part of the tone (mud, sub, harshness) is followed on its own, so a thin low end it can't fix doesn't stop it fixing the mud. After each move it reads your faders again, so it knows which remix tracks already sit at the 3 dB limit. A measurement that failed (it came out as "not a number") is skipped and never moves a fader, and a capture with no usable sound counts as silent. A capture shorter than 3 seconds is not judged at all: the device shows "Too short to judge: record at least 3 seconds", no fader moves, and the run stops (the device records 20 seconds, so this only shows up when a capture is cut short). When there is no vocal track it can lift, the remix layers make the whole vocal move in one go. HypnoDAW's Remix Mode runs these same checks and moves on its own render before it adds the remix tracks.
- **Master check**: after the master is made, the export runs the Release Gate on the finished master and reports the result. If an MP3 was written, it is decoded again and its true peak is measured; if it goes over 0 dBTP, the note tells you to lower the loudness target. The Quick master also keeps its true peak at or under -1 dBTP.
- **No Python?** The device tries its own Python, then `python3` on your PATH, and shows "Bridge: Offline (no Python)" and says how to install Python 3, instead of crashing Max.
- **Safety**: HypnoRemix's helper only answers requests from this Mac (the device itself). Web pages can't send it commands, and it only opens audio files (WAV, AIFF, FLAC, MP3, M4A, OGG) up to 15 minutes long. Running it for another computer (`--allow-remote`) needs a shared password in `HYPNOREMIX_TOKEN`. When it copies a 64-pad kit into your kits folder, the old pads are replaced only after every new pad has been copied.
- **Old device name**: installing or updating HypnoRemix moves a leftover `HypnoMix Remixer` folder (if it holds only HypnoMix's own files) into `~/.hypnomix/backups/`, so you do not see two devices.
- **Track volumes** follow Live's own fader curve, read back from a real track in Live 12 (2026-12-19): 0 dB is 0.85 and about 0.025 per dB from -18 dB up to +6 dB, and below -18 dB the same curve Live uses (for example 0.25 is -28.8 dB).
- **HypnoMix app closed?** The device checks for it every 4.5 seconds and picks it up again within that time once it opens.
- Loaded in Live 12 on 2026-12-19: the device, its track reading and its fader curve. Its Python helper starts through Node for Max, so if Max's console says "Node for Max process manager quit", quit and reopen Live; that check is still to do.

## Limits (to verify on your machine)

- HypnoMix's list of tested versions is Live 11 and Live 12 (the checks on real sets so far were in Live 12). A set saved by a newer major version of Live is read with one warning line, and the tools that write a new set refuse it unless forced (`HYPNOMIX_FORCE_LIVE_VERSION=1`, or `--force-live-version` on a command that has it).
- Tested in Live 12 Suite on a real set (2026-11-25): the probe and HypnomixMain measuring playback, the menus and song card reaching the app and `scan`, A / B / Blind and loudness matching on an A/B set, and Record and review before export. Not yet tested: the track-copy switch for clip fixes by ear, and Live 11 on a real set.
- The mastering chain was tested in Live 12.4 (2026-11-25): Build, the song card's ceiling and character, Match
  target (it settled at -9.9 LUFS for a -10 target), Save, and building again from the saved template. Live loads
  your own default presets when HypnoMix adds a device or a rack: Build empties the rack first, and sets the values
  listed above on top of your default device presets (anything it does not list keeps your preset's value). Any
  control it cannot find is named in the device after Build, so you can set it by hand.
- Written by HypnoMix (and structure-checked by `fix`, `handoff` and `colour --apply`), but **not yet opened in Live**: the EQ Eight band that an approved
  frequency-fight cut adds (`masking`, `fix`), the `Song (handoff).als` with locators (`handoff`), and the sets that
  `colour --apply` writes. Open each in Live and listen before you keep it.
- The probe's loudness is measured on 100 ms blocks with the BS.1770 gate; short sections read slightly
  differently from a full-file meter. Peaks are sample peaks: use `measure` on a bounce for true peak.
- Record and review writes a 32-bit float WAV with Max's `sfrecord~` into `~/Documents/Hypnomix/bounces/`.
