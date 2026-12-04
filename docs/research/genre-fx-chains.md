# Genre Modes: FX Chains and Automation Programs (Effects-Only, Full-Mix / Bus)

Scope: effects on a finished stereo mix or a stem bus (Bass / Drums / Music / Master). No synths, no note or chord changes, no pitch shifting, no AI generation. Every effect below is plain real-time DSP.

Method note: values are consolidated from standard producer, mixing and DJ practice as taught in mainstream mixing magazines, DJ-technique sites, DJ-hardware FX guides and plug-in makers' learning pages. No source was re-checked in this pass, and the agent that wrote it did not run web searches. Numeric starting points are tuned defaults, not citations. Treat them as preset seeds to be A/B tested by ear.

Conventions: "bar" means 4/4 bars. Delay times use note values (1/4, 1/8D = dotted eighth, 1/16T = sixteenth triplet). "Dry-through" means the band is untouched. "wet" means the effect return level as a percentage of the mix. Curves: "exp" means exponential, "S" means smoothstep. All wet/dry is in parallel unless noted.

---

## 1. General principles for FX on a full mix

1. **Gain staging.** Run every insert at unity in to unity out. Match perceived loudness (use an LUFS-short-term readout, +/- 0.5 dB) when the effect is engaged, otherwise the louder state always sounds "better" and the performance feels like level jumps. Leave 3 to 6 dB of headroom before the final limiter, because resonant filters, saturation and delay feedback add peaks. Put a soft clipper or true-peak limiter at the very end of the rack, not between stages.
2. **Wet versus dry.** On a full mix, use sends and parallel mixing rather than 100% wet inserts. Typical wet levels are 10 to 25% for reverb and 15 to 35% for delay. Anything above 50% only works as a short transition. Ducking the wet return from the dry signal (compressor on the return keyed from the dry mix, or an envelope follower) keeps the wet from smearing transients. Attack Magazine and Sound On Sound both stress that clarity comes from ducked and filtered returns.
3. **Protect the low end.** Split at about 100 to 120 Hz (Linkwitz-Riley 24 dB/oct to stay phase-coherent). Keep the band below it dry and mono. Run time-based effects (reverb, delay, chorus, width) only on the band above. Never reverb or delay the sub. Saturation on the low band is allowed but must be gentle and should stay mono.
4. **Avoid comb filtering.** Short delays under about 20 ms mixed in parallel at high level create comb filtering. Flanger, chorus and phaser on a full mix must be mixed at 20 to 40% wet at most. Do not sum a delayed copy of the full mix with the original at less than 30 ms except as a deliberate flange. Check mono compatibility: width effects must pass a mono sum with no more than 3 dB level drop in the 200 Hz to 5 kHz band. Haas-style widening is prone to this; prefer mid/side EQ and decorrelated chorus.
5. **Smooth every parameter.** Zipper noise is the main thing that makes a software rack sound cheap. Ramp all automation with 10 to 30 ms minimum, and use 1 to 4 bars for any musical "move". Filter cutoff should be smoothed in log-frequency space, not linear Hz. Crossfade wet/dry with equal-power curves. Delay-time changes should either be crossfaded between two delay lines or deliberately pitched (tape-style) and never clicked.
6. **Musical timing.** Change states on phrase boundaries (bar 1 of a 4, 8, 16 or 32 bar block), and let builds run to the boundary exactly. Use tempo-synced LFOs with phase reset on the downbeat. For slow drift, use free-running LFOs over 16 to 64 bars so they never feel like a loop. Latch "throws" to the grid (start on the beat, release on a beat or bar line).
7. **Contrast.** Effects work through contrast. A filter sweep needs a quiet or narrow section to open from. Keep a "home" state (the clean mix) and spend only 20 to 40% of the time away from it.
8. **Protect the vocal and kick.** If a vocal is present in the mix, keep it largely dry: avoid heavy filtering above the vocal's 300 Hz to 3 kHz zone, and use high-pass filter sweeps (which preserve the vocal until the very end) rather than low-pass sweeps for builds. On a full mix, kick transient protection means placing time effects only after a transient-passing sidechain (duck wet by 6 to 12 dB for 80 to 150 ms on each kick).
9. **Feedback safety.** Cap delay feedback at 85%, with a high-pass at about 150 Hz and low-pass at 4 to 8 kHz in the loop, and an anti-runaway limiter. For "freeze" and "throw" states, limit duration (1 to 2 bars) and fade the wet out with a 1 to 2 bar tail.
10. **Resonance.** Filter resonance above about Q 2 (about 6 dB boost) on a full mix gets harsh and level-unstable. Use 0.7 to 1.5 for sweeps, up to 3 for short peak moments, and compensate gain.
11. **Reset behaviour.** Every program needs a "snap home" on the drop (all wet and cutoff values back to dry in under 10 ms while leaving reverb/delay tails ringing for one or two beats). A tail kill is optional.
12. **Genres are constraints, not decorations.** Each genre below defines what to protect, what to avoid and how long it takes to move. Overusing the same few effects (filter plus reverb) across genres is what makes automated DJ tools sound generic. The per-genre chains differ most in: delay type, reverb size, saturation flavour, and sidechain shape.

---

## 2. House (deep house / tech house / classic)

1. **Character.** Groove-first four-on-the-floor with swing, warm low mids, rhythmic pumping and filtered disco-style movement.
2. **Chain** (full mix or music bus):
   1. Low split at 110 Hz (sub dry mono).
   2. Resonant DJ filter (12 dB/oct state-variable). HPF 20 Hz to 400 Hz range, LPF 20 kHz down to 800 Hz, resonance Q 0.9 to 1.6.
   3. Sidechain pump (ducker keyed from a 4-on-the-floor clock, not the audio): depth 2 to 4 dB on full mix, 6 to 10 dB on music bus; attack 1 ms, release 150 to 220 ms (at 124 BPM, about 1/8 note), curve convex.
   4. Tape-style saturation, drive 10 to 25%, warm (low-mid emphasis), parallel 30%.
   5. Phaser (4 or 6 stage), rate 1/2 bar to 4 bars, depth 30%, feedback 25%, wet 20 to 30% (music bus only).
   6. Ping-pong delay 1/8D (or 1/8 for deep house), feedback 35%, LPF 3.5 kHz, HPF 200 Hz, wet 12 to 25%, ducked by 6 dB on kicks.
   7. Plate reverb, size medium, decay 1.4 to 2.0 s, pre-delay 20 to 40 ms, HPF 300 Hz, LPF 6 kHz, wet 8 to 15%, ducked on kicks.
   8. Stereo width above 250 Hz: 110 to 130%, below 120 Hz forced mono.
   9. Bus glue compressor: ratio 2:1, 1 to 2 dB gain reduction, attack 30 ms, auto release.
