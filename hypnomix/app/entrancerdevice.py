#!/usr/bin/env python3
"""Make the HypnoMix Entrancer device: hypnotic filter, space wash, tempo delay, phaser, width, pump and warmth, live in Ableton Live.

  hypnomix entrancerdevice                 write "HypnoMix Entrancer.amxd" into your Live User Library
  hypnomix entrancerdevice --out FOLDER    write it somewhere else

Drag "HypnoMix Entrancer" (User Library -> Presets -> Audio Effects -> Max Audio Effect) onto a group bus or
master track. Parameters match `hypnomix/session/entrancer_fx.py`:

  Filter       bipolar DJ filter (-1.0 warm LP <- 0.0 bypass -> +1.0 airy HP)
  Reverb       lush 4-comb diffuse space reverb wash (0..100%)
  Delay mode   Ping-Pong, Tape, or Dub
  Delay div    tempo-synced delay division: 1/8, 3/16, or 1/4
  Delay        tempo-synced delay send level (0..100%)
  Phaser       slow tempo-synced 2-stage allpass phaser (0..100%)
  Width        slow M/S stereo width breathing (0..100%)
  Pump         1/4-note trance sidechain pump on the reverb + delay sends (0..100%)
  Warmth       unity-gain soft saturation that rounds peaks without boosting quiet material (0..100%)
  Washout      one-knob DJ transition macro: lifts HP filter, swells reverb & delay, fades dry past 50% (0..100%)
  Keep Lows    splits bass below 120 Hz around the processor so kick and sub stay solid (on/off)
  Mix          overall dry/wet blend (0..100%)

Fixed internals (exposed in the REAPER JSFX and HypnoMix Studio Lua ports, fixed here to keep the Live bar compact):
  - Trance Amount = 1.0 (each effect's dial controls its own depth directly)
  - Filter Resonance = 0.25, Filter Drift = 0 (automate Filter in Live for multi-bar sweeps)
  - Reverb Size = 0.7 (swells up to 0.95 with Washout)
  - Delay Feedback = 0.45 (swells up to 0.70 with Washout)

Differences from offline Python (`hypnomix/session/entrancer_fx.py`):
  - Real-time `gen~` runs sample-by-sample IIR filters (2-pole Butterworth 120 Hz low-keep, TPT SVF bipolar
    filter, 1-pole damping) and circular `Data` delay/comb buffers instead of offline FFT impulse convolution
    and block-vectorized loops.
  - Tempo and beat phase come live from Ableton's transport via `phasor~ 4n @lock 1` and `plugsync~` rather
    than a fixed `--bpm` / `--downbeat` argument.
  - Section presets and offline automation curves (`--preset`, `--sections-json`) are replaced by Live's
    native parameter automation with 20 ms one-pole smoothing inside `gen~`.
"""
import argparse, os, sys
from pathlib import Path

from hypnomix.app import device as D

DEVICE_NAME = "HypnoMix Entrancer"
OLD_DEVICE_NAME = None
DEVICE_NAMES = (DEVICE_NAME,)
DEVICE_FILE = f"{DEVICE_NAME}.amxd"
OLD_DEVICE_FILE = None

W, H = 560, 169

