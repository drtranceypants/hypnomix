# HypnoMix 1.0.2

HypnoMix 1.0.2 adds Dubstep Mode to DJ Mode, a one-click start for the Generative AI sidebar and a clearer AI Listener report in HypnoMix Studio. It also tidies the Studio mixer. Installers are for Apple-silicon Macs and Windows: Intel Macs are no longer built, and v1.0.0 stays the last Intel Mac installer.

## Added

- Dubstep Mode was rebuilt: it is off until switched on, defaults to the Bass bus working on bass and drums (vocals untouched), skips muted bass tracks, sits before the mastering plug-in or limiter on the Master, and adds a disperser, a Phrase Morph slider and presets in the style of well-known bass-music artists.
- Arrange: select part of a clip by time and copy, cut or paste over it; a centre handle bends fade curves; Shift + two-finger scroll zooms around the pointer.
- Mixer: an optional Rainbow meter from the fader or meter right-click menu. Right-click the LL button for Ultra Low-Latency, which bypasses heavy plug-ins on every track.
- DJ Mode: choose which instruments the DJ Filter touches. Session view can fill its scenes from the song.
- A new app icon.
- Dubstep Mode inside DJ Mode, played through a new HypnoMix Dubstep effect: a rhythmic wobble filter, a talking growl, grit, a chop, a sidechain pump, a throw delay, a reverb and a soft ceiling, with presets. It keeps the sub bass clean and mono.
- DJ Mode knobs: drag the dots on a knob's arc to set its lowest and highest value, an Auto toggle that is always there, and a Slow-Mo speed for each knob.
- The Generative AI sidebar has presets, which you can save your own of, and a One-Click Auto-Remix button.
- The AI Listener in Studio's Review view shows a summary with separate mix and mastering recommendations.

## Fixed

- The mixer's meter scale lines up with the fader, and strips fill the full height.
- Third-party plug-in windows come to the front when opened.
- Saving clears the unsaved mark reliably, and AI-made tracks always route to the Master.
- Turning DJ Mode or Dubstep Mode off turns off every one of its effects, on the Master and on tracks.
- Studio mixer: footer buttons no longer spill over when the mixer is narrow, every strip lines up the same way, and the track name sits under the fader.
- The engine pop-up's buttons no longer run off its left edge.

## Changed

- Mac installers are for Apple silicon only. Intel Macs can keep using v1.0.0 or run HypnoMix from source.

## Known limits

- The installers are not code-signed, so the first open needs the same steps as before (see the README's Install section).
- HypnoMix Studio's engine is still 0.4.0 and still Apple-silicon only.
- The new features were checked by tests, and Dubstep Mode was tuned by listening in development. None of them was tried by hand in the finished 1.0.2 build before release.
