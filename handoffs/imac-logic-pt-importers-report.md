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
| 1B follow-up | `83077f5` | an auto-found sidecar that fails in any way leaves the import untouched (was: only a ValueError) |
| 2A, 2B (stock), 2C (track automation) | none | Not done: blocked, see Gaps |
| Report | this commit | this file |

## Tests (exact commands, counts from their output)

```
cd ~/hypnomix-imac-logic-pt-importers
HYPNOMIX_DISKCARE=off OPENBLAS_NUM_THREADS=1 PYTHONPATH=. .venv/bin/python -m unittest tests.test_import_project tests.test_import_native_format
#   baseline before any change: Ran 108 tests, OK (skipped=1)
#   now:                         Ran 115 tests, OK (skipped=1)   (+1 A/B diff, +5 session-info, +1 AU carry)
HYPNOMIX_DISKCARE=off OPENBLAS_NUM_THREADS=1 PYTHONPATH=. .venv/bin/python -m unittest tests.test_session_info
#   Ran 10 tests, OK
HYPNOMIX_DISKCARE=off OPENBLAS_NUM_THREADS=1 PYTHONPATH=. .venv/bin/python -m unittest tests.test_repo_rules
#   Ran 36 tests, OK (skipped=1)
```

Also run after 2B: every suite that touches the import code (`test_als2ardour test_export_project
test_drum_kit_state test_import_expression test_import_project test_import_drum_kit test_import_native_format
test_import_midi test_live_mpe test_stem_import test_als_plugin_carry test_session_info`): Ran 272 tests, OK
(skipped=6). The wiki and docs suites (`test_wiki test_review2_docs test_review_fixes_docs`: Ran 63 tests, OK) passed with the article
changes. Three new tests were mutation-checked: they went red when the MIDI tempo rescale, the AU carry and the
fail-soft sidecar catch were broken on purpose, then green again when restored.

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
  - First tempo and time signature: only when the reader assumed 120 BPM. Audio stays at its exact time. A MIDI
    region keeps its **beat** position (changed 2026-12-04, see "The MIDI region start" in the follow-up section at
    the end of this file; it used to keep its seconds): its start is read as ticks on the same clock as its notes
    (960,000 per beat), so the region stays on its bar and moves in seconds with the tempo, and its notes stay in
    beats. Not checked against a real session.
- The reader's own "not carried" lines are swapped for ones that say what the text filled.
- Text tracks with no matching track are named in a warning.
- A sidecar that was found automatically and fails in any way gives a warning and the import continues, with the
  reader's model untouched (the text is applied to a copy). A sidecar named with `--session-info` that fails stops
  the import.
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
  - Counted in the `Alternatives` data the importer reads (third-party AU inserts on strips that are a track's /
    on strips no track uses):
    - `10.7.7`: 6 / 1. All 3 installed ones were carried; the written state compared equal (plistlib) to the
      record's plist for 3 of 3.
    - `10.7.5`: 2 / 6. None installed, so 0 carried and nothing to compare.
    - `10.7.4`: 13 / 2. All 9 installed ones were carried; equal for 9 of 9.
    - `10.7.4` (second copy): no third-party inserts.
  - So the state-equality claim in commit `f12ba24` ("checked on 10.7.4, 10.7.5 and 10.7.7") holds for 10.7.7 and
    10.7.4 only. 10.7.5 had nothing installed to carry.
  - Inserts on strips no track uses are not imported at all, not even listed. Those strips are probably outputs,
    buses and aux strips; that was not confirmed. This includes stock inserts on such strips. See Gaps.
  - The carried AU Processors were written before the fader.
  - Not installed here, so listed with their codes, e.g. `aumf-Nct3-iZtp`, `aufx-r9P0-iZtp`, `aufx-ZO9L-iZtp`.
- The 12 bundled templates (saved by `10.0.5` to `11.0.0`, two with no version) went through the record walk without
  an error. That checks structure only.
- The installed program is version 13.0, but no package saved by 13.0 was available, so 13.0 is unverified.

## Gaps (not done, and why)

