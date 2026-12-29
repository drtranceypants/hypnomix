#!/usr/bin/env python3
"""Private access token and shared-computer protection for the local HypnoMix app server.

Threat model (in plain words)
-----------------------------
The HypnoMix app runs a small HTTP server on 127.0.0.1 (this computer only).
On a single-user computer, any local program is yours. On a shared computer
(multiple OS user accounts logged in at the same time), another OS user can
also open a TCP connection to 127.0.0.1 and reach the app's port.

Where another local user could previously get access:
  1. Reading the page: GET / and GET /daw/ embedded TOKEN directly in the HTML,
     so any local user who fetched http://127.0.0.1:8791/ could read TOKEN.
  2. Reading data routes: GET /api/* routes (songs, reviews, prefs, chat,
     reports, audio clips) checked only 127.0.0.1, not TOKEN.
  3. Token in a URL: GET /api/daw/meters?t=TOKEN put the token in a query
     string, where it can appear in logs or browser history.
  4. Process list / files: passing a token on a command line exposes it to
     `ps` / Task Manager; a world-readable token file exposes it to other users.

How this module closes those gaps:
  - The token is never placed in a URL, query string, or command line.
  - The token file (~/.hypnomix/app-token, or HYPNOMIX_HOME/app-token) is
    written readable by the owner only: mode 0600 inside a 0700 directory on
    macOS/Linux, and owner-only ACLs (via icacls) on Windows.
  - Browser tabs authenticate with an HttpOnly, SameSite=Strict session cookie
    (`hypnomix_session`) rather than putting a token in URLs. Same-origin
    WebSocket upgrades (/api/daw/meters) send this cookie automatically.
  - When the Preferences switch `access.ask_code` ("Ask for a code when
    another person on this computer opens HypnoMix") is on:
      * GET / and GET /daw/ do not embed TOKEN or set a cookie for an
        unauthenticated browser; they show an unlock page asking for a
        one-time code (printed to the owner's terminal) or the owner's token
        from the 0600 token file.
      * POST /api/access/unlock exchanges the one-time code (single-use,
        constant-time check) for an HttpOnly, SameSite=Strict session cookie.
      * Every data route (GET and POST) requires either the X-Hypnomix header
        or a valid session cookie, and refuses everything else with 403.

What stays open:
  - With the switch off (the default), gaps 1 and 2 above stay open: another
    user account can still load GET / (and read TOKEN from it) and read the
    GET data routes. Only gaps 3 and 4 are closed for everyone.
  - Browsers do not keep cookies apart by port: the session cookie for
    127.0.0.1 is also sent to any other server on 127.0.0.1 that your browser
    opens. If another user account runs a server there and you open it, it can
    read your session cookie. Open only your own pages on 127.0.0.1.

Routes that do NOT require the token (and why they are safe):
  - GET /, GET /daw, GET /daw/, GET /studio-link: the app's entry pages (show the unlock screen
    without TOKEN when `access.ask_code` is on; issue the session cookie when
    `access.ask_code` is off).
  - Static scripts and read-only bundled assets: /favicon.ico, /review.js, /chat.js,
    /wiki.js, /store.js, /report.js, /diskcare.js, /update.js, /setup.js, /voice.js,
    /teacher.js, /create.js, /listening.js, /daw/* static files, /wiki/assets/* (contain no user data or
    secrets).
  - POST /api/access/unlock: exchanges a one-time code for a session cookie.
  - Local DAW device / REAPER panel routes: /api/live/poll, /api/live/step,
    /api/live/decide, /api/live/amount, /api/ab/state, /api/ab/blind,
    /api/master/chain*, /api/master/record, /api/align/*, /api/probe/status,
    /api/probe/cmd, /api/probe/card, /api/probe/song. Their callers are
    Max for Live devices and REAPER scripts running inside the DAW that
    cannot hold a browser cookie; they are bounded to 127.0.0.1 with no
    foreign Origin or cross-site fetch, and never overwrite a project file.
    This is a gap that remains on a shared computer: another user account
    can reach 127.0.0.1 too, so it can call these routes (step and record
    decisions, read the align and probe cards) even with the switch on.
"""
import hmac
import html
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

from hypnomix.core import paths

COOKIE_NAME = "hypnomix_session"
TOKEN_FILENAME = "app-token"
CODE_FILENAME = "app-code"
DEFAULT_PORT = 8791

