"""Live's Utility (StereoGain) and Limiter carried into a HypnoMix Studio session by `als2ardour`:

    Live device   HypnoMix Studio    carried
    Utility       Hypnomix Utility   Gain, Width (0-200 %; a Mid/Side balance as the nearest Width, listed),
                                     Mono, Bass Mono + frequency, Phase Invert L / R, DC Filter, Mute, Balance;
                                     Channel mode Left / Right / Swap and Bass Mono audition are listed, not carried
    Limiter       Hypnomix Limiter   Gain, Ceiling, Release (Auto Release listed), Lookahead (1.5 / 3 / 6 ms),
                                     True Peak mode; channels fully linked only (M/S routing, a Link under 100 %,
                                     Soft Clip mode and Maximize are listed, not carried)

Element names are the ones Live 12's own presets of the two devices use (StereoGain: MidSideBalanceOn,
MidSideBalance 0 Mid only .. 1 50/50 .. 2 Sides only, ChannelMode, DcFilter; Limiter: Mode 2 True Peak, Routing
1 M/S, LinkAmount, Maximize; a Limiter from before Live 12 has LinkChannels instead).
"""
import math


def _ad():
    # imported when called: als_devices registers these carriers when it loads, so importing it here at the top
    # would make `import als_devices_util` on its own a circular import
    from hypnomix.project import als_devices
    return als_devices


def _flag(d, name):
    """A switch Live stores either as <Name><Manual Value=...> or, not automatable, as <Name Value=...>."""
    e = d.find(f"./{name}") if d is not None else None
    if e is None:
        return False
    m = e.find("./Manual")
    x = m.get("Value") if m is not None else e.get("Value")
    return str(x).lower() == "true"

# (index, symbol, name, default, low, high, toggle): from libs/plugins/hx-utility.lv2 and hx-limiter.lv2
UTILITY_PORTS = [
    (0, "gain", "Gain", 0.0, -70.0, 35.0, False),
    (1, "width", "Width", 100.0, 0.0, 200.0, False),
    (2, "mono", "Mono", 0, 0, 1, True),
    (3, "bassmono", "Bass Mono", 0, 0, 1, True),
    (4, "bassfreq", "Bass Mono Frequency", 120.0, 20.0, 500.0, False),
    (5, "phase_l", "Phase Invert L", 0, 0, 1, True),
    (6, "phase_r", "Phase Invert R", 0, 0, 1, True),
    (7, "dc", "DC Filter", 0, 0, 1, True),
    (8, "mute", "Mute", 0, 0, 1, True),
    (9, "balance", "Balance", 0.0, -100.0, 100.0, False),
    (10, "enable", "Enable", 1, 0, 1, True),
]

LIMITER_PORTS = [
    (0, "gain", "Gain", 0.0, -12.0, 24.0, False),
    (1, "ceiling", "Ceiling", -1.0, -12.0, 0.0, False),
    (2, "release", "Release", 100.0, 5.0, 1000.0, False),
    (3, "lookahead", "Lookahead", 1.5, 0.5, 10.0, False),
    (4, "truepeak", "True Peak", 1, 0, 1, True),
    (5, "enable", "Enable", 1, 0, 1, True),
]

UTILITY_CHANNEL_MODES = {0: "Left", 1: "Stereo", 2: "Right", 3: "Swap"}
LIMITER_LOOKAHEAD = [1.5, 3.0, 6.0]                             # ms: Live's 0 / 1 / 2 steps
LIMITER_ROUTING = {0: "L/R", 1: "M/S"}                          # Live 12's Routing
LIMITER_MODES = {0: "Standard", 1: "Soft Clip", 2: "True Peak"}


