/*
 * hypnomix_mrt3d.mm — Local Magenta RealTime 3 (MRT3) inference sidecar daemon
 * for HypnoDAW, Ableton Live, and REAPER via the HypnoJam CLAP/VST3/AUv2 plugin.
 *
 * Bridges POSIX shared memory (/hypnomix_mrt3_v1) <-> hello_a2a::HelloA2aProcessor
 * (magentart::core + Apple MLX + MusicCoCa TFLite) and serves a lightweight
 * local HTTP control API & live control panel on 127.0.0.1:17393.
 */
#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include "HelloA2aProcessor.h"
#include "hx_mrt3_shm.h"

static std::atomic<bool> g_stop{false};

static void on_signal(int) {
  g_stop.store(true);
}

static std::string expand_home(const std::string &path) {
  if (!path.empty() && path[0] == '~') {
    const char *home = std::getenv("HOME");
    if (home) return std::string(home) + path.substr(1);
  }
  return path;
}

static bool file_exists(const std::string &path) {
  struct stat st;
  return stat(path.c_str(), &st) == 0;
}

static std::string json_escape(const std::string &in) {
  std::string out;
  out.reserve(in.size() + 8);
  for (char c : in) {
    if (c == '"') out += "\\\"";
    else if (c == '\\') out += "\\\\";
    else if (c == '\n') out += "\\n";
    else if (c == '\r') out += "\\r";
    else out += c;
  }
  return out;
}

// Folder holding hypnojam_daw_setup.py (honors HYPNOJAM_TOOLS_DIR; resolves ../../tools relative to daemon binary; falls back to ./tools).
static std::string hj_tools_dir() {
  const char *e = std::getenv("HYPNOJAM_TOOLS_DIR");
  if (e && *e) return std::string(e);
#ifdef __APPLE__
  char exepath[4096];
  uint32_t sz = sizeof(exepath);
  if (_NSGetExecutablePath(exepath, &sz) == 0) {
    char realbuf[PATH_MAX];
    const char *resolved = realpath(exepath, realbuf) ? realbuf : exepath;
    std::string dir(resolved);
    auto slash = dir.rfind('/');
    if (slash != std::string::npos) {
      dir.resize(slash);
      for (const char *rel : {"/../../tools", "/../tools", "/tools"}) {
        std::string cand = dir + rel;
        if (access((cand + "/hypnojam_daw_setup.py").c_str(), R_OK) == 0) return cand;
      }
    }
  }
#endif
  return std::string("tools");
}

static std::string hj_shell_quote(const std::string &s) {
  std::string out = "'";
  for (char c : s) {
    if (c == '\'') out += "'\\''";
    else out += c;
  }
  out += "'";
  return out;
}

static std::string extract_json_string(const std::string &body, const std::string &key) {
  std::string needle = "\"" + key + "\"";
  auto pos = body.find(needle);
  if (pos == std::string::npos) return "";
  pos = body.find(':', pos + needle.size());
  if (pos == std::string::npos) return "";
  pos = body.find('"', pos + 1);
  if (pos == std::string::npos) return "";
  size_t start = pos + 1;
  std::string val;
  for (size_t i = start; i < body.size(); ++i) {
    if (body[i] == '\\' && i + 1 < body.size()) {
      val.push_back(body[++i]);
    } else if (body[i] == '"') {
      return val;
    } else {
      val.push_back(body[i]);
    }
  }
  return "";
}

static bool extract_json_number(const std::string &body, const std::string &key, float &out) {
  std::string needle = "\"" + key + "\"";
  auto pos = body.find(needle);
  if (pos == std::string::npos) return false;
  pos = body.find(':', pos + needle.size());
  if (pos == std::string::npos) return false;
  const char *p = body.c_str() + pos + 1;
  while (*p == ' ' || *p == '\t') ++p;
  char *end = nullptr;
  float v = std::strtof(p, &end);
  if (end == p) return false;
  out = v;
  return true;
}

