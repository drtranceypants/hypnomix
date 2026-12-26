"""Guided setup: what the app shows the first time it opens (and again from the Setup button).

It asks how you want to work, which DAW you use (Ableton Live, REAPER, HypnoDAW or something else; and
whether you'd like teacher mode: hypnomix/app/teacher.py, a guided course: a tour of HypnoMix in your DAW for people who
already engineer, or a 101 crash course for people new to audio), and sets that up. There are two installers per
platform: HypnoDAW (the full desktop DAW, bundling its verified engine so the Studio tab opens immediately) and
HypnoMix (Plugin Suite and DAW companion — pure MIT, where HypnoDAW remains an optional add-on in Setup). Choosing it shows what it is, and only the
button "Add HypnoDAW" fetches it (hypnomix/app/engine_addon.py; the address and the SHA-256 come from the manifest
shipped inside the app, never from a request). The engine is for Apple-silicon Macs, with a beta for Intel Macs and Windows (marked "beta" in the manifest and on
the page); where no archive is published for the computer it says so and the choice is remembered:
  app       just the app: you click through scan → review → apply. No AI, no account, free
  key       the app's Assistant with an AI service's key (Google Gemini's free tier, Claude, OpenRouter, OpenAI…)
  local     the Assistant with an open-source model on this computer (Ollama or LM Studio): free and private
  desktop   a desktop AI app runs HypnoMix for you (Claude Code in the Claude app or a terminal, Codex, Cursor…)

Then the connection to your DAW (Live: `hypnomix install`; REAPER: the bridge; only on a click), and for desktop AI apps a `hypnomix`
command and a folder with the agent guide and the Claude Code skills; then the optional extras (hypnomix/extras.py),
each installed only on a click. Keys are saved by the Assistant's own settings (~/.hypnomix/ai.json,
readable by your account alone on a Mac; on Windows the user folder's own protection). The setup's own answers are in ~/.hypnomix/setup.json (the folder HYPNOMIX_HOME names, if set).

Costs are estimates from list prices for one typical song (scan to approved fixes, about 40 assistant steps:
~1.2 M input tokens, most of them repeated context, and ~20 k output tokens). The guide docs/guides/09-setup-and-ai.md
(the wiki article "Setting Up, and Choosing an AI") shows the same numbers: change both together."""
import io, json, os, re, shutil, sys, threading, time
from contextlib import redirect_stdout
from pathlib import Path

from hypnomix.core import paths, prices

STATE = paths.HOME / "setup.json"       # the same home as the rest of HypnoMix: HYPNOMIX_HOME moves it (default ~/.hypnomix)
VERSION = 3                      # bump when the setup gains a step people who finished it should see

# one typical song through the Assistant: what the cost estimates assume
TYPICAL = dict(input=1_200_000, repeated=0.9, output=20_000)
PRICES_CHECKED = prices.CHECKED

# $ per million tokens: (input, output, repeated-context price or None when not counted). Claude's repeated
# context is the prompt cache (1-hour writes cost 2x input), as the Assistant uses it. The numbers come from the one
# table in hypnomix/core/prices.py (the Assistant's cost counter and the guide read the same one).
PRICES = {
    "claude-opus-5-5":   prices.for_setup("claude-opus-5-5"),
    "claude-sonnet-5-5": prices.for_setup("claude-sonnet-5-5"),
    "claude-haiku-5-5":  prices.for_setup("claude-haiku-5-5"),
    "gemini-flash":      None,       # filled by _gemini_row(): its price depends on the day (prices.GEMINI_FROM)
}


def _gemini_row():
    pi, po = prices.gemini_price()
    return dict(label=prices.GEMINI["label"], inp=pi, out=po, cached=None, write=None, note=prices.GEMINI["note"])


PRICES["gemini-flash"] = _gemini_row()


def song_cost(p, long=False):
    """What one typical song costs on model p. long=True: a very long session, whose requests pass the 100,000-token
    prompt size above which Haiku's price is higher (other models have one price, so it changes nothing for them)."""
    t = TYPICAL
    if p == "gemini-flash":                      # the price in force today, not the one on the day the app was started
        PRICES[p] = _gemini_row()
    d = prices.for_setup(p, long=True) if long and p in prices.TIERS else PRICES[p]
    if d["cached"] is None:
        return t["input"] / 1e6 * d["inp"] + t["output"] / 1e6 * d["out"]
    fresh = t["input"] * (1 - t["repeated"])
    return (fresh / 1e6 * d["write"] + t["input"] * t["repeated"] / 1e6 * d["cached"] + t["output"] / 1e6 * d["out"])