3. **Bus and protection.** Full mix or music (no vocals) bus. Protect sub mono below 110 Hz, kick transient, and the off-beat hi-hat clarity (nothing high-passed above 8 kHz).
4. **Automation programs.**
   - *Filter Tease (16 bars):* bars 1 to 12 clean. Bars 13 to 16: HPF 20 to 350 Hz exp curve (over 4 bars), Q 1.2, reverb 8 to 25%. Bar 17: snap HPF back to 20 Hz on the downbeat, wet 8%.
   - *Disco Sweep (8 bars):* LPF opens 600 Hz to 20 kHz across 8 bars with S curve, resonance 1.3, saturation 15 to 25% following the open. Use after a breakdown.
   - *Pump Ride (32 bars):* sidechain depth drifts 2 dB to 8 dB to 2 dB on a triangle LFO over 32 bars. On the peak (bar 16), add a second pump at 1/8 offbeat for 2 bars.
   - *Phaser Wash (16 bars):* phaser rate eases 1 bar to 1/2 bar to 1 bar, wet 0 to 30 to 0 on a sine; peak coincident with the breakdown mid-point.
   - *Call and Response (alternating 1 bar):* odd bars delay wet 22% with 1/8D, even bars reverb wet 18%, never both. Crossfade 20 ms.
   - *Throw (bar 8 of each 8):* send last beat to delay at 70% feedback 1/4 for 1 bar, tail drops to 20% over 2 bars.
5. **Tempo.** 118 to 128 BPM (deep 118 to 122, tech 124 to 128). Swing 52 to 58% on 16ths for delay and gate patterns; delays 1/8D and 1/4.
6. **Pitfalls.** Over-resonant filter sweeps that spike the vocal; sidechain depth over 10 dB on the full mix that makes the track breathe like a compressor bug; reverb on kicks (muddy); phaser on bass (hollow).

---

## 3. Techno

1. **Character.** Hypnotic, dark, industrial; long-form evolution, hard metallic filtering, dub-style delay textures and tight low end.
2. **Chain:**
   1. Low split at 100 Hz (kick and sub dry).
   2. Band-pass or resonant LPF (24 dB/oct ladder style), cutoff 150 Hz to 12 kHz, Q 1.2 to 2.5, with slow LFO modulating the cutoff by +/- 1 octave.
   3. Distortion: soft clip or tube saturation, drive 20 to 40%, followed by a tone control (low-pass 8 kHz).
   4. Dub-style delay 1/4D or 1/8D, feedback 45 to 60%, HPF 300 Hz and LPF 2.5 kHz in the loop, wet 15 to 30% (on hats/percussive content).
   5. Large dark room or hall reverb: decay 3 to 6 s, pre-delay 30 to 60 ms, LPF 3 kHz, HPF 250 Hz, wet 10 to 20%, ducked 8 dB by kick (1/4 pulse).
   6. Flanger (through-zero style), rate 0.05 to 0.2 Hz, depth 40%, feedback 40%, wet 15 to 25% on high band only.
   7. Rhythmic gate (trance gate): pattern 16 steps with 70% gate depth, mostly used as a short-lived modifier.
   8. Compressor (peak 2:1) plus brickwall limiter.
3. **Bus.** Music (no kick) and full mix. Protect kick (never filter the kick band), keep sub mono.
4. **Programs.**
   - *Long Filter Drift (64 bars):* cutoff follows a slow random walk (slew 8 bars) between 600 Hz and 8 kHz, Q 1.5.
   - *Build (16 bars):* HPF 20 to 500 Hz exp, reverb 10 to 40%, delay feedback 40 to 65%, gate 1/8 to 1/16 at bar 13, noisy saturation 20 to 50%. On the drop: all back to dry in under 10 ms, and a 1/4 delay throw tail rings through bar 1.
   - *Breakdown Darken (16 bars):* LPF closes 12 kHz to 800 Hz across 4 bars, reverb 15 to 45%, kick band untouched; on bar 13, LPF reopens 800 Hz to 12 kHz over 4 bars.
   - *Dub Echo Throw (every 8 bars):* last beat of bar 8 sent to delay at 1/4D, feedback 70%, wet 60%, lasting 2 bars, with HPF in loop rising 300 to 900 Hz.
   - *Call/Response A/B (2-bar alternation):* A = dry with saturation 20%, B = band-pass at 1.2 kHz and delay 1/8D wet 30%.
5. **Tempo.** 125 to 140 BPM (hard techno 140 to 160). Use straight timing (swing under 52%); 1/16 and 1/8D pulses; long evolutions of 32 and 64 bars.
6. **Pitfalls.** Reverb that drowns the groove; too much distortion on the full mix, which kills dynamics; moves every 4 bars (feels hurried; techno wants slow change); adding wide stereo to the kick.

---

## 4. Trance

1. **Character.** Euphoric, wide, with long builds, trance-gate pulses and drops.
2. **Chain:**
   1. Low split at 120 Hz.
   2. Gate (trance gate), 16-step pattern, depth 60 to 90%, attack 1 ms, release 60 to 120 ms, on music bus.
   3. High-pass sweep (12 dB/oct), 20 Hz to 800 Hz for builds.
   4. Sidechain pump: depth 6 to 10 dB, release 1/8 note, on music bus.
   5. Ping-pong delay 1/8D, feedback 40%, LPF 6 kHz, wet 15 to 30%.
   6. Large hall (or bright plate): decay 3.5 to 6 s, pre-delay 20 to 40 ms, HPF 400 Hz, wet 15 to 35%, shimmer-style modulation on high band, ducked on kicks.
   7. Chorus (stereo, 3 voices), depth 25%, wet 20% on music bus.
   8. Width above 400 Hz: 130 to 150%.
   9. Soft clipper plus limiter.
3. **Bus.** Music bus, full mix. Protect sub mono and lead vocal when present.
4. **Programs.**
   - *Classic Build (32 bars):* bars 1 to 16 = HPF 20 to 250 Hz S, reverb 10 to 25%. Bars 17 to 28 = HPF 250 to 800 Hz exp, gate 1/8 at bar 17, 1/16 at bar 25, delay feedback 30 to 55%, wet reverb to 45%. Bars 29 to 32 = gate 1/32 stutter and HPF to 1.2 kHz. Bar 33 downbeat: all reset.
   - *Gate Pulse (8 bars):* gate depth 0 to 85% over 8 bars, pattern 1/16, with an offset shift of one step each 2 bars.
   - *Breakdown Float (16 to 32 bars):* LPF at 2.5 kHz, reverb 40 to 55% with decay 6 s, width 150%; pump off; last 4 bars HPF rises and gate returns.
   - *Rolling Pump (16 bars):* sidechain depth 5 to 10 dB on triangle LFO, release shortens 1/4 to 1/8 across the phrase.
   - *Call/Response (1 bar):* odd bars: delay wet 28% / even bars: reverb wet 28%.
   - *Impact Tail (end of build):* reverb throw with 2 bar decay on the downbeat.
5. **Tempo.** 130 to 142 BPM; straight 16ths, 1/8D delays; phrases in 8, 16, 32 bars; breakdowns of 16 to 32 bars.
6. **Pitfalls.** Gate depth at 100% (sounds like a bug); reverb wet over 40% outside breakdowns; filter resonance spikes that clip the limiter; builds longer than the track context.