# ------------------------------------------------------------------------------------------------ gen~ engine
# Real-time twin of hypnomix/session/entrancer_fx.py.
GEN = r"""
Param filter_pos(0, min=-1, max=1);
Param reverb_mix(0.2, min=0, max=1);
Param delay_mode(0, min=0, max=2);
Param delay_div(3, min=2, max=4);
Param delay_mix(0.15, min=0, max=1);
Param phaser_mix(0.1, min=0, max=1);
Param width_mod(0.15, min=0, max=1);
Param pump_depth(0, min=0, max=1);
Param warmth(0, min=0, max=1);
Param washout(0, min=0, max=1);
Param keep_lows(1, min=0, max=1);
Param wet(1, min=0, max=1);
Param playing(0);

// Delay line (up to ~5.9s at 44.1k, ~2.7s at 96k) and 4-comb reverb buffers
Data dbuf(262144, 2);
Data cbuf1(8192, 2);
Data cbuf2(8192, 2);
Data cbuf3(8192, 2);
Data cbuf4(8192, 2);

// Transport & LFO phase
History ph_prev(0), spb(22050), ph_lfo(0), w_lfo(0);
// Smoothed parameters (20 ms one-pole)
History s_fpos(0), s_rmix(0.2), s_dmix(0.15), s_pmix(0.1), s_wmod(0.15), s_pdep(0), s_warm(0), s_wash(0), s_wet(1);
// Keep-lows 120 Hz 2-pole Butterworth state
History lx1(0), lx2(0), ly1(0), ly2(0), rx1(0), rx2(0), ry1(0), ry2(0);
// Bipolar TPT SVF state
History ic1_l(0), ic2_l(0), ic1_r(0), ic2_r(0);
// 2-stage allpass phaser state
History ap1_l(0), ap2_l(0), ap1_r(0), ap2_r(0);
// Reverb comb write indices and 1-pole damping state
History ci1(0), ci2(0), ci3(0), ci4(0), rlp_l(0), rlp_r(0);
// Delay write index and 1-pole LP state
History didx(0), dlp_l(0), dlp_r(0);

DBUFN = 262144;
CBUFN = 8192;

// --- transport: beat phase from phasor~ 4n @lock 1 (in3)
ph = in3;
d = ph - ph_prev;
if (d < -0.5) d = d + 1;
ph_prev = ph;
if (d > 0.000001 && d < 0.01) spb = spb + (1 / d - spb) * 0.002;
stp = spb / 4;
bar_samp = max(spb * 4, samplerate * 0.5);

// --- 20 ms one-pole parameter smoothing
sm = 1 - exp(-1 / max(0.02 * samplerate, 1));
s_fpos = s_fpos + (filter_pos - s_fpos) * sm;
s_rmix = s_rmix + (reverb_mix - s_rmix) * sm;
s_dmix = s_dmix + (delay_mix - s_dmix) * sm;
s_pmix = s_pmix + (phaser_mix - s_pmix) * sm;
s_wmod = s_wmod + (width_mod - s_wmod) * sm;
s_pdep = s_pdep + (pump_depth - s_pdep) * sm;
s_warm = s_warm + (warmth - s_warm) * sm;
s_wash = s_wash + (washout - s_wash) * sm;
s_wet  = s_wet  + (wet - s_wet) * sm;

// --- idle bypass: bit-identical dry when wet == 0 or all FX are at rest
idle = (s_wet <= 0.000001) || (
    abs(s_fpos) < 0.0001 && s_rmix < 0.0001 && s_dmix < 0.0001 &&
    s_pmix < 0.0001 && s_wmod < 0.0001 && s_pdep < 0.0001 && s_warm < 0.0001 &&
    s_wash < 0.0001
);

if (idle) {
    out1 = in1;
    out2 = in2;
} else {
    // --- keep lows: 2-pole Butterworth LP at 120 Hz
    w0 = 2 * pi * 120 / samplerate;
    cs = cos(w0);
    al = sin(w0) / (2 * 0.70710678);
    a0 = 1 + al;
    b0 = (1 - cs) / 2 / a0;
    b1 = (1 - cs) / a0;
    a1 = -2 * cs / a0;
    a2 = (1 - al) / a0;
    lol = b0 * in1 + b1 * lx1 + b0 * lx2 - a1 * ly1 - a2 * ly2;
    lx2 = lx1; lx1 = in1; ly2 = ly1; ly1 = lol;
    lor = b0 * in2 + b1 * rx1 + b0 * rx2 - a1 * ry1 - a2 * ry2;
    rx2 = rx1; rx1 = in2; ry2 = ry1; ry1 = lor;
    if (keep_lows < 0.5) {
        lol = 0;
        lor = 0;
    }
    hil = in1 - lol;
    hir = in2 - lor;

    // --- DJ Bipolar TPT SVF Filter (pos in [-1, 1], res=0.25, + washout HP lift)
    eff_fpos = clamp(s_fpos + 0.65 * s_wash, -1, 1);
    pl = hil;
    pr = hir;
    if (abs(eff_fpos) >= 0.0001) {
        Q = 0.707 + 2.2 * 0.25;
        kf = 1 / Q;
        fc = 25 * pow(3500 / 25, max(0, eff_fpos));
        if (eff_fpos < 0) fc = 18000 * pow(180 / 18000, -eff_fpos);
        fc = min(fc, 0.45 * samplerate);
        gf = tan(pi * fc / samplerate);
        a1f = 1 / (1 + gf * (gf + kf));
        a2f = gf * a1f;
        a3f = gf * a2f;

        v3l = hil - ic2_l;
        v1l = a1f * ic1_l + a2f * v3l;
        v2l = ic2_l + a2f * ic1_l + a3f * v3l;
        ic1_l = 2 * v1l - ic1_l;
        ic2_l = 2 * v2l - ic2_l;
        fl = v2l;
        if (eff_fpos > 0) fl = hil - kf * v1l - v2l;

        v3r = hir - ic2_r;
        v1r = a1f * ic1_r + a2f * v3r;
        v2r = ic2_r + a2f * ic1_r + a3f * v3r;
        ic1_r = 2 * v1r - ic1_r;
        ic2_r = 2 * v2r - ic2_r;
        fr = v2r;
        if (eff_fpos > 0) fr = hir - kf * v1r - v2r;

        fw = clamp(abs(eff_fpos) / 0.05, 0, 1);
        pl = hil * (1 - fw) + fl * fw;
        pr = hir * (1 - fw) + fr * fw;
    }

    // --- Slow 2-stage allpass phaser (8-bar cycle, 300..2400 Hz)
    ph_lfo = (ph_lfo + 1 / max(8 * bar_samp, 1)) % 1;
    if (s_pmix > 0.0001) {
        pfc = 300 * pow(2400 / 300, 0.5 + 0.5 * sin(2 * pi * ph_lfo));
        tp = tan(pi * min(pfc, 0.45 * samplerate) / samplerate);
        ap = (tp - 1) / (tp + 1);

        y1l = ap * pl + ap1_l; ap1_l = pl - ap * y1l;
        y2l = ap * y1l + ap2_l; ap2_l = y1l - ap * y2l;
        y1r = ap * pr + ap1_r; ap1_r = pr - ap * y1r;
        y2r = ap * y1r + ap2_r; ap2_r = y1r - ap * y2r;

        pl = pl * (1 - s_pmix) + 0.5 * (pl + y2l) * s_pmix;
        pr = pr * (1 - s_pmix) + 0.5 * (pr + y2r) * s_pmix;
    }

    // --- Stereo width breathing (16-bar M/S modulation)
    w_lfo = (w_lfo + 1 / max(16 * bar_samp, 1)) % 1;
    if (s_wmod > 0.0001) {
        sg = 1 + 0.65 * s_wmod * (0.5 + 0.5 * sin(2 * pi * w_lfo));
        mid = 0.5 * (pl + pr);
        side = 0.5 * (pl - pr) * sg;
        pl = mid + side;
        pr = mid - side;
    }

    // --- Lush 4-comb space reverb wash (base size=0.7, swells with washout)
    eff_rmix = min(1, s_rmix + 0.75 * s_wash);
    eff_rsize = clamp(0.7 + 0.25 * s_wash, 0.1, 1);
    rv_l = 0; rv_r = 0;
    if (eff_rmix > 0.0001) {
        rscale = 0.7 + 0.6 * eff_rsize;
        rfb = 0.62 + 0.24 * eff_rsize;
        d1 = clamp(floor(0.0313 * samplerate * rscale + 0.5), 32, CBUFN - 2);
        d2 = clamp(floor(0.0397 * samplerate * rscale + 0.5), 32, CBUFN - 2);
        d3 = clamp(floor(0.0479 * samplerate * rscale + 0.5), 32, CBUFN - 2);
        d4 = clamp(floor(0.0581 * samplerate * rscale + 0.5), 32, CBUFN - 2);

        c1l = peek(cbuf1, (ci1 - d1 + CBUFN) % CBUFN, 0); c1r = peek(cbuf1, (ci1 - d1 + CBUFN) % CBUFN, 1);
        poke(cbuf1, pl + rfb * c1l, ci1, 0); poke(cbuf1, pr + rfb * c1r, ci1, 1);
        ci1 = (ci1 + 1) % CBUFN;

        c2l = peek(cbuf2, (ci2 - d2 + CBUFN) % CBUFN, 0); c2r = peek(cbuf2, (ci2 - d2 + CBUFN) % CBUFN, 1);
        poke(cbuf2, pl + rfb * c2l, ci2, 0); poke(cbuf2, pr + rfb * c2r, ci2, 1);
        ci2 = (ci2 + 1) % CBUFN;

        c3l = peek(cbuf3, (ci3 - d3 + CBUFN) % CBUFN, 0); c3r = peek(cbuf3, (ci3 - d3 + CBUFN) % CBUFN, 1);
        poke(cbuf3, pl + rfb * c3l, ci3, 0); poke(cbuf3, pr + rfb * c3r, ci3, 1);
        ci3 = (ci3 + 1) % CBUFN;

        c4l = peek(cbuf4, (ci4 - d4 + CBUFN) % CBUFN, 0); c4r = peek(cbuf4, (ci4 - d4 + CBUFN) % CBUFN, 1);
        poke(cbuf4, pl + rfb * c4l, ci4, 0); poke(cbuf4, pr + rfb * c4r, ci4, 1);
        ci4 = (ci4 + 1) % CBUFN;

        // Stereo decorrelation on combs 2 & 4
        acc_l = 0.25 * (c1l + c2r + c3l + c4r);
        acc_r = 0.25 * (c1r + c2l + c3r + c4l);

        // 1-pole LP damping at 4.5 kHz
        ral = 1 - exp(-2 * pi * 4500 / samplerate);
        rlp_l = rlp_l + (acc_l - rlp_l) * ral;
        rlp_r = rlp_r + (acc_r - rlp_r) * ral;
        if (abs(rlp_l) < 1e-30) rlp_l = 0;
        if (abs(rlp_r) < 1e-30) rlp_r = 0;
        rv_l = rlp_l * eff_rmix;
        rv_r = rlp_r * eff_rmix;
    }

    // --- Tempo-synced delay (pingpong=0, tape=1, dub=2; div in 16ths: 2, 3, 4)
    eff_dmix = min(1, s_dmix + 0.55 * s_wash);
    dl_l = 0; dl_r = 0;
    if (eff_dmix > 0.0001) {
        dt = clamp(delay_div * stp, 32, DBUFN - 2);
        dfb = min(0.85, 0.45 + 0.25 * s_wash);
        rd_l = peek(dbuf, didx - dt, 0, interp="linear", boundmode="wrap");
        rd_r = peek(dbuf, didx - dt, 1, interp="linear", boundmode="wrap");
        dmode = floor(delay_mode + 0.5);
        lp_hz = 5500;
        if (dmode == 1) lp_hz = 3400;
        else if (dmode == 2) lp_hz = 2600;
        dal = 1 - exp(-2 * pi * lp_hz / samplerate);
        out_dl = 0;
        out_dr = 0;
        if (dmode == 0) {
            mono_in = 0.5 * (pl + pr);
            poke(dbuf, mono_in + dfb * rd_r, didx, 0);
            poke(dbuf, dfb * rd_l, didx, 1);
            out_dl = rd_l;
            out_dr = rd_r;
        } else {
            wl = tanh((pl + dfb * rd_l) * 1.15) / 1.15;
            wr = tanh((pr + dfb * rd_r) * 1.15) / 1.15;
            poke(dbuf, wl, didx, 0);
            poke(dbuf, wr, didx, 1);
            out_dl = tanh(rd_l * 1.15) / 1.15;
            out_dr = tanh(rd_r * 1.15) / 1.15;
        }
        dlp_l = dlp_l + (out_dl - dlp_l) * dal;
        dlp_r = dlp_r + (out_dr - dlp_r) * dal;
        if (abs(dlp_l) < 1e-30) dlp_l = 0;
        if (abs(dlp_r) < 1e-30) dlp_r = 0;
        dl_l = dlp_l * eff_dmix;
        dl_r = dlp_r * eff_dmix;
        didx = (didx + 1) % DBUFN;
    }

    // --- 1/4-note trance pump on parallel sends + washout dry fade-out past 0.5
    pump = 1;
    if (s_pdep > 0.0001) {
        pump = (1 - s_pdep) + s_pdep * pow(clamp(ph, 0, 1), 0.65);
    }
    dry_gain = 1;
    if (s_wash > 0.5) {
        dry_gain = max(0, 1 - (s_wash - 0.5) * 2);
    }
    pl = pl * dry_gain + (rv_l + dl_l) * pump;
    pr = pr * dry_gain + (rv_r + dl_r) * pump;
    lo_l_out = lol * dry_gain;
    lo_r_out = lor * dry_gain;

    // --- Warmth: unity-gain soft saturation
    if (s_warm > 0.0001) {
        drv = 1 + 1.5 * s_warm;
        pl = tanh(pl * drv) / drv;
        pr = tanh(pr * drv) / drv;
    }

    // --- Recombine lows + wet/dry mix + denormal flush
    ol = in1 * (1 - s_wet) + (lo_l_out + pl) * s_wet;
    orr = in2 * (1 - s_wet) + (lo_r_out + pr) * s_wet;
    if (abs(ol) < 1e-30) ol = 0;
    if (abs(orr) < 1e-30) orr = 0;
    out1 = ol;
    out2 = orr;
}
"""

