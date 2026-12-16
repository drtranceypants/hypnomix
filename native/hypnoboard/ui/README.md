# HypnoBoard UI (`native/hypnoboard/ui/`)

The half-screen pedalboard UI is plain HTML/CSS/JS with no build step and no ES modules, so it loads
from the plugin's WKWebView custom scheme, from `file://`, and from `http://localhost`.

| File | Role |
| --- | --- |
| `index.html` | Shell: top rail (preset name + Preset Browser, A/B compare, pickup selector, tuner button + tuner pop-up, flow, bypass, mix, level), deck (wood side panels, jack panels, rows, power strip), cable SVG, Pedal Vault, popovers |
| `styles.css` | Layout, rail, deck, cables, Vault, Mod-Shop card (with the amp Speaker Cabinet row), Preset Browser, amp-head structure. Deck sizes are in `em`; `app.js` sets the font-size so 2×6 pedals always fit (960×380 → 1600×540) |
| `pedals.css` | The 32 stompbox and 10 amp-head finishes (including the NAM Neural Rig and the SansBass DI preamp) plus the knob-style palettes |
| `dsp-catalog.js` | **Generated** from `src/hb_pedals.h` and `src/hb_presets.h` (knob order, labels, defaults, engines, pedal and board presets). Don't edit it by hand |
| `catalog.js` | Each block's look (finish, knob style, layout, footswitches, which knobs sit on the pedal and which go in the Mod-Shop) merged with `HB.DSP`; amp Mod-Shop controls (`HB.AMP_DEEP`: Cab Model, Mic Blend, Room Ambience, Power-Amp Tube Sag); pickups; Preset Browser tabs |
| `bridge.js` | Host bridge (`window.webkit.messageHandlers.hb`, `window.__hbSetBoardState / __hbSetPresets / __hbSetCatalog / __hbTelemetry / __hbFileLoaded / __hbAssetResult`) plus the standalone test engine |
| `pedal-render.js` | Stompbox and amp-head face builder (SVG knobs with tick marks, faders, jewel LEDs, footswitches, gate LEDs, tape reels, rotor, photocell lamp, interval display, NAM screen, EP bat toggle, Dimension mode buttons, granular LED matrix, 8-bit step pixels, drive LED bar, pictogram knob labels); `HB.syncPedalExtras` keeps the animated parts in step with the knobs |
| `app.js` | Board state, pointer drag-and-drop (FLIP animation), SVG patch cables, Vault, Mod-Shop, Preset Browser (with User presets, board JSON export/import and the deck finish switch), pickup selector, A/B compare, tuner pop-up, knob value pill, rail, meters |
| `tools/check_ui_viewports.mjs` | UI's own four-size check (960×380, 1240×460, 1440×520, 1600×540): rail fit, clipped text, overlaps, all 60 blocks, Iteration 4, 5 and 6 face controls, cable styles, Vault search, activity glow, Favorites, Inspire Me, keyboard shortcuts, deck finishes, User presets + JSON, asset bridge, NAM Mod-Shop, tuner, A/B, knob gestures. `--shots <dir>` saves screenshots; `HB_VP=1240x460` checks one size |

## Keep the UI in sync with the DSP

```sh
node native/hypnoboard/ui/tools/gen_dsp_catalog.mjs          # regenerate after editing src/hb_pedals.h or src/hb_presets.h
node native/hypnoboard/ui/tools/gen_dsp_catalog.mjs --check  # exits 1 if dsp-catalog.js is stale
```