_LOCK = threading.Lock()
_SESSIONS = {}             # active HttpOnly session cookie values for this server run, oldest first
MAX_SESSIONS = 256         # every page load without a cookie makes one: keep only the newest, so a loop of loads cannot grow it
_ONE_TIME_CODES = {}       # single-use unlock codes for this server run, oldest first
MAX_ONE_TIME_CODES = 16
_FAILED_UNLOCKS = []       # monotonic timestamps of failed /api/access/unlock attempts
UNLOCK_MAX_FAILURES = 5
UNLOCK_WINDOW_SECONDS = 60.0
REISSUE_SECONDS = 30.0     # page loads without access this soon after one get the same code back (a loop of loads can not push it out)
_LAST_ISSUED = {"code": "", "at": 0.0}
_ASK_CODE_CACHE = {"path": None, "mtime_ns": None, "size": None, "enabled": False}

# Routes that are intentionally exempt from token/cookie checks (see docstring above).
GET_PUBLIC_ROUTES = frozenset({
    "/", "/daw", "/daw/", "/m4l-chat", "/m4l-chat/", "/m4l-arranger", "/m4l-arranger/", "/m4l-remixer", "/m4l-remixer/", "/favicon.ico",
    "/review.js", "/chat.js", "/wiki.js", "/store.js", "/report.js",
    "/diskcare.js", "/update.js", "/setup.js", "/voice.js", "/teacher.js", "/create.js", "/studio-link",
    "/workspace.js", "/workspace.css", "/workchat.js", "/onboarding.js", "/listening.js",
})
GET_PUBLIC_PREFIXES = ("/daw/", "/wiki/assets/")
GET_DEVICE_ROUTES = frozenset({
    "/api/live/poll",
    "/api/m4l/context", "/api/m4l/poll",
    "/api/probe/status", "/api/probe/cmd", "/api/probe/card", "/api/probe/song",
})
GET_DEVICE_PREFIXES = ("/api/master/chain", "/api/align/")

POST_PUBLIC_ROUTES = frozenset({"/api/access/unlock"})
POST_DEVICE_ROUTES = frozenset({
    "/api/live/step", "/api/live/decide", "/api/live/amount",
    "/api/m4l/context", "/api/m4l/ack",
    "/api/m4l/groove_drummer/analyze_seed", "/api/m4l/groove_drummer/build_kit",
    "/api/ab/state", "/api/ab/blind",
    "/api/probe/card", "/api/master/record",
})
POST_DEVICE_PREFIXES = ("/api/master/chain", "/api/align/")


def _home_dir():
    return Path(os.environ.get("HYPNOMIX_HOME", str(paths.HOME))).expanduser()


def token_path(port=None):
    """Path to the owner-only token file (~/.hypnomix/app-token, or app-token-<port> for non-default ports)."""
    name = TOKEN_FILENAME if port is None or int(port) == DEFAULT_PORT else f"{TOKEN_FILENAME}-{int(port)}"
    return _home_dir() / name


def unlock_code_path(port=None):
    """Path to the owner-only one-time code file (~/.hypnomix/app-code, or app-code-<port> for non-default ports)."""
    name = CODE_FILENAME if port is None or int(port) == DEFAULT_PORT else f"{CODE_FILENAME}-{int(port)}"
    return _home_dir() / name