1. **1A (region gain, fades, solo, markers) and 2A (automation): no offsets.**
   - **Corrected 2026-12-04:** region gain, both fades and solo were since found and are carried (commit 46e1cd2) -- measured on the real version 13.0 A/B pairs in `~/logic-ab-fixtures`. Markers and automation are still unread. The rest of this item stands.
   - These values can only be found from A/B package pairs made in the program.
   - GUI scripting it from here failed: the `osascript` UI-scripting probe hung all three times (killed after 8, 20
     and 15 s), so no pairs were made.
   - No offset was guessed. The A/B tool is ready, and the checklist below says what pairs to make.
2. **2B stock plug-ins -> HypnoMix Studio built-ins: half done (2026-12-04).**
   - DONE, the identification: an insert record holds the plug-in name (0x78, a 12-byte field, so 11 characters),
     the maker (0x84) and the AU type (0x88), the two codes little-endian. "EMAG" (Emagic) marks one of Logic's own.
     Checked on 85 records across Logic 10.6.2 and 13.0 with none unreadable, and cross-checked for the 8
     third-party inserts against the class-info property list in the same record: 8 agree, 0 mismatch. This also
     fixed the old name guess, which returned the PRESET file name's leftovers (".default.def") on 2 of 74 records.
   - DONE, the chain: an engine plug-in now stands in for one of Logic's effects (Compressor -> ACE Compressor,
     Channel EQ -> ACE EQ, ChromaVerb/Space Designer -> HypnoMix Reverb, and so on), in the insert's own slot. The
     metronome click (Klopfgeist) is dropped. Anything with no stand-in is still listed by name.
   - NOT done, the settings, and deliberately: a stand-in goes in SWITCHED OFF and at its defaults.
     What was MEASURED about carrying settings across versions (2026-12-04), since an earlier draft of this report
     claimed the opposite without checking: the offsets largely DO survive. Record lengths differ (Compressor 340
     bytes in 13.0 vs 320 in 10.6.2; Channel EQ 432 vs 408), but a 10.6.2 Compressor saved with `#default.pst`
     reads 2.1000001430511475 at +0xcc -- the same bit pattern as the 13.0 default -- and the others read 30.0,
     3.7 and 6.8, all ratios a person would dial. Channel EQ at +0x110 reads -4.5, -3.5, 0.4, 2.7 dB, all
     plausible. BUT some records at those offsets come back denormal (1.4e-45), and a Compressor record of another
     length (688 bytes) reads 0.0, so the offsets are NOT safe to rely on as they stand.
     Even if they were: one control is not a setting. A compressor with Logic's ratio and the engine's own
     threshold, attack and release is a different compressor. Carrying settings needs A/B pairs per parameter, and
     a check that the record is the shape the offsets were measured on.
   - An instrument (AU type "aumu", e.g. Equator2) gets no stand-in at all and says so: no effect plug-in can
     stand in for someone else's synth.
3. **Switched-off inserts: not read.** A carried AU is written switched on (the report says so). Finding this also
   needs an A/B pair.
4. **1B.1 "AAF hardening": no code change; the checks it asks for were not possible here.**
   - The mapping it names (clip positions, clip gain, straight fades, track fader/pan/mute/solo, stereo pairs,
     markers) goes through `importer.py` and is covered by the existing stand-in tests `test_aaf` and
     `test_aaf_one_file_two_channels_and_more`. Those still pass, and the new AAF + sidecar test adds to them.
   - A real AAF was not read: there is no `hypnomix-aafdump` here.
   - The headless `hypnomix9-export` check is blocked: no engine tools here.
   - The cross-DAW AAF export from the installed program would need GUI scripting, which hung (gap 1).
   - The pyaaf2 fixture fallback was **not done**: a pyaaf2-made .aaf is only input to `hypnomix-aafdump`, which is
     not here, so such a test could not run on this Mac. pyaaf2 is also not a declared test extra.
