# HypnoBoard

**v1.6.0.** A free 2-row pedalboard plugin. It is built as CLAP, VST3 and AUv2 (`aufx`), so the same bundles load in HypnoDAW and in any other host that runs those formats. There is no HypnoDAW-only code path. The CLAP vendor string is still `HypnoMix` (`src/hb_clap.c`); the plug-in id is `org.bradfieldenterprises.hypnoboard`, and `CMakeLists.txt` is `VERSION 1.6.0`. It has up to
12 pedal slots with drag-and-drop signal order, per-pedal bypass, 3–5 front-panel knobs, and a right-click
**Mod-Shop** on every pedal for its circuit/engine, trim, tone tilt, mix, trails, voltage, stereo width,
tempo sync and oversampling. It also has an **Amp + Cab Simulator** suite (18 amp blocks, 7 speaker cabinets,
dual-mic blend), a **NAM Neural Rig** that plays your own Neural Amp Modeler (`.nam`) captures and `.wav` cab
impulse responses, a **Pickup Voicing** input stage (11 guitar/bass voicings), a searchable **Preset Browser**,
**A/B rig compare**, a clickable **chromatic tuner** with mute, four **Deck Themes**, four **Patch Cable Styles**,
**User Presets** and **Favorites**, a searchable **Pedal Vault**, and MIDI CC#11 (expression), CC#64 (sustain / hold)
and CC#7 (master volume).
**Live Mode has 0 samples of latency.**

| Path | Owner | What |
|---|---|---|
| `src/` + `CMakeLists.txt` | dsp-architect | Header-only C11 DSP core (`hb_board_core.h`), pedals (`hb_pedals_*.h`), presets, CLAP entry, macOS WKWebView GUI host. Bridge spec: `src/BRIDGE_CONTRACT.md` |
| `ui/` | ui-artisan | WebView pedalboard UI (runs in a plain browser too, with mock telemetry) |
| `tests/` | qa-bench | Locked audio-quality, latency/CPU and real-Chrome UI gates (this document) |

## Pedals and amps

