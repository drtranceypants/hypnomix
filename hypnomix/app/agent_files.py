"""The "AI agent" folder, and what to give another AI program so that it finds HypnoMix.

The folder (<songs folder>/AI agent) holds what Claude Code, Codex, Gemini CLI, Antigravity or Cursor read when they are
opened in it: AGENTS.md (the one text), CLAUDE.md and GEMINI.md (short, they point to it), GUIDE.md, docs/ (the reference
texts those name), the skills, and .mcp.json, which registers `hypnomix mcp`. The app makes it a few seconds after its first start and brings it up to date
after an update. It never makes the `hypnomix` command: that stays behind the button in Setup.

A file the person changed is kept: the hash of everything written here is noted in .hypnomix-files.json, a file that no
longer matches is left alone, and the new text is put next to it as NAME.new. A folder the person deleted stays deleted
until they press the button.

Nothing here writes into another program's settings. connect_view() gives the exact command or text, the person puts it in.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

NOTE = ".hypnomix-files.json"
TEST_SECONDS = 30


# the reference texts that AGENTS.md, GUIDE.md and the skills send the reader to (the wiki shows the same ones)
DOCS = ("ALIGN", "APP", "CREATE", "HUMAN-FIRST", "LESSONS", "LIBRARY", "LIVE", "LOGIC", "MASTERING", "PITCH", "PLUGINS", "REAPER",
        "ROADMAP", "TEMPO", "WORKFLOW")


def python() -> Path:
    """This app's own Python. Not resolved: a venv's python is a link to a Python without HypnoMix."""
    py = Path(sys.executable).absolute()
    if sys.platform == "win32" and py.name.lower() == "pythonw.exe":
        py = py.with_name("python.exe")
    return py


def server_env() -> dict:
    """The folders this app was told to use, when they are not the usual ones: another program would look in the usual ones."""
    return {k: str(Path(os.environ[k]).expanduser().absolute()) for k in ("HYPNOMIX_HOME", "HYPNOMIX_APP_HOME") if os.environ.get(k)}


def server_entry() -> dict:
    out = {"type": "stdio", "command": str(python()), "args": ["-m", "hypnomix.cli", "mcp"]}
    if server_env():
        out["env"] = server_env()
    return out


def _source(name: str) -> Path | None:
    """A file or folder of the repository, from the installed package's wiki or from the source checkout. The wiki first:
    next to an installed package, a folder called "agents" can be somebody else's."""
    here = Path(__file__).resolve()
    for p in (here.with_name("wiki") / "docs" / name, here.with_name("wiki") / name, here.parents[2] / name):
        if p.exists():
            return p
    return None


def _short(command: str, skills: list, agents: list, who: str) -> str:
    return (
        "# HypnoMix (installed app)\n\n"
        "This folder is for an AI agent working with HypnoMix: it makes parts, fixes, mixes and masters songs in Ableton\n"
        "Live, REAPER and HypnoDAW. **Read AGENTS.md first**: the loop every job follows, the safety rules, the command map, and \"Remember and\n"
        "learn\" (what this person likes, and how to add to it). GUIDE.md is the user's guide, docs/ has the reference.\n\n"
        f"Run HypnoMix as {command}. Start with `doctor`, then `memory digest`.\n"
        "Every change that writes a set needs the person's OK first; HypnoMix never overwrites the original.\n"
        "The songs' scans are in the folder above this one.\n"
        + (f"\nSkills (in .claude/skills, one SKILL.md each): {', '.join(skills)}. For a whole new song, use first-pass.\n" if skills else "")
        + (f"Subagents (in .claude/agents): {', '.join(agents)}.\n" if agents and who == "claude" else ""))


