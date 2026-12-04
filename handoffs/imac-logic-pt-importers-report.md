# iMac handoff report: .logicx / .ptx / .aaf importers

Spec: `notes/for-imac-logic-pt-importers.md` (business-os). Done on the iMac, 2026-12-03.

- Branch: `imac/logic-pt-importers` (local only; not pushed, not tagged)
- Worktree: `~/hypnomix-imac-logic-pt-importers`, from `origin/main` at `034c5fb`
- Python: 3.11.18 in the worktree's `.venv` (`pip install -e . pyaaf2`)

| Phase | Commit | What |
|---|---|---|
| 1A | `770d92d` | `.logicx` A/B diff tool (`tools/logicx_abdiff.py`, `import_logic.ab_diff`): the way to find unread offsets. No offset found yet (see Gaps) |
| 1B | `1968355` | `.ptx` / `.aaf` + session-info text sidecar: markers, mute/solo, plug-in names, first tempo and meter |
| 2B (AU part) | `f12ba24` | `.logicx` third-party AU inserts carried with their saved state when installed |
| 2A, 2B (stock), 2C (track automation) | none | Not done: blocked, see Gaps |
| Report | this commit | this file |

## Tests (exact commands, counts from their output)

```
cd ~/hypnomix-imac-logic-pt-importers
HYPNOMIX_DISKCARE=off OPENBLAS_NUM_THREADS=1 PYTHONPATH=. .venv/bin/python -m unittest tests.test_import_project tests.test_import_native_format
#   baseline before any change: Ran 108 tests, OK (skipped=1)
#   now:                         Ran 114 tests, OK (skipped=1)   (+1 A/B diff, +4 session-info, +1 AU carry)
HYPNOMIX_DISKCARE=off OPENBLAS_NUM_THREADS=1 PYTHONPATH=. .venv/bin/python -m unittest tests.test_session_info
#   Ran 10 tests, OK
HYPNOMIX_DISKCARE=off OPENBLAS_NUM_THREADS=1 PYTHONPATH=. .venv/bin/python -m unittest tests.test_repo_rules
#   Ran 36 tests, OK (skipped=1)
```

Also run after 2B: every suite that touches the import code (`test_als2ardour test_export_project
test_drum_kit_state test_import_expression test_import_project test_import_drum_kit test_import_native_format
test_import_midi test_live_mpe test_stem_import test_als_plugin_carry test_session_info`): Ran 271 tests, OK
(skipped=6). The wiki and docs suites (`test_wiki test_review2_docs test_review_fixes_docs`) passed with the article
changes. Two new tests were mutation-checked: they went red when the MIDI tempo rescale and the AU carry were broken
on purpose, then green again when restored.

All test data is synthetic (made by the tests or by stand-in readers). No audio or user file is in the repo.

## What is supported now

**.ptx and .aaf + session-info text** (`import_project.add_session_info`, `session_info.extras`)
- The session-info text export is found when it sits beside the .ptx/.aaf with the same stem (`Song.txt` beside
  `Song.aaf`), or it is named with `--session-info TXT` / `convert(..., session_info=)`. It is refused for other
  kinds and refused if it does not read as a session-info text.
- It adds only what the engine reader did not give. Tracks are matched by name, exact first, then ignoring case.
  - Markers: only if the reader found none (an AAF's own markers are kept).
  - Mute and solo: only on tracks where the reader has none, so .ptx gets them and the AAF's own values are kept.
  - Each track's plug-in names: listed in the report's plug-in column, not carried.
  - First tempo and time signature: only when the reader assumed 120 BPM. MIDI positions are rescaled so notes
    keep their time; audio stays at its exact time.
- The reader's own "not carried" lines are swapped for ones that say what the text filled.
- Text tracks with no matching track are named in a warning.
- A damaged sidecar that was found automatically gives a warning and the import continues.
- The text is only read; a test checks its bytes are unchanged.

**.logicx third-party AU inserts** (`import_logic.au_class_info`, `carry_au`; `importer._au_processor`)
- From byte 172, the AuCU insert record holds the AU's own XML class-info plist (keys data, manufacturer, name,
  subtype, type, version: what an .aupreset holds).
- If that AU is installed here, it is written as an `audiounit` Processor before the fader, with the plist as its
  state. This uses the same writer as the .als path (`als_plugins.write`).
- If it is not installed, it is listed with its codes (e.g. `aumf-Nct3-iZtp: not installed on this computer`).
- A plist the engine cannot load is listed with that reason, not dropped.
- Whether an insert was switched off is not read: carried AUs are written switched on and the report says so per
  track.
- Stock plug-ins (no plist in their record) stay listed by name.

**.logicx A/B diff** (`python tools/logicx_abdiff.py A.logicx B.logicx`)
- For each record that differs, it prints the record key, the changed byte run (old -> new) and the aligned 4-byte
  word as u32/f32 in both packages. This is how the 1A/2A offsets should be found (checklist below).

## Versions checked (`LastSavedFrom`, product name left out)