---

## 5. Drum and Bass

1. **Character.** Fast, high-energy, with tight breakbeats, deep rolling sub and cutting filtered movement.
2. **Chain:**
   1. Low split at 90 Hz (sub dry mono); optional second split at 250 Hz for the bass body.
   2. Resonant filter (HPF and LPF) with envelope following the beat; cutoff 200 Hz to 14 kHz.
   3. Transient shaper on drums bus: attack +2 to +4 dB, sustain -2 dB.
   4. Parallel distortion or bitcrusher (bit depth 10 to 12, sample rate downsampling 24 to 32 kHz equivalent), wet 10 to 20%.
   5. Dotted delay 1/8D at 174 BPM (about 258 ms), feedback 30 to 45%, HPF 400 Hz, LPF 4 kHz, wet 10 to 20%.
   6. Short plate or room reverb: decay 0.8 to 1.4 s, pre-delay 10 to 20 ms, HPF 400 Hz, wet 8 to 15%.
   7. Multiband compressor: lows 2:1 slow, highs fast.
   8. Limiter.
3. **Bus.** Drums, Music and full mix; keep Bass bus mostly clean (mono sub, no reverb/delay below 150 Hz). Protect snare crack, sub.
4. **Programs.**
   - *Roll Out (16 bars):* HPF 20 to 400 Hz, delay 1/8D feedback 25 to 55%, reverb 8 to 30%, bitcrush 0 to 25% in the last 4 bars.
   - *Half-Time Switch (bars 9 to 16):* low-pass the music bus to 4 kHz and add 1/4D delay wet 25%, pump slowed to 1/4 note.
   - *Snare Echo (every 4 bars):* delay throw on the snare beat only: 1/8D feedback 55%, wet 40%, 1 bar.
   - *Filter Chop (8 bars):* LPF cutoff modulated by 1/8 square LFO between 3 kHz and 10 kHz, depth growing from 0 to 100% across 8 bars.
   - *Call/Response (1 bar):* A = bitcrush on, B = reverb plate on. Alternating.
   - *Rewind (end of build):* tape-stop style slowdown on the last 1/2 beat (see tape-stop module), then drop.
5. **Tempo.** 168 to 178 BPM; 2-step feel with 1/16 ghost notes; delays 1/8D, 1/4T; phrases 16 and 32 bars.
6. **Pitfalls.** Reverb or delay on bass bus; heavy pump (DnB already has dynamic motion); long reverb tails that blur the breaks; filtering the snare out of the mix at drops.

---

## 6. Dubstep (brief, exists)

1. **Character.** Half-time weight, heavy sub, wobble and call-and-response FX.
2. **Chain:** low split 100 Hz mono; LFO band-pass or LPF wobble (tempo-synced 1/8 or 1/4T, depth 40 to 80%, Q 1.5 to 2.5) on the mid band only; bitcrusher/distortion 15 to 35% on the mid band; reverb plate 1.2 s, 10%; 1/4D delay throw; stutter 1/16.
3. **Bus.** Music bus or Bass-mid band; keep sub below 100 Hz dry.
4. **Programs.** *Wobble Build (8 bars)* LFO rate 1/4 to 1/16 over 8 bars and LPF 800 to 5 kHz; *Call/Response* A = wobble 1/8 / B = clean for alternating 1 bar; *Drop Silence* 1 beat full mute and 1/4 reverb throw before the drop; *Half-time Ghost* delay 1/4 only on the snare beat.
5. **Tempo.** 138 to 150 BPM felt in half-time; triplet LFO rates.
6. **Pitfalls.** Wobble over the sub; endless wobble without contrast; reverb wash over drops.

---

## 7. Trap

1. **Character.** Booming 808-style low end, rolling triplet hats, dark space and stutter fills.
2. **Chain:**
   1. Low split at 100 Hz (808 dry mono).
   2. Resonant LPF dark mode, cutoff 3 to 12 kHz, Q 0.8 to 1.2.
   3. Saturation: tube/tape, drive 15 to 30% on music; low-band soft clip 2 to 4 dB only on bass bus.
   4. Ping-pong delay 1/8T (or 1/4T) feedback 30 to 40%, LPF 3 kHz, wet 10 to 20% on vocal/music bus.
   5. Dark plate or hall: decay 2.5 to 4 s, pre-delay 40 to 80 ms, LPF 4 kHz, HPF 300 Hz, wet 12 to 20%, ducked.
   6. Stutter/beat-repeat: slices 1/16 and 1/32, probability based, 1 beat long.
   7. Bitcrusher (12 bit, light), wet 10%.
   8. Compressor and limiter.
3. **Bus.** Music and full mix; Bass bus only gets saturation and mono keep. Protect the 808 sub and vocal.
4. **Programs.**
   - *Hat Roll Drive (4 bars):* gate or stutter on hats area: 1/16 to 1/16T to 1/32 over 4 bars on the high band; delay feedback 30 to 55%.
   - *Dark Pocket (8 bars):* LPF closes to 2 kHz in 2 bars, reverb wet 25%; reopens in 1 bar on bar 9.
   - *Beat Switch (16 bars):* bars 1 to 8 clean with 1/8T delay on the vocal; bars 9 to 16 halve the LPF cutoff and double reverb size.
   - *Stutter Fill (every 8 bars):* last 1/2 beat 1/32 repeat at 100% wet, then drop.
   - *Tape-stop tag (end of phrase):* 1/4 beat stop with 300 ms spin-down.
5. **Tempo.** 130 to 170 BPM (often half-time 65 to 85); triplet hats 1/8T and 1/16T; delays 1/8T.
6. **Pitfalls.** Reverb/delay on 808; stutter overuse; sidechain pump (not part of trap); too-bright LPF open states.

---

## 8. Hip-Hop / Boom-bap

1. **Character.** Dusty, punchy, sample-based with vinyl grit and swung 16ths.
2. **Chain:**
   1. Tape saturation (drive 20 to 35%, low-mid warm) on drums and music.
   2. Vinyl noise bed (level -34 to -28 dB, constant, crackle density 25%) plus wow/flutter (depth 0.1 to 0.2%, rate 0.6 Hz).
   3. Gentle EQ: low shelf +1 dB at 80 Hz, high shelf -3 dB at 9 kHz (tape dullness).
   4. Spring or short room reverb: decay 0.8 to 1.5 s, pre-delay 10 ms, wet 8 to 14%.
   5. Slapback or tape delay 1/8 (dotted if slower), feedback 20 to 30%, LPF 3 kHz, wet 8 to 15%.
   6. 12 bit crush at 26 kHz equivalent (light), wet 10 to 20%.
   7. Glue compressor 2:1, 2 to 3 dB reduction, attack 30 ms, release 150 ms.
