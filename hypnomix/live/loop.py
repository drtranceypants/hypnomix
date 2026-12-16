#!/usr/bin/env python3
"""Play a section in Live, record it through loopback (BlackHole on Mac, WASAPI loopback on Windows),
measure it, and compare it with your profile and with the previous take of the same section. Live is
controlled through hypnomix live (AbletonOSC), so you don't need the mouse. Without a profile, only
the Δ-vs-previous column shows.

Usage:
  hypnomix loop --bar 33 --bars 16                  # play, record, measure
  hypnomix loop --bar 33 --bars 16 --label vox-2db  # name the take
  hypnomix loop --bar 33 --bars 16 --set "db Lead -2" --set "send Lead A 0.35"
  hypnomix loop --no-play --secs 20                 # just record what's playing
  hypnomix loop --bar 33 --bars 16 --ab "db Lead -2"  # A/B: before vs after one change

Takes go to hypnomix-out/loop/<section>/<n>-<label>.wav plus a .json; the mixer snapshot is saved
alongside them so you can return to any take with `hypnomix live restore`.
Note: the profile holds whole-song medians, so a loud chorus loop will sit above them; the column
comparing with the previous take is the one to watch.
"""
import argparse, json, re, shlex, subprocess, sys, time
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.ears.measure import measure                     # noqa: E402
from hypnomix.session.profile import audio_metrics, saved_ranges  # noqa: E402
from hypnomix.core.paths import out as out_dir                       # noqa: E402

SHOW = [("integrated_lufs", "LUFS", 1), ("true_peak_dbtp", "true peak", 1), ("crest_factor_db", "crest", 1),
        ("short_term_spread_lu", "ST spread", 1), ("band_sub_20_60", "sub", 1), ("band_bass_60_250", "bass", 1),
        ("band_lowmid_250_500", "low-mid", 1), ("band_mid_500_2k", "mid", 1), ("band_highmid_2k_6k", "high-mid", 1),
        ("band_air_6k_20k", "air", 1), ("spectral_centroid_hz", "centroid Hz", 0), ("side_to_mid_db", "side/mid", 1),
        ("lr_corr_below_150hz", "low mono corr", 2)]


def _platform():
    return sys.platform


