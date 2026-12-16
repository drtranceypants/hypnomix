# HypnoHarmony — Live Vocal Harmonizer, Sidechain Chord Follower & MIDI Vocoder

Native **CLAP**, **VST3**, and **AUv2** (`aumf/HxHm`) real-time vocal harmonizer and studio vocal FX plugin by **HypnoMix**.

> **MIDI and Audio Units:** the Audio Unit is a MIDI-controlled effect (`aumf`), so Audio Unit hosts can send it MIDI: **MIDI Chord Follow** and **Vocoder MIDI Mode** work there as well as in CLAP and VST3 hosts (REAPER, Ableton Live and others). In an Audio Unit host, insert it as an Audio FX on the vocal track and choose its MIDI source from the MIDI menu at the top of the plug-in window. The Auto Chord (sidechain) and Scale modes work in every format. Saved sessions use a versioned state format, so settings load correctly after future updates add new controls.

## Core Features

1. **4 Intelligent Harmony Modes**
   - **Auto Sidechain:** Listens to an audio sidechain bus (guitar, bass, keys, or full band mix) via a 4x/8x dynamic-decimated 2048-pt FFT chromagram with bass-root weighting, 48 chord templates, and syllable-locked HMM hysteresis. Key-aware chord reading: chords with no clear 3rd (power chords, sus2 pads) and loud bass notes take the 3rd that fits the song's key, while a real major V in a minor key stays major. Key detection starts from your Key/Scale setting and follows the music after about 12 seconds.
   - **Scale Smart:** Key + 8 scales (Major, Natural Minor, Harmonic Minor, Dorian, Mixolydian, Pentatonic Maj/Min, Blues) with smooth portamento interval gliding.
   - **MIDI Chord Follow:** Instant zero-lag chord detection from a live MIDI keyboard or pre-recorded MIDI track.
   - **Vocoder MIDI Mode:** Your dry lead vocal passes through cleanly while up to 4 polyphonic harmony voices play **only the exact MIDI notes you hold** on your keyboard or MIDI track — with non-Auto-Tune human expression tracking, staggered human chord-onset scatter, and an optional warm formant-carrier synth blend.

2. **Arranger: Voice Leading & Harmony Hold**
   - **Voice Leading** (Auto Sidechain and MIDI Chord): backing voices keep a shared chord note when the chord still has it and otherwise move by the smallest step, stay at least a minor 3rd from the lead on their own side, and never land on the same note as another voice. On an I–vi–IV–V test the voices move 30% less, with no collisions.
   - **Harmony Hold** (button or the H key): freezes the notes the harmonies are singing, like a pad, while you keep singing the melody. In Vocoder MIDI it latches the keys like a sustain pedal. A song saved with Hold on reopens holding the first notes you sing, and when you let go of Hold the harmonies move straight to their new notes. Changing Key or Scale while you hold a note re-picks the harmony right away.
   - Songs saved before Voice Leading existed open with Voice Leading at 0%, so they keep their original sound; new instances and presets start at 60%.
   - **Clean note changes**: the harmony waits until the singer has actually landed on a new note (about 25 ms within 15 cents) before choosing its next note, and holds its current note while the singer slides between notes, so slides and scoops don't drag it through wrong notes. On a real song this cut out-of-key harmony time from 5.9% to 4.7%. Wide vibrato (up to about ±0.85 semitone) can't trick it either: if a note is first heard at the bottom or top of the vibrato, the harmony moves to the right note within about 120 ms instead of staying a semitone off for the whole note. At the start of a phrase the harmony waits (at most 150 ms) until you land on your note and then comes in on the right harmony note, so a scoop into the first note never makes the harmony blip on your own note first. It comes in right on pitch, not sliding in from the last phrase's interval.
   - **Own vibrato per voice**: each harmony keeps only part of the lead's vibrato (a different share per voice) and adds its own, so the stack doesn't wobble in lockstep. Each new phrase, every voice also picks its own entry timing and glide speed, changed only in the silence between phrases.

3. **Ultra-Human, Zero-Autotune Pitch & Formant Engine**
   - Sub-sample YIN pitch tracker (`< 0.1 cent` accuracy across 44.1 / 48 / 96 kHz).
   - Phase-coherent WSOLA-guided TD-PSOLA with **Linear-COLA normalization** (zero sustain flutter, 5.3 ms latency).
   - True formant preservation + per-voice **Gender / Throat** control.
   - **Consonant, Sibilant & Plosive Guard** keeps `/s/`, `/sh/`, `/t/`, `/p/`, `/k/` crisp and anchored on the dry center lead vocal.
   - Deep **Per-Voice Humanization**: uncorrelated multi-sine pitch drift, breath swell, micro-timing wander, and delayed-onset vibrato bloom.
  - **Vocal-body silk**: a gentle 5.8 kHz roll-off on each harmony voice, blended in with the size of the pitch shift, takes the metallic buzz off upward shifts and big Vocoder MIDI jumps. Factory Auto, Vocoder and Natural presets use lighter drift (about 5-7 cents), vibrato (about 6-9 cents) and Choir Doubler (0.10-0.18) so long notes stay smooth.