- Read-only copies of four user packages (Alternatives + Resources copied to a scratch folder; nothing from them is
  committed): `10.7.7 (5762)`, `10.7.5`, `10.7.4`, `10.7.4`.
  - Every third-party insert had its plist at byte 172.
  - Third-party AUs from the copies that are installed on this Mac: `aufx-ZNNZ-iZtp` and `aufx-ZnOZ-iZtp`.
  - In the copies, `aufx-ZnOZ-iZtp` (and two other third-party inserts in one copy) sit only on strips with no track row (index 270-275;
    probably output strips, not confirmed). The reader does not map those strips to a track, so their inserts are
    not imported at all, not even listed. This is a gap (see Gaps).
  - One copy (`10.7.7`) was fully imported to scratch. All 3 `aufx-ZNNZ-iZtp` inserts were written as AU Processors before
    the fader, and each written state compares equal (plistlib) to its record's plist (168085, 5981 and 5914
    data bytes).
  - In one of the two `10.7.4` copies, 9 inserts were carried and 46 listed. The other has no inserts.
  - Not installed here, so listed with their codes, e.g. `aumf-Nct3-iZtp`, `aufx-r9P0-iZtp`, `aufx-ZO9L-iZtp`.
- The 12 bundled templates (saved by `10.0.5` to `11.0.0`, two with no version) went through the record walk without
  an error. That checks structure only.
- The installed program is version 13.0, but no package saved by 13.0 was available, so 13.0 is unverified.

## Gaps (not done, and why)

1. **1A (region gain, fades, solo, markers) and 2A (automation): no offsets.**
   - These values can only be found from A/B package pairs made in the program.
   - GUI scripting it from here failed: the `osascript` UI-scripting probe hung all three times (killed after 8, 20
     and 15 s), so no pairs were made.
   - No offset was guessed. The A/B tool is ready, and the checklist below says what pairs to make.
2. **2B stock plug-ins -> HypnoMix Studio built-ins (Gain, Channel EQ, Compressor, delay/reverb): not done.**
   - Their records hold no plist. Some hold binary NSKeyedArchiver plists, and their parameter layout is unknown.
     It needs A/B pairs: one parameter changed per pair.
   - They are still listed by name.
3. **Switched-off inserts: not read.** A carried AU is written switched on (the report says so). Finding this also
   needs an A/B pair.
4. **2C AAF track automation (fader and pan points): not carried.**
   - The time base of the reader's track-level `points` is not documented, and there is no source for
     `hypnomix-aafdump` anywhere: the engine repo branches have only `libs/aaf`.
   - Clip gain and clip gain envelopes were already carried (fraction of the clip length), and fades as straight
     fades.
   - Plug-in names now come from the session-info text (1B).
5. **No engine tools on this Mac.**
   - `hypnomix-aafdump`, `hypnomix-ptdump` and `hypnomix9-export` are not present, `daw.find_engine()` returns
     None, and there is no HypnoMix app in /Applications.
   - So no real .ptx/.aaf was read; those paths are tested only with stand-in readers.
   - That a carried AU loads with its state in the engine, and any headless export, are **unverified**.
   - No pyaaf2-made AAF test was added: it would only run with the real aafdump, which is not here.
6. **The .ptx program is not installed**, so no real session or session-info text was made. The sidecar parser is
   tested only with text made by the tests.
7. **Small things noticed, not changed:**
   - `--mode stems-*` ignores `--session-info`.
   - `session_info.read` sets `muted` when `"muted"` appears anywhere in a `STATE:` line, which would also match
     "unmuted". Real exports were not seen, so it is unknown whether any write that.
   - Carried AU names come from the record's header text, which the records cut at 11 characters (e.g.
     `RX 9 De-ess`).
   - Only the AU is carried, so the stock inserts around it drop out of the chain. They stay listed.
   - Inserts on strips with no track (output/master strips, by the look of it) are not read at all: the model has
     `master_plugins`, but nothing maps those strips yet.

## Fixture checklist (for whoever has the program open)

For each line:
1. Save a small project as `A.logicx`.
2. Change only that one thing.
3. Save As `B.logicx`.
4. Run `python tools/logicx_abdiff.py A.logicx B.logicx`.
5. Keep the pairs in a gitignored local folder. Note the program version.

- Region gain +6 dB on one region; fade-in 500 ms; fade-out 1 s
- Solo one track; add one marker at bar 5 (named); rename it
- Volume automation: one point, then two points; pan automation: one point
- Switch one third-party insert off (bypass)
- Gain plug-in: gain +3 dB; Channel EQ: one band +6 dB at 1 kHz; Compressor: threshold -20 dB, ratio 4:1
- The same project saved by version 13.0 (any change), to check the record walk on 13.0

## User-facing changes (import article, `hypnomix/app/wiki/articles/28-ardour.html`)

- Paragraph on `hypnomix import`: a .ptx or .aaf takes more from the session-info text beside it (or
  `--session-info`); tracks are matched by name.
- `.logicx` row: third-party AU inserts installed on this Mac carried with their saved settings (written switched
  on). Left out: stock plug-in settings, AUs not installed (listed with codes), whether a carried AU was switched off.
- `.ptx` row: with the session-info text: markers, mutes and solo, first tempo and time signature, plug-in names.
- `.aaf` row: with the session-info text: first tempo and time signature, plug-in names, markers when the AAF has
  none; fader and pan automation now named as left out.
- "How import was checked": the session-info text is tested only with text made by the tests; a carried AU's written
  settings were compared equal to the package's own, but not yet loaded in the engine.
