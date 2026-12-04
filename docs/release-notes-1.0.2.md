# HypnoMix 1.0.2

HypnoMix 1.0.2 adds Dubstep Mode to DJ Mode, a one-click start for the Generative AI sidebar and a clearer AI Listener report in HypnoMix Studio. It also tidies the Studio mixer. Installers are for Apple-silicon Macs and Windows: Intel Macs are no longer built, and v1.0.0 stays the last Intel Mac installer.

## Added

- Dubstep Mode inside DJ Mode, played through a new HypnoMix Dubstep effect: a rhythmic wobble filter, a talking growl, grit, a chop, a sidechain pump, a throw delay, a reverb and a soft ceiling, with presets. It keeps the sub bass clean and mono.
- DJ Mode knobs: drag the dots on a knob's arc to set its lowest and highest value, an Auto toggle that is always there, and a Slow-Mo speed for each knob.
- The Generative AI sidebar has presets, which you can save your own of, and a One-Click Auto-Remix button.
- The AI Listener in Studio's Review view shows a summary with separate mix and mastering recommendations.

## Fixed

- Studio mixer: footer buttons no longer spill over when the mixer is narrow, every strip lines up the same way, and the track name sits under the fader.
- The engine pop-up's buttons no longer run off its left edge.

## Changed

- Mac installers are for Apple silicon only. Intel Macs can keep using v1.0.0 or run HypnoMix from source.

## Known limits

- The installers are not code-signed, so the first open needs the same steps as before (see the README's Install section).
- HypnoMix Studio's engine is still 0.4.0 and still Apple-silicon only.
- Dubstep Mode, the DJ knob changes and the AI Listener summary were checked by tests only. They were not judged by ear or tried by hand in HypnoMix Studio before release.