3. **Bus.** Music and drums; vocal stays mostly dry. Protect kick punch, snare crack and the vocal.
4. **Programs.**
   - *Dusty Drift (32 bars):* vinyl level -34 to -26 dB on 32-bar LFO; wow depth 0.05 to 0.25%.
   - *Verse/Hook Contrast (16 bars):* verse LPF 7 kHz and reverb 6%; hook opens to 14 kHz with reverb 14%.
   - *Tape-stop Turnaround (every 8 bars):* 1/2 beat tape-stop on the last beat.
   - *Echo Out (4 bars):* delay throw 1/8, feedback 55% for the last bar and then clean.
   - *Call/Response (2 bars):* A = LPF 4 kHz muffled, B = open.
5. **Tempo.** 82 to 100 BPM; swing 54 to 62% on 16ths (MPC-style); delays 1/8 and 1/4.
6. **Pitfalls.** Vinyl noise too loud; wow so deep it sounds seasick; heavy reverb turning grit into wash.

---

## 9. Lo-fi

1. **Character.** Warm, hazy, nostalgic, with wobbling tape, muffled highs and soft dynamics.
2. **Chain:**
   1. Low-pass 6 to 9 kHz at 12 dB/oct and high-pass 40 Hz.
   2. Tape wow and flutter: wow 0.3 to 0.6% at 0.4 to 0.7 Hz, flutter 0.1% at 6 to 9 Hz.
   3. Bit and sample-rate reduction: 12 bit, 22 to 32 kHz, wet 20 to 40%.
   4. Tape saturation drive 25 to 45%.
   5. Vinyl crackle and hiss bed at -32 to -26 dB.
   6. Chorus (slow, 0.3 Hz, depth 15%, wet 20%).
   7. Short tape delay 1/8, feedback 25%, wet 10%.
   8. Spring/room reverb decay 1.2 to 2 s, wet 10 to 18%.
   9. Soft compressor, slow attack, 2 dB.
3. **Bus.** Full mix typically; protect kick softness (no hard clipping) and keep low end mono below 100 Hz.
4. **Programs.**
   - *Slow Wobble (64 bars):* wow depth 0.2 to 0.7% on a 64-bar random LFO.
   - *Rain Window (16 bars):* LPF 9 to 5 kHz, vinyl level up 6 dB, reverb 10 to 25%, then back.
   - *Tape Stop Tail (every 16 bars):* gentle 1/2 beat spin-down 600 ms, immediate recovery.
   - *Dust Fade (32 bars):* bit depth 12 to 10 to 12 on slow LFO.
   - *Call/Response (2 bars):* A = muffled (LPF 3 kHz), B = open (LPF 9 kHz).
5. **Tempo.** 65 to 90 BPM; swing 54 to 60%; delays 1/8 and 1/4.
6. **Pitfalls.** Effects stacked so the mix is mushy; noise bed over 25 dB below peaks; pitch wobble of more than 1% (seasick).

---

## 10. Ambient / Chill

1. **Character.** Spacious, slow-moving, textural, with long reverbs and evolving filters.
2. **Chain:**
   1. High-pass 30 Hz and gentle LPF 12 kHz.
   2. Slow resonant filter LFO (period 16 to 32 bars), depth 1 octave, Q 0.9.
   3. Shimmer reverb or large hall: decay 8 to 15 s, pre-delay 40 to 80 ms, HPF 250 Hz, LPF 8 kHz, wet 25 to 45%.
   4. Tape delay 1/4D or 1/2, feedback 50 to 60%, LPF 3 kHz, wet 20 to 30%.
   5. Chorus 2-voice, depth 20%, wet 25%.
   6. Slow tremolo/auto-pan 0.1 to 0.3 Hz, depth 15 to 25%.
   7. Wide stereo above 300 Hz at 130 to 160%.
   8. Gentle compressor 1.5:1.
3. **Bus.** Full mix or music. Protect low-end clarity (no reverb below 200 Hz) and any central vocal.
4. **Programs.**
   - *Tide (64 bars):* reverb wet 20 to 45 to 20% on a sine; LPF 6 to 14 kHz inverse.
   - *Bloom (8 bars):* freeze-style reverb hold (feedback 90%) for 2 bars with fade out.
   - *Pan Drift (32 bars):* auto-pan 0.05 to 0.2 Hz depth 0 to 30%.
   - *Delay Cloud (16 bars):* delay feedback 40 to 70%, wet 15 to 35%, HPF in loop rises 150 to 600 Hz.
   - *Call/Response (4 bars):* A = delay-heavy, B = reverb-heavy.
5. **Tempo.** 60 to 100 BPM or free; delays 1/2, 1/4D; very long phrases (16, 32, 64 bars).
6. **Pitfalls.** Reverb build-up that clouds low mids; feedback that runs away; every modulation on at once.

---

## 11. Synthwave / Retrowave

1. **Character.** 80s neon: gated reverb drums, chorus-drenched pads, tape sheen, ping-pong echoes.
2. **Chain:**
   1. Low split 100 Hz.
   2. Chorus (ensemble style, 2 to 3 voices), rate 0.4 to 0.8 Hz, depth 35%, wet 35 to 50% on music.
   3. Gated reverb on drums: decay 1.0 to 1.4 s with hard gate cut at 250 to 400 ms, pre-delay 0 ms, wet 20 to 30%.
   4. Ping-pong delay 1/8D, feedback 35 to 45%, LPF 5 kHz, wet 18 to 28%.
   5. Large hall: decay 3 to 4 s, wet 12 to 20%.
   6. Tape saturation 15 to 30% and light bitcrush/noise.
   7. Sidechain pump 4 to 6 dB, release 1/8.
   8. Stereo width 120 to 140%.
   9. Soft clip / limiter.
3. **Bus.** Music and drums. Protect bass (mono) and lead vocal.
4. **Programs.**
   - *Sunset Sweep (16 bars):* LPF 1.5 to 14 kHz S curve, chorus wet 25 to 50%, reverb 10 to 25%.
   - *Neon Pulse (8 bars):* tremolo/pump 1/8 depth 0 to 40%.
   - *Gated Fill (every 8 bars):* the last bar the drum bus reverb wet 30 to 55% with gate cut 300 ms.
   - *Tape Slip (end of section):* 1/4 beat tape-stop with 400 ms spin-down.
   - *Call/Response (1 bar):* A = chorus heavy, B = delay heavy.
5. **Tempo.** 80 to 125 BPM; 1/8D delays; straight 16ths.
6. **Pitfalls.** Gated reverb smeared over the whole mix (apply to drums only); too much chorus in mono; excess bright shimmer.

---

## 12. Pop

1. **Character.** Clean, bright, polished, with vocal-centric space and very controlled FX.
2. **Chain:**
   1. High-pass 25 Hz.
   2. Resonant filter for transitions only (HPF 20 to 400 Hz, Q 0.8).
   3. Sidechain pump 2 to 4 dB, release 1/8.
   4. Short plate reverb: decay 1.2 to 2 s, pre-delay 20 ms, wet 6 to 12%.
   5. Slapback or 1/8 delay, feedback 15 to 25%, wet 6 to 12%.
   6. Mid/side width on music 110 to 125%, vocal center.
   7. Subtle saturation 10 to 15%.
   8. Bus compressor 1.5 to 2:1, 1 to 2 dB.
