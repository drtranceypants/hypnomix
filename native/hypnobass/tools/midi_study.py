#!/usr/bin/env python3
"""
HypnoBass MIDI Study Tool:
1. Parses Standard MIDI Files (.mid) with zero external dependencies and extracts:
   - BPM / tempo map, track count, note counts, pitch-bend events, CC events, channel/poly aftertouch
   - Rhythmic grid density (1/4, 1/8, 1/8T, 1/16, 1/32) and bass pitch-range analysis
2. Generates canonical MPE + CC1/CC74/PitchBend/Aftertouch dubstep study MIDI files
   for Ableton Live / Push 3 / ROLI LUMI Keys / HypnoBass playback & testing.
"""
import os
import struct
import sys
import math
from collections import Counter

def read_vlq(data, pos):
    val = 0
    while True:
        b = data[pos]
        pos += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return val, pos

def write_vlq(val):
    out = [val & 0x7F]
    val >>= 7
    while val:
        out.append((val & 0x7F) | 0x80)
        val >>= 7
    return bytes(reversed(out))

def parse_midi(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"MThd":
        raise ValueError(f"Not a MIDI file: {path}")
    _, fmt, ntrks, division = struct.unpack(">IHHh", data[4:14])
    pos = 14
    tempos = []
    notes = 0
    cc_counts = Counter()
    pb_count = 0
    at_count = 0
    poly_at_count = 0
    note_pitches = []
    note_deltas = []

    for _ in range(ntrks):
        if pos + 8 > len(data) or data[pos:pos+4] != b"MTrk":
            break
        length = struct.unpack(">I", data[pos+4:pos+8])[0]
        pos += 8
        end = pos + length
        running = 0
        tick = 0
        last_note_tick = None
        while pos < end:
            delta, pos = read_vlq(data, pos)
            tick += delta
            if pos >= end:
                break
            status = data[pos]
            if status < 0x80:
                status = running
            else:
                pos += 1
                if status < 0xF0:
                    running = status
            if status == 0xFF:
                mtype = data[pos]; pos += 1
                mlen, pos = read_vlq(data, pos)
                mdata = data[pos:pos+mlen]; pos += mlen
                if mtype == 0x51 and mlen == 3:
                    us_per_q = (mdata[0] << 16) | (mdata[1] << 8) | mdata[2]
                    tempos.append(round(60_000_000 / us_per_q, 2))
            elif status in (0xF0, 0xF7):
                slen, pos = read_vlq(data, pos)
                pos += slen
            else:
                hi = status & 0xF0
                if hi in (0xC0, 0xD0):
                    d1 = data[pos]; pos += 1
                    if hi == 0xD0:
                        at_count += 1
                else:
                    d1 = data[pos]; d2 = data[pos+1]; pos += 2
                    if hi == 0x90 and d2 > 0:
                        notes += 1
                        note_pitches.append(d1)
                        if last_note_tick is not None and tick > last_note_tick:
                            note_deltas.append(tick - last_note_tick)
                        last_note_tick = tick
                    elif hi == 0xA0:
                        poly_at_count += 1
                    elif hi == 0xB0:
                        cc_counts[d1] += 1
                    elif hi == 0xE0:
                        pb_count += 1
        pos = end

    # Estimate dominant grid division
    grid = {}
    if division > 0 and note_deltas:
        for d in note_deltas:
            ratio = d / float(division)
            if abs(ratio - 1.0) < 0.08: grid["1/4"] = grid.get("1/4", 0) + 1
            elif abs(ratio - 0.5) < 0.06: grid["1/8"] = grid.get("1/8", 0) + 1
            elif abs(ratio - 0.333) < 0.05: grid["1/8T"] = grid.get("1/8T", 0) + 1
            elif abs(ratio - 0.25) < 0.04: grid["1/16"] = grid.get("1/16", 0) + 1
            elif abs(ratio - 0.125) < 0.03: grid["1/32"] = grid.get("1/32", 0) + 1

    return {
        "file": os.path.basename(path),
        "tracks": ntrks,
        "ppq": division,
        "tempos": sorted(set(tempos)) or [120.0],
        "notes": notes,
        "pitch_range": (min(note_pitches), max(note_pitches)) if note_pitches else None,
        "pitch_bends": pb_count,
        "channel_at": at_count,
        "poly_at": poly_at_count,
        "cc_top": cc_counts.most_common(6),
        "grid_hits": grid,
    }

def build_mpe_track(bpm, events, ppq=480):
    """events: list of (tick, bytes_payload)"""
    us_per_q = int(round(60_000_000 / bpm))
    meta = [
        (0, bytes([0xFF, 0x51, 0x03, (us_per_q >> 16) & 0xFF, (us_per_q >> 8) & 0xFF, us_per_q & 0xFF])),
        # MPE Lower Zone MCM on Ch 1: RPN 0,6 = 14 member channels (Ch 2..15)
        (0, bytes([0xB0, 101, 0])), (0, bytes([0xB0, 100, 6])), (0, bytes([0xB0, 6, 14])),
        # Member Pitch Bend Range = +/-48 semitones (RPN 0,0 = 48) on Ch 2
        (0, bytes([0xB1, 101, 0])), (0, bytes([0xB1, 100, 0])), (0, bytes([0xB1, 6, 48])),
    ]
    all_ev = sorted(meta + events, key=lambda x: x[0])
    body = bytearray()
    prev = 0
    for t, payload in all_ev:
        dt = max(0, t - prev)
        prev = t
        body.extend(write_vlq(dt))
        body.extend(payload)
    body.extend(b"\x00\xFF\x2F\x00")
    hdr = b"MThd" + struct.pack(">IHhH", 6, 0, 1, ppq)
    trk = b"MTrk" + struct.pack(">I", len(body)) + bytes(body)
    return hdr + trk

def pb_msg(ch, semitones, pb_range=48.0):
    norm = max(-1.0, min(1.0, semitones / pb_range))
    val = int(round(8192 + norm * 8191))
    return bytes([0xE0 | (ch & 0x0F), val & 0x7F, (val >> 7) & 0x7F])

def generate_study_midis(out_dir):
    ppq = 480
    os.makedirs(out_dir, exist_ok=True)

    # 1. Brostep MPE Wobble + Rate Switch (140 BPM, 4 bars: 1/4 -> 1/8 -> 1/8T -> 1/16 + pitch dive)
    ev = []
    ch = 1  # MPE Member Ch 2
    bars = [
        (0, 36, 4*ppq, 1.0),     # Bar 1: C1 1/4 wobble
        (4*ppq, 36, 4*ppq, 2.0), # Bar 2: C1 1/8 wobble
        (8*ppq, 39, 4*ppq, 3.0), # Bar 3: Eb1 1/8T triplet wobble
        (12*ppq, 41, 2*ppq, 4.0),# Bar 4a: F1 1/16 stutter wobble
        (14*ppq, 36, 2*ppq, 1.0),# Bar 4b: C1 -12st pitch dive
    ]
    for start, note, dur, cycles_per_beat in bars:
        ev.append((start, bytes([0xB0 | ch, 74, 30])))
        ev.append((start, bytes([0xD0 | ch, 20])))
        ev.append((start, pb_msg(ch, 0.0)))
        ev.append((start, bytes([0x90 | ch, note, 118])))
        steps = max(8, dur // 30)
        for i in range(steps):
            t = start + int(i * dur / steps)
            u = i / float(steps)
            beats = (t - start) / float(ppq)
            wob = 0.5 - 0.5 * math.cos(2 * math.pi * beats * cycles_per_beat)
            # CC74 (Slide = Vowel/Formant) + Channel Pressure (Press = FM/Drive) + CC1 (ModWheel = Wobble Rate)
            ev.append((t, bytes([0xB0 | ch, 74, int(20 + 105 * wob)])))
            ev.append((t, bytes([0xD0 | ch, int(15 + 110 * wob)])))
            ev.append((t, bytes([0xB0, 1, int(min(127, cycles_per_beat * 28))])))
            if start == 14 * ppq:
                ev.append((t, pb_msg(ch, -12.0 * u)))
        ev.append((start + dur - 5, bytes([0x80 | ch, note, 64])))
    with open(os.path.join(out_dir, "study_mpe_brostep_wobble_140bpm.mid"), "wb") as f:
        f.write(build_mpe_track(140.0, ev, ppq))

    # 2. Tearout Machine-Gun +24st Pitch Snap + 1/16 -> 1/32 Stutter (150 BPM, 2 bars)
    ev = []
    # 16th-note gun hits in bar 1, 32nd-note ratchet in bar 2
    hits = [(i * ppq // 4, ppq // 4) for i in range(16)] + [(4*ppq + i * ppq // 8, ppq // 8) for i in range(16)]
    for idx, (t, d) in enumerate(hits):
        c = 1 + (idx % 4)
        ev.append((t, pb_msg(c, 24.0)))
        ev.append((t, bytes([0xB0 | c, 74, 40 + (idx * 5) % 85])))
        ev.append((t, bytes([0x90 | c, 38, 125])))  # D1
        # Rapid 35ms pitch snap down from +24st -> 0st
        for k in range(1, 6):
            st = 24.0 * math.exp(-k * 0.9)
            ev.append((t + k * 8, pb_msg(c, st)))
            ev.append((t + k * 8, bytes([0xD0 | c, min(127, 80 + k * 9)])))
        ev.append((t + d - 4, bytes([0x80 | c, 38, 90])))
    with open(os.path.join(out_dir, "study_mpe_tearout_gun_150bpm.mid"), "wb") as f:
        f.write(build_mpe_track(150.0, ev, ppq))

    # 3. Riddim Quarter-Note Trench Bounce + Polyrhythmic Comb Slide (142 BPM, 4 bars)
    ev = []
    for beat in range(16):
        t = beat * ppq
        c = 1 + (beat % 2)
        slide = int(30 + 90 * ((beat % 3) / 2.0))  # 3/4 polyrhythmic comb shift!
        ev.append((t, bytes([0xB0 | c, 74, slide])))
        ev.append((t, pb_msg(c, 2.0 if beat % 4 == 3 else 0.0)))
        ev.append((t, bytes([0x90 | c, 36 if beat % 8 != 7 else 37, 122])))
        for k in range(1, 8):
            u = k / 8.0
            ev.append((t + int(u * ppq * 0.75), bytes([0xD0 | c, int(120 * math.sin(u * math.pi))])))
        ev.append((t + int(ppq * 0.8), bytes([0x80 | c, 36 if beat % 8 != 7 else 37, 80])))
    with open(os.path.join(out_dir, "study_mpe_riddim_bounce_142bpm.mid"), "wb") as f:
        f.write(build_mpe_track(142.0, ev, ppq))

    print("Generated 3 canonical MPE dubstep study MIDI files in", out_dir)

if __name__ == "__main__":
    midi_dir = sys.argv[1] if len(sys.argv) > 1 else "native/hypnobass/assets/midi"
    generate_study_midis(midi_dir)
    for fn in sorted(os.listdir(midi_dir)):
        if fn.endswith(".mid"):
            try:
                info = parse_midi(os.path.join(midi_dir, fn))
                print(f"\n[{info['file']}] tracks={info['tracks']} ppq={info['ppq']} bpm={info['tempos']} notes={info['notes']} range={info['pitch_range']}")
                print(f"  PB={info['pitch_bends']} ChAT={info['channel_at']} PolyAT={info['poly_at']} CC={info['cc_top']} Grid={info['grid_hits']}")
            except Exception as e:
                print(f"ERR {fn}: {e}")
