# HypnoBoard — Bridge Contract (native ⇄ UI) + C Test API

Owner: `dsp-architect` (`native/hypnoboard/src/`). Consumers: `ui-artisan` (`ui/bridge.js`), `qa-bench` (`tests/`).
Contract version: **7** (Iteration 7 / v1.6.0: 3 legendary amps + 5 legendary pedals (68 blocks), 205 level-matched
board presets, 285 per-pedal presets, AUv2 type `aumf` so Audio Unit hosts deliver MIDI CC#11/64/7). v6 (v1.5.0)
added 3 legendary amps + 6 legendary pedals + the Cab Studio power-amp/cab block (60 blocks), 175 board presets,
253 per-pedal presets, MIDI expression (CC#11 / CC#64 / CC#7), `setGlobal expression`, `expr` telemetry, catalog
`exprKnob` / `holdable`, and a click-free warm `.nam` clear. v5 (v1.4.0)
added 8 blocks (50), 140 boards, 205 per-pedal presets and `hb_render_cli`. Iteration 4 (v4) added 3 boutique amps, 5 boutique pedals, tuner output mute, `clearFile`,
`__hbFileLoaded` and `slots[].files`. Iteration 3 (v3) added the NAM Neural
Rig, 7 iconic pedals and loadable `.nam` / `.wav` files; Iteration 2 (v2) pickup voicing, 6 amp + cab blocks, 4 studio pedals.
Any breaking change bumps `version` in `__hbSetCatalog`. Versions 2–7 only **add** fields, messages, blocks and presets: older UIs keep working.

Native side: [`hb_gui_macos.mm`](hb_gui_macos.mm) (WKWebView, scheme `hb-ui://local/ui/index.html`, bundle
resource folder `Contents/Resources/hypnoboard-root/ui/`). Engine: [`hb_board_core.h`](hb_board_core.h).

---

## 1. Model

- **12 slots** with stable ids `0..11`. A slot holds one pedal model (or is empty).
- **Order**: a permutation of the 12 slot ids over 12 positions. Positions `0..5` = **Row 1** (left→right),
  `6..11` = **Row 2**. The UI only sees occupied slots: `rows: [[ids…], [ids…]]` (≤ 6 per row).
- **Signal flow**: `serial` = IN → Row 1 → Row 2 → OUT. `parallel` = IN splits to both rows, outputs averaged (½ + ½).
- **Model ids** (stable strings; numeric index is append-only):
  `azure_sky, dl4000, screamer_808, centaur_gold, rodent_pro, woolly_pi, ce200_chorus, phase_900, carbon_tape,
  dyna_squeeze, cry_wah, trem_twin, flange_mistress, octa_pog, lofi_vinyl, hypno_portal` (index 1..16),
  then (Iteration 2) amp + cab blocks `dream_65, ruby_63, lion_68, recto_dual, svt_bass, jazz_120` (17..22, category
  `amp`) and pedals `noise_gate` (23, `dynamics`), `graphic_eq` (24, `utility`), `shimmer_cloud` (25, `time`),
  `tape_sat` (26, `drive`), then (Iteration 3) `nam_rig` (27, `amp`), `fuzz_face` (28, `drive`), `blues_driver`
  (29, `drive`), `uni_vibe` (30, `modulation`), `pitch_wham` (31, `pitch`), `spring_tank` (32, `time`), `rotary_cab`
  (33, `modulation`), `acoustic_sim` (34, `utility`), then (Iteration 4) amps `dumble_ods` (35, `amp`), `orange_rock`
  (36, `amp`), `bass_di` (37, `amp`) and pedals `ep_preamp` (38, `drive`), `chainsaw_hm` (39, `drive`), `micro_gran`
  (40, `time`, additive, tempo), `arcade_crush` (41, `lofi`, tempo), `dim_rack` (42, `utility`), then (Iteration 5)
  amps `soldano_100` (43, `amp`), `hiwatt_100` (44, `amp`) and pedals `tube_driver` (45, `drive`), `octave_fuzz` (46,
  `drive`), `synth_9` (47, `filter`), `ring_thing` (48, `modulation`, tempo), `space_echo` (49, `time`, additive,
  tempo), `bus_glue` (50, `dynamics`), then (Iteration 6) amps `peavey_5150` (51, `amp`), `tweed_champ` (52, `amp`),
  `friedman_be` (53, `amp`) and pedals `king_tone` (54, `drive`), `harm_perc` (55, `drive`), `slow_gear` (56,
  `dynamics`), `seek_wah` (57, `filter`, tempo), `vb20_vib` (58, `modulation`), `freeze_pad` (59, `time`, additive,
  Hold = freeze latch) and `cab_studio` (60, `utility`, amp block: power amp + cab + dual-mic room only; knobs
  `Mic Blend, Room, Presence, Sag, Output`; loads `.wav` cab IRs like every amp), then (Iteration 7) amps
  `bassman_59` (61, `amp`), `bogner_ub` (62, `amp`), `ampeg_b15` (63, `amp`) and pedals `zen_drive` (64, `drive`),
  `treble_boost` (65, `drive`), `q_tron` (66, `filter`, expression = Range), `ep3_echo` (67, `time`, additive, tempo),
  `plate_140` (68, `time`, additive).
  **68 blocks total.** Amps sit in any slot like a pedal
  (draggable anywhere in the chain).
- **NAM Neural Rig** (`nam_rig`, amp block, knobs `Input, Bass, Mid, Treble, Output`): 4 built-in engines
  `Boutique Crunch, American Clean, British Stack, Modern Djent`. The built-in engines are small neural-style
  waveshaper networks inside our own amp model — **designed voicings, not captures of real amps**. Load a
  `.nam` file (Neural Amp Modeler: WaveNet, LSTM or Linear) to replace the preamp + power amp with that capture;
  Bass/Mid/Treble then act as a post-EQ, Input is −12..+12 dB into the model, Output −24..+6 dB. The model runs at
  the host sample rate (models trained at 48 kHz sound slightly different at 44.1/96 kHz; no resampling, 0 latency).
  Output is normalized to −18 dBFS using the file's `metadata.loudness` when present.
- **Cab IRs**: any amp block (`dream_65` … `jazz_120`, `nam_rig`) can load a `.wav` impulse response (16/24/32-bit
  PCM or 32/64-bit float, mono or stereo → mono, any rate → resampled to the host rate). It **replaces the built-in
  cab model and mic blend**; Cab Model `Cab Bypass` (6) still bypasses it. Taken from the first 2048 taps / 43 ms,
  faded and energy-normalized; zero-latency direct convolution.
- **Iteration 4 blocks** (knobs · engines):
  - `dumble_ods` Steel String ODS — `Volume, Bass, Mid, Treble, Ratio` · `Clean Glass, Jazz-Rock, HRM Overdrive,
    Preamp Boost`. **Ratio** (new knob role) sets how hard the overdrive channel is pushed. Default cab 2x12 Blue Alnico.
  - `orange_rock` Tangerine Terror 100 — `Gain, Bass, Mid, Treble, Master` · `Dirty British, Stoner Fuzz, Clean Chiming,
    Doom Stack`. Default cab 4x12 V30.
  - `bass_di` SansBass DI — `Drive, Bass, Mid, Treble, Blend` · `Classic SVT Grit, Modern Clank, Vintage Motown, Clean
    Studio DI`. **Blend** (new knob role) mixes the clean DI under the driven path (0 clean … 1 fully driven). Default
    cab `Cab Bypass` (DI line out); any cab or `.wav` IR can still be chosen.
  - `ep_preamp` EP Tape Preamp — `Boost, Tone, Warmth` · `Vintage +3dB, Bright Cut, Fat Low, 18V Studio`.
  - `chainsaw_hm` Chainsaw HM-20 — `Level, Low, High, Dist` · `Swedish Chainsaw, Parametric Scoop, Tight Modern, Doom Wall`.
  - `micro_gran` Microcosm Granular — `Activity, Repeats, Space, Filter, Mix` · `Mosaic Clouds, Glitch Arp (tempo
    synced), Reverse Swell, Freeze Drone`. Additive (returns wet only); the Hold footswitch freezes the 3 s buffer.
  - `arcade_crush` Arcade Crush 8-Bit — `Sample, Bits, Filter, Mix` · `8-Bit Reduce, Ring-Mod Synth, Stutter Gate
    (tempo synced), Atari Fuzz`.
  - `dim_rack` Dimension Studio Rack — `Detune, Spread, Tone, Mix` · `MicroPitch ±9c, Dimension 4-Btn, Haas Studio,
    Mono-Safe Wide` (mono sum stays exactly the input in Mono-Safe Wide).
- **Iteration 5 blocks** (knobs · engines):
  - `soldano_100` SLO-100 Hot-Rod — `Gain, Bass, Mid, Treble, Master` · `Overdrive Lead, Crunch, Clean Glass, Brown BE
    Mod`. Default cab 4x12 V30. Accepts a `.wav` IR like every amp.
  - `hiwatt_100` Hi-Wattage DR103 — `Volume, Bass, Mid, Treble, Presence` · `Clean Headroom, Linked Channels, Cranked
    Stadium, Bass Stack`. Default cab 4x12 Greenback.
  - `tube_driver` Butler Tube Drive — `Drive, Low, High, Level` · `Warm 12AX7, Bias Starved, Violin Lead, Tube Boost`.
    Low/High are ±12 dB shelves (120 Hz / 2.8 kHz).
  - `octave_fuzz` Octavia '67 — `Boost, Fuzz, Tone, Level` · `Classic '67, Sub-Octave, Ring-Fuzz, Clean Oct-Up`. The
    octave-up comes from full-wave rectification (sounds best on the neck pickup, above the 7th fret); Sub-Octave adds a
    zero-latency tracked square one octave down.
  - `synth_9` Synth-9 Analog — `Sub, Voice, Filter, Resonance, Mix` · `Analog Sub, Square Lead, Brass Swell, Acid
    Filter`. Guitar-to-synth: a zero-latency pitch tracker drives a square/saw voice + sub-octave through an envelope-swept
    resonant low-pass; Mix blends the dry guitar. Monophonic: play single notes.
  - `ring_thing` Ring Thing MF-102 — `Freq, Rate, Amount, Drive, Mix` · `Classic Ring, Carrier Trem, Synth Bell,
    Sub-Harmonic`. Rate (LFO on the carrier, ±3 octaves at full Amount) follows Tempo Sync.
  - `space_echo` Space Echo RE-200 — `Rate, Intensity, Echo Vol, Reverb, Tone` · `Heads 1+2, Heads 2+3, All 3 + Spring,
    Dub Oscillate`. Additive (returns wet only). Three tape heads at 1×/2×/3× the head spacing with wow + flutter and a
    spring tank; in `Dub Oscillate`, Intensity near the top of its range self-oscillates (soft-limited). Tap tempo sets the shortest
    active head.
  - `bus_glue` Bus Glue 4000 — `Threshold, Ratio, Attack, Makeup, Mix` · `Bus 4:1 Glue, Heavy Nuke, Tape Limiter,
    Parallel Punch`. Stereo-linked, program-dependent release, automatic makeup; Bus ratio steps 2/4/10.
- **Iteration 7 blocks** (knobs · engines):
  - `bassman_59` Tweed Bassman '59 — `Volume, Bass, Mid, Treble, Presence` · `Normal Warm, Bright Twang, Jumped Channels,
    Hot Blues`. Default cab 1x12 Jensen.
  - `bogner_ub` Uber-Gain 120 — `Gain, Bass, Mid, Treble, Presence` · `Ch3 Tight, Ch4 Mega, Vintage Crunch, Clean Glass`.
    Default cab 4x12 V30.
  - `ampeg_b15` Flip-Top B-15 — `Volume, Bass, Treble, Sag, Master` · `'64 Motown, Warm Finger, Flatwound Thump, Driven
    Tube`. No Mid knob (mid is baked into the voice). Default cab 1x15 Vintage.
  - `zen_drive` Zen Drive D-Style — `Volume, Gain, Tone, Voice` · `Classic Zen, Warm Jazz, Voice Bright, High Gain`.
  - `treble_boost` Rangemaster '66 — `Boost, Range, Tone, Level` · `Classic Treble, Full-Range, Mid Boost, OC44 Sizzle`.
    Range sets the germanium treble-boost corner (low = brightest).
  - `q_tron` Q-Tron Funk Envelope — `Drive, Peak, Range, Mix` · `LP Funk, BP Vocal, HP Disco, Reverse Sweep`. Expression
    (CC#11) drives Range.
  - `ep3_echo` Echoplex EP-300 — `Time, Sustain, Echo Vol, Flutter, Tone` · `Fresh Tape, Aged Flutter, Slapback '55,
    Self-Oscillate`. Additive (returns wet only), tempo-synced. Tap tempo sets the sliding-head delay.
  - `plate_140` Studio Plate 140 — `Decay, Pre-Delay, Damping, Low Cut, Mix` · `Bright Steel, Warm Gold, Vocal Short,
    Huge Cathedral`. Additive (returns wet only). Not a Hold target.
- Loaded files belong to the **slot id**. Changing a slot's model clears assets the new model cannot use
  (any non-amp clears the IR; anything but `nam_rig` clears the `.nam`); removing a pedal, loading a board
  preset or `resetBoard` clears them; `duplicatePedal` loads the same files into the copy. Paths are saved with
  the project and re-read from disk on load.
- **Pickup / guitar input voicing** (global `pickup`, 0..10): `0 Direct / Transparent` (bit-exact bypass),
  `1 S-Style Neck Single-Coil, 2 S-Style Pos 4 Quack, 3 T-Style Bridge Twang, 4 LP PAF Humbucker, 5 P-90 Grit,
  6 Active High-Output, 7 Hollowbody Jazz Neck, 8 Acoustic Piezo Body, 9 P-Bass Punch, 10 J-Bass Bridge Growl`.
  IIR voicing in front of Row 1 (and Row 2 in parallel flow), 0 samples latency, 5 ms crossfade on change.
  It shapes the **effect path only**: Bypass All and Board Mix 0 still return the raw input.
- Knobs are **normalized 0..1**, keys `k0..k4` (pedals use 3–5; names/defaults come from the catalog).
- **Mod Shop (deep) keys** — native units:

| key | range | default | notes |
|---|---|---|---|
| `mix` | 0..1 | 1 | wet/dry for the slot. Time pedals: wet level on top of a full dry path |
| `trim` | −24..+12 dB | 0 | effect path only (bypass stays unity) |
| `tone_trim` (alias `eq`) | −1..+1 | 0 | tilt EQ around 800 Hz (±6 dB) on the effect path |
| `trails` | 0/1 (bool ok) | 1 | time pedals keep ringing after bypass |
| `voltage` | 0..1 | 0.5 | 0 = sagging 7 V, 0.5 = 9 V, 1 = 18 V headroom (drives) |
| `width` | 0..1 | 0.5 | stereo spread |
| `subdiv` | 0..6 or label | 0 | `Free, 1/4, 1/8., 1/8, 1/4T, 1/16, 1/32` (host tempo) |
| `os` | 0..3 or `auto/live/hq2/hq4` | 0 | per-pedal oversampling; `auto` follows global Quality |

**Amp blocks reuse the deep keys** (catalog `amp: true`; deep entries carry `ampName` / `ampLabels`):

| key | amp meaning |
|---|---|
| `subdiv` | **Cab Model** 0..6 or label: `1x12 Jensen, 2x12 Blue Alnico, 4x12 Greenback, 4x12 V30, 8x10 Bass, 1x15 Vintage, Cab Bypass` (6 = DI / line out). Loading an amp sets its default cab (`cabDef`: Dream 0, Ruby 1, Lion 2, Recto 3, SVT 4, Jazz 1) |
| `tone_trim` | **Mic Blend** −1 dark ribbon .. 0 50/50 .. +1 bright dynamic. Replaces the tilt EQ on amps |
| `width` | **Room Mics**: early-reflection ambience + stereo spread, added on top of the undelayed direct sound |
| `voltage` | **Power Sag**: 0 = spongy rectifier / Variac, 0.5 = stock, 1 = stiff supply |
| `mix` / `trim` / `os` | as for every pedal (dry/wet, output trim, oversampling) |

---

## 2. UI → native

`window.webkit.messageHandlers.hb.postMessage({type, ...})`. Unknown types are ignored. Every message is
pushed into a lock-free SPSC queue and applied by the audio thread (host gets param events + gestures).

| type | payload | effect |
|---|---|---|
| `ready` / `getState` | – | **Required on boot.** Native replies with `__hbSetCatalog`, `__hbSetPresets`, `__hbSetBoardState`, then starts 60 fps telemetry |
| `setSlotParam` | `{slot, param, value}` | `param` = `k0..k4` or a deep key above (also `engine`, `bypass`) |
| `paramBegin` / `paramEnd` | `{slot, param}` | host automation gesture around knob drags |
| `setSlotEngine` | `{slot, engine}` | engine index into the model's `engines[]` (5 ms click-free swap) |
| `setSlotBypass` | `{slot, bypass}` | 5 ms crossfade |
| `setSlotSolo` | `{slot, solo}` | any soloed slot ⇒ all non-soloed slots bypassed |
| `setPedalType` | `{slot, model}` | swap model in place (defaults loaded) |
| `reorderSlots` | `{rows:[[…],[…]]}` or `{order:[12 ids]}` | 5 ms crossfade through dry |
| `addPedal` | `{model, slot?, row, index?}` | uses `slot` if free (UI-chosen id), else first free slot; inserted at `row/index` |
| `removePedal` | `{slot}` | slot becomes empty |
| `duplicatePedal` | `{slot, newSlot?, row?, index?}` | copies every param of `slot` into `newSlot` |
| `loadBoardPreset` | `{index}` | factory board preset (order reset to identity) |
| `loadPedalPreset` | `{slot, index}` | per-model preset (engine + knobs) |
| `setGlobal` | `{key, value, db?}` | `mix` 0..1 · `level` **normalized 0..1** over −24..+12 dB (`db` wins if sent) · `input` dB · `flow` `serial/parallel` · `quality` `live/hq2/hq4` · `bypassAll` bool · `pickup` 0..10 or pickup name · **v4** `tunerMute` bool: silences the output with a 5 ms click-free fade while the tuner keeps reading the input (not saved with the project; replies `__hbSetBoardState`) |
| `pedalAction` | `{slot, action, value?, intervalMs?}` | `tap` (sets Time knob; uses `intervalMs` if sent) · `loop_rec` · `loop_play` · `loop_stop` · `loop_clear` · `loop_dub` · `reverse` (DL-4000 looper) · `hold` / `infinite` (`value` 1/0, momentary or latched freeze) |
| `setBoardState` | `{state}` | full replace, same schema as `__hbSetBoardState` |
| `resetBoard` | – | empty board, defaults |
| `setParamId` | `{id, value}` | escape hatch: raw CLAP param id |
| `loadNamFile` | `{slot, path}` | **v3.** Load a `.nam` model into `slot` (`path` "" unloads). Parsed on the main thread, swapped in through a 5 ms dry crossfade. Replies `__hbAssetResult` |
| `loadIrFile` | `{slot, path}` | **v3.** Load a `.wav` cab IR into an amp `slot` (`path` "" unloads). Replies `__hbAssetResult` |
| `clearFile` | `{slot, kind: "nam"\|"ir"}` | **v4.** Unload that slot's `.nam` model or cab IR (5 ms crossfade back to the built-in model / cab). Replies `__hbAssetResult` + `__hbFileLoaded` (`name: ""`), then `__hbSetBoardState` |
| `pickFile` | `{slot, kind: "nam"\|"ir"}` | **v3.** Opens the macOS file picker (filtered to `.nam` / `.wav`), then loads the choice like the messages above. Cancel replies `__hbAssetResult` with `cancelled: true` |

Looper footswitches (DL-4000 engine `Live Looper`): `loop_rec` = DL4 record switch (rec → play → overdub → play…),
`loop_play` = play/stop toggle. **`telemetry.loop.state` is authoritative** — render footswitch LEDs from it.
One looper per board (12 s stereo); it belongs to the first slot running DL-4000 / Live Looper.

## 3. Native → UI

All payloads are JSON objects passed directly (not strings).

### `window.__hbSetCatalog(catalog)` — once after `ready`
```js
{ version: 7, slots: 12, rowSlots: 6,
  pickups: ["Direct / Transparent", …11],             // v2
  cabModels: ["1x12 Jensen", …7],                     // v2
  pedals: [{ index, id, name, homage, category, additive, usesOs, usesTempo,
             amp /*v2 bool*/, cabDef /*v2: default cab, -1 for pedals*/,
             exprKnob /*v6: knob index the expression pedal drives, -1 none*/, holdable /*v6: CC#64 / Hold target*/,
             knobs: [{name, def}], engines: ["Plate", …], presets: [{name, engine, k:[5]}] }],
  deep: [{ key, name, min, max, def, stepped, labels?,
           ampName?, ampMax?, ampLabels? /*v2: what the key means on amp blocks*/ }] }
```
(`ui/dsp-catalog.js` is generated from the same C tables by `ui/tools/gen_dsp_catalog.mjs`.)

### `window.__hbSetPresets({board, pedal})`
```js
{ board: [{name, category, pickup /*v2 0..10*/, pickupName /*v2*/, pedals: ["dyna_squeeze", …]}],
  pedal: { azure_sky: ["Cathedral Plate", …], … } }
```
205 board presets in 6 categories: `Classic Rock & Blues` (36), `Clean & Boutique` (35), `Ambient & Shoegaze` (35),
`Modern Metal & Prog` (35), `Bass Rigs` (30), `Vocal / Synth / DJ` (34) — the 30 added in v7 (indices 175–204) feature
the Iteration 7 blocks; the 35 added in v6 (140–174) the Iteration 6 blocks; the 32 added in v5 (108–139) the Iteration 5
blocks. Loading one also sets `pickup` (and each amp's cab). **v4: every board preset is level-matched** — a preset may
set a slot's Mod Shop `trim` so that the board peaks ≤ 1.15 (≈ +1.2 dBFS) on the standard test DI (`hbt_gen_guitar`,
~0.5 peak, 1 s). v7 measured worst case 1.120 (the pre-v7 board; the 30 v7 boards are ≤ 1.086). 285 per-pedal presets
(≥ 4 per model on the Iteration 7 blocks; ≥ 3 per model overall).

### `window.__hbSetBoardState(state)` — after `ready` and on every change (host automation, preset, drained UI edit)
```js
{ preset: 0,               // last loaded factory board preset, -1 after setBoardState
  flow: "serial"|"parallel", quality: "live"|"hq2"|"hq4", bypassAll: false,
  tunerMute: false,        // v4 (also accepted by setBoardState)
  mix: 1, level: 0.6667 /*normalized*/, levelDb: 0, input: 0,
  latencyMs: 0.0, latencySamples: 0,
  pickup: 0,               // v2: 0..10 (also accepted by setBoardState)
  rows: [[0,1,2,3], [6,7]],
  slots: { "0": { model: "dyna_squeeze", bypass: false, solo: false, hold: false, engine: 0,
                  k: [0.45,0.3,0.5,1,0],
                  deep: { mix, trim, tone_trim, trails, voltage, width, subdiv, os: "auto"|"live"|"hq2"|"hq4" },
                  files: { nam: "", ir: "" } }, … },                  // v4: loaded file names ("" = none)
  assets: { "3": { nam: "Fender Deluxe", namPath: "/…/deluxe.nam",   // v3: only slots with a loaded file
                   ir: "", irPath: "" } } }                            //     "Missing: x.nam" = saved file not found
```
Only occupied slots appear in `slots`. During a `paramBegin…paramEnd` gesture, edits to that param alone do not
trigger a push (no echo fight while dragging).

### `window.__hbAssetResult(r)` — v3, after `loadNamFile` / `loadIrFile` / `pickFile`
```js
{ slot: 3, kind: "nam"|"ir", ok: true, name: "Fender Deluxe", error: "" }   // ok false: error says why
{ slot: 3, kind: "nam", ok: false, cancelled: true }                         // file picker cancelled
```
A successful load also pushes `__hbSetBoardState` (with `assets`).

### `window.__hbFileLoaded(f)` — v4, after every `loadNamFile` / `loadIrFile` / `pickFile` load and every `clearFile`
```js
{ slot: 3, kind: "nam"|"ir", name: "Fender Deluxe", ok: true }   // clearFile: name "" , ok true
```
Sent right after `__hbAssetResult` (not on a cancelled picker).

### `window.__hbTelemetry(t)` — 60 fps while visible
```js
{ in: [l, r], out: [l, r],            // linear peak hold (300 ms decay)
  inRms: [l, r], outRms: [l, r],
  tuner: { hz, note: "E"|"" , octave, cents, conf },   // YIN on the main thread, 20 Hz update, note "" when silent
  latencyMs: 0.0, latencySamples: 0, quality: "LIVE"|"HQ 2x"|"HQ 4x",
  cpu,                                // % of the real-time budget (audio thread, smoothed)
  sr, bpm,
  slots: [{ level, active }] ×12,     // per-slot output peak, engage 0..1 (by slot id)
  loop: { state: "stop"|"rec"|"play"|"dub", owner: slotId|-1, len: seconds, pos: 0..1 },
  expr }                              // v6: smoothed expression pedal 0..1, -1 = not in use (no CC#11 yet)
```

### MIDI expression (v6 / v1.5.0)
The plug-in has one MIDI input (CLAP note port, MIDI dialect; VST3 event bus via the wrapper). Control changes on
any channel:

| CC | does |
|---|---|
| **#11 Expression** | 0..127 → 0..1 drives the `exprKnob` of every block on the board, smoothed on the 32-sample control grid: `cry_wah` Treadle (k4), `pitch_wham` Pedal (k1), `rotary_cab` Speed (k1, slow ↔ fast ramp), `slow_gear` Attack (k2), `q_tron` Range (k3, v7). While active it overrides those knobs' saved values (the saved values return when `expression` is set to −1). |
| **#64 Sustain** | ≥ 64: Hold/Freeze on the first active (non-bypassed) `holdable` block in signal order (`azure_sky`, `hypno_portal`, `shimmer_cloud`, `spring_tank`, `micro_gran`, `freeze_pad`); < 64 releases that same slot. |
| **#7 Volume** | 0..127 → Master Level −24..+12 dB (linear in dB; 85 ≈ 0 dB), echoed to the host as a Master Level param change. |

UI: `setGlobal {key: "expression", value: 0..1 | -1}` moves the same expression pedal (−1 = off). Telemetry `expr`
shows where it is.

---

## 4. Real-time guarantees (what the engine promises)

- `process()` is lock-free, wait-free, **zero heap allocations**, no mutexes, no I/O. Allocation happens only in
  `activate()` (one block: 12 slot arenas sized for the largest model at the host rate + the 12 s looper).
- **Algorithmic latency = 0 samples** in Live *and* HQ (oversampling uses minimum-phase polyphase IIR halfbands,
  ≥ 69 dB rejection, no lookahead). Pitch/chorus/delay effects have their inherent effect delay; the dry path never does.
- Bypass, engine/model swap, reorder, flow change and Bypass All = **5 ms** linear crossfades.
- **Control grid**: parameters are latched every 32 samples on an *absolute* sample counter, so output is
  bit-identical for any host block size or CLAP event split (worst-case control delay 31 samples ≈ 0.65 ms @ 48 kHz).
- Bypassed non-time pedals cost zero CPU; bypassed time pedals sleep once their tail is below −100 dBFS for 250 ms.
- NaN/Inf guard per slot (re-inits that pedal, passes dry for that chunk). FTZ/DAZ set inside `hb_board_process`.
- v6: clearing or replacing a `.nam` while playing is a **warm swap**: the incoming engine (or the built-in amp)
  runs for 50 ms in parallel, then a 5 ms crossfade; the outgoing model is retired afterwards (max sample
  step 0.0192 vs the 0.0331 click limit, was 0.0524 in v1.4.0).
- `.nam` / `.wav` files are read, parsed, resampled and pre-warmed on the **main thread**; the audio thread only takes
  a finished pointer (atomic exchange) at a slot's next swap point and hands the old one back; the main thread frees it
  (GUI timer / CLAP `on_main_thread`). No allocation, lock or file access ever happens in `process()`.

## 5. CLAP parameters (host automation)

199 params, stable ids: globals `0..6` (`Input Gain, Board Mix, Master Level, Bypass All, Quality Mode, Signal Flow,
Pickup Voicing`; id 6 is new in v2 and loads as Direct from older sessions),
slot `s` param `j` → id `16 + 16·s + j` with `j`: `0 Pedal (not automatable), 1 Engine, 2 Bypass, 3..7 Knob 1–5,
8 Mix, 9 Trim, 10 Tone Tilt, 11 Trails, 12 Voltage, 13 Stereo Width, 14 Tempo Sync, 15 Oversampling`.
On amp slots the host shows `14` as the Cab Model name and `10` as `Mic Blend ±N`.
State chunk `HBS1`: `{magic, version, count}` + `count × {u32 id, f32 value}` + `u64 packed order` + `u32 solo mask`,
then (v1.2.0) `HBA1` `{magic, count}` + `count × {u8 slot, u8 kind 0 nam / 1 ir, u16 len, len bytes path}`.
Older states have no `HBA1` and load with no files. A missing file keeps its path and shows `Missing: <name>`.
AUv2 `aumf` (music effect, v7; was `aufx`) / `HxPb` / `HxMx`, CLAP id `org.bradfieldenterprises.hypnoboard`, version 1.6.0.
`aumf` is what makes Audio Unit hosts deliver MIDI CC#11/64/7 to the effect. CLAP also exposes
`note-ports` (1 MIDI input, v1.5.0) for the CC map above.

---

## 6. C test API (`#include "hb_board_core.h"`, plain C11, no clap.h)

`cc -std=c11 -O3 -Wall -Wextra -Werror -I native/hypnoboard/src test.c -lm`

| call | purpose |
|---|---|
| `hb_board *hb_board_new(float sr)` / `hb_board_free(b)` | create (allocates) / destroy |
| `hb_board_process(b, inL, inR, outL, outR, n)` | stereo process, any `n`, in-place safe |
| `hb_pedal_count()` → 68, `hb_pedal_get(i)` (1..68) → `{id, name, nknobs, knob_names, knob_def, nengines, engine_names, additive, uses_os, uses_tempo, keep_running, amp, cab_def}`, `hb_pedal_find("id")` | registry |
| `hb_board_set_pickup(b, idx)` · `hb_board_pickup(b)` · `hb_pickup_count()` → 11 · `hb_pickup_name(idx)` | pickup voicing (v2) |
| `hb_board_set_slot_pedal(b, slot, i)` / `hb_board_remove_pedal(b, slot)` | load model with defaults / empty |
| `hb_board_set_bypass(b, slot, on)` · `hb_board_set_engine(b, slot, e)` · `hb_board_set_knob(b, slot, k, v01)` · `hb_board_set_deep(b, slot, HB_SP_MIX…HB_SP_OS, v)` · `hb_board_set_solo` · `hb_board_set_hold` | slot control |
| `hb_board_move(b, fromPos, toPos)` · `hb_board_set_order(b, int[12])` · `hb_board_get_order(b, int[12])` | order (positions 0–5 Row 1, 6–11 Row 2) |
| `hb_board_load_preset(b, i)` · `hb_board_preset_count()` | 205 factory boards (`hb_board_presets[i].pickup`; `.slot[k].trim` dB leveling trim, v4) |
| `hb_board_load_pedal_preset(b, slot, i)` · `hb_pedal_preset_count(pedalIndex)` | ≥ 3 per model (285 total; 4–5 per Iteration 7 block) |
| `hb_board_load_asset(b, slot, HB_ASSET_NAM/HB_ASSET_IR, path, remember_missing, err, errlen)` → 0 ok · `hb_board_asset_name(b, slot, kind)` · `hb_board_asset_path(…)` · `hb_board_collect_assets(b)` | load / unload (`""`) a `.nam` or `.wav` IR (main thread); free retired files |
| `hb_nam_load(path, err, n)` · `hb_nam_run(m, x)` · `hb_nam_reset(m)` · `hb_nam_free(m)` · `hb_ir_load(path, sr, err, n)` · `hb_ir_free(ir)` (`hb_nam.h`) | standalone NAM inference / IR loader |
| `hb_board_set_quality(b, 0 Live / 1 HQ 2x / 2 HQ 4x)` · `hb_board_latency_samples(b)` → 0 | quality / latency |
| `hb_board_set_flow(b, 0/1)` · `hb_board_set_tempo(b, bpm)` · `hb_board_set_param(b, id, v)` | globals |
| `hb_board_settle(b)` | apply pending changes instantly (skip the 5 ms fades) — call after config changes unless testing fades |
| `hb_board_reset(b)` | clear DSP history, keep params |
| `hb_board_loop_cmd(b, slot, HB_LCMD_REC/PLAY/STOP/CLEAR/DUB)` | looper footswitches |
| `hb_board_set_tuner_mute(b, on)` · `hb_board_tuner_mute(b)` | v4 tuner mute: output fades to silence over 5 ms (lock-free, any thread); the tuner ring keeps the input. Also `HB_MSG_TUNER_MUTE` (`a` = 0/1) |
| `hb_board_set_expression(b, v01)` (−1 = off; any thread, lock-free) · `hb_board_expression(b)` · `hb_pedal_expr_knob(i)` · `hb_pedal_holdable(i)` · `hb_board_first_holdable(b)` | v6 expression pedal / CC#64 target |
| `b->tel` | telemetry (`in_peak`, `out_peak`, `slot_level[12]`, `slot_active[12]`, `loop_*`, `expr` (v6), tuner ring) |
| `hb_tuner_detect(x, n, fs)` (`hb_tuner.h`) | YIN pitch detector used by the GUI |

Changes made with the setters are latched on the next 32-sample control tick and faded over 5 ms.

## 7. Offline render CLI (`hb_render_cli`, v1.4.0; v1.6.0 adds the Iteration 7 blocks and boards)

Plain C11, no dependencies beyond libm ([`hb_render_cli.c`](hb_render_cli.c); CMake target `hb_render_cli`, built
into `build/HypnoBoard_artefacts/`). Same engine as the plug-in (`hb_board_process`, 512-frame blocks; output is
block-size invariant, so it matches a host render).

```
hb_render_cli [--preset <idx|name>] [--pickup 0..10] [--quality live|hq2|hq4] [--bpm N]
              [--nam model.nam] [--ir cab.wav] [--gain dB | --normalize] in.wav out.wav
hb_render_cli --list-presets | --list-pickups
```

- Input: mono or stereo, 16/24/32-bit PCM or 32-bit float (also WAVE_FORMAT_EXTENSIBLE); unknown chunks are skipped.
  Mono is fed to both channels.
- Output: 24-bit stereo PCM at the input's sample rate, **exactly as many frames as the input** (0 latency, no
  tail added: pad the input with silence to keep delay/reverb tails).
- `--preset` takes an index or a name (exact, case-insensitive, or a unique part of a name). Default 0.
- `--pickup` overrides the preset's pickup voicing; `--quality` sets Live / HQ 2x / HQ 4x oversampling.
- `--nam` loads into the preset's NAM Rig block, else replaces its first amp, else uses the first empty slot.
  `--ir` loads into every amp block (warns and is ignored if the preset has none).
- Samples past 0 dBFS are clipped in the 24-bit file and counted in a warning; `--normalize` sets the peak to −1 dBFS.
- Exit codes: 0 ok, 1 file/asset error, 2 bad arguments.

**Note for `ui-artisan` (v5):** regenerate `ui/dsp-catalog.js` with `node ui/tools/gen_dsp_catalog.mjs` to pick up
blocks 43–50, their presets and the 140 board presets. The catalog's `version` is now 5 (no shape change).

**Note for `ui-artisan` (v6):** regenerate `ui/dsp-catalog.js` (`node ui/tools/gen_dsp_catalog.mjs`) for blocks
51–60, their presets and the 175 board presets; the catalog's `version` is now 6 and each pedal gains `exprKnob` /
`holdable`. Telemetry adds `expr`; `setGlobal` accepts `expression`.

**Note for `ui-artisan` (v7):** regenerate `ui/dsp-catalog.js` (`node ui/tools/gen_dsp_catalog.mjs`) for blocks
61–68 (`bassman_59`, `bogner_ub`, `ampeg_b15`, `zen_drive`, `treble_boost`, `q_tron`, `ep3_echo`, `plate_140`),
their 37 per-block presets and the 205 board presets. The catalog's `version` is now 7 (no new fields). `q_tron`
reports `exprKnob` 2 (Range). Do not edit `ui/` from the DSP side.