3. **Bus.** Music bus (vocal untouched) or full mix with light settings. Protect vocal and low end.
4. **Programs.**
   - *Pre-Chorus Lift (8 bars):* HPF 20 to 300 Hz, reverb 8 to 20%, width 110 to 140%.
   - *Drop-out Swell (2 bars):* LPF down to 2 kHz then reset on downbeat.
   - *Hook Bloom (every 8 bars):* 1/4 delay throw on last beat.
   - *Verse Narrow (16 bars):* width 90% in verse, 120% in chorus.
   - *Call/Response (2 bars):* A = dry, B = delay 1/8 wet 20%.
5. **Tempo.** 95 to 130 BPM; straight; delays 1/8 and 1/4.
6. **Pitfalls.** Anything obvious or long; over-widening hurting mono; damaging vocal intelligibility.

---

## 13. R&B / Neo-soul

1. **Character.** Smooth, warm, intimate, with lush reverb, swung pockets and subtle modulation.
2. **Chain:**
   1. Low split 90 Hz.
   2. Warm tape saturation 15 to 25%.
   3. Phaser or chorus (slow): rate 0.2 to 0.5 Hz, depth 25%, wet 20% on music.
   4. Plate reverb long: decay 2.2 to 3.2 s, pre-delay 30 to 50 ms, HPF 300 Hz, wet 12 to 20%.
   5. Tape delay 1/4 (or 1/8D), feedback 25 to 35%, LPF 2.8 kHz, wet 10 to 18%.
   6. Tremolo (soft, 1/4 or 1/8, depth 10 to 20%) on music bus.
   7. Slow DJ filter on transitions.
   8. Glue compression, slow attack.
3. **Bus.** Music and full mix. Protect vocal, sub mono and the live groove (avoid gating).
4. **Programs.**
   - *Late Night Bloom (16 bars):* reverb wet 10 to 25%, LPF 8 to 14 kHz, tremolo depth 0 to 15%.
   - *Breath (8 bars):* tremolo 1/4 depth 0 to 20% to 0.
   - *Echo Tag (every 8 bars):* 1/4 delay throw last beat.
   - *Phaser Sway (32 bars):* phaser rate between 0.15 and 0.4 Hz drift.
   - *Call/Response (2 bars):* A = dry, B = wet plate 25%.
5. **Tempo.** 60 to 100 BPM; swing 56 to 66%; 1/8T feel; delays 1/4 and 1/8D.
6. **Pitfalls.** Over-dense reverb on the vocal; too much saturation causing grit; pump (not part of the genre).

---

## 14. Rock / Indie

1. **Character.** Live band energy, room ambience, tape grit and spring/plate space.
2. **Chain:**
   1. Low-cut 30 Hz.
   2. Console-style saturation 15 to 25%.
   3. Room/spring reverb: decay 0.9 to 1.6 s, pre-delay 15 ms, wet 8 to 14%.
   4. Slapback delay 90 to 140 ms (or 1/8), feedback 15%, wet 8 to 12%.
   5. Light chorus or phaser (optional) on guitar band only (middle band).
   6. Bus compressor 2:1, 2 to 3 dB, attack 20 to 30 ms.
   7. Width 100 to 115%.
3. **Bus.** Full mix; protect drums transients and vocal.
4. **Programs.**
   - *Chorus Lift (8 bars):* width 100 to 125%, reverb 8 to 16%.
   - *Verse Dry (16 bars):* reverb 4%, slapback 6%.
   - *Echo Out (2 bars):* 1/4 delay throw before section change.
   - *Tremolo Swell (8 bars):* tremolo 1/4 depth 0 to 25% then off.
   - *Call/Response (1 bar):* A = spring reverb, B = slapback.
5. **Tempo.** 90 to 170 BPM; straight or shuffle; delays 1/8 and 1/4.
6. **Pitfalls.** Gate or pump (unnatural); heavy filter sweeps; over-quantized-feeling modulation.

---

## 15. Metal

1. **Character.** Aggressive, tight, dense; effects used sparingly and for contrast.
2. **Chain:**
   1. Low split 100 Hz; HPF 30 Hz.
   2. Multiband compressor: tight lows 3:1, mids 2:1, highs transparent.
   3. Gate (hard, noise-gate style): threshold set for ~6 dB below peaks, hold 60 ms, release 80 ms, depth 70% (used as a stutter effect).
   4. Saturation/distortion 10 to 20% on high band only.
   5. Short room reverb: decay 0.6 to 1.0 s, wet 4 to 8%.
   6. Delay 1/8 or 1/16, feedback 15 to 25%, wet 5 to 10%.
   7. Width 100%.
   8. Limiter.
3. **Bus.** Full mix; protect kick and bass clarity and avoid wash.
4. **Programs.**
   - *Breakdown Drop (4 bars):* LPF 3 kHz, stutter 1/8, then reset.
   - *Gate Chug (8 bars):* gate depth 0 to 80% on a 1/16 pattern (use with straight chugs).
   - *Reverb Ring-out (1 bar):* wet 30% on the last hit.
   - *Intro Wash (8 bars):* HPF 20 to 400 Hz, reverb 10 to 30%.
   - *Call/Response (1 bar):* A = stutter 1/16, B = clean.
5. **Tempo.** 80 to 220 BPM; straight 16ths; stutter 1/16 and 1/32.
6. **Pitfalls.** Reverb wash killing tightness; pumping; excessive saturation on the full mix leading to fatigue.

---

## 16. Reggae / Dub

1. **Character.** Deep, spacious, echo-heavy, with sparse arrangement and mixing-desk throws.
2. **Chain:**
   1. Low split 90 Hz (bass dry).
   2. Spring reverb: decay 1.5 to 2.5 s, pre-delay 0 to 10 ms, wet 15 to 30% (drum bus).
   3. Tape/dub delay 1/4 (or 1/4D at 70 BPM), feedback 55 to 75%, HPF 250 Hz and LPF 2.2 kHz in loop, wet 20 to 40% (on throws).
   4. High-pass or band-pass filter on delay return for sweeps (cutoff 300 Hz to 3 kHz, Q 1.5).
   5. Phaser or flanger (subtle) on hats/skank, 0.2 Hz, wet 15%.
   6. Tape saturation 15 to 25%.
   7. Mute/drop-out gating via on-off gain (step 1/4 to 1/1).
3. **Bus.** Music bus (skank, keys, vocals) and drums; protect bass.
4. **Programs.**
   - *Dub Throw (2 bars, every 4 or 8 bars):* send last snare/hits to delay at 1/4 with feedback 75%, wet 50%, HPF in loop rising 250 to 900 Hz.
   - *Drop-out (1 bar):* cut everything except bass and drums for 1 bar, then reintroduce with reverb 35%.
   - *Echo Dive (8 bars):* delay time slows (tape-style) while feedback rises 40 to 75%.
   - *Spring Splash (every 8 bars):* reverb 35% on snare for 1 beat.
   - *Call/Response (2 bars):* A = dry, B = delay-only return.