The generator reads 50 blocks (38 stompboxes, 12 amp heads with `category "amp"`), each board preset's
category and pickup (`{"name", "category", flow, pickup, {slots}}`, pickup optional for older tables),
amp slots written as `PA(MODEL, engine, k0..k4, cab)` (cab = Speaker Cabinet 0..6, -1 = the amp's own),
leveled slots `PT(..., trim)` / `PAT(..., cab, trim)` (Mod-Shop Output Trim in dB → slot `deep.trim`), `\u` escapes in names,
and the optional `hb_pickup_names[]`.

Blocks 51..60 (Iteration 6) are not in `src/hb_pedals.h` yet. Until they are, `catalog.js` uses their `fallback`
knobs, engines and presets (`fromDsp: false`), and Inspire Me only picks blocks the plug-in has (`fromDsp`) when a
host is attached. Run the generator again when the DSP lands; the fallbacks stay as a backup.

## Amps, pickup and presets

- **Amp heads** (`dream_65`, `ruby_63`, `lion_68`, `recto_dual`, `svt_bass`, `jazz_120`) are two units wide. Their Mod-Shop
  shows Amp Circuit / Voice (engines), Speaker Cabinet (7 cabs → slot key `subdiv`), Mic Blend ribbon↔dynamic (`tone_trim`),
  Room Ambience (`width`), Power-Amp Tube Sag (`voltage`) and the amp's presets.
- **Pickup selector** `#hbPickupSelect` (0 Direct … 10 J-Bass) sends `setGlobal {key:'pickup', value}` and follows
  `__hbSetBoardState({pickup})`. Loading a board preset applies its pickup.
- **Preset Browser** `#hbPresetBrowser` (replaces the old `#hbPresetMenu`) opens from the preset name: search box
  `#hbPresetSearch`, category tabs `#hbPbTabs`, list `#hbPbList`. Each entry shows its pickup and amp/pedal counts.
  Enter loads the first match; Escape or a click outside closes it. The `<` / `>` buttons still step through presets.

At runtime the plugin also pushes `__hbSetCatalog(...)`. That catalog takes priority over the generated
file, so a newer plugin build still labels its knobs correctly.

## Iteration 4: boutique blocks, deck finishes, User presets

- **New blocks (35..42):** Steel String ODS, Tangerine Terror 100 (pictogram knob labels), SansBass DI (drive LED bar
  follows Drive) — all three are two-unit amp heads; EP Tape Preamp (chrome bat toggle flips the first two voicings),
  Chainsaw HM-20 (treadle), Microcosm (granular LED matrix shows the engine; ON / HOLD), Arcade Crush (8-bit step
  pixels follow Sample), Dimension Rack (1.5 units; buttons 1–4 pick the engine, `engine_set`).
- **Deck finish:** swatches `.hb-deckbtn[data-deck]` in the Preset Browser footer set `#hbApp[data-deck]` to
  `pedaltrain` (Dark Pedaltrain, default), `tweed` (Vintage Tweed), `walnut` (Walnut Boutique) or `carbon` (Stage Carbon).
  Saved in `localStorage['hypnoboard.deck']`. UI only: nothing goes to the host.
- **User presets:** type a name in `#hbUserName` and press **Save** (or Enter). The board, pickup and every slot's knobs,
  engine, bypass and Mod-Shop settings (amp cab / mic / room / sag included) go to `localStorage['hypnoboard.userPresets.v1']`
  and show under the **User** tab; saving the same name replaces it. The trash button deletes after a second click.
- **Board JSON:** **Export** copies `{format:'hypnoboard.board', version:1, name, flow, pickup, mix, levelDb, slots[12]}`
  and opens the JSON drawer `#hbPbJson`; **Import** opens the drawer to paste (or **Open File** in a browser — the
  plugin window has no file picker there). **Load** accepts our format, a list of boards, `{presets:[…]}`, a factory
  preset or a host `{rows, slots}` state, adds them to User and loads the first.
- **Asset bridge:** the host can answer `pickFile` with `__hbAssetResult({slot, kind, ok, name|path, error, cancelled})`
  or `__hbFileLoaded(...)`; both work and a duplicate within 400 ms is ignored. `__hbSetBoardState` may carry the
  loaded files as `slots[id].files` or as a top-level `assets: {slotId: {nam, ir}}`.

## Knobs, A/B and tuner

- **Knobs:** drag up/down; hold **Shift** for 4× finer control. A value pill shows the knob name and value while you
  drag (FINE when Shift is held) and hides when you let go. **Double-click** glides the knob back to its default.
  This works on pedal knobs, Mod-Shop trims and the rail Mix/Level knobs.
- **A/B compare** `#hbAB`: click A or B to switch rigs (an empty side starts as a copy of the current rig);
  Shift-click stores the current rig in that side. Each switch sends `setBoardState {state}` (same shape as `__hbSetBoardState`).
- **Tuner:** click the rail tuner `#hbTuner` to open `#hbTunerPop` (note, cents needle, Hz). Its Mute button
  `#hbTpMute` sends `setGlobal {key:'tunerMute', value}`.

## NAM Neural Rig files

The Mod-Shop of a block with `files` (the NAM Neural Rig) shows **Load .nam Model** and **Load .wav Cab IR**.
Each sends `pickFile {slot, kind:'nam'|'ir'}`; the host opens its file picker and answers with
`__hbFileLoaded({slot, kind, name, ok})` (`ok:false` shows an error). The × button sends `clearFile {slot, kind}`.
The loaded names also arrive in `__hbSetBoardState` as `slots[id].files = {nam, ir}` and show on the amp's screen.

## Iteration 5: boutique blocks, Favorites, Inspire Me, shortcuts

- **New blocks (43..50):** SLO-100 Hot-Rod and Hi-Wattage DR103 (two-unit amp heads); Butler Tube Drive (the 12AX7
  window glows brighter as Drive goes up); Octavia '67; Synth-9 (the four waveform buttons pick the voice directly,
  `engine_set`; the icon follows the voice's name); Ring Thing (the amber LED blinks at the Rate knob's speed);
  Space Echo (click the head dial for the next mode, `engine_next`; ON / TAP); Bus Glue 4000 (the meter swings as
  Threshold goes down; it shows the setting, not a measurement). Look fields: `glow`, `pulse:{ki,slow,fast}`, `vuInvert`,
  `deco: 'tube'|'waves'|'dial'|'vu'`.
