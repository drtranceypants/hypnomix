# The open .logicx project: live readback and small moves (beta)

`hypnomix logic` reads the project that is open in the DAW whose projects are `.logicx` packages (a commercial DAW for
Mac), live, and makes small approved mixer moves in it. It is a beta: built and unit-tested, with the limits below.
HypnoMix's own reader of the saved package (`hypnomix import`, `hypnomix/project/import_logic.py`) is unchanged and is
still what reads files; the live link adds what the DAW shows now.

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
hypnomix logic set "Lead Vox" --db -1.5  one fader move (or --to-db N, --pan N, --mute on|off)
```

Every command takes `--json`.

**read** puts the live values beside HypnoMix's read of the saved package (the path the DAW reports, or `--file
PATH`; `--no-file` skips it) and flags each disagreement: a fader more than 0.5 dB apart, a pan more than 0.05 apart, a
different mute, a different insert list. A disagreement is not an error by itself: an unsaved change, automation and a
misread on either side all look alike, so both values are shown and the call is yours. `--plugins` may make the DAW
show its mixer to read the inserts; `--params` opens each readable stock plug-in's window and closes what it opened
(the server reads a fixed set: the compressor's threshold, ratio, knee, attack, release and make-up, the gain
plug-in's gain).

**set** is one move on one track per run, the HypnoMix way:

1. **Preview.** It reads the track and prints the move (`Lead Vox: fader -6.0 dB → -7.5 dB (-1.5 dB)`).
2. **Approve.** In a terminal it asks y/N. Anywhere else it writes nothing and says so; `--yes` means the person has
   approved this exact move (an agent passes it only after asking).
3. **Write.** It reads the track again first and refuses if the value changed since the preview. Then one write,
   addressed by the server's track reference for this session (not a bare track number).
4. **Read back.** The server reports a state, and HypnoMix reads the track again on its own:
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

**Units.** The server's fader value is a position from 0 to 1 (a control-surface scale), not dB.
`client.position_to_db` and `db_to_position` convert: until it is measured, it assumes the position is linear on the DAW's own 0..127 volume
scale (the scale its project files store: 90 = 0 dB, 127 = +6 dB, dB = 40 log10(v / 90)). `FADER_LAW_SOURCE` says
`assumed` or `measured`, and every dB the command prints carries it. A write is judged on the position the server reads
back (exact), not on the dB. A fader that reads 0 is either at the bottom or a read that failed (the server answers 0
for both); HypnoMix says so and will not move it.

## What was checked

- Against a stand-in server (`tests/test_logic_live.py`, no DAW needed): the client, the reads, the approval, the
  limits, the A/B/C handling, the re-check before a write, the merge with the saved file, and the refusal to ask
  anything of a DAW that is not running.
- Against the real server, built from source (version 3.20.3, commit `fdef48e`) on macOS with the DAW (version 13.0)
  installed: the handshake, `status` and the permission report. Measured there: reading the project while the DAW is
  closed makes the server start the DAW, which is why HypnoMix asks nothing but the server's own checks unless the DAW
  is already running.
- Not checked yet: a live read or write against an open project (the permissions were not granted on the test
  computer), the fader law, other DAW versions, and a project with folders or track stacks. Of the server's own
  operations, its authors list track mute and mixer volume and pan among the few qualified on version 13.0; insert
  inventory and parameter reads are not on that list.

## Next (phase 2)

Plug-in parameter writes (the server verifies a few stock ones), inserting plug-ins, bounce and export for a re-scan
(the server's guarded export plan), and packaging the server binary for people who do not build it (a signed, pinned
download, or a build step in Setup).