5. **Tempo.** 60 to 85 BPM (one-drop feel); delays 1/4, 1/4D; swing 54 to 60%.
6. **Pitfalls.** Delay on bass; feedback loops with no HPF becoming mud; "always on" effects removing the dynamic of the throws.

---

## 17. Funk / Disco / Nu-disco

1. **Character.** Bright, bouncy, groove-led with lively pumping, phasers and filtered sweeps.
2. **Chain:**
   1. Low split 100 Hz.
   2. Resonant filter (state-variable) with envelope follower or beat LFO, cutoff 300 Hz to 12 kHz.
   3. Phaser 6 stage, rate 0.3 to 1 Hz, depth 35%, feedback 30%, wet 25%.
   4. Sidechain pump 3 to 6 dB (nu-disco), release 1/8.
   5. Tape saturation 10 to 20%.
   6. Plate reverb 1.2 to 1.8 s, wet 8 to 12%.
   7. Slapback or 1/8D delay, feedback 25%, wet 8 to 14%.
   8. Width 110 to 120%.
   9. Compressor.
3. **Bus.** Music bus and full mix; protect bass groove and vocal.
4. **Programs.**
   - *Disco Filter (8 bars):* LPF 800 Hz to 18 kHz over 8 bars; Q 1.4.
   - *Phaser Funk (16 bars):* phaser rate eased 0.3 to 0.9 Hz, wet 10 to 30%.
   - *Wah Chop (4 bars):* band-pass cutoff modulated by 1/8 LFO, 600 Hz to 2.4 kHz.
   - *Break Echo (1 bar):* delay 1/8D wet 35% on the last bar.
   - *Call/Response (1 bar):* A = filter closed, B = open.
5. **Tempo.** 100 to 125 BPM; swing 52 to 60%; delays 1/8D.
6. **Pitfalls.** Pump too deep on live bass; static phaser that sounds like a cheap pedal; dull LPF that kills hats.

---

## 18. UK Garage / 2-step

1. **Character.** Shuffled, skippy, with bouncy sub, chopped vocals feel and warm swinging delays.
2. **Chain:**
   1. Low split 100 Hz.
   2. Resonant filter (HPF and LPF), cutoff 200 Hz to 10 kHz.
   3. Tape saturation 15 to 25%.
   4. Delay 1/8D or 1/16T, feedback 30 to 40%, LPF 3.5 kHz, wet 12 to 22% (on vocals/music).
   5. Plate/room reverb: decay 1.2 to 1.8 s, wet 10 to 15%.
   6. Stutter 1/16 and 1/16T slices (short).
   7. Sidechain pump subtle 2 to 3 dB (some 2-step uses none).
   8. Bit reduction (12 bit light).
3. **Bus.** Music and drums; protect sub and vocals.
4. **Programs.**
   - *Skip Fill (every 4 bars):* stutter 1/16T for 1/2 beat.
   - *Vocal Echo Tail (8 bars):* delay 1/8D feedback 25 to 50%.
   - *Filter Roll (16 bars):* LPF 2 to 12 kHz S curve, Q 1.2.
   - *Reverb Drop (1 bar):* reverb 30% last bar then snap dry.
   - *Call/Response (1 bar):* A = delay, B = reverb.
5. **Tempo.** 128 to 140 BPM; swing 56 to 64% with skipped kicks; delays 1/8D and 1/16T.
6. **Pitfalls.** Quantized-straight delays killing swing; heavy pump; sub spreading.

---

## 19. Afrobeats / Amapiano

1. **Character.** Warm, percussive, bouncy; Amapiano uses log-drum bass and sparse, spacious pads.
2. **Chain:**
   1. Low split 90 Hz (log drum and bass mono).
   2. Light tape saturation 10 to 20%.
   3. Delay 1/8D or 1/4, feedback 20 to 30%, LPF 4 kHz, wet 8 to 14%.
   4. Plate/hall: decay 1.6 to 2.6 s, pre-delay 25 ms, wet 10 to 18%.
   5. Light phaser or chorus on pads, wet 15%.
   6. Filter (HPF) for transitions, Q 0.8.
   7. Width 110 to 125% above 300 Hz.
   8. Compressor 2:1 (no heavy pump; Amapiano may use 1 to 2 dB).
3. **Bus.** Music and full mix; protect percussion grooves and bass.
4. **Programs.**
   - *Piano Swell (8 bars):* HPF 20 to 200 Hz, reverb 8 to 22%.
   - *Percussion Echo (4 bars):* delay 1/8D wet 18% on the high band.
   - *Pad Drift (32 bars):* chorus wet 10 to 25%.
   - *Drop Out (1 bar):* LPF to 2 kHz.
   - *Call/Response (1 bar):* A = dry, B = delay.
5. **Tempo.** Afrobeats 95 to 115 BPM; Amapiano 108 to 115 BPM; swing 52 to 58%; 1/8D and 1/16 groove.
6. **Pitfalls.** Heavy pump; dark LPF killing shakers; long reverb on log drum.

---

## 20. Reggaeton / Latin

1. **Character.** Dembow pulse, punchy, bright with vocal-forward space.
2. **Chain:**
   1. Low split 100 Hz.
   2. Saturation 15 to 25%.
   3. Short delay 1/8 or 1/8D, feedback 20 to 30%, LPF 4 kHz, wet 8 to 14%.
   4. Plate reverb 1.5 to 2.2 s, wet 8 to 14%.
   5. Filter for transitions, HPF 20 to 400 Hz.
   6. Stutter 1/16 on fills.
   7. Width 110 to 120%.
   8. Compressor and limiter.
3. **Bus.** Music and full mix; protect dembow kick/snare pattern and vocals.
4. **Programs.**
   - *Perreo Build (8 bars):* HPF 20 to 400 Hz, stutter at bar 8.
   - *Echo Tag (4 bars):* delay 1/8D throw at last beat.
   - *Beat Drop Break (1 bar):* LPF 2 kHz then snap.
   - *Reverb Swell (4 bars):* wet 8 to 25%.
   - *Call/Response (1 bar):* A = dry, B = delay wet 20%.
5. **Tempo.** 88 to 100 BPM; 3+3+2 dembow; delays 1/8D; straight with minimal swing.
6. **Pitfalls.** Smearing the dembow snare with reverb; heavy pump; over-bright saturation.

---

## 21. Country

1. **Character.** Natural, open, acoustic with room, slapback and plate that feel organic.
2. **Chain:**
   1. Low-cut 30 Hz.
   2. Mild tape saturation 8 to 15%.
   3. Slapback delay 100 to 130 ms (about 1/8 at 120 BPM), feedback 10 to 20%, wet 8 to 12%.
   4. Plate reverb 1.4 to 2.0 s, pre-delay 20 ms, wet 8 to 14%.
   5. Light spring reverb on guitars (optional).
   6. Width 100 to 110%.
   7. Bus compressor 1.5:1 to 2:1.