- **Favorites:** the star on each preset row (`.hb-pb-star[data-fav]`, `f:<name>` for factory, `u:<name>` for User)
  saves to `localStorage['hypnoboard.favorites.v1']`. **Favorites** (`#hbPbFav`, count in `#hbPbFavN`) shows only starred
  presets, together with the tab and search.
- **Inspire Me** (`#hbInspire`, Preset Browser footer) builds a 4–6 block rig in one style (Classic Rock, Boutique
  Clean, Ambient Wash, Modern Metal, Psych Fuzz, Synth Lab, Bass Rig): pickup, optional compressor, drive, one amp,
  modulation, then delay/reverb. Settings stay within safe ranges. It loads the rig and fills in the name; press **Save** to keep it.
- **Shortcuts:** Cmd/Ctrl+K or `/` opens the Preset Browser search; `[` / `]` step to the previous / next preset
  (not while typing); Escape closes the Mod-Shop, tuner, Preset Browser or Pedal Vault.

## Iteration 6: ten more blocks, cable styles, Vault search, live glow

- **New blocks (51..60):** Block Letter 5150, Tweed Champ '57 and Brown Eye 100 (two-unit amp heads); King of Tone
  (two stomps: OD turns the pedal on, BOOST flips to the boost side, `engine_next`, and lights its own LED); Harmonic
  Percolator (VINT / HOT toggle); Slow Gear and VB-20 (BOSS-style boxes with a treadle; the VB-20 LED blinks at the Rate);
  Seek-Wah (eight red step LEDs run at the Speed knob); SuperEgo (the FREEZE stomp holds the sound,
  `infinite`, and the window glows ice-blue while it holds); Cab Studio (Utility, built like an amp: two speakers and a
  `.WAV` badge that shows the loaded impulse response; right-click → Mod-Shop → **Load .wav Cab IR** sends
  `pickFile {slot, kind:'ir'}`). New look fields: `deco: 'duoled'|'steps'|'frost'|'cabs'`, knob styles `bakelite`, `whiteptr`.
- **Patch cable styles:** next to the deck swatches in the Preset Browser's **Looks** row (`#hbCableSw`, `HB.CABLES`):
  Tweed Braided, Stage Black, Neon Synth, Boutique Coiled. Saved in `localStorage['hypnoboard.cable']`; `#hbApp[data-cable]`.
- **Vault search** (`#hbVaultSearch`): opening the Vault puts the cursor in the box. Every typed word must match the
  name, subtitle, category or a mode; Enter adds the first match. Closing the Vault clears it.
- **Live glow:** when the host's telemetry peak goes above 0.02 (off again below 0.012), the IN / OUT jacks and each
  engaged pedal glow softly (`.is-live`). Per-pedal levels come from `telemetry.slots[i].level`; without them the input
  level is used. Only classes change, so the glow costs no layout work.

## Stable test hooks (for `tests/test_hb_ui_geometry.mjs`)

- Pedals: `.hb-pedal[data-slot][data-pedal][data-row][data-index]`
- Cables: `svg.hb-cables path.hb-cable[data-from][data-to]` (one path per connection; jacks are `in`, `in_b`, `out_a`, `out`)
- Mod-Shop card: `#hbModShop` (opens on right-click or on the wrench button `.hb-wrench`; closes on Escape or a click outside)
- Pedal Vault: `#hbVault`, toggled by `#hbVaultBtn` (its "Amps & Cabs" tab lists the six heads)
- Preset Browser: `#hbPresetBrowser`, opened from `#hbPresetBtn`; pickup: `#hbPickupSelect`
- Reordering uses **pointer events** (a drag starts after the pointer moves more than 4 px), not HTML5 drag-and-drop
- `window.HypnoBoard.{getState, move, add, remove, duplicate, openModShop, closeModShop, openVault, closeVault, loadPreset, openPresetBrowser, closePresetBrowser, setPickup, setFlow, cables, bridgeLog, setKnob, setSlotFile, ab, abStore, abState, openTuner, closeTuner, setTunerMute, setEngine, setDeck, deck, saveUserPreset, userPresets, loadUserPreset, exportBoard, importBoard, favorites, toggleFavorite, setFavoritesOnly, inspire, inspireRig, stepPreset, setCable, cable, setVaultQuery, activity}`

When no plugin is attached (standalone mode), `bridge.js` produces sample telemetry so the meters and
tuner have something to show. The latency pill tooltip says "standalone preview — no DSP attached".
These meter and tuner readings are not measurements.
