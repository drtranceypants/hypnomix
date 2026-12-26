# AI Arranger + Model Manager (HypnoDAW)

Approved by Nicholas 2026-12-13 (items 1 and 2 of the Remiqora review). Branch `feat/ai-arranger`.
Pieces 1-3 below are built in parallel against the contracts in this file; nobody changes a
contract without the integrator (Claude) agreeing.

## What the person gets

1. **AI Arranger panel** in HypnoDAW.
   - **Add a part**: pick an instrument (one of the 12 below), describe it in a few words, tick which
     tracks the model hears, press Generate. 2, 3 or 4 variants come back, each on **its own new
     track** placed at the region start, named `Bass (AI 1)`, `Bass (AI 2)`..., coloured by instrument.
   - **Redo a section**: pick one track and the loop range; the model rewrites that range.
     Variants land on new tracks under the source. The source track is never edited.
   - For each variant: **Keep** (deletes the other variants of that job; for Redo, it also mutes the
     source's clip in that range, never deletes it), **Delete** (removes that one track).
     **Discard all** removes every variant track of the job and unmutes anything Keep muted.
   - Region = the loop range when one is set, else the whole song (capped at 600 s, ACE-Step's limit).
2. **Model manager**.
   - Only one AI model runs at a time. Starting one stops the other.
   - A **job queue** that survives a page reload and an app restart.
   - A **status chip** in the top bar showing the running model, the memory it uses (RSS of its
     process tree) and the Mac's free memory, with an **Unload** button.
   - The model stops on its own after 10 idle minutes (setting).

Human-first rules apply: generation only runs when the person presses Generate, it is one part at a
time, nothing is written over their audio, and every variant is a new file on a new track.

## Model: ACE-Step 1.5 only (MIT code and weights)

- **Source:** upstream https://github.com/ace-step/ACE-Step-1.5, pinned to one commit, at
  `<HypnoMix home>/models/ace-step-1.5/` (home = `HYPNOMIX_HOME`, default `~/.hypnomix`).
- **Install:** `git clone` + `git checkout <pin>` + `uv sync` (on Apple silicon this resolves an
  MPS torch).
- **Server:** run as `uv run acestep-api --host 127.0.0.1 --port <free port> --lm-model-path
  acestep-5Hz-lm-1.7B`, with env `ACESTEP_CONFIG_PATH=<dit>`.
- **Weights:** downloaded by acestep-api itself on first use.
- **DiT model:** use `acestep-v15-base` for Add a part (the `lego` task does not run on turbo). Use
  turbo for Redo (`repaint`, 8 steps). Switching DiT means restarting the server with a new
  `ACESTEP_CONFIG_PATH`.
- **Disk:** check free space before installing; refuse with a plain message under 25 GB free.
- **API:** `POST /release_task` returns `task_id`. `POST /query_result {"task_id_list":[...]}`
  returns status 0 (running), 1 (done) or 2 (failed), plus result file URLs. Health is
  `GET /health`, the model list is `GET /v1/models`. See upstream `docs/en/API.md`.
- **Add a part request:**
  - `task_type="lego"`, `track_name=<one of 12>`, `lyrics="[Instrumental]"` (or the person's
    lyrics for vocals/backing_vocals).
  - `src_audio_path=<context mix wav>`, `caption=<description>`, `bpm`, `keyscale` when known.
  - `inference_steps=50`, `guidance_scale=7.0`, `batch_size=<count>`, `audio_format="wav"`.
- **Redo request:**
  - `task_type="repaint"`, `src_audio_path=<source track's audio for the region ± 10 s context>`.
  - `repainting_start` / `repainting_end` relative to that file, `caption`, `inference_steps=8`,
    `batch_size=<count>`.
- **The 12 part classes:** drums, bass, guitar, keyboard, synth, strings, brass, woodwinds,
  percussion, fx, vocals, backing_vocals.

Other models (Stable Audio, MusicGen) stay out of this branch. The manager is written so adding
one is a registry entry.

## Quality screens (lessons from Remiqora, MIT)

ACE-Step's lego task sometimes returns steady hiss instead of a part, or returns a copy of the context.

- **Noise score:** mean spectral flatness over up to 256 frames of 2048 samples. Drop the variant at
  ≥ 0.10. Drums, percussion and fx are exempt.
- **Copy score:** the absolute peak normalised cross-correlation between the variant and the context
  mix, mono, at 4 kHz, over lags of ±50 ms. Drop the variant at > 0.30.
- **Retries:** a dropped variant is retried with a new seed, at most 2 retries per job. After that,
  keep the remaining variants and report how many were dropped and why.

## Contracts

### Piece 1: `hypnomix/app/ai_models.py` (model manager + job queue)

```python
REGISTRY: dict[str, ModelSpec]          # "ace-step-1.5" only for now
def status() -> dict                    # {"models":[{"id","name","license","state","installed","port",
                                        #   "dit","rss_mb","started_at","last_used_at","error"}],
                                        #  "active": id|None, "free_ram_mb": int, "free_disk_gb": float,
                                        #  "idle_stop_min": int}
                                        # state: not_installed|installing|stopped|starting|running|error
def install(model_id) -> dict           # background thread; progress via status()["models"][i]["install_log_tail"]
def ensure_running(model_id, dit=None, timeout_s=900) -> str
                                        # base URL; stops any other model first; restarts if dit differs
def stop(model_id=None) -> dict         # None = stop the active one ("Unload")
def touch(model_id)                     # mark used (idle timer)

# Job queue, persisted in <home>/ai/jobs.json (atomic writes via hypnomix.core.atomic)
def submit(kind: str, params: dict) -> dict      # {"id","kind","state":"queued",...}
def jobs(limit=50) -> list[dict]
def job(job_id) -> dict | None
def cancel(job_id) -> dict
def register_runner(kind: str, fn)               # fn(job: dict, progress: Callable[[float,str],None]) -> dict result
```

- **States:** job `state` is one of queued, running, done, failed or cancelled.
- **One worker thread:** jobs run in submit order.
- **On restart:** a job left `running` when the app died goes back to `queued`.
- **Lock:** `ensure_running` and `stop` serialise on one lock.
- **Watchdog (every 2 s):**
  - A dead server process sets that model to `error`.
  - A model idle longer than `idle_stop_min` is stopped, but only when no job is queued or running.
- **Process handling:** everything runs as subprocesses in a new process group. Stop sends SIGTERM to
  the group, then SIGKILL after 10 s.
- **Port:** pick a free port, never a fixed 8001.
- **Tests:** a fake server stands in for ACE-Step: `tests/fixtures/fake_acestep_server.py` (stdlib
  http.server), run through the same `ModelSpec.launch` hook.

### Piece 2: `hypnomix/app/ai_arranger.py` (the musical part)

```python
PART_CLASSES: tuple[str, ...]           # the 12 above
PART_COLORS: dict[str, str]             # hex, same palette family as stem_separate.js ROLE_COLORS
def build_context(sources: list[dict], start_s: float, end_s: float, out_wav: Path, sr=48000) -> Path
    # sources: [{"path": str, "position_s": float, "source_offset_s": float, "length_s": float,
    #            "gain_db": float, "muted": bool}] = clips of the ticked tracks; sums them into one
    #            stereo WAV covering [start_s, end_s]; muted clips skipped; peak-normalised to -1 dBFS
def add_part(job: dict, progress) -> dict     # runner for kind "add_part"
def redo_section(job: dict, progress) -> dict # runner for kind "redo_section"
def noise_score(y, sr) -> float
def copy_score(part, context, sr) -> float
def register()                                # ai_models.register_runner("add_part", ...), ("redo_section", ...)
```

**Job params for `add_part`:**
`{"part": "bass", "caption": str, "lyrics": str|None, "count": 2..4, "bpm": float|None,
"key": str|None, "start_s": float, "end_s": float, "sources": [...], "session_dir": str|None,
"seed": int|None}`

**Job params for `redo_section`:**
`{"caption": str, "count": 2..4, "start_s", "end_s", "source": {one source dict},
"track_name": str, "session_dir", "seed"}`

**Result:**
```json
{"variants": [{"path": "...wav", "name": "Bass (AI 1)", "color": "#56a6cf",
               "position_s": <start_s>, "noise": 0.03, "copy": 0.08}],
 "dropped": [{"reason": "noise"|"copy", "score": 0.4}], "retries": 1,
 "model": "ace-step-1.5", "dit": "acestep-v15-base", "seconds": 84.2}
```

- **Where files go:** `<session_dir>/interchange/<session>/audiofiles/AI Parts/` when the
  `session_dir` is known, else `<home>/ai/parts/<job id>/`. Never write next to the person's source
  files under another name.
- **Variant length:** trim or pad every variant to exactly `end_s - start_s` at 48 kHz, 24-bit WAV.
  Repaint variants are cut back to the region (the ±10 s context removed).

### Piece 3: routes in `hypnomix/app/daw.py` + UI `hypnomix/app/daw/js/ai_arranger.js`

| Route | Answer |
|---|---|
| `GET /api/daw/ai/models` | `ai_models.status()` |
| `POST /api/daw/ai/models/install` | body `{"model":"ace-step-1.5"}` |
| `POST /api/daw/ai/models/stop` | body `{"model":optional}` |
| `GET /api/daw/ai/jobs` | `{"jobs":[...]}` |
| `GET /api/daw/ai/jobs/<id>` | one job |
| `POST /api/daw/ai/jobs` | body `{"kind":"add_part"\|"redo_section","params":{...}}`, answers 202 with the job |
| `POST /api/daw/ai/jobs/<id>/cancel` | cancels the job |

- The routes are gated like the other generative routes: `is_generative_allowed` gives 403 in REAPER
  mode.
- **The UI** follows `stem_separate.js`:
  - Collect the ticked tracks' clips from `HX.S.session`.
  - Submit the job and poll every 1.5 s while the panel is open. After a page reload, the job list
    comes back from `GET /api/daw/ai/jobs`.
  - On done, for each variant call `tracks_add`, `track_rename`, `track_set_color`, then
    `session_import_audio {paths:[p], mode:'to_track', track_id, position_samples}`, all in one
    `HX.commit` undo step.
  - Keep, Delete and Discard all use `track_remove` and region mute through MCP, each as one undo
    step.
- **Status chip:** in the top bar. It is hidden when no model is installed.
- **Not installed:** the panel shows an Install card with the disk check and the download size.
- **Wording:** beginner and intermediate, industry-standard terms only (see `docs/HUMAN-FIRST.md`).

## Tests

- Unit tests per piece, with the fake server.
- One browser test for the panel with a stubbed MCP (pattern: `tests/test_feat_stem_separation.py`).
- An isolated home for every test (`tests/_isolate.py`; `HOME`, `HYPNOMIX_HOME` and
  `HYPNOMIX_APP_HOME` all set).
- **Real-model check (Claude, at the end):** install for real, then on a 30 s section of a real song
  run Add a part (bass) and Redo a section, and listen.

## Docs and credits

- A wiki article, and a teacher-mode tour step.
- The ACE-Step licence label is corrected to MIT (it says Apache-2.0 in `daw_ai_audio.py`).
- **Release credit on X:** ACE-Step team (ACE Studio + StepFun) and Remiqora's author for the
  arranger design and the quality screens. Verified handles only.

## 2.3.0: the native engine, "Make a part" and "Remix"

The same model runs without Python and PyTorch through `ace-server` (acestep.cpp: C++ and GGML). It is a second entry in the
registry, `ace-step-native`, offered first. `ai_arranger._ace()` picks the installed engine: native first, else Python.

- **`hypnomix/app/ace_native.py`** holds what is special about it: the pinned files with their SHA-256, the memory tiers, the
  download (resume, cancel, check), finding and starting the program, and one job over its HTTP calls (`/synth`, `/job`).
  Progress comes from the program's log, because it has no call for it. Cancel asks the server and waits until its worker has
  let go; after 30 s the server is stopped.
- **The program** is built by `packaging/acestep/fetch_or_build.py` from one commit; `.github/workflows/acestep-native.yml`
  builds it for Mac (Apple silicon with Metal, Intel) and Windows (processor and Vulkan in one folder) and starts it without a
  model as a smoke test. It is never in git.
- **New parts are switched off on this engine** (`ace_native.PARTS = False`): "Make a part" is hidden and refused, and "Add a
  part" needs Lyria 4 or the Python engine. The download then needs only the turbo model (2.6 or 3.7 GB in place of 4.0 or 6.2).
- **Why parts failed first.** `lego` is a task of the base model only, and it was asked for rightly. Hearing the song, it plays
  the song's own instruments back: a bass was a bass in 1 of 4 takes. With silence to hear it gave the right instrument 16 of 16
  times, but on a beat and often in a key of its own. acestep.cpp #122 and ACE-Step-1.5 #1375 report the same.
- **What it does now, when switched on** (`_guided`): the app hears the key, chords, feel and tempo map of the song, writes the
  notes itself (`ai_guide.write`), plays them on simple sounds, and the turbo model turns that into the instrument
  (`cover-nofsq`, strength 0.5; guitar 0.38 and 0.25 in turn). The song's audio never goes to the model. Every take is checked
  against the notes (`ai_judge.check`: instrument, beat, key, gaps), and bad ones are made again for up to 110 s.
- **The light check of the instrument** (`ai_judge.npz`, 40 KB, numpy only) is a small net taught frame by frame from htdemucs and
  htdemucs_6s on 1,210 takes. On songs it had not seen, of the takes it kept at its limits the separator agreed for 98 % of the
  basses, all drums and keys and about 92 % of the guitars.
- **The test that decided it.** Four songs (three never used while building it), four instruments, five requests each. Good means
  at least one take with 60 % or more of the asked-for stem (drums and bass by htdemucs; guitar, and piano plus other for keys, by
  htdemucs_6s), on the beat, in key, above -30 dB and within 120 s. **65 of 80 (81 %); the bar is 72 (90 %).** Four of the misses
  failed on level only, because the demo song itself is quiet; with them it would be 69 (86 %).

  | Song | Bass | Drums | Keys | Guitar |
  |---|---|---|---|---|
  | demo (128, F# minor) | 3 of 5 (2: level, 3: level) | 5 of 5 | 4 of 5 (2: level) | 3 of 5 (2: level, 4: beat) |
  | soul (84, D# minor) | 4 of 5 (4: beat) | 2 of 5 (2: beat, 4: beat, 5: beat) | 4 of 5 (4: beat) | 3 of 5 (2: beat, 4: beat) |
  | house (122, G) | 5 of 5 | 5 of 5 | 4 of 5 (4: beat) | 4 of 5 (4: beat) |
  | folk (138, C) | 5 of 5 | 5 of 5 | 5 of 5 | 4 of 5 (2: instr) |

  The numbers are the requests in the order of `bar.py`'s list. The weakest were overdriven guitar with long power chords (1 of
  4) and drums on the slow, loose song (played about 35 ms early). The judge's first beat measure was wrong (it passed none of the
  written basses, which are on the grid) and gave 43 of 80. It was replaced by one chosen only on sound with known timing: exact
  notes score .78 or more, a tempo 7 % off at most .59, notes 60 ms loose at most .45; the limit is .60.
- **To switch it on again:** reach 72 of 80 with new songs, then set `PARTS = True`. The tests of the switched-on state still run.
- **Redo a section is off on this engine too** (`ace_native.REDO = False`). It works (`repaint` on the turbo model) but its takes
  were never judged, and 2.3.0 offers only what was. The Python engine and Lyria 4 keep it. After judging, set
  `REDO = True`; the help page, the release notes and the two setup texts say what it does today.
- **`remix_clip`** `{caption, strength, start_s, end_s, count 1-4, sources, lyrics, track_name}`: `cover-nofsq` or `cover` on the
  turbo model. `REMIX_STRENGTHS` maps the three words to the model's settings. The result gets the loudness of the original.
  Measured on six clips from synthesis (likeness to the original's notes / its hits / difference in band balance):

  | Setting | Notes | Hits | Balance | Offered as |
  |---|---|---|---|---|
  | `cover-nofsq` 0.88 | .96 | .93 | 1.0 dB | |
  | `cover-nofsq` 0.75 | .91 | .89 | 1.4 dB | Close (the default) |
  | `cover-nofsq` 0.63 | .81 | .85 | 2.2 dB | |
  | `cover-nofsq` 0.50 | .71 | .69 | 3.6 dB | Free |
  | `cover-nofsq` 0.38 | .44 | .35 | 5.1 dB | |
  | `cover-nofsq` 0.25 | .17 | .19 | 5.7 dB | |
  | `cover` 1.0 | .27 | .49 | 5.0 dB | Freest |

  The model fades out where its source ends, so `_go_round` pads a clip that has nothing around it with its own end and
  beginning. A take that is silent where the original plays is dropped and made once more. The model also fills rests: a lead
  that starts in bar 3 got 3 s of sound before it, 10 dB over its own notes. So at Close and Free `_rests` keeps every rest of
  a second or more silent. Freest is new music and may play there.
- **Routes:** `POST /api/daw/ai/models/install` takes `size` (`full`, `small`); `cancel-install` and `remove` take `model`;
  `GET /api/daw/ai/models/licences` gives the licence texts.
- **Quitting:** the app ends the server at exit. If the app was killed, the next start of a model ends the one left over
  (`<home>/ai/servers.json`).