3. **Bus.** Full mix or music. Protect vocals and acoustic transients.
4. **Programs.**
   - *Chorus Open (8 bars):* reverb 6 to 14%, width 100 to 115%.
   - *Verse Room (16 bars):* reverb 4%, slapback 6%.
   - *Steel Echo (2 bars):* 1/4 delay throw on last beat.
   - *Tremolo Sway (8 bars):* tremolo 1/4 depth 0 to 15%.
   - *Call/Response (2 bars):* A = slapback, B = plate.
5. **Tempo.** 70 to 140 BPM; shuffle or straight; delays 1/8 and 1/4.
6. **Pitfalls.** Anything electronic-sounding (pump, gate, bit crush); long reverb washing out acoustic guitar.

---

## 22. Jazz

1. **Character.** Natural, dynamic, minimal processing, warm room feeling.
2. **Chain:**
   1. Low-cut 25 Hz.
   2. Very gentle tape saturation 5 to 10%.
   3. Natural room or hall reverb: decay 1.4 to 2.4 s, pre-delay 20 to 30 ms, wet 6 to 12%.
   4. Subtle tape delay 1/4 triplet or 1/8, feedback 10 to 20%, wet 4 to 8%.
   5. Optional gentle tremolo 0.5 Hz (vintage keys flavour).
   6. Width 100%.
   7. Very light compression 1.3:1 or none.
3. **Bus.** Full mix; protect dynamics and transients.
4. **Programs.**
   - *Room Breath (16 bars):* reverb 5 to 12% on slow sine.
   - *Solo Space (8 bars):* delay 1/4T wet 4 to 10%.
   - *Late Set Warm (32 bars):* LPF 16 to 12 kHz drift, saturation 5 to 12%.
   - *Tag Echo (1 bar):* last-bar delay throw feedback 35%.
   - *Call/Response (2 bars):* A = room, B = hall.
5. **Tempo.** 60 to 220 BPM; swing 60 to 67%; triplet delays.
6. **Pitfalls.** Compression pumping or gating; heavy filters; reverb that blurs ride cymbal.

---

## 23. EDM Big Room / Future Bass

1. **Character.** Huge, polished, with dramatic builds and drops, wide supersaw-style music beds and hard pump.
2. **Chain:**
   1. Low split 120 Hz.
   2. HPF sweep 20 Hz to 1 kHz for build.
   3. Sidechain pump: Big Room 8 to 12 dB, release 1/8; Future Bass 5 to 8 dB with 1/16 lilt.
   4. Rhythmic gate/stutter: 1/16 and 1/32.
   5. Delay 1/8D ping-pong, feedback 35%, LPF 6 kHz, wet 15 to 25%.
   6. Hall/shimmer reverb: decay 3 to 6 s, wet 20 to 40% in breakdowns, 8 to 12% elsewhere.
   7. Chorus/ensemble wet 25 to 40% on music bus.
   8. Bit reduction/saturation 15 to 30%.
   9. Width 130 to 160% above 300 Hz.
   10. Limiter, loud.
3. **Bus.** Music bus; protect sub (mono), kick, vocal.
4. **Programs.**
   - *Mega Build (16 bars):* HPF 20 to 900 Hz exp, reverb 10 to 40%, gate 1/8 to 1/16 to 1/32 at bars 9, 13, 15, delay feedback 30 to 60%, bit reduction 0 to 30%; drop: snap back.
   - *Snare Roll (4 bars):* stutter 1/4 to 1/8 to 1/16 to 1/32, HPF rises.
   - *Breakdown Float (16 bars):* LPF 3 kHz, reverb 40 to 55%, pump off.
   - *Future Wash (8 bars):* chorus wet 25 to 50%, LPF 4 to 14 kHz, sidechain 1/16 lilt 6 dB.
   - *Call/Response (1 bar):* A = gate 1/16, B = delay throw.
   - *Silence-and-Impact (bar 1 of drop):* mute 1/8 note before the drop and reverb tail 1.5 bars.
5. **Tempo.** 126 to 150 BPM (Future Bass 140 to 170 half-time); delays 1/8D, 1/16; 4, 8, 16 bar phrases.
6. **Pitfalls.** Always-on sidechain 10 dB that makes full mix breathe; reverb wash from drops; builds that run longer than 16 bars without variation.

---

## 24. Shoegaze / Dream Pop

1. **Character.** Walls of sound, blurred guitars, modulated reverb and swirling textures.
2. **Chain:**
   1. High-pass 40 Hz.
   2. Fuzz/saturation 20 to 40% on music band.
   3. Chorus/flanger (slow, deep): rate 0.2 to 0.5 Hz, depth 45%, wet 35 to 50%.
   4. Large modulated reverb or shimmer: decay 5 to 10 s, pre-delay 10 to 30 ms, HPF 300 Hz, LPF 7 kHz, wet 30 to 50%.
   5. Tape delay 1/4D, feedback 50 to 60%, LPF 3 kHz, wet 18 to 30%.
   6. Tremolo 1/4, depth 15 to 30%.
   7. Wide stereo 140 to 170% above 300 Hz.
   8. Gentle compression and limiter.
3. **Bus.** Full mix or music; protect low-end clarity and sub (reverb must be high-passed).
4. **Programs.**
   - *Wall Rise (16 bars):* reverb wet 20 to 50%, chorus wet 25 to 50%, LPF 6 to 14 kHz.
   - *Haze Dissolve (8 bars):* LPF 12 to 2.5 kHz, reverb 50%, feedback delay 60%.
   - *Tremolo Drift (32 bars):* depth 10 to 30% on random LFO.
   - *Swell Throw (2 bars):* reverb freeze on last beat of phrase.
   - *Call/Response (4 bars):* A = chorus-heavy, B = reverb-heavy.
5. **Tempo.** 80 to 140 BPM; straight; delays 1/4D, 1/8D; slow phrases 16 to 32 bars.
6. **Pitfalls.** Low-mid mud from reverb and fuzz; loss of vocal; no contrast.

---

## 25. Psytrance

1. **Character.** Hypnotic, driving 16th-note bass, acid-style filter motion, phased and delayed high-end.
2. **Chain:**
   1. Low split 100 Hz (kick and bass dry/mono, with the rolling bass band 100 to 250 Hz).
   2. Resonant LPF/BPF with envelope-follower or 1/16 LFO, cutoff 300 Hz to 8 kHz, Q 1.5 to 3 (peaks only).
   3. Distortion/saturation 20 to 40% on mid band.
   4. Phaser/flanger with rate 1/4 to 4 bars, depth 40%, wet 25 to 35%.
   5. Ping-pong delay 1/16D (or 1/8D), feedback 40 to 55%, HPF 300 Hz, LPF 5 kHz, wet 15 to 30%.
   6. Hall reverb 3 to 5 s, wet 10 to 20%, ducked.
   7. Rhythmic gate 1/16, depth 40 to 60% (optional).
   8. Sidechain pump 4 to 8 dB (kick gap).
   9. Width 120 to 140% above 400 Hz.
