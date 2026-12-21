#!/usr/bin/env python3
"""Make the unified HypnoRemix Max for Live device: AI Song Remixer, Critic Ratchet, HypnoMaster & 64-Pad Slicer.

  python -m hypnomix.app.m4l_remixer_device                 write into your Live User Library
  python -m hypnomix.app.m4l_remixer_device --out FOLDER    write into a custom folder

Drag "HypnoRemix" (User Library -> Presets -> Audio Effects -> Max Audio Effect -> HypnoRemix)
onto Master or any track in Ableton Live. Audio passes through bit-transparently (`plugin~` -> `plugout~`)
with a direct `sfrecord~ 2` Master tap, a 19-control 720x169 native Max strip (Style, Prompt, Speed,
Depth, Vocal Balance, Drums/Bass/Pads/Risers toggles, Generate Remix, Mix + Critic Loop, HypnoMaster MP3,
A/B Remix toggle, VocalTune, Restore Mix, Sync Set, and Open Web Studio), plus a floating `jweb` window
to `/m4l-remixer` for 64-pad Push 3 slicing and MIDI groove queuing.
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from hypnomix.app import device as D

W, H = 720, 169
WIN_X, WIN_Y, WIN_W, WIN_H = 840, 130, 460, 660
DEFAULT_PORT = D.DEFAULT_PORT
DEVICE_NAME = "HypnoRemix"
AMXD_NAME = "HypnoRemix.amxd"
MAXPAT_NAME = "HypnoRemix.maxpat"
JS_NAME = "hypnoremix_live.js"

LEGACY_DEVICE_NAME = "HypnoMix Remixer"   # the device's old name: its folder would show up beside HypnoRemix in Live's browser
LEGACY_FILES = {"HypnoMix Remixer.amxd", "HypnoMix Remixer.maxpat", "hypnomix_remixer.js"}   # all that folder ever held from us

ASSETS_DIR = Path(__file__).resolve().parent / "hypnoremix_m4l"

STYLES = [
    "Organic Indie Folk",
    "Spacey Trance Drift",
    "Hypnotic Astral Trance",
    "Widescreen Cinematic",
    "Lo-Fi Chill",
    "Boom-Bap Flip",
    "House / Deep Electronic",
    "Custom Mood Prompt",
]
SPEEDS = ["Fast (Live)", "Medium (Studio)", "Slow (Deep)"]
LOUDNESS = ["-14 LUFS (Stream)", "-11 LUFS (Balanced)", "-9 LUFS (Club)"]


def retire_legacy_folder(max_fx_dir, backup_dir=None, say=print):
    """Move the old ".../Max Audio Effect/HypnoMix Remixer/" folder into a HypnoMix backup folder (never deletes it).

    Only when it holds nothing but files this device used to ship; anything else in it and it is left where it is,
    with a one-line note. Returns the new place of the folder, or None."""
    old = Path(max_fx_dir) / LEGACY_DEVICE_NAME
    if old.is_symlink() or not old.is_dir():
        return None
    foreign = sorted(p.name for p in old.iterdir() if p.name not in LEGACY_FILES and p.name != ".DS_Store")
    if foreign:
        say(f"left '{old}' alone: it also holds {', '.join(foreign[:3])}, which HypnoMix did not make")
        return None
    if backup_dir is None:
        from hypnomix.core import paths
        backup_dir = paths.HOME / "backups" / f"old HypnoMix Remixer {time.strftime('%Y%m%d-%H%M%S')}"
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / old.name
    n = 2
    while dest.exists():
        dest = backup_dir / f"{old.name} {n}"
        n += 1
    shutil.move(str(old), str(dest))
    say(f"moved the old '{LEGACY_DEVICE_NAME}' folder to {dest} (HypnoRemix replaces it)")
    return dest


def app_port():
    """Port the HypnoMix app listens on (HYPNOMIX_PORT if set, else 8791)."""
    return D.app_port()


PORT = app_port()


JS = r"""// HypnoRemix (LOM controller + jsui card backdrop + floating /m4l-remixer helper, strict ES5).
autowatch = 1;
immediate = 0;
var IS_WIN = typeof jsarguments != "undefined" && jsarguments.length > 1 && jsarguments[1] == "window";
inlets = 1;
outlets = 3; // 0: JSON / popout / poll_tick, 1: sfrecord~ commands / jweb reload in window, 2: status label

var BASE = "http://127.0.0.1:__PORT__";
var W = __W__, H = __H__;
var WIN_W = __WIN_W__, WIN_H = __WIN_H__;

var dead = false;
var pending = [];
var mixSnapshot = null;   // tracks as they were before the FIRST change since the last Restore (each item carries its Live id)
var baseline = {};        // Live track id -> dB at snapshot (or at creation, for HypnoRemix's own tracks): the +-3 dB limit is measured from here
var MAX_TOTAL_DB = 3.0;
var REMIX_PREFIX = "[HypnoRemix] ";

function now() { return new Date().getTime(); }

function abortPending() {
    for (var i = 0; i < pending.length; i++) {
        try { pending[i].onreadystatechange = null; pending[i].abort(); } catch (e) { }
    }
    pending = [];
}

// ================================================================ floating /m4l-remixer window helper
var winRect = {left: __WIN_X__, top: __WIN_Y__, width: WIN_W, height: WIN_H};
var lastJwebSize = {width: WIN_W, height: WIN_H};
var winSizeTask = null;

function winApplyFlags(bringFront) {
    if (dead || !IS_WIN) return;
    outlet(0, "window", "flags", "float");
    outlet(0, "window", "flags", "grow");
    outlet(0, "window", "flags", "nozoom");
    outlet(0, "window", "flags", "close");
    outlet(0, "title", "HypnoRemix Web Studio");
    outlet(0, "window", "exec");
    if (bringFront) outlet(0, "front");
}

function winPollSize() {
    if (dead || !IS_WIN) return;
    outlet(0, "window", "getsize");
}

function winStart() {
    if (!IS_WIN || dead) return;
    winApplyFlags(false);
    if (!winSizeTask) {
        winSizeTask = new Task(winPollSize, this);
        winSizeTask.interval = 900;
    }
    winSizeTask.repeat();
}

function resize(w, h) {
    if (!IS_WIN || dead) return;
    var nw = Math.max(300, Math.min(1400, parseInt(w, 10) || WIN_W));
    var nh = Math.max(360, Math.min(1200, parseInt(h, 10) || WIN_H));
    winRect.width = nw;
    winRect.height = nh;
    outlet(0, "window", "size", winRect.left, winRect.top, winRect.left + nw, winRect.top + nh);
    outlet(0, "window", "exec");
    if (nw != lastJwebSize.width || nh != lastJwebSize.height) {
        lastJwebSize.width = nw;
        lastJwebSize.height = nh;
        outlet(0, "script", "size", "jweb1", nw, nh);
        outlet(0, "script", "move", "jweb1", 0, 0);
    }
}

function window(sub) {
    if (!IS_WIN || dead) return;
    if (sub == "size" && arguments.length >= 5) {
        var l = parseInt(arguments[1], 10);
        var t = parseInt(arguments[2], 10);
        var r = parseInt(arguments[3], 10);
        var b = parseInt(arguments[4], 10);
        if (!isNaN(l) && !isNaN(t) && !isNaN(r) && !isNaN(b)) {
            winRect.left = l;
            winRect.top = t;
            var nw = Math.max(300, r - l);
            var nh = Math.max(360, b - t);
            winRect.width = nw;
            winRect.height = nh;
            if (nw != lastJwebSize.width || nh != lastJwebSize.height) {
                lastJwebSize.width = nw;
                lastJwebSize.height = nh;
                outlet(0, "script", "size", "jweb1", nw, nh);
                outlet(0, "script", "move", "jweb1", 0, 0);
            }
        }
    }
}

function reload(urlStr) {
    if (!IS_WIN || dead) return;
    outlet(1, "read", urlStr ? String(urlStr) : (BASE + "/m4l-remixer"));
}

function front() {
    if (!IS_WIN || dead) return;
    winApplyFlags(true);
}

function onloadstart() {}
function onloadend() {}
function url() {}
function title() {}
function anything() {}

