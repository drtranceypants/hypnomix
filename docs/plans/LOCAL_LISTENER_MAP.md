# Local, Open-Weights Listener Map

Design map for the third item in [docs/ROADMAP.md](../ROADMAP.md) section **(c) Later**:

> **A local, open-weights listening model**, so notes by ear need no cloud model. Advice only, labelled as such, never a source of numbers, run on the person's own computer.

Everything below is grounded in the current codebase (`file:line` references) and published model/runtime documentation. Anything not yet measured on target hardware or verified against real songs is marked **(to verify)**.

---

## 1. How the cloud Listener works today

### Module, providers, and prompts
- **Core module:** `hypnomix/ears/critique.py` (`hypnomix critique`).
- **Providers:** `LISTENERS` (`hypnomix/ears/critique.py:50-58`) defines two cloud providers (`gemini` and `openrouter`), both called through OpenAI-compatible HTTP endpoints (`https://generativelanguage.googleapis.com/v1beta/openai/` and `https://openrouter.ai/api/v1`) using the `openai` Python client (`hypnomix/ears/critique.py:320-339`).
- **Settings and keys:** stored in `~/.hypnomix/ai.json` (or `$HYPNOMIX_HOME/ai.json`, `hypnomix/ears/critique.py:37`), with fallback to `GEMINI_API_KEY` / `OPENROUTER_API_KEY` (`hypnomix/ears/critique.py:82-102`).
- **Prompt:** `PROMPT` (`hypnomix/ears/critique.py:61-71`) asks for specific producer notes with `mm:ss` timestamps, explicitly tells the model it hears a reduced mono (~16 kHz) copy, forbids judging stereo width, air/sibilance above ~8 kHz, or exact loudness/peaks by ear, forbids suggesting quantising or hard pitch correction, and asks for the three highest-impact changes at the end.
- **Optional text context:** `context()` (`hypnomix/ears/critique.py:296-309`) appends `--profile` (capped at 6,000 chars, `:279`), `--measure` JSON (capped at 6,000 chars, `:279`), and `--scan` `REVIEW.md` (capped at 10,000 chars, `:293`). `_context_file()` (`:261-279`) refuses hidden files, hidden folders, files over 1 MB, and `ai.json`.

### What is sent and what comes back
- **Audio encoding:** `listen()` (`hypnomix/ears/critique.py:312-348`) runs `ffmpeg -y -loglevel error -i <path> -vn -ac 1 -ar 22050 -b:a 64k` (plus `-t <seconds_limit>` if truncated) into a temporary directory, base64-encodes the MP3, and sends it as an `input_audio` content part alongside the text prompt (`:325-339`).
- **Consent and length guard:** `estimate()` (`:162-180`) estimates tokens (~25 audio tokens/s + text tokens + 1,500 output tokens) and cost. `describe()` (`:183-194`) formats a one-sentence summary. Songs over `LONG_MINUTES = 12` (`:41, :197-199`) trigger a warning offering the whole file or the first 12 minutes. In a terminal, `main()` asks `y/N`; non-interactively it refuses unless `--yes` is passed (`:400-425`).
- **Return value and cache:** `listen()` returns `(text, usage)` where `text` is Markdown notes and `usage` is `dict(provider, model, input, output, cost)` (`:340-348`). Results are cached in `$HYPNOMIX_HOME/cache/listen/<sha256[:40]>.json` keyed on file fingerprint (size + first/last 1 MB), provider, model, question, context hash, prompt hash, and `seconds_limit` (`:203-246`). The CLI writes `hypnomix-out/critique/<stem>.md` (`:437-443`).

### How the app shows it as advice
- **Chat shell guard:** `hypnomix/app/chat.py:42-44` puts `critique` in `FORBIDDEN`, forcing the Assistant to use the `listen` tool (`chat.py:349-359, :1103-1104, :1221-1298`) instead of running the CLI directly.
- **UI settings:** `hypnomix/app/chat.js:107-131` renders the Listener panel in the Assistant tab. It defaults to **Off (your audio stays on this computer)**.
- **Per-listen confirmation:** `listen_tool()` checks the cache first (`chat.py:1250-1252`); on a miss it calls `ask_ok("listen", ...)` (`:1265, :1273`), which `chat.js:45-52` renders as a confirmation card before anything is sent.
- **Advice-only framing:**
  - `listen_tool()` wraps the returned notes in `<file-data>` via `data(...)` with a header stating which model listened and that it heard mono, reduced audio (`chat.py:1297-1298`), and saves a copy as `listen - <stem>.md` inside the scan folder (`:1290-1296`).
  - The Assistant system prompt (`chat.py:1352-1355`) states: *"weigh its notes against HypnoMix's measurements, which win on numbers, and never turn its notes into fixes they didn't approve."*