def money(x):
    return "under $0.01" if x < 0.01 else f"about ${x:.2f}" if x < 10 else f"about ${x:.0f}"


def modes():
    c = {k: money(song_cost(k)) for k in PRICES}
    longhaiku = money(song_cost("claude-haiku-5-5", long=True))
    return [
        dict(id="app", title="Just the app", tag="free · no account",
             cost="$0",
             what="You click through it yourself: make parts, fix, mix and master, and hear each change before you keep it. The Teacher and the Wiki show every step.",
             pros=["Free, nothing to sign up for", "Nothing leaves your computer", "Every tool works: the AI options only explain and drive them"],
             cons=["You find your way and decide on your own", "No one to ask \"what does this mean?\" in plain words"]),
        dict(id="cli", title="Use an installed AI CLI (subscription, no API key)", tag="existing CLI login",
             cost="Included in your Claude, OpenAI Codex, Google Gemini, or Antigravity (Neon) CLI subscription",
             what="Connect Claude Code (claude), OpenAI Codex CLI (codex), Google Gemini CLI (gemini), or Antigravity / Neon CLI (agy) to the Assistant, with the login you already have. It makes parts, checks, mixes and masters when you ask. No API key needed.",
             pros=["Works right inside the app, with no API key",
                   "Uses the login you already have (the app never reads or stores it)",
                   "Every safety check stays on: a change to your song still waits for your click"],
             cons=["Requires claude, codex, gemini, or agy installed and signed in on this computer",
                   "Subject to your CLI subscription's usage limits"]),
        dict(id="key", title="Assistant with an API key", tag="recommended to start: Gemini free tier",
             cost=f"Gemini free tier $0 (daily limits) · Gemini paid {c['gemini-flash']} per song · Claude Haiku {c['claude-haiku-5-5']} ({longhaiku} on a very long song), Sonnet {c['claude-sonnet-5-5']}, Opus {c['claude-opus-5-5']} per song",
             what="You say what you want and the Assistant does the work: it answers questions, runs the checks and explains what they found, makes parts, mixes and masters. It asks before anything changes your song. You paste a key from the AI company; you pay them per use (or not at all on Gemini's free tier).",
             pros=["Works right inside the app, no other program", "Pay only for what you use; Gemini's free tier costs nothing",
                   "Gemini can also be the Listener: it hears a bounce and gives notes by ear (off until you turn it on)"],
             cons=["You need an account and a key with that company", "The text reports (not your audio, unless you allow a listen) go to that company",
                   "On Gemini's free tier Google may use what you send to improve its products; its paid tier doesn't",
                   "Costs add up on long sessions with the bigger models"]),
        dict(id="local", title="Assistant with a model on this computer", tag="free · private · slower",
             cost="$0 (your electricity)",
             what="An open-source model runs on your own computer through Ollama or LM Studio, and the Assistant talks to it. Nothing goes online.",
             pros=["Free and fully private, works offline", "No account, no key, no usage limits"],
             cons=["Needs a recent computer: 16 GB of memory for a good model (8 GB for a small one)", "Slower, and small models make more mistakes when running tools",
                   "A few GB download per model"]),
        dict(id="desktop", title="A desktop AI app does the work", tag="most capable · subscription",
             cost="Recommended to start ($20 / month): Claude Pro (Claude Code Opus 5.5) or Google AI Pro (Antigravity Neon 4). Higher tiers for heavy use; other agents have their own plans",
             what="Claude Code (Opus 5.5) or Google Antigravity (Neon 4) — plus other agents like Codex or Cursor — works for you: checks, new parts, mixing and mastering, through a whole song or many. This sets up a `hypnomix` command and a folder with the instructions the agent reads.",
             pros=["The strongest option for long, many-step work: whole songs, batches, your own requests", "Flat $20 / month plans to start (Claude Code Opus 5.5 or Google Antigravity Neon 4) instead of paying per use",
                   "Comes with HypnoMix skills and agent instructions (CLAUDE.md / AGENTS.md) ready for Claude Code, Google Antigravity, Codex, and Cursor"],
             cons=["A monthly subscription, with usage limits", "Happens in a chat with the agent, beside the app rather than inside it",
                   "Each change still waits for your OK, so expect to read and approve as it goes"]),
    ]


