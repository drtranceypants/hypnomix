# HypnoMix 1.0.1

HypnoMix 1.0.1 is a reliability release on top of 1.0.0. It makes saving safer, so a crash or a full disk cannot leave a half-written set. It brings a sturdier HypnoMix Studio engine (0.4.0), which keeps your unsaved work when it stops by itself. It also fixes problems found by a full review of 1.0.0: scans that crashed, pitch that drifted in rendered clips, and rough edges in the REAPER plug-ins, the Live remote script and the Windows updater. No song data or settings need to change when you update.

## Fixed

- Sets that HypnoMix writes are saved safely. An older file with the same name is kept as `.prev`, and the set you started from is never written over.
- `render` keeps the pitch of looped clips with several warp markers, without Rubber Band too. A clip that still cannot is named in the render report.
- Scans no longer crash with exit 139 when several commands run together. A command that crashes is run once more, and one that hangs is stopped after an hour.
- Studio crash autosave saves for real, and says "Autosaved" only after it has checked the file.
- The Studio CPU meter shows the right percent, with a count of dropouts beside it.
- Studio says why the engine stopped, keeps recovered work marked as unsaved, and never offers the same work twice.
- Studio text prompts work in the Mac app, and Tab switches views only when no field is focused.
- The Entrancer in HypnoMix Studio no longer clicks when its filters, delay or reverb change.
- The app's pages load faster, with clear "stopped" and "restarted" banners.
- REAPER: the Entrancer reverb never adds gain and its output has a soft ceiling at 0 dBFS. Turnaround presets apply only when you move the slider. HypnoMix Main shows integrated loudness and true peak.
- Live: the remote script limits its work per tick, keeps running after an error, and answers the program that asked. Its backups are kept in the HypnoMix folder, not in Live's.
- Windows: if the installer fails, HypnoMix does not open a half-installed app. An offered version that is not newer is refused.

## Added

- DJ Mode has a Wet/Dry level for each knob, with recommended starting values.
- The Studio browser lists External Projects from other DAWs, linked or copied.
- The Studio assistant panel can be resized.
- Wiki articles for the tempo follower and the Live chat device, and the changelog and security notes in the wiki.

## Studio engine 0.4.0 (Apple-silicon Macs only)

- Before the engine stops by itself (device lost, sample-rate change, hung plug-in, error), it writes a recovery copy. Your unsaved work is back when it restarts.
- Autosave also runs during playback.
- A very long track name no longer crashes the engine. A tool that fails answers with an error and does not take the engine down.
- CPU load and the dropout count are shown in the app.
- Looped MPE notes no longer stick or keep old expression when a loop wraps.
- New tools: metronome and count-in, MIDI note add and edit, MIDI controllers, pitch bend and pressure, MIDI file import, session templates, region tools (rename, reverse, slip, consolidate), ripple time insert and delete, plug-in presets, and a map of how plug-ins read per-note expression.
- Moving or switching off the loop while playing no longer leaves stuck or doubled MIDI notes, and notes you are playing live are not cut when the loop wraps.
- Editing a session from the assistant or the app while it plays is safer: every edit now runs on the engine's main thread.
- Audio meters and devices that are removed are not freed while the audio thread may still use them.

## Known limits

- The installers are not code-signed. The first time, your computer says it cannot check who made the app. On macOS 15 and later, click Done, then open System Settings, Privacy & Security, and click Open Anyway. On macOS 12 to 14, right-click the app, choose Open, then Open. On Windows, when "Windows protected your PC" appears, click More info, then Run anyway. If Windows has no Run anyway button, Smart App Control is blocking unsigned installers: use the source install.
- Studio's engine 0.4.0 is for Apple-silicon Macs only. On Intel Macs and Windows, HypnoMix Standalone works with Live, REAPER or another DAW, and Studio comes in a later release.
- On a computer without Rubber Band, clips with several warp markers keep their pitch, but hits can land up to about 15 ms off. Installing Rubber Band avoids this.
- The REAPER plug-in changes (Entrancer reverb and ceiling, Turnaround presets, buffers and time signature, Main loudness and true peak) were checked by tests and numeric models of the same arithmetic. REAPER itself was not run on them.
- The Live remote script changes and the Windows updater changes were checked by tests against stand-ins, with no Live and no Windows machine. None was judged by ear.
