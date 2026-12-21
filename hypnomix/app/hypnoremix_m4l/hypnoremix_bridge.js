// HypnoRemix — Node for Max Bridge
// Connects the HypnoRemix.amxd Max for Live patcher + hypnoremix_live.js LOM
// controller to the local HypnoMix Python daemon (http://127.0.0.1:56780).

const http = require("http");
const path = require("path");
const os = require("os");
const fs = require("fs");
const { spawn } = require("child_process");

let maxApi = null;
try {
    maxApi = require("max-api");
} catch (_err) {
    // Allows syntax/unit testing outside Max for Live
    maxApi = {
        addHandler: () => {},
        outlet: () => {},
        post: (...args) => console.log("[hypnoremix_bridge]", ...args),
    };
}

const SERVER_HOST = "127.0.0.1";
const SERVER_PORT = 56780;
const STYLES = [
    "Organic Indie Folk",
    "Spacey Trance Drift",
    "Hypnotic Astral Trance",
    "Widescreen Cinematic",
    "Lo-Fi Chill",
    "Boom-Bap Flip",
    "House / Deep Electronic",
    "Custom Artist Prompt",
];
const SPEEDS = ["Fast (Live)", "Medium (Studio)", "Slow (Deep)"];
const LOUDNESS_TARGETS = [-14.0, -11.0, -9.0];

function capturePath(kind) {
    const id = process.pid + "_" + Math.random().toString(36).slice(2, 8);
    return path.join(os.tmpdir(), `hypnoremix_${id}_${kind}.wav`).replace(/\\/g, "/");
}

const state = {
    style_idx: 0,
    artist_prompt: "",
    speed_idx: 1,
    depth: 55,
    drums: 1,
    bass: 1,
    pads: 1,
    risers: 1,
    vocal_balance_db: 0.0,
    rounds: 3,
    loudness_idx: 1,
    auto_tune: 1,
    last_set_info: null,
    // One private file per device instance (never a shared fixed /tmp name another song or device could reuse).
    last_capture_path: capturePath("critic"),
    master_capture_path: capturePath("master"),
    capture: null, // {kind, path, at}: the capture a master/critic run may use; null = nothing fresh
    capture_token: 0,
    capturing: false,
    pending_action: null,
    ratchet_remaining: 0,
};

const STATUS_MAX = 80; // what the device's 100 x 52 CRITIC STATUS box shows (4 lines)