5. **2C AAF track automation (fader and pan points): not carried.**
   - The time base of the reader's track-level `points` is not documented, and there is no source for
     `hypnomix-aafdump` anywhere: the engine repo branches have only `libs/aaf`.
   - Clip gain and clip gain envelopes were already carried (fraction of the clip length), and fades as straight
     fades.
   - Plug-in names now come from the session-info text (1B).
6. **No engine tools on this Mac.**
   - `hypnomix-aafdump`, `hypnomix-ptdump` and `hypnomix9-export` are not present, `daw.find_engine()` returns
     None, and there is no HypnoMix app in /Applications.
   - So no real .ptx/.aaf was read; those paths are tested only with stand-in readers.
   - That a carried AU loads with its state in the engine, and any headless export, are **unverified**.
7. **The .ptx program is not installed**, so no real session or session-info text was made. The sidecar parser is
   tested only with text made by the tests.
8. **Small things noticed:** the first two were fixed later, on this branch (see "Follow-up" below); the rest stand.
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


## Follow-up on this branch (2026-12-04): .ptx / session-info hardening

Seven commits of code and tests after the report above, plus the updates to this report.

| Commit | What |
|---|---|
| `923283c` | `session_info.read` reads a `STATE:` line word by word, so an "Unmuted" track is no longer marked muted |
| `10c0f99` | `--session-info` is read in the stems-only modes too (it was silently dropped) |
| `54641c8` | the MIDI region start reading is called assumed, not verified, in the code, the test and the article |
| `fdcdd17` | the MIDI region start basis, read first-hand in the engine source |
| `132847e` | a `.ptx` MIDI region keeps its beat position when a session-info text sets the tempo |
| `91637b5` | the session-info tempo table: a bar number is no longer read as the tempo |
| `f86477c` | a track the session-info text calls inactive is carried muted |

1. **STATE words (Gaps 8).** The track `STATE:` line set `muted` on any line containing the string "muted", so
   "Unmuted" matched; `solo` matched "unsoloed" the same way. Both the track line and the clip rows' `STATE` column
   now match whole words (`_state_words`), and a track whose state says "Solo Safe" is not read as soloed. The real
   spelling an export writes there is still unseen, so both spellings are read.
2. **`--mode stems-*` + `--session-info` (Gaps 8).** It is applied, not refused: a stems mode builds the full import
   first and renders the stems from it, and the stems session keeps that import's tempo and markers
   (`_copy_tempo_and_locations`). A sidecar found automatically beside the session already reached that inner import,
   so refusing a named one would have refused the same text. A kind with no sidecar still refuses the flag, from the
   inner full import, with the same sentence.
   - **What it now does to the stems**, read in `stem_import.py`: a track the text marks **muted** is dropped from
     the stems and listed under "Muted tracks skipped" in the stems report (`_parse_session_info` keeps only
     unmuted candidates, falling back to all of them if every one is muted). **Solo has no effect**: solo is never
     consulted when stems are picked and is written as 0 on every route (`:1059-1062`), so a soloed track does not
     silence the other stems. This is the same behaviour an automatically found text already had; the change only
     makes a named one behave the same way.
   - That makes the STATE fix (1) matter more than it looks: before it, a track whose state said "Unmuted" was read
     as muted, so in a stems mode it was silently left out of the stems altogether.
