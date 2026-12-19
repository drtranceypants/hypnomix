"""Floating Ableton Live AI Arranger UI (`/m4l-arranger`) and `/api/m4l/arranger/*` bridge routes."""
import html as _html
import json
import secrets
from pathlib import Path

from hypnomix.app import m4l_chat_ui as MCU
from hypnomix.core import paths


def _ai_root():
    return (Path(paths.HOME) / "ai").resolve()


_MAX_PREVIEW_BYTES = 200 * 1024 * 1024
_PREVIEW_TYPES = {".wav": "audio/wav", ".wave": "audio/wav", ".aif": "audio/aiff", ".aiff": "audio/aiff",
                  ".flac": "audio/flac", ".mp3": "audio/mpeg"}


def _safe_ai_audio_path(raw):
    if not raw:
        return None
    try:
        p = Path(str(raw)).expanduser().resolve()
    except (OSError, ValueError):
        return None
    if not p.is_file() or p.suffix.lower() not in (".wav", ".wave", ".aif", ".aiff", ".flac"):
        return None
    root = _ai_root()
    try:
        p.relative_to(root)
        return p
    except ValueError:
        pass
    # Also allow files inside any job variant output recorded in ai_models.jobs()
    try:
        from hypnomix.app import ai_models as AIM
        for j in AIM.jobs(limit=100):
            res = j.get("result") or {}
            for v in res.get("variants") or []:
                vp = v.get("path")
                if vp and Path(str(vp)).expanduser().resolve() == p:
                    return p
    except Exception:
        pass
    return None


def get_arranger_state():
    """Aggregate Live Set snapshot + AI Model Manager + jobs + Lyria BYOK key status."""
    ctx = MCU.get_context()
    models = {}
    jobs = []
    lyria_key = {"set": False, "hint": None}
    try:
        from hypnomix.app import ai_models as AIM
        from hypnomix.app import ai_arranger as AIA
        AIA.register()
        models = AIM.status()
        jobs = AIM.jobs(limit=25)
    except Exception as e:
        models = {"error": str(e), "models": [], "active": None}
    try:
        from hypnomix.app import ai_lyria
        lyria_key = ai_lyria.key_status()
    except Exception:
        pass
    return {
        "connected": ctx.get("connected", False),
        "live_set": ctx.get("live_set"),
        "engine_stopped": ctx.get("engine_stopped", True),
        "models": models,
        "jobs": jobs,
        "lyria_key": lyria_key,
    }


def create_track_in_live(body):
    """Queue one `create_audio_clip` (with `new_track`) into Live via the M4L action bridge."""
    if not isinstance(body, dict):
        raise ValueError("payload must be a JSON object")
    raw_path = str(body.get("path") or body.get("wav_path") or "").strip()
    if not raw_path:
        raise ValueError("path is required")
    safe_p = _safe_ai_audio_path(raw_path)
    if safe_p is None:
        raise ValueError("path must be an existing AI-generated audio file")
    wav_path = str(safe_p)
    name = str(body.get("name") or "AI Part").strip()[:80]
    pos_s = float(body.get("position_s") or 0.0)
    bpm = float(body.get("bpm") or 0.0)
    if bpm <= 0.0:
        snap = MCU.get_context().get("live_set") or {}
        bpm = float(snap.get("tempo") or 120.0)
    pos_beats = max(0.0, round(pos_s * bpm / 60.0, 4))

    # One command makes the track AND places the clip on it (addressed by the new track's id inside Live),
    # so a take called "Bass" can never land on the user's own "Bass" track.
    r_clip = MCU.queue_action(
        {
            "action": "create_audio_clip",
            "track": name,
            "wav_path": wav_path,
            "position_beats": pos_beats,
            "name": name,
            "new_track": True,
            "target_role": "arranger",
            "label": f"New track + WAV: {name}",
        }
    )
    return {
        "ok": True,
        "name": name,
        "wav_path": wav_path,
        "position_beats": pos_beats,
        "track_seq": r_clip["seq"],
        "clip_seq": r_clip["seq"],
    }


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>HypnoMix AI Arranger</title>
<style>
:root {
  --bg: #181715;
  --surface: #201e1c;
  --raised: #282522;
  --hover: #312d29;
  --line: #332e29;
  --line2: #443d36;
  --ink: #ede6da;
  --sub: #bfb6a9;
  --mute: #9a9186;
  --ai: #b098f0;
  --ai-bg: rgba(176, 152, 240, 0.14);
  --sky: #56a6cf;
  --sky-bg: rgba(86, 166, 207, 0.16);
  --amber: #e0895d;
  --ok: #7cbf8e;
  --ok-bg: rgba(124, 191, 142, 0.14);
  --bad: #e2705f;
  --ui: "Inter", "SF Pro Text", -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
  --mono: "JetBrains Mono", "SF Mono", ui-monospace, Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }   /* hidden always wins over a display set inline or by a class */