// ================================================================ backdrop canvas (when loaded as jsui)
if (!IS_WIN && typeof mgraphics != "undefined") {
    mgraphics.init();
    mgraphics.relative_coords = 0;
    mgraphics.autofill = 0;
}

function redraw() {
    if (!dead && !IS_WIN && typeof mgraphics != "undefined") mgraphics.redraw();
}

function drawCard(x, y, w, h) {
    mgraphics.set_source_rgba(0.14, 0.16, 0.20, 1.0);
    mgraphics.rectangle_rounded(x, y, w, h, 6, 6);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.24, 0.28, 0.36, 1.0);
    mgraphics.set_line_width(1);
    mgraphics.rectangle_rounded(x + 0.5, y + 0.5, w - 1, h - 1, 6, 6);
    mgraphics.stroke();
}

function paint() {
    if (dead || IS_WIN || typeof mgraphics == "undefined") return;
    mgraphics.set_source_rgba(0.10, 0.11, 0.14, 1.0);
    mgraphics.rectangle(0, 0, W, H);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.96, 0.68, 0.24, 0.9);
    mgraphics.rectangle(0, 0, W * 0.55, 2);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.48, 0.88, 0.65, 0.9);
    mgraphics.rectangle(W * 0.55, 0, W * 0.45, 2);
    mgraphics.fill();
    drawCard(6, 22, 178, 141);
    drawCard(190, 22, 150, 141);
    drawCard(346, 22, 134, 141);
    drawCard(486, 22, 110, 141);
    drawCard(602, 22, 112, 141);
}

// ================================================================ LOM helpers + status
var st = {
    ready: false,
    lastOk: 0,
    wasConnected: false,
    seq: -1,
    busy: false,
    busyAt: 0,
    syncBusy: false,
    tickCount: 0,
    lastSnapSig: "",
    snap: null
};
var pollTask = null;

var STATUS_MAX = 72;   // what the 100 x 52 CRITIC STATUS box shows (4 lines); Max's console gets the whole text

function postStatus(msg) {
    if (dead || IS_WIN) return;
    var s = String(msg);
    if (s.length > STATUS_MAX) {
        post("HypnoRemix: " + s + "\n");
        s = s.slice(0, STATUS_MAX - 3) + "...";
    }
    outlet(2, "set", s);
}

function sendJson(tag, obj) {
    outlet(0, tag, JSON.stringify(obj));
}

function connected() {
    return st.lastOk > 0 && (now() - st.lastOk < 3500);
}

// Live's track fader, read back from Live 12 itself (2026-12-19, every value below shown as Live displays it):
// linear 0.025 per dB from -18 dB (0.40) to +6 dB (1.0), 0 dB = 0.85; from 0.40 down to 0.03 (-60.9 dB) it follows
// dB = -200 v^2 + 202 v - 66.8 to Live's 0.1 dB display (0.30 = -24.2, 0.15 = -41.0, 0.10 = -48.6, 0.05 = -57.2);
// below that, straight lines through Live's own readings (0.02 = -63.37, 0.01 = -66.4) to -70 dB at 0.
var LIVE_LOW = [[0.0, -70.0], [0.01, -66.4], [0.02, -63.373], [0.03, -60.92]];

function dbToLiveGain(db) {
    if (db <= -70.0) return 0.0;
    if (db >= 6.0) return 1.0;
    if (db >= -18.0) return 0.85 + db * 0.025;
    if (db >= -60.92) return (202.0 - Math.sqrt(202.0 * 202.0 - 800.0 * (66.8 + db))) / 400.0;
    for (var i = 1; i < LIVE_LOW.length; i++) {
        var a = LIVE_LOW[i - 1], b = LIVE_LOW[i];
        if (db <= b[1]) return a[0] + (b[0] - a[0]) * (db - a[1]) / (b[1] - a[1]);
    }
    return 0.03;
}

function liveGainToDb(val) {
    if (val <= 0.0) return -70.0;
    if (val >= 1.0) return 6.0;
    if (val >= 0.40) return (val - 0.85) / 0.025;
    if (val >= 0.03) return -200.0 * val * val + 202.0 * val - 66.8;
    for (var i = 1; i < LIVE_LOW.length; i++) {
        var a = LIVE_LOW[i - 1], b = LIVE_LOW[i];
        if (val <= b[0]) return a[1] + (b[1] - a[1]) * (val - a[0]) / (b[0] - a[0]);
    }
    return -60.92;
}

function nameOf(api) {
    try {
        var v = api.get("name");
        return (v instanceof Array) ? v.join(" ") : String(v || "");
    } catch (e) { return ""; }
}

function readNum(api, prop, fallback) {
    try {
        var v = parseFloat(api.get(prop));
        return isNaN(v) ? fallback : v;
    } catch (e) { return fallback; }
}

function readBool(api, prop) {
    try {
        return parseInt(api.get(prop), 10) ? true : false;
    } catch (e) { return false; }
}

function readStr(api, prop) {
    try {
        var v = api.get(prop);
        return (v instanceof Array) ? v.join(" ") : String(v || "");
    } catch (e) { return ""; }
}

function collectAudioClips(trackPath, trackName) {
    var clips = [];
    try {
        var trk = new LiveAPI(trackPath);
        // a group track has no arrangement clips, and asking logs an error in Max's console on every sync
        if (readBool(trk, "is_foldable")) return clips;
        var arrIds = trk.get("arrangement_clips");
        if (arrIds && arrIds.length >= 2) {
            for (var i = 0; i + 1 < arrIds.length && clips.length < 24; i += 2) {
                var clip = new LiveAPI("id " + arrIds[i + 1]);
                if (!clip || !clip.id || clip.id == "0") continue;
                if (!readBool(clip, "is_audio_clip")) continue;
                var fp = readStr(clip, "file_path");
                if (!fp) continue;
                var stB = readNum(clip, "start_time", 0.0);
                var enB = readNum(clip, "end_time", stB + 4.0);
                clips.push({
                    track: trackName,
                    name: nameOf(clip),
                    file_path: fp,
                    start_time: Math.round(stB * 10000) / 10000,
                    end_time: Math.round(enB * 10000) / 10000,
                    length: Math.round(Math.max(0.0, enB - stB) * 10000) / 10000,
                    muted: readBool(clip, "muted"),
                    is_arrangement: true
                });
            }
        }
        var ns = Math.min(16, trk.getcount("clip_slots"));
        for (var s = 0; s < ns && clips.length < 32; s++) {
            var cs = new LiveAPI(trackPath + " clip_slots " + s);
            if (!cs || !readBool(cs, "has_clip")) continue;
            var sc = new LiveAPI(cs.unquotedpath + " clip");
            if (!sc || !readBool(sc, "is_audio_clip")) continue;
            var sfp = readStr(sc, "file_path");
            if (!sfp) continue;
            var clen = readNum(sc, "length", 4.0);
            clips.push({
                track: trackName,
                name: nameOf(sc),
                file_path: sfp,
                start_time: 0.0,
                end_time: Math.round(clen * 10000) / 10000,
                length: Math.round(clen * 10000) / 10000,
                muted: readBool(sc, "muted"),
                is_arrangement: false,
                slot_index: s
            });
        }
    } catch (e) { }
    return clips;
}

function getTracksSummary() {
    var song = new LiveAPI("live_set");
    var trackIds = song.get("tracks");
    var tracks = [];
    for (var i = 0; i < trackIds.length; i += 2) {
        var tid = trackIds[i + 1];
        var idx = i / 2;
        var tr = new LiveAPI("live_set tracks " + idx);
        var vol = new LiveAPI("live_set tracks " + idx + " mixer_device volume");
        var pan = new LiveAPI("live_set tracks " + idx + " mixer_device panning");
        var name = String(tr.get("name"));
        var volVal = Number(vol.get("value"));
        var grp = tr.get("group_track");
        var groupId = (grp && grp.length >= 2 && Number(grp[1]) !== 0) ? grp[1] : null;
        var dbNow = Math.round(liveGainToDb(volVal) * 10) / 10;
        tracks.push({
            index: idx,
            id: tid,
            group_id: groupId,
            baseline_db: (baseline[String(tid)] !== undefined) ? baseline[String(tid)] : dbNow,
            name: name,
            is_remix: name.indexOf(REMIX_PREFIX) === 0,
            is_foldable: Number(tr.get("is_foldable")) === 1,
            mute: Number(tr.get("mute")) === 1,
            solo: Number(tr.get("solo")) === 1,
            volume_norm: volVal,
            volume_db: dbNow,
            pan: Math.round(Number(pan.get("value")) * 100) / 100
        });
    }
    return {
        tempo: Number(song.get("tempo")),
        signature_numerator: Number(song.get("signature_numerator")),
        signature_denominator: Number(song.get("signature_denominator")),
        song_length_beats: Number(song.get("song_length")),
        loop_start_beats: Number(song.get("loop_start")),
        loop_length_beats: Number(song.get("loop_length")),
        loop_on: Number(song.get("loop")) === 1,
        current_time_beats: Number(song.get("current_song_time")),
        tracks: tracks
    };
}