PROVIDER_GUIDES = {
    "gemini": dict(label="Google Gemini", model="gemini-flash-latest", url="https://aistudio.google.com/apikey",
                   steps=["Open aistudio.google.com/apikey (Google AI Studio) and sign in with any Google account.",
                          "Click Create API key. If it asks for a project, let it create one.",
                          "Copy the key (it starts with AIza) and paste it below.",
                          "Free tier: no card needed, with daily limits. For higher limits, set up billing in AI Studio (the paid tier)."],
                   listen=True),
    "anthropic": dict(label="Claude (Anthropic)", model=prices.DEFAULT_CLAUDE_MODEL, url="https://console.anthropic.com/settings/keys",
                      steps=["Open console.anthropic.com and sign up or sign in.",
                             "Under Billing, add credit (prepaid; you can set a monthly limit).",
                             "Under Settings → API keys, click Create Key, copy it (it starts with sk-ant-) and paste it below.",
                             "A Claude Pro or Max subscription is separate and doesn't include API keys: for that, choose \"A desktop AI app\" instead."]),
    "openrouter": dict(label="OpenRouter", model="google/gemini-3.8-flash", url="https://openrouter.ai/keys",
                       steps=["Open openrouter.ai and sign in.", "Add credit under Credits.",
                              "Under Keys, create a key, copy it (it starts with sk-or-) and paste it below.",
                              "One key reaches models from many companies; prices are on each model's page."], listen=True),
    "openai": dict(label="OpenAI", model="", url="https://platform.openai.com/api-keys",
                   steps=["Open platform.openai.com, sign in and add credit under Billing.",
                          "Under API keys, create a key, copy it (it starts with sk-) and paste it below."]),
}

LOCAL_GUIDES = {
    "ollama": dict(label="Ollama", url="https://ollama.com/download", model="gpt-oss:20b", base_url="http://localhost:11434/v1",
                   steps=["Download Ollama from ollama.com/download and open it (it runs in the menu bar / system tray).",
                          "Get a model built for tool use. In Terminal (Mac) or PowerShell (Windows): ollama pull gpt-oss:20b  (about 14 GB, needs 16 GB of memory; with 8 GB use qwen3:8b instead and change the model name below).",
                          "Give it room to think: in Ollama's Settings, drag the context length to 64k (the Assistant reads long reports).",
                          "Leave Ollama running, then click Test below."]),
    "lmstudio": dict(label="LM Studio", url="https://lmstudio.ai", model="", base_url="http://localhost:1234/v1",
                     steps=["Download LM Studio from lmstudio.ai and open it.",
                            "Search for and download a model with tool use (gpt-oss 20B, or Qwen3 8B with 8 GB of memory), then load it with a context length of 64k.",
                            "Open the Developer tab and switch Start server on (port 1234), then click Test below."]),
}


STATE_LOCK = threading.RLock()            # every read-change-write of setup.json (two clicks, two tabs)


def load():
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}     # a file that holds something else (edited by hand) reads as "not set up yet"


def save(d):
    """setup.json: mode 0600, in a 0700 folder, and written whole or not at all (a temporary file swapped in). A plain
    write that a crash cut off would read as "setup never finished" and show the first-run setup again."""
    from hypnomix.core import atomic
    with STATE_LOCK:
        paths.private_dir(STATE.parent)
        atomic.keep_damaged(STATE)
        atomic.write_text(STATE, json.dumps(d, indent=1), backup=False)
        try:
            os.chmod(STATE, 0o600)
        except OSError:
            pass


def bundled():
    """Running from an installer (the Mac app, the Windows setup), not a source checkout."""
    from hypnomix.extras import bundled as b
    return b()


def _bin_dir():
    exe = Path(sys.executable).resolve()
    for d in (exe.parents[2] / "bin", exe.parent.parent / "bin"):      # Mac: Resources/bin; Windows: <app>/bin
        if (d / "ffmpeg").exists() or (d / "ffmpeg.exe").exists():
            return d
    return None