SEL = "live.thisdevice"


def gen_code():
    return GEN


def _p(name, short, typ, lo, hi, init, enum=None, unit=None):
    v = {"parameter_longname": name, "parameter_shortname": short, "parameter_type": typ, "parameter_mmin": lo,
         "parameter_mmax": hi, "parameter_initial_enable": 1, "parameter_initial": [init]}
    if enum:
        v["parameter_enum"] = enum
    if unit is not None:
        v["parameter_unitstyle"] = unit
    return {"valueof": v}


def controls():
    """(gen~ param, live.* box fields, value map to send) for every control, in presentation order."""
    c = []
    def add(param, cls, label, rect, sat, mapping=None, **kw):
        c.append(dict(param=param, cls=cls, label=label, rect=rect, sat=sat, mapping=mapping, kw=kw))
    y1, y2 = 16.0, 92.0
    # Row 1: Filter, Reverb, Delay mode, Delay div, Delay mix, Washout
    add("filter_pos", "live.dial", "Filter", [16, y1, 56, 48], _p("Filter", "Filter", 0, -1.0, 1.0, 0.0, unit=1), None)
    add("reverb_mix", "live.dial", "Reverb", [92, y1, 56, 48], _p("Reverb", "Reverb", 0, 0.0, 100.0, 20.0, unit=5), "pct")
    add("delay_mode", "live.menu", "Delay Mode", [176, y1 + 16, 84, 15],
        _p("Delay Mode", "Dly Mode", 2, 0, 2, 0, ["Ping-Pong", "Tape", "Dub"]), "0 1 2")
    add("delay_div", "live.menu", "Delay Div", [276, y1 + 16, 62, 15],
        _p("Delay Div", "Dly Div", 2, 0, 2, 1, ["1/8", "3/16", "1/4"]), "2 3 4")
    add("delay_mix", "live.dial", "Delay", [360, y1, 56, 48], _p("Delay", "Delay", 0, 0.0, 100.0, 15.0, unit=5), "pct")
    add("washout", "live.dial", "Washout", [444, y1, 56, 48], _p("Washout", "Washout", 0, 0.0, 100.0, 0.0, unit=5), "pct")
    add("drop", "live.text", "Drop", [506, y1 + 16, 46, 15],
        _p("Drop", "Drop", 2, 0, 1, 0, ["off", "on"]), "drop", mode=0, text="Drop", texton="Drop")
    # Row 2: Phaser, Width, Pump, Warmth, Mix, Keep Lows
    add("phaser_mix", "live.dial", "Phaser", [16, y2, 56, 48], _p("Phaser", "Phaser", 0, 0.0, 100.0, 10.0, unit=5), "pct")
    add("width_mod", "live.dial", "Width", [92, y2, 56, 48], _p("Width", "Width", 0, 0.0, 100.0, 15.0, unit=5), "pct")
    add("pump_depth", "live.dial", "Pump", [176, y2, 56, 48], _p("Pump", "Pump", 0, 0.0, 100.0, 0.0, unit=5), "pct")
    add("warmth", "live.dial", "Warmth", [268, y2, 56, 48], _p("Warmth", "Warmth", 0, 0.0, 100.0, 0.0, unit=5), "pct")
    add("wet", "live.dial", "Mix", [360, y2, 56, 48], _p("Mix", "Mix", 0, 0.0, 100.0, 100.0, unit=5), "pct")
    add("keep_lows", "live.text", "Keep Lows", [444, y2 + 16, 66, 15],
        _p("Keep Lows", "Lows", 2, 0, 1, 1, ["off", "on"]), None, mode=1, text="Lows", texton="Keep Lows")
    return c