def utility(d, live_major=None):
    """Utility (StereoGain) -> ([Plan], summary, [notes])."""
    AD = _ad()
    Plan, _clamp, _man, _on = AD.Plan, AD._clamp, AD._man, AD._on
    notes = []
    gain_lin = _man(d, "Gain", 1.0)
    if gain_lin <= 0.0:
        gain_db = -70.0
        notes.append("Gain -inf dB is outside the plug-in's range: set to -70.0 dB")
    else:
        gain_db = _clamp(20.0 * math.log10(gain_lin), -70.0, 35.0, "Gain", notes, "{:+.1f} dB")

    if _flag(d, "MidSideBalanceOn"):
        # Live's Mid/Side balance: 0 Mid only, 1 = 50/50, 2 Sides only. Hypnomix Utility scales the sides only, so
        # toward Mid is the side level, toward Sides the side-to-mid ratio (the mid is not turned down)
        bal = min(2.0, max(0.0, _man(d, "MidSideBalance", 1.0)))
        width = bal * 100.0 if bal <= 1.0 else min(200.0, 100.0 / max(2.0 - bal, 1e-6))
        if abs(bal - 1.0) > 0.005:
            notes.append(f"Mid/Side balance ({bal * 50:.0f} % Sides) is approximated as Width {width:.0f}%"
                         + (": the mid is not turned down" if bal > 1.0 else ""))
    else:
        width = _clamp(_man(d, "StereoWidth", 1.0) * 100.0, 0.0, 200.0, "Width", notes, "{:.0f}%")

    mono = _on(d, "Mono", False)
    bass_mono = _on(d, "BassMono", False)
    bass_freq = _clamp(_man(d, "BassMonoFrequency", 120.0), 20.0, 500.0, "Bass Mono Frequency", notes, "{:.0f} Hz")
    phase_l = _on(d, "PhaseInvertL", False)
    phase_r = _on(d, "PhaseInvertR", False)
    dc = _on(d, "DcFilter", False)
    mute = _on(d, "Mute", False)
    balance = _clamp(_man(d, "Balance", 0.0) * 100.0, -100.0, 100.0, "Balance", notes, "{:+.0f}%")

    if _flag(d, "BassMonoAudition"):
        notes.append("Bass Mono audition (only the bass heard) is not carried")
    ch_mode = int(_man(d, "ChannelMode", 1))
    if ch_mode != 1:
        ch_name = UTILITY_CHANNEL_MODES.get(ch_mode, f"mode {ch_mode}")
        notes.append(f"Channel mode ({ch_name}) is not carried: Hypnomix Utility runs in Stereo")

    v = {
        "Gain": round(gain_db, 4),
        "Width": round(width, 4),
        "Mono": 1 if mono else 0,
        "Bass Mono": 1 if bass_mono else 0,
        "Bass Mono Frequency": round(bass_freq, 4),
        "Phase Invert L": 1 if phase_l else 0,
        "Phase Invert R": 1 if phase_r else 0,
        "DC Filter": 1 if dc else 0,
        "Mute": 1 if mute else 0,
        "Balance": round(balance, 4),
        "Enable": 1,
    }
    summary = []
    if abs(gain_db) > 0.05:
        summary.append(f"gain {gain_db:+.1f} dB")
    if mono:
        summary.append("mono")
    elif abs(width - 100.0) > 0.5:
        summary.append(f"width {width:.0f}%")
    if bass_mono:
        summary.append(f"bass mono {bass_freq:.0f} Hz")
    if phase_l or phase_r:
        summary.append("phase invert " + ("L+R" if phase_l and phase_r else ("L" if phase_l else "R")))
    if dc:
        summary.append("DC filter")
    if mute:
        summary.append("muted")
    if abs(balance) > 0.5:
        summary.append(f"balance {balance:+.0f}%")
    return [Plan("Hypnomix Utility", v, _on(d))], ", ".join(summary) or "neutral", notes


def limiter(d, live_major=None):
    """Limiter -> ([Plan], summary, [notes])."""
    AD = _ad()
    Plan, _clamp, _man, _on = AD.Plan, AD._clamp, AD._man, AD._on
    notes = []
    gain = _clamp(_man(d, "Gain", 0.0), -12.0, 24.0, "Gain", notes, "{:+.1f} dB")
    ceiling = _clamp(_man(d, "Ceiling", -0.3), -12.0, 0.0, "Ceiling", notes, "{:.2f} dB")
    release = _clamp(_man(d, "Release", 300.0), 5.0, 1000.0, "Release", notes, "{:g} ms")
    auto_rel = _on(d, "AutoRelease", False)
    if auto_rel:
        notes.append("Auto Release is not carried: Hypnomix Limiter uses the fixed Release setting")

    la_idx = int(_man(d, "Lookahead", 0))
    lookahead = LIMITER_LOOKAHEAD[min(max(la_idx, 0), len(LIMITER_LOOKAHEAD) - 1)]

    mode = int(_man(d, "Mode", 0))                   # Live 12: 0 Standard, 1 Soft Clip, 2 True Peak
    true_peak = mode == 2
    if mode not in (0, 2):
        notes.append(f"its {LIMITER_MODES.get(mode, f'mode {mode}')} mode is not carried: Hypnomix Limiter limits "
                     "sample peaks (True Peak off)")
    if _on(d, "Maximize", False):
        notes.append("Maximize (its Threshold and Output) is not carried: the Gain and Ceiling are")

    routing = int(_man(d, "Routing", 0))
    link = _man(d, "LinkAmount", 1.0)
    if routing != 0:
        notes.append(f"its {LIMITER_ROUTING.get(routing, f'routing {routing}')} routing is not carried: Hypnomix "
                     "Limiter works on L/R, fully linked")
    elif link < 0.995:
        notes.append(f"its Link ({link * 100:.0f} %) is not carried: Hypnomix Limiter links the channels fully")
    if d.find("./LinkChannels") is not None and not _flag(d, "LinkChannels"):     # a Limiter from before Live 12
        notes.append("its L/R (unlinked) mode is not carried: Hypnomix Limiter links the channels fully")

    v = {
        "Gain": round(gain, 4),
        "Ceiling": round(ceiling, 4),
        "Release": round(release, 4),
        "Lookahead": lookahead,
        "True Peak": 1 if true_peak else 0,
        "Enable": 1,
    }
    summary = [f"gain {gain:+.1f} dB", f"ceiling {ceiling:.2f} dB",
               f"release {release:g} ms" + (" (Auto in Live)" if auto_rel else ""),
               f"lookahead {lookahead:g} ms"]
    if true_peak:
        summary.append("true peak")
    return [Plan("Hypnomix Limiter", v, _on(d))], ", ".join(summary), notes
