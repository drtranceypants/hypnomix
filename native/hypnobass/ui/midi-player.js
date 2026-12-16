// HypnoBass In-App Standard MIDI + MPE Dubstep Study Player
// Parses raw .mid binaries (Standard MIDI Format 0 & 1) in browser/WKWebView with zero deps
// and streams Note-On/Off, Pitch Bend (+/-48st), CC74 Slide, Channel Pressure, and CC7/CC1 wobble.

export const BUNDLED_MIDIS = [
  { label: "MPE Study: Brostep Wobble (140 BPM)", path: "../assets/midi/study_mpe_brostep_wobble_140bpm.mid" },
  { label: "MPE Study: Tearout +24st Gun (150 BPM)", path: "../assets/midi/study_mpe_tearout_gun_150bpm.mid" },
  { label: "MPE Study: Riddim Comb Bounce (142 BPM)", path: "../assets/midi/study_mpe_riddim_bounce_142bpm.mid" }
];

function readVLQ(buf, pos) {
  let v = 0;
  while (pos < buf.length) {
    const b = buf[pos++];
    v = (v << 7) | (b & 0x7f);
    if (!(b & 0x80)) break;
  }
  return [v, pos];
}

export function parseMidiBinary(arrayBuffer) {
  const b = new Uint8Array(arrayBuffer);
  const dv = new DataView(arrayBuffer);
  if (b[0] !== 0x4d || b[1] !== 0x54 || b[2] !== 0x68 || b[3] !== 0x64) {
    throw new Error("Invalid MIDI header");
  }
  const ntrks = dv.getUint16(10);
  const ppq = dv.getUint16(12);
  let pos = 14;
  const raw = [];
  let bpm = 140;

  for (let t = 0; t < ntrks && pos + 8 <= b.length; t++) {
    const len = dv.getUint32(pos + 4);
    pos += 8;
    const end = pos + len;
    let tick = 0, running = 0;
    while (pos < end) {
      let dt;
      [dt, pos] = readVLQ(b, pos);
      tick += dt;
      if (pos >= end) break;
      let st = b[pos];
      if (st < 0x80) st = running;
      else { pos++; if (st < 0xf0) running = st; }
      if (st === 0xff) {
        const mtype = b[pos++];
        let mlen; [mlen, pos] = readVLQ(b, pos);
        if (mtype === 0x51 && mlen === 3) {
          const us = (b[pos] << 16) | (b[pos + 1] << 8) | b[pos + 2];
          bpm = Math.round((60000000 / us) * 10) / 10;
        }
        pos += mlen;
      } else if (st === 0xf0 || st === 0xf7) {
        let slen; [slen, pos] = readVLQ(b, pos);
        pos += slen;
      } else {
        const hi = st & 0xf0, ch = st & 0x0f;
        if (hi === 0xc0 || hi === 0xd0) {
          const d1 = b[pos++];
          if (hi === 0xd0) raw.push({ tick, type: "at", ch, val: d1 / 127 });
        } else {
          const d1 = b[pos++], d2 = b[pos++];
          if (hi === 0x90 && d2 > 0) raw.push({ tick, type: "on", ch, note: d1, vel: d2 / 127 });
          else if (hi === 0x80 || (hi === 0x90 && d2 === 0)) raw.push({ tick, type: "off", ch, note: d1 });
          else if (hi === 0xe0) raw.push({ tick, type: "pb", ch, norm: (((d2 << 7) | d1) - 8192) / 8192 });
          else if (hi === 0xb0) raw.push({ tick, type: "cc", ch, cc: d1, val: d2 / 127 });
        }
      }
    }
    pos = end;
  }

  raw.sort((a, b2) => a.tick - b2.tick);
  const secPerTick = 60 / (bpm * ppq);
  const events = raw.map(e => ({ ...e, timeSec: e.tick * secPerTick }));
  const durationSec = events.length ? events[events.length - 1].timeSec + 0.25 : 0;
  return { bpm, ppq, events, durationSec };
}

export class MidiStudyPlayer {
  constructor(callbacks) {
    this.cb = callbacks; // { onNoteOn, onNoteOff, onPB, onSlide, onPress, onCC, onStop, onBpm }
    this.playing = false;
    this.timers = [];
  }

  stop() {
    this.playing = false;
    for (const id of this.timers) clearTimeout(id);
    this.timers = [];
    if (this.cb.onStop) this.cb.onStop();
  }

  async playUrl(url) {
    this.stop();
    const res = await fetch(url);
    if (!res.ok) throw new Error(`Failed to load ${url}`);
    const parsed = parseMidiBinary(await res.arrayBuffer());
    this.playParsed(parsed);
    return parsed;
  }

  playParsed(parsed) {
    this.stop();
    this.playing = true;
    if (this.cb.onBpm) this.cb.onBpm(parsed.bpm);
    // Cap preview playback at 25 seconds for huge full songs so it stays snappy & responsive
    const maxSec = Math.min(parsed.durationSec, 25.0);
    for (const ev of parsed.events) {
      if (ev.timeSec > maxSec) break;
      const tid = setTimeout(() => {
        if (!this.playing) return;
        if (ev.type === "on") this.cb.onNoteOn(ev.ch, ev.note, ev.vel);
        else if (ev.type === "off") this.cb.onNoteOff(ev.ch, ev.note);
        else if (ev.type === "pb") this.cb.onPB(ev.ch, ev.norm);
        else if (ev.type === "at") this.cb.onPress(ev.ch, ev.val);
        else if (ev.type === "cc") {
          if (ev.cc === 74) this.cb.onSlide(ev.ch, ev.val);
          else if (this.cb.onCC) this.cb.onCC(ev.ch, ev.cc, ev.val);
        }
      }, ev.timeSec * 1000);
      this.timers.push(tid);
    }
    this.timers.push(setTimeout(() => this.stop(), (maxSec + 0.4) * 1000));
  }
}