def _tighten_windows(p):
    """On Windows, restrict the token file ACL to the current user only (equivalent of POSIX 0600)."""
    user = os.environ.get("USERNAME") or os.environ.get("USER")
    if not user:
        return
    from hypnomix.core import tools
    try:
        subprocess.run(
            ["icacls", str(p), "/inheritance:r", "/grant:r", f"{user}:(R,W)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
            **tools.no_window_kwargs(),
        )
    except OSError:
        pass


def _write_owner_only(p, text):
    paths.write_private(p, str(text), mode=0o600, encoding="utf-8")
    if sys.platform == "win32":
        _tighten_windows(p)
    return p


def write_token_file(token, path=None, port=None):
    """Write the running server's token to an owner-only file (0600 on POSIX, owner-only ACL on Windows)."""
    p = Path(path) if path is not None else token_path(port=port)
    return _write_owner_only(p, str(token) + "\n")


def read_token_file(path=None, port=None):
    """Read the running server's token from the owner-only file, or '' if missing/unreadable."""
    p = Path(path) if path is not None else token_path(port=port)
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def remove_token_file(path=None, token=None, port=None):
    """Remove the token file (and any one-time code file) when the server shuts down. Given `token`, only while the
    file still holds it: a second copy of the app on the same port that started later wrote its own."""
    p = Path(path) if path is not None else token_path(port=port)
    if token is not None and read_token_file(p) != str(token):
        return
    try:
        p.unlink()
    except OSError:
        pass
    if path is None:
        try:
            unlock_code_path(port=port).unlink()
        except OSError:
            pass


def ask_code_enabled(prefs_path=None):
    """True when Preferences has `access.ask_code` switched on (shared-computer mode).
    Cached by the prefs file's mtime and size so per-request polls do not re-read it.
    Fails closed (returns True) if an existing prefs file cannot be read or parsed."""
    from hypnomix.workflow import prefs as P
    p = Path(prefs_path) if prefs_path is not None else Path(P.PREFS)
    try:
        st = p.stat()
    except FileNotFoundError:
        with _LOCK:
            _ASK_CODE_CACHE.update({"path": str(p), "mtime_ns": None, "size": None, "enabled": False})
        return False
    except OSError:
        return True
    key = (str(p), st.st_mtime_ns, st.st_size)
    with _LOCK:
        if (_ASK_CODE_CACHE["path"], _ASK_CODE_CACHE["mtime_ns"], _ASK_CODE_CACHE["size"]) == key:
            return _ASK_CODE_CACHE["enabled"]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return True
    except (OSError, ValueError):
        return True
    enabled = str(P.get(data, "access.ask_code") or "off").lower() == "on"
    with _LOCK:
        _ASK_CODE_CACHE.update({"path": str(p), "mtime_ns": st.st_mtime_ns, "size": st.st_size, "enabled": enabled})
    return enabled


def new_session():
    """Create and register a new session cookie value."""
    sid = secrets.token_urlsafe(24)
    with _LOCK:
        _SESSIONS[sid] = True
        while len(_SESSIONS) > MAX_SESSIONS:
            del _SESSIONS[next(iter(_SESSIONS))]
    return sid


def session_cookie_header(sid):
    """Format the Set-Cookie header value with HttpOnly and SameSite=Strict."""
    return f"{COOKIE_NAME}={sid}; Path=/; HttpOnly; SameSite=Strict"


_UNLOCK_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _generate_unlock_code_locked():
    """Generate and register a new one-time unlock code. Caller MUST hold _LOCK."""
    raw = "".join(secrets.choice(_UNLOCK_ALPHABET) for _ in range(8))
    code = f"{raw[:4]}-{raw[4:]}"
    _ONE_TIME_CODES[code] = True
    while len(_ONE_TIME_CODES) > MAX_ONE_TIME_CODES:
        del _ONE_TIME_CODES[next(iter(_ONE_TIME_CODES))]
    return code


def new_unlock_code(port=None, announce=False):
    """Create and register a single-use human-typeable unlock code (e.g. ABCD-EFGH).
    When announce=True, also writes it to the owner-only app-code file and prints it to stdout."""
    with _LOCK:
        code = _generate_unlock_code_locked()
    if announce:
        cp = unlock_code_path(port=port)
        try:
            _write_owner_only(cp, code + "\n")
        except OSError:
            pass
        print(f"HypnoMix one-time access code: {code}   (also saved in {cp})", flush=True)
    return code


def issue_unlock_code(port=None):
    """Generate a fresh one-time unlock code, save it to the owner-only app-code file, and print it.
    Within REISSUE_SECONDS of the last one, while it is still unused, that same code is written again (not printed):
    another program looping page loads can not push the owner's code out of the newest MAX_ONE_TIME_CODES."""
    with _LOCK:
        now = time.monotonic()
        last = _LAST_ISSUED["code"]
        if last and last in _ONE_TIME_CODES and now - _LAST_ISSUED["at"] < REISSUE_SECONDS:
            code = last
            created = False
        else:
            code = _generate_unlock_code_locked()
            _LAST_ISSUED.update(code=code, at=now)
            created = True
    cp = unlock_code_path(port=port)
    try:
        _write_owner_only(cp, code + "\n")      # the current home: it may have changed
    except OSError:
        pass
    if created:
        print(f"HypnoMix one-time access code: {code}   (also saved in {cp})", flush=True)
    return code


def unlock_rate_limited(now=None):
    """True when too many wrong unlock codes were tried in the last UNLOCK_WINDOW_SECONDS."""
    t = time.monotonic() if now is None else now
    cutoff = t - UNLOCK_WINDOW_SECONDS
    with _LOCK:
        _FAILED_UNLOCKS[:] = [ts for ts in _FAILED_UNLOCKS if ts >= cutoff]
        return len(_FAILED_UNLOCKS) >= UNLOCK_MAX_FAILURES


def reset_unlock_rate_limit():
    """Clear failed unlock attempt history (used on success and in tests)."""
    with _LOCK:
        _FAILED_UNLOCKS.clear()


def consume_unlock_code(candidate, token, port=None):
    """Validate and consume a one-time unlock code (or accept the owner's full token from the 0600 file).
    Returns a fresh session id on success, or None on failure (or when rate-limited).

    The full token (18 random bytes, compared in constant time) is checked first and is never rate-limited: wrong
    guesses by another program must not lock the owner out. The limit check and the record of a wrong guess happen
    under one lock, so guesses sent at the same moment can not all slip past it."""
    cand = str(candidate or "").strip()
    if cand and token and hmac.compare_digest(cand.encode("utf-8"), str(token).encode("utf-8")):
        reset_unlock_rate_limit()
        return new_session()
    norm = cand.upper().replace(" ", "")
    if len(norm) == 8 and "-" not in norm:
        norm = f"{norm[:4]}-{norm[4:]}"
    with _LOCK:
        t = time.monotonic()
        _FAILED_UNLOCKS[:] = [ts for ts in _FAILED_UNLOCKS if ts >= t - UNLOCK_WINDOW_SECONDS]
        if len(_FAILED_UNLOCKS) >= UNLOCK_MAX_FAILURES:
            return None
        matched = None
        for code in (_ONE_TIME_CODES if norm else ()):
            if hmac.compare_digest(norm.encode("utf-8"), code.encode("utf-8")):
                matched = code
                break
        if matched is not None:
            _ONE_TIME_CODES.pop(matched, None)
            _FAILED_UNLOCKS.clear()
        else:
            _FAILED_UNLOCKS.append(t)
    if matched is not None:
        try:
            unlock_code_path(port=port).unlink()
        except OSError:
            pass
        return new_session()
    return None


def _cookie_session(headers):
    """Extract the hypnomix_session cookie value from request headers, or ''."""
    raw = headers.get("Cookie") if headers else None
    if not raw:
        return ""
    # split by hand: SimpleCookie drops the rest of the header at one odd cookie, and cookies on 127.0.0.1 are shared
    # with every other program serving on it (any port), so one of theirs must not lock this app out
    for part in str(raw).split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name.strip() == COOKIE_NAME:
            return value.strip().strip('"')
    return ""


def has_valid_cookie(headers):
    """True if the request carries a valid HttpOnly session cookie."""
    if not headers:
        return False
    sid = _cookie_session(headers)
    if not sid:
        return False
    with _LOCK:
        for active in _SESSIONS:
            if hmac.compare_digest(sid.encode("utf-8"), active.encode("utf-8")):
                return True
    return False


def is_authorized(headers, token):
    """True if the request carries the X-Hypnomix header matching token, or a valid HttpOnly session cookie."""
    if not headers:
        return False
    hdr = headers.get("X-Hypnomix")
    if hdr and token and hmac.compare_digest(str(hdr).encode("utf-8"), str(token).encode("utf-8")):
        return True
    return has_valid_cookie(headers)


def route_requires_token(method, path):
    """True if this HTTP method + path is a data route that requires authorization."""
    m = str(method).upper()
    if m == "GET":
        if path in GET_PUBLIC_ROUTES or path in GET_DEVICE_ROUTES:
            return False
        if path.startswith(GET_PUBLIC_PREFIXES) or path.startswith(GET_DEVICE_PREFIXES):
            return False
        return True
    if m == "POST":
        if path in POST_PUBLIC_ROUTES or path in POST_DEVICE_ROUTES:
            return False
        if path.startswith(POST_DEVICE_PREFIXES):
            return False
        return True
    return True


def unlock_page(next_path="/", nonce="", port=None):
    """Minimal HTML page asking for the one-time access code. Never embeds TOKEN."""
    target = (
        next_path
        if next_path in (
            "/",
            "/daw",
            "/daw/",
            "/m4l-chat",
            "/m4l-chat/",
            "/m4l-arranger",
            "/m4l-arranger/",
            "/m4l-remixer",
            "/m4l-remixer/",
            "/studio-link",
        )
        else "/"
    )
    safe_target = html.escape(target, quote=True)
    nonce_attr = f' nonce="{html.escape(nonce, quote=True)}"' if nonce else ""
    code_name = CODE_FILENAME if port is None or int(port) == DEFAULT_PORT else f"{CODE_FILENAME}-{int(port)}"
    tok_name = TOKEN_FILENAME if port is None or int(port) == DEFAULT_PORT else f"{TOKEN_FILENAME}-{int(port)}"
    if sys.platform == "win32":
        where_html = (
            f"<p>Enter the one-time code in <code>%USERPROFILE%\\.hypnomix\\{code_name}</code>, "
            "or the token in "
            f"<code>%USERPROFILE%\\.hypnomix\\{tok_name}</code>.</p>"
        )
    else:
        where_html = (
            f"<p>Enter the one-time code shown in your HypnoMix terminal, in <code>~/.hypnomix/{code_name}</code>, "
            "or the token in "
            f"<code>~/.hypnomix/{tok_name}</code>.</p>"
        )
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<title>HypnoMix — Access code</title>"
        "<style>:root{color-scheme:dark;}"
        "body{font:15px/1.5 \"Inter\",\"SF Pro Text\",-apple-system,BlinkMacSystemFont,\"Segoe UI\",system-ui,sans-serif;"
        "-webkit-font-smoothing:antialiased;max-width:440px;margin:12vh auto;padding:0 20px;color:#f2f5fa;background:#0f1217}"
        ".card{position:relative;overflow:hidden;background:#161a22;border:1px solid #283140;border-radius:10px;padding:24px;"
        "box-shadow:inset 0 1px 0 rgba(255,255,255,.045),0 1px 2px rgba(0,0,0,.35),0 10px 30px rgba(0,0,0,.38)}"
        ".card::before{content:\"\";position:absolute;left:0;right:0;top:0;height:2px;"
        "background:linear-gradient(90deg,#3b82f6,#f5a623,#60a5fa)}"
        "h1{font-size:1.25rem;margin:0 0 8px;color:#f2f5fa;letter-spacing:-.01em}p{margin:0 0 14px;color:#9ca7b8}"
        "code{font:500 .88em \"JetBrains Mono\",\"SF Mono\",ui-monospace,Menlo,Consolas,monospace;"
        "background:#0f1217;color:#d2dae6;border:1px solid #283140;border-radius:4px;padding:1px 5px}"
        "input{width:100%;box-sizing:border-box;font:600 1.1rem/1.4 \"JetBrains Mono\",\"SF Mono\",ui-monospace,Menlo,Consolas,monospace;"
        "padding:10px 12px;border:1px solid #374357;border-radius:7px;background:#0f1217;color:#f2f5fa;letter-spacing:.08em}"
        "input:focus{outline:2px solid #fbbf24;outline-offset:1px;border-color:#f5a623}"
        "button{margin-top:12px;padding:10px 18px;border:1px solid #f5a623;border-radius:7px;background:#f5a623;"
        "color:#140d02;font:650 .95rem/1 inherit;cursor:pointer}button:hover{background:#fbbf24;border-color:#fbbf24}"
        "#err{color:#e2705f;min-height:1.2em;margin-top:10px;font-size:.92rem}"
        "@media (prefers-color-scheme:light){:root{color-scheme:light}body{color:#1a1816;background:#f7f4ee}"
        ".card{background:#fff;border-color:#dad2c5;box-shadow:0 1px 2px rgba(60,45,30,.06),0 8px 24px rgba(60,45,30,.10)}"
        "h1{color:#1a1816}p{color:#4a433c}code{background:#eee9e0;color:#2f2a25;border-color:#dad2c5}"
        "input{background:#f7f4ee;color:#1a1816;border-color:#c6bcad}input:focus{outline-color:#2563eb;border-color:#2563eb}"
        "button{background:#3b82f6;border-color:#3b82f6;color:#fff}button:hover{background:#2563eb;border-color:#2563eb}"
        "#err{color:#b53524}}"
        "</style></head><body><div class=\"card\"><h1>HypnoMix</h1>"
        + where_html
        + "<form id=\"f\"><input id=\"code\" name=\"code\" autocomplete=\"off\" autofocus "
        "placeholder=\"XXXX-XXXX\" aria-label=\"Access code\">"
        "<button type=\"submit\">Unlock</button><div id=\"err\" role=\"alert\"></div></form></div>"
        f"<script{nonce_attr}>"
        f"const NEXT={safe_target!r};"
        "document.getElementById('f').addEventListener('submit',async e=>{"
        "e.preventDefault();const err=document.getElementById('err');err.textContent='';"
        "const r=await fetch('/api/access/unlock',{method:'POST',headers:{'Content-Type':'application/json'},"
        "body:JSON.stringify({code:document.getElementById('code').value})});"
        "if(r.ok){location.replace(NEXT);return;}"
        "const j=await r.json().catch(()=>({}));err.textContent=j.error||'That code did not work.';"
        "});</script></body></html>"
    )
