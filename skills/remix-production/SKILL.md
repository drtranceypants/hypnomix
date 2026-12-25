---
name: remix-production
description: Non-destructive remixing, vocal & harmony preservation, short-section auditioning, and pre-flight bounce checks in HypnoDAW.
disable-model-invocation: true
---

# Remix Production Playbook (HypnoDAW)

Use this workflow when flipping a song into a remix, radio edit, or genre variation inside HypnoDAW.

## 0. Start From This Person's Taste
- Read `hypnomix memory digest` first (inside the app you already have it), and the ratings they gave earlier remixes. Start close
  to what they rated well, and leave out what they rejected. See the **taste-memory** skill.
- **Human-first starting taste:** keep all of the song's own parts and structure by default; add new layers around them rather than
  replacing them; never put separated (Demucs) stems into the remix audio without asking once and explaining what it does to the
  sound; keep the players' timing as the grid (`hypnomix groove extract`, never quantize what was played); set added parts level
  with or up to 3 dB under the song's own parts (`hypnomix levels NEW.wav --beside YOURS.wav --lead VOICE.wav`); use few effects.
- **Guided first remixes:** call `hypnomix guide next --kind remix --json` (or `guide_next` over MCP). Ask at most one question at
  a time (as clickable buttons where available), with 2 or 3 options, the recommended one first, and a one-line explanation of what
  each does to the sound. Taper off after three remixes unless something new comes up; "You decide" and "Stop asking me" always work.
- A lesson sets the starting point only. Bold choices (replace drums/bass, rearrange, club) stay one click away, and what the
  person asks for now always wins.
- One song first: let them hear and approve one remix before you use the same idea on other songs.

## 1. Non-Destructive Architecture
- Save a Remix Version Snapshot before making structural changes so the original mix is always one click away.
- Build new beats, basslines, pads, and FX on dedicated tracks rather than overwriting original stems or vocal takes.
- Never overwrite existing exports; bounce every new version to a new filename.
- Number the versions so anyone can follow: a whole number for a new take (2), .1 and .2 for fixes of it (2.1). Never use a number
  again, even when its version was deleted.
- When the project is there, take its own tracks after their effects. Stems separated from a finished mix are the way out when it isn't.
- Copy and split the song's own clips instead of bouncing tracks together, so every harmony, guitar and drum track can still be
  soloed, muted and mixed afterwards. Render audio only for sounds that clip edits can't make.
- Add new bass, drums, pads and synths as MIDI with an instrument on the track, not as audio loops, so notes and sounds stay editable.
- When you put versions side by side on the timeline, leave a few empty bars and a marker between them, and copy the automation of
  buses and the Main too: a fade-out at the end of the first version otherwise silences the next one.

## 2. Vocal & Harmony Preservation
- Keep the lead vocal dry enough to stay present in front of the new groove; ride vocal tracks rather than automating full-mix buses.
- Lock added bass, pads, and harmonic layers to the song's key and chord progression (`daw_chord_track` / detected chords).
- Preserve human feel: gentle timing and pitch moves only; never hard-quantize expressive vocals.
- Keep every harmony, on its own track, at about the balance to the lead that the song already has. A lead alone sounds thin.
- Don't bake a shared reverb or delay return into the vocal: other tracks feed it, so drums can end up inside the vocal.
- Cut only where all voices are silent. Singers start before the bar line and hold notes over it. Keep vocal chops in the gaps
  between sung lines.
- If a note lies between two notes of the scale, leave it and ask. Check every chorus on its own, not one and then all.

## 3. Balance and Arrangement
- **New layers come in under the song and grow.** Start them quiet and bring them up over a bar or two. Added parts that are too
  loud are the most common complaint about remixes.
- **Bass follows the song.** Take the roots from the song's own bass part, or the lowest notes of the instrument that carries the harmony, and
  check every added note against the chord, pickups too. Keep the original bass or replace it, but don't let two basses fight.
- **Keep the original drums** unless the person asks to replace them. A second beat sits under them, with its lows cut.
- **Keep the song's signature part in front:** the riff, piano or guitar people know it by.
- **A build has to pay off.** Leave the last beat before the drop empty, reverb tails too. Then the lows, drums and bass come back
  together with something new. If the drop doesn't measure louder than the build before it, fix it before you show it.
- **Let it move:** drop-outs, a breakdown, a last chorus fuller than the first. One level from start to end sounds flat.
- **Echo and reverb throws** belong at the end of a phrase, a few times, not everywhere.
- End cleanly: let the last chord ring or fade all tracks together, and never cut off a ringing note.

## 3b. Dubstep Styles (HypnoBass & Built-In Drums)
- When the person asks for a dubstep remix, call `dubstep_styles` over MCP (or read `dubstep_styles` from `/api/daw/remix/status`)
  to see all ten built-in styles. Every style is played strictly by **HypnoBass** and **HypnoDAW's built-in drums** — never
  third-party synths or external sample loops.
- **Offer "Bass only, keep my drums" first** (the default human-first choice):
  - `hypnobass_yoi_growl` — Yoi Vowel Growl
  - `hypnobass_fm_call_response` — FM Call & Response
  - `hypnobass_riddim_colour` — Riddim Colour Comb
  - `hypnobass_deep_uk_reese` — Deep 140 Liquid Reese
  - `hypnobass_neuro_reese_swell` — Neuro Reese Notch Swell
- **Offer "Whole new drop (bass + built-in drums + riser)" as an explicit choice, never the default:**
  - `drop_heavy_halftime_growl` — Heavy Half-Time Growl Drop
  - `drop_hypnobass_filth_stomp` — Heavy Vowel Stomp Drop
  - `drop_melodic_anthem_supersaw` — Melodic Anthem Drop
  - `drop_deep_uk_riddim_hybrid` — Deep 140 / Riddim Hybrid Drop
  - `drop_tearout_gun_stomp` — Tearout Rapid-Fire Drop
  Each full-drop style adds a tempo-synced rhythmic automation curve, a 4-bar stacked riser with downbeat impact, a clean
  1.5-beat pause before the drop, built-in half-time drums, and HypnoBass.
- Pass `"genre": "dubstep"` and `"dubstep_style": "<key>"` to `/api/daw/remix/build` and `/api/daw/remix/render_stems`.

## 4. Fast Short-Section Iteration
- Loop a representative 8–16 bar section (typically chorus or drop) and run `measure_mix` before rendering the full song.
- Check true peak (keep below -1.0 dBTP pre-master), vocal clarity, and low-end balance on the short loop first.

## 5. Pre-Flight Check Before Full Bounce
- Verify no track or bus is accidentally left soloed.
- Confirm the export range covers both the intro start and the full outro reverb/delay tail.
- Run the Release Gate / Review scan on the finished bounce and report measured numbers plainly.
- Listen for clicks at every cut and wrong bass notes, and check that every version plays to its end, not only the first.
- Check the vocal in every render: its level against the music, and that nothing distorts it.
- Bounce through the engine that plays the session, and compare a short part with the original at the same loudness.
- Good numbers are needed, but they are not enough: the person hears it next to the original and decides.

## 6. Afterwards
- Ask for a rating: the stars beside the remix in the app, with a word on what was wrong or right.
- Pass on what they say about the sound in their own words. Said twice, the next remix starts there.