def live_status():
    from hypnomix import install as I
    dest = I.remote_scripts_dir() / "AbletonOSC"
    try:
        ok = dest.exists() and "volume_string" in (dest / "abletonosc/track.py").read_text(errors="ignore", encoding="utf-8")
    except OSError:
        ok = False
    lib = I.remote_scripts_dir().parent.parent           # .../Ableton
    try:
        teach = ok and "load_browser_item" in (dest / "abletonosc/track.py").read_text(errors="ignore", encoding="utf-8")
    except OSError:
        teach = False
    return dict(installed=ok, where=str(dest), ableton=lib.exists(), teach_ready=teach)


DAWS = [
    dict(id="hypnomix", title="HypnoDAW", note="our own free studio: record, write, remix, mix and master in one place (the next step says whether it runs on this computer)"),
    dict(id="live", title="Ableton Live", note="HypnoMix reads your sets and works in the open Live 11 or 12 after your OK: the most it can do beside another DAW"),
    dict(id="reaper", title="REAPER", note="HypnoMix reads and writes your projects, and works in the open REAPER after your OK"),
    dict(id="other", title="Something else", note="any other DAW: export your tracks, and HypnoMix listens, fixes, mixes and masters them as new files"),
]


DAW_IDS = {d["id"] for d in DAWS} | {"ardour"}       # "ardour" is no longer asked, but a choice saved earlier keeps working


def _daw_id(v):
    """The DAW id a request names, "" when it is not one of the ids. A list or a number is a plain 400 (the wrong kind of
    field), as it was before DAW_IDS became a set: testing it with `in` raised TypeError out of this file, which is a bug."""
    if v is None:
        return ""
    if not isinstance(v, str):
        from hypnomix.app.server import WRONG_KIND
        raise ValueError(WRONG_KIND)
    return v if v in DAW_IDS else ""


def reaper_status():
    from hypnomix.reaper.client import Reaper, reaper_executable
    try:
        alive = Reaper().alive()
    except Exception:
        alive = False
    return dict(found=bool(reaper_executable()), running=alive)


OLLAMA_URL = "http://127.0.0.1:11434/api/tags"
FOUND_SECONDS = 0.8                                  # the guided setup waits for this answer: a slow Ollama is "not running"


def ollama_status(timeout=None):
    """Is Ollama on this computer, does it answer, and which chat models does it hold? Asks only this computer."""
    import http.client
    from hypnomix.core import loopback
    found = bool(shutil.which("ollama")) or (sys.platform == "darwin" and Path("/Applications/Ollama.app").exists())
    try:
        with loopback.urlopen(OLLAMA_URL, timeout=FOUND_SECONDS if timeout is None else timeout) as r:
            got = json.loads(r.read(2_000_000).decode("utf-8", "replace"))
        rows = got.get("models") if isinstance(got, dict) else None
        names = [str(m.get("name")) for m in rows or [] if isinstance(m, dict) and m.get("name")]
    except (OSError, ValueError, http.client.HTTPException):
        return dict(found=found, running=False, models=[])
    return dict(found=True, running=True, models=[n for n in names if "embed" not in n.lower()][:50])


def found_view():
    """What the guided setup in the chat says it found on this computer. Names and yes/no only: no key and no path."""
    from hypnomix.app import chat as CH
    sv = CH.settings_view()
    mac = sys.platform == "darwin"
    app = lambda name: mac and any(next(d.glob(name), None) for d in (Path("/Applications"), Path.home() / "Applications"))
    live, reaper = live_status(), reaper_status()
    return dict(
        clis=[dict(id=c["id"], name=c.get("name", c["id"]), available=bool(c.get("available")),
                   login=str(c.get("login_cmd") or "")) for c in sv["clis"]],
        ollama=ollama_status(),
        keys=[dict(id=p["id"], label=p["label"]) for p in sv["providers"] if p.get("key_hint") and not p.get("no_key")],
        daws=dict(live=bool(live["ableton"]), live_ready=bool(live["installed"]), reaper=bool(reaper["found"]),
                  reaper_running=bool(reaper["running"]), logic=app("Logic P*.app")))


def setup_reaper():
    from hypnomix.reaper.client import Reaper
    Reaper().start()
    return dict(reaper=reaper_status())


def shim_path():
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Microsoft" / "WindowsApps" / "hypnomix.cmd"
    return Path.home() / ".local" / "bin" / "hypnomix"


def agent_dir():
    from hypnomix.app.server import work
    return Path(work()) / "AI agent"