static const char *kControlHtml = R"HTML(<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>HypnoJam — MRT3 Live Accompaniment</title>
<style>
  :root { --bg:#0d0f14; --card:#161a24; --border:#272e3f; --fg:#e8ecf4; --muted:#8e98ad; --acc:#7c5cff; --ok:#2dd4bf; --warn:#f59e0b; --bad:#ef4444; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text",sans-serif; background:var(--bg); color:var(--fg); padding:24px; max-width:780px; margin:0 auto; }
  h1 { margin:0 0 4px; font-size:22px; display:flex; align-items:center; gap:10px; }
  .topbar { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:4px; }
  .guide-btn { background:#1e2536; border:1px solid #394462; color:var(--fg); padding:7px 12px; font-size:12px; border-radius:8px; cursor:pointer; font-weight:600; }
  .guide-btn:hover { background:#27314a; border-color:var(--acc); }
  .banner { display:flex; align-items:center; justify-content:space-between; gap:10px; background:linear-gradient(90deg,#1a1f36,#1c1633); border:1px solid #3a3466; border-radius:10px; padding:10px 14px; margin-bottom:14px; font-size:13px; }
  .banner a { color:#a78bfa; font-weight:600; cursor:pointer; text-decoration:underline; }
  .modal-backdrop { position:fixed; inset:0; background:rgba(6,8,13,0.78); backdrop-filter:blur(4px); display:none; align-items:center; justify-content:center; padding:20px; z-index:999; }
  .modal-backdrop.open { display:flex; }
  .modal { background:#131722; border:1px solid #2e3750; border-radius:14px; max-width:680px; width:100%; max-height:86vh; display:flex; flex-direction:column; box-shadow:0 24px 64px rgba(0,0,0,0.6); }
  .modal-head { display:flex; align-items:center; justify-content:space-between; padding:16px 20px; border-bottom:1px solid var(--border); }
  .modal-head h2 { margin:0; font-size:17px; }
  .modal-close { background:transparent; border:1px solid var(--border); color:var(--muted); width:30px; height:30px; border-radius:8px; padding:0; font-size:16px; }
  .modal-close:hover { color:var(--fg); border-color:#4b5778; }
  .tabs { display:flex; gap:6px; padding:12px 20px 0; border-bottom:1px solid var(--border); }
  .tab { background:transparent; color:var(--muted); border:none; border-bottom:2px solid transparent; border-radius:0; padding:8px 12px; font-size:13px; font-weight:600; cursor:pointer; }
  .tab.active { color:var(--fg); border-bottom-color:var(--acc); }
  .modal-body { padding:18px 20px 22px; overflow-y:auto; font-size:13.5px; line-height:1.55; }
  .modal-body h3 { margin:14px 0 6px; font-size:14px; color:#c4b5fd; }
  .modal-body h3:first-child { margin-top:0; }
  .modal-body ol, .modal-body ul { margin:6px 0 12px; padding-left:20px; }
  .modal-body li { margin-bottom:6px; }
  .modal-body code { background:#0c0f17; border:1px solid var(--border); padding:1px 5px; border-radius:5px; font-size:12px; color:#93c5fd; }
  .callout { background:#101725; border-left:3px solid var(--ok); padding:10px 12px; border-radius:0 8px 8px 0; margin:10px 0; font-size:12.5px; color:#cbd5e1; }
  .callout.warn { border-left-color:var(--warn); background:#1c1710; }
  .tab-pane { display:none; }
  .tab-pane.active { display:block; }
  .badge { font-size:11px; padding:3px 8px; border-radius:999px; background:#1e2536; color:var(--ok); border:1px solid #2b354b; }
  .sub { color:var(--muted); font-size:13px; margin-bottom:18px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; margin-bottom:14px; }
  label { display:block; font-size:12px; color:var(--muted); margin-bottom:6px; text-transform:uppercase; letter-spacing:0.06em; }
  .row { display:flex; gap:8px; }
  input[type=text] { flex:1; background:#0d1018; border:1px solid var(--border); color:var(--fg); border-radius:8px; padding:10px 12px; font-size:14px; }
  button { background:var(--acc); color:#fff; border:none; border-radius:8px; padding:10px 16px; font-weight:600; cursor:pointer; }
  button.chip { background:#1c2231; border:1px solid var(--border); color:var(--fg); padding:6px 10px; font-size:12px; font-weight:500; }
  button.chip.active { background:var(--acc); border-color:var(--acc); }
  .chips { display:flex; flex-wrap:wrap; gap:6px; margin-top:10px; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
  .stat { background:#10141e; border:1px solid var(--border); border-radius:8px; padding:10px 12px; }
  .stat .k { font-size:11px; color:var(--muted); }
  .stat .v { font-size:18px; font-weight:700; margin-top:2px; font-variant-numeric:tabular-nums; }
  .slider-row { display:flex; align-items:center; gap:10px; margin-bottom:8px; }
  .slider-row span.name { width:130px; font-size:13px; }
  .slider-row input { flex:1; }
  .slider-row span.val { width:52px; text-align:right; font-size:12px; color:var(--muted); font-variant-numeric:tabular-nums; }
</style>
</head>
<body>
  <div class="topbar">
    <h1>HypnoJam <span class="badge" id="stateBadge">CONNECTING</span></h1>
    <button class="guide-btn" onclick="openGuide()">? How to Jam (DAW Guide)</button>
  </div>
  <div class="sub">Magenta RealTime 3 (MRT3) Local Accompaniment Engine &bull; Shared Memory: <code>/hypnomix_mrt3_v1</code></div>

  <div class="banner" id="firstRunBanner" style="display:none">
    <span><strong>New to live AI jamming?</strong> Set up your DAW track in 30 seconds to jam with MRT3 without feedback loops.</span>
    <span style="display:flex;gap:10px;align-items:center">
      <a onclick="openGuide()">Open DAW Guide</a>
      <button class="modal-close" style="width:24px;height:24px;font-size:13px" onclick="dismissBanner()" title="Dismiss">&times;</button>
    </span>
  </div>

  <div class="card" id="dawCard">
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px">
      <label style="margin:0">One-Click DAW Jam &amp; Record Setup</label>
      <span id="dawStatus" style="font-size:11px;color:var(--muted)">Detecting HypnoDAW...</span>
    </div>
    <div class="row" style="align-items:center">
      <select id="dawSource" style="flex:1;background:#0d1018;border:1px solid var(--border);color:var(--fg);border-radius:8px;padding:10px 10px;font-size:13px">
        <option value="all_music">Feed AI from: All Music Tracks (no feedback)</option>
        <option value="new">Feed AI from: New "Jam Input" Track (Guitar / Mic / Synth)</option>
      </select>
      <button id="btnDawSetup" onclick="autoSetupDaw()" style="white-space:nowrap">Auto-Setup &amp; Arm Rec</button>
    </div>
    <div id="dawResult" style="margin-top:10px;font-size:12.5px;color:#cbd5e1;display:none"></div>
  </div>

  <div class="card">
    <label>Style Prompt (MusicCoCa)</label>
    <div class="row">
      <input id="promptInput" type="text" placeholder="e.g. deep analog synth bass, funky jazz drums, warm rhodes chords..." />
      <button onclick="sendPrompt()">Apply</button>
    </div>
    <div class="chips" id="presetChips"></div>
  </div>

  <div class="card">
    <label>Accompaniment Role</label>
    <div class="chips" id="roleChips"></div>
  </div>

  <div class="card">
    <label>Live Conditioning Controls</label>
    <div class="slider-row"><span class="name">Mirror (Live Style)</span><input type="range" id="sMirror" min="0" max="1" step="0.02" value="0" oninput="pushParams()"><span class="val" id="vMirror">0.00</span></div>
    <div class="slider-row"><span class="name">Role Strength</span><input type="range" id="sRole" min="-1" max="6" step="0.1" value="3.6" oninput="pushParams()"><span class="val" id="vRole">3.6</span></div>
    <div class="slider-row"><span class="name">Audio Follow</span><input type="range" id="sAudio" min="0" max="4" step="0.05" value="0.6" oninput="pushParams()"><span class="val" id="vAudio">0.60</span></div>
    <div class="slider-row"><span class="name">Style Strength</span><input type="range" id="sStyle" min="0" max="4" step="0.05" value="1.4" oninput="pushParams()"><span class="val" id="vStyle">1.40</span></div>
    <div class="slider-row"><span class="name">Creativity (Temp)</span><input type="range" id="sTemp" min="0.5" max="1.5" step="0.02" value="1.0" oninput="pushParams()"><span class="val" id="vTemp">1.00</span></div>
  </div>

  <div class="grid">
    <div class="stat"><div class="k">Frame Compute (budget &lt; 40 ms)</div><div class="v" id="mBusy">-- ms</div></div>
    <div class="stat"><div class="k">Model Step / Resyncs</div><div class="v" id="mFrame">-- ms / 0</div></div>
    <div class="stat"><div class="k">Frames Generated</div><div class="v" id="mTotal">0</div></div>
    <div class="stat"><div class="k">Active Prompt</div><div class="v" id="mPrompt" style="font-size:13px;font-weight:500">--</div></div>
  </div>

  <!-- Pop-up DAW Guide Modal -->
  <div class="modal-backdrop" id="guideModal" onclick="if(event.target===this)closeGuide()">
    <div class="modal" role="dialog" aria-modal="true" aria-labelledby="guideTitle">
      <div class="modal-head">
        <h2 id="guideTitle">How to Jam Live with HypnoJam (MRT3)</h2>
        <button class="modal-close" onclick="closeGuide()" aria-label="Close">&times;</button>
      </div>
      <div class="tabs">
        <button class="tab active" data-tab="hypnomix" onclick="switchTab('hypnomix')">HypnoDAW</button>
        <button class="tab" data-tab="ableton" onclick="switchTab('ableton')">Ableton Live</button>
        <button class="tab" data-tab="reaper" onclick="switchTab('reaper')">REAPER</button>
        <button class="tab" data-tab="controls" onclick="switchTab('controls')">Controls &amp; Tips</button>
      </div>
      <div class="modal-body">
        <div class="tab-pane active" id="pane-hypnomix">
          <h3>Option 1: Quick Inline Jam (Fastest — 15 seconds)</h3>
          <ol>
            <li>Create or select your live instrument track (synth, guitar, mic, or drum loop).</li>
            <li>Insert <strong>HypnoJam (MRT3)</strong> (CLAP / AUv2 / VST3) at the end of that track's FX chain.</li>
            <li>Set <code>Input Source = Main In</code>, <code>Dry Mix = 1.00</code>, <code>Wet Mix = 1.00</code>.</li>
            <li>Pick a <strong>Role</strong> (e.g. <code>Bass</code> or <code>Drums</code>) and a <strong>Style Prompt</strong> in this panel, then start playing!</li>
          </ol>
          <h3>Option 2: Dedicated AI Bandmate Track (Best for Mixing &amp; Recording)</h3>
          <ol>
            <li>Create a new stereo audio track named <strong>AI Bandmate</strong> and insert <strong>HypnoJam (MRT3)</strong>.</li>
            <li>Set <code>Input Source = Sidechain</code>, <code>Dry Mix = 0.00</code>, <code>Wet Mix = 1.00</code>.</li>
            <li>Route your live instrument (or submix bus) into HypnoJam's <strong>Sidechain</strong> input.</li>
            <li>Arm a second audio track recording from <strong>AI Bandmate</strong> whenever you want to print a take to the timeline.</li>
          </ol>
          <div class="callout"><strong>Zero feedback rule:</strong> Never route the AI Bandmate track back into HypnoJam's input — MRT3 should only hear <em>you</em> (plus your drums/click), never its own output.</div>
        </div>

        <div class="tab-pane" id="pane-ableton">
          <h3>Recommended Setup in Ableton Live</h3>
          <ol>
            <li>Open <strong>Plug-Ins &rarr; Audio Units &rarr; HypnoMix &rarr; HypnoJam</strong> (or VST3).</li>
            <li><strong>For quick jamming on one track:</strong> Drop <code>HypnoJam</code> directly on your synth/guitar/audio track, set <code>Dry Mix = 1.0</code>, <code>Wet Mix = 1.0</code>, <code>Input Source = Main In</code>.</li>
            <li><strong>For separate mixer fader &amp; recording:</strong>
              <ul>
                <li>Create a new Audio Track (<strong>AI Jam</strong>), set Monitor to <strong>In</strong>, and drop <code>HypnoJam</code> on it.</li>
                <li>Set <strong>Audio From</strong> to your live instrument track (or a Group/Bus), keep <code>Dry Mix = 0.0</code>, <code>Wet Mix = 1.0</code>, <code>Input Source = Main In</code>.</li>
                <li>Now your live track plays dry on Track 1, while Track 2 outputs <em>only</em> the AI accompaniment — record Track 2 anytime!</li>
              </ul>
            </li>
          </ol>
          <div class="callout warn"><strong>Tempo lock tip:</strong> MRT3 locks to rhythm by <em>listening</em>, not MIDI clock. If you're playing loose ambient chords, include a quiet drum loop or hi-hat in the bus feeding HypnoJam so the AI locks tightly to your BPM.</div>
        </div>

        <div class="tab-pane" id="pane-reaper">
          <h3>Recommended Setup in REAPER</h3>
          <ol>
            <li>Add a new track named <strong>AI Jam</strong> and insert <strong>CLAP: HypnoJam (MRT3)</strong> (or VST3/AU).</li>
            <li>Drag a send from your live instrument track (or drum/instrument folder) onto <strong>AI Jam</strong>.</li>
            <li>On <strong>AI Jam</strong>, set <code>Dry Mix = 0.0</code>, <code>Wet Mix = 1.0</code>, <code>Input Source = Main In</code> (or send to channels <code>3/4</code> and set <code>Input Source = Sidechain</code>).</li>
            <li>Right-click the <strong>AI Jam</strong> Record Arm button &rarr; <strong>Record: output (stereo)</strong> to capture live AI takes directly as audio items.</li>
          </ol>
        </div>

        <div class="tab-pane" id="pane-controls">
          <h3>What Each Control Does</h3>
          <ul>
            <li><strong>Style Prompt:</strong> Any genre/instrument description (e.g. <em>"deep analog synth bass"</em>, <em>"funky slap bass"</em>, <em>"lo-fi boom bap drums"</em>). Updates live while you play!</li>
            <li><strong>Accompaniment Role:</strong> Tell MRT3 which part to play — <code>Bass</code>, <code>Drums</code>, <code>Other</code> (chords/leads/pads), combos, or <code>Auto</code>.</li>
            <li><strong>Mirror (Live Style):</strong> Blends your live playing's own timbre/vibe into the style prompt (activates after 8 seconds of audio).</li>
            <li><strong>Audio Follow (<code>cfg_audio</code>):</strong> Higher = follows your chords and rhythm more tightly; lower = improvises more freely.</li>
            <li><strong>Role Strength (<code>cfg_role</code>):</strong> Higher = strictly sticks to the chosen role (e.g. pure bassline without stray drums).</li>
            <li><strong>Sync Offset ms (in DAW plugin):</strong> Fine-tunes MRT3's 320 ms look-ahead alignment to match your audio interface's latency. Default <code>+60 ms</code> (1.5 frames).</li>
            <li><strong>Transport Mode (in DAW plugin):</strong> <code>Free Jam</code> runs continuously even when DAW transport is stopped; <code>Follow Transport</code> pauses MRT3 when you hit Stop.</li>
          </ul>
          <div class="callout"><strong>Real-time meter:</strong> Keep <strong>Frame Compute</strong> under <code>40 ms</code> (green) for glitch-free live jamming. On your M1 Max, typical compute is ~30–35 ms.</div>
        </div>
      </div>
    </div>
  </div>

<script>
function openGuide() { document.getElementById('guideModal').classList.add('open'); }
function closeGuide() { document.getElementById('guideModal').classList.remove('open'); }
function switchTab(name) {
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.tab === name));
  document.querySelectorAll('.tab-pane').forEach(p => p.classList.toggle('active', p.id === 'pane-' + name));
}
function dismissBanner() {
  document.getElementById('firstRunBanner').style.display = 'none';
  try { localStorage.setItem('hypnojam_guide_seen', '1'); } catch(e) {}
}
try {
  if (!localStorage.getItem('hypnojam_guide_seen')) {
    document.getElementById('firstRunBanner').style.display = 'flex';
  }
} catch(e) {}
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeGuide();
  if (e.key === '?' && document.activeElement.tagName !== 'INPUT') openGuide();
});
const ROLES = [
  [-1, "Auto"], [0, "Bass"], [1, "Drums"], [2, "Other"],
  [3, "Bass + Drums"], [4, "Bass + Other"], [5, "Drums + Other"], [6, "Full Band"]
];
const PRESETS = [
  "deep analog synth bass", "crisp acoustic drum kit groove", "warm rhodes electric piano chords",
  "funky slap electric bass", "lo-fi boom bap hip hop drums", "lush atmospheric ambient synth pads",
  "hypnotic acid 303 bassline", "walking jazz upright double bass", "driving melodic techno percussion"
];
let activeRole = 0;

document.getElementById('roleChips').innerHTML = ROLES.map(([id,name]) =>
  `<button class="chip" id="role_${id}" onclick="setRole(${id})">${name}</button>`
).join('');
document.getElementById('presetChips').innerHTML = PRESETS.map(p =>
  `<button class="chip" onclick="pickPreset('${p.replace(/'/g,"\\'")}')">${p}</button>`
).join('');

function pickPreset(p) { document.getElementById('promptInput').value = p; sendPrompt(); }
async function loadDawTracks() {
  const stEl = document.getElementById('dawStatus');
  const sel = document.getElementById('dawSource');
  try {
    const r = await fetch('/daw/tracks');
    const d = await r.json();
    if (!d.connected) {
      stEl.textContent = 'HypnoDAW not open';
      stEl.style.color = '#8e98ad';
      return;
    }
    const sess = (d.session || '').split('/').pop().replace(/\.ardour$/, '');
    stEl.textContent = `HypnoDAW connected${sess ? ' • ' + sess : ''}`;
    stEl.style.color = '#2dd4bf';
    const baseOpts = [
      `<option value="all_music">Feed AI from: All Music Tracks (no feedback)</option>`,
      `<option value="new">Feed AI from: New "Jam Input" Track (Guitar / Mic / Synth)</option>`
    ];
    (d.tracks || []).forEach(t => {
      const label = t.name.replace(/&/g,'&amp;').replace(/</g,'&lt;');
      baseOpts.push(`<option value="${t.id}">Feed AI from track: ${label} (${t.type.replace('_',' ')})</option>`);
    });
    const prev = sel.value;
    sel.innerHTML = baseOpts.join('');
    if (prev) sel.value = prev;
  } catch (e) {
    stEl.textContent = 'DAW check unavailable';
  }
}
async function autoSetupDaw() {
  const btn = document.getElementById('btnDawSetup');
  const out = document.getElementById('dawResult');
  const src = document.getElementById('dawSource').value || 'all_music';
  btn.disabled = true;
  btn.textContent = 'Setting up...';
  out.style.display = 'block';
  out.innerHTML = '<span style="color:#8e98ad">Creating HypnoJam AI bus, inserting plugin, wiring sends &amp; arming HypnoJam Rec...</span>';
  try {
    const r = await fetch('/daw/setup', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({source_track: src})
    });
    const d = await r.json();
    if (d.ok) {
      out.innerHTML = '<div style="color:#2dd4bf;font-weight:600;margin-bottom:4px">Ready to jam &amp; record!</div>' +
        '<ul style="margin:4px 0 0;padding-left:18px">' +
        (d.steps || []).map(s => `<li>${s.replace(/&/g,'&amp;').replace(/</g,'&lt;')}</li>`).join('') +
        '</ul>';
      loadDawTracks();
    } else {
      out.innerHTML = `<span style="color:#ef4444">${(d.error || 'Setup failed').replace(/</g,'&lt;')}</span>`;
    }
  } catch (e) {
    out.innerHTML = `<span style="color:#ef4444">Request failed: ${e}</span>`;
  } finally {
    btn.disabled = false;
    btn.textContent = 'Auto-Setup & Arm Rec';
  }
}
loadDawTracks();
function sendPrompt() {
  const text = document.getElementById('promptInput').value.trim();
  if (!text) return;
  fetch('/prompt', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({text})});
}
function setRole(id) {
  activeRole = id;
  fetch('/params', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({role:id})});
}
function pushParams() {
  const payload = {
    mirror: +document.getElementById('sMirror').value,
    cfg_role: +document.getElementById('sRole').value,
    cfg_audio: +document.getElementById('sAudio').value,
    cfg_style: +document.getElementById('sStyle').value,
    temperature: +document.getElementById('sTemp').value
  };
  document.getElementById('vMirror').textContent = payload.mirror.toFixed(2);
  document.getElementById('vRole').textContent = payload.cfg_role.toFixed(1);
  document.getElementById('vAudio').textContent = payload.cfg_audio.toFixed(2);
  document.getElementById('vStyle').textContent = payload.cfg_style.toFixed(2);
  document.getElementById('vTemp').textContent = payload.temperature.toFixed(2);
  fetch('/params', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
}
async function poll() {
  try {
    const r = await fetch('/status');
    const d = await r.json();
    const b = document.getElementById('stateBadge');
    b.textContent = d.state.toUpperCase();
    b.style.color = d.state === 'running' ? '#2dd4bf' : (d.state === 'error' ? '#ef4444' : '#f59e0b');
    const mb = document.getElementById('mBusy');
    mb.textContent = `${d.busy_ms.toFixed(1)} ms`;
    mb.style.color = d.busy_ms < 36 ? '#2dd4bf' : (d.busy_ms < 40 ? '#f59e0b' : '#ef4444');
    document.getElementById('mFrame').textContent = `${d.frame_ms.toFixed(1)} ms / ${d.resync_events}`;
    document.getElementById('mTotal').textContent = d.frames_generated;
    document.getElementById('mPrompt').textContent = d.prompt;
    ROLES.forEach(([id]) => {
      const el = document.getElementById('role_' + id);
      if (el) el.classList.toggle('active', d.role === id);
    });
  } catch (e) {}
}
setInterval(poll, 350);
poll();
</script>
</body>
</html>)HTML";

static void write_wav_stereo_16(const std::string &path,
                                const std::vector<float> &L,
                                const std::vector<float> &R,
                                int sr = 48000) {
  size_t n = std::min(L.size(), R.size());
  std::ofstream f(path, std::ios::binary);
  if (!f.is_open()) return;
  uint32_t data_bytes = static_cast<uint32_t>(n * 2 * sizeof(int16_t));
  uint32_t riff_size = 36 + data_bytes;
  uint16_t audio_fmt = 1, channels = 2, bits = 16, block_align = 4;
  uint32_t sample_rate = static_cast<uint32_t>(sr);
  uint32_t byte_rate = sample_rate * block_align;
  uint32_t fmt_size = 16;

  f.write("RIFF", 4); f.write(reinterpret_cast<const char *>(&riff_size), 4);
  f.write("WAVE", 4);
  f.write("fmt ", 4); f.write(reinterpret_cast<const char *>(&fmt_size), 4);
  f.write(reinterpret_cast<const char *>(&audio_fmt), 2);
  f.write(reinterpret_cast<const char *>(&channels), 2);
  f.write(reinterpret_cast<const char *>(&sample_rate), 4);
  f.write(reinterpret_cast<const char *>(&byte_rate), 4);
  f.write(reinterpret_cast<const char *>(&block_align), 2);
  f.write(reinterpret_cast<const char *>(&bits), 2);
  f.write("data", 4); f.write(reinterpret_cast<const char *>(&data_bytes), 4);

  std::vector<int16_t> pcm(n * 2);
  for (size_t i = 0; i < n; ++i) {
    float l = std::clamp(L[i], -1.0f, 1.0f);
    float r = std::clamp(R[i], -1.0f, 1.0f);
    pcm[i * 2] = static_cast<int16_t>(l * 32767.0f);
    pcm[i * 2 + 1] = static_cast<int16_t>(r * 32767.0f);
  }
  f.write(reinterpret_cast<const char *>(pcm.data()), data_bytes);
}

static int run_benchmark(hello_a2a::HelloA2aProcessor &proc, int num_frames,
                         const std::string &prompt, const std::string &out_wav) {
  std::cout << "[benchmark] Setting prompt: \"" << prompt << "\"" << std::endl;
  proc.set_text_prompt(prompt);
  for (int i = 0; i < 100 && proc.get_text_encoder_status() == 1; ++i) {
    std::this_thread::sleep_for(std::chrono::milliseconds(50));
  }
  proc.force_silence().store(false);
  proc.logit_guidance_enabled().store(false);
  std::cout << "[benchmark] Priming MRT3..." << std::endl;
  proc.start_and_prime(15000);
  proc.paused().store(false);
  proc.force_silence().store(false);

  const int kFrame = hello_a2a::HelloA2aProcessor::kFrameSamples; // 1920
  std::vector<float> inL(kFrame), inR(kFrame), outL(kFrame), outR(kFrame);
  std::vector<float> recL, recR;
  if (!out_wav.empty()) {
    recL.reserve(num_frames * kFrame);
    recR.reserve(num_frames * kFrame);
  }

  std::vector<float> frame_times, busy_times;
  frame_times.reserve(num_frames);
  busy_times.reserve(num_frames);

  double phase = 0.0;
  for (int f = 0; f < num_frames && !g_stop.load(); ++f) {
    // Generate a 120 BPM musical synth chord pulse (A minor) as live input
    double t0 = (f * kFrame) / 48000.0;
    for (int i = 0; i < kFrame; ++i) {
      double t = t0 + i / 48000.0;
      double beat_pos = std::fmod(t * 2.0, 1.0);
      double env = std::exp(-beat_pos * 5.0) * 0.25;
      float s = static_cast<float>(env * (std::sin(2.0 * M_PI * 220.0 * t) +
                                          0.7 * std::sin(2.0 * M_PI * 261.63 * t) +
                                          0.6 * std::sin(2.0 * M_PI * 329.63 * t)));
      inL[i] = s;
      inR[i] = s;
      phase += 1.0;
    }
    proc.ring_mic_L().write(inL.data(), kFrame);
    proc.ring_mic_R().write(inR.data(), kFrame);

    // Wait up to 200 ms for one generated frame
    size_t got = 0;
    auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(200);
    while (got < static_cast<size_t>(kFrame) && std::chrono::steady_clock::now() < deadline) {
      size_t avail = std::min(proc.ring_L().available(), proc.ring_R().available());
      size_t want = std::min(avail, static_cast<size_t>(kFrame) - got);
      if (want > 0) {
        proc.ring_L().read(outL.data() + got, want);
        proc.ring_R().read(outR.data() + got, want);
        got += want;
      } else {
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
      }
    }
    if (!out_wav.empty() && got > 0) {
      recL.insert(recL.end(), outL.begin(), outL.begin() + got);
      recR.insert(recR.end(), outR.begin(), outR.begin() + got);
    }

    float fms = proc.metrics().frame_ms.load();
    float bms = proc.metrics().busy_ms.load();
    if (f >= 5) { // skip initial warmup frames
      frame_times.push_back(fms);
      busy_times.push_back(bms);
    }
    if ((f + 1) % 25 == 0 || f == 0) {
      std::cout << "[benchmark] frame " << (f + 1) << "/" << num_frames
                << " | frame_ms=" << fms << " | busy_ms=" << bms
                << " | resyncs=" << proc.metrics().resync_events.load() << std::endl;
    }
  }

  proc.stop();

  if (!out_wav.empty() && !recL.empty()) {
    write_wav_stereo_16(out_wav, recL, recR, 48000);
    std::cout << "[benchmark] Wrote accompaniment WAV: " << out_wav
              << " (" << (recL.size() / 48000.0) << " s)" << std::endl;
  }

  if (!busy_times.empty()) {
    std::sort(frame_times.begin(), frame_times.end());
    std::sort(busy_times.begin(), busy_times.end());
    auto avg = [](const std::vector<float> &v) {
      double s = 0.0;
      for (float x : v) s += x;
      return s / v.size();
    };
    auto pct = [](const std::vector<float> &v, double p) {
      size_t idx = std::min(v.size() - 1, static_cast<size_t>(v.size() * p));
      return v[idx];
    };
    std::cout << "\n=== MRT3 BENCHMARK SUMMARY (" << busy_times.size()
              << " post-warmup frames, real-time budget = 40.0 ms) ===\n"
              << "  frame_ms: avg=" << avg(frame_times)
              << " p50=" << pct(frame_times, 0.50)
              << " p95=" << pct(frame_times, 0.95)
              << " max=" << frame_times.back() << " ms\n"
              << "  busy_ms : avg=" << avg(busy_times)
              << " p50=" << pct(busy_times, 0.50)
              << " p95=" << pct(busy_times, 0.95)
              << " max=" << busy_times.back() << " ms\n"
              << "  verdict : " << (pct(busy_times, 0.50) < 40.0 ? "REAL-TIME CAPABLE" : "SLOWER THAN REAL-TIME")
              << std::endl;
  }
  return 0;
}

static void run_http_server(int port, hx_mrt3_shm_t *shm, std::mutex *prompt_mtx) {
  int srv = socket(AF_INET, SOCK_STREAM, 0);
  if (srv < 0) return;
  int opt = 1;
  setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

  struct sockaddr_in addr {};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(static_cast<uint16_t>(port));
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);

  if (bind(srv, reinterpret_cast<struct sockaddr *>(&addr), sizeof(addr)) < 0) {
    std::cerr << "[http] Failed to bind 127.0.0.1:" << port << std::endl;
    close(srv);
    return;
  }
  listen(srv, 16);

  struct timeval tv {};
  tv.tv_sec = 0;
  tv.tv_usec = 250000;
  setsockopt(srv, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

  std::cout << "[http] HypnoJam Live Control Panel: http://127.0.0.1:" << port << "/" << std::endl;

  while (!g_stop.load()) {
    int cli = accept(srv, nullptr, nullptr);
    if (cli < 0) continue;

    std::string req;
    char buf[4096];
    size_t content_len = 0;
    size_t header_end = std::string::npos;
    while (req.size() < 65536) {
      ssize_t n = recv(cli, buf, sizeof(buf), 0);
      if (n <= 0) break;
      req.append(buf, static_cast<size_t>(n));
      if (header_end == std::string::npos) {
        header_end = req.find("\r\n\r\n");
        if (header_end != std::string::npos) {
          std::string hdrs = req.substr(0, header_end);
          for (auto &c : hdrs) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
          auto cl = hdrs.find("content-length:");
          if (cl != std::string::npos) {
            content_len = static_cast<size_t>(std::strtoul(hdrs.c_str() + cl + 15, nullptr, 10));
          }
        }
      }
      if (header_end != std::string::npos && req.size() >= header_end + 4 + content_len) break;
    }
    if (req.empty()) { close(cli); continue; }

    std::string method, path;
    {
      std::istringstream iss(req);
      iss >> method >> path;
    }
    std::string body;
    auto sep = req.find("\r\n\r\n");
    if (sep != std::string::npos) body = req.substr(sep + 4);

    std::string status = "200 OK";
    std::string ctype = "application/json";
    std::string resp;

    if (method == "GET" && (path == "/" || path == "/index.html")) {
      ctype = "text/html; charset=utf-8";
      resp = kControlHtml;
    } else if (method == "GET" && path == "/status") {
      int st = HX_LOAD_RLX(shm->daemon_state);
      const char *st_name = (st == HX_MRT3_STATE_RUNNING) ? "running"
                          : (st == HX_MRT3_STATE_LOADING) ? "loading"
                          : (st == HX_MRT3_STATE_PRIMING) ? "priming"
                          : (st == HX_MRT3_STATE_ERROR) ? "error" : "stopped";
      std::string prompt;
      {
        std::lock_guard<std::mutex> lk(*prompt_mtx);
        prompt = std::string(shm->prompt_text);
      }
      std::ostringstream os;
      os << "{"
         << "\"state\":\"" << st_name << "\","
         << "\"pid\":" << HX_LOAD_RLX(shm->daemon_pid) << ","
         << "\"role\":" << HX_LOAD_RLX(shm->target_role) << ","
         << "\"frame_ms\":" << hx_u32_to_f32(HX_LOAD_RLX(shm->frame_ms_bits)) << ","
         << "\"busy_ms\":" << hx_u32_to_f32(HX_LOAD_RLX(shm->busy_ms_bits)) << ","
         << "\"resync_events\":" << HX_LOAD_RLX(shm->resync_events) << ","
         << "\"frames_generated\":" << HX_LOAD_RLX(shm->frames_generated) << ","
         << "\"text_encoder_status\":" << HX_LOAD_RLX(shm->text_encoder_status) << ","
         << "\"prompt\":\"" << json_escape(prompt) << "\""
         << "}";
      resp = os.str();
    } else if (method == "POST" && path == "/prompt") {
      std::string text = extract_json_string(body, "text");
      if (text.empty() && !body.empty() && body[0] != '{') text = body;
      if (!text.empty()) {
        std::lock_guard<std::mutex> lk(*prompt_mtx);
        hx_mrt3_write_prompt(shm, text.c_str());
        resp = "{\"ok\":true,\"prompt\":\"" + json_escape(text) + "\"}";
      } else {
        status = "400 Bad Request";
        resp = "{\"ok\":false,\"error\":\"missing text\"}";
      }
    } else if (method == "POST" && path == "/params") {
      float v = 0.0f;
      if (extract_json_number(body, "role", v)) HX_STORE_RLX(shm->target_role, static_cast<int32_t>(std::round(v)));
      if (extract_json_number(body, "mirror", v)) HX_STORE_RLX(shm->live_input_style_bits, hx_f32_to_u32(std::clamp(v, 0.0f, 1.0f)));
      if (extract_json_number(body, "cfg_role", v)) HX_STORE_RLX(shm->cfg_role_bits, hx_f32_to_u32(std::clamp(v, -1.0f, 6.0f)));
      if (extract_json_number(body, "cfg_audio", v)) HX_STORE_RLX(shm->cfg_audio_bits, hx_f32_to_u32(std::clamp(v, 0.0f, 4.0f)));
      if (extract_json_number(body, "cfg_style", v)) HX_STORE_RLX(shm->cfg_style_bits, hx_f32_to_u32(std::clamp(v, 0.0f, 4.0f)));
      if (extract_json_number(body, "temperature", v)) HX_STORE_RLX(shm->temperature_bits, hx_f32_to_u32(std::clamp(v, 0.5f, 1.5f)));
      if (extract_json_number(body, "paused", v)) HX_STORE_RLX(shm->paused, v >= 0.5f ? 1 : 0);
      resp = "{\"ok\":true}";
    } else if (method == "GET" && path == "/daw/tracks") {
      std::string cmd = "python3 " + hj_shell_quote(hj_tools_dir() + "/hypnojam_daw_setup.py") + " --list-tracks";
      FILE *fp = popen(cmd.c_str(), "r");
      if (fp) {
        char outbuf[4096];
        size_t nr = 0;
        while ((nr = fread(outbuf, 1, sizeof(outbuf), fp)) > 0) resp.append(outbuf, nr);
        pclose(fp);
      }
      if (resp.empty()) resp = "{\"ok\":false,\"connected\":false}";
    } else if (method == "POST" && path == "/daw/setup") {
      std::string src = extract_json_string(body, "source_track");
      if (src.empty()) src = "all_music";
      // Sanitize to alphanumeric and underscore only
      std::string safe_src;
      for (char c : src) {
        if (std::isalnum(static_cast<unsigned char>(c)) || c == '_') safe_src.push_back(c);
      }
      if (safe_src.empty()) safe_src = "all_music";
      std::string cmd = "python3 " + hj_shell_quote(hj_tools_dir() + "/hypnojam_daw_setup.py") + " --setup --source-track " + safe_src;
      FILE *fp = popen(cmd.c_str(), "r");
      if (fp) {
        char outbuf[4096];
        size_t nr = 0;
        while ((nr = fread(outbuf, 1, sizeof(outbuf), fp)) > 0) resp.append(outbuf, nr);
        pclose(fp);
      }
      if (resp.empty()) resp = "{\"ok\":false,\"error\":\"setup helper produced no output\"}";
    } else {
      status = "404 Not Found";
      resp = "{\"error\":\"not found\"}";
    }

    std::ostringstream hdr;
    hdr << "HTTP/1.1 " << status << "\r\n"
        << "Content-Type: " << ctype << "\r\n"
        << "Content-Length: " << resp.size() << "\r\n"
        << "Access-Control-Allow-Origin: *\r\n"
        << "Connection: close\r\n\r\n";
    std::string full = hdr.str() + resp;
    send(cli, full.data(), full.size(), 0);
    close(cli);
  }
  close(srv);
}

int main(int argc, char **argv) {
  signal(SIGINT, on_signal);
  signal(SIGTERM, on_signal);

  std::string model_dir = expand_home("~/Documents/Magenta/magenta-rt-v3/models/mrt3_base");
  std::string resources_dir = expand_home("~/Documents/Magenta/magenta-rt-v3/resources");
  std::string initial_prompt = "deep analog synth bass";
  int initial_role = HX_MRT3_ROLE_BASS;
  int http_port = 17393;
  int benchmark_frames = 0;
  std::string out_wav;

  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    if (a == "--model-dir" && i + 1 < argc) model_dir = expand_home(argv[++i]);
    else if (a == "--resources-dir" && i + 1 < argc) resources_dir = expand_home(argv[++i]);
    else if (a == "--prompt" && i + 1 < argc) initial_prompt = argv[++i];
    else if (a == "--role" && i + 1 < argc) initial_role = std::atoi(argv[++i]);
    else if (a == "--port" && i + 1 < argc) http_port = std::atoi(argv[++i]);
    else if (a == "--benchmark" && i + 1 < argc) benchmark_frames = std::atoi(argv[++i]);
    else if (a == "--out-wav" && i + 1 < argc) out_wav = argv[++i];
    else if (a == "--help" || a == "-h") {
      std::cout << "Usage: hypnomix-mrt3d [--model-dir DIR] [--resources-dir DIR] [--port 17393] "
                   "[--prompt TEXT] [--role -1..6] [--benchmark N] [--out-wav FILE]\n";
      return 0;
    }
  }

  std::string encoder_path = resources_dir + "/spectrostream/spectrostream_encoder_step.mlxfn";
  if (!file_exists(model_dir + "/mrt3_base.mlxfn")) {
    std::cerr << "[hypnomix-mrt3d] Missing model file: " << model_dir << "/mrt3_base.mlxfn\n";
    return 1;
  }
  if (!file_exists(encoder_path)) {
    std::cerr << "[hypnomix-mrt3d] Missing SpectroStream encoder: " << encoder_path << "\n";
    return 1;
  }

  hello_a2a::HelloA2aProcessor::Config cfg;
  cfg.model_dir = model_dir;
  cfg.audio_encoder_path = encoder_path;
  cfg.resources_dir = resources_dir;
  cfg.has_cfg = true;
  cfg.role_conditioning = true;
  cfg.virtual_capacity = 6144;

  hello_a2a::HelloA2aProcessor proc;
  proc.target_role().store(initial_role);

  std::cout << "[hypnomix-mrt3d] Loading MRT3 weights from " << model_dir << " ..." << std::endl;
  std::string err = proc.init(cfg);
  if (!err.empty()) {
    std::cerr << "[hypnomix-mrt3d] Init failed: " << err << std::endl;
    return 1;
  }
  std::cout << "[hypnomix-mrt3d] MRT3 loaded successfully." << std::endl;

  if (benchmark_frames > 0) {
    return run_benchmark(proc, benchmark_frames, initial_prompt, out_wav);
  }

  // Open POSIX shared memory for DAW plugins
  int shm_fd = shm_open(HX_MRT3_SHM_NAME, O_CREAT | O_RDWR, 0600);
  if (shm_fd < 0) {
    perror("[hypnomix-mrt3d] shm_open failed");
    return 1;
  }
  struct stat shm_st {};
  if (fstat(shm_fd, &shm_st) != 0) {
    perror("[hypnomix-mrt3d] fstat failed");
    close(shm_fd);
    return 1;
  }
  if (static_cast<size_t>(shm_st.st_size) < sizeof(hx_mrt3_shm_t)) {
    if (ftruncate(shm_fd, sizeof(hx_mrt3_shm_t)) != 0) {
      perror("[hypnomix-mrt3d] ftruncate failed");
      close(shm_fd);
      return 1;
    }
  }
  void *ptr = mmap(nullptr, sizeof(hx_mrt3_shm_t), PROT_READ | PROT_WRITE, MAP_SHARED, shm_fd, 0);
  if (ptr == MAP_FAILED) {
    perror("[hypnomix-mrt3d] mmap failed");
    close(shm_fd);
    return 1;
  }
  hx_mrt3_shm_t *shm = static_cast<hx_mrt3_shm_t *>(ptr);
  hx_mrt3_shm_init_defaults(shm);
  HX_STORE_RLX(shm->daemon_pid, static_cast<int32_t>(getpid()));
  HX_STORE_RLX(shm->daemon_state, HX_MRT3_STATE_PRIMING);
  HX_STORE_RLX(shm->target_role, initial_role);
  hx_mrt3_write_prompt(shm, initial_prompt.c_str());

  std::mutex prompt_mtx;
  std::thread http_thread(run_http_server, http_port, shm, &prompt_mtx);

  proc.set_text_prompt(initial_prompt);
  proc.force_silence().store(false);
  proc.logit_guidance_enabled().store(false);
  std::cout << "[hypnomix-mrt3d] Priming MRT3..." << std::endl;
  proc.start_and_prime(15000);
  proc.paused().store(false);
  proc.force_silence().store(false);
  HX_STORE_RLX(shm->daemon_state, HX_MRT3_STATE_RUNNING);
  std::cout << "[hypnomix-mrt3d] READY — streaming via " << HX_MRT3_SHM_NAME << std::endl;

  uint32_t last_prompt_seq = HX_LOAD_ACQ(shm->prompt_seq);
  float bufL[2048], bufR[2048];
  uint64_t frames_est = 0;
  size_t out_accum = 0;

  while (!g_stop.load()) {
    // 1. Sync control parameters from SHM -> processor
    proc.target_role().store(HX_LOAD_RLX(shm->target_role));
    proc.cfg_role().store(hx_u32_to_f32(HX_LOAD_RLX(shm->cfg_role_bits)));
    proc.cfg_audio().store(hx_u32_to_f32(HX_LOAD_RLX(shm->cfg_audio_bits)));
    proc.cfg_musiccoca().store(hx_u32_to_f32(HX_LOAD_RLX(shm->cfg_style_bits)));
    proc.temperature().store(hx_u32_to_f32(HX_LOAD_RLX(shm->temperature_bits)));
    proc.live_input_style().store(hx_u32_to_f32(HX_LOAD_RLX(shm->live_input_style_bits)));
    proc.io_offset_frames().store(hx_u32_to_f32(HX_LOAD_RLX(shm->io_offset_frames_bits)));
    proc.paused().store(HX_LOAD_RLX(shm->paused) != 0);

    // 2. Check for prompt update (seqlock)
    uint32_t pseq = HX_LOAD_ACQ(shm->prompt_seq);
    if ((pseq & 1u) == 0 && pseq != last_prompt_seq) {
      std::string new_prompt;
      {
        std::lock_guard<std::mutex> lk(prompt_mtx);
        new_prompt = std::string(shm->prompt_text);
      }
      if (!new_prompt.empty()) {
        std::cout << "[hypnomix-mrt3d] Prompt -> \"" << new_prompt << "\"" << std::endl;
        proc.set_text_prompt(new_prompt);
      }
      last_prompt_seq = pseq;
    }

    // 3. Pump audio: SHM in -> processor mic ring (respecting free_space)
    size_t mic_free = std::min(proc.ring_mic_L().free_space(), proc.ring_mic_R().free_space());
    if (mic_free > 0) {
      uint32_t want_in = static_cast<uint32_t>(std::min<size_t>(mic_free, 2048));
      uint32_t got_in = hx_mrt3_ring_read(shm->in_L, shm->in_R, &shm->in_write, &shm->in_read, bufL, bufR, want_in);
      if (got_in > 0) {
        proc.ring_mic_L().write(bufL, got_in);
        proc.ring_mic_R().write(bufR, got_in);
      }
    }

    // 4. Pump audio: processor out ring -> SHM out (using available())
    size_t out_avail = std::min(proc.ring_L().available(), proc.ring_R().available());
    if (out_avail > 0) {
      size_t got_out = std::min<size_t>(out_avail, 2048);
      proc.ring_L().read(bufL, got_out);
      proc.ring_R().read(bufR, got_out);
      hx_mrt3_ring_write(shm->out_L, shm->out_R, &shm->out_write, &shm->out_read, bufL, bufR, static_cast<uint32_t>(got_out));
      out_accum += got_out;
      if (out_accum >= 1920) {
        frames_est += out_accum / 1920;
        out_accum %= 1920;
      }
    }

    // 5. Publish telemetry & heartbeat
    HX_STORE_RLX(shm->frame_ms_bits, hx_f32_to_u32(proc.metrics().frame_ms.load()));
    HX_STORE_RLX(shm->busy_ms_bits, hx_f32_to_u32(proc.metrics().busy_ms.load()));
    HX_STORE_RLX(shm->resync_events, proc.metrics().resync_events.load());
    HX_STORE_RLX(shm->text_encoder_status, proc.get_text_encoder_status());
    HX_STORE_RLX(shm->frames_generated, frames_est);
    HX_FETCH_ADD(shm->daemon_heartbeat, 1u);

    std::this_thread::sleep_for(std::chrono::milliseconds(2));
  }

  std::cout << "[hypnomix-mrt3d] Shutting down..." << std::endl;
  HX_STORE_RLX(shm->daemon_state, HX_MRT3_STATE_STOPPED);
  proc.stop();
  if (http_thread.joinable()) http_thread.join();
  munmap(shm, sizeof(hx_mrt3_shm_t));
  close(shm_fd);
  return 0;
}