input[type="checkbox"], input[type="radio"], input[type="range"] { accent-color: var(--ai); }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: var(--bg); color: var(--ink);
  font: 13px/1.45 var(--ui); overflow: hidden;
}
.shell { display: flex; flex-direction: column; height: 100vh; width: 100vw; }
.topbar {
  position: relative; padding: 9px 12px 8px; background: var(--surface);
  border-bottom: 1px solid var(--line); display: flex; flex-direction: column; gap: 6px; flex-shrink: 0;
}
.topbar::before {
  content: ""; position: absolute; left: 0; right: 0; top: 0; height: 2px;
  background: linear-gradient(90deg, var(--sky), var(--ai), var(--sky));
}
.row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: space-between; }
.brand { font-weight: 700; font-size: 12.5px; display: inline-flex; align-items: center; gap: 6px; }
.pill {
  display: inline-flex; align-items: center; gap: 6px; font: 11px var(--mono);
  background: var(--bg); border: 1px solid var(--line); border-radius: 99px;
  padding: 2px 9px; color: var(--sub); max-width: 100%; overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
}
.dot { width: 7px; height: 7px; border-radius: 50%; background: var(--amber); flex: none; }
.dot.ok { background: var(--ok); }
.main {
  flex: 1 1 auto; overflow-y: auto; overscroll-behavior: contain; padding: 11px 12px;
  display: flex; flex-direction: column; gap: 10px;
}
.card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 9px;
  padding: 10px; display: flex; flex-direction: column; gap: 8px;
}
.card-title { font-size: 11.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--sub); }
.seg { display: inline-flex; gap: 4px; background: var(--bg); padding: 3px; border-radius: 8px; border: 1px solid var(--line); }
button {
  font: inherit; color: var(--ink); background: var(--raised); border: 1px solid var(--line2);
  border-radius: 6px; padding: 4px 9px; cursor: pointer;
}
button:hover:not(:disabled) { background: var(--hover); border-color: var(--mute); }
button:disabled { opacity: 0.45; cursor: default; }
button.tab.on { background: var(--sky-bg); border-color: var(--sky); color: var(--sky); font-weight: 600; }
button.primary { background: var(--sky); color: #0c1820; border-color: var(--sky); font-weight: 700; }
button.mini { padding: 2px 7px; font: 11px var(--mono); color: var(--sub); }
select, input[type="text"], input[type="password"], textarea {
  font: inherit; font-size: 12px; background: var(--bg); color: var(--ink);
  border: 1px solid var(--line2); border-radius: 6px; padding: 5px 8px; width: 100%;
}
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.parts { display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; }
.part-btn { padding: 5px 6px; font-size: 11.5px; text-align: center; }
.part-btn.on { border-color: var(--ai); background: var(--ai-bg); color: var(--ai); font-weight: 650; }
.clips-list { max-height: 110px; overflow-y: auto; display: flex; flex-direction: column; gap: 4px; }
.clip-row {
  display: flex; align-items: center; gap: 6px; font-size: 11.5px; padding: 3px 6px;
  background: var(--bg); border: 1px solid var(--line); border-radius: 6px;
}
.take {
  background: var(--bg); border: 1px solid var(--line2); border-radius: 8px;
  padding: 8px; display: flex; flex-direction: column; gap: 6px;
}
.take audio { width: 100%; height: 28px; }
.status-msg { font: 11.5px var(--mono); color: var(--ok); }
.err-msg { font: 11.5px var(--mono); color: var(--bad); }
.muted { font-size: 11px; color: var(--mute); }
</style>
</head>
<body>
<div class="shell">
  <header class="topbar">
    <div class="row">
      <div class="brand">&#10022; HypnoMix AI Arranger <span class="muted">&middot; Live 11/12</span></div>
      <div style="display:inline-flex;gap:4px">
        <button type="button" class="mini" data-size="400,560">S</button>
        <button type="button" class="mini" data-size="460,660">M</button>
        <button type="button" class="mini" data-size="540,820">L</button>
      </div>
    </div>
    <div class="row">
      <div class="pill"><span class="dot" id="liveDot"></span><span id="liveText">Waiting for Ableton Live&hellip;</span></div>
      <button type="button" class="mini" id="btnRefresh">Refresh</button>
    </div>
  </header>

  <main class="main">
    <section class="card">
      <div class="row">
        <div class="seg">
          <button type="button" class="tab on" data-mode="add">Add a Part</button>
          <button type="button" class="tab" data-mode="redo">Redo Loop Section</button>
        </div>
        <div style="display:inline-flex;align-items:center;gap:5px">
          <span class="muted">Variants</span>
          <select id="variantCount" style="width:auto">
            <option value="2" selected>2 takes</option>
            <option value="3">3 takes</option>
            <option value="4">4 takes</option>
          </select>
        </div>
      </div>

      <div id="addPane">
        <div class="card-title" style="margin-bottom:5px">Instrument Part</div>
        <div class="parts" id="partsGrid">
          <button type="button" class="part-btn on" data-part="bass">Bass</button>
          <button type="button" class="part-btn" data-part="drums">Drums</button>
          <button type="button" class="part-btn" data-part="keyboard">Chords / Pad</button>
          <button type="button" class="part-btn" data-part="guitar">Guitar</button>
          <button type="button" class="part-btn" data-part="synth">Synth</button>
          <button type="button" class="part-btn" data-part="backing_vocals">Harmony</button>
        </div>
      </div>

      <div id="redoPane" hidden>
        <div class="card-title" style="margin-bottom:5px">Source Audio Clip to Redo</div>
        <select id="redoClipSelect"></select>
      </div>

      <div>
        <div class="card-title" style="margin-bottom:4px">Description / Prompt</div>
        <input type="text" id="partDesc" placeholder="warm analog bass, syncopated 16th notes, low register">
      </div>
      <div id="lyricsRow" hidden>
        <div class="card-title" style="margin-bottom:4px">Harmony Lyrics (optional)</div>
        <input type="text" id="partLyrics" placeholder="ooh, aah, or phrase lyrics">
      </div>

      <div id="sourcesPane">
        <div class="card-title" style="margin-bottom:4px">Live Audio Clips Heard by Model</div>
        <div class="clips-list" id="clipsList"></div>
      </div>
    </section>

    <section class="card">
      <div class="row">
        <div class="card-title">AI Engine &amp; Model Manager</div>
        <span class="muted" id="modelStatus">Checking&hellip;</span>
      </div>
      <div class="grid2">
        <select id="enginePick">
          <option value="ace-step">This Mac &mdash; ACE-Step 1.5</option>
          <option value="lyria-4">Google Lyria 4 BYOK</option>
        </select>
        <div style="display:flex;gap:5px;justify-content:flex-end">
          <button type="button" class="mini" id="btnInstallModel">Install</button>
          <button type="button" class="mini" id="btnUnloadModel">Unload Model</button>
        </div>
      </div>
      <div id="lyriaKeyBox" hidden style="display:flex;gap:5px;align-items:center">
        <input type="password" id="lyriaKeyInput" placeholder="Gemini API key for Lyria 4">
        <button type="button" class="mini" id="btnSaveLyriaKey">Save</button>
        <button type="button" class="mini" id="btnClearLyriaKey">Clear</button>
      </div>
      <div class="row">
        <span id="actionMsg" class="status-msg"></span>
        <button type="button" class="primary" id="btnGenerate">Generate Takes</button>
      </div>
    </section>

    <section class="card">
      <div class="row">
        <div class="card-title">Generated Takes</div>
        <span class="muted" id="jobsSummary">No jobs yet</span>
      </div>
      <div id="takesList" style="display:flex;flex-direction:column;gap:7px"></div>
    </section>
  </main>
</div>

<script>
window.HX_TOKEN = __TOKEN_JSON__;
(function () {
  'use strict';
  const S = {
    mode: 'add',
    part: 'bass',
    engine: 'ace-step',
    selectedClips: {},
    state: null,
    msg: '',
    err: ''
  };
  const PART_HINTS = {
    bass: 'warm analog bass, syncopated groove, low register',
    drums: 'tight live kit, punchy kick and snare, steady groove',
    keyboard: 'warm electric piano and sustained pad chords',
    guitar: 'clean electric guitar arpeggios, light chorus',
    synth: 'expressive analog synth lead, melodic phrasing',
    backing_vocals: 'soft stacked vocal harmonies, warm airy blend'
  };
  const $ = (sel) => document.querySelector(sel);

  function esc(v) {
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  async function apiGet(path) {
    const r = await fetch(path, { headers: { 'X-Hypnomix': window.HX_TOKEN || '' } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
    return d;
  }

  async function apiPost(path, body) {
    const r = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Hypnomix': window.HX_TOKEN || '' },
      body: JSON.stringify(body || {})
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
    return d;
  }

  function resizeMaxWindow(w, h) {
    if (window.max && typeof window.max.outlet === 'function') window.max.outlet('resize', w, h);
    else if (window.MaxAPI && typeof window.MaxAPI.outlet === 'function') window.MaxAPI.outlet('resize', w, h);
  }

  function b2s(beats, bpm) {
    return Math.max(0, Number(beats || 0) * 60.0 / Math.max(20.0, Number(bpm || 120.0)));
  }

  function render() {
    const st = S.state || {};
    const ls = st.live_set;
    const dot = $('#liveDot');
    const txt = $('#liveText');
    if (dot && txt) {
      dot.className = 'dot' + (st.connected ? ' ok' : '');
      if (ls) {
        const l0 = Number(ls.loop_start || 0);
        const l1 = l0 + Number(ls.loop_length || 16);
        txt.textContent = Number(ls.tempo || 120).toFixed(1) + ' BPM · ' + (ls.time_signature || '4/4')
          + ' · Loop ' + l0.toFixed(1) + '-' + l1.toFixed(1) + 'b';
      } else {
        txt.textContent = st.connected ? 'Connected to Live' : 'Waiting for Live Set…';
      }
    }

    const clips = (ls && Array.isArray(ls.audio_clips)) ? ls.audio_clips : [];
    const clipsEl = $('#clipsList');
    if (clipsEl) {
      if (!clips.length) {
        clipsEl.innerHTML = '<div class="muted">No audio clips detected in Live Set yet. Press Sync on device strip.</div>';
      } else {
        clipsEl.innerHTML = clips.map((c, idx) => {
          const checked = S.selectedClips[c.file_path] !== false ? ' checked' : '';
          return '<label class="clip-row"><input type="checkbox" data-clip-idx="' + idx + '"' + checked + '>'
            + '<span><b>' + esc(c.track || 'Track') + '</b> · ' + esc(c.name || c.file_path) + '</span></label>';
        }).join('');
      }
    }

    const redoSel = $('#redoClipSelect');
    if (redoSel) {
      const prev = redoSel.value;
      redoSel.innerHTML = clips.length
        ? clips.map((c, i) => '<option value="' + i + '">' + esc((c.track || 'Track') + ' · ' + (c.name || c.file_path)) + '</option>').join('')
        : '<option value="">No audio clips available</option>';
      if (prev && clips[Number(prev)]) redoSel.value = prev;
    }

    const mm = st.models || {};
    const ace = (mm.models || []).find((m) => m.id === 'ace-step-1.5');
    const msEl = $('#modelStatus');
    if (msEl) {
      if (S.engine === 'lyria-4') {
        msEl.textContent = (st.lyria_key && st.lyria_key.set) ? ('Lyria 4 key saved (' + (st.lyria_key.hint || 'ready') + ')') : 'Add Gemini API key for Lyria 4';
      } else if (ace) {
        msEl.textContent = ace.running ? 'ACE-Step 1.5 running' : (ace.installed ? 'ACE-Step 1.5 installed (idle)' : 'ACE-Step 1.5 not installed');
      } else {
        msEl.textContent = 'Model Manager ready';
      }
    }
    const lkBox = $('#lyriaKeyBox');
    if (lkBox) lkBox.hidden = S.engine !== 'lyria-4';

    const am = $('#actionMsg');
    if (am) {
      am.className = S.err ? 'err-msg' : 'status-msg';
      am.textContent = S.err || S.msg || '';
    }

    const jobs = Array.isArray(st.jobs) ? st.jobs : [];
    const jsEl = $('#jobsSummary');
    if (jsEl) jsEl.textContent = jobs.length ? (jobs.length + ' recent job(s)') : 'No jobs yet';
    const takesEl = $('#takesList');
    if (takesEl) {
      const rows = [];
      for (const j of jobs.slice(0, 6)) {
        const res = j.result || {};
        const vars = Array.isArray(res.variants) ? res.variants : [];
        if (j.status === 'queued' || j.status === 'running') {
          rows.push('<div class="take"><div><b>' + esc(j.kind) + '</b> · ' + esc(j.label || j.status)
            + '</div><button type="button" class="mini" data-cancel-job="' + esc(j.id) + '">Cancel</button></div>');
        } else if (j.status === 'failed' || j.error) {
          rows.push('<div class="take"><div class="err-msg">' + esc(j.error || 'Generation failed') + '</div></div>');
        }
        for (const v of vars) {
          const srcUrl = '/api/m4l/arranger/audio?path=' + encodeURIComponent(v.path || '');
          rows.push('<div class="take">'
            + '<div class="row"><b>' + esc(v.name || 'Take') + '</b><span class="muted">@ ' + Number(v.position_s || 0).toFixed(1) + 's</span></div>'
            + '<audio controls preload="none" src="' + esc(srcUrl) + '"></audio>'
            + '<div class="row">'
            + '<button type="button" class="primary" data-create-track="' + esc(JSON.stringify(v)) + '">Create Track in Live</button>'
            + '<button type="button" class="mini" data-reveal-wav="' + esc(v.path || '') + '">Reveal WAV</button>'
            + '</div></div>');
        }
      }
      takesEl.innerHTML = rows.length ? rows.join('') : '<div class="muted">Generate a part or loop redo to preview takes and send them to Live.</div>';
    }
  }

  async function refresh() {
    try {
      S.state = await apiGet('/api/m4l/arranger/state');
      render();
    } catch (e) {
      S.err = e.message;
      render();
    }
  }

  async function submitGenerate() {
    S.err = '';
    S.msg = '';
    const ls = (S.state && S.state.live_set) || {};
    const bpm = Number(ls.tempo || 120.0);
    const clips = Array.isArray(ls.audio_clips) ? ls.audio_clips : [];
    const count = parseInt(($('#variantCount') && $('#variantCount').value) || '2', 10) || 2;
    const desc = ($('#partDesc') && $('#partDesc').value || '').trim();
    const lStartB = Number(ls.loop_start || 0);
    const lLenB = Math.max(4, Number(ls.loop_length || 16));
    const start_s = b2s(lStartB, bpm);
    const end_s = b2s(lStartB + lLenB, bpm);

    try {
      if (S.mode === 'redo') {
        const idx = parseInt(($('#redoClipSelect') && $('#redoClipSelect').value) || '0', 10) || 0;
        const cl = clips[idx];
        if (!cl || !cl.file_path) throw new Error('Select an audio clip in Live to redo.');
        const cs = b2s(cl.start_time || 0, bpm);
        const clen = Math.max(1.0, b2s(cl.length || lLenB, bpm));
        await apiPost('/api/daw/ai/jobs', {
          kind: 'redo_section',
          params: {
            caption: desc || cl.track || 'redo loop',
            count,
            start_s,
            end_s,
            source: { path: cl.file_path, position_s: cs, source_offset_s: 0.0, length_s: clen, gain_db: 0.0, muted: false },
            track_name: cl.track || 'Track',
            engine: S.engine
          }
        });
      } else {
        const chosen = clips.filter((c) => S.selectedClips[c.file_path] !== false && c.file_path);
        if (!chosen.length) throw new Error('Select at least one Live audio clip for the model to hear.');
        const sources = chosen.map((c) => ({
          path: c.file_path,
          position_s: b2s(c.start_time || 0, bpm),
          source_offset_s: 0.0,
          length_s: Math.max(1.0, b2s(c.length || lLenB, bpm)),
          gain_db: 0.0,
          muted: !!c.muted
        }));
        const lyrics = ($('#partLyrics') && $('#partLyrics').value || '').trim() || null;
        await apiPost('/api/daw/ai/jobs', {
          kind: 'add_part',
          params: {
            part: S.part,
            caption: desc || PART_HINTS[S.part] || S.part,
            lyrics: S.part === 'backing_vocals' ? lyrics : null,
            count,
            bpm,
            start_s,
            end_s,
            sources,
            engine: S.engine
          }
        });
      }
      S.msg = 'Queued generation job…';
      await refresh();
    } catch (e) {
      S.err = e.message;
      render();
    }
  }

  document.addEventListener('click', async (e) => {
    const btn = e.target.closest('button');
    if (!btn) return;
    if (btn.dataset.size) {
      const p = btn.dataset.size.split(',').map((n) => parseInt(n, 10));
      resizeMaxWindow(p[0], p[1]);
      return;
    }
    if (btn.dataset.mode) {
      S.mode = btn.dataset.mode;
      document.querySelectorAll('[data-mode]').forEach((b) => b.classList.toggle('on', b.dataset.mode === S.mode));
      $('#addPane').hidden = S.mode !== 'add';
      $('#redoPane').hidden = S.mode !== 'redo';
      $('#sourcesPane').hidden = S.mode !== 'add';
      return;
    }
    if (btn.dataset.part) {
      S.part = btn.dataset.part;
      document.querySelectorAll('[data-part]').forEach((b) => b.classList.toggle('on', b.dataset.part === S.part));
      $('#lyricsRow').hidden = S.part !== 'backing_vocals';
      if ($('#partDesc') && !$('#partDesc').value) $('#partDesc').placeholder = PART_HINTS[S.part] || '';
      return;
    }
    if (btn.id === 'btnRefresh') { await refresh(); return; }
    if (btn.id === 'btnGenerate') { await submitGenerate(); return; }
    if (btn.id === 'btnInstallModel') {
      try { await apiPost('/api/daw/ai/models/install', { model: 'ace-step-1.5' }); S.msg = 'Model install started'; await refresh(); }
      catch (err) { S.err = err.message; render(); }
      return;
    }
    if (btn.id === 'btnUnloadModel') {
      try { await apiPost('/api/daw/ai/models/stop', {}); S.msg = 'Model unloaded'; await refresh(); }
      catch (err) { S.err = err.message; render(); }
      return;
    }
    if (btn.id === 'btnSaveLyriaKey') {
      try { await apiPost('/api/daw/ai/lyria/key', { key: $('#lyriaKeyInput').value }); $('#lyriaKeyInput').value = ''; S.msg = 'Lyria key saved'; await refresh(); }
      catch (err) { S.err = err.message; render(); }
      return;
    }
    if (btn.id === 'btnClearLyriaKey') {
      try { await apiPost('/api/daw/ai/lyria/key/delete', {}); S.msg = 'Lyria key cleared'; await refresh(); }
      catch (err) { S.err = err.message; render(); }
      return;
    }
    if (btn.dataset.cancelJob) {
      await apiPost('/api/daw/ai/jobs/' + encodeURIComponent(btn.dataset.cancelJob) + '/cancel', {}).catch(() => {});
      await refresh();
      return;
    }
    if (btn.dataset.createTrack) {
      try {
        const v = JSON.parse(btn.dataset.createTrack);
        const r = await apiPost('/api/m4l/arranger/create_track', v);
        S.msg = 'Queued track "' + r.name + '" in Live';
        render();
      } catch (err) { S.err = err.message; render(); }
      return;
    }
    if (btn.dataset.revealWav) {
      try { await apiPost('/api/m4l/reveal', { path: btn.dataset.revealWav }); S.msg = 'Revealed WAV'; render(); }
      catch (err) { S.err = err.message; render(); }
    }
  });

  document.addEventListener('change', (e) => {
    if (e.target && e.target.id === 'enginePick') {
      S.engine = e.target.value;
      render();
    } else if (e.target && e.target.dataset && e.target.dataset.clipIdx != null) {
      const ls = S.state && S.state.live_set;
      const clips = (ls && ls.audio_clips) || [];
      const cl = clips[parseInt(e.target.dataset.clipIdx, 10)];
      if (cl && cl.file_path) S.selectedClips[cl.file_path] = !!e.target.checked;
    }
  });

  setInterval(() => { if (!document.hidden) refresh(); }, 1800);
  refresh();
})();
</script>
</body>
</html>
"""


def render_m4l_arranger_html(token="", nonce=""):
    """Render the `/m4l-arranger` UI page with `HX_TOKEN` and optional CSP `nonce`."""
    page = HTML_TEMPLATE.replace("__TOKEN_JSON__", json.dumps(str(token or "")))
    if nonce:
        safe_nonce = _html.escape(str(nonce), quote=True)
        page = page.replace("<script>", f'<script nonce="{safe_nonce}">', 1)
    return page


def handle_get(path, q, token=""):
    """Serve `/m4l-arranger` and `/api/m4l/arranger/*` GET routes."""
    MCU._ensure_standalone("m4l")
    q = q or {}
    if path in ("/m4l-arranger", "/m4l-arranger/"):
        nonce = secrets.token_urlsafe(16)
        body = render_m4l_arranger_html(token, nonce=nonce).encode("utf-8")
        return 200, body, "text/html; charset=utf-8", None, nonce
    if path == "/api/m4l/arranger/state":
        return 200, get_arranger_state()
    if path == "/api/m4l/arranger/audio":
        p = _safe_ai_audio_path(q.get("path"))
        if p is None:
            return 404, {"error": "audio file not found"}
        try:
            if p.stat().st_size > _MAX_PREVIEW_BYTES:
                return 413, {"error": "audio file is too large to preview (over 200 MB)"}
            data = p.read_bytes()
        except OSError:
            return 404, {"error": "audio file not found"}
        return 200, data, _PREVIEW_TYPES.get(p.suffix.lower(), "audio/wav")
    return None


def handle_post(path, body):
    """Serve `/api/m4l/arranger/*` POST routes."""
    MCU._ensure_standalone("m4l")
    if path == "/api/m4l/arranger/create_track":
        return 200, create_track_in_live(body)
    return None