def build_patch(patch):
    p = patch["patcher"]
    keep = [b for b in p["boxes"] if b["box"].get("text") in ("plugin~", "plugout~") or b["box"].get("text") == "Device vertical limit"]
    ids = {b["box"]["text"]: b["box"]["id"] for b in keep if b["box"].get("text") in ("plugin~", "plugout~")}
    lines = []

    def box(i, text, rect, nin, outs, **kw):
        return {"box": dict({"id": i, "maxclass": "newobj", "numinlets": nin, "numoutlets": len(outs), "outlettype": outs,
                             "patching_rect": rect, "text": text}, **kw)}

    def line(a, ao, b, bi=0):
        lines.append({"patchline": {"source": [a, ao], "destination": [b, bi]}})

    gen_patcher = {"fileversion": 1, "appversion": p.get("appversion", {}), "classnamespace": "dsp.gen",
                   "rect": [100.0, 100.0, 700.0, 600.0], "boxes": [
                       {"box": {"id": "g-code", "maxclass": "codebox", "code": gen_code(), "fontface": 0, "fontname": "<Monospaced>",
                                "fontsize": 12.0, "numinlets": 3, "numoutlets": 2, "outlettype": ["", ""],
                                "patching_rect": [20.0, 60.0, 600.0, 440.0]}},
                       box("g-in1", "in 1", [20.0, 20.0, 28.0, 22.0], 0, [""]),
                       box("g-in2", "in 2", [120.0, 20.0, 28.0, 22.0], 0, [""]),
                       box("g-in3", "in 3", [220.0, 20.0, 28.0, 22.0], 0, [""]),
                       box("g-out1", "out 1", [20.0, 520.0, 35.0, 22.0], 1, []),
                       box("g-out2", "out 2", [120.0, 520.0, 35.0, 22.0], 1, [])],
                   "lines": [{"patchline": {"source": [f"g-in{i}", 0], "destination": ["g-code", i - 1]}} for i in range(1, 4)] +
                            [{"patchline": {"source": ["g-code", i - 1], "destination": [f"g-out{i}", 0]}} for i in range(1, 3)]}

    boxes = list(keep)
    boxes.append(box("e-gen", "gen~", [20.0, 300.0, 120.0, 22.0], 3, ["signal", "signal"], patcher=gen_patcher))
    boxes.append(box("e-ph", "phasor~ 4n @lock 1", [160.0, 230.0, 112.0, 22.0], 2, ["signal"]))
    boxes.append(box("e-dev", SEL, [300.0, 20.0, 83.0, 22.0], 1, ["bang", "int", "int"]))
    boxes.append(box("e-metro", "qmetro 10 @active 1", [300.0, 50.0, 120.0, 22.0], 2, ["bang"]))
    boxes.append(box("e-sync", "plugsync~", [300.0, 80.0, 120.0, 22.0], 1, ["int", "int", "int", "float", "list", "float", "float", "int", "int"]))
    boxes.append(box("e-pp", "prepend playing", [300.0, 110.0, 100.0, 22.0], 1, [""]))

    plugin, plugout = ids["plugin~"], ids["plugout~"]
    line(plugin, 0, "e-gen", 0); line(plugin, 1, "e-gen", 1)
    line("e-ph", 0, "e-gen", 2)
    line("e-gen", 0, plugout, 0); line("e-gen", 1, plugout, 1)
    line("e-dev", 0, "e-metro", 0)
    line("e-metro", 0, "e-sync", 0)
    line("e-sync", 0, "e-pp", 0); line("e-pp", 0, "e-gen", 0)

    # Title label in presentation
    boxes.append({"box": {"id": "e-title", "maxclass": "live.comment", "text": DEVICE_NAME, "numinlets": 1, "numoutlets": 0,
                          "fontsize": 10.0, "patching_rect": [450.0, 20.0, 120.0, 18.0], "presentation": 1,
                          "presentation_rect": [436.0, 146.0, 118.0, 18.0]}})

    # Controls: live.* -> (value map) -> prepend <param> -> gen~
    for n, c in enumerate(controls()):
        bid, x = f"c-{c['param']}", 560.0 + (n % 6) * 150
        yy = 20.0 + (n // 6) * 140
        b = {"id": bid, "maxclass": c["cls"], "numinlets": 1, "numoutlets": 2, "outlettype": ["", ""], "parameter_enable": 1,
             "patching_rect": [x, yy, c["rect"][2], c["rect"][3]], "presentation": 1, "presentation_rect": [float(v) for v in c["rect"]],
             "saved_attribute_attributes": c["sat"], "varname": c["sat"]["valueof"]["parameter_longname"]}
        if c["cls"] == "live.dial":
            b.update(numoutlets=2, outlettype=["", "float"])
        if c["cls"] in ("live.menu", "live.tab"):
            b.update(numoutlets=3, outlettype=["", "", "float"])
        b.update(c["kw"])
        boxes.append({"box": b})

        m = c["mapping"]
        if m != "drop":
            src = bid
            if m == "pct":
                boxes.append(box(bid + "-m", "/ 100.", [x, yy + 60, 40.0, 22.0], 2, ["float"]))
                line(src, 0, bid + "-m", 0)
                src = bid + "-m"
            elif m:
                vals = m.split()
                boxes.append(box(bid + "-m", f"sel {' '.join(str(i) for i in range(len(vals)))}", [x, yy + 30, 80.0, 22.0],
                                 1, ["bang"] * len(vals) + [""]))
                line(src, 0, bid + "-m", 0)
                for i, val in enumerate(vals):
                    boxes.append({"box": {"id": f"{bid}-v{i}", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""],
                                          "patching_rect": [x + 30 * i, yy + 60, 28.0, 22.0], "text": val}})
                    line(bid + "-m", i, f"{bid}-v{i}", 0)
                src = None

            boxes.append(box(bid + "-p", f"prepend {c['param']}", [x, yy + 90, 110.0, 22.0], 1, [""]))
            if src:
                line(src, 0, bid + "-p", 0)
            else:
                for i in range(len(m.split())):
                    line(f"{bid}-v{i}", 0, bid + "-p", 0)
            line(bid + "-p", 0, "e-gen", 0)

        if c["cls"] != "live.dial":
            boxes.append({"box": {"id": bid + "-lab", "maxclass": "live.comment", "text": c["label"], "numinlets": 1, "numoutlets": 0,
                                  "fontsize": 9.0, "patching_rect": [x, yy - 16, float(c["rect"][2]), 13.0], "presentation": 1,
                                  "presentation_rect": [float(c["rect"][0]), float(c["rect"][1]) - 14.0, float(c["rect"][2]), 13.0]}})

    # Drop button wiring: resets c-washout live.dial to 0 immediately when stopped, or on the next bar downbeat while playing.
    dx, dy = 200.0, 380.0
    boxes.append(box("d-trig", "route bang", [dx, dy, 68.0, 22.0], 1, ["", ""]))
    boxes.append(box("d-trig-one", "sel 1", [dx + 38.0, dy + 28.0, 36.0, 22.0], 2, ["bang", ""]))
    boxes.append(box("d-go", "t b", [dx, dy + 56.0, 28.0, 22.0], 1, ["bang"]))
    boxes.append(box("d-play-idx", "+ 1", [dx + 80.0, dy, 32.0, 22.0], 2, ["int"]))
    boxes.append(box("d-play-gate", "gate 2 1", [dx, dy + 86.0, 56.0, 22.0], 2, ["", ""]))
    boxes.append({"box": {"id": "d-arm-msg", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""],
                          "patching_rect": [dx + 70.0, dy + 116.0, 28.0, 22.0], "text": "1"}})
    boxes.append(box("d-arm-gate", "gate 1 0", [dx + 70.0, dy + 150.0, 56.0, 22.0], 2, [""]))
    boxes.append(box("d-beat-chg", "change -1", [dx + 160.0, dy + 30.0, 62.0, 22.0], 1, ["", "int", "int"]))
    boxes.append(box("d-beat-one", "sel 1", [dx + 160.0, dy + 60.0, 36.0, 22.0], 2, ["bang", ""]))
    boxes.append(box("d-bar-chg", "change -1", [dx + 235.0, dy + 30.0, 62.0, 22.0], 1, ["", "int", "int"]))
    boxes.append(box("d-bar-bang", "t b", [dx + 235.0, dy + 60.0, 28.0, 22.0], 1, ["bang"]))
    boxes.append(box("d-play-chg", "change 0", [dx + 310.0, dy + 30.0, 58.0, 22.0], 1, ["", "int", "int"]))
    boxes.append({"box": {"id": "d-disarm-msg", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""],
                          "patching_rect": [dx + 310.0, dy + 60.0, 28.0, 22.0], "text": "0"}})
    boxes.append(box("d-fire", "t b 0", [dx, dy + 185.0, 38.0, 22.0], 1, ["bang", "int"]))
    boxes.append({"box": {"id": "d-zero", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""],
                          "patching_rect": [dx, dy + 220.0, 32.0, 22.0], "text": "0."}})
    boxes.append(box("d-reset-delay", "delay 20", [dx + 45.0, dy + 220.0, 56.0, 22.0], 2, ["bang"]))
    boxes.append(box("d-reset-defer", "deferlow", [dx + 110.0, dy + 220.0, 56.0, 22.0], 1, [""]))
    boxes.append({"box": {"id": "d-reset-btn", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""],
                          "patching_rect": [dx + 175.0, dy + 220.0, 42.0, 22.0], "text": "set 0"}})
    line("c-drop", 0, "d-trig", 0)
    line("d-trig", 0, "d-go", 0)
    line("d-trig", 1, "d-trig-one", 0)
    line("d-trig-one", 0, "d-go", 0)
    line("d-go", 0, "d-play-gate", 1)
    line("e-sync", 0, "d-play-idx", 0)
    line("d-play-idx", 0, "d-play-gate", 0)
    line("d-play-gate", 0, "d-fire", 0)
    line("d-play-gate", 1, "d-arm-msg", 0)
    line("d-arm-msg", 0, "d-arm-gate", 0)
    line("e-sync", 2, "d-beat-chg", 0)
    line("d-beat-chg", 0, "d-beat-one", 0)
    line("d-beat-one", 0, "d-arm-gate", 1)
    line("e-sync", 1, "d-bar-chg", 0)
    line("d-bar-chg", 0, "d-bar-bang", 0)
    line("d-bar-bang", 0, "d-arm-gate", 1)
    line("e-sync", 0, "d-play-chg", 0)
    line("d-play-chg", 2, "d-disarm-msg", 0)
    line("d-disarm-msg", 0, "d-arm-gate", 0)
    line("d-arm-gate", 0, "d-fire", 0)
    line("d-fire", 1, "d-arm-gate", 0)
    line("d-fire", 0, "d-zero", 0)
    line("d-zero", 0, "c-washout", 0)
    line("d-fire", 0, "d-reset-delay", 0)
    line("d-reset-delay", 0, "d-reset-defer", 0)
    line("d-reset-defer", 0, "d-reset-btn", 0)
    line("d-reset-btn", 0, "c-drop", 0)

    p["boxes"] = boxes
    p["lines"] = lines
    p["openinpresentation"] = 1
    p["devicewidth"] = float(W)
    p["description"] = "HypnoMix Entrancer: bipolar DJ filter, lush reverb wash, tempo-synced delay, slow phaser, width breathing, trance pump and warmth"
    return patch