def shim_is_ours(shim):
    """True for a command this setup made earlier: a plain file (never a link to someone else's) that carries setup's marker line.
    Only that kind is ever made again; anything else at that path is the person's own and is left as it is."""
    try:
        # the marker line setup writes, not just "hypnomix.cli": a pip console script or a hand-written wrapper holds that text too
        return not shim.is_symlink() and shim.is_file() and "made by the hypnomix app's setup" in shim.read_text(errors="ignore", encoding="utf-8")[:2000]
    except OSError:
        return False


def cli_status():
    found = shutil.which("hypnomix")
    shim = shim_path()
    on_path = str(shim.parent) in os.environ.get("PATH", "").split(os.pathsep)
    sk = agent_dir() / ".claude" / "skills"
    return dict(command=str(shim) if shim_is_ours(shim) else found or (str(shim) if shim.exists() else ""), shim=str(shim), shim_exists=shim.exists(),
                on_path=bool(found) or on_path, agent_dir=str(agent_dir()), agent_ready=(agent_dir() / "AGENTS.md").exists(),
                skills=sorted(p.name for p in sk.iterdir() if (p / "SKILL.md").exists()) if sk.is_dir() else [])


def _sh_quoted(s):
    """A path as it is written between double quotes in the sh command: the four characters sh still reads there
    (a backslash, a double quote, a dollar sign, a backquote) are escaped, so a folder named `Mixes $2026` or `a"b` runs
    this app's Python instead of an empty variable's path. A path without them (nearly every one) is unchanged."""
    return re.sub(r'([\\"$`])', r'\\\1', str(s))


def windows_shim_text(py, bin_dir):
    """The text of the Windows command: lines end in CR LF. A command prompt reads a batch file in its own code page, so a
    folder name with letters outside ASCII (an accent, a Cyrillic or CJK name) is run under UTF-8 (code page 65001) and
    the prompt's code page is put back afterwards, exit code kept. An all-ASCII command (the usual case) changes nothing."""
    py, bin_dir = str(py).replace("%", "%%"), str(bin_dir).replace("%", "%%") if bin_dir else bin_dir   # a % in a folder's name, not a variable
    body = [f'set "PATH={bin_dir};%PATH%"'] if bin_dir else []
    body.append(f'"{py}" -m hypnomix.cli %*')
    head = ["@echo off", "REM made by the hypnomix app's setup"]
    if all(ord(c) < 128 for c in "".join(body)):
        lines = head + body
    else:
        lines = (head + ["for /f \"tokens=2 delims=:\" %%a in ('chcp') do set \"HYPNOMIX_CP=%%a\"", "chcp 65001 >nul"] + body +
                 ["set \"HYPNOMIX_RC=%errorlevel%\"", "chcp %HYPNOMIX_CP% >nul", "exit /b %HYPNOMIX_RC%"])
    return "\r\n".join(lines) + "\r\n"


def make_cli():
    """A `hypnomix` command that runs this app's own Python, and a folder an AI agent can be opened in."""
    from hypnomix.app import agent_files as AF
    py = AF.python()
    shim = shim_path()
    note = ""
    if (shim.exists() or shim.is_symlink()) and not shim_is_ours(shim):
        # a command that is not ours (pipx and pip --user leave a link here): never written through, never moved
        note = (f"A command already exists at {shim} and this setup did not make it, so it was left exactly as it is. "
                "The AI agent folder is ready; the agent will use that command.")
    else:
        shim.parent.mkdir(parents=True, exist_ok=True)
        b = _bin_dir()
        if sys.platform == "win32":
            shim.write_bytes(windows_shim_text(py, b).encode("utf-8"))      # bytes: a text-mode write would turn each CR LF into CR CR LF
        else:
            text = "#!/bin/sh\n# made by the hypnomix app's setup: runs the installed app's own hypnomix\n" + \
                   (f'PATH="{_sh_quoted(b)}:$PATH"; export PATH\n' if b else "") + f'exec "{_sh_quoted(py)}" -m hypnomix.cli "$@"\n'
            shim.write_text(text, encoding="utf-8")
            shim.chmod(0o755)
    AF.refresh(agent_dir(), str(shim))
    remember_agent_dir(agent_dir())
    return dict(cli_status(), note=note)


def remember_agent_dir(d):
    """Where the folder was made: one the person deletes later is not made again by itself (agent_files.at_start)."""
    with STATE_LOCK:
        s = load()
        if s.get("agent_dir") != str(d):
            s["agent_dir"] = str(d)
            save(s)


