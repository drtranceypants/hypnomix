// HypnoRemix — Node for Max Bridge
// Connects the HypnoRemix.amxd Max for Live patcher + hypnoremix_live.js LOM
// controller to the local HypnoMix Python daemon (http://127.0.0.1:56780).

const http = require("http");
const path = require("path");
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
    last_capture_path: "/tmp/hypnoremix_capture.wav",
    pending_action: null,
    ratchet_remaining: 0,
};

function setStatus(msg) {
    maxApi.outlet("status", "set", String(msg));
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
    const pyBin = process.env.HYPNOREMIX_PYTHON || "__PYTHON__";
    try {
        const child = spawn(pyBin, [scriptPath, "--port", String(SERVER_PORT)], {
            detached: true,
            stdio: "ignore",
        });
        child.unref();
    } catch (spawnErr) {
        setBridgeLabel("Bridge: Offline");
        setStatus("Start hypnoremix_server.py manually");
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
        const hasAudio = Boolean(res.layers && res.layers.length);
        const hasMidi = Boolean(res.midi_clips && res.midi_clips.length);
        if (hasAudio || hasMidi) {
            maxApi.outlet("lom", "add_remix_tracks", JSON.stringify({
                layers: res.layers || [],
                midi_clips: res.midi_clips || [],
            }));
            setStatus(`Generated ${(res.layers || []).length} audio + ${(res.midi_clips || []).length} MIDI tracks`);
            if (res.summary) setScore(res.summary);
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
        });
        const lufsStr = typeof res.lufs === "number" ? `${res.lufs.toFixed(1)} LUFS` : "n/a";
        setScore(`Score: ${res.score || "--"}/10 | ${lufsStr}`);
        if (res.moves && res.moves.length) {
            maxApi.outlet("lom", "apply_mix_moves", JSON.stringify({ moves: res.moves }));
        }
        state.ratchet_remaining = Math.max(0, state.ratchet_remaining - 1);
        if (res.verdict === "pass" || state.ratchet_remaining <= 0) {
            setStatus(`Ratchet done: ${res.verdict || "complete"}`);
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

async function runMasterExport() {
    const ok = await ensureServerRunning();
    if (!ok) {
        setStatus("Daemon offline");
        return;
    }
    setStatus("Running HypnoMaster...");
    try {
        const res = await httpJson("POST", "/master/export", {
            set_info: state.last_set_info || { tempo: 120, tracks: [] },
            capture_wav: state.last_capture_path,
            config: currentConfig(),
        });
        setScore(`${res.master_lufs ? res.master_lufs.toFixed(1) : "-11.0"} LUFS | MP3 OK`);
        setStatus(`Exported: ${res.mp3_name || "HypnoMaster.mp3"}`);
    } catch (err) {
        setStatus("Master error: " + err.message);
    }
}

function triggerCapture(actionName) {
    state.pending_action = actionName;
    const captureSecs = actionName === "master" ? 0 : 20; // 20s section capture for fast remix/critic loop
    const startBeats = state.last_set_info ? (state.last_set_info.loop_start_beats || 0) : 0;
    maxApi.outlet("lom", "start_capture", state.last_capture_path, startBeats);
    if (captureSecs > 0) {
        setTimeout(() => {
            maxApi.outlet("lom", "stop_capture");
        }, captureSecs * 1000);
    }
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
    state.ratchet_remaining = Math.max(1, Math.min(5, Number(state.rounds) || 3));
    maxApi.outlet("lom", "inspect_set");
    maxApi.outlet("lom", "snapshot_mix");
    setTimeout(() => triggerCapture("critic"), 300);
});

maxApi.addHandler("action_master", () => {
    maxApi.outlet("lom", "inspect_set");
    setTimeout(() => runMasterExport(), 300);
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
        if (state.pending_action === "generate") {
            state.pending_action = null;
            runGenerateRemix();
        } else if (state.pending_action === "critic") {
            runCriticStep();
        }
    }
});

// Auto-ping server on load inside Ableton
if (require.main === module) {
    ensureServerRunning();
}

module.exports = { STYLES, SPEEDS, LOUDNESS_TARGETS, currentConfig };