function inspect_set() {
    try {
        var info = getTracksSummary();
        sendJson("set_info", info);
        postStatus("Connected (" + Math.round(info.tempo) + " BPM, " + info.tracks.length + " tracks)");
    } catch (e) {
        sendJson("error", {op: "inspect_set", message: String(e)});
        postStatus("LOM error: " + String(e));
    }
}

function takeSnapshot() {
    var tracks = getTracksSummary().tracks;
    mixSnapshot = tracks;
    baseline = {};
    for (var i = 0; i < tracks.length; i++) {
        baseline[String(tracks[i].id)] = liveGainToDb(tracks[i].volume_norm);
    }
}

// Saved once: pressing Generate or Ratchet again keeps the ORIGINAL mix, so Restore always goes back to before the first change.
function snapshot_mix() {
    try {
        if (mixSnapshot) {
            sendJson("snapshot_kept", {count: mixSnapshot.length});
            postStatus("Original mix already saved - Restore Mix goes back to it");
            return;
        }
        takeSnapshot();
        sendJson("snapshot_saved", {count: mixSnapshot.length});
        postStatus("Saved mix snapshot (" + mixSnapshot.length + " tracks)");
    } catch (e) {
        sendJson("error", {op: "snapshot_mix", message: String(e)});
    }
}

// Where is this snapshot track now? By Live id (survives reorder and delete); else the same name at the same index.
function findSnapshotTrack(item, idToIndex) {
    var key = String(item.id);
    if (idToIndex.hasOwnProperty(key)) return idToIndex[key];
    var tr = new LiveAPI("live_set tracks " + item.index);
    if (tr && tr.id && tr.id != "0" && String(tr.get("name")) === item.name) return item.index;
    return -1;
}

function restore_mix() {
    if (!mixSnapshot) {
        postStatus("No mix snapshot saved yet");
        return;
    }
    try {
        var restored = 0, skipped = 0;
        var song = new LiveAPI("live_set");
        var ids = song.get("tracks");
        var idToIndex = {};
        for (var k = 0; k + 1 < ids.length; k += 2) idToIndex[String(ids[k + 1])] = k / 2;
        for (var i = 0; i < mixSnapshot.length; i++) {
            var item = mixSnapshot[i];
            var idx = findSnapshotTrack(item, idToIndex);
            if (idx < 0) { skipped++; continue; }
            var tr = new LiveAPI("live_set tracks " + idx);
            tr.set("mute", item.mute ? 1 : 0);
            var vol = new LiveAPI("live_set tracks " + idx + " mixer_device volume");
            var pan = new LiveAPI("live_set tracks " + idx + " mixer_device panning");
            vol.set("value", item.volume_norm);
            pan.set("value", item.pan);
            restored++;
        }
        mixSnapshot = null;   // the next change takes a fresh snapshot
        baseline = {};
        sendJson("mix_restored", {count: restored, skipped: skipped});
        postStatus("Restored original mix (" + restored + " tracks" + (skipped ? ", " + skipped + " no longer in the set" : "") + ")");
    } catch (e) {
        sendJson("error", {op: "restore_mix", message: String(e)});
        postStatus("Restore failed: " + String(e));
    }
}

function toggle_ab(enableRemix) {
    try {
        var info = getTracksSummary();
        var mutedCount = 0;
        var muteVal = Number(enableRemix) ? 0 : 1;
        for (var i = 0; i < info.tracks.length; i++) {
            if (info.tracks[i].is_remix) {
                var tr = new LiveAPI("live_set tracks " + info.tracks[i].index);
                tr.set("mute", muteVal);
                mutedCount++;
            }
        }
        postStatus(Number(enableRemix) ? ("A/B: Remix ON (" + mutedCount + " layers)") : ("A/B: Original Mix (" + mutedCount + " layers muted)"));
    } catch (e) {
        postStatus("A/B error: " + String(e));
    }
}

function add_remix_tracks(jsonStr) {
    try {
        var payload = JSON.parse(jsonStr);
        var layers = payload.layers || [];
        var midiClips = payload.midi_clips || [];
        var song = new LiveAPI("live_set");
        var added = [];

        if (!mixSnapshot) {
            takeSnapshot();
        }

        for (var i = 0; i < layers.length; i++) {
            var layer = layers[i];
            var desiredName = REMIX_PREFIX + String(layer.name || ("Layer " + (i + 1)));
            song.call("create_audio_track", -1);
            var curIds = song.get("tracks");
            var newIdx = (curIds.length / 2) - 1;
            var tr = new LiveAPI("live_set tracks " + newIdx);
            tr.set("name", desiredName);

            if (typeof layer.gain_db === "number") {
                var vol = new LiveAPI("live_set tracks " + newIdx + " mixer_device volume");
                vol.set("value", dbToLiveGain(layer.gain_db));
                baseline[String(tr.id)] = layer.gain_db;   // moves on this layer stay within +-3 dB of where it started
            }
            if (typeof layer.pan === "number") {
                var pan = new LiveAPI("live_set tracks " + newIdx + " mixer_device panning");
                pan.set("value", Math.max(-1.0, Math.min(1.0, layer.pan)));
            }

            var placedMode = "track_only";
            if (layer.wav_path) {
                var startBeats = typeof layer.start_beats === "number" ? layer.start_beats : 0.0;
                try {
                    tr.call("create_audio_clip", String(layer.wav_path), startBeats);
                    placedMode = "arrangement";
                } catch (arrErr) {
                    try {
                        var slot = new LiveAPI("live_set tracks " + newIdx + " clip_slots 0");
                        slot.call("create_clip", String(layer.wav_path));
                        placedMode = "session_fallback";
                    } catch (sessErr) {
                        placedMode = "manual_drop_needed";
                    }
                }
            }
            added.push({index: newIdx, name: desiredName, kind: "audio", placed: placedMode});
        }

        for (var m = 0; m < midiClips.length; m++) {
            var mc = midiClips[m];
            var midiName = String(mc.track_name || (REMIX_PREFIX + (mc.name || ("64-Pad Kit " + (m + 1)))));
            if (midiName.indexOf(REMIX_PREFIX) !== 0) {
                midiName = REMIX_PREFIX + midiName;
            }
            song.call("create_midi_track", -1);
            var curMidiIds = song.get("tracks");
            var midiIdx = (curMidiIds.length / 2) - 1;
            var mtr = new LiveAPI("live_set tracks " + midiIdx);
            mtr.set("name", midiName);

            var mStart = typeof mc.start_beats === "number" ? mc.start_beats : 0.0;
            var mLen = typeof mc.length_beats === "number" ? mc.length_beats : 16.0;
            var mPlaced = "track_only";
            var clipApi = null;

            try {
                mtr.call("create_midi_clip", mStart, mLen);
                var arrClips = mtr.get("arrangement_clips");
                if (arrClips && arrClips.length >= 2) {
                    var clipId = arrClips[arrClips.length - 1];
                    clipApi = new LiveAPI("id " + clipId);
                }
                mPlaced = "arrangement_midi";
            } catch (mArrErr) {
                try {
                    var mSlot = new LiveAPI("live_set tracks " + midiIdx + " clip_slots 0");
                    mSlot.call("create_clip", mLen);
                    clipApi = new LiveAPI("live_set tracks " + midiIdx + " clip_slots 0 clip");
                    mPlaced = "session_midi_fallback";
                } catch (mSessErr) {
                    mPlaced = "midi_track_only";
                }
            }

            var notesAdded = 0;
            if (clipApi && mc.notes && mc.notes.length) {
                var formatted = [];
                for (var k = 0; k < mc.notes.length; k++) {
                    var nt = mc.notes[k];
                    formatted.push({
                        pitch: Math.max(0, Math.min(127, Number(nt.pitch || 36))),
                        start_time: Number(nt.start_time || 0.0),
                        duration: Math.max(0.05, Number(nt.duration || 0.25)),
                        velocity: Math.max(1, Math.min(127, Number(nt.velocity || 100))),
                        mute: Boolean(nt.mute)
                    });
                }
                try {
                    clipApi.call("add_new_notes", {notes: formatted});
                    notesAdded = formatted.length;
                } catch (noteErr) {
                    try {
                        clipApi.call("add_new_notes", JSON.stringify({notes: formatted}));
                        notesAdded = formatted.length;
                    } catch (_ignore) {}
                }
            }
            added.push({
                index: midiIdx,
                name: midiName,
                kind: "midi",
                placed: mPlaced,
                notes_added: notesAdded,
                kit_json: mc.kit_json || null
            });
        }

        sendJson("tracks_added", {added: added});
        postStatus("Added " + added.length + " HypnoRemix tracks");
    } catch (e) {
        sendJson("error", {op: "add_remix_tracks", message: String(e)});
        postStatus("Add tracks error: " + String(e));
    }
}