4. **Studio Vocal FX & Mix Pocket**
   - Lead optical compressor + 75 Hz HPF + silky Air shelf.
   - Harmony bus 85 Hz HPF (per-voice 75 Hz, so -Oct and low harmonies keep their fundamental), 310 Hz mud scoop, 560 Hz boxiness carve, 2.8 kHz Lead Pocket ducking, 175 Hz M/S Side HPF, 2x Choir Doubler, low-feedback 4-stage Schroeder Allpass Diffuser, Ping-Pong Ducking Delay, and 8-line Modulated FDN Vocal Hall Reverb.

5. **58 Curated Factory Presets** across 6 categories (`Auto Chord Follow`, `Vocoder & Live MIDI`, `Natural & Acoustic`, `Modern Pop & R&B`, `Cinematic & Ambient`, `Live Stage`), plus your own.

6. **Interface**
   - Preset browser with search, category filters, favorites, previous/next, and user presets (save, overwrite, rename, delete) stored in `~/Library/Application Support/HypnoHarmony/Presets/`.
   - Each voice card shows what that voice is singing right now in standard terms (for example "minor 3rd · above you · C4"), so you can see the harmony while you sing.
   - **MIDI Program Change** (CLAP hosts): Program Change N loads factory preset N, shown as "PC N" in the preset browser, so a foot controller or a MIDI clip can switch harmony setups between songs during a show. Harmony Hold stays as it is. The new preset's name is saved with the song even if the plug-in window was closed.
   - The preset name is saved with your song: reopening the session shows the same preset name, with the edited dot if you changed any settings. Songs saved by older versions open normally and show the matching preset, if any.
   - Controls that don't apply to the current mode are dimmed (never hidden) with the reason on hover; hints appear when the sidechain is silent or no MIDI has arrived.
   - Input and output meters, a one-line tooltip on every control, a "?" quick start for each mode, and undo/redo (Cmd+Z / Shift+Cmd+Z, or the header buttons).

## Build & Verification

```bash
# Unit, block-invariance & multi-SR quality tests
cc -O3 -Wall -Wextra -Werror -I native/hypnoharmony/src native/hypnoharmony/tests/test_hh_dsp.c -o /tmp/hh_dsp -lm && /tmp/hh_dsp
cc -O3 -Wall -Wextra -Werror -I native/hypnoharmony/src native/hypnoharmony/tests/test_hh_blocks.c -o /tmp/hh_blocks -lm && /tmp/hh_blocks
cc -O3 -Wall -Wextra -Werror -I native/hypnoharmony/src native/hypnoharmony/tests/test_hh_quality.c -o /tmp/hh_qual -lm && /tmp/hh_qual
cc -O3 -Wall -Wextra -Werror -I native/hypnoharmony/src native/hypnoharmony/tests/test_hh_arranger.c -o /tmp/hh_arr -lm && /tmp/hh_arr
python3 native/hypnoharmony/tests/test_ui_geometry.py   # UI layout + behavior (Playwright, Chrome)
# Editor inside a real host: loads the built CLAP, opens the editor, clicks Next Preset / HOLD / Undo / Save,
# checks the values and begin/end gestures the host receives, sings a test tone through it, and reopens a saved song
clang++ -std=c++17 -fobjc-arc -I native/the-hypnotizer-daw/build/_deps/clap-src/include -I native/hypnoharmony/src \
  native/hypnoharmony/tests/test_gui_host.mm -framework Cocoa -framework WebKit -o /tmp/hh_gui_host && \
  /tmp/hh_gui_host native/hypnoharmony/build/HypnoHarmony_artefacts/HypnoHarmony.clap

# Stem renders (A/B overrides: HH_SET="60=0.0"; clash meter: HH_KEYMASK=<hex in-key pitch classes>,
# e.g. 0x56b for Bb minor; it reports chosen notes, sounding notes and the singer; HH_CLASHLOG=1 lists each clash)
cc -O3 -I native/hypnoharmony/src native/hypnoharmony/tests/render_stems.c -o /tmp/hh_render -lm

# Native CLAP / VST3 / AUv2 build
cmake -S native/hypnoharmony -B native/hypnoharmony/build -DCMAKE_BUILD_TYPE=Release
cmake --build native/hypnoharmony/build --target HypnoHarmony_all -j8
```