def wanted(command: str = "") -> dict[str, bytes]:
    """{path in the folder: contents} as this version of the app writes them. command: the `hypnomix` command, when there is one."""
    out: dict[str, bytes] = {}
    for name in ("AGENTS.md", "GUIDE.md"):
        src = _source(name)
        if src:
            out[name] = src.read_bytes()
    for name in DOCS:
        src = _source(f"docs/{name}.md")
        if src:
            out[f"docs/{name}.md"] = src.read_bytes()
    src = _source("guides") or _source("docs/guides")
    for f in sorted(src.glob("*.md")) if src else []:
        out[f"docs/guides/{f.name}"] = f.read_bytes()
    skills, agents = [], []
    src = _source("skills")
    for s in sorted(p for p in src.iterdir() if (p / "SKILL.md").exists()) if src else []:
        skills.append(s.name)
        for f in sorted(p for p in s.rglob("*") if p.is_file() and not p.name.startswith(".") and "__pycache__" not in p.parts):
            out[f".claude/skills/{s.name}/{f.relative_to(s).as_posix()}"] = f.read_bytes()
    src = _source("agents")
    for a in sorted(src.glob("*.md")) if src else []:
        agents.append(a.stem)
        out[f".claude/agents/{a.name}"] = a.read_bytes()
    how = f"`hypnomix <command>` (or by its full path, `{command}`)" if command else f"`\"{python()}\" -m hypnomix.cli <command>`"
    out["CLAUDE.md"] = out["README.txt"] = _short(how, skills, agents, "claude").encode("utf-8")
    out["GEMINI.md"] = _short(how, skills, agents, "gemini").encode("utf-8")
    out[".mcp.json"] = (json.dumps({"mcpServers": {"hypnomix": server_entry()}}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return out


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _read(p: Path) -> bytes | None:
    try:
        return p.read_bytes()
    except OSError:
        return None


def _write(p: Path, b: bytes) -> None:
    from hypnomix.core import atomic
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(b)
        atomic.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)


def refresh(d: Path, command: str = "") -> dict:
    """Make the folder, or bring it up to date. {"written": n, "kept": [the files the person changed]}."""
    try:
        old = json.loads((d / NOTE).read_text(encoding="utf-8"))["files"]
        old = {str(k): str(v) for k, v in old.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        old = None                                # no folder yet, or one an earlier version made without noting what it wrote
    want, ours, kept, n = wanted(command), {}, [], 0
    for name, body in want.items():
        p, sha = d / name, _sha(body)
        ours[name] = sha
        have = _read(p)
        if have is not None and _sha(have) == sha:
            (d / (name + ".new")).unlink(missing_ok=True)             # the person took the new text over
            continue
        if have is not None and old is None:
            _write(p.with_name(p.name + ".old"), have)                # nobody knows whether it was changed: nothing is lost
        elif have is not None and _sha(have) != old.get(name):
            kept.append(name)
            new = p.with_name(p.name + ".new")
            if _read(new) != body:
                _write(new, body)
                n += 1
            continue
        _write(p, body)
        n += 1
    for name in set(old or {}) - set(want):                           # a file this version no longer has, and nobody changed
        p = d / name
        if ".." not in Path(name).parts and not Path(name).is_absolute() and _sha(_read(p) or b"") == old[name]:
            p.unlink(missing_ok=True)
            try:
                p.parent.rmdir()                                      # only when it is empty
            except OSError:
                pass
    if ours != old:
        _write(d / NOTE, (json.dumps({"about": "What the HypnoMix app wrote here, so that a file you changed is kept.", "files": ours},
                                     indent=1) + "\n").encode("utf-8"))
    return {"written": n, "kept": kept}


def at_start() -> dict | None:
    """After the window is up: make the folder once, then keep it up to date. Never raises."""
    from hypnomix.app import setup as SU
    try:
        d = SU.agent_dir()
        if SU.load().get("agent_dir") == str(d) and not d.exists():
            return None                           # the person deleted it
        shim = SU.shim_path()
        got = refresh(d, str(shim) if SU.shim_is_ours(shim) else "")
        SU.remember_agent_dir(d)
        return got
    except Exception as e:                        # a full disk, a folder that can't be written: the app works without it
        print(f"the AI agent folder was not made: {type(e).__name__}: {e}", file=sys.stderr)
        return None


# ---------------------------------------------------------------- "Connect my agent"
def _quote(s: str) -> str:
    if sys.platform == "win32":
        return f'"{s}"' if not s or any(c in s for c in " &()^%;,=") else s
    return shlex.quote(s)


def _line(*parts: str) -> str:
    return " ".join(_quote(p) for p in parts)


def connect_view() -> dict:
    """The exact text for each program, and where it goes. Every command and file is the one in that program's own
    documentation (checked 2026-12-25)."""
    e = server_entry()
    run, env = [e["command"], *e["args"]], [f"{k}={v}" for k, v in e.get("env", {}).items()]
    flags = lambda f: [x for v in env for x in (f, v)]  # noqa: E731
    js = json.dumps({"mcpServers": {"hypnomix": e}}, indent=2, ensure_ascii=False)
    q = lambda s: json.dumps(s, ensure_ascii=False)  # noqa: E731
    toml = (f"[mcp_servers.hypnomix]\ncommand = {q(e['command'])}\nargs = {q(e['args'])}\n"
            + ("env = { " + ", ".join(f"{k} = {q(v)}" for k, v in e["env"].items()) + " }\n" if env else ""))
    term = "Command Prompt" if sys.platform == "win32" else "Terminal"
    once = f"Run this once in {term}, then start the program again."
    return {
        "programs": [
            {"id": "claude", "name": "Claude Code", "where": once,
             "text": _line("claude", "mcp", "add", "--scope", "user", "hypnomix", *flags("-e"), "--", *run),
             "also": "Opened in the AI agent folder, it finds HypnoMix by itself and asks once if that is fine."},
            {"id": "codex", "name": "Codex", "where": once,
             "text": _line("codex", "mcp", "add", "hypnomix", *flags("--env"), "--", *run),
             "also": "Or put this in the file .codex/config.toml in your home folder:", "more": toml},
            {"id": "gemini", "name": "Gemini CLI", "where": once,
             "text": _line("gemini", "mcp", "add", "--scope", "user", *flags("-e"), "hypnomix", run[0], "--", *run[1:]), "also": ""},
            {"id": "antigravity", "name": "Antigravity", "where": once,
             "text": _line("agy", "mcp", "add", *flags("--env"), "hypnomix", *run),
             "also": "Without its command line: MCP Servers, Copy Config File Path, and add this to that file:", "more": js},
            {"id": "cursor", "name": "Cursor", "where": "Put this in the file .cursor/mcp.json in your home folder. If the file "
             "already lists servers, add only the \"hypnomix\" part.", "text": js, "also": ""},
            {"id": "other", "name": "Other", "where": "Any program that takes MCP servers over stdio: give it this command and "
             "these arguments. Many read it in this form:", "text": js, "also": ""},
        ],
    }


def test_server() -> dict:
    """Start the server exactly as another program would, ask for taste_get, and say how it went. No address or command comes
    from the page."""
    from hypnomix.app import mcp
    from hypnomix.core import tools
    e = server_entry()
    meta = {mcp.META + "protocolVersion": mcp.MODERN, mcp.META + "clientCapabilities": {},
            mcp.META + "clientInfo": {"name": "hypnomix-setup", "version": "1"}}
    asked = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta}},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "taste_get", "arguments": {}, "_meta": meta}}]
    try:
        r = subprocess.run([e["command"], *e["args"]], input="".join(json.dumps(m) + "\n" for m in asked).encode("utf-8"),
                           capture_output=True, timeout=TEST_SECONDS, env=dict(os.environ, **e.get("env", {})), **tools.no_window_kwargs())
        got = {m["id"]: m["result"] for m in map(json.loads, r.stdout.splitlines())}
        if got[2]["isError"]:
            raise ValueError(got[2]["content"][0]["text"])
        return {"ok": True, "tools": len(got[1]["tools"]), "text": got[2]["content"][0]["text"]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"it did not answer within {TEST_SECONDS} seconds"}
    except (OSError, ValueError, KeyError, IndexError, TypeError) as err:
        return {"ok": False, "error": f"it did not answer as it should ({type(err).__name__})"}