function trackIndexForMove(mv, idToIndex) {
    if (mv.track_id !== undefined && mv.track_id !== null && idToIndex.hasOwnProperty(String(mv.track_id))) {
        return idToIndex[String(mv.track_id)];
    }
    return Number(mv.track_index);
}

function apply_mix_moves(jsonStr) {
    try {
        var payload = JSON.parse(jsonStr);
        var moves = payload.moves || [];
        var applied = [];
        if (!mixSnapshot) {
            takeSnapshot();
        }
        var song = new LiveAPI("live_set");
        var ids = song.get("tracks");
        var idToIndex = {};
        for (var k = 0; k + 1 < ids.length; k += 2) idToIndex[String(ids[k + 1])] = k / 2;
        for (var i = 0; i < moves.length; i++) {
            var mv = moves[i];
            var idx = trackIndexForMove(mv, idToIndex);
            if (isNaN(idx) || idx < 0) continue;
            var trk = new LiveAPI("live_set tracks " + idx);
            var key = String(trk.id);
            var vol = new LiveAPI("live_set tracks " + idx + " mixer_device volume");
            var curDb = liveGainToDb(Number(vol.get("value")));
            if (baseline[key] === undefined) baseline[key] = curDb;
            var delta = Math.max(-3.0, Math.min(3.0, Number(mv.delta_db || 0)));
            // the TOTAL change from the saved mix is limited to +-3 dB per track, however many passes run
            var lo = baseline[key] - MAX_TOTAL_DB, hi = baseline[key] + MAX_TOTAL_DB;
            var nextDb = Math.max(lo, Math.min(hi, curDb + delta));
            if (delta === 0 || (delta > 0 && nextDb < curDb) || (delta < 0 && nextDb > curDb)) nextDb = curDb; // never push the wrong way
            vol.set("value", dbToLiveGain(nextDb));
            if (typeof mv.pan === "number") {
                var pan = new LiveAPI("live_set tracks " + idx + " mixer_device panning");
                pan.set("value", Math.max(-1.0, Math.min(1.0, mv.pan)));
            }
            applied.push({track_index: idx, prev_db: Math.round(curDb * 10) / 10, next_db: Math.round(nextDb * 10) / 10});
        }
        sendJson("mix_moves_applied", {applied: applied});
        postStatus("Applied " + applied.length + " critic mix moves");
    } catch (e) {
        sendJson("error", {op: "apply_mix_moves", message: String(e)});
        postStatus("Mix move error: " + String(e));
    }
}

function start_capture(wavPath, startBeats) {
    try {
        var song = new LiveAPI("live_set");
        song.call("stop_playing");
        if (typeof startBeats === "number" && startBeats >= 0) {
            song.set("current_song_time", startBeats);
        }
        outlet(1, "open", String(wavPath));
        outlet(1, 1);
        song.call("start_playing");
        postStatus("Capturing live Master audio...");
    } catch (e) {
        sendJson("error", {op: "start_capture", message: String(e)});
    }
}

function stop_capture() {
    try {
        var song = new LiveAPI("live_set");
        song.call("stop_playing");
        outlet(1, 0);
        sendJson("capture_done", {ok: true});
        postStatus("Capture complete - analyzing...");
    } catch (e) {
        sendJson("error", {op: "stop_capture", message: String(e)});
    }
}

function open_web_studio() {
    outlet(0, "popout");
    postStatus("Opened Web Studio (/m4l-remixer)");
}

// ================================================================ /m4l-remixer 64-pad poller & executor
function scheduleTick() {
    if (dead || IS_WIN) return;
    outlet(0, "poll_tick");
}

function poll_tick() {
    tick();
}

function bang() {
    if (IS_WIN) { winStart(); return; }
    st.ready = true;
    syncLiveSet(true);
    if (!pollTask) {
        pollTask = new Task(scheduleTick, this);
        pollTask.interval = 900;
    }
    pollTask.repeat();
    redraw();
}

function loadbang() {
    if (IS_WIN) { winStart(); return; }
    redraw();
}

function notifydeleted() {
    dead = true;
    if (pollTask) pollTask.cancel();
    if (winSizeTask) winSizeTask.cancel();
    abortPending();
}

function request(method, path, body, done) {
    if (dead) return;
    var r = new XMLHttpRequest();
    pending.push(r);
    r.open(method, BASE + path);
    r.onreadystatechange = function () {
        if (this.readyState != 4) return;
        var k = pending.indexOf(this);
        if (k >= 0) pending.splice(k, 1);
        if (dead) return;
        var data = null;
        try { data = JSON.parse(this.responseText); } catch (e) { data = null; }
        if (data && this.status >= 200 && this.status < 300) {
            st.lastOk = now();
            st.wasConnected = true;
        }
        if (done) done(data, this.status);
    };
    if (body !== null && body !== undefined) {
        r.setRequestHeader("Content-Type", "application/json");
        r.send(JSON.stringify(body));
    } else {
        r.send();
    }
}

function readLiveSet() {
    if (!st.ready) return null;
    try {
        var song = new LiveAPI("live_set");
        if (!song || !song.id || song.id == "0") return null;
        var tempo = readNum(song, "tempo", 120.0);
        var sigNum = parseInt(readNum(song, "signature_numerator", 4), 10) || 4;
        var sigDen = parseInt(readNum(song, "signature_denominator", 4), 10) || 4;
        var playing = readBool(song, "is_playing");
        var beat = readNum(song, "current_song_time", 0.0);
        var loopOn = readBool(song, "loop");
        var loopStart = readNum(song, "loop_start", 0.0);
        var loopLen = readNum(song, "loop_length", 16.0);
        var selName = "";
        try {
            var sel = new LiveAPI("live_set view selected_track");
            if (sel && sel.id && sel.id != "0") selName = nameOf(sel);
        } catch (e0) { }

        var tracks = [];
        var allClips = [];
        var nt = Math.min(48, song.getcount("tracks"));
        for (var i = 0; i < nt; i++) {
            var tp = "live_set tracks " + i;
            var t = new LiveAPI(tp);
            if (!t || !t.id || t.id == "0") continue;
            var tName = nameOf(t);
            var tClips = collectAudioClips(tp, tName);
            for (var c = 0; c < tClips.length && allClips.length < 64; c++) {
                allClips.push(tClips[c]);
            }
            tracks.push({
                index: i,
                kind: "track",
                name: tName,
                is_group: readBool(t, "is_foldable"),
                has_midi_input: readBool(t, "has_midi_input"),
                mute: readBool(t, "mute"),
                solo: readBool(t, "solo"),
                arm: false,
                volume: 0.85,
                panning: 0.0,
                devices: [],
                audio_clips: tClips
            });
        }
        return {
            tempo: Math.round(tempo * 100) / 100,
            signature_numerator: sigNum,
            signature_denominator: sigDen,
            time_signature: sigNum + "/" + sigDen,
            is_playing: playing,
            current_song_time: Math.round(beat * 1000) / 1000,
            loop: loopOn,
            loop_start: Math.round(loopStart * 10000) / 10000,
            loop_length: Math.round(loopLen * 10000) / 10000,
            selected_track: selName,
            track_count: tracks.length,
            tracks: tracks,
            return_tracks: [],
            audio_clips: allClips
        };
    } catch (e) {
        return null;
    }
}