// The device line drops Release Gate check ids ("[#6 tonal_balance_corridor] ") and is cut to fit the box;
// a cut message goes to Max's console whole.
function fitStatus(msg) {
    const s = String(msg).replace(/\[#\d+ [A-Za-z0-9_]+\]\s*/g, "").replace(/\s+/g, " ").trim();
    return s.length > STATUS_MAX ? s.slice(0, STATUS_MAX - 3).trimEnd() + "..." : s;
}

function setStatus(msg) {
    const s = fitStatus(msg);
    if (s !== String(msg)) maxApi.post(`HypnoRemix: ${msg}`);
    maxApi.outlet("status", "set", s);
}

function setScore(msg) {
    maxApi.outlet("score", "set", String(msg));
}

function setBridgeLabel(msg) {
    maxApi.outlet("bridge", "set", String(msg));
}

function httpJson(method, urlPath, bodyObj) {
    return new Promise((resolve, reject) => {
        const data = bodyObj ? Buffer.from(JSON.stringify(bodyObj), "utf8") : null;
        const req = http.request(
            {
                hostname: SERVER_HOST,
                port: SERVER_PORT,
                path: urlPath,
                method,
                timeout: 180000,
                headers: data
                    ? { "Content-Type": "application/json", "Content-Length": data.length }
                    : {},
            },
            (res) => {
                const chunks = [];
                res.on("data", (c) => chunks.push(c));
                res.on("end", () => {
                    const txt = Buffer.concat(chunks).toString("utf8");
                    try {
                        const parsed = JSON.parse(txt || "{}");
                        if (res.statusCode >= 400) {
                            reject(new Error(parsed.error || `HTTP ${res.statusCode}`));
                        } else {
                            resolve(parsed);
                        }
                    } catch (e) {
                        reject(new Error(`Invalid JSON (${res.statusCode}): ${txt.slice(0, 120)}`));
                    }
                });
            }
        );
        req.on("error", reject);
        req.on("timeout", () => {
            req.destroy();
            reject(new Error("HypnoMix daemon request timed out"));
        });
        if (data) req.write(data);
        req.end();
    });
}

// Python programs to try, in order: HYPNOREMIX_PYTHON, the one this device was built with, then python3 / python on PATH.
function pythonCandidates() {
    const list = [];
    const baked = "__PYTHON__";
    for (const c of [process.env.HYPNOREMIX_PYTHON, baked, "python3", "python"]) {
        if (!c || /^__.*__$/.test(c) || list.indexOf(c) >= 0) continue;
        if (path.isAbsolute(c) && !fs.existsSync(c)) continue;
        list.push(c);
    }
    return list;
}

// Starts one Python; resolves true when it launched, false when it could not (e.g. not installed). Never throws.
function spawnPython(pyBin, scriptPath) {
    return new Promise((resolve) => {
        let settled = false;
        const done = (ok) => { if (!settled) { settled = true; resolve(ok); } };
        let child;
        try {
            child = spawn(pyBin, [scriptPath, "--port", String(SERVER_PORT)], { detached: true, stdio: "ignore" });
        } catch (_e) {
            done(false);
            return;
        }
        child.on("error", () => done(false)); // ENOENT etc: without this listener Node for Max would crash
        child.on("spawn", () => { child.unref(); done(true); });
        setTimeout(() => { try { child.unref(); } catch (_e) {} done(true); }, 400); // older Node: no "spawn" event
    });
}

async function ensureServerRunning() {
    try {
        const h = await httpJson("GET", "/health");
        if (h && h.ok) {
            setBridgeLabel("Bridge: Ready");
            return true;
        }
    } catch (_e) {
        // Attempt auto-launch of local hypnoremix_server.py
    }
    setBridgeLabel("Bridge: Starting...");
    const scriptPath = path.join(__dirname, "hypnoremix_server.py");
    let launched = false;
    for (const pyBin of pythonCandidates()) {
        if (await spawnPython(pyBin, scriptPath)) {
            launched = true;
            break;
        }
    }
    if (!launched) {
        setBridgeLabel("Bridge: Offline (no Python)");   // one line in the 156 px box; the status line says what to do
        setStatus("Python not found \u2014 install Python 3 or start hypnoremix_server.py manually");
        return false;
    }
    for (let i = 0; i < 20; i++) {
        await new Promise((r) => setTimeout(r, 300));
        try {
            const h = await httpJson("GET", "/health");
            if (h && h.ok) {
                setBridgeLabel("Bridge: Ready");
                return true;
            }
        } catch (_e) {}
    }
    setBridgeLabel("Bridge: Offline");
    return false;
}

const SPEED_TIERS = ["fast", "medium", "slow"];

function currentConfig() {
    return {
        style: STYLES[state.style_idx] || STYLES[0],
        artist_prompt: state.artist_prompt,
        speed: SPEEDS[state.speed_idx] || SPEEDS[1],
        speed_tier: SPEED_TIERS[state.speed_idx] || "medium",
        depth: state.depth,
        auto_tune: Boolean(state.auto_tune),
        use_ai_critic: state.speed_idx === 2,
        export_sampler_kit: true,
        export_mp3: true,
        toggles: {
            drums: Boolean(state.drums),
            bass: Boolean(state.bass),
            pads: Boolean(state.pads),
            risers: Boolean(state.risers),
            auto_tune: Boolean(state.auto_tune),
        },
        vocal_balance_db: state.vocal_balance_db,
        target_lufs: LOUDNESS_TARGETS[state.loudness_idx] || -11.0,
        rounds: state.rounds,
    };
}

async function runGenerateRemix() {
    const ok = await ensureServerRunning();
    if (!ok) {
        setStatus("Daemon offline — run hypnoremix_server.py");
        return;
    }
    setStatus("Planning remix layers...");
    try {
        const res = await httpJson("POST", "/remix/generate", {
            set_info: state.last_set_info || { tempo: 120, tracks: [] },
            capture_wav: state.last_capture_path,
            config: currentConfig(),
        });
        if (res && res.ok === false) {
            setStatus(res.error || "Remix failed");
            return;
        }
        const hasAudio = Boolean(res.layers && res.layers.length);
        const hasMidi = Boolean(res.midi_clips && res.midi_clips.length);
        if (hasAudio || hasMidi) {
            maxApi.outlet("lom", "add_remix_tracks", JSON.stringify({
                layers: res.layers || [],
                midi_clips: res.midi_clips || [],
            }));
            const made = `Generated ${(res.layers || []).length} audio + ${(res.midi_clips || []).length} MIDI tracks`;
            setStatus(res.summary ? `${made}: ${res.summary}` : made);
        } else {
            setStatus(res.message || "No remix tracks generated");
        }
    } catch (err) {
        setStatus("Remix error: " + err.message);
    }
}

async function runCriticStep() {
    const ok = await ensureServerRunning();
    if (!ok) {
        setStatus("Daemon offline");
        return;
    }
    setStatus(`Listening critic pass (${state.rounds - state.ratchet_remaining + 1}/${state.rounds})...`);
    try {
        const res = await httpJson("POST", "/critic/ratchet", {
            set_info: state.last_set_info || { tempo: 120, tracks: [] },
            capture_wav: state.last_capture_path,
            config: currentConfig(),
            // what the last pass measured and moved: a move that changed nothing is not repeated (no wasted capture)
            previous: state.last_critic_progress || null,
        });
        state.last_critic_progress = (res && res.progress) || null;
        if (res && res.ok === false) {
            setStatus(res.error || (res.findings && res.findings[0]) || "Critic could not listen");
            state.pending_action = null;
            state.ratchet_remaining = 0;
            return;
        }
        // short lines, like the box's starting text; in Live 12 the box wraps "Score 8.2/10" after "Score", so it has room for 3
        setScore(`Score ${res.score || "--"}/10\nLUFS ${typeof res.lufs === "number" ? res.lufs.toFixed(1) : "n/a"}`);
        if (res.moves && res.moves.length) {
            maxApi.outlet("lom", "apply_mix_moves", JSON.stringify({ moves: res.moves }));
            // read the faders again, so the next pass sees where they are (and which already sit at the 3 dB limit)
            maxApi.outlet("lom", "inspect_set");
        }
        state.ratchet_remaining = Math.max(0, state.ratchet_remaining - 1);
        // "review" (or no moves left to try): what remains needs a hand fix, so don't capture again for nothing
        if (res.verdict === "pass" || res.verdict === "review" || !(res.moves && res.moves.length) || state.ratchet_remaining <= 0) {
            const notes = Array.isArray(res.findings) ? res.findings.map(String) : [];
            notes.forEach((n) => maxApi.post(`HypnoRemix critic: ${n}`));      // every note, in Max's console
            const top = res.verdict === "pass" ? (notes[0] || "") : (notes.find((n) => !/^All \d+ Release Gate/.test(n)) || notes[0] || "");
            const head = res.verdict === "review" ? "Ratchet done, fix by hand" : `Ratchet done: ${res.verdict || "complete"}`;
            setStatus(top ? `${head}: ${top}` : head);
            state.pending_action = null;
        } else {
            setStatus(`Refining mix (${state.ratchet_remaining} passes left)...`);
            setTimeout(() => triggerCapture("critic"), 1200);
        }
    } catch (err) {
        setStatus("Critic error: " + err.message);
        state.pending_action = null;
    }
}

function fmtDb(v, unit) {
    return typeof v === "number" ? `${v.toFixed(1)} ${unit}` : `n/a ${unit}`;
}

async function runMasterExport() {
    // Only a capture made for this master run is mastered: never a stale file from an earlier song or critic snippet.
    if (!state.capture || state.capture.kind !== "master" || !fs.existsSync(state.capture.path)) {
        setStatus("No fresh capture \u2014 press Master and let the whole song play");
        return;
    }
    const ok = await ensureServerRunning();
    if (!ok) {
        setStatus("Daemon offline");
        return;
    }
    const capPath = state.capture.path;
    state.capture = null; // one capture, one master
    setStatus("Mastering the captured song...");
    try {
        const res = await httpJson("POST", "/master/export", {
            set_info: state.last_set_info || { tempo: 120, tracks: [] },
            capture_wav: capPath,
            config: currentConfig(),
        });
        const label = res.master_label || "Master";
        const m = res.measured || {};
        const mp3 = res.mp3_path ? "MP3 OK" : "no MP3";
        setScore(`LUFS ${typeof m.lufs === "number" ? m.lufs.toFixed(1) : "n/a"}\nTP ${fmtDb(m.true_peak_dbtp, "dB")}`);
        const note = res.master_note ? ` (${res.master_note})` : (res.mp3_error ? ` (${res.mp3_error})` : "");
        setStatus(`${label}, ${mp3}: ${res.mp3_name || res.wav_path || "master"}${note}`);
    } catch (err) {
        setStatus("Master error: " + err.message);
    }
}

// How long to capture for a master: the whole loop region when looping, else the whole song (seconds, capped at 15 min).
function masterCapturePlan() {
    const info = state.last_set_info || {};
    const tempo = Number(info.tempo) > 0 ? Number(info.tempo) : 120;
    let start = 0;
    let beats = Number(info.song_length_beats) || 0;
    if (info.loop_on && Number(info.loop_length_beats) > 0) {
        start = Number(info.loop_start_beats) || 0;
        beats = Number(info.loop_length_beats);
    }
    if (!(beats > 0)) return null;
    const secs = Math.min(900, beats * 60 / tempo + 1.5);
    return { start, secs };
}

function triggerCapture(actionName) {
    if (state.capturing) {
        setStatus("Already capturing \u2014 wait for it to finish");
        return false;
    }
    let secs = 20; // 20s section capture for the fast remix/critic loop
    let startBeats = state.last_set_info ? (state.last_set_info.loop_start_beats || 0) : 0;
    let capPath = state.last_capture_path;
    if (actionName === "master") {
        const plan = masterCapturePlan();
        if (!plan) {
            setStatus("Set is empty \u2014 nothing to capture for the master");
            return false;
        }
        secs = plan.secs;
        startBeats = plan.start;
        capPath = state.master_capture_path;
    }
    state.pending_action = actionName;
    state.capturing = true;
    state.capture = null;
    const token = ++state.capture_token;
    try { fs.unlinkSync(capPath); } catch (_e) {} // a failed capture can never leave an old file behind
    state.capture_path_now = capPath;
    if (actionName === "master") {
        setStatus(`Capturing the whole song (${Math.round(secs)} s) \u2014 let it play...`);
    }
    maxApi.outlet("lom", "start_capture", capPath, startBeats);
    setTimeout(() => {
        if (token !== state.capture_token) return;
        maxApi.outlet("lom", "stop_capture");
    }, secs * 1000);
    setTimeout(() => {
        if (token === state.capture_token) state.capturing = false; // safety: never stay stuck
    }, secs * 1000 + 15000);
    return true;
}

// --- Max message handlers ---
maxApi.addHandler("param", (key, val) => {
    if (key in state) state[key] = val;
});

maxApi.addHandler("artist_prompt", (...words) => {
    state.artist_prompt = words.join(" ").replace(/^text\s+/i, "").trim();
});

maxApi.addHandler("action_generate", () => {
    maxApi.outlet("lom", "inspect_set");
    maxApi.outlet("lom", "snapshot_mix");
    setTimeout(() => triggerCapture("generate"), 300);
});

maxApi.addHandler("action_ratchet", () => {
    if (state.capturing) return;              // a click during a capture must not reset the run that is going
    state.ratchet_remaining = Math.max(1, Math.min(5, Number(state.rounds) || 3));
    state.last_critic_progress = null;       // a new ratchet starts fresh
    maxApi.outlet("lom", "inspect_set");
    maxApi.outlet("lom", "snapshot_mix");
    setTimeout(() => triggerCapture("critic"), 300);
});

maxApi.addHandler("action_master", () => {
    maxApi.outlet("lom", "inspect_set");
    setTimeout(() => triggerCapture("master"), 300); // the export itself runs on capture_done
});

maxApi.addHandler("action_ping", () => {
    ensureServerRunning();
    maxApi.outlet("lom", "inspect_set");
});

maxApi.addHandler("lom_reply", (tag, jsonStr) => {
    let data = {};
    try {
        data = JSON.parse(jsonStr);
    } catch (_e) {}
    if (tag === "set_info") {
        state.last_set_info = data;
    } else if (tag === "capture_done") {
        state.capturing = false;
        const action = state.pending_action;
        const capPath = state.capture_path_now;
        // let sfrecord~ finish closing the file before it is read
        setTimeout(() => {
            if (action === "master") {
                state.pending_action = null;
                state.capture = { kind: "master", path: capPath, at: Date.now() };
                runMasterExport();
            } else if (action === "generate") {
                state.pending_action = null;
                runGenerateRemix();
            } else if (action === "critic") {
                runCriticStep();
            }
        }, 500);
    }
});

// Auto-ping server on load inside Ableton
if (require.main === module) {
    ensureServerRunning();
}

module.exports = { STYLES, SPEEDS, LOUDNESS_TARGETS, currentConfig, pythonCandidates, spawnPython, masterCapturePlan, fitStatus, state };