LEVELS = ("tour", "101", "az")                 # the teacher-mode courses (hypnomix/app/teacher.py LEVELS)


def _level(s):
    lv = s.get("teach_level") or ("101" if s.get("teach") else "")
    return lv if lv in LEVELS else "101" if lv else ""          # a level this version doesn't know falls back to 101


def _set_level(s, lv):
    s["teach_level"] = lv if lv in LEVELS else ""
    s["teach"] = bool(s["teach_level"])


def _version(s):
    """The setup version the file says it finished, 0 when that is not a number (an edited file)."""
    v = s.get("version", 0)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def is_done():
    """True once the guided setup was finished or skipped (the same test as state_view's "done"). An app opened in DAW mode
    shows the DAW view only after that, so a first launch shows the setup instead of skipping past it."""
    s = load()
    return bool(s.get("done")) and _version(s) >= VERSION


def state_view():
    from hypnomix.app import chat as CH
    from hypnomix import extras as X
    from hypnomix.app import engine_addon as EA
    s = load()
    sv = CH.settings_view()
    return dict(done=bool(s.get("done")) and _version(s) >= VERSION, mode=s.get("mode", ""),
                daw=s.get("daw", ""), teach_level=_level(s), daws=DAWS, engine=EA.state(),
                reaper=reaper_status(),
                platform="windows" if sys.platform == "win32" else "mac" if sys.platform == "darwin" else "linux",
                bundled=bundled(), modes=modes(), providers=PROVIDER_GUIDES, local=LOCAL_GUIDES,
                typical=TYPICAL, prices_checked=PRICES_CHECKED,
                settings=sv, clis=sv["clis"], live=live_status(), cli=cli_status(), extras=X.status())


def connect(body):
    """Save the chosen provider (and key) through the Assistant's settings, then try it: list its models."""
    from hypnomix.app import chat as CH
    p = body.get("provider")
    upd = dict(provider=p)
    if body.get("key"):
        upd["key"] = body["key"]
    if body.get("model") is not None:
        upd["model"] = body["model"]
    if body.get("base_url"):
        upd["base_url"] = body["base_url"]
    if "listen_provider" in body:
        upd["listen_provider"] = body["listen_provider"]
    # a test that fails puts back the AI the Assistant was using (the typed key and model stay saved for a retry)
    first = not CH.CONF.exists()
    was = CH.load_conf().get("provider")

    def failed(error, input=False):
        # on a first try a key that was typed keeps its AI chosen (the key may be right and the internet off); an AI that
        # needs no key would look connected without being there, and hide the "Turn on Free AI" card
        if first and not CH.PROVIDERS.get(p, {}).get("no_key") and p != "custom":
            return 400, dict(ok=False, error=error, input=input, settings=CH.settings_view())
        if was and was != p and was in CH.PROVIDERS:
            c = CH.load_conf()
            c["provider"] = was
            CH.save_conf(c)
        return 400, dict(ok=False, error=error, input=input, settings=CH.settings_view())
    try:
        CH.update_settings(upd)
    except ValueError as e:                          # a setting the person typed is refused (a name too long): nothing to report
        return 400, dict(ok=False, error=str(e), input=True, settings=CH.settings_view())
    if p == "cli":
        from hypnomix.app import cli_provider as CP
        chosen_cli = CH.active("cli")[2]
        if chosen_cli not in CP.CLIS:
            return failed("Choose claude, codex, gemini, or agy first.", input=True)
        resolved = CP.resolve_cli(chosen_cli)
        if not resolved:
            spec = CP.CLIS[chosen_cli]
            return failed(f"{spec['name']} ({spec['executable']}) was not found on this computer.")
        found = [c["id"] for c in CP.detect_clis() if c["available"]]
        return 200, dict(ok=True, models=found, count=len(found), model=chosen_cli, settings=CH.settings_view())
    label = dict(ollama="Ollama", custom="LM Studio").get(p) or CH.PROVIDERS.get(p, {}).get("label", p)
    if not CH.active()[4]:
        return failed(f"Paste your {label} key above first.", input=True)
    try:
        models = CH.list_models()
    except Exception as e:
        msg = str(e) if isinstance(e, ValueError) else CH._friendly(e, label)
        # the same scrubbing the Assistant uses, plus the key that was just typed: a provider that answers "Incorrect API
        # key provided: <the key>" must not have its words (or the key) come back to the page unmasked
        keys = set(CH.saved_keys())
        typed = str(body.get("key") or "").strip()
        if len(typed) >= 6:
            keys.add(typed)
        msg = CH.scrub(msg, sorted(keys, key=len, reverse=True))
        return failed(msg)
    chosen = ""
    if models and not CH.active()[2] and (p == "ollama" or CH.local_address(CH.active()[3])):
        # a model on this computer with no name typed: the first one it lists is used (Send needs a name), and said
        chosen = models[0]
        CH.update_settings(dict(provider=p, model=chosen))
    return 200, dict(ok=True, models=models[:200], count=len(models), model=chosen, settings=CH.settings_view())