68 blocks (18 of them amps), ids in `src/hb_pedals.h` (append-only, never renumber). Each has 3–5 engines (amps call them
voices) and at least 3 pedal presets (the DSP suite's registry check enforces this). The UI vault's Amps & Cabs chip
listed those 18 amps on 2026-12-11.

- **Iteration 1, 16 pedals:** `azure_sky`, `dl4000`, `screamer_808`, `centaur_gold`, `rodent_pro`, `woolly_pi`,
  `ce200_chorus`, `phase_900`, `carbon_tape`, `dyna_squeeze`, `cry_wah`, `trem_twin`, `flange_mistress`,
  `octa_pog`, `lofi_vinyl`, `hypno_portal`.
- **Iteration 2, 6 amp + cab blocks:** `dream_65`, `ruby_63`, `lion_68`, `recto_dual`, `svt_bass`, `jazz_120`.
- **Iteration 2, 4 studio pedals:** `noise_gate`, `graphic_eq`, `shimmer_cloud`, `tape_sat`.
- **Iteration 3, NAM Neural Rig + 7 iconic pedals:** `nam_rig` (amp block), `fuzz_face`, `blues_driver`, `uni_vibe`,
  `pitch_wham`, `spring_tank`, `rotary_cab`, `acoustic_sim`.
- **Iteration 4, 3 boutique amps + 5 boutique pedals:** `dumble_ods`, `orange_rock`, `bass_di` (amp blocks),
  `ep_preamp`, `chainsaw_hm`, `micro_gran`, `arcade_crush`, `dim_rack`.
- **Iteration 5, 2 legendary amps + 6 pedals:** `soldano_100`, `hiwatt_100` (amp blocks), `tube_driver`, `octave_fuzz`,
  `synth_9`, `ring_thing`, `space_echo`, `bus_glue`.
- **Iteration 6 (v1.5.0), 3 amps + 7 blocks:** `peavey_5150`, `tweed_champ`, `friedman_be` (amp blocks), `king_tone`,
  `harm_perc`, `slow_gear`, `seek_wah`, `vb20_vib`, `freeze_pad`, `cab_studio` (cab / IR utility, not an amp-vault entry).
- **Iteration 7 (v1.6.0), 3 amps + 5 blocks:** `bassman_59`, `bogner_ub`, `ampeg_b15` (amp blocks), `zen_drive`,
  `treble_boost`, `q_tron`, `ep3_echo`, `plate_140`.

There are 205 full-board presets and 280 pedal presets in `src/hb_presets.h`. The DSP suite printed both on
2026-12-11 (`68 pedals, 205 board presets` and `280 per-pedal presets load`). `hb_render_cli --list-presets` listed
the same 205 factory presets, indexed 0..204. Each board preset stores its pickup voicing, and every one peaks at
or below 1.20 (+1.6 dBFS) on the test DI. On that run the loudest was #138 "Carrier Trem Synth Pulse" at 1.120.

### NAM Neural Rig and `.wav` cab IRs

`nam_rig` is an amp block with 4 built-in neural-style engines. Load a `.nam` file (Neural Amp Modeler: WaveNet,
LSTM or Linear) and that capture replaces the preamp and power amp; Bass / Mid / Treble / Output then trim its
output. Any amp block can also load a `.wav` cab IR (16/24/32-bit PCM or 32/64-bit float, mono or stereo, any
sample rate). The IR is resampled to the host rate, cut to at most 2048 taps (about 43 ms), faded, normalized,
and run as a zero-latency direct convolution. It replaces the built-in cab and mic pair, and **Cab Bypass**
still bypasses it. Files load on the main thread (`hb_board_load_asset` in `src/hb_board_core.h`, or the
`loadNamFile` / `loadIrFile` / `pickFile` bridge messages) and reach the audio thread through a lock-free hand-off
inside a 5 ms crossfade; `hb_board_collect_assets` frees the replaced ones. A bad or missing file returns an
error message and leaves the slot as it was. When a song reopens and a file is gone, the slot shows
`Missing: <name>` and keeps the path.

### A/B rig compare and tuner

The **A / B** buttons in the top bar (`#hbAB`) hold two full-board snapshots. Switching to an empty B copies A;
after that, each click swaps the whole board instantly, and Shift-click stores the current board in A or B.
Click the **tuner** (`#hbTuner`) for a large chromatic tuner pop-up (`#hbTunerPop`) with a **Mute** button that
silences the output while you tune. Mute fades the board output to exact digital silence over 5 ms (no click), the
tuner keeps reading the input while muted, and unmuting fades back in over 5 ms. Escape or a click outside closes it. Double-click any knob or fader to
glide it back to its default.

### Deck Themes

The **Deck** swatches in the Preset Browser footer (`#hbDeckSw`) change the pedalboard finish: **Dark Pedaltrain**
(the default), **Vintage Tweed**, **Walnut Boutique** and **Stage Carbon**. The choice is set as `data-deck` on `#hbApp`,
saved per viewer in the browser's local storage (`hypnoboard.deck`), and comes back when the window reopens.

### Patch cable styles

The **Cables** switcher in the Preset Browser footer (`#hbCableSw`, inside `#hbPbLooks`) sets how the patch cables
are drawn: **Tweed Braided** (`tweed`, the default), **Stage Black** (`stage`), **Neon Synth** (`neon`) and
**Boutique Coiled** (`coiled`). The choice is `data-cable` on `#hbApp` and `data-style` on the cable SVG (`#hbCables`),
saved as `hypnoboard.cable`, and comes back when the window reopens. Tweed draws one braid path per cable, neon one
glow path, coiled one coil path (plus a highlight the class `hb-cable-coil` does not match), and stage draws none of those.

### User Presets and Favorites

Type a name in the Preset Browser footer (`#hbUserName`) and press **Save** (or Enter) to keep the whole board, pickup
and amp / cab settings as a **User preset**. It shows up in the **User** tab; click it to load it. Saving with a name
that already exists updates that preset. To delete one, click its bin icon twice: the first click arms it, the
second deletes it. **Export** and **Import** copy or load a board as JSON. Click the star on any preset to add it to
**Favorites**, and the **Favorites** button shows only those. User presets (`hypnoboard.userPresets.v1`) and
Favorites (`hypnoboard.favorites.v1`) are saved per viewer in local storage.

### Offline CLI renderer (`hb_render_cli`)

`hb_render_cli` runs a `.wav` file through a factory board preset with the same engine as the plug-in
(`hb_board_process`) and writes a **24-bit stereo PCM `.wav`** at the input's sample rate, exactly as long as the input.
It reads mono or stereo 16/24/32-bit PCM or 32-bit float `.wav`. It is plain C11 with no dependencies beyond libm.

```sh
cmake --build native/hypnoboard/build --target hb_render_cli -j8
native/hypnoboard/build/HypnoBoard_artefacts/hb_render_cli [options] <in.wav> <out.wav>
native/hypnoboard/build/HypnoBoard_artefacts/hb_render_cli --list-presets | --list-pickups
```

| Flag | What it does |
|---|---|
| `--preset <idx\|name>` | Factory board preset, by its index from `--list-presets` or by name (default 0) |
| `--pickup <0..10>` | Pickup voicing (default: the preset's own; `--list-pickups` lists them) |
| `--quality <live\|hq2\|hq4>` | Oversampling quality (default `live`; every mode has 0 samples of latency) |
| `--bpm <tempo>` | Tempo for synced delays and modulation, 20–999 (default 120) |
| `--nam <path.nam>` | Load a NAM model into the preset's NAM Rig block. If the preset has none, the first amp block becomes a NAM Rig, or a free slot is used |
| `--ir <path.wav>` | Load a cab IR into every amp block of the preset (a warning if the preset has no amp) |
| `--gain <dB>` | Output gain before the 24-bit write, -60 to +24 dB (default 0) |
| `--normalize` | Scale the render so its peak sits at -1 dBFS (overrides `--gain`) |
| `-h`, `--help` | Show the usage |

It renders in 512-sample blocks. Bad options exit with code 2 and unreadable inputs with code 1, each with a message
on stderr. A render that reaches full scale is clamped and prints a `clipped` warning with the `--gain` that would fit.
Factory presets may peak up to 1.20, so use `--normalize` or a negative `--gain` for hot presets.

### Amp + Cab Simulator

An amp block (`src/hb_pedals_amp.h`, `amp` flag in the pedal definition) models a preamp, tone stack and power
amp, then a cabinet and microphones. It is all IIR, with no convolution and no lookahead, so it stays at 0
samples of latency. On an amp, the Mod-Shop keys mean:

| Mod-Shop key | On an amp block |
|---|---|
| `subdiv` | **Speaker Cabinet**: 0 1x12 Jensen, 1 2x12 Blue Alnico, 2 4x12 Greenback, 3 4x12 V30, 4 8x10 Bass, 5 1x15 Vintage, 6 Cab Bypass (DI / line out). Each amp loads its own default cab when you add it. |
| `tone_trim` | **Mic Blend**: -1 dark ribbon, 0 a 50/50 blend, +1 bright dynamic |
| `width` | Room mics (ambience and stereo spread) |
| `voltage` | Power-amp sag (0 spongy, 0.5 stock, 1 stiff) |

### Pickup Voicing

The **Pickup** menu in the top bar (`#hbPickupSelect`, global param `pickup`, 0..10) shapes the input to sound
like a different guitar or bass. It runs on the effect path, before the pedals. Voicing 0, **Direct /
Transparent**, is bit-exact and uses no CPU. Voicings 1–10: S-Style Neck Single-Coil, S-Style Pos 4 Quack,
T-Style Bridge Twang, LP PAF Humbucker, P-90 Grit, Active High-Output, Hollowbody Jazz Neck, Acoustic Piezo Body,
P-Bass Punch and J-Bass Bridge Growl. Switching voicings mid-stream fades the old one out over 5 ms and the new
one in over 5 ms, so there's no click. Loading a board preset sets its pickup.

### MIDI expression, sustain and volume

The CLAP entry (`apply_midi_cc` in `src/hb_clap.c`) reads channel control changes on the audio thread. The comment
above that function still says v1.5.0 and lists four expression knobs; the mapping itself is `hb_pedal_expr_knob`
in `src/hb_pedals.h`, which also includes Q-Tron.

| CC | What it does |
|---|---|
| CC#11 Expression | `hb_board_set_expression`. 0..127 maps to 0..1 and sweeps the mapped knob: Cry Wah Treadle (k3), Whammy Pedal (k0), Rotary Cab Speed (k0), Slow Gear Attack (k1), Q-Tron Range (k2). The board API's `-1` (not a MIDI byte) hands that knob back to the front panel. |
| CC#64 Sustain | At 64 or above, holds the first active holdable block (`azure_sky`, `hypno_portal`, `shimmer_cloud`, `spring_tank`, `micro_gran`, `freeze_pad`). Below 64, releases that same slot. |
| CC#7 Volume | Master Level, 0..127 across -24..+12 dB, echoed to the host as a parameter change. |

The locked DSP tests cover `hb_board_set_expression` on the four pedals named in Iteration 7 (0.1 vs 0.9, handback at -1, block-size invariance, and a Screamer that expression must not move). They do not drive the CLAP MIDI parser, and they do not cover Q-Tron.

### Preset Browser

Click the preset name in the top bar to open the **Preset Browser** (`#hbPresetBrowser`). It has category tabs
(Classic Rock & Blues, Clean & Boutique, Ambient & Shoegaze, Modern Metal & Prog, Bass Rigs, Vocal / Synth / DJ)
and a search box that matches preset names, categories, pickups and gear. Each row shows the preset's pickup
and its amps and pedals. Arrow keys move through the list, Enter loads a preset, and Escape closes the browser.
On 2026-12-11 the category badges were all 205, rock 36, clean 35, ambient 35, metal 35, bass 30, synth 34.
The **Pedal Vault** (`#hbVault`) adds blocks, and its **Amps & Cabs** chip lists the amp blocks. The search box
(`#hbVaultSearch`) filters by name, homage, engine and id. Enter adds the first enabled match and leaves the vault
open. Closing the vault clears the search. Typing `5150` matches `peavey_5150` and `recto_dual` (the Recto engine
named "5150 Tight").

## Build

```sh
cmake -S native/hypnoboard -B native/hypnoboard/build -DCMAKE_BUILD_TYPE=Release
cmake --build native/hypnoboard/build --target HypnoBoard_all -j8
```

Before installing, follow `native/README.md`: run `pluginval --strictness-level 8` (VST3),
`clap-validator validate` (CLAP) and `auval -v aufx HxPb HxMx` (AU), and keep a copy of the old bundles first.

## Test suite (LOCKED)

> [!IMPORTANT]
> These tests are locked, the same as the other `*_quality.c` / `*_blocks.c` suites (`native/README.md`).
> You can add tests. Never loosen a limit, skip a case or swap a test signal to make a change pass.
> Fix the DSP or UI instead, or ask Nicholas.

Run everything through the ratchet (repo root):

```sh
.venv/bin/python eval/safe_ratchet.py eval --target hypnoboard
```

Each check prints a final `<SUITE>: N passed, M failed` line. `eval/compute_baselines.py` turns that line
into a 0–1 score for the check. It takes the **first** match of `(\d+) passed` and `(\d+) failed` in the
output, so no other line may print a number followed by "passed" or "failed" (for example, the bad-file test
says "16 rejected loads").

| Check (`eval/targets.json`) | Command | What it locks |
|---|---|---|
| `dsp_unit_tests` (w 3) | `cc -O3 -Wall -Wextra -Werror -std=c11 -I native/hypnoboard/src -I native/hypnoboard/tests native/hypnoboard/tests/test_hb_dsp.c -o /tmp/hboard_dsp -lm && /tmp/hboard_dsp` | Registry integrity. Every pedal × engine gives non-silent, audibly processed, stereo-balanced output with a +12 dBFS ceiling at default knobs. Raw-pedal torture (no board NaN guard) across every engine × OS 1/2/4 with 0/1/random knob sweeps and ±10.0 spikes. Board torture with Mod-Shop extremes in every quality mode. Zero subnormal output. Instant Mix and Level knob jumps don't click or zipper. Every board and pedal preset loads. Add/remove/reorder/bypass/Bypass All/solo/parallel/looper. Empty board and bypass are bit-exact. 44.1–192 kHz. NaN/Inf params are rejected. **Pickups:** all 11 voicings. Direct is bit-exact (at the stage, on an engaged board, and after visiting another voicing). Voicings 1–10 are finite, non-silent, level-sane, audibly shaped and pairwise distinct. 22 mid-stream switches are click-free and land on the target voicing. The click metric is checked against a hard switch first, and the fade is checked to be 5 ms. **Amp + Cab:** every amp × voice × all 7 cabs is finite, non-silent, stereo-balanced and under the +12 dBFS ceiling. Each amp loads its default cab. Mic'd cabs 0–5 roll off HF above 8 kHz compared with Cab Bypass. Mic Blend 0 vs +1 changes the top end. **Headroom:** every factory board preset at nominal DI and at +12 dB hot input: finite, pickup loaded, no runaway, no expansion. **Loaded assets (Iteration 4):** the test writes a synthetic WaveNet and Linear `.nam` and 24-bit stereo `.wav` IRs (48 and 44.1 kHz) to `/tmp/hb_test_<pid>_*.{nam,wav}` (per process, Iteration 6) and loads them through `hb_board_load_asset`. Each model is finite, non-silent, under the +12 dBFS ceiling and distinct from the built-in engine and from dry; slot bypass is bit-exact. The IR is distinct from the built-in cab, Cab Bypass with the IR loaded is bit-exact against a board that never had one, and the IR is re-prepared on a 48 → 96 kHz rate change. Block sizes 1/17/512 with a model + IR stay under -90 dB residual. A mid-stream load is taken within 50 ms. 12 malformed or missing files (truncated/garbage JSON, wrong weight count, unknown architecture, non-numeric weights, empty file, non-RIFF, 8-bit, silent and truncated `.wav`, missing paths) and 4 out-of-range slot/kind calls each fail with a message, publish nothing, keep the slot's model + IR, and leave the audio bit-exact. A missing file on project reload shows `Missing: …` and plays the built-in engine. Reload, unload, double publish and a 60-cycle load/unload stress on two slots end with nothing pending or retired after `hb_board_collect_assets`. **Iteration 5:** every factory board preset peaks at or below 1.20 at nominal DI. **Tuner mute**, requested off the 32-sample control grid: it starts on the next control tick, ramps over 5 ms (±2 samples) to exact digital silence (peak == 0.0f on both channels), is click-free (a hard cut is checked first and must be flagged), and YIN still reads a 110 Hz tone as A2 within ±2 cents while muted. Unmute is click-free and bit-exact with a never-muted board once the 5 ms ramp ends. **clearFile** (the bridge's unload, `hb_board_load_asset(…, "")`): clearing the `.nam` and then the IR while playing returns ok, clears names and paths, and frees the retired assets. The IR → built-in cab crossfade is click-free (with a hard-switch teeth check), and the rig lands on a board that never loaded a file (tail < -60 dB). **Iteration 6:** the `.nam` → built-in amp crossfade is also click-free (1.25 × rule, locked). **Iteration 7:** `hb_board_set_expression` at 0.1 vs 0.9 measurably modulates Cry Wah (Classic Vocal, treadle k3), Whammy (pedal k0), Rotary Cab (speed k0) and Slow Gear (attack k1): finite, rms > -60 dBFS, peak < 4.0, residual > -40 dB, and the smoothed knob lands on 0.1 and 0.9. A live sweep 0.1 → 0.9 is click-free (1.25 × rule). While expression is held, moving the front-panel knob does not move the sounding knob; -1 hands control back (the knob glides to the saved panel value, `tel.expr` < 0) and that handback is click-free. The click metric is checked against a hard jump between the 0.1 and 0.9 tails first. With expression held at 0.65, block sizes 1/17/512 vs 64 stay under -90 dB residual. A block with no expression knob (`screamer_808`) keeps its panel value. |
| `block_invariance` (w 2) | `… tests/test_hb_blocks.c -o /tmp/hboard_blocks …` | Host blocks of 1/16/64/128/256/512 and variable 1..700 samples vs a whole-buffer render must stay under -90 dB residual. Covers every pedal × engine (plus HQ 2x/4x for oversampled pedals), every board preset, parallel flow, and knob automation at a fixed sample. |
| `live_latency_cpu_clicks` (w 3) | `… tests/test_hb_latency_perf.c -o /tmp/hboard_perf …` | Reported latency is 0 in Live/HQ2x/HQ4x. The impulse comes out at sample 0 (bit-exact) through the empty board, Bypass All and every bypassed pedal. In Live, every drive/filter/comp/trem/phaser responds at sample 0. HQ min-phase oversampling moves the peak by ≤ 16 samples. CPU: the 12-pedal board at 48 kHz / 64 must stay under 15 % of the 1333.33 µs budget (median of 5 runs, prints µs/block, %CPU, p99 and worst). HQ 4x and 12 × heaviest pedal must stay under 60 %, and bypassed pedals must sleep (median of 5 interleaved bypassed/empty measurement pairs, so one macOS load spike can't fail it). Bypass, Bypass All, engine swap, pedal swap/remove and drag-reorder must be click-free, and the click metric is checked against a hard switch first so it can't be fooled. |
| `ui_geometry_chrome` (w 2) | `node native/hypnoboard/tests/test_hb_ui_geometry.mjs` | Real headless Google Chrome (CDP, zero npm deps) at 1240×460 and 1440×520. Checks: 0 console/page errors, 0 missing assets, 0 clipped button/pill text, 0 collapsed SVGs, 0 sibling overlaps, no page overflow, pedal controls hit-testable, two pedal rows. Patch cables follow signal order (`data-from`/`data-to`) and their endpoints land on the right pedals. A real pointer drag reorders the DOM and re-patches the cables. Right-click opens the Mod-Shop fully inside the viewport (first, end of row 1 and last pedal), every card control passes the `elementFromPoint` hit-test, and Escape closes it. **Iteration 3:** the Pickup menu is visible, unclipped and changeable, and follows a loaded preset. The Preset Browser opens from the preset button inside the viewport, every category tab filters correctly (badge = list), search narrows and empties, and Escape closes it. The Vault "Amps & Cabs" tab lists exactly the amps, and adding one leaves the board clean (no overlaps, clipping or broken cables). Right-clicking that amp shows 7 Speaker Cabinet pills fully inside the viewport and the card, and clicking one switches the cab. **Iteration 4:** A/B buttons are hit-testable; switching to a fresh B copies A exactly; a knob drag and a power-footswitch click land in B; switching back to A restores the original rig exactly (full state, knob face, footswitch, `setBoardState` sent) and B keeps its edits. Clicking the tuner opens the pop-up with every part inside the viewport; Mute toggles on then off with exactly one `setGlobal tunerMute` per click while the pop-up stays open; Escape closes it. A 60 px knob drag moves the knob ≥ 0.3 off its default (paramBegin / setSlotParam / paramEnd) and a double-click glides it back to exactly its default. **Iteration 5 (with real page reloads):** the Deck switcher shows exactly the 4 finishes, all hit-testable. Clicking each one sets `data-deck` on `#hbApp`, checks only that swatch and saves it, and the same finish and look come back after a reload; the 4 finishes look different. A typed name plus **Save** lists the User preset once in the User tab and names the board. After a factory preset is loaded, clicking the User preset restores the saved rig exactly (`setBoardState` sent). It survives a reload. The first bin click only arms delete; the second removes exactly that preset (list, tab badge and storage). All of this uses real CDP mouse and keyboard input. **Iteration 6:** before the amp right-click, the test waits until the new amp is hit-testable and its position has held still for 3 frames (this fixed a rare timing failure under heavy load; no limit changed). **Favorites:** clicking a factory preset's star sets `aria-pressed`, stores it in `hypnoboard.favorites.v1` and adds 1 to the badge. The Favorites filter lists only starred presets, including that one, with list count = badge. The star survives a reload. Unstarring it inside the Favorites view removes it from the list, storage and badge, and turning the filter off brings back the full list. **Inspire Me**, clicked 3 times: each click loads a new serial board of 4–6 known, engaged blocks with exactly one amp, a valid pickup and a name that is also put in the Save box, and sends `setBoardState`. The DOM order matches the state, with 0 overlaps, 0 clipped text, no off-screen pedals and every cable present and attached. Saves screenshots. **Iteration 7:** Vault search. The test opens `#hbVault`, clicks All (an earlier check leaves the amp chip selected), types `5150` and requires the shown blocks to match the same haystack the UI filters on (including `peavey_5150` and `recto_dual`). Clearing the box restores the full list. Typing `azure` and pressing Enter adds the first enabled match and leaves the query in the box. Closing the vault clears the search, and reopening focuses an empty box. **Patch cable styles:** in `#hbPresetBrowser`, clicking Tweed Braided, Stage Black, Neon Synth and Boutique Coiled sets `#hbApp` `data-cable`, the cable SVG `data-style`, `localStorage` key `hypnoboard.cable`, a single `aria-checked` swatch, and the braid / glow / coil path classes (braid count = cables for tweed, glow count = cables for neon, coil count = cables for coiled, none of those classes for stage). Each style is still applied after a reload. |
| `hb_render_cli` smoke (not in `eval/targets.json` yet; run it directly) | `python3 native/hypnoboard/tests/test_hb_render_cli.py` (builds `hb_render_cli` first if it is missing) | `--help` lists every flag. `--list-presets` / `--list-pickups` work. 16-bit mono 44.1 kHz, 24-bit stereo 48 kHz and 32-bit float inputs give 24-bit stereo PCM at the input rate with the same frame count, non-silent and processed (wet-vs-dry > -40 dB). A full-scale render must print the clip warning. `--preset` by index and name, `--pickup`, `--quality hq2/hq4` and `--bpm` all render. Renders are byte-identical twice. `--gain -6` = -6 ± 0.1 dB and `--normalize` gives a -1 ± 0.05 dBFS peak. A synthetic Linear `--nam` and a 24-bit stereo `--ir` load and change the sound. 10 bad calls exit 2 (options) or 1 (unreadable input) with a message and leave no output file. Prints `HB_CLI: N passed, M failed`. |
| `cmake_native_build` (w 2) | `cmake --build native/hypnoboard/build --target HypnoBoard_all -j8` (configures first if needed) | CLAP + VST3 + AUv2 bundles build cleanly |

Run a single suite directly (from the repo root):

```sh
cc -O3 -Wall -Wextra -Werror -std=c11 -I native/hypnoboard/src -I native/hypnoboard/tests \
   native/hypnoboard/tests/test_hb_latency_perf.c -o /tmp/hboard_perf -lm && /tmp/hboard_perf
node native/hypnoboard/tests/test_hb_ui_geometry.mjs --shots /tmp/hb-shots   # screenshots to a custom dir
python3 native/hypnoboard/tests/test_hb_render_cli.py                        # hb_render_cli smoke test
```

The DSP suite writes its generated `.nam` / `.wav` files as `/tmp/hb_test_<pid>_*` and the CLI smoke test works in
`/tmp/hb_cli_<pid>_*/`. Each file name carries the process ID, so two runs at the same time (the ratchet plus a manual
run, or two worktrees) never overwrite or delete each other's files.

`HB_UI_DIR=<dir>` points the UI gate at another UI folder. Use it only to self-test the harness against a mock UI.
`HB_CHROME=<path>` overrides the Chrome binary.

### Locked limits

| Limit | Value | File |
|---|---|---|
| Block-size residual | < -90 dB | `test_hb_blocks.c` |
| Live latency (reported and impulse onset) | 0 samples | `test_hb_latency_perf.c` |
| HQ oversampling peak shift | ≤ 16 samples | `test_hb_latency_perf.c` |
| 12-pedal Live CPU @ 48 kHz / 64 | < 15 % of 1333.33 µs | `test_hb_latency_perf.c` |
| 12-pedal HQ 4x / 12 × heaviest pedal CPU | < 60 % | `test_hb_latency_perf.c` |
| Click / zipper | transition step ≤ 1.25 × max steady step + 0.01 | `test_hb_dsp.c`, `test_hb_latency_perf.c` |
| Wet output | rms > -60 dBFS, wet-vs-dry residual > -40 dB, L/R balance < 12 dB, peak < 4.0 | `test_hb_dsp.c` |
| Runaway | raw pedal peak < 1000 at unity; board peak < 4 × clean linear max | `test_hb_dsp.c` |
| Pickup shaping / distinctness | each voicing vs Direct residual > -20 dB; any two voicings > -20 dB; level within ±9 dB of Direct | `test_hb_dsp.c` |
| Pickup switch | click-free (1.25 × rule); tail vs settled target < -60 dB; 5 ms fade | `test_hb_dsp.c` |
| Cab HF roll-off | every mic'd cab ≥ 3 dB below Cab Bypass above 8 kHz (every amp × voice) | `test_hb_dsp.c` |
| Mic Blend | 0 → +1 moves the HF (> 5 kHz) share ≥ 1.5 dB; residual > -40 dB | `test_hb_dsp.c` |
| Preset headroom | nominal DI peak < 4.0; +12 dB input peak < 4.0 × +12 dB; peak growth ≤ +13 dB | `test_hb_dsp.c` |
| Loaded `.nam` / `.wav` IR | rms > -60 dBFS, peak < 4.0, residual vs built-in engine/cab and vs dry > -40 dB; bypass, Cab Bypass and audio after failed loads bit-exact; block sizes with assets < -90 dB residual | `test_hb_dsp.c` |
| Preset unity-gain headroom | every factory board preset peak ≤ 1.20 at nominal DI | `test_hb_dsp.c` |
| Tuner mute | starts within one 32-sample control tick; ramp 5 ms ± 2 samples; muted peak == 0.0f; click-free mute and unmute (1.25 × rule); YIN on 110 Hz within ±2 cents; bit-exact after unmute | `test_hb_dsp.c` |
| clearFile | `.nam` → built-in amp and IR → built-in cab crossfades click-free (1.25 × rule); tail vs a never-loaded board < -60 dB | `test_hb_dsp.c` |
| Expression pedal | 0.1 vs 0.9: rms > -60 dBFS, residual > -40 dB, peak < 4.0, knob lands within 1e-3; live 0.1→0.9 and -1 handback click-free (1.25 × rule); handback returns the knob to the panel value and `tel.expr` < 0; block sizes 1/17/512 vs 64 residual ≤ -90 dB. Same constants as the rows above (`LIM_NONSILENT_DB`, `LIM_PROCESSED_DB`, `LIM_PEAK_DEFAULT`, `LIM_CLICK_RATIO`, `LIM_ASSET_BLOCK_DB`) | `test_hb_dsp.c` |
| Knob reset (UI) | drag moves ≥ 0.3 off default; double-click lands within 1e-6 of default | `test_hb_ui_geometry.mjs` |
| Bypassed pedals sleep | < 4 × empty board + 2 µs/block (median of 5 pairs) | `test_hb_latency_perf.c` |
| `hb_render_cli` output | 24-bit stereo PCM at the input rate and length; rms > -60 dBFS; wet-vs-dry > -40 dB; `--gain -6` within ±0.1 dB; `--normalize` peak -1 ± 0.05 dBFS; byte-identical reruns | `test_hb_render_cli.py` |
| UI text clipping | `scrollWidth <= clientWidth + 2` | `test_hb_ui_geometry.mjs` |
| Cable endpoints | within 48 px of their pedals | `test_hb_ui_geometry.mjs` |

### Resolved: clearFile `.nam` click (locked in Iteration 6)

In v1.4.0, clearing a `.nam` model while playing restarted the built-in amp from a cold state, with a step of 1.58 × the
click limit. dsp-architect fixed it, and on 2026-12-11 the step measured 0.0192 against a 0.0331 limit (0.58 ×). It is now a
locked `hbt_check` in `test_hb_dsp.c`, using the same 1.25 × click rule and the same hard-switch teeth check as the IR crossfade.

## Latest measured results

`eval/ratchet_summary.md` and `eval/custom_metrics.json` are written by `safe_ratchet.py eval`. The counts below are
from a direct sequential run on 2026-12-11 (repo root, the commands in the table above). They are not a ratchet run.

| Suite | Result |
|---|---|
| DSP (`/tmp/hboard_dsp`) | `HB_DSP: 1006 passed, 0 failed` (header: 68 pedals, 205 board presets) |
| Blocks (`/tmp/hboard_blocks`) | `HB_BLOCKS: 760 passed, 0 failed` |
| Latency / CPU (`/tmp/hboard_perf`) | `HB_LATENCY_PERF: 35 passed, 0 failed`. Live 12-pedal board 37.91 µs/block = 2.84% of the 1333.33 µs budget. HQ 4x 88.30 µs/block = 6.62%. Worst case 12 × `orange_rock` 180.73 µs/block = 13.55%. |
| UI geometry | `UI: 178 passed, 0 failed` |
| `hb_render_cli` | `HB_CLI: 13 passed, 0 failed` (`--list-presets` listed 205 factory presets, indexed 0..204) |

The DSP unity-gain check passed on that run: all 205 presets peaked at or below 1.20. The loudest was #138 "Carrier Trem Synth Pulse" at 1.120. Expression checks for Cry Wah, Whammy, Rotary Cab and Slow Gear passed, including block-size residuals of -300.0 dB (bit-exact) at expression 0.65.