def is_entrancer_device(name):
    """Return True if *name* refers to the Entrancer device under either its current or legacy name."""
    s = str(name).strip()
    if s.lower().endswith(".amxd"):
        s = s[:-5]
    return s in DEVICE_NAMES


def find_entrancer_device(base):
    """Find the Entrancer .amxd under *base* (a Max Audio Effect folder, User Library, or direct folder).

    Matches the HypnoMix Entrancer device name.
    Returns the Path to the .amxd file, or None if not found.
    """
    base = Path(base).expanduser()
    roots = [base, base / "Presets" / "Audio Effects" / "Max Audio Effect"]
    for root in roots:
        for dname in DEVICE_NAMES:
            for fname in (f"{dname}.amxd", DEVICE_FILE):
                cand = root / dname / fname
                if cand.is_file():
                    return cand
        for fname in (DEVICE_FILE,):
            cand = root / fname
            if cand.is_file():
                return cand
    return None


def _same_path(a, b):
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def _rename_case_in_place(old_path, new_path):
    """Update the on-disk casing of *old_path* to *new_path* on a case-insensitive filesystem."""
    try:
        entries = os.listdir(old_path.parent)
    except OSError:
        return
    if old_path.name in entries and new_path.name not in entries:
        os.rename(old_path, new_path)