function syncLiveSet(force) {
    if (dead || IS_WIN || !st.ready) return;
    var snap = readLiveSet();
    if (!snap) return;
    st.snap = snap;
    var sig = JSON.stringify(snap);
    if (!force && sig == st.lastSnapSig) return;
    if (st.syncBusy && !force) return;
    st.lastSnapSig = sig;
    st.syncBusy = true;
    request("POST", "/api/m4l/context", snap, function (d) {
        st.syncBusy = false;
        if (force && d && d.ok) postStatus("Synced " + snap.audio_clips.length + " audio clips");
    });
}

function findTrackApi(target, indexHint) {
    var song = new LiveAPI("live_set");
    var name = String(target || "").trim();
    var n = song.getcount("tracks");
    if (name) {
        for (var i = 0; i < n; i++) {
            var t = new LiveAPI("live_set tracks " + i);
            if (nameOf(t) == name) return t;
        }
        var low = name.toLowerCase();
        for (var k = 0; k < n; k++) {
            var tk = new LiveAPI("live_set tracks " + k);
            if (nameOf(tk).toLowerCase() == low) return tk;
        }
    }
    if (typeof indexHint == "number" && indexHint >= 0 && indexHint < n) {
        return new LiveAPI("live_set tracks " + indexHint);
    }
    return null;
}

function writeMidiNotes(clipApi, notes) {
    var clean = [];
    for (var i = 0; i < notes.length; i++) {
        var n = notes[i];
        if (!n) continue;
        var pitch = Math.max(0, Math.min(127, Math.round(parseFloat(n.pitch))));
        if (isNaN(pitch)) continue;
        var stTime = Math.max(0.0, Math.round((parseFloat(n.start_time !== undefined ? n.start_time : n.start_beat) || 0.0) * 10000) / 10000);
        var dur = Math.max(0.02, Math.round((parseFloat(n.duration !== undefined ? n.duration : n.length_beats) || 0.25) * 10000) / 10000);
        var vel = Math.max(1, Math.min(127, Math.round(parseFloat(n.velocity !== undefined ? n.velocity : 96) || 96)));
        var mt = n.mute ? 1 : 0;
        clean.push({pitch: pitch, start_time: stTime, duration: dur, velocity: vel, mute: mt});
    }
    var payload = {notes: clean};
    try { clipApi.call("add_new_notes", payload); return clean.length; } catch (e1) { }
    try { clipApi.call("add_new_notes", JSON.stringify(payload)); return clean.length; } catch (e2) { }
    clipApi.call("set_notes");
    clipApi.call("notes", clean.length);
    for (var j = 0; j < clean.length; j++) {
        var m = clean[j];
        clipApi.call("note", m.pitch, m.start_time.toFixed(4), m.duration.toFixed(4), m.velocity, m.mute);
    }
    clipApi.call("done");
    return clean.length;
}

function execCmd(c) {
    if (!st.ready || !c) return;
    var act = String(c.action || c.type || "");
    var ok = true;
    var detail = "";
    try {
        var song = new LiveAPI("live_set");
        if (act == "create_midi_track") {
            var insIdx = (typeof c.insert_index == "number") ? c.insert_index : -1;
            song.call("create_midi_track", insIdx);
            var cnt = song.getcount("tracks");
            var createdIdx = (insIdx >= 0 && insIdx < cnt) ? insIdx : Math.max(0, cnt - 1);
            var trk = new LiveAPI("live_set tracks " + createdIdx);
            if (c.name && trk && trk.id && trk.id != "0") trk.set("name", String(c.name));
            var view = new LiveAPI("live_set view");
            if (trk && trk.id && trk.id != "0") view.set("selected_track", "id", trk.id);
            detail = "Created MIDI track " + (c.name || nameOf(trk));
        } else if (act == "create_midi_clip") {
            var mcTrk = findTrackApi(c.track, c.index);
            if (!mcTrk) throw "track not found: " + c.track;
            var nSlots = mcTrk.getcount("clip_slots");
            var slotIdx = (typeof c.slot_index == "number" && c.slot_index >= 0) ? c.slot_index : -1;
            if (slotIdx < 0) {
                for (var si = 0; si < nSlots; si++) {
                    var csCheck = new LiveAPI(mcTrk.unquotedpath + " clip_slots " + si);
                    if (!readBool(csCheck, "has_clip")) { slotIdx = si; break; }
                }
            }
            var slotApi = (slotIdx >= 0) ? new LiveAPI(mcTrk.unquotedpath + " clip_slots " + slotIdx) : null;
            if (slotIdx < 0 || !slotApi || !slotApi.id || slotApi.id == "0") {
                new LiveAPI("live_set").call("create_scene", -1);
                slotIdx = Math.max(0, mcTrk.getcount("clip_slots") - 1);
                slotApi = new LiveAPI(mcTrk.unquotedpath + " clip_slots " + slotIdx);
            }
            if (!slotApi || !slotApi.id || slotApi.id == "0") throw "clip slot unavailable";
            if (readBool(slotApi, "has_clip")) {
                if (c.overwrite === true) {
                    slotApi.call("delete_clip");
                } else {
                    var emptyIdx = -1;
                    var curSlots = mcTrk.getcount("clip_slots");
                    for (var ei = 0; ei < curSlots; ei++) {
                        var csEmpty = new LiveAPI(mcTrk.unquotedpath + " clip_slots " + ei);
                        if (!readBool(csEmpty, "has_clip")) { emptyIdx = ei; break; }
                    }
                    if (emptyIdx < 0) {
                        new LiveAPI("live_set").call("create_scene", -1);
                        emptyIdx = Math.max(0, mcTrk.getcount("clip_slots") - 1);
                    }
                    slotIdx = emptyIdx;
                    slotApi = new LiveAPI(mcTrk.unquotedpath + " clip_slots " + slotIdx);
                    if (!slotApi || !slotApi.id || slotApi.id == "0" || readBool(slotApi, "has_clip")) {
                        throw "clip slot occupied";
                    }
                }
            }
            var lenBeats = Math.max(0.25, parseFloat(c.length_beats) || 16.0);
            slotApi.call("create_clip", lenBeats);
            var clipApi = new LiveAPI(slotApi.unquotedpath + " clip");
            if (c.clip_name) clipApi.set("name", String(c.clip_name));
            var wrote = (c.notes && c.notes.length) ? writeMidiNotes(clipApi, c.notes) : 0;
            detail = "64-Pad clip on " + nameOf(mcTrk) + " (" + wrote + " notes)";
        } else if (act == "fire_clip_slot") {
            var fcTrk = findTrackApi(c.track, c.index);
            if (!fcTrk) throw "track not found";
            new LiveAPI(fcTrk.unquotedpath + " clip_slots " + (parseInt(c.slot_index, 10) || 0)).call("fire");
            detail = "Fired clip slot";
        } else if (act == "select_track") {
            var sTrk = findTrackApi(c.track, c.index);
            if (!sTrk) throw "track not found";
            new LiveAPI("live_set view").set("selected_track", "id", sTrk.id);
            detail = "Selected " + nameOf(sTrk);
        } else if (act == "set_tempo") {
            var bpm = Math.max(20.0, Math.min(999.0, parseFloat(c.bpm !== undefined ? c.bpm : c.tempo)));
            song.set("tempo", bpm);
            detail = "Tempo " + bpm + " BPM";
        } else {
            ok = false;
            detail = "unsupported remixer action: " + act;
        }
    } catch (e) {
        ok = false;
        detail = String(e);
    }
    postStatus(ok ? detail : ("Error: " + detail));
    if (c.id !== undefined) {
        request("POST", "/api/m4l/ack", {id: c.id, ok: ok, detail: detail}, null);
    }
}