3. **The MIDI region start: NOT verified, and the evidence leans against the reading we use.** This is the one
   open correctness question on this path, and it needs a decision that nothing on this computer can make.
   - **Source read first-hand**, 2026-12-04, not from memory: the engine's own tree,
     `github.com/drtranceypants/hypnomix-daw`, branch `main` at `336ede3526f25ff033cfdc721049774bb0ab8d8c` and
     `engine-0.4.0` at `74393616d4061f23ccefef4440632c9c88be5d6c` — byte-identical in these lines, and identical
     to the upstream project the engine is forked from (`master` at
     `b38ef9be00ffaaf297ea3cb72b84bbfb39d8904c`; THIRD_PARTY.md names it). (The earlier report cited
     `libs/ardour/import_pt.cc` without a tree or a commit.)
   - **The formula is there**, `libs/ardour/import_pt.cc:492-493`: a MIDI region's samples are
     `startpos * srate / 1920000.`, and its notes (`:513-514`) `pos / 960000.` into `Temporal::Beats`.
   - **But that does not make the start a time.** `libs/ptformat/ptformat/ptformat.h:85` declares `startpos` with
     no units, and for a MIDI track `libs/ptformat/ptformat.cc:1302-1305` builds it as `start - ZERO_TICKS` times
     `_ratefactor` (a sample-rate ratio only): a **tick count on the notes' own clock**, with nothing musical
     divided out. 1,920,000 ticks to the second against 960,000 to the beat is exactly 120 BPM — the only tempo
     that import ever uses — so the constant is just that import's fixed tempo, not evidence of a time base.
   - **Still unverifiable here either way.** What our code is fed is whatever `hypnomix-ptdump` prints as a region
     `start`; that tool is not on this computer and its source is not in the engine tree (`libs/ptformat` is, the
     dump tool is not). No real session has been read.
   - **What turns on it.** Only the rescale in `add_session_info`, and only when a session-info text supplies a
     tempo other than 120. If a region start is really ticks, the region's **beat** position is what should be
     kept and the rescale is wrong: every MIDI region moves by (the text's tempo / 120) — a 100 BPM text puts them
     at 0.833x of their right time. Audio is unaffected; a session left at 120 BPM is unaffected.
   - **Changed to keep beats** (Nicholas's call, 2026-12-04, after the evidence above was put to him). The rescale
     in `add_session_info` is gone: a MIDI region now keeps its beat position, so it stays on the bar it was on and
     moves in seconds with the tempo, while audio stays at its exact time. The test states the rule rather than a
     number (it asserts the region is still at beat 2, and 1.2 s at a 100 BPM text, where keeping its seconds gave
     1.0 s), and it was mutation-checked: putting the rescale back makes it read 1.667 beats and go red.
   - The comment on `import_ptx.PT_TICKS_PER_SEC`, the comment in `add_session_info`, that test, the `.ptx`
     report's own tempo line (`gaps["tempo"]` plus `midi_basis`, which users read in `IMPORT-REPORT.md`) and
     article 28 now all say a region keeps its bar, where that comes from, and that it is unchecked.
   - **Still worth checking on a real session** (this is the one thing on this path no test here can settle):
     import a session that has a MIDI region away from bar 1 together with a session-info text whose tempo is not
     120, and confirm the region lands on the bar it was on rather than at the second it was at.

4. **The tempo table: a bar number read as the tempo (found here, not in the report above).** `session_info`
   read a tempo-table row by taking the first number in it between 20 and 400, so a row like
   `97 <tab> 97|1|000 <tab> 140.000000` — 140 BPM at bar 97 — was read as a session at **97 BPM**. Both call sites
   had that scan (`read` and `extras`), so `tempo_given` and the tempo it gives could disagree.
   - **Now:** when a header row names a `Tempo` (or `BPM`) column, only that column is read. With no such header a
     row counts only when exactly one cell could be a tempo; a row with two is left out, the tempo the session
     already had is kept, and the reader says so in a warning that reaches `IMPORT-REPORT.md`. That last rule is a
     **judgement**, not a format fact.
   - **Why it matters more since `132847e`:** the text's tempo now moves every MIDI region in seconds, and it
     already set the clock for every bars|beats clip start and marker in the text.
   - **Known limit, not chased:** a header-less row whose tempo cell carries a unit (`140 BPM`, not a bare number)
     still leaves the bar number as the only candidate and would be read as the tempo. No real session-info text
     has ever been seen here (Gap 7), so the table's real layout is unknown; this is hardening against a table
     with a bar column, not a match to a real export.
   - Four cases are tested (named column; two rows, first wins, counted as a change; no header and two candidates;
     a named column with an unreadable cell) and each path was mutation-checked on its own.
5. **An "Inactive" track imported as playing; it is now carried muted (Nicholas's call, 2026-12-04).** `session_info.read` reads `active` off the
   `STATE:` line, but `add_session_info` copies only `muted` and `solo`, and the import model has no active flag —
   every route is written `active="1"` (`als2ardour.route`). So an inactive track comes in playing, and in a stems
   mode it renders as a stem. Mapping inactive to muted would be a behaviour choice about what a person's session
   means, so it was put to him rather than taken; he chose muted.
   - **Now:** `add_session_info` mutes a track the text calls inactive (it does not play, which is what inactive
     means here), and a stems mode then leaves it out of the stems. Muted and switched off are not the same thing,
     so the track carries a note saying why, which reaches `IMPORT-REPORT.md`, and the summary counts them. An
     `.aaf` keeps its own mute from the reader and inactive still mutes on top.
   - **Muted is a stand-in, not the only option.** A session *can* hold a switched-off route
     (`Route active="0"`, which `ardour.read` reports as `Track.active`, `model.py:133`); it is this **import**
     that writes every route active (`als2ardour.route`), and the model has no flag to carry one. Carrying the
     track switched off instead would mean adding that flag. Nicholas was offered muted or playing, so this is
     worth putting to him again if he wants the session to show the track as off rather than muted.
   - Tested on both sidecar paths: a `.ptx` whose text calls a track inactive (it comes in muted, an active one
     does not, and the note reaches `IMPORT-REPORT.md`), and the `.aaf` test, where the reader read the track
     **unmuted** and the text's "Inactive" mutes it on top. Mutation-checked four ways: dropping the branch (both
     tests red), muting without saying so, counting without muting, and disabling the branch with the `.aaf` case
     in place.

Nothing else in Gaps 8 is on the .ptx/session-info side: the remaining bullets are all AU / stock-plug-in /
no-track-strip items on the `.logicx` side, left alone.

Tests, exact counts from their output:

```
HYPNOMIX_DISKCARE=off OPENBLAS_NUM_THREADS=1 PYTHONPATH=. .venv/bin/python -m unittest \
  tests.test_session_info tests.test_import_project tests.test_import_native_format tests.test_repo_rules
#   Ran 167 tests, OK (skipped=2)      (was 161 before these commits: +3 session-info, +3 import)
#   per suite: test_session_info 13 OK; test_import_project 115 OK;
#              test_import_native_format 3 OK (skipped=1); test_repo_rules 36 OK (skipped=1)
HYPNOMIX_DISKCARE=off OPENBLAS_NUM_THREADS=1 PYTHONPATH=. .venv/bin/python -m unittest \
  tests.test_session_info tests.test_import_project tests.test_import_native_format tests.test_repo_rules \
#   tests.test_wiki tests.test_stem_import
#   Ran 212 tests, OK (skipped=3)      (the reader, the merge, the article and the stems path were all changed)

# the same wider sets the section above this one lists, since session_info.read also feeds `scan` and project load:
#   the 12 import suites (test_als2ardour test_export_project test_drum_kit_state test_import_expression
#   test_import_project test_import_drum_kit test_import_native_format test_import_midi test_live_mpe
#   test_stem_import test_als_plugin_carry test_session_info): Ran 278 tests, OK   (was 272)
#     the skip count moved between runs of that set here (6, then 4): the optional-tool skips
#     (the `assistant` extra, rubberband) depend on the environment, not on these changes.
#   the docs trio (test_wiki test_review2_docs test_review_fixes_docs):             Ran 63 tests, OK
```

All counts above are from runs at this section's last code commit, each checked by its exit code (0), not only by
reading its last line.

The tempo-table test was mutation-checked path by path: the header-less "exactly one candidate" rule, the old
first-number scan restored in `extras` alone, the named column falling back to the first candidate, and the
warning's own condition widened to any numeric row -- each turned exactly the case meant for it red, and green
again when restored.

Each earlier new test was mutation-checked: the track `STATE` tokenising, the clip `STATE` column tokenising and the
threading of `session_info` into a stems mode were each broken on purpose, the test went red, and it went green
again when restored. One mutation did **not** go red: an extra early `kind not in SIDECAR_KINDS` refusal inside
`convert_stems` made no difference, because the inner full import raises the same `SystemExit` anyway, so that
duplicate check was dropped rather than shipped untested.