3. **Bus.** Music bus and mid band; protect kick and rolling bass.
4. **Programs.**
   - *Acid Drift (32 bars):* LPF follows slow random walk 800 Hz to 6 kHz with resonance 1.8.
   - *Build (16 bars):* HPF 20 to 600 Hz, gate 1/16 to 1/32 at bar 13, delay 1/16D feedback 30 to 60%, reverb 10 to 35%.
   - *Phaser Trip (16 bars):* phaser rate 1 bar to 1/4 bar, wet 15 to 40%.
   - *Breakdown Space (16 bars):* LPF 3 kHz, reverb 35 to 50%, kick band unchanged, bass pulse retained.
   - *Call/Response (1 bar):* A = filter closed, B = open with delay wet 25%.
5. **Tempo.** 140 to 150 BPM; straight 16ths with 3+3+2 grouping on delays (1/16D); phrases 8, 16, 32.
6. **Pitfalls.** Smearing the bass pulse with reverb; excessive Q causing harsh squeals; phaser on bass band.

---

## 26. Cross-genre module matrix

Count = number of genres (of the 22 above, with Dubstep and DnB included) that use the module in their chain or programs. The table is a build priority list.

| Rank | DSP module | Approx. genres using it | Notes for engineers |
|---|---|---|---|
| 1 | Low/high band split (LR24 crossover) with dry-mono low band | 22 | Foundation. Every time-based effect processes the high band only. Split 90 to 120 Hz. |
| 2 | Resonant DJ filter (HPF/LPF/BP, state-variable and ladder modes, log cutoff, smoothed) | 22 | Transitions in every genre. Needs per-sample cutoff smoothing, resonance gain compensation, LFO and step input. |
| 3 | Algorithmic reverb (plate, hall, room, spring variants), pre-delay, HPF/LPF in the wet, ducking | 22 | Presets differ by decay and pre-delay. Add freeze and shimmer (via modulated tail, not pitch shift if pitch-free is required). |
| 4 | Tempo-synced delay (ping-pong, dotted, triplet, tape-style with filtered feedback, dub mode) | 21 | Needs HPF/LPF in the loop, feedback limiter, crossfaded time change, send/throw mode. |
| 5 | Sidechain ducker (clock-driven, depth, release, curve) and wet-return ducking | 17 | Clock-driven so it works without a kick signal. Also used to duck reverb and delay returns. |
| 6 | Saturation (tape, tube, soft clip) with tone control | 20 | Parallel mix and oversampling 2x or 4x. |
| 7 | Bus compressor / glue (and multiband) | 20 | Auto-release, parallel mix; multiband for metal, DnB. |
| 8 | Stereo width (mid/side, above-split only), mono-low guarantee | 18 | Includes decorrelation. Mono compatibility meter. |
| 9 | Chorus / ensemble | 12 | Slow rates and 2 to 3 voices; wet cap. |
| 10 | Phaser / flanger | 11 | Tempo-synced rate, up to 6 stages, through-zero flanger. |
| 11 | Rhythmic gate / trance gate (16 step) and stutter / beat-repeat (1/4 to 1/32) | 11 | Pattern editor with probability and swing. Release smoothing. |
| 12 | Tremolo / auto-pan | 8 | Tempo-synced and free-running, depth 0 to 40%. |
| 13 | Bitcrusher / sample-rate reducer | 9 | Light 10 to 12 bit settings, wet mix. |
| 14 | Tape wow/flutter, vinyl noise/crackle bed | 5 | Wow low rate, flutter high rate, noise generator with level and density (noise is DSP, not synthesis of notes). |
| 15 | Tape-stop / spin-down (and rewind) | 8 | Variable-speed resampler with ramp, 0.25 to 1 beat, recovery. |
| 16 | Gated reverb | 2 | Synthwave and DnB variants of reverb with a hard gate envelope. |
| 17 | Transient shaper | 4 | DnB, rock, metal, trap drums. |
| 18 | LFO and step-sequencer modulation engine (tempo sync, phase reset, random walk, slew) | All | Required to drive the programs; includes bar-position-aware envelopes (exponential, S, step). |
| 19 | Automation program engine (phrase clock, bar-quantized triggers, snap-to-home, A/B states) | All | Needs song tempo, downbeat and phrase markers. |
| 20 | Output stage: soft clipper, true-peak limiter, loudness-match gain trim | All | Always last. |

---

## 27. Shared automation building blocks (for code)

- **Curves:** `exp(0..1)` for HPF sweeps (log frequency), `S` (smoothstep) for filter opens, `step` for gate divisions, `triangle` for slow pump depth, `random-walk(slew N bars)` for drift.
- **Phrase clock:** bar counter with phrase length P in {4, 8, 16, 32, 64}; programs declare length and trigger on `bar % P == 0`.
- **Snap-to-home:** at drop time set filter bypass, wet to base values within 5 to 10 ms, leave delay and reverb tails ringing (do not clear buffers) for 1 to 2 beats, then fade the throw send.
- **A/B alternation:** state A and state B parameter sets, switched every N bars (1 or 2), 20 ms crossfade; amounts typically 15 to 30% wet so the alternation reads as call and response and not as a mix change.
- **Throw:** one-shot send automation: send level up on beat 4 for one note value, feedback boost +20 to +30 percentage points, HPF in loop rising during the throw, tail fade over 1 to 2 bars. Trigger every 4, 8 or 16 bars with probability around 50% to avoid predictability.
- **Tape-stop:** playback rate ramp from 1.0 to 0 over 200 to 600 ms (exponential), re-start with 1.0 snap on the downbeat; limit to once per 16 bars.
- **Wet-level budget:** at any time total wet sum (reverb + delay + modulation) should stay under about 60% except during designated transitions; this prevents cumulative mush.
- **Safety:** all programs must be abortable (panic = all parameters to home over 50 ms) and must not change the tempo-locked phase of the underlying audio; use only effects that preserve pitch (no pitch shifting), apart from the deliberate tape-stop/wow behaviours.

---

## 28. Genre merge notes

- House (deep/tech) and Funk/Disco/Nu-disco share sidechain and phaser logic; keep separate presets because filter-sweep length and swing differ.
- Techno and Psytrance share distortion plus dub-delay chains; Psytrance adds rolling-bass protection and faster gates.
- Trance and EDM Big Room share build programs; Trance uses gate pulses and long breakdowns, Big Room uses harder pump and shorter, bigger drops.
- Lo-fi and Boom-bap share tape and vinyl modules; Lo-fi leans harder on bit reduction and LPF.
- Ambient and Shoegaze share large reverbs; Shoegaze adds fuzz and tremolo, Ambient adds slow filter LFOs.
- Reggae/Dub is the origin of the throw/echo vocabulary reused by Techno, Dubstep and DnB.
- Country and Jazz are the "least effects" genres; the program engine should expose a master "intensity" cap for them (wet sum under 20%).
- Candidates to drop if a menu of 18 is wanted: Rock/Indie merged with Country ("Live Band"), Metal kept standalone, Reggaeton merged with Afrobeats/Amapiano ("Latin/Afro Pulse").