def _refuse(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


def pick_loopback_device(sd=None, device=None, channels=2, platform=None):
    """Choose the loopback capture device for this platform.

    Returns (device_index, sample_rate, extra_settings). On macOS, picks BlackHole 2ch (or
    `device`) as an input. On Windows, picks the WASAPI loopback input of the default output
    (PortAudio lists each output's loopback as an input named "... [Loopback]"; a plain output
    device cannot be opened for recording). Refuses in one sentence with exit code 2 when no
    loopback device is available.
    """
    if sd is None:
        import sounddevice as sd
    plat = _platform() if platform is None else platform
    devices = list(sd.query_devices())

    if plat.startswith("win"):
        hostapis = list(sd.query_hostapis()) if hasattr(sd, "query_hostapis") else []
        wasapi_apis = {i for i, h in enumerate(hostapis) if "wasapi" in str(h.get("name", "")).lower()}
        extra = sd.WasapiSettings(auto_convert=True) if hasattr(sd, "WasapiSettings") else None
        loopbacks = [i for i, d in enumerate(devices)
                     if d.get("hostapi") in wasapi_apis and "[loopback]" in d["name"].lower()
                     and d.get("max_input_channels", 0) >= channels]

        if device is None:
            defaults = []
            for api_idx in sorted(wasapi_apis):
                out = hostapis[api_idx].get("default_output_device", -1)
                if isinstance(out, int) and 0 <= out < len(devices):
                    defaults.append(devices[out]["name"].lower().strip())
            for name in defaults:             # the exact "<output> [Loopback]" first, so "Speakers" never takes "Speakers (USB)"
                for i in loopbacks:
                    if devices[i]["name"].lower().strip() == name + " [loopback]":
                        return i, int(devices[i]["default_samplerate"]), extra
            for name in defaults:
                for i in loopbacks:
                    if devices[i]["name"].lower().startswith(name):
                        return i, int(devices[i]["default_samplerate"]), extra
            if loopbacks:
                i = loopbacks[0]
                return i, int(devices[i]["default_samplerate"]), extra
            _refuse("No Windows WASAPI loopback input was found, so HypnoMix cannot record what Windows plays "
                    "on this computer; pass --device with a loopback input.")

        q = device.lower()
        for i in loopbacks:
            if q in devices[i]["name"].lower():
                return i, int(devices[i]["default_samplerate"]), extra
        for i, d in enumerate(devices):
            if q in d["name"].lower() and d.get("max_input_channels", 0) >= channels:
                return i, int(d["default_samplerate"]), extra if d.get("hostapi") in wasapi_apis else None
        _refuse(f'No loopback capture input matching "{device}" was found; check your Windows audio settings.')

    if plat == "darwin":
        target = device or "BlackHole 2ch"
        q = target.lower()
        hits = [i for i, d in enumerate(devices) if q in d["name"].lower() and d.get("max_input_channels", 0) >= channels]
        if not hits:
            _refuse(f"No loopback capture device ({target}) was found; install BlackHole 2ch and restart CoreAudio.")
        dev = hits[0]
        return dev, int(devices[dev]["default_samplerate"]), None

    if device:
        q = device.lower()
        hits = [i for i, d in enumerate(devices) if q in d["name"].lower() and d.get("max_input_channels", 0) >= channels]
        if hits:
            dev = hits[0]
            return dev, int(devices[dev]["default_samplerate"]), None
        _refuse(f'No loopback capture device matching "{device}" was found on this system.')
    _refuse("No loopback capture device is configured on this platform; pass --device with a loopback input.")


# How long the recorder waits for the next block of audio before it ends the take. A capture device sends blocks many
# times a second while it runs, so a long gap means it stopped (unplugged, asleep, the computer's audio restarted).
# Before the first block the wait is longer: a Windows loopback input sends nothing until something plays.
START_WAIT_S = 30.0
STALL_S = 10.0


class Recorder:
    """Records a loopback capture straight to a float WAV via PortAudio (BlackHole on Mac, WASAPI loopback on Windows).
    (ffmpeg's avfoundation input dropped ~2 buffers/s at 44.1 kHz, which faked +1 dB true-peak overs.)

    A capture device that stops sending audio (unplugged, the computer's audio restarted) or a disk that fills up ends
    the take with what was recorded: wait() says so and returns, it never waits forever."""
    def __init__(self, secs, out, device=None, channels=2):
        import queue as _q, threading
        import sounddevice as sd
        dev, self.sr, extra = pick_loopback_device(sd, device=device, channels=channels)
        self.n_total, self.n, self.q, self.overflows = int(secs * self.sr), 0, _q.Queue(), 0
        self.stalled, self.error = False, None
        self.f = sf.SoundFile(str(out), "w", self.sr, channels, subtype="FLOAT")
        self.done = threading.Event()

        def cb(indata, frames, t, status):
            if status.input_overflow:
                self.overflows += 1
            self.q.put(indata.copy())

        kwargs = dict(device=dev, channels=channels, samplerate=self.sr, dtype="float32",
                      blocksize=1024, latency="high", callback=cb)
        if extra is not None:
            kwargs["extra_settings"] = extra
        try:
            self.stream = sd.InputStream(**kwargs)
            self.stream.start()
        except BaseException:                            # the device would not open: no empty, numbered take is left
            self.f.close()
            try:
                Path(out).unlink()
            except OSError:
                pass
            raise
        threading.Thread(target=self._write, daemon=True).start()

    def _write(self):
        import queue as _q
        try:
            while self.n < self.n_total:
                try:
                    blk = self.q.get(timeout=STALL_S if self.n else START_WAIT_S)[: self.n_total - self.n]
                except _q.Empty:
                    self.stalled = True
                    break
                self.f.write(blk); self.n += len(blk)
        except Exception as e:                           # the disk filled up, the file went away: the take ends here
            self.error = e
        finally:
            for close in (self.stream.stop, self.stream.close, self.f.close):
                try:
                    close()
                except Exception:
                    pass
            self.done.set()

    def wait(self):
        self.done.wait()
        if self.error is not None:
            print(f"  ! recording stopped early ({self.error}): the take is {self.n / self.sr:.1f} s long", file=sys.stderr)
        elif self.stalled:
            print(f"  ! the capture device stopped sending audio: the take is {self.n / self.sr:.1f} s long, not "
                  f"{self.n_total / self.sr:.1f} s", file=sys.stderr)
        if self.overflows:
            print(f"  ! {self.overflows} input overflows while recording — take may have gaps", file=sys.stderr)


def record(secs, out, device=None, channels=2):
    return Recorder(secs, out, device, channels)


def trim_silence(path, thresh_db=-60):
    y, sr = sf.read(str(path), always_2d=True)
    env = np.abs(y).max(axis=1)
    on = np.flatnonzero(env > 10 ** (thresh_db / 20))
    if not len(on):
        sys.exit(f"{path} is silent: is Live's output set to the Multi-Output Device (speakers + BlackHole)?")
    y = y[on[0]:on[-1] + 1]
    sf.write(str(path), y, sr, subtype="FLOAT")
    return len(y) / sr


UNDO = []   # (track, device, param, raw value before the change) for --revert


def run_cmd(live, cmd):
    """Apply a live.py CLI-style command, e.g. 'db Lead -2', 'send Lead A 0.3', 'param Master Glue Threshold 0.4'."""
    try:
        a = shlex.split(cmd)
    except ValueError as e:                              # an unclosed quote
        sys.exit(f"change {cmd!r}: {e}")
    if not a:
        sys.exit("an empty change was given (use db/nudge/send/pan/mute/solo/param/paramd)")
    op, args = a[0], a[1:]
    f = {"db": lambda t, v: live.set_db(t, float(v)), "nudge": lambda t, v: live.nudge_db(t, float(v)),
         "send": lambda t, r, v: live.set_send(t, r, float(v)), "pan": lambda t, v: live.set_pan(t, float(v)),
         "mute": lambda t, v: live.mute(t, int(v)), "solo": lambda t, v: live.solo(t, int(v)),
         "param": lambda t, d, p, v: live.set_param(t, d, p, float(v)),
         "paramd": lambda t, d, p, v: live.set_param_display(t, d, p, float(v))}.get(op)
    if not f:
        sys.exit(f"unknown change {cmd!r} (use db/nudge/send/pan/mute/solo/param/paramd)")
    need = {"db": 2, "nudge": 2, "send": 3, "pan": 2, "mute": 2, "solo": 2, "param": 4, "paramd": 4}[op]
    if len(args) != need or (op in ("mute", "solo") and args[1] not in ("0", "1")):
        sys.exit(f"change {cmd!r}: expected {op} with {need} arguments (mute/solo: TRACK 0|1); refusing to guess")
    try:
        value = float(args[-1])
    except ValueError:
        value = float("nan")
    if value != value or value in (float("inf"), float("-inf")):
        sys.exit(f"change {cmd!r}: {args[-1]!r} is not a number; refusing to guess")
    if op in ("param", "paramd"):                        # after the checks: what --revert puts back
        t, d, p = args[:3]
        UNDO.append((t, d, p, live.get_param(t, d, p)[0]))
    r = f(*args)
    print(f"  ✓ {cmd}" + (f"  → {r}" if r is not None else ""))


def _take_no(path):
    """The number a take's file name starts with (0 when it has none)."""
    m = re.match(r"\d+", Path(path).name)
    return int(m.group()) if m else 0


def take(live, a, folder, label):
    from hypnomix.reaper.mixer import file_label                 # no folders, nothing Windows refuses
    n = max([_take_no(f) for f in folder.glob("[0-9]*-*.wav")] or [0]) + 1   # also past take 99
    wav = folder / f"{n:02d}-{file_label(label)}.wav"           # the .json keeps the label as typed
    if a.no_play:
        secs = a.secs
        rec = record(secs, wav, a.device, a.channels)
        rec.wait()
    else:
        if live.is_playing():
            live.stop(); time.sleep(0.3)
        bpb, tempo = live.beats_per_bar(), live.tempo()
        spb = 60 / tempo
        secs = a.bars * bpb * spb
        pre = 1 if a.bar > 1 else 0                              # one bar of pre-roll hides the jump
        rec = record(secs + (pre * bpb + 2) * spb + 1.5, wav, a.device, a.channels)
        time.sleep(0.3)                                          # let the stream settle
        try:
            if not getattr(live, '_warmed', False):     # first playback after a burst of edits often glitches
                live.play_from(a.bar - pre); time.sleep(1.5); live.stop(); time.sleep(0.3); live._warmed = True
            pos = live.play_from(a.bar - pre)
            target = (a.bar - 1) * bpb
            # audio starts when playback starts; the section starts this many seconds later
            # (t_started is None when Live was already playing when asked: then the audio started with the recording)
            head = (live.t_pos - (live.t_started or live.t_pos)) + (target - pos) * spb
            rec.wait()
        finally:                                         # also after Ctrl-C or a Live that stopped answering:
            try:                                         # never left playing
                live.stop()
            except Exception:
                pass
    if not a.no_play:
        y, sr = sf.read(str(wav), always_2d=True)
        on = np.flatnonzero(np.abs(y).max(axis=1) > 10 ** (-60 / 20))
        if not len(on):
            sys.exit(f"{wav} is silent: is Live's output set to the Multi-Output Device?")
        i0 = max(0, on[0] + int(round(head * sr)))               # never a negative index: that would cut from the END of the file
        y = y[i0:i0 + int(round(secs * sr))]
        sf.write(str(wav), y, sr, subtype="FLOAT")
        dur = len(y) / sr
    else:
        dur = trim_silence(wav)
    m = audio_metrics(measure(wav))
    meta = {"label": label, "bar": a.bar, "bars": a.bars, "secs": round(dur, 2), "metrics": m}
    if live:
        try:
            meta["mix"] = live.snapshot()
        except Exception as e:                                  # snapshot is a bonus, never fatal
            meta["mix_error"] = str(e)
    from hypnomix.core import atomic
    atomic.write_text(wav.with_suffix(".json"), json.dumps(meta, indent=1), backup=False)   # whole or not at all:
    return wav, m                                        # the next take and `live restore` read it back


def report(m, prev, prof, title):
    print(f"\n{title}")
    print(f"  {'metric':<14}{'now':>9}{'Δ prev':>9}   {'profile p25…p75':<18}")
    for k, name, dp in SHOW:
        v = m.get(k)
        if v is None:
            continue
        r = prof.get(k)
        flag = ""
        if r and r.get("p25") is not None:
            flag = "  ▲ high" if v > r["p75"] else "  ▼ low" if v < r["p25"] else ""
            rng = f"{r['p25']:.{dp}f} … {r['p75']:.{dp}f}"
        else:
            rng = ""
        d = f"{v - prev[k]:+.{dp}f}" if prev and prev.get(k) is not None else ""
        print(f"  {name:<14}{v:>9.{dp}f}{d:>9}   {rng:<18}{flag}")


def main():
    ap = argparse.ArgumentParser(prog="hypnomix loop", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bar", type=int, default=1)
    ap.add_argument("--bars", type=int, default=8)
    ap.add_argument("--label", default="take")
    ap.add_argument("--set", action="append", default=[], help="change to apply before the take (repeatable)")
    ap.add_argument("--ab", action="append", default=[], help="A/B: take as-is, apply these changes, take again")
    ap.add_argument("--revert", action="store_true", help="with --ab: put the mix back after the B take")
    ap.add_argument("--no-play", action="store_true", help="don't drive Live, just record --secs")
    ap.add_argument("--secs", type=float, default=20)
    ap.add_argument("--device", default=None,
                    help="capture device name (default: BlackHole 2ch on Mac, default WASAPI output on Windows)")
    ap.add_argument("--channels", type=int, default=2)
    if len(sys.argv) <= 1:           # no arguments: show the usage instead of connecting to Live and playing bar 1
        ap.print_help()
        sys.exit(2)
    a = ap.parse_args()
    if a.bar < 1 or a.bars < 1:
        sys.exit("--bar and --bars start at 1")
    if a.no_play and not a.secs > 0:
        sys.exit("--secs must be more than 0")
    if a.channels < 1:
        sys.exit("--channels must be 1 or more")

    if a.ab and a.no_play:
        sys.exit("--ab needs Live (drop --no-play)")
    live = None
    if not a.no_play:
        from hypnomix.live.osc import Live
        live = Live()
        if not live.ping():
            sys.exit("Live isn't answering (AbletonOSC). Run: hypnomix doctor")
    section = "live-input" if a.no_play else f"bars{a.bar:03d}-{a.bar + a.bars - 1:03d}"
    folder = out_dir("loop", section)
    prof = saved_ranges()
    prev_json = sorted(folder.glob("*.json"), key=lambda f: (_take_no(f), f.name))   # take 100 comes after take 99
    prev = None
    if prev_json:
        try:                             # a take file cut short (a crash, a full disk) is no previous take, not a crash now
            prev = json.loads(prev_json[-1].read_text(encoding="utf-8")).get("metrics")
        except (OSError, ValueError, AttributeError):
            prev = None
        if not isinstance(prev, dict):
            prev = None

    for c in a.set:
        run_cmd(live, c)
    UNDO.clear()                     # --revert only undoes the --ab changes

    if a.ab:
        before = live.snapshot()
        wa, ma = take(live, a, folder, f"{a.label}-A")
        report(ma, prev, prof, f"A  TAKE {wa}")

        def revert():
            live.restore(before)
            for t, d, p, v in reversed(UNDO):
                live.set_param(t, d, p, v)
            live.reenable_automation()

        try:
            for c in a.ab:
                run_cmd(live, c)
            wb, mb = take(live, a, folder, f"{a.label}-B")
        except BaseException:                            # a change that failed, a silent B take, Ctrl-C: with --revert
            if a.revert:                                 # the mix still goes back to A
                try:
                    revert()
                    print("\n  the B take did not finish; the mix was put back to A", file=sys.stderr)
                except Exception:
                    print("\n  ! the B take did not finish and the mix could not be put back to A", file=sys.stderr)
            raise
        report(mb, ma, prof, f"B  TAKE {wb}   (Δ = B − A)")
        if a.revert:
            revert()
            print(f"\n  mix reverted to A ({len(UNDO)} device settings restored, automation re-enabled)")
    else:
        w, m = take(live, a, folder, a.label)
        report(m, prev, prof, f"TAKE {w}" + ("   (Δ vs previous take)" if prev else ""))
    if live:
        live.close()


if __name__ == "__main__":
    main()