function tick() {
    if (dead || IS_WIN) return;
    st.tickCount++;
    if (!connected()) st.wasConnected = false;
    // the app is closed: ask every 5th tick (4.5 s) instead of every 0.9 s, so Max's log is not one refused
    // connection after another; once it answers, every tick again
    var due = connected() || st.tickCount % 5 === 1;
    if (due && !(st.busy && now() - st.busyAt < 3000)) {
        st.busy = true;
        st.busyAt = now();
        request("GET", "/api/m4l/poll?role=remixer&since=" + st.seq, null, function (d) {
            st.busy = false;
            if (!d) return;
            var first = st.seq < 0;
            var ranCmd = false;
            if (typeof d.seq == "number" && first) {
                st.seq = d.seq;
            } else if (d.cmds && d.cmds.length) {
                for (var i = 0; i < d.cmds.length; i++) {
                    var cmd = d.cmds[i];
                    if (typeof cmd.id == "number" && cmd.id > st.seq) {
                        execCmd(cmd);
                        st.seq = cmd.id;
                        ranCmd = true;
                    }
                }
            } else if (typeof d.seq == "number" && d.seq > st.seq) {
                st.seq = d.seq;
            }
            if (ranCmd || d.need_sync) syncLiveSet(true);
        });
    }
    if (st.ready && (st.tickCount % 7 === 0)) {
        syncLiveSet(false);
    }
}
"""


def render_js(port=None):
    """Render `hypnoremix_live.js` with the active local app port and geometry."""
    p = app_port() if port is None else int(port)
    return (
        JS.replace("__PORT__", str(p))
        .replace("__W__", str(W))
        .replace("__H__", str(H))
        .replace("__WIN_X__", str(WIN_X))
        .replace("__WIN_Y__", str(WIN_Y))
        .replace("__WIN_W__", str(WIN_W))
        .replace("__WIN_H__", str(WIN_H))
    )


def build_patch(patch, port=None):
    """Transform a blank Max Audio Effect patcher dict into the unified HypnoRemix 720x169 device."""
    use_port = app_port() if port is None else int(port)
    url = f"http://127.0.0.1:{use_port}/m4l-remixer"
    p = patch["patcher"]

    boxes, lines = [], []
    counter = [0]
    cur = {"sec": "ui", "i": 0}
    sec_y = {"ui": 20, "audio": 420, "ctrl": 600, "lom": 820, "node": 1020}

    def section(name):
        cur["sec"], cur["i"] = name, 0

    def pos():
        i = cur["i"]
        cur["i"] += 1
        return [20 + (i % 8) * 140, sec_y[cur["sec"]] + (i // 8) * 36, 130, 22]

    def next_id():
        counter[0] += 1
        return f"obj-{counter[0]}"

    def src_tuple(x):
        return x if isinstance(x, tuple) else (x, 0)

    def conn(src, dst, di=0):
        s = src_tuple(src)
        lines.append({"patchline": {"destination": [dst, di], "source": [s[0], s[1]]}})

    def box(d):
        bid = next_id()
        item = dict(d, id=bid)
        boxes.append({"box": item})
        return bid

    def obj(text, *ins, nin=2, nout=1, ot=None, cls="newobj", **kw):
        d = {
            "maxclass": cls,
            "numinlets": nin,
            "numoutlets": nout,
            "outlettype": ot if ot is not None else ([""] * nout),
            "patching_rect": pos(),
            "text": text,
        }
        d.update(kw)
        bid = box(d)
        for k, s in enumerate(ins):
            if s is not None:
                conn(s, bid, k)
        return bid

    def msg(text, *ins):
        return obj(text, *ins, nin=2, nout=1, cls="message")

    def label(text, x, y, w, h=15, size=10.0, bold=False, color=None, just=0):
        return box({
            "maxclass": "comment",
            "numinlets": 1,
            "numoutlets": 0,
            "outlettype": [],
            "patching_rect": pos(),
            "presentation": 1,
            "presentation_rect": [x, y, w, h],
            "text": text,
            "fontsize": size,
            "fontface": 1 if bold else 0,
            "textjustification": just,
            "textcolor": color or [0.85, 0.88, 0.94, 1.0],
        })

    def live_menu(varname, longname, items, init, x, y, w, h=18):
        return box({
            "maxclass": "live.menu",
            "numinlets": 1,
            "numoutlets": 3,
            "outlettype": ["", "", "float"],
            "patching_rect": pos(),
            "presentation": 1,
            "presentation_rect": [x, y, w, h],
            "parameter_enable": 1,
            "varname": varname,
            "saved_attribute_attributes": {
                "valueof": {
                    "parameter_enum": items,
                    "parameter_initial": [init],
                    "parameter_initial_enable": 1,
                    "parameter_longname": longname,
                    "parameter_mmax": len(items) - 1,
                    "parameter_shortname": varname,
                    "parameter_type": 2,
                }
            },
        })

    def live_dial(varname, longname, lo, hi, init, x, y, w=54, h=48, unit=5):
        return box({
            "maxclass": "live.dial",
            "numinlets": 1,
            "numoutlets": 2,
            "outlettype": ["", "float"],
            "patching_rect": pos(),
            "presentation": 1,
            "presentation_rect": [x, y, w, h],
            "parameter_enable": 1,
            "varname": varname,
            "saved_attribute_attributes": {
                "valueof": {
                    "parameter_initial": [init],
                    "parameter_initial_enable": 1,
                    "parameter_longname": longname,
                    "parameter_mmax": hi,
                    "parameter_mmin": lo,
                    "parameter_shortname": varname,
                    "parameter_type": 0,
                    "parameter_unitstyle": unit,
                }
            },
        })

    def live_toggle(varname, longname, text_off, text_on, init, x, y, w, h=18, mode=1, active_bg=None):
        d = {
            "maxclass": "live.text",
            "numinlets": 1,
            "numoutlets": 2,
            "outlettype": ["", ""],
            "patching_rect": pos(),
            "presentation": 1,
            "presentation_rect": [x, y, w, h],
            "parameter_enable": 1,
            "mode": mode,
            "text": text_off,
            "texton": text_on,
            "fontsize": 9.5,
            "varname": varname,
            "saved_attribute_attributes": {
                "valueof": {
                    "parameter_enum": [text_off, text_on],
                    "parameter_initial": [init],
                    "parameter_initial_enable": 1,
                    "parameter_longname": longname,
                    "parameter_mmax": 1,
                    "parameter_shortname": varname,
                    "parameter_type": 2,
                }
            },
        }
        if active_bg:
            d["activebgcolor"] = active_bg
            d["activebgoncolor"] = active_bg
        return box(d)

    def live_numbox(varname, longname, lo, hi, init, x, y, w=44, h=18):
        return box({
            "maxclass": "live.numbox",
            "numinlets": 1,
            "numoutlets": 2,
            "outlettype": ["", "float"],
            "patching_rect": pos(),
            "presentation": 1,
            "presentation_rect": [x, y, w, h],
            "parameter_enable": 1,
            "varname": varname,
            "saved_attribute_attributes": {
                "valueof": {
                    "parameter_initial": [init],
                    "parameter_initial_enable": 1,
                    "parameter_longname": longname,
                    "parameter_mmax": hi,
                    "parameter_mmin": lo,
                    "parameter_shortname": varname,
                    "parameter_type": 1,
                    "parameter_unitstyle": 0,
                }
            },
        })

    # --- UI Presentation (720 x 169, zero overlaps among non-jsui widgets) ---
    section("ui")
    box({
        "maxclass": "jsui",
        "filename": JS_NAME,
        "border": 0,
        "numinlets": 1,
        "numoutlets": 3,
        "outlettype": ["", "", ""],
        "parameter_enable": 0,
        "patching_rect": pos(),
        "presentation": 1,
        "presentation_rect": [0.0, 0.0, float(W), float(H)],
        # Max's background layer: as the first box, the card backdrop was drawn over every control in Live 12
        "background": 1,
    })
    hdr_col = [0.96, 0.68, 0.24, 1.0]
    label("HYPNOREMIX  ·  AI Remix, Critic Ratchet, HypnoMaster & 64-Pad", 10, 4, 402, 15, size=10.5, bold=True, color=hdr_col)
    b_web = live_toggle("OpenWebStudio", "Open Web Studio (64-Pad)", "Open Web Studio", "Open Web Studio", 0, 418, 3, 128, 16, mode=0, active_bg=[0.30, 0.48, 0.78, 1.0])
    bridge_lbl = label("Bridge: Starting...", 554, 4, 156, 15, size=9.5, bold=True, color=[0.48, 0.88, 0.65, 1.0], just=2)

    # Column 1: STYLE & VIBE (x=6..184)
    label("STYLE & MOOD VIBE", 12, 26, 166, 14, size=9.0, bold=True, color=hdr_col)
    c_style = live_menu("Style", "Remix Style Preset", STYLES, 0, 12, 43, 166, 18)
    label("Reference / Mood Prompt", 12, 64, 166, 14, size=8.5, color=[0.70, 0.75, 0.84, 1.0])
    c_prompt = box({
        "maxclass": "textedit",
        "numinlets": 1,
        "numoutlets": 4,
        "outlettype": ["", "int", "", ""],
        "patching_rect": pos(),
        "presentation": 1,
        "presentation_rect": [12, 80, 166, 36],
        "fontsize": 9.5,
        "text": "Warm felt piano + shimmer pads",
        "bgcolor": [0.09, 0.10, 0.13, 1.0],
        "textcolor": [0.92, 0.94, 0.98, 1.0],
        "bordercolor": [0.28, 0.33, 0.42, 1.0],
        "keymode": 1,
    })
    label("Speed Tier", 12, 120, 74, 14, size=8.5, color=[0.70, 0.75, 0.84, 1.0])
    c_speed = live_menu("Speed", "Remix Speed Tier", SPEEDS, 1, 12, 136, 166, 18)

    # Column 2: REMIX LAYERS (x=190..340)
    label("REMIX LAYERS", 196, 26, 138, 14, size=9.0, bold=True, color=hdr_col)
    c_depth = live_dial("Depth", "Remix Depth", 0, 100, 55, 200, 44, 54, 48, unit=5)
    c_vox = live_dial("VocalBal", "Vocal Balance", -6, 6, 0, 272, 44, 56, 48, unit=4)
    c_drums = live_toggle("Drums", "Add Companion Drums", "Drums", "Drums", 1, 198, 104, 64, 22)
    c_bass = live_toggle("Bass", "Add Companion Bass", "Bass", "Bass", 1, 268, 104, 64, 22)
    c_pads = live_toggle("Pads", "Add Pads and Arp", "Pads/Arp", "Pads/Arp", 1, 198, 132, 64, 22)
    c_risers = live_toggle("Risers", "Add Risers and FX", "Risers/FX", "Risers/FX", 1, 268, 132, 64, 22)

    # Column 3: REMIX & MIX (x=346..480)
    label("REMIX & MIX", 352, 26, 122, 14, size=9.0, bold=True, color=hdr_col)
    b_gen = live_toggle("Generate", "Generate Remix Tracks", "Generate Remix", "Generate Remix", 0, 354, 46, 118, 24, mode=0, active_bg=[0.90, 0.56, 0.16, 1.0])
    b_ratch = live_toggle("Ratchet", "Run Critic Mix Ratchet", "Mix + Critic Loop", "Mix + Critic Loop", 0, 354, 76, 118, 24, mode=0, active_bg=[0.22, 0.62, 0.86, 1.0])
    b_mast = live_toggle("Master", "Run HypnoMaster Export", "HypnoMaster MP3", "HypnoMaster MP3", 0, 354, 106, 118, 24, mode=0, active_bg=[0.24, 0.72, 0.46, 1.0])
    c_ab = live_toggle("ABRemix", "A/B Compare Original vs Remix", "A/B: Original", "A/B: Remix ON", 1, 354, 136, 118, 20, mode=1)

    # Column 4: TARGETS (x=486..596)
    label("TARGETS", 492, 26, 98, 14, size=9.0, bold=True, color=hdr_col)
    label("Critic Rounds", 492, 44, 98, 14, size=8.5, color=[0.70, 0.75, 0.84, 1.0])
    c_rounds = live_numbox("Rounds", "Critic Ratchet Rounds", 1, 5, 3, 494, 60, 94, 18)
    label("Master Target", 492, 82, 98, 14, size=8.5, color=[0.70, 0.75, 0.84, 1.0])
    # 104 px: "-11 LUFS (Balanced)" fits beside the menu arrow. x=490..594 stays inside this column's card (486..596).
    c_lufs = live_menu("Loudness", "Master Loudness Target", LOUDNESS, 1, 490, 98, 104, 18)
    c_tune = live_toggle("VocalTune", "Chord-Safe Vocal Tuning", "Tune: OFF", "Tune: Safe", 1, 494, 120, 94, 18, mode=1)
    b_rest = live_toggle("RestoreMix", "Restore Original Mix Snapshot", "Restore Mix", "Restore Mix", 0, 494, 141, 94, 16, mode=0)

    # Column 5: CRITIC STATUS (x=602..714)
    label("CRITIC STATUS", 608, 26, 100, 14, size=9.0, bold=True, color=hdr_col)
    status_lbl = label("Ready - drop on Master", 608, 44, 100, 52, size=8.5, color=[0.88, 0.91, 0.96, 1.0])
    score_lbl = label("Score --/10\nLUFS --", 606, 98, 106, 36, size=8.5, bold=True, color=[0.52, 0.90, 0.68, 1.0])
    b_ping = live_toggle("Reconnect", "Reconnect HypnoMix Daemon", "Sync Set", "Sync Set", 0, 608, 134, 100, 22, mode=0)

    # --- Audio path: bit-transparent stereo pass-through + sfrecord~ 2 Master tap ---
    section("audio")
    pin = obj("plugin~", nin=2, nout=2, ot=["signal", "signal"])
    obj("plugout~", (pin, 0), (pin, 1), nin=2, nout=0, ot=[])
    sfrec = obj("sfrecord~ 2", (pin, 0), (pin, 1), nin=2, nout=1, ot=["signal"])

    # --- Floating Web Studio (/m4l-remixer 64-Pad Slicer) subpatcher ---
    sub_patcher = {
        "fileversion": 1,
        "appversion": p.get("appversion", {"major": 8, "minor": 6, "revision": 2, "architecture": "x64", "modernui": 1}),
        "classnamespace": "box",
        "rect": [float(WIN_X), float(WIN_Y), float(WIN_W), float(WIN_H)],
        "toolbarvisible": 0,
        "enablehscroll": 0,
        "enablevscroll": 0,
        "gridonopen": 2,
        "statusbarvisible": 0,
        "default_fontsize": 12.0,
        "autosave": 0,
        "boxes": [
            {"box": {"id": "obj-1", "varname": "jweb1", "maxclass": "jweb", "disablefind": 0, "rendermode": 0, "url": url, "numinlets": 1, "numoutlets": 1, "outlettype": [""], "patching_rect": [0.0, 0.0, float(WIN_W), float(WIN_H)]}},
            {"box": {"id": "obj-2", "maxclass": "newobj", "numinlets": 1, "numoutlets": 2, "outlettype": ["", ""], "patching_rect": [20.0, 690.0, 175.0, 22.0], "text": f"js {JS_NAME} window"}},
            {"box": {"id": "obj-3", "maxclass": "newobj", "numinlets": 1, "numoutlets": 1, "outlettype": [""], "patching_rect": [20.0, 760.0, 69.0, 22.0], "text": "thispatcher", "save": ["#N", "thispatcher", ";", "#Q", "end", ";"]}},
            {"box": {"id": "obj-4", "maxclass": "newobj", "numinlets": 1, "numoutlets": 1, "outlettype": ["bang"], "patching_rect": [210.0, 690.0, 58.0, 22.0], "text": "loadbang"}},
            {"box": {"id": "obj-5", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""], "patching_rect": [210.0, 725.0, 480.0, 22.0], "text": 'window flags float, window flags grow, window flags nozoom, title "HypnoRemix Web Studio", window exec'}},
            {"box": {"id": "obj-6", "maxclass": "newobj", "numinlets": 0, "numoutlets": 1, "outlettype": [""], "patching_rect": [400.0, 690.0, 128.0, 22.0], "text": "r ---hypnomix_rem_win"}},
            {"box": {"id": "obj-7", "maxclass": "newobj", "numinlets": 1, "numoutlets": 3, "outlettype": ["bang", "int", "int"], "patching_rect": [20.0, 658.0, 83.0, 22.0], "text": "live.thisdevice"}},
            {"box": {"id": "obj-8", "maxclass": "inlet", "comment": "", "index": 1, "numinlets": 0, "numoutlets": 1, "outlettype": [""], "patching_rect": [550.0, 690.0, 30.0, 30.0]}},
            {"box": {"id": "obj-9", "maxclass": "newobj", "numinlets": 1, "numoutlets": 1, "outlettype": [""], "patching_rect": [112.0, 658.0, 56.0, 22.0], "text": "deferlow"}},
        ],
        "lines": [
            {"patchline": {"source": ["obj-4", 0], "destination": ["obj-5", 0]}},
            {"patchline": {"source": ["obj-5", 0], "destination": ["obj-3", 0]}},
            {"patchline": {"source": ["obj-4", 0], "destination": ["obj-9", 0]}},
            {"patchline": {"source": ["obj-7", 0], "destination": ["obj-9", 0]}},
            {"patchline": {"source": ["obj-9", 0], "destination": ["obj-2", 0]}},
            {"patchline": {"source": ["obj-1", 0], "destination": ["obj-2", 0]}},
            {"patchline": {"source": ["obj-3", 0], "destination": ["obj-2", 0]}},
            {"patchline": {"source": ["obj-6", 0], "destination": ["obj-2", 0]}},
            {"patchline": {"source": ["obj-2", 0], "destination": ["obj-3", 0]}},
            {"patchline": {"source": ["obj-2", 1], "destination": ["obj-1", 0]}},
        ],
    }

    # --- LOM & Node for Max bridge ---
    section("lom")
    lom = obj(f"js {JS_NAME}", nin=1, nout=3, ot=["", "", ""])
    conn((lom, 1), sfrec, 0)
    conn((lom, 2), status_lbl, 0)

    rt_lom = obj("route popout poll_tick", (lom, 0), nin=1, nout=3, ot=["", "", ""])
    msg_open = msg("open", (rt_lom, 0))
    pctrl = obj("pcontrol", msg_open, nin=1, nout=1, ot=[""])
    obj("p hypnoremix_web_window", pctrl, nin=1, nout=0, ot=[], patcher=sub_patcher)

    def_poll = obj("deferlow", (rt_lom, 1), nin=1, nout=1, ot=[""])
    msg_poll = msg("poll_tick", def_poll)
    conn(msg_poll, lom, 0)

    section("node")
    ns = obj("node.script hypnoremix_bridge.js @autostart 1", nin=1, nout=2, ot=["", ""])
    rt_out = obj("route lom status score bridge", (ns, 0), nin=1, nout=5, ot=["", "", "", "", ""])
    conn((rt_out, 0), lom, 0)
    conn((rt_out, 1), status_lbl, 0)
    conn((rt_out, 2), score_lbl, 0)
    conn((rt_out, 3), bridge_lbl, 0)

    prep_lom = obj("prepend lom_reply", (rt_lom, 2), nin=1, nout=1, ot=[""])
    conn(prep_lom, ns, 0)

    # --- Controls -> node.script / LOM ---
    section("ctrl")
    for src, key in (
        (c_style, "style_idx"),
        (c_speed, "speed_idx"),
        (c_depth, "depth"),
        (c_vox, "vocal_balance_db"),
        (c_drums, "drums"),
        (c_bass, "bass"),
        (c_pads, "pads"),
        (c_risers, "risers"),
        (c_rounds, "rounds"),
        (c_lufs, "loudness_idx"),
        (c_tune, "auto_tune"),
    ):
        prep = obj(f"prepend param {key}", (src, 0), nin=1, nout=1, ot=[""])
        conn(prep, ns, 0)

    prep_prompt = obj("prepend artist_prompt", (c_prompt, 0), nin=1, nout=1, ot=[""])
    conn(prep_prompt, ns, 0)

    conn(msg("action_generate", (b_gen, 0)), ns, 0)
    conn(msg("action_ratchet", (b_ratch, 0)), ns, 0)
    conn(msg("action_master", (b_mast, 0)), ns, 0)
    conn(msg("action_ping", (b_ping, 0)), ns, 0)

    conn(msg("toggle_ab $1", (c_ab, 0)), lom, 0)
    conn(msg("restore_mix", (b_rest, 0)), lom, 0)
    conn(msg("open_web_studio", (b_web, 0)), lom, 0)

    thisdev = obj("live.thisdevice", nin=1, nout=3, ot=["bang", "int", "int"])
    conn(msg("action_ping", (thisdev, 0)), ns, 0)
    def_boot = obj("deferlow", (thisdev, 0), nin=1, nout=1, ot=[""])
    conn(def_boot, lom, 0)

    return {
        "patcher": {
            "fileversion": 1,
            "appversion": p.get("appversion", {"major": 8, "minor": 6, "revision": 2, "architecture": "x64", "modernui": 1}),
            "classnamespace": "box",
            "rect": [60.0, 80.0, 1280.0, 760.0],
            "openinpresentation": 1,
            "devicewidth": float(W),
            "gridsize": [15.0, 15.0],
            "toolbarvisible": 1,
            "description": "HypnoRemix: Ableton Live AI Remix, Autonomous Listening Critic Ratchet, HypnoMaster & 64-Pad Slicer",
            "boxes": boxes,
            "lines": lines,
            "dependency_cache": [
                {"name": JS_NAME, "bootpath": ".", "type": "TEXT", "implicit": 1},
                {"name": "hypnoremix_bridge.js", "bootpath": ".", "type": "TEXT", "implicit": 1},
            ],
            "autosave": 0,
        }
    }


def build(out, tpl=None, port=None):
    """Build unified `HypnoRemix.amxd`, `.maxpat`, and sidecar scripts/server into `out`."""
    tpl_path = Path(tpl) if tpl else D.template()
    if not tpl_path or not tpl_path.exists():
        raise FileNotFoundError(
            "could not find Live's blank Max Audio Effect (is Ableton Live with Max for Live installed?); "
            "pass --template PATH to a 'Max Audio Effect.amxd'"
        )
    head, patch = D.read_amxd(tpl_path)
    out_dir = Path(out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    use_port = app_port() if port is None else int(port)

    (out_dir / JS_NAME).write_text(render_js(use_port), encoding="utf-8")
    bridge_txt = (ASSETS_DIR / "hypnoremix_bridge.js").read_text(encoding="utf-8")
    bridge_txt = bridge_txt.replace('"__PYTHON__"', json.dumps(sys.executable or ""))
    (out_dir / "hypnoremix_bridge.js").write_text(bridge_txt, encoding="utf-8")
    shutil.copy2(ASSETS_DIR / "hypnoremix_server.py", out_dir / "hypnoremix_server.py")
    shutil.copy2(ASSETS_DIR / "hypnoremix_dsp.py", out_dir / "hypnoremix_dsp.py")

    built_patch = build_patch(patch, port=use_port)
    (out_dir / MAXPAT_NAME).write_text(json.dumps(built_patch, indent=2), encoding="utf-8")
    D.write_amxd(out_dir / AMXD_NAME, head, built_patch)
    return out_dir


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="hypnomix remixerdevice",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--out", help="folder to write into (default: your Live User Library)")
    ap.add_argument("--template", help="a blank 'Max Audio Effect.amxd' (default: the one inside your Live)")
    ap.add_argument("--port", type=int, help="HypnoMix app port (default: HYPNOMIX_PORT or 8791)")
    a = ap.parse_args(argv)
    from hypnomix.install import user_library, user_library_words

    lib = user_library()
    max_fx_dir = lib / "Presets" / "Audio Effects" / "Max Audio Effect"
    out = a.out or (max_fx_dir / DEVICE_NAME)
    if not a.out and not lib.is_dir():
        sys.exit(f"no Live User Library at {user_library_words()}: say where to write with --out FOLDER")
    try:
        od = build(out, a.template, port=a.port)
    except (FileNotFoundError, ValueError) as e:
        sys.exit(str(e))
    if not a.out:
        retire_legacy_folder(max_fx_dir)
    print(
        f"wrote {od / AMXD_NAME}\n"
        f"      {od / JS_NAME}\n"
        f"      {od / 'hypnoremix_bridge.js'}\n"
        f"      {od / 'hypnoremix_server.py'}\n"
        f"      {od / 'hypnoremix_dsp.py'}   (keep together)"
    )
    print("In Live: drag HypnoRemix from the browser onto Master or any track.")


if __name__ == "__main__":
    main()