---

## 2. Candidate open-weights audio-language models

### Licence filter
HypnoMix is MIT-licensed and is used by independent artists releasing music commercially. Only models whose weights carry a permissive licence allowing commercial and personal use (Apache-2.0 or MIT) are eligible for default download:

| Model | Licence | Eligible? | Notes |
|---|---|---|---|
| **Qwen2.5-Omni-7B** | Apache-2.0 ([HF 7B](https://huggingface.co/Qwen/Qwen2.5-Omni-7B)) | **Yes (primary candidate)** | End-to-end audio+text understanding; GGUF builds exist for `llama.cpp` ([ggml-org GGUF](https://huggingface.co/ggml-org/Qwen2.5-Omni-7B-GGUF)), but that GGUF repo is tagged `qwen-research`, not Apache-2.0: which licence the converted files carry is *(to verify)*; HypnoMix may need to convert and host the GGUF itself. |
| **Qwen2.5-Omni-3B** | Qwen Research License (`qwen-research`, [HF 3B](https://huggingface.co/Qwen/Qwen2.5-Omni-3B)) | **No — excluded** | Non-commercial research licence, unlike the 7B. |
| **Qwen2-Audio-7B-Instruct** | Apache-2.0 ([HF](https://huggingface.co/Qwen/Qwen2-Audio-7B-Instruct)) | **Yes (fallback, weak)** | Predecessor to Qwen2.5-Omni; weaker on music reasoning benchmarks *(to verify)*. The `llama.cpp` multimodal docs say no pre-quantized GGUF is published for it because of very poor results ([llama.cpp docs/multimodal.md](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md)), so it is a fallback in name only until Phase 0 shows otherwise. |
| **Voxtral-Mini-3B-2507** | Apache-2.0 ([Mistral](https://mistral.ai/news/voxtral), [HF](https://huggingface.co/mistralai/Voxtral-Mini-3B-2507)) | **Yes (small-computer candidate)** | Speech-focused; the model card says it handles up to 40 minutes of audio for understanding with a 32k context, so a whole song fits in one pass. Hugging Face counts about 4.7B parameters in its weights (the name says 3B), and the card does not mention music. The [ggml-org GGUF](https://huggingface.co/ggml-org/Voxtral-Mini-3B-2507-GGUF) carries no licence tag, so the converted files' licence is *(to verify)*. `llama.cpp` lists Voxtral among its supported audio models ([docs/multimodal.md](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md)); music-mix critique quality *(to verify)*. |
| **Phi-4-multimodal-instruct** (5.6B) | MIT ([HF](https://huggingface.co/microsoft/Phi-4-multimodal-instruct)) | **Yes (secondary)** | Speech-focused (OpenASR); the card suggests at most 40 s of audio for general tasks (30 min only for summarising speech), and `llama.cpp`'s multimodal docs do not list it as an audio model, so it needs another runtime; music understanding *(to verify)*. |
| **Audio Flamingo 2 / 3 / Music Flamingo** | NVIDIA OneWay Noncommercial License ([GitHub](https://github.com/NVIDIA/audio-flamingo)) | **No — excluded** | Long-audio music models (the repo states up to 5 min for Audio Flamingo 2 and 10 min for Audio Flamingo 3; Music Flamingo's limit is not stated), but the checkpoints are non-commercial only (the code is MIT). |
| **Gemma 4** (`E2B` / `E4B`) | Apache-2.0 ([HF E4B](https://huggingface.co/google/gemma-4-E4B-it), [HF E2B](https://huggingface.co/google/gemma-4-E2B-it), [Gemma 4 licence](https://ai.google.dev/gemma/docs/gemma_4_license)) | **Yes (candidate, to test in Phase 0)** | Hugging Face counts about 8.0B (E4B) and 5.1B (E2B) parameters in the weights. `llama.cpp`'s multimodal docs list both with audio input ([docs/multimodal.md](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md)). Audio length limit, GGUF licence and music quality *(to verify)*. |
| **Qwen3-Omni-30B-A3B-Instruct** | Apache-2.0 ([HF](https://huggingface.co/Qwen/Qwen3-Omni-30B-A3B-Instruct)) | **Yes, but large** | About 35B parameters in the weights (a mixture of experts, about 3B active); `llama.cpp` lists it with audio input ([docs/multimodal.md](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md)). Likely too big for a 16 GB computer even at Q4 *(to verify)*; a later "large" tier at most. |
| **Gemma 3n** (`e2b` / `e4b`) | Gemma Terms of Use ([Google](https://ai.google.dev/gemma/terms)) | **Excluded for now** | Custom licence with use restrictions rather than Apache-2.0/MIT; revisit only if legal review clears it *(to verify)*. |

### Sizes, memory, and speed estimates (3–4 minute song)

At `Q4_K_M` quantization plus an F16/Q8 audio projector (`mmproj`) in `llama.cpp` (`mtmd`), a 3–4 minute song encoded at ~25 audio tokens/s (the rate HypnoMix assumes for Gemini, `hypnomix/ears/critique.py:39`; each local model's own rate *(to verify)*, and Voxtral's 32k context holding 40 minutes suggests a lower rate for it) produces ~4,500–6,000 audio tokens, plus ~1,500–2,000 text tokens (prompt + context + output), requiring an ~8,192-token context window.

> **Important constraint — native audio window:** Qwen2-Audio and Qwen2.5-Omni use a Whisper-style audio encoder, which may take audio in ~30-second (3,000 mel frame) chunks *(to verify: the Qwen2-Audio model card does not state a limit)*. How `llama.cpp`'s `mtmd` handles a 3–4 minute WAV/MP3 (automatic chunking vs truncation at 30 s) is **(to verify)**. If the encoder caps at 30 s per pass, HypnoMix can either feed overlapping 30–60 s section windows (using `hypnomix sections`) and summarise them in a final text pass, or adopt a long-context Apache-2.0 model once one is available.

| Model (`Q4_K_M` + `mmproj`) | Download size *(to verify)* | RAM / VRAM needed (8k ctx) *(to verify)* | Apple-silicon Mac (16 GB, Metal) *(to verify)* | Windows + GPU (8–12 GB VRAM, CUDA/Vulkan) *(to verify)* | Windows CPU-only (16 GB RAM, AVX2) *(to verify)* |
|---|---|---|---|---|---|
| **Qwen2.5-Omni-7B** | ~4.7 GB (Q4_K_M, [ggml-org](https://huggingface.co/ggml-org/Qwen2.5-Omni-7B-GGUF)) + `mmproj` 1.55 GB (Q8_0) or 2.64 GB (f16) | ~7.5–9.0 GB | ~40–90 s total | ~25–60 s total (needs ≥8 GB VRAM; spills to RAM on 6 GB) | ~5–12 min total |
| **Voxtral-Mini-3B-2507** | ~3.2 GB (Q4_K_M 2.47 GB + `mmproj` Q8_0 0.72 GB, [ggml-org](https://huggingface.co/ggml-org/Voxtral-Mini-3B-2507-GGUF)) | ~5.0–6.0 GB | ~25–50 s total | ~20–40 s total | ~2–6 min total |

*Practical default:* **Voxtral-Mini-3B-2507** for laptops with 8–16 GB RAM or CPU-only Windows (the Qwen2.5-Omni-3B is excluded by its licence); **Qwen2.5-Omni-7B** as an optional "higher quality" tier for 16 GB+ Apple-silicon Macs or Windows PCs with ≥8 GB VRAM. Both choices depend on the Phase 0 ear test *(to verify)*.

### Quality notes from published evaluations
- **MMAU (Massive Multi-Task Audio Understanding and Reasoning Benchmark, [arXiv:2410.19168](https://arxiv.org/abs/2410.19168)):** Evaluates speech, environmental sound, and music reasoning (genre, instruments, structure, music QA).
  - **Qwen2.5-Omni-7B** reports 65.60 average and 69.16 on the MMAU Music subset ([model card](https://huggingface.co/Qwen/Qwen2.5-Omni-7B)); whether it led open-weights models at release is *(to verify)*.
- **Gap between benchmarks and HypnoMix:** MMAU clips are short (typically ≤30 s *(to verify)*) and test recognition/QA rather than full-song mix engineering (energy arc, vocal intelligibility in a chorus, low-end mud, harshness). Before shipping a default model, run it on the same internal listening check noted in `hypnomix/ears/critique.py:44-46` (tempo, when a line is first sung, when an instrument fades, plus mix-balance notes) and compare against the cloud picks *(to verify)*.

---

## 3. How HypnoMix downloads it (Setup extra + fingerprint check)

HypnoMix has two existing download patterns:
1. **`hypnomix/extras.py`** — installs Python packages from PyPI into `~/.hypnomix/extras/pyXY` for small/medium Python extras (`reference`, `plugins`, `ml`).
2. **`hypnomix/app/engine_addon.py` + `hypnomix/app/engine_addon.json`** — downloads a platform-specific binary archive from a URL pinned in a manifest shipped inside the app, checks its **SHA-256 fingerprint before unpacking**, verifies licence/notice files, and atomically swaps it into `$HYPNOMIX_HOME/engine/<version>/`.

A local listener needs both a native inference runtime (`llama-server` from [llama.cpp](https://github.com/ggml-org/llama.cpp), MIT licence) and multi-gigabyte model weight files (`*.gguf` + `mmproj*.gguf`). Therefore it should follow the **`engine_addon.py` pattern**, not `extras.py`:

- **Shipped manifest:** `hypnomix/app/listener_addon.json` inside the app package (never overridden by environment variables or web requests, mirroring `engine_addon.py:20-21, :81-102`).
  - `runtime`: per-platform `llama-server` archive (`mac-arm64`, `windows-x64-cpu`, `windows-x64-vulkan`, `windows-x64-cuda`), each with `url`, `sha256`, `size`, and licence (`MIT`).
  - `models`: named model kits (e.g. `voxtral-mini-3b-q4_k_m`, `qwen2.5-omni-7b-q4_k_m`), each with `files` (`model.gguf`, `mmproj.gguf`), per-file `url`, `sha256`, `size`, `licence` (`Apache-2.0`), `min_ram_gb`, and `max_audio_seconds`.
- **Storage location:** `$HYPNOMIX_HOME/listener/` (`runtime/<version>/` and `models/<model-id>/`), following the add-on's `home()` (`HYPNOMIX_HOME` or `~/.hypnomix`, `engine_addon.py:148-153`).
- **Download and verification:** reuse `hypnomix/store/install.py` (`check_space`, `download`, `unpack`) just as `engine_addon.py:443-522` does:
  1. Check free disk space (the engine asks for `size * 3 + 256 MB`, `engine_addon.py:482`; raw GGUFs need no unpacking, so `size * 2 + 512 MB` may be enough *(to verify)*).
  2. Download over HTTPS into a private staging folder (`.incoming-<hex>`) with a size cap (`size + SLACK`) and deadline.
  3. Verify SHA-256 **before** unpacking or moving into place; delete on mismatch.
  4. Verify kit contents (`bin/llama-server` executable, `LICENSE`, `NOTICE.txt`, no symlinks, no control characters).
  5. Record `ADDON.json` (version, sha256, platform, date) and atomically swap into place (`_swap`, `engine_addon.py:525-538`).
- **User control:**
  - Setup tab gets a **Local Listener** card (next to Extras / HypnoMix Studio) showing size, RAM requirement, and licence, with **Add** / **Remove** buttons.
  - CLI command `hypnomix listener [status|install|remove|where]` mirrors `hypnomix engine` (`engine_addon.py:645-718`): report-only by default, mutates only with `--yes`, refuses removal while the local server is running.

---

## 4. How HypnoMix runs it (local process, no network)

- **Runtime:** `llama-server` from `llama.cpp` with `mtmd` audio support (`--model <model.gguf> --mmproj <mmproj.gguf>`).
- **Network isolation:** bind strictly to loopback (`--host 127.0.0.1 --port <ephemeral>`), with a per-launch random API key (`--api-key <token>`, [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)) so other users/processes on a shared computer cannot query it. Launch it only with local file paths (`--model`, `--mmproj`), never `-hf` or `--mmproj-url`, which download from the internet; send audio only as base64 data, never as a URL, and leave `--media-allow-private-urls` off (the server can fetch media URLs a client passes, same README). That no other outbound request happens during inference is *(to verify)* in Phase 0.
- **Process lifecycle:**
  - Started on demand when a local listen is requested, and shut down after an idle timeout (e.g. 5 minutes) or when the HypnoMix app exits, so 5–9 GB of RAM/VRAM is not held indefinitely.
  - Tracked with a `.running` file in `$HYPNOMIX_HOME/listener/.running` (same PID-liveness check as `engine_addon.py:194-264`) so `hypnomix listener remove --yes` refuses to delete files in use.
  - Hardware acceleration selected automatically by platform: Metal on `mac-arm64`; Vulkan or CUDA on Windows when a compatible GPU is detected, with automatic fallback to CPU (`-ngl 0`) if GPU init fails.

---

## 5. Plugging in behind the same interface as the cloud Listener

Because `llama-server` exposes an OpenAI-compatible `/v1/chat/completions` endpoint with multimodal input ([server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md); that it takes the same `input_audio` part HypnoMix sends is *(to verify)* in Phase 0), the local listener plugs directly into `hypnomix/ears/critique.py` with minimal branching:

1. **`LISTENERS` in `hypnomix/ears/critique.py:50-58`:** add a `"local"` entry:
   - `label="Local listener (on this computer)"`, `local=True`, `env=""`, `keys_at=""`, `picks` populated from installed/manifest local models.
2. **`listener()` (`critique.py:82-102`):** when `provider == "local"`, return `("local", local_server_url, model_id, ephemeral_token)` without requiring a saved API key.
3. **`estimate()` and `describe()` (`critique.py:162-194`):**
   - `cost=0.0`, `basis="runs on this computer (free, nothing uploaded)"`.
   - `describe()` reports: file name, length, local model name, estimated time/RAM, and *"runs on this computer; nothing is uploaded"*.
4. **`listen()` (`critique.py:312-348`):**
   - Ensures the local `llama-server` is running for the chosen model, sends the same `PROMPT` + question + context + audio payload (WAV or MP3 depending on what `llama-server` `mtmd` accepts — *(to verify)*), and returns `(text, usage)` with `cost=0.0`.
   - If the song exceeds the model's native audio window (e.g. 30 s), runs a chunked pass (e.g. per section or fixed windows) followed by a local text-only synthesis pass into the same Markdown format *(to verify)*.
   - Caching (`cache_key`, `cached`, `remember` at `:218-246`) works unchanged: re-asking the same question returns saved notes immediately without re-running inference.
   - `audio_models()` (`critique.py:140-160`, called by the app at `chat.py:2439`) sends every provider that is not `gemini` to OpenRouter's public model list over the internet. It needs its own `local` branch that lists the installed kits and makes no network call.
5. **App UI (`hypnomix/app/chat.py:227-239, :281-291, :1221-1298` and `hypnomix/app/chat.js:107-131`):**
   - `"Local (on this computer)"` appears in the Listener **Service** dropdown alongside Google Gemini and OpenRouter.
   - When `"local"` is selected, `chat.js` hides the API key input and instead shows installed status (or a link to Setup -> Local Listener if not yet downloaded).
   - The cloud-only wording has to change with it: the `critique` refusal in the chat (`chat.py:42-44`), the settings error "listening works with Google Gemini or OpenRouter" (`chat.py:284-285`), the "Listening is off" reply (`chat.py:1228-1229`), the `listen` tool description ("a cloud listening model (Gemini)", `chat.py:350`), the model-list error "choose Google Gemini or OpenRouter as the listener first" (`chat.py:2438`), the context-file refusals that say text "is sent to a cloud model" (`critique.py:261-273`), and the Listener panel's own heading and comment, which say the listener is "a Google model" (`chat.js:107-108, :117`). Whether `critique` stays forbidden in the chat for the local provider is a decision for Phase 3 *(to verify)*.
   - The cost tally in `listen_tool()` (`chat.py:1283-1289`) marks every provider that is neither priced nor `gemini` as unpriced; a local listen should count as free instead.
   - `listen_tool()` still shows a lightweight confirmation card (showing file, length, local model, and *"runs on this computer; nothing leaves your machine"*) so the person knows before a heavy local inference pass starts.

---

## 6. Keeping its notes advice only and never a source of numbers

The local listener inherits every guardrail already enforced on the cloud Listener, plus explicit local-model labelling:

1. **Prompt boundary:** uses the same `PROMPT` (`hypnomix/ears/critique.py:61-71`) forbidding by-ear LUFS, true peak, stereo width, or >8 kHz sibilance judgements and deferring all numbers to HypnoMix's measurements.
2. **Untrusted data wrapping:** `listen_tool()` wraps the output in `<file-data>` via `data(...)` (`hypnomix/app/chat.py:1297-1298`) with a clear header:
   `[Local listener · <model> listened to <file> on this computer; advice by ear only, never a source of numbers]`
3. **Assistant system prompt:** keeps `hypnomix/app/chat.py:1352-1355` (*"weigh its notes against HypnoMix's measurements, which win on numbers, and never turn its notes into fixes they didn't approve"*).
4. **No numeric pipeline coupling:** local listener output is written only as Markdown (`hypnomix-out/critique/<stem>.md` or `<scan>/listen - <stem>.md`), never parsed into `findings.json`, never used to set EQ/compressor/limiter parameters, and never able to approve or apply a fix.

---

## 7. Step-by-step plan with tests

### Phase 0 — Feasibility spike (no repo changes)
1. Run `llama-server` (`llama.cpp` `mtmd`) with `Voxtral-Mini-3B-2507`, `Gemma 4 E4B` and `Qwen2.5-Omni-7B` (each Q4_K_M) on an Apple-silicon Mac and a Windows machine (with and without GPU).
2. Verify:
   - Exact `input_audio` format accepted by `llama-server` (`wav` vs `mp3`, sample rate).
   - Behaviour on a 3–4 minute song (native long-audio handling vs 30 s windowing).
   - Wall-clock time, peak RAM/VRAM, and quality on HypnoMix's listening check (`hypnomix/ears/critique.py:44-46`).
3. Record verified numbers in this doc and remove *(to verify)* tags.

### Phase 1 — Add-on downloader (`listener_addon.py` + `listener_addon.json`)
1. Add `hypnomix/app/listener_addon.py` and `hypnomix/app/listener_addon.json` modelled on `hypnomix/app/engine_addon.py`.
2. Wire `hypnomix listener [status|install|remove|where]` into `hypnomix/cli.py`.
3. **Tests (`tests/test_listener_addon.py`):**
   - Manifest validation (rejects HTTP, bad SHA-256, zero size, malformed version).
   - Download + SHA-256 mismatch deletes staging file and leaves nothing installed (against a local `http.server` in the test, no internet).
   - Atomic swap, `ADDON.json` recording, and refusal to remove while `.running` points to a live PID.
   - Report-first CLI (`install` and `remove` without `--yes` change nothing).

### Phase 2 — Local server lifecycle and `critique.py` integration
1. Add `hypnomix/ears/local_server.py` to launch/stop `llama-server` on `127.0.0.1:<port>` with a random per-process token and idle shutdown.
2. Add `"local"` provider to `hypnomix/ears/critique.py` (`LISTENERS`, `listener()`, `estimate()`, `describe()`, `listen()`), plus chunked-window fallback if Phase 0 shows a 30 s encoder cap.
3. **Tests (`tests/test_local_listener.py`):**
   - Synthetic 5-second WAV generated in-test + mock loopback OpenAI-compatible HTTP server (no real weights or network).
   - `critique --provider local --estimate` prints local/free description and sends nothing.
   - `critique --provider local --yes` calls the loopback server, caches the result, and a second call hits the cache without calling the server.
   - Verifies zero outbound network calls (including `audio_models("local")`) and that `usage["cost"] == 0.0`.
   - Verifies broken audio input exits with code 2 and one plain sentence.

### Phase 3 — App UI, Setup, and documentation
1. Add the **Local Listener** card to Setup (`hypnomix/app/setup.py`, `hypnomix/app/setup.js`) and `"local"` option to the Assistant's Listener panel (`hypnomix/app/chat.py`, `hypnomix/app/chat.js`).
2. Update wiki articles (`18-assistant.html`, `18-setup.html`, `26-features.html`, `28-faq.html`), `README.md`, and `docs/ROADMAP.md` in the same commit.
3. **Tests (`tests/test_chat_local_listener.py`, `tests/test_wiki.py`, `tests/test_repo_rules.py`; there is no `tests/test_docs.py` today):**
   - `chat.py` settings round-trip with `listen_provider="local"` (no key required).
   - `listen_tool()` wraps local notes in `<file-data>` with the advice-only header and saves `listen - <stem>.md`.
   - Wiki, docs, and repo-rules suites pass cleanly.

### Phase 4 — Cross-platform verification
1. Test `hypnomix listener install --yes` and `hypnomix critique --provider local` on Apple-silicon Mac (Metal) and Windows (CUDA/Vulkan and CPU-only).
2. Measure real-song timings and update the Setup size/speed estimates before release.