def setup_live():
    from hypnomix import install as I
    out = io.StringIO()
    with redirect_stdout(out):
        I.install([])
    log = out.getvalue().split("\n2. ")[0].strip() + "\n"       # step 1 only (the script): the CLI's other steps are not for this page
    return dict(log=log, live=live_status())


def engine_post(what, body):
    """Add, cancel or remove HypnoDAW, on the page's click. The request carries nothing: the address and the SHA-256 are the
    manifest's (shipped inside the app), and the folder is the HypnoMix home's, so a request that names any is refused."""
    from hypnomix.app import engine_addon as EA
    if body:
        return 400, dict(error="this request takes nothing: the address and fingerprint come from the app itself, never from a request",
                         engine=EA.state())
    try:
        if what == "install":
            return 200, EA.start_install()
        if what == "cancel":
            return 200, EA.cancel_install()
        return 200, EA.remove()
    except EA.AddonError as e:
        return 400, dict(error=str(e), engine=EA.state())


def handle_get(path, q):
    if path == "/api/setup/state":
        return 200, state_view()
    if path == "/api/setup/found":                    # the guided setup in the chat: AI programs, Ollama, keys, DAWs on this computer
        return 200, found_view()
    if path == "/api/setup/extras":
        from hypnomix import extras as X
        return 200, X.status()
    if path == "/api/setup/engine":                   # HypnoDAW: what is added, what could be, the job's progress
        from hypnomix.app import engine_addon as EA
        return 200, EA.state()
    if path == "/api/setup/agent":                    # "Connect my agent": the text for each AI program
        from hypnomix.app import agent_files as AF
        return 200, AF.connect_view()
    if path == "/setup.js":
        return 200, Path(__file__).with_name("setup.js").read_bytes(), "text/javascript; charset=utf-8"
    return None


def handle_post(path, body):
    if path == "/api/setup/connect":
        return connect(body)
    if path == "/api/setup/live":
        return 200, setup_live()
    if path == "/api/setup/reaper":
        from hypnomix.reaper.client import ReaperError
        try:
            return 200, setup_reaper()
        except ReaperError as e:
            return 400, dict(error=str(e), reaper=reaper_status())
    if path == "/api/setup/daw":                      # saved at once, so the Wiki and the Teacher tab follow it
        with STATE_LOCK:
            s = load()
            if "daw" in body:
                s["daw"] = _daw_id(body["daw"])
            if "teach_level" in body:
                _set_level(s, body["teach_level"])
            save(s)
        return 200, dict(daw=s.get("daw", ""), teach_level=_level(s))
    if path in ("/api/setup/engine/install", "/api/setup/engine/cancel", "/api/setup/engine/remove"):
        return engine_post(path.rsplit("/", 1)[1], body)
    if path == "/api/setup/cli":
        return 200, make_cli()
    if path == "/api/setup/agent/test":
        from hypnomix.app import agent_files as AF
        return 200, AF.test_server()
    if path == "/api/setup/extra":
        from hypnomix import extras as X
        try:
            return 200, X.install(str(body.get("name", "")))
        except ValueError as e:
            return 400, dict(error=str(e), **X.status())
    if path == "/api/setup/finish":
        with STATE_LOCK:
            s = load()
            s.update(done=bool(body.get("done", True)), mode=str(body.get("mode") or s.get("mode") or ""), version=VERSION,
                     at=time.strftime("%Y-%m-%d %H:%M"))
            if _daw_id(body.get("daw")):
                s["daw"] = body["daw"]
            if "teach_level" in body:
                _set_level(s, body["teach_level"])
            save(s)
        return 200, state_view()
    return None