def _legacy_copy(out):
    """Check for an existing legacy copy beside *out* without deleting it.

    On a case-insensitive filesystem, the old and new folder/file are the same entry; rename in place
    so the new casing is used while saved Live sets still resolve it.
    On a case-sensitive filesystem, leave the old copy untouched and return its path.
    """
    if OLD_DEVICE_NAME and out.name == DEVICE_NAME:
        old_dir = out.parent / OLD_DEVICE_NAME
        if old_dir.exists():
            if _same_path(old_dir, out):
                _rename_case_in_place(old_dir, out)
                if OLD_DEVICE_FILE:
                    old_file = out / OLD_DEVICE_FILE
                    new_file = out / DEVICE_FILE
                    if _same_path(old_file, new_file):
                        _rename_case_in_place(old_file, new_file)
                return None
            return old_dir
    if OLD_DEVICE_FILE:
        old_file = out / OLD_DEVICE_FILE
        new_file = out / DEVICE_FILE
        if old_file.exists():
            if _same_path(old_file, new_file):
                _rename_case_in_place(old_file, new_file)
                return None
            return old_file
    return None


def build(out, tpl=None):
    tpl = Path(tpl) if tpl else D.template()
    if not tpl or not tpl.exists():
        raise FileNotFoundError("could not find Live's blank Max Audio Effect (is Ableton Live with Max for Live installed?); "
                                "pass --template PATH to a 'Max Audio Effect.amxd'")
    head, patch = D.read_amxd(tpl)
    out = Path(out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    D.write_amxd(out / DEVICE_FILE, head, build_patch(patch))
    return out


def main():
    ap = argparse.ArgumentParser(prog="hypnomix entrancerdevice", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="folder to write into (default: your Live User Library)")
    ap.add_argument("--template", help="a blank 'Max Audio Effect.amxd' (default: the one inside your Live)")
    a = ap.parse_args()
    from hypnomix.install import user_library, user_library_words
    lib = user_library()
    out = Path(a.out).expanduser() if a.out else (lib / "Presets" / "Audio Effects" / "Max Audio Effect" / DEVICE_NAME)
    if not a.out and not lib.is_dir():
        sys.exit(f"no Live User Library at {user_library_words()}: say where to write with --out FOLDER")
    try:
        od = build(out, a.template)
    except FileNotFoundError as e:
        sys.exit(str(e))
    old_left = _legacy_copy(out)
    print(f"wrote {od / DEVICE_FILE}")
    if old_left is not None:
        print(f"left existing {old_left} in place so saved Live sets still open.")
    print(f"In Live: drag {DEVICE_NAME} onto a group or master track, and press play.")


if __name__ == "__main__":
    main()
