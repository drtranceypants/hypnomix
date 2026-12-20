---
name: remix-production
description: Non-destructive remixing, vocal & harmony preservation, short-section auditioning, and pre-flight bounce checks in HypnoDAW.
disable-model-invocation: true
---

# Remix Production Playbook (HypnoDAW)

Use this workflow when flipping a song into a remix, radio edit, or genre variation inside HypnoDAW.

## 1. Non-Destructive Architecture
- Save a Remix Version Snapshot before making structural changes so the original mix is always one click away.
- Build new beats, basslines, pads, and FX on dedicated tracks rather than overwriting original stems or vocal takes.
- Never overwrite existing exports; bounce every new version to a new filename.

## 2. Vocal & Harmony Preservation
- Keep the lead vocal dry enough to stay present in front of the new groove; ride vocal tracks rather than automating full-mix buses.
- Lock added bass, pads, and harmonic layers to the song's key and chord progression (`daw_chord_track` / detected chords).
- Preserve human feel: gentle timing and pitch moves only; never hard-quantize expressive vocals.

## 3. Fast Short-Section Iteration
- Loop a representative 8–16 bar section (typically chorus or drop) and run `measure_mix` before rendering the full song.
- Check true peak (keep below -1.0 dBTP pre-master), vocal clarity, and low-end balance on the short loop first.

## 4. Pre-Flight Check Before Full Bounce
- Verify no track or bus is accidentally left soloed.
- Confirm the export range covers both the intro start and the full outro reverb/delay tail.
- Run the Release Gate / Review scan on the finished bounce and report measured numbers plainly.
