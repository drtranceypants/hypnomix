# The open .logicx project: live readback and small moves (beta)

`hypnomix logic` reads the project that is open in the DAW whose projects are `.logicx` packages (a commercial DAW for
Mac), live, and makes small approved mixer moves in it. It is a beta: built and unit-tested, with the limits below.
HypnoMix's own reader of the saved package (`hypnomix import`, `hypnomix/project/import_logic.py`) stays what reads
saved `.logicx` files into HypnoMix Studio — and in v1.3.2 carries installed third-party AU (or VST3 twin) software
instruments and effects, trimmed MIDI region lengths with loop unrolling, region mute flags, overlapping crossfades
(plus 10 ms de-click edge fades on raw splices), Track and Master Volume/Pan/Mute automation, matched Aux reverb return
buses and sends (with 100%-wet HypnoMix Reverb stand-ins using preset decay times), and an automatic **Song Start**
marker for cycle-offset arrangements. The live link below adds what the open DAW shows now.

## What you need

- macOS 14 or later, and the DAW (checked against version 13.0; see "What was checked").
- The **logic-pro-mcp** server (MIT, https://github.com/MongLong0214/logic-pro-mcp), built by you, outside HypnoMix:

  ```
  git clone https://github.com/MongLong0214/logic-pro-mcp
  cd logic-pro-mcp && swift build -c release
  export HYPNOMIX_LOGIC_MCP="$PWD/.build/release/LogicProMCP"
  ```

  HypnoMix looks for it in `HYPNOMIX_LOGIC_MCP`, then `<HypnoMix home>/logic-mcp/LogicProMCP`, then `LogicProMCP` on the
  PATH (`--server PATH` overrides all three). HypnoMix does not ship or download it.
- Permissions, granted in System Settings → Privacy & Security to the program macOS asks about (the terminal or app
  that runs `hypnomix`, or the server binary itself; `hypnomix logic status` names it): **Accessibility**,
  **Automation** for the DAW and for System Events, and keyboard-event posting. Only you can grant them. A rebuilt
  server binary is a new program to macOS and may need them again.

## Commands

```
hypnomix logic status                    is the DAW running, which project, which permissions are missing
hypnomix logic read                      tracks (fader in dB, pan, mute, solo), tempo, markers, beside the saved file
hypnomix logic read --plugins            ... and each track's insert chain
hypnomix logic read --params             ... and the readable parameters of stock inserts
hypnomix logic set "Lead Vox" --db -1.6  one fader move (or --to-db N, --pan N, --mute on|off)
```

Every command takes `--json`.

**read** puts the live values beside HypnoMix's read of the saved package (the path the DAW reports, or `--file
PATH`; `--no-file` skips it) and flags each disagreement: a fader more than 0.5 dB apart, a pan more than 0.05 apart, a
different mute, a different insert list. A disagreement is not an error by itself: an unsaved change, automation and a
misread on either side all look alike, so both values are shown and the call is yours. Live tracks pair with the
file's by name when the name is unique, else by position (a new project's tracks are all called the same). The file
also keeps objects with no track header: the preview player, the metronome and the output strips are listed as
internal and not compared; aux returns and buses are listed as "only in the file". `--plugins` reads the insert chains
without showing the mixer (it asks the server not to reveal it); `--params` opens each readable stock plug-in's window and closes what it opened
(the server reads a fixed set: the compressor's threshold, ratio, knee, attack, release and make-up, the gain
plug-in's gain).

**set** is one move on one track per run, the HypnoMix way:

1. **Preview.** It reads the track and prints the move (`Lead Vox: fader -6.0 dB → -7.6 dB (-1.6 dB)`). The fader
   moves in steps (0.1 dB above -6 dB, 0.2 dB down to -18 dB, coarser below), so a level between two steps becomes the
   nearer one and the preview says so.
2. **Approve.** In a terminal it asks y/N. Anywhere else it writes nothing and says so; `--yes` means the person has
   approved this exact move (an agent passes it only after asking).
3. **Write.** It reads the track again first and refuses if the value changed since the preview. Then one write,
   addressed by the server's track reference for this session; when another track has the same name the server
   refuses a reference (measured), so the write goes by the row number from that fresh read.
4. **Read back.** The server reports a state, and HypnoMix reads the track again on its own. The server keeps its
   track read for up to 5 seconds and refreshes it only after that (measured), so HypnoMix discards any read older
   than the write and asks again; a write takes 15 to 20 seconds end to end for that reason.
   - **State A**: written and read back by the server, and HypnoMix's own read agrees. Exit 0.
   - **State B**: attempted, not verified. Look in the DAW before relying on it. Exit 2.
   - **State C**: failed, not written. Exit 1.
   - The server says A but HypnoMix's read disagrees: reported as NOT confirmed. Exit 2.

   Each run prints the command that puts the old value back.

Limits: a fader move is at most 3 dB per run (the same line limit as HypnoMix's automation rules,
`engineer/automation_rules.LINE_DB`), never above the fader's top, and never from a fader at the bottom; a pan move is
at most 0.25 per run. Only fader, pan and mute can be written in this phase.

Nothing is saved. A move changes the open project the way moving the fader by hand would; you save it, or not. No
project file is changed in place (docs/ROADMAP.md, "Not planned"), the server is never asked to save, export, bounce or
look for updates, and HypnoMix starts it as its own child process and stops it when the command ends.

## How it works

`hypnomix/logic/mcp.py` is a small stdio client for the Model Context Protocol (newline-delimited JSON-RPC 2.0:
`initialize`, `tools/call`, `resources/read`, each with a deadline; a server that does not answer is stopped).
`hypnomix/logic/client.py` is the typed API (`Logic().status()`, `tracks()`, `plugins()`, `params()`, `markers()`,
`tempo()`, `write_volume()`, `write_pan()`, `write_mute()`), `hypnomix/logic/merge.py` puts the live read beside the
file read, and `hypnomix/logic/cli.py` is the command. The server (by its own authors, MIT) works the DAW through the
macOS accessibility interface, keeps every reading with where it came from, and answers each write with its Honest
Contract states A, B and C; HypnoMix's approval, limits and second read sit on top. Its design (the A/B/C write
states, read-back before claiming a write) is followed here; none of its code is copied into HypnoMix.

**Units: the fader law (measured).** The server's fader value is a position from 0 to 1, not dB. Underneath it is the
DAW's raw fader step, 0 to 233; the server maps position to step with a fixed table of its own
(`client.SERVER_TAPER`, copied from its source), and the DAW maps step to dB by the law below. It was measured on a live
project by setting every step from 0 to 233 on one channel strip through the accessibility interface and reading the
dB the DAW itself displayed; all 234 readings fit these straight segments to the displayed 0.1 dB:

| step | dB | dB per step |
|---|---|---|
| 0 | -inf | |
| 1 to 8 | -95 to -60 | 5 |
| 8 to 17 | -60 to -42 | 2 |
| 17 to 29 | -42 to -30 | 1 |
| 29 to 53 | -30 to -18 | 0.5 |
| 53 to 113 | -18 to -6 | 0.2 |
| 113 to 233 | -6 to +6 | 0.1 |

So -12 dB is step 83, -3 dB step 143, 0 dB step 173 (the server reports it as position 0.7579), +3 dB step 203 and
+6 dB step 233, the top. `client.position_to_db` and `db_to_position` use it, and `FADER_LAW_SOURCE` is `measured`. A
write is judged on the step HypnoMix reads back (exact), not on the dB. A fader that reads 0 is either at the bottom or
a read that failed (the server answers 0 for both); HypnoMix says so and will not move it.

**Pan.** The track header's pan slider runs 0 to 127 and the server reports it as (raw - 63.5) / 63.5, so the DAW's
centre (64) arrives as 1/127. HypnoMix turns it back into the DAW's own pan value, -64 to +63, and shows it the way the
DAW does: C, 13 L, 30 R. `--pan` takes -1 (hard left) to +1 (hard right) and lands on the nearest of those steps.

**Keystrokes.** macOS delivers a posted keystroke to the app in FRONT, not to the app it was meant for. Some of the
server's operations can fall back to posting keystrokes (its routing table lists track mute as accessibility, then a
control surface, then keystrokes; saving, new projects and many edits are keystrokes outright), so while the person is
typing in another app those keys would land there. HypnoMix therefore asks only for the operations listed in
`client.OPS`, each marked accessibility-only or keystroke-capable; anything else is refused before it is sent. A
keystroke-capable one (today only mute) is refused unless the DAW is the frontmost app at that moment (checked with
`lsappinfo`; "cannot tell" is a refusal too), and HypnoMix never brings the DAW forward itself. Fader and pan writes and
every read go through the accessibility interface only and work with the DAW in the background. HypnoMix never saves
the project, by keystroke or otherwise.

**Windows the reads need.** Tracks, fader, pan, mute and solo come from the track headers of the main window, and the
tempo from its control bar: none needs the Mixer window. The server's mixer read (`logic://mixer`) answers
`mixer_not_visible` while the Mixer is hidden and its tempo-list read needs the Tempo List open; HypnoMix uses neither.
The insert inventory reads the inspector's channel strip and is asked with `reveal_mixer` off, so nothing is shown.

## What was checked

- Against a stand-in server (`tests/test_logic_live.py`, no DAW needed): the client, the reads, the approval, the
  limits, the A/B/C handling, the re-check before a write, the merge with the saved file, and the refusal to ask
  anything of a DAW that is not running.
- Against the real server, built from source (version 3.20.3, commit `fdef48e`) on macOS with the DAW (version 13.0)
  installed: the handshake, `status` and the permission report. Measured there: reading the project while the DAW is
  closed makes the server start the DAW, which is why HypnoMix asks nothing but the server's own checks unless the DAW
  is already running.
- Live, against an open copy of a stock 24-track template (December 2026, the DAW in the background, another app in
  front): the fader law above (every step), the pan centre, `read` beside the saved file (25 of 25 tracks paired, the
  aux returns and internal objects listed apart, tempo 120 BPM), and `set` on track 1: fader -1 dB, State A, HypnoMix's
  read -1.0 dB and the DAW's own display -1.0 dB, then put back to 0.0 dB (State A); pan to 13 L (the DAW showed -13),
  then back to C (State A); mute refused by the keystroke guard because the DAW was not in front, with nothing sent.
- Not checked yet: mute live (it needs the DAW in front), insert and parameter reads live, other DAW versions, and a
  project with folders or track stacks. Of the server's own
  operations, its authors list track mute and mixer volume and pan among the few qualified on version 13.0; insert
  inventory and parameter reads are not on that list.

## Next (phase 2)

Plug-in parameter writes (the server verifies a few stock ones), inserting plug-ins, bounce and export for a re-scan
(the server's guarded export plan), and packaging the server binary for people who do not build it (a signed, pinned
download, or a build step in Setup).
