"""HypnoDAW 1-Click Desktop Share Bridge & Mobile Companion Server.

Bridges HypnoDAW desktop (macOS, Windows, Linux) with iOS & Android bandmates via:
  1. Remote Bandmates (HTTPS, a collab site that somebody runs): practice, comments, playback and recording, because
     phone browsers only allow the microphone on HTTPS or localhost. It needs that site's address and host key.
  2. Studio Wi-Fi (LAN, plain HTTP): practice, comments and playback, from this computer itself. Needs nothing, so
     the panel starts with it unless a collab site has been set up on this computer.
     The app's own web server never leaves 127.0.0.1. Making a Studio Wi-Fi link opens a second, small
     server for guests (`LanGuestServer`) that knows the phone page and that session's own routes only,
     and listens only on the network address in the link.
  3. Live collaborator presence, timestamped timeline comments, arrangement markers,
     and feel feedback ("Keep My Feel" / "Too Robotic" / "Love It").
  4. The song's own sound: its audible parts, prepared by `daw_collab_audio`, are served to phones on the Wi-Fi from a
     private folder, or uploaded to the collab site.
  5. An incoming-take watcher that saves WAV overdubs append-only into
     `~/Desktop/HypnoMix/<song>/overdubs/` and places each one on a new track.

Who may call what (see `handle_get` / `handle_post`):
  * Host only (`host_context=True`, or a matching `X-Host-Token`): share, poll, watch. Host only: preparing the parts (`/audio`).
    The web server must pass `host_context=True` only for requests from this computer that carry the
    page's token. The default is False, so a route that forgets to pass it refuses instead of opening up.
  * Bandmates: one session's details, presence, comments, takes and stems, with that session's
    passcode in the `X-Session-Passcode` header (JSON bodies may carry `passcode` instead).
    Passcodes in the address (query string) are not read: addresses end up in histories and logs.
  * On the Studio Wi-Fi server nobody is the host: a host token sent there is thrown away.

Zero third-party dependencies. All text file I/O uses explicit `encoding="utf-8"`.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import math
import os
import re
import secrets
import socket
import socketserver
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from hypnomix.app import daw_collab_audio

log = logging.getLogger(__name__)

COLLAB_SITE_URL = "https://hypnomix-collab.pages.dev"


def _default_remote_url() -> str:
    """Where Remote Bandmates links go: HYPNODAW_COLLAB_URL, else HYPNOMIX_COLLAB_SITE when it is a web address
    (a folder there names a checkout of the site instead, see daw._mobile_root), else the public site."""
    url = os.environ.get("HYPNODAW_COLLAB_URL", "").strip()
    site = os.environ.get("HYPNOMIX_COLLAB_SITE", "").strip()
    if not url and site.lower().startswith(("https://", "http://")):
        url = site
    return (url or COLLAB_SITE_URL).rstrip("/")


DEFAULT_REMOTE_URL = _default_remote_url()
PRESENCE_TTL_SEC = 45.0

MAX_TAKE_BYTES = 20 * 1024 * 1024          # one take sent straight to this computer
MAX_REMOTE_BYTES = 50 * 1024 * 1024        # one take pulled from the collab site (its own upload limit is 50 MB)
MAX_REMOTE_JSON_BYTES = 4 * 1024 * 1024
MAX_TAKES_PER_SESSION = 100
MAX_SESSIONS = 50
MAX_COMMENTS = 500
MAX_MARKERS = 128
MAX_TEMPO_POINTS = 2000
MAX_PEERS = 64
MAX_STEMS = 64
MAX_SESSIONS_WITH_SOUND = 4                # older Studio Wi-Fi links lose their sound: each song can be 100s of MB
MAX_SITE_PART_BYTES = 50 * 1024 * 1024     # the most a collab site takes for one part, whatever its settings
UPLOAD_TIMEOUT_SEC = 180.0                 # no answer from the collab site for this long, for one part

MIN_PASSCODE_LEN = 6
MAX_PASSCODE_LEN = 64
PBKDF2_ROUNDS = 200_000
FREE_FAILS = 5                             # wrong tries one device gets before it has to wait
SESSION_FREE_FAILS = 40                    # ... and all devices together, so switching address does not help
MAX_BACKOFF_SEC = 300.0
FAIL_TTL_SEC = 15 * 60.0                   # a wrong try is forgotten after this long

LAN_GUEST_BIND = ""                        # empty: only the address in the link (_lan_bind_addresses). Tests set one
LAN_GUEST_MAX_CONNECTIONS = 48
LAN_GUEST_MAX_PER_ADDRESS = 12             # a phone browser opens about 6
LAN_GUEST_IDLE_SEC = 20.0                  # silence, or a request that has not fully arrived, for this long: hang up
LAN_GUEST_TRANSFER_SEC = 600.0             # the longest one stem or take may take, however slowly it drips
LAN_GUEST_TAKES_AT_ONCE = 4                # each one may hold MAX_TAKE_BYTES in memory
MAX_GUEST_JSON_BYTES = 64 * 1024

ALLOWED_AI_RATINGS = frozenset({"keep-my-feel", "too-robotic", "love-it"})
ALLOWED_COMMENT_KINDS = frozenset({"comment", "voice-note", "marker", "ai-feedback"})
ALLOWED_PRESENCE_STATES = frozenset({"listening", "recording", "mixing", "idle"})
ALLOWED_DEVICES = frozenset({"desktop", "ios", "android", "mobile", "tablet"})
PEER_COLORS = ("#f5a623", "#5ef2d6", "#7b8cff", "#ff6b9d", "#7bf1a8", "#4dd2ff")
AUDIO_TYPES = {
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".flac": "audio/flac", ".ogg": "audio/ogg",
    ".m4a": "audio/mp4", ".aif": "audio/aiff", ".aiff": "audio/aiff",
}

# What each kind of link can really do on a phone. The panel shows these words as they are.
CONNECTION_MODES: dict[str, dict[str, Any]] = {
    "lan": {
        "id": "lan",
        "label": "Studio Wi-Fi",
        "transport": "http",
        "canRecord": False,
        "note": "For phones on the same Wi-Fi, while HypnoDAW is open: listen, mute parts to practise, leave notes. "
                "Phones only allow the microphone on secure (https) links, so recording needs Remote Bandmates.",
    },
    "remote": {
        "id": "remote",
        "label": "Remote Bandmates",
        "transport": "https",
        "canRecord": True,
        "note": "For bandmates anywhere, with recording on the phone. It needs a collab site that somebody runs: "
                "its address and its host key.",
    },
}

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                          r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_WINDOWS_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                               *(f"LPT{i}" for i in range(1, 10))})


NEEDS_SITE = ("Remote Bandmates needs a collab site that somebody runs. Type its address and its host key: you get both from "
              "the person who runs it. For phones on the same Wi-Fi, choose Studio Wi-Fi. It needs neither.")
SITE_NEEDS_KEY = "This collab site needs its host key. Ask the person who runs the site for it."
EMPTY_LINK = ("There is nothing to hear in this song yet, so bandmates can only leave notes. "
              "Make a new link when the song has sound.")
SILENT_LINK = "This link has no sound: bandmates can see the song and leave notes, but not hear it."
SITE_KEEPS_ONE_TEMPO = ("The collab site is older than this app. Its bar numbers and its click will not fit this song; "
                        "recording works as usual.")


class BadInput(ValueError):
    """A request value that can't be used. Its message is plain words, safe to show."""


class RemoteError(RuntimeError):
    """The collab site could not be used. Its message is plain words, safe to show. `code` is the site's answer, 0 for none."""

    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


class LanError(RuntimeError):
    """Studio Wi-Fi sharing could not start. Its message is plain words, safe to show."""


def clean_text(value: Any, max_len: int = 240) -> str:
    return _CTRL_RE.sub(" ", str(value or "")).strip()[:max_len]


MAX_KEY_LEN = 24
_KEY_TAG_RE = re.compile(r"<[^<>]*>")
_KEY_UNSAFE_RE = re.compile(r"[^A-Za-z0-9 #/()'+.-]")


def normalize_key(value: Any) -> str:
    """A song key as the host wrote it ("C minor", "F# Dorian"), made safe to show on a bandmate's phone: plain
    characters only, at most 24. Empty when there is none; a key is never guessed. The collab site has the same rule
    (normalizeKey in functions/api/_lib.js)."""
    if not isinstance(value, str):
        return ""
    s = _KEY_TAG_RE.sub("", value[:200].replace("\u266f", "#").replace("\u266d", "b"))
    s = _KEY_UNSAFE_RE.sub("", re.sub(r"[\x00-\x20\x7f\xa0]+", " ", s))
    return re.sub(r" +", " ", s).strip()[:MAX_KEY_LEN].strip()


def finite_number(value: Any, name: str, default: float, lo: float, hi: float) -> float:
    """A finite number clamped to lo..hi. Missing means the default; anything unreadable is refused, never guessed."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise BadInput(f"{name} must be a number.")
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        raise BadInput(f"{name} must be a number.") from None
    if not math.isfinite(num):
        raise BadInput(f"{name} must be a normal number.")
    return max(lo, min(hi, num))


def normalize_tempo_map(raw: Any) -> list[list[float]]:
    """The beats of a song that does not keep one tempo: [second, beat, BPM, beats in a bar, note value of a beat] and so on.
    The first point is [0, 0, ...]; seconds and beats only go up; a time signature changes on a bar line. The phone page
    reads it (readTempoMap in daw/mobile/js/audio-engine.js) and the collab site checks it the same way.
    [] for anything else: the song is then shared with its one tempo, as before."""
    if not isinstance(raw, list) or not 0 < len(raw) <= MAX_TEMPO_POINTS:
        return []
    out: list[list[float]] = []
    bar_beat = 0.0                                           # where the time signature of the last point starts
    for p in raw:
        if not isinstance(p, list) or len(p) != 5 or any(type(v) not in (int, float) or not abs(v) < 1e9 for v in p):
            return []
        sec, beat, bpm, per_bar, unit = p
        if not 1 <= bpm <= 2000 or per_bar not in range(1, 65) or unit not in (1, 2, 4, 8, 16, 32, 64):
            return []
        if not out:
            if sec != 0 or beat != 0:
                return []
        else:
            last = out[-1]
            if not last[0] < sec <= 86400 or not last[1] < beat or not 0.01 < (beat - last[1]) / (sec - last[0]) < 600:
                return []
            if (per_bar, unit) != (last[3], last[4]):
                if (beat - bar_beat) % last[3]:
                    return []
                bar_beat = beat
        out.append([sec, beat, bpm, int(per_bar), int(unit)])
    return out


def normalize_passcode(value: Any) -> str:
    """The one place a passcode is tidied: used when it is set and every time it is checked.
    It travels in an HTTP header, which only carries plain (printable ASCII) characters."""
    code = str(value or "").strip()
    if any(not 0x20 <= ord(ch) <= 0x7E for ch in code):
        raise BadInput("Use only English letters, numbers and common symbols in the passcode.")
    if len(code) > MAX_PASSCODE_LEN:
        raise BadInput(f"The passcode can be at most {MAX_PASSCODE_LEN} characters.")
    return code


def _is_this_computer(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.lower() == "localhost"


def _default_state_dir() -> Path:
    """HYPNOMIX_HOME, else ~/.hypnomix. Read each time, so a test or a second copy of the app keeps to its own."""
    return Path(os.path.expanduser(os.environ.get("HYPNOMIX_HOME", "").strip() or "~/.hypnomix"))


def validate_remote_url(value: Any) -> str:
    """An https:// address with a real host, without login, query or fragment. Plain http:// is only for a site on
    this very computer (testing): anywhere else it would send host keys and passcodes in the clear."""
    raw = str(value or "").strip()
    bad = BadInput("The collab site address must start with https://.")
    if not raw or re.search(r"[\s\x00-\x1f\x7f\\]", raw):
        raise bad
    try:
        parts = urllib.parse.urlsplit(raw)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        raise bad from None
    if parts.scheme.lower() not in ("http", "https") or parts.username is not None or parts.password is not None:
        raise bad
    if parts.query or parts.fragment or (parts.scheme.lower() == "http" and not _is_this_computer(host)):
        raise bad
    netloc = validate_host(host) + (f":{port}" if port is not None else "")
    return f"{parts.scheme.lower()}://{netloc}{parts.path}".rstrip("/")


def validate_host(value: Any) -> str:
    """An IP address or host name only (no scheme, port, path or spaces). IPv6 comes back in brackets."""
    raw = str(value or "").strip()
    try:
        ip = ipaddress.ip_address(raw.strip("[]"))
        return f"[{ip}]" if ip.version == 6 else str(ip)
    except ValueError:
        pass
    # All digits and dots but not a valid address (such as 999.1.1.1) is a typo, not a host name
    if not _HOSTNAME_RE.match(raw) or re.fullmatch(r"[0-9.]+", raw):
        raise BadInput("The network address must be an IP address or a computer name.")
    return raw.lower()


def sanitize_filename(name: str, fallback: str = "take") -> str:
    """A file name that is safe on macOS, Windows and Linux.
    Titles with other alphabets keep a short code made from the original, so two of them never share a name."""
    original = unicodedata.normalize("NFC", str(name or "").strip())
    cleaned = re.sub(r"\s+", "_", _SAFE_NAME_RE.sub("_", original)).strip("._-")[:80].rstrip("._-")
    if not original.isascii():
        tag = hashlib.sha256(original.encode("utf-8")).hexdigest()[:8]
        m = re.match(r"^(.*?)(\.[A-Za-z0-9]{1,5})?$", cleaned)
        stem, ext = (m.group(1), m.group(2) or "") if m else (cleaned, "")
        stem = stem.strip("._-")[:64] or fallback
        cleaned = f"{stem}_{tag}{ext}"
    cleaned = cleaned or fallback
    base, dot, ext = cleaned.partition(".")
    if base.upper() in _WINDOWS_RESERVED:            # Windows refuses CON, NUL, COM1..., with or without an extension
        cleaned = f"{base}_{dot}{ext}"
    return cleaned


def looks_like_wav(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def detect_lan_ip() -> str:
    """Detect the studio machine's active LAN IPv4 address without sending packets."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(0.25)
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return "127.0.0.1"


def _lan_bind_addresses(host: str = "") -> list[str]:
    """Where the Studio Wi-Fi server may listen for a link to `host`, best first: the link's own address, so that a VPN
    or another network of this computer can't reach it. Every network (0.0.0.0) is only the last resort, for when
    that address can't be opened. A link to this very computer never leaves it, and neither does a link to a computer
    name while there is no network: there is no address to listen on, and that is no reason to listen on them all."""
    if LAN_GUEST_BIND:
        return [LAN_GUEST_BIND]
    host = host or detect_lan_ip()
    if _is_this_computer(host):
        return ["127.0.0.1"]
    found = []
    try:
        ip = ipaddress.ip_address(host)
        if ip.version == 4 and not ip.is_unspecified:
            found.append(str(ip))
    except ValueError:
        pass                                                 # a computer name: listen on the address it stands for
    mine = detect_lan_ip()
    if not _is_this_computer(mine) and mine not in found:
        found.append(mine)
    return [*found, "0.0.0.0"] if found else ["127.0.0.1"]


# ---------------------------------------------------------------------------
# Pure-Python ISO/IEC 18004 QR Code Encoder (Byte Mode, EC Level L, V1-V8)
# Produces real, phone-camera-scannable SVG QR codes with zero external deps.
# ---------------------------------------------------------------------------

# Version specs for Error Correction Level L:
# (total_data_codewords, ec_per_block, group1_blocks, group1_data_cw, group2_blocks, group2_data_cw, alignment_centers)
_QR_L_SPECS: dict[int, tuple[int, int, int, int, int, int, tuple[int, ...]]] = {
    1: (19, 7, 1, 19, 0, 0, ()),
    2: (34, 10, 1, 34, 0, 0, (6, 18)),
    3: (55, 15, 1, 55, 0, 0, (6, 22)),
    4: (80, 20, 1, 80, 0, 0, (6, 26)),
    5: (108, 26, 1, 108, 0, 0, (6, 30)),
    6: (136, 18, 2, 68, 0, 0, (6, 34)),
    7: (156, 20, 2, 78, 0, 0, (6, 22, 38)),
    8: (194, 24, 2, 97, 0, 0, (6, 24, 42)),
}

_VERSION_INFO_BITS: dict[int, int] = {
    7: 0x07C94,
    8: 0x085BC,
}

# GF(256) log/exp tables with primitive polynomial 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        factor = rem[i]
        if factor != 0:
            for j in range(len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], factor)
    return rem[len(data):]


def _choose_qr_version(byte_len: int) -> int:
    for ver in range(1, 9):
        total_dcw = _QR_L_SPECS[ver][0]
        # Byte mode header = 4 bits mode + 8 bits length (for V1-V9) = 12 bits + 4 bits terminator -> 2 bytes overhead
        max_bytes = total_dcw - 2
        if byte_len <= max_bytes:
            return ver
    raise ValueError(f"QR payload too long ({byte_len} bytes; max 192 bytes)")


def _build_codewords(payload: bytes, ver: int) -> list[int]:
    total_dcw, ec_len, g1_blocks, g1_dcw, g2_blocks, g2_dcw, _ = _QR_L_SPECS[ver]
    bits: list[int] = []

    def push_bits(val: int, count: int) -> None:
        for shift in range(count - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push_bits(0b0100, 4)  # Byte mode
    push_bits(len(payload), 8)  # Character count (V1-V9)
    for b in payload:
        push_bits(b, 8)

    max_bits = total_dcw * 8
    term = min(4, max_bits - len(bits))
    push_bits(0, term)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for b in bits[i : i + 8]:
            byte_val = (byte_val << 1) | b
        data_cw.append(byte_val)

    pad_bytes = (0xEC, 0x11)
    pad_i = 0
    while len(data_cw) < total_dcw:
        data_cw.append(pad_bytes[pad_i & 1])
        pad_i += 1

    # Split into blocks and compute RS EC codewords
    blocks_data: list[list[int]] = []
    blocks_ec: list[list[int]] = []
    pos = 0
    for count, size in ((g1_blocks, g1_dcw), (g2_blocks, g2_dcw)):
        for _ in range(count):
            blk = data_cw[pos : pos + size]
            pos += size
            blocks_data.append(blk)
            blocks_ec.append(_rs_remainder(blk, ec_len))

    # Interleave data then EC codewords
    out: list[int] = []
    max_d = max(len(b) for b in blocks_data)
    for i in range(max_d):
        for blk in blocks_data:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_len):
        for blk in blocks_ec:
            if i < len(blk):
                out.append(blk[i])
    return out


def _format_bits(ec_level_bits: int, mask_id: int) -> int:
    data = (ec_level_bits << 3) | mask_id
    rem = data << 10
    gen = 0b10100110111
    for bit in range(14, 9, -1):
        if rem & (1 << bit):
            rem ^= gen << (bit - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _mask_fn(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def encode_qr_matrix(text: str) -> list[list[bool]]:
    """Encode text as a standards-compliant ISO/IEC 18004 QR boolean matrix."""
    payload = str(text or "").encode("utf-8")
    ver = _choose_qr_version(len(payload))
    n = 17 + 4 * ver
    matrix: list[list[int | None]] = [[None] * n for _ in range(n)]
    reserved: list[list[bool]] = [[False] * n for _ in range(n)]

    def set_fn(r: int, c: int, val: int) -> None:
        if 0 <= r < n and 0 <= c < n:
            matrix[r][c] = val
            reserved[r][c] = True

    # Finder patterns + 1-module white separator
    for fr, fc in ((0, 0), (0, n - 7), (n - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = fr + dr, fc + dc
                if 0 <= rr < n and 0 <= cc < n:
                    if 0 <= dr <= 6 and 0 <= dc <= 6:
                        dark = (
                            dr in (0, 6)
                            or dc in (0, 6)
                            or (2 <= dr <= 4 and 2 <= dc <= 4)
                        )
                        set_fn(rr, cc, 1 if dark else 0)
                    else:
                        set_fn(rr, cc, 0)

    # Alignment patterns (V2+)
    centers = _QR_L_SPECS[ver][6]
    for ar in centers:
        for ac in centers:
            if reserved[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) != 1
                    set_fn(ar + dr, ac + dc, 1 if dark else 0)

    # Timing patterns
    for i in range(8, n - 8):
        if not reserved[6][i]:
            set_fn(6, i, 1 if i % 2 == 0 else 0)
        if not reserved[i][6]:
            set_fn(i, 6, 1 if i % 2 == 0 else 0)

    # Dark module + reserve format info areas
    set_fn(4 * ver + 9, 8, 1)
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(n - 8, n):
        reserved[8][i] = True
        reserved[i][8] = True

    # Version info bits for V7+
    if ver in _VERSION_INFO_BITS:
        vbits = _VERSION_INFO_BITS[ver]
        for i in range(18):
            bit = (vbits >> i) & 1
            r = i // 3
            c = n - 11 + (i % 3)
            set_fn(r, c, bit)
            set_fn(c, r, bit)

    # Place data bits in upward/downward 2-column zig-zag
    codewords = _build_codewords(payload, ver)
    bit_stream: list[int] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bit_stream.append((cw >> shift) & 1)

    bit_idx = 0
    col = n - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        row_range = range(n - 1, -1, -1) if upward else range(n)
        for row in row_range:
            for dc in (0, -1):
                c = col + dc
                if not reserved[row][c]:
                    val = bit_stream[bit_idx] if bit_idx < len(bit_stream) else 0
                    bit_idx += 1
                    matrix[row][c] = val
        upward = not upward
        col -= 2

    # Evaluate masks 0..7 and pick lowest dark-balance / run penalty
    best_grid: list[list[bool]] | None = None
    best_score = 10**9
    for mask_id in range(8):
        grid = [[False] * n for _ in range(n)]
        for r in range(n):
            for c in range(n):
                v = bool(matrix[r][c])
                if not reserved[r][c] and _mask_fn(mask_id, r, c):
                    v = not v
                grid[r][c] = v

        # Write format info (EC Level L = 0b01)
        fmt = _format_bits(0b01, mask_id)
        for i in range(15):
            bit = bool((fmt >> (14 - i)) & 1)
            # Copy 1: around the top-left finder, skipping the timing lines (row and column 6)
            if i < 6:
                grid[8][i] = bit
            elif i == 6:
                grid[8][7] = bit
            elif i == 7:
                grid[8][8] = bit
            elif i == 8:
                grid[7][8] = bit
            else:
                grid[14 - i][8] = bit
            # Copy 2: up the bottom-left edge (7 bits), then along the top-right edge (8 bits)
            if i < 7:
                grid[n - 1 - i][8] = bit
            else:
                grid[8][n - 15 + i] = bit

        # Penalty score: adjacent runs + dark ratio balance
        score = 0
        dark_count = 0
        for r in range(n):
            run_len = 1
            for c in range(n):
                if grid[r][c]:
                    dark_count += 1
                if c > 0:
                    if grid[r][c] == grid[r][c - 1]:
                        run_len += 1
                    else:
                        if run_len >= 5:
                            score += 3 + (run_len - 5)
                        run_len = 1
            if run_len >= 5:
                score += 3 + (run_len - 5)
        for c in range(n):
            run_len = 1
            for r in range(1, n):
                if grid[r][c] == grid[r - 1][c]:
                    run_len += 1
                else:
                    if run_len >= 5:
                        score += 3 + (run_len - 5)
                    run_len = 1
            if run_len >= 5:
                score += 3 + (run_len - 5)
        ratio_pct = int((dark_count * 100) / (n * n))
        score += abs(ratio_pct - 50) * 2

        if score < best_score:
            best_score = score
            best_grid = grid

    assert best_grid is not None
    return best_grid


def generate_qr_svg(data: str, size: int = 220, border: int = 4) -> str:
    """Render a crisp, camera-scannable SVG QR code for a share URL."""
    grid = encode_qr_matrix(data)
    n = len(grid)
    vb = n + border * 2
    path_parts: list[str] = []
    for r, row in enumerate(grid):
        y = r + border
        c = 0
        while c < n:
            if row[c]:
                start = c
                while c < n and row[c]:
                    c += 1
                run = c - start
                path_parts.append(f"M{start + border} {y}h{run}v1h-{run}z")
            else:
                c += 1
    d_attr = "".join(path_parts)
    safe_label = html.escape(clean_text(data, 120), quote=True)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb} {vb}" '
        f'width="{size}" height="{size}" shape-rendering="crispEdges" '
        f'role="img" aria-label="QR Code for {safe_label}">'
        f'<rect width="{vb}" height="{vb}" fill="#ffffff"/>'
        f'<path d="{d_attr}" fill="#0f1217"/>'
        f"</svg>"
    )


# ---------------------------------------------------------------------------
# Talking to the collab site
# ---------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Requests carry the host token and passcode: never follow the site to another address with them."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


def _open_remote(req: urllib.request.Request, timeout: float) -> Any:
    """The single place the network is used (tests replace it)."""
    return _OPENER.open(req, timeout=timeout)


def _fetch_remote(req: urllib.request.Request, *, limit: int, timeout: float) -> bytes:
    """Read at most `limit` bytes, or raise RemoteError with words that are safe to show."""
    try:
        with _open_remote(req, timeout) as resp:
            data = resp.read(limit + 1)
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        if code in (401, 403):
            raise RemoteError("The collab site refused the key or passcode.", code) from None
        if code == 404:
            raise RemoteError("The collab site no longer has this session.", code) from None
        if code == 429:
            raise RemoteError("The collab site is busy. Wait a few minutes and try again.", code) from None
        raise RemoteError(f"The collab site answered with an error ({code}).", code) from None
    except (OSError, ValueError) as exc:
        log.warning("collab site unreachable: %s", type(exc).__name__)
        raise RemoteError("The collab site could not be reached. Check the internet connection.") from None
    if len(data) > limit:
        raise RemoteError("The collab site sent more than this app accepts.")
    return data


def _fetch_remote_json(req: urllib.request.Request, *, timeout: float) -> dict[str, Any]:
    raw = _fetch_remote(req, limit=MAX_REMOTE_JSON_BYTES, timeout=timeout)
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise RemoteError("The collab site sent an answer this app can't read.")
    return data


# ---------------------------------------------------------------------------
# Talking to the DAW engine
# ---------------------------------------------------------------------------

class _Upload:
    """A part on its way to the collab site: tells how far it is, and breaks off when the person stops it."""

    def __init__(self, fh: Any, size: int, told: Callable[[float], None], stopped: Callable[[], bool]) -> None:
        self._fh, self._size, self._told, self._stopped, self._done = fh, max(1, size), told, stopped, 0

    def read(self, n: int = -1) -> bytes:
        if self._stopped():
            raise ConnectionAbortedError("stopped")
        block = self._fh.read(n)
        self._done += len(block)
        self._told(self._done / self._size)
        return block


class _Uncounted:
    """The engine, for a render after the faders. The app counts every `stems_export` as a change to the song (one through
    the Master solos tracks for a moment); this kind changes nothing, so sharing must not make a saved song unsaved."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    def call(self, method: str, params: dict[str, Any], timeout: float) -> Any:
        url = getattr(self._engine, "url", None)
        if not callable(url):
            return self._engine.call(method, params, timeout=timeout)
        from hypnomix.app import daw                         # here: daw imports this module's routes
        _code, raw = daw.post_json(url(), {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout)
        msg = json.loads(raw or b"{}")                       # a ValueError for something that is not JSON
        if msg.get("error"):
            raise RuntimeError(str(msg["error"].get("message") or msg["error"]))
        return msg.get("result")


def _engine_tool(engine: Any, name: str, arguments: dict[str, Any], timeout: float) -> dict[str, Any]:
    """One engine tool call -> its data. Raises when the engine says no: it reports many errors inside a normal answer."""
    res = engine.call("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
    if not isinstance(res, dict) or not res:
        raise RuntimeError(f"{name}: no answer")
    if res.get("isError") or res.get("error") or res.get("ok") is False:
        raise RuntimeError(f"{name}: refused")
    data = res.get("structuredContent")
    if isinstance(data, dict):
        return data
    content = res.get("content")
    if isinstance(content, list) and content and isinstance(content[0], dict):
        try:
            data = json.loads(content[0].get("text") or "")
        except ValueError:
            data = None
        if isinstance(data, dict):
            return data
    return res


def _place_take_on_new_track(engine: Any, path: str, name: str, start_sec: float) -> str:
    """Put a take on its own new track and return the track's id. One engine call makes the track and the clip,
    so a failed import leaves no empty track behind for the retry to pile up on."""
    position = 0
    if start_sec > 0:
        rate = finite_number(_engine_tool(engine, "session_get_info", {}, 15.0).get("sampleRate"), "sampleRate", 0, 0, 1e6)
        if rate <= 0:
            raise RuntimeError("session_get_info: no sample rate")   # never guess: the take would land in the wrong place
        position = int(round(start_sec * rate))
    res = _engine_tool(
        engine,
        "session_import_audio",
        {"paths": [path], "names": [name], "mode": "new_tracks", "position_samples": position},
        600.0,                                                       # it copies the file before it answers
    )
    imported = res.get("imported")
    if not isinstance(imported, list) or not imported:
        raise RuntimeError("session_import_audio: nothing was imported")
    first = imported[0] if isinstance(imported[0], dict) else {}
    return str(first.get("trackId") or "")


# ---------------------------------------------------------------------------
# Desktop Share Bridge Manager
# ---------------------------------------------------------------------------

Reply = tuple[int, dict[str, Any]]

# The only session fields that ever leave this class. Anything new stays private until it is added here.
_PUBLIC_FIELDS = (
    "id", "title", "bpm", "key", "timeSigNum", "timeSigDen", "tempoMap", "mode", "hostNote", "lanIp", "lanPort", "lanUrl",
    "remoteBaseUrl", "remoteUrl", "remoteMobileUrl", "remotePublished", "shareUrl", "mobileUrl",
    "snapshots", "markers", "comments", "createdAt", "updatedAt",
)
_PUBLIC_TAKE_FIELDS = (
    "id", "takeNumber", "performerName", "trackName", "fileName", "bytes", "startSec", "punchInSec", "durationSec",
    "offsetMs", "sampleRate", "channels", "alignedToBar1", "imported", "laneDropped", "createdAt",
)
_PRIVATE_NOTE_FIELDS = frozenset({"ownerHash"})             # on comments and markers: proves who wrote one
_PUBLIC_STEM_FIELDS = ("id", "name", "color", "fileName", "audioUrl", "contentType", "bytes", "durationSec")


def _visible(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Comments or markers as everybody may see them."""
    return [{k: v for k, v in n.items() if k not in _PRIVATE_NOTE_FIELDS} for n in notes]


def _owner_hash(client_token: str) -> str:
    """What is kept of the secret a phone sends as X-Client-Token, so only that phone can change its own notes.
    (`clientId` proves nothing: everybody in the session sees it.) The collab site has the same rule."""
    if not re.fullmatch(r"[a-f0-9]{32,64}", client_token or ""):
        return ""
    return hashlib.sha256(f"hypnomix-collab-client:{client_token}".encode("ascii")).hexdigest()


def _song_folder(engine: Any) -> str:
    """The folder of the song the engine has open, or "" when that is not known."""
    path = str(getattr(engine, "session", None) or "")
    if not path:
        return ""
    p = Path(path).expanduser()
    try:
        return str((p.parent if p.suffix.lower() == ".ardour" or p.is_file() else p).resolve(strict=False))
    except (OSError, ValueError, RuntimeError):
        return ""


def _is_other_song(session: dict[str, Any], engine: Any) -> bool:
    """Is another song open than the one this link was made for? No when either is not known, and no when the folder
    of the link's song is gone: it was moved or renamed, and may well be the one that is open."""
    made_for, now = str(session.get("songFolder") or ""), _song_folder(engine)
    return bool(made_for and now and made_for != now and Path(made_for).is_dir())


class CollabBridgeManager:
    """Manages LAN & Remote HypnoDAW collab sessions, presence, comments & take import.

    Locks: `_lock` guards the in-memory sessions and is never held during network or engine calls.
    `_auth_lock` makes passcode checks one at a time, so parallel guesses can't outrun the counter."""

    def __init__(
        self,
        *,
        state_dir: Path | None = None,
        exports_root: Path | None = None,
        remote_base_url: str = DEFAULT_REMOTE_URL,
    ) -> None:
        self.state_dir = state_dir if state_dir is not None else _default_state_dir()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.state_dir / "collab_sessions.json"
        self.exports_root = exports_root if exports_root is not None else (Path.home() / "Desktop" / "HypnoMix")
        self.remote_base_url = remote_base_url.rstrip("/")
        self._lock = threading.RLock()
        self._auth_lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = {}
        # In memory only, gone when the app closes:
        self._peers: dict[str, dict[str, dict[str, Any]]] = {}
        self._host_tokens: dict[str, str] = {}               # needed to pull remote takes; the file keeps only a hash
        self._fails: dict[tuple[str, str], tuple[tuple[float, ...], float]] = {}   # when each wrong try was, and wait until
        self._pass_ok: dict[str, bytes] = {}                 # the last right passcode per session, keyed-hashed
        self._pass_key = secrets.token_bytes(32)
        self._import_locks: dict[str, threading.Lock] = {}
        self._watch_stop: threading.Event | None = None
        self._watch_thread: threading.Thread | None = None
        self._watch_session_id: str | None = None
        self._guest_lock = threading.Lock()
        self._guest: LanGuestServer | None = None
        self._lan_ids: set[str] = set()                      # Studio Wi-Fi sessions shared since the app opened
        self.audio = daw_collab_audio.SongAudio(self.state_dir)
        self._audio_dirs: dict[str, Path] = {}               # session -> the folder with its parts, oldest first
        self.site_file = self.state_dir / "collab_site.json"
        self._load_state()

    # -- the state file ------------------------------------------------------

    def _load_state(self) -> None:
        try:
            text = self.state_file.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except (OSError, UnicodeDecodeError):
            text = ""
        try:
            raw = json.loads(text, parse_constant=lambda _name: 0.0)
        except ValueError:
            raw = None
        if not isinstance(raw, dict) or not isinstance(raw.get("sessions"), dict):
            # Keep the unreadable file beside the new one instead of writing over it
            try:
                self.state_file.replace(self.state_file.with_name(f"collab_sessions.unreadable-{int(time.time())}.json"))
            except OSError:
                pass
            return
        rewrite = False
        for sid, s in raw["sessions"].items():
            if not isinstance(s, dict):
                continue
            s["id"] = str(sid)
            plain = s.pop("hostToken", None)                 # an early build kept this readable: hash it and rewrite
            if plain:
                self._set_host_token(s, str(plain))
                rewrite = True
            s.pop("peers", None)
            s["key"] = normalize_key(s.get("key"))
            for key in ("stems", "takes", "markers", "snapshots", "comments"):
                s[key] = [x for x in s.get(key) or [] if isinstance(x, dict)] if isinstance(s.get(key), list) else []
            for take in s["takes"]:
                take["imported"] = bool(take.get("imported") or take.get("laneDropped"))
            self._sessions[str(sid)] = s
        if rewrite:
            self._save_state()

    def _save_state(self) -> None:
        payload = {"version": 2, "updatedAt": _now_iso(), "sessions": self._sessions}
        text = json.dumps(payload, indent=2, allow_nan=False)
        tmp = self.state_file.with_name(f"{self.state_file.name}.{secrets.token_hex(4)}.tmp")
        try:
            # Created readable by this user only, so it is never open to others, not even for a moment
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            tmp.replace(self.state_file)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    # -- who is asking ---------------------------------------------------------

    @staticmethod
    def _hash_passcode(passcode: str, salt: str) -> str:
        return hashlib.pbkdf2_hmac("sha256", passcode.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ROUNDS).hex()

    @staticmethod
    def _same_hash(make: Any, expected: Any) -> bool:
        """Constant-time compare. A salt or hash the state file holds in a damaged form matches nothing."""
        try:
            return hmac.compare_digest(make(), expected)
        except (TypeError, ValueError):
            return False

    def _set_host_token(self, session: dict[str, Any], token: str) -> None:
        salt = secrets.token_hex(16)
        session["hostTokenSalt"] = salt
        session["hostTokenHash"] = hmac.new(bytes.fromhex(salt), token.encode("utf-8"), "sha256").hexdigest()
        self._host_tokens[session["id"]] = token

    def is_host_token(self, session_id: str, token: str) -> bool:
        with self._lock:
            s = self._sessions.get(session_id) or {}
            salt, expected = s.get("hostTokenSalt") or "", s.get("hostTokenHash") or ""
        if not token or not salt or not expected:
            return False
        return self._same_hash(
            lambda: hmac.new(bytes.fromhex(salt), token.encode("utf-8", "replace"), "sha256").hexdigest(), expected)

    def _recent_fails(self, key: tuple[str, str], now: float) -> tuple[tuple[float, ...], float]:
        """The wrong tries still remembered, and until when to wait. Older ones are forgotten here."""
        times, until = self._fails.get(key, ((), 0.0))
        times = tuple(t for t in times if now - t < FAIL_TTL_SEC)
        if times:
            return times, until
        self._fails.pop(key, None)
        return (), 0.0

    def _count_fail(self, key: tuple[str, str], free: int, now: float) -> float:
        """Remember one more wrong try. Returns how long to wait for the next one."""
        times = (*self._recent_fails(key, now)[0], now)[-(SESSION_FREE_FAILS + 16):]
        wait = min(MAX_BACKOFF_SEC, 2.0 ** min(len(times) - free + 1, 12)) if len(times) >= free else 0.0
        self._fails[key] = (times, now + wait)
        return wait

    def _passcode_is_right(self, session_id: str, passcode: str, salt: str, expected: str) -> bool:
        try:
            code = normalize_passcode(passcode)
        except BadInput:
            return False
        if not code:
            return False
        seen = hmac.new(self._pass_key, f"{salt}:{code}".encode("utf-8"), "sha256").digest()
        if hmac.compare_digest(seen, self._pass_ok.get(session_id, b"")):
            return True                                      # checked before: skip the slow hash on every heartbeat
        if not self._same_hash(lambda: self._hash_passcode(code, salt), expected):
            return False
        self._pass_ok[session_id] = seen
        return True

    def _authorize(self, session_id: str, passcode: str, *, host: bool, client: str) -> Reply | None:
        """None when the caller may see this session, otherwise the refusal to send back."""
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return 404, {"ok": False, "error": "Session not found."}
            expected, salt, title = s.get("passcodeHash") or "", s.get("passcodeSalt") or "", s["title"]
        if host or not expected:
            return None
        refused = {"ok": False, "id": session_id, "title": title, "requiresPasscode": True, "locked": True}
        if not str(passcode or "").strip():
            return 403, {**refused, "error": "This session needs its passcode."}
        mine, everyone = (session_id, client), (session_id, "*")

        def slow_down(wait: float) -> Reply:
            return 429, {**refused, "error": "Too many wrong passcodes. Wait a moment and try again.",
                         "retryAfterSec": max(1, math.ceil(wait))}

        with self._auth_lock:
            now = time.monotonic()
            wait = self._recent_fails(mine, now)[1] - now
            if wait > 0:
                return slow_down(wait)                       # this device guessed too often: its passcode is not even read
            # Others' wrong guesses never keep out somebody who knows the passcode. While there are too many of them,
            # a device gets one try instead of FREE_FAILS, so changing address is of little use.
            crowded = self._recent_fails(everyone, now)[1] > now
            if self._passcode_is_right(session_id, passcode, salt, expected):
                self._fails.pop(mine, None)
                return None
            if len(self._fails) > 5000:                      # forget old entries first, so this can't grow without end
                for key in list(self._fails):
                    self._recent_fails(key, now)
            wait = self._count_fail(mine, 1 if crowded else FREE_FAILS, now)
            self._count_fail(everyone, SESSION_FREE_FAILS, now)
            if crowded:
                return slow_down(wait)                       # its own wait, which is the one that is kept to above
        return 403, {**refused, "error": "Incorrect passcode."}

    # -- what callers see --------------------------------------------------------

    def _active_peers(self, session_id: str) -> list[dict[str, Any]]:
        oldest = time.time() * 1000.0 - PRESENCE_TTL_SEC * 1000.0
        peers = {cid: p for cid, p in self._peers.get(session_id, {}).items() if p["lastSeenMs"] >= oldest}
        self._peers[session_id] = peers
        return sorted(peers.values(), key=lambda p: p["lastSeenMs"], reverse=True)

    def _public_session(self, session: dict[str, Any]) -> dict[str, Any]:
        out = {k: session[k] for k in _PUBLIC_FIELDS if k in session}
        for name in ("comments", "markers"):
            out[name] = _visible(session.get(name, []))
        out["stems"] = [{k: t[k] for k in _PUBLIC_STEM_FIELDS if k in t} for t in session.get("stems", [])]
        out["takes"] = [{k: t[k] for k in _PUBLIC_TAKE_FIELDS if k in t} for t in session.get("takes", [])]
        out["requiresPasscode"] = bool(session.get("passcodeHash"))
        out["activePeers"] = self._active_peers(session["id"])
        out["activeCount"] = len(out["activePeers"])
        return json.loads(json.dumps(out))                   # a copy: callers never hold the live lists

    def list_sessions(self, *, host: bool = False, engine: Any = None) -> list[dict[str, Any]]:
        """A summary of each session, never its comments, takes or people.
        Only the host sees ids: an id is the whole key to a session that has no passcode."""
        with self._lock:
            newest = sorted(self._sessions.values(), key=lambda s: str(s.get("updatedAt", "")), reverse=True)
            out = []
            for s in newest:
                item = {
                    "title": s["title"], "mode": s.get("mode", "lan"), "bpm": s.get("bpm", 120.0),
                    "key": s.get("key", ""),
                    "requiresPasscode": bool(s.get("passcodeHash")), "createdAt": s.get("createdAt", ""),
                }
                if host:
                    item.update(
                        id=s["id"], updatedAt=s.get("updatedAt", ""), takeCount=len(s["takes"]),
                        pendingTakes=sum(1 for t in s["takes"] if not t.get("imported")),
                        commentCount=len(s["comments"]), activeCount=len(self._active_peers(s["id"])),
                        opens=(bool(s.get("remotePublished")) if s.get("mode") == "remote" else s["id"] in self._lan_ids),
                        otherSong=_is_other_song(s, engine),
                    )
                out.append(item)
            return out

    def status(self, *, host: bool = False) -> dict[str, Any]:
        with self._lock:
            watching = bool(self._watch_thread and self._watch_thread.is_alive())
            out: dict[str, Any] = {"ok": True, "modes": CONNECTION_MODES, "sessionCount": len(self._sessions)}
            if host:
                out.update(
                    lanIp=detect_lan_ip(), lanPort=self.lan_guest_port() or None, watching=watching, **self.site_setup(),
                    watchSessionId=self._watch_session_id if watching else None,
                    sessions=self.list_sessions(host=True)[:10],
                )
            return out

    def get_session(self, session_id: str, passcode: str = "", *, host: bool = False, client: str = "") -> Reply:
        refusal = self._authorize(session_id, passcode, host=host, client=client)
        if refusal:
            return refusal
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return 404, {"ok": False, "error": "Session not found."}
            return 200, {"ok": True, "session": self._public_session(s), "isHost": host}

    # -- which collab site ----------------------------------------------------------

    def _worked_before(self) -> str:
        """The address of the collab site a session was made on before, or "". Only the address is ever kept, no key."""
        try:
            data = json.loads(self.site_file.read_text(encoding="utf-8"))
            return validate_remote_url(data.get("address"))
        except (OSError, ValueError, AttributeError):
            return ""

    def _remember_site(self, address: str) -> None:
        if address == self._worked_before():
            return
        try:
            self.site_file.write_text(json.dumps({"address": address}) + "\n", encoding="utf-8")
        except OSError:
            log.warning("the collab site's address could not be kept")

    def _site(self) -> str:
        """Where a link goes when no address is typed: what this computer is set to, else what worked before."""
        return self.remote_base_url if self.remote_base_url != COLLAB_SITE_URL else self._worked_before() or COLLAB_SITE_URL

    def site_setup(self) -> dict[str, Any]:
        """What the panel starts with. Remote Bandmates comes first only for somebody who has a collab site."""
        has_key = bool(os.environ.get("HYPNODAW_COLLAB_ADMIN_KEY", "").strip())
        ready = has_key or self.remote_base_url != COLLAB_SITE_URL or bool(self._worked_before())
        return {"remoteBaseUrl": self._site(), "remoteReady": ready, "hasHostKey": has_key,
                "defaultMode": "remote" if ready else "lan"}

    # -- the song's sound -------------------------------------------------------------

    def start_audio(self, engine: Any, colors: Any = None) -> dict[str, Any]:
        """Begin to prepare the open song's parts. Follow it with `self.audio.public(id)`."""
        connected = getattr(engine, "connected", None)
        if engine is None or (callable(connected) and not connected()):
            return self.audio.start(None)

        def tool(name: str, arguments: dict[str, Any], timeout: float) -> dict[str, Any]:
            try:
                return _engine_tool(_Uncounted(engine) if name == "stems_export" else engine, name, arguments, timeout)
            except OSError:
                raise daw_collab_audio.EngineLost(daw_collab_audio.LOST_ENGINE) from None
            except RuntimeError as exc:
                if "engine unreachable" in str(exc) or "engine is not running" in str(exc):
                    raise daw_collab_audio.EngineLost(daw_collab_audio.LOST_ENGINE) from None
                raise

        edits = getattr(engine, "_edits", None)
        return self.audio.start(tool, colors, None if edits is None else (str(getattr(engine, "session", "")), edits))

    def _drop_audio(self, session_id: str) -> None:
        folder = self._audio_dirs.pop(session_id, None)
        if folder is not None:
            s = self._sessions.get(session_id)
            if s:
                s["stems"] = []
            self.audio.remove(folder)

    @staticmethod
    def ask_site(base: str, admin_key: Any) -> None:
        """Raises RemoteError when the collab site can't be reached, or wants a host key and none was given: better to know
        before the parts are prepared. (Whether a key is right shows only when the session is made.)"""
        req = urllib.request.Request(f"{base}/api/sessions", headers={
            "Accept": "application/json", "User-Agent": "HypnoDAW-Collab-Bridge/1.0"})
        try:
            site = _fetch_remote_json(req, timeout=15)
        except RemoteError as exc:
            if exc.code:
                return                                       # it is there, but does not say
            raise
        has_key = str(admin_key or "").strip() or os.environ.get("HYPNODAW_COLLAB_ADMIN_KEY", "").strip()
        if site.get("adminKeyRequired") is True and not has_key:
            raise RemoteError(SITE_NEEDS_KEY)

    @staticmethod
    def _site_answers(base: str, session_id: str, token: str) -> bool:
        req = urllib.request.Request(f"{base}/api/sessions/{session_id}", headers={
            "Accept": "application/json", "X-Host-Token": token, "User-Agent": "HypnoDAW-Collab-Bridge/1.0"})
        try:
            _fetch_remote_json(req, timeout=15)
            return True
        except RemoteError:
            return False

    def _upload_parts(self, base: str, session_id: str, token: str, stems: list[dict[str, Any]],
                      told: Callable[[str, float], None], stopped: Callable[[], bool]) -> tuple[list[dict[str, Any]], list[str]]:
        """Send the parts to the collab site. Returns (the ones that arrived, plain words about each that did not)."""
        sent: list[dict[str, Any]] = []
        too_big: list[str] = []
        refused: list[str] = []
        problems: list[str] = []
        for i, stem in enumerate(stems):
            name, path = stem["name"], Path(stem["localPath"])
            size = path.stat().st_size
            if size > MAX_SITE_PART_BYTES:                   # no site takes more, so spare everybody the wait
                too_big.append(name)
                continue
            fname = sanitize_filename(name, "part") + path.suffix.lower()
            headers = {
                "Content-Type": stem["contentType"], "Content-Length": str(size), "Accept": "application/json",
                "X-Host-Token": token, "X-Stem-Name": urllib.parse.quote(name), "X-Stem-Color": stem["color"],
                "X-Stem-FileName": urllib.parse.quote(fname), "X-Duration-Sec": f"{stem['durationSec']:.3f}",
                "User-Agent": "HypnoDAW-Collab-Bridge/1.0",
            }

            def on_the_way(done: float, i: int = i, name: str = name) -> None:
                told(f"Uploading “{name}” ({i + 1} of {len(stems)})", (i + done) / len(stems))
            on_the_way(0.0)
            try:
                with path.open("rb") as fh:
                    req = urllib.request.Request(f"{base}/api/sessions/{session_id}/stems", headers=headers, method="POST",
                                                 data=_Upload(fh, size, on_the_way, stopped))
                    _fetch_remote_json(req, timeout=UPLOAD_TIMEOUT_SEC)
            except RemoteError as exc:
                if stopped():
                    problems.append(f"You stopped the upload, so the link has {len(sent)} of {len(stems)} parts.")
                    break
                if exc.code == 413:
                    too_big.append(name)
                    continue
                # A site that refuses a part before it has read all of it cuts the line, and its answer is lost.
                if exc.code == 415 or (not exc.code and self._site_answers(base, session_id, token)):
                    refused.append(name)
                    continue
                left = len(stems) - i - 1                    # busy, full or gone: the next part would fare no better
                problems.append(f"“{name}” could not be uploaded{f', nor the {left} after it' if left else ''}. {exc}")
                break
            sent.append({k: v for k, v in stem.items() if k not in ("localPath", "audioUrl")})
        if refused:
            problems.insert(0, f"Not on the link, because the collab site did not take it: {daw_collab_audio.mentions(refused)}. "
                               "The site may be full, or the file too large for it.")
        if too_big:
            problems.insert(0, f"Too large for the collab site, so not on the link: {daw_collab_audio.mentions(too_big)}.")
        return sent, problems

    # -- sharing -------------------------------------------------------------------

    def _overdubs_dir(self, song_title: str) -> Path:
        d = self.exports_root / sanitize_filename(song_title, "Untitled_Session") / "overdubs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _clean_markers(raw: Any) -> list[dict[str, Any]]:
        out = []
        for m in (raw if isinstance(raw, list) else [])[:MAX_MARKERS]:
            label = clean_text(m.get("label") or m.get("name"), 60) if isinstance(m, dict) else ""
            if label:
                color = str(m.get("color") or "")
                out.append({
                    "id": clean_text(m.get("id"), 32) or secrets.token_hex(5),
                    "label": label,
                    "timeSec": finite_number(m.get("timeSec"), "timeSec", 0.0, 0.0, 86400.0),
                    "bar": int(finite_number(m.get("bar"), "bar", 1, 1, 9999)),
                    "color": color if _COLOR_RE.match(color) else "#f5a623",
                })
        return sorted(out, key=lambda m: m["timeSec"])

    @staticmethod
    def _clean_snapshots(raw: Any) -> list[dict[str, Any]]:
        out = []
        for s in (raw if isinstance(raw, list) else [])[:64]:
            name = clean_text(s.get("name") or s.get("title"), 80) if isinstance(s, dict) else ""
            if name:
                out.append({
                    "id": clean_text(s.get("id"), 32) or secrets.token_hex(4),
                    "name": name,
                    "note": clean_text(s.get("note"), 240),
                    "bpm": finite_number(s.get("bpm"), "bpm", 120.0, 40.0, 300.0),
                    "createdAt": clean_text(s.get("createdAt"), 40),
                })
        return out

    @staticmethod
    def _clean_stems(raw: Any, session_id: str) -> list[dict[str, Any]]:
        """Stems a phone can play. `path` (or `localPath`) is a file on this computer; it is stored but never shown."""
        out = []
        for i, s in enumerate((raw if isinstance(raw, list) else [])[:MAX_STEMS]):
            if not isinstance(s, dict):
                continue
            color = str(s.get("color") or "")
            stem: dict[str, Any] = {
                "id": secrets.token_hex(5),
                "name": clean_text(s.get("name") or s.get("title"), 80) or f"Stem {i + 1}",
                "color": color if _COLOR_RE.match(color) else PEER_COLORS[i % len(PEER_COLORS)],
                "durationSec": finite_number(s.get("durationSec"), "durationSec", 0.0, 0.0, 86400.0),
            }
            local = s.get("path") or s.get("localPath")
            if local:
                p = Path(str(local)).expanduser()
                ctype = AUDIO_TYPES.get(p.suffix.lower())
                if not ctype or not p.is_absolute() or not p.is_file():
                    raise BadInput(f"The stem “{stem['name']}” is not an audio file this computer can read.")
                fname = f"{stem['id']}_{sanitize_filename(p.stem, 'stem')}{p.suffix.lower()}"
                stem.update(
                    localPath=str(p.resolve()), fileName=fname, contentType=ctype, bytes=p.stat().st_size,
                    audioUrl=f"/api/daw/collab/sessions/{session_id}/stems/{fname}",
                )
            out.append(stem)
        return out

    def _make_room_for_session(self) -> None:
        """Forget the oldest session at the cap, but never one still being watched or holding takes not yet placed."""
        while len(self._sessions) >= MAX_SESSIONS:
            done = [s for s in self._sessions.values()
                    if s["id"] != self._watch_session_id and all(t.get("imported") for t in s["takes"])]
            if not done:
                raise BadInput(f"{MAX_SESSIONS} shared sessions still have takes waiting. Pull those takes in first.")
            sid = min(done, key=lambda s: str(s.get("updatedAt", "")))["id"]
            self._drop_audio(sid)
            del self._sessions[sid]
            self._lan_ids.discard(sid)
            for table in (self._peers, self._host_tokens, self._pass_ok, self._import_locks):
                table.pop(sid, None)

    def check_link(self, mode: str, passcode: Any, remote_url: Any, admin_key: Any, publish: bool) -> tuple[str, str]:
        """(tidied passcode, collab site address or ""). Raises BadInput for what can be known to be wrong beforehand, so
        nobody waits for the parts of a link that can't be made."""
        code = normalize_passcode(passcode)
        if code and len(code) < MIN_PASSCODE_LEN:
            raise BadInput(f"Session passcode must be at least {MIN_PASSCODE_LEN} characters.")
        if mode != "remote":
            return code, ""
        base = validate_remote_url(remote_url or self._site())
        has_key = str(admin_key or "").strip() or os.environ.get("HYPNODAW_COLLAB_ADMIN_KEY", "").strip()
        if publish and base == COLLAB_SITE_URL and not has_key:
            raise BadInput(NEEDS_SITE)
        return code, base

    def create_share_session(
        self,
        *,
        title: str = "HypnoDAW Studio Session",
        bpm: float = 120.0,
        time_sig_num: int = 4,
        time_sig_den: int = 4,
        mode: str = "remote",
        passcode: str = "",
        host_note: str = "",
        remote_url: str | None = None,
        lan_host: str | None = None,
        stems: list[dict[str, Any]] | None = None,
        snapshots: list[dict[str, Any]] | None = None,
        markers: list[dict[str, Any]] | None = None,
        publish_remote: bool = False,
        admin_key: str = "",
        key: str = "",
        audio_id: str = "",
        without_sound: bool = False,
        song_folder: str = "",
        tempo_map: Any = None,
    ) -> dict[str, Any]:
        """Make a share link (Remote, or Studio Wi-Fi) and its QR code. Raises BadInput, RemoteError or LanError.
        `song_folder` is the song it is made for: its takes go into no other song.
        `audio_id` is a finished `start_audio`: its parts become the session's stems. It is kept when no link comes of it,
        so a second try does not prepare the song again. `without_sound` only makes the answer say so.
        Only `mode="lan"`, said in so many words, opens the Studio Wi-Fi server."""
        title = clean_text(title, 120) or "HypnoDAW Studio Session"
        bpm = finite_number(bpm, "bpm", 120.0, 40.0, 300.0)
        num = int(finite_number(time_sig_num, "timeSigNum", 4, 1, 16))
        den = int(finite_number(time_sig_den, "timeSigDen", 4, 1, 64))
        den = den if den in (2, 4, 8, 16) else 4
        mode = "lan" if str(mode).strip().lower() == "lan" else "remote"
        host_note = clean_text(host_note, 1000)
        song_key = normalize_key(key)
        beats = normalize_tempo_map(tempo_map)
        code, remote_base = self.check_link(mode, passcode, remote_url, admin_key, publish_remote)
        lan_ip = validate_host(lan_host) if lan_host else detect_lan_ip() if mode == "lan" else ""
        if mode == "lan" and lan_ip.startswith("["):
            raise BadInput("Studio Wi-Fi links need an IPv4 network address or a computer name.")
        if mode == "lan" and lan_ip == "0.0.0.0":            # "every network" is no address a phone can open
            lan_ip = detect_lan_ip()
        markers = self._clean_markers(markers)
        snapshots = self._clean_snapshots(snapshots)
        warnings: list[str] = []
        audio = None
        if audio_id:
            audio = self.audio.finished(audio_id)
            stems = audio["parts"]
            if not stems:
                warnings.append(EMPTY_LINK)
        elif without_sound:
            warnings.append(SILENT_LINK)

        session_id, host_token, published = secrets.token_hex(12), secrets.token_hex(16), False
        stems = self._clean_stems(stems, session_id)
        if mode == "remote" and publish_remote:              # the network, with no lock held
            made = self._create_remote_session(
                remote_base=remote_base, title=title, bpm=bpm, time_sig_num=num, time_sig_den=den, host_note=host_note,
                passcode=code, admin_key=admin_key, markers=markers, snapshots=snapshots, song_key=song_key,
                tempo_map=beats,
            )
            session_id, host_token, published = made["id"], made["hostToken"], True
            self._remember_site(remote_base)
            if beats and not made["tempoMap"]:
                warnings.append(SITE_KEEPS_ONE_TEMPO)
            if audio is not None and stems:
                stems, problems = self._upload_parts(
                    remote_base, session_id, host_token, stems, lambda text, p: self.audio.progress(audio_id, text, p),
                    audio["stop"].is_set)
                warnings += problems
                if not stems:
                    warnings.append(SILENT_LINK)

        port, lan_mobile_url, remote_mobile_url, remote_desktop_url = 0, "", "", ""
        if mode == "lan":
            port = self.start_lan_guest_server(lan_ip)
            if not port:                                     # never hand out a link or QR code that can't open
                raise LanError("This computer could not open a Studio Wi-Fi link. Try again, or choose Remote Bandmates.")
            lan_mobile_url = f"http://{lan_ip}:{port}/daw/mobile.html?session={session_id}&mode=lan"
        else:
            lan_ip = ""
            remote_mobile_url = f"{remote_base}/mobile.html?session={session_id}"
            remote_desktop_url = f"{remote_base}/?session={session_id}"
        share_url, mobile_url = ((remote_desktop_url, remote_mobile_url) if mode == "remote"
                                 else (lan_mobile_url, lan_mobile_url))
        try:
            qr_svg = generate_qr_svg(mobile_url)
        except ValueError:
            raise BadInput("That address is too long for a QR code.") from None

        salt = secrets.token_hex(16) if code else ""
        now = _now_iso()
        session: dict[str, Any] = {
            "id": session_id,
            "passcodeSalt": salt,
            "passcodeHash": self._hash_passcode(code, salt) if code else "",
            "title": title,
            "songFolder": song_folder,
            "bpm": bpm,
            "key": song_key,
            "timeSigNum": num,
            "timeSigDen": den,
            **({"tempoMap": beats} if beats else {}),
            "mode": mode,
            "hostNote": host_note,
            "lanIp": lan_ip,
            "lanPort": port,
            "lanUrl": lan_mobile_url,
            "remoteBaseUrl": remote_base,
            "remoteUrl": remote_desktop_url,
            "remoteMobileUrl": remote_mobile_url,
            "remotePublished": published,
            "shareUrl": share_url,
            "mobileUrl": mobile_url,
            "stems": stems,
            "takes": [],
            "markers": markers,
            "snapshots": snapshots,
            "comments": [],
            "createdAt": now,
            "updatedAt": now,
        }
        with self._lock:
            self._make_room_for_session()
            self._set_host_token(session, host_token)
            self._sessions[session_id] = session
            if mode == "lan":
                self._lan_ids.add(session_id)
            if audio is not None:
                self.audio.hand_over(audio_id)
                self._audio_dirs[session_id] = audio["folder"]
                if mode == "remote":                         # what is on the site is played from there
                    self.audio.remove(self._audio_dirs.pop(session_id))
                for old in list(self._audio_dirs)[:-MAX_SESSIONS_WITH_SOUND]:
                    self._drop_audio(old)
            self._save_state()
            public = self._public_session(session)
        out = {
            "ok": True,
            "id": session_id,
            "mode": mode,
            "connection": {**CONNECTION_MODES[mode],
                           "canRecord": mode == "remote" and remote_base.startswith("https://")},
            "shareUrl": share_url,
            "mobileUrl": mobile_url,
            "lanUrl": lan_mobile_url,
            "remoteUrl": remote_desktop_url,
            "remoteMobileUrl": remote_mobile_url,
            "remotePublished": published,
            "qrSvg": qr_svg,
            "requiresPasscode": bool(code),
            "session": public,
        }
        if mode == "remote" and not published:
            warnings.insert(0, "This session is not on the collab site yet, so the link won't open for bandmates.")
        if mode == "lan" and (_is_this_computer(lan_ip) or self._lan_guest_is_local()):
            warnings.insert(0, "This computer is not on a Wi-Fi network, so phones can't open this link yet. Connect, then make a new one.")
        if warnings:
            out["warning"] = " ".join(warnings)
        if audio is not None and audio["notes"] and stems:
            out["soundNotes"] = list(audio["notes"])
        return out

    # -- the Studio Wi-Fi server ---------------------------------------------------

    def start_lan_guest_server(self, host: str = "") -> int:
        """Open the guests' server for links to `host`, or keep the one that is open. Returns its port, or 0 when it
        could not start. There is one server on one address: when this computer has moved to another network, it opens
        again there and the older links, which no phone could reach any more, are closed."""
        with self._guest_lock:
            old = self._guest
            if old is not None and not host:
                return int(old.server_address[1])
            server = None
            for address in _lan_bind_addresses(host):
                if old is not None and old.server_address[0] == address:
                    return int(old.server_address[1])
                try:
                    server = LanGuestServer((address, 0), self)
                    break
                except OSError as exc:
                    log.warning("Studio Wi-Fi server could not listen on %s: %s", address, exc)
            if server is None:
                return 0
            if server.server_address[0] == "0.0.0.0":
                log.warning("Studio Wi-Fi server is listening on every network of this computer")
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25}, name="hx-collab-lan",
                             daemon=True).start()
            self._guest = server
            if old is not None:
                self._close_guest_server(old)
            return int(server.server_address[1])

    def stop_lan_guest_server(self) -> None:
        """Close the guests' server and hang up on everybody. Its links stop working: the next one gets a new port."""
        with self._guest_lock:
            server, self._guest = self._guest, None
        self._close_guest_server(server)

    def _close_guest_server(self, server: LanGuestServer | None) -> None:
        with self._lock:
            self._lan_ids.clear()
            for sid in list(self._audio_dirs):               # nobody can open those links any more
                self._drop_audio(sid)
        if server is not None:
            server.shutdown()
            server.server_close()
            server.hang_up()

    def _lan_guest_is_local(self) -> bool:
        """Is the guests' server open to this computer only, whatever name its links carry?"""
        with self._guest_lock:
            return self._guest is not None and _is_this_computer(str(self._guest.server_address[0]))

    def lan_guest_port(self) -> int:
        server = self._guest
        return int(server.server_address[1]) if server else 0

    def is_lan_session(self, session_id: str) -> bool:
        """May the Studio Wi-Fi server show this session? Only those shared that way since the app opened."""
        with self._lock:
            return session_id in self._lan_ids and session_id in self._sessions

    def lan_host_names(self) -> set[str]:
        """The addresses and names in the Studio Wi-Fi links handed out since the app opened."""
        with self._lock:
            names = {str(self._sessions[sid].get("lanIp") or "") for sid in self._lan_ids if sid in self._sessions}
        return names - {""}

    def _create_remote_session(
        self,
        *,
        remote_base: str,
        title: str,
        bpm: float,
        time_sig_num: int,
        time_sig_den: int,
        host_note: str,
        passcode: str,
        admin_key: str,
        markers: list[dict[str, Any]] | None = None,
        snapshots: list[dict[str, Any]] | None = None,
        song_key: str = "",
        tempo_map: list[list[float]] | None = None,
    ) -> dict[str, Any]:
        """A new session on the collab site: {"id", "hostToken", "tempoMap": whether the site took the song's beats}."""
        payload = json.dumps(
            {
                "title": title, "bpm": bpm, "key": song_key, "timeSigNum": time_sig_num, "timeSigDen": time_sig_den,
                "hostNote": host_note, "passcode": passcode, "markers": markers or [], "snapshots": snapshots or [],
                **({"tempoMap": tempo_map} if tempo_map else {}),
            },
            allow_nan=False,
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "HypnoDAW-Collab-Bridge/1.0",
        }
        key = str(admin_key or os.environ.get("HYPNODAW_COLLAB_ADMIN_KEY") or "").strip()
        if key:
            if not key.isascii() or not key.isprintable():
                raise BadInput("The host key has characters that can't be sent.")
            headers["X-Host-Admin-Key"] = key
        req = urllib.request.Request(f"{remote_base}/api/sessions", data=payload, headers=headers, method="POST")
        try:
            made = _fetch_remote_json(req, timeout=30)
        except RemoteError as exc:
            if tempo_map and exc.code in (400, 413, 422):    # a site that can't take the beats: the link matters more
                return self._create_remote_session(
                    remote_base=remote_base, title=title, bpm=bpm, time_sig_num=time_sig_num, time_sig_den=time_sig_den,
                    host_note=host_note, passcode=passcode, admin_key=admin_key, markers=markers, snapshots=snapshots,
                    song_key=song_key)
            if exc.code not in (401, 403):
                raise
            raise RemoteError("The collab site refused this host key. Check it with the person who runs the site." if key else
                              SITE_NEEDS_KEY, exc.code) from None
        sid, token = str(made.get("id") or ""), str(made.get("hostToken") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", sid) or not re.fullmatch(r"[\x21-\x7e]{8,256}", token):
            raise RemoteError("The collab site sent an answer this app can't read.")
        kept = made.get("session")
        return {"id": sid, "hostToken": token, "tempoMap": isinstance(kept, dict) and bool(kept.get("tempoMap"))}

    def set_song_key(self, session_id: str, key: Any) -> Reply:
        """Change the key bandmates see, here and on the collab site when the session is there. Host only (see _post)."""
        song_key = normalize_key(key)
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return 404, {"ok": False, "error": "Session not found."}
            if s.get("key", "") != song_key:
                s["key"], s["updatedAt"] = song_key, _now_iso()
                self._save_state()
            published, base = bool(s.get("remotePublished")), str(s.get("remoteBaseUrl") or "")
            token = self._host_tokens.get(session_id, "")
        out: dict[str, Any] = {"ok": True, "sessionId": session_id, "key": song_key, "remoteUpdated": False}
        if not published:
            return 200, out
        if not token:                                        # the token is only in memory, so a restart loses it
            raise RemoteError("The collab site still shows the old key. Share the song again to update it.")
        req = urllib.request.Request(                        # the network, with no lock held
            f"{validate_remote_url(base)}/api/sessions/{session_id}", data=json.dumps({"key": song_key}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json", "X-Host-Token": token,
                     "User-Agent": "HypnoDAW-Collab-Bridge/1.0"}, method="PATCH")
        _fetch_remote_json(req, timeout=30)
        out["remoteUpdated"] = True
        return 200, out

    # -- stems for a phone's practice mixer --------------------------------------------

    def resolve_stem_audio(
        self, session_id: str, filename: str, passcode: str = "", *, host: bool = False, client: str = "",
    ) -> tuple[int, dict[str, Any]]:
        """200 with {"path": Path, "contentType", "bytes"} for a stem this session shares, otherwise a refusal.
        `filename` is only compared with the shared names, never joined to a folder, so it can't reach other files.
        `path` is for the web server to stream from: don't put this answer in a response."""
        refusal = self._authorize(session_id, passcode, host=host, client=client)
        if refusal:
            return refusal
        with self._lock:
            stems = (self._sessions.get(session_id) or {}).get("stems", [])
            stem = next((s for s in stems if s.get("fileName") and s["fileName"] == filename), None)
            local, ctype = (stem["localPath"], stem["contentType"]) if stem and stem.get("localPath") else ("", "")
        path = Path(local) if local else None
        if path is None or not path.is_file():
            return 404, {"ok": False, "error": "That stem is not available."}
        return 200, {"ok": True, "path": path, "contentType": ctype, "bytes": path.stat().st_size}

    # -- presence and comments ----------------------------------------------------------

    def update_presence(
        self, session_id: str, body: dict[str, Any], passcode: str = "", *, host: bool = False, client: str = "",
    ) -> Reply:
        """A heartbeat. Kept in memory: it is out of date in seconds, so it never touches the state file."""
        refusal = self._authorize(session_id, passcode, host=host, client=client)
        if refusal:
            return refusal
        cid = re.sub(r"[^A-Za-z0-9_-]", "", clean_text(body.get("clientId"), 40)) or secrets.token_hex(6)
        raw_state = clean_text(body.get("state"), 20).lower()
        device = clean_text(body.get("device"), 20).lower()
        peer = {
            "clientId": cid,
            "name": clean_text(body.get("name"), 50) or "Bandmate",
            "role": clean_text(body.get("role"), 32) or "mobile",
            "device": device if device in ALLOWED_DEVICES else "mobile",
            "state": raw_state if raw_state in ALLOWED_PRESENCE_STATES else "listening",
            "playheadSec": finite_number(body.get("playheadSec"), "playheadSec", 0.0, 0.0, 86400.0),
            "color": PEER_COLORS[sum(ord(c) for c in cid) % len(PEER_COLORS)],
            "lastSeenMs": int(time.time() * 1000),
            "lastSeenAt": _now_iso(),
        }
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return 404, {"ok": False, "error": "Session not found."}
            self._active_peers(session_id)
            peers = self._peers[session_id]
            if cid not in peers and len(peers) >= MAX_PEERS:
                del peers[min(peers, key=lambda k: peers[k]["lastSeenMs"])]
            peers[cid] = peer
            active = self._active_peers(session_id)
            return 200, {
                "ok": True,
                "sessionId": session_id,
                "self": dict(peer),
                "peers": [dict(p) for p in active],
                "activeCount": len(active),
                "markers": _visible(s["markers"]),
                "commentCount": len(s["comments"]),
            }

    def add_comment(
        self, session_id: str, body: dict[str, Any], passcode: str = "", *, host: bool = False, client: str = "",
        owner: str = "",
    ) -> Reply:
        refusal = self._authorize(session_id, passcode, host=host, client=client)
        if refusal:
            return refusal
        raw_kind = clean_text(body.get("kind"), 24).lower()
        kind = raw_kind if raw_kind in ALLOWED_COMMENT_KINDS else "comment"
        author = clean_text(body.get("author"), 50) or "Bandmate"
        time_sec = finite_number(body.get("timeSec"), "timeSec", 0.0, 0.0, 86400.0)
        bar = int(finite_number(body.get("bar"), "bar", 1, 1, 9999))
        now = _now_iso()

        if kind == "marker":
            label = clean_text(body.get("label") or body.get("text"), 60)
            if not label:
                return 400, {"ok": False, "error": "Marker label is required."}
            marker = {"id": secrets.token_hex(5), "label": label, "timeSec": time_sec, "bar": bar, "color": "#f5a623",
                      "author": author, "createdAt": now, "ownerHash": owner}
            with self._lock:
                s = self._sessions.get(session_id)
                if not s:
                    return 404, {"ok": False, "error": "Session not found."}
                if len(s["markers"]) >= MAX_MARKERS:
                    return 429, {"ok": False, "error": "This session has reached its limit of markers."}
                s["markers"] = sorted([*s["markers"], marker], key=lambda m: m.get("timeSec", 0.0))
                s["updatedAt"] = now
                self._save_state()
                return 201, {"ok": True, "marker": _visible([marker])[0], "markers": _visible(s["markers"])}

        rating = ""
        if kind == "ai-feedback":
            rating = clean_text(body.get("rating"), 24).lower()
            if rating not in ALLOWED_AI_RATINGS:
                return 400, {"ok": False, "error": "AI feedback rating must be keep-my-feel, too-robotic, or love-it."}
        default_notes = {
            "keep-my-feel": "Keep My Feel — preserve human timing & pocket",
            "too-robotic": "Too Robotic — loosen quantization and add human dynamics",
            "love-it": "Love It — lock this take into the mix",
        }
        text = clean_text(body.get("text") or default_notes.get(rating, ""), 600)
        if not text:
            return 400, {"ok": False, "error": "Comment text is required."}
        comment = {
            "id": secrets.token_hex(5),
            "kind": kind,
            "author": author,
            "clientId": clean_text(body.get("clientId"), 40),
            "text": text,
            "timeSec": time_sec,
            "bar": bar,
            "rating": rating,
            "takeId": clean_text(body.get("takeId"), 32),
            "voiceDurationSec": finite_number(body.get("voiceDurationSec"), "voiceDurationSec", 0.0, 0.0, 300.0),
            "resolved": False,
            "createdAt": now,
            "ownerHash": owner,
        }
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return 404, {"ok": False, "error": "Session not found."}
            if len(s["comments"]) >= MAX_COMMENTS:
                return 429, {"ok": False, "error": "This session has reached its limit of comments."}
            s["comments"] = sorted([*s["comments"], comment], key=lambda c: (c.get("timeSec", 0.0), str(c.get("createdAt"))))
            s["updatedAt"] = now
            self._save_state()
            return 201, {"ok": True, "comment": _visible([comment])[0], "comments": _visible(s["comments"])}

    def change_comment(
        self, session_id: str, item_id: str, *, delete: bool = False, marker: bool = False, body: dict[str, Any] | None = None,
        passcode: str = "", host: bool = False, client: str = "", owner: str = "",
    ) -> Reply:
        """Edit or remove one comment or marker. Only whoever wrote it (see _owner_hash), or the host, may."""
        refusal = self._authorize(session_id, passcode, host=host, client=client)
        if refusal:
            return refusal
        what, data = ("marker" if marker else "comment"), body or {}
        edit: dict[str, Any] = {"updatedAt": _now_iso()}
        text_key, max_len = ("label", 60) if marker else ("text", 600)
        if isinstance(data.get(text_key), str) and clean_text(data[text_key], max_len):
            edit[text_key] = clean_text(data[text_key], max_len)
        if marker and data.get("timeSec") is not None:
            edit["timeSec"] = finite_number(data["timeSec"], "timeSec", 0.0, 0.0, 86400.0)
        if marker and data.get("bar") is not None:
            edit["bar"] = int(finite_number(data["bar"], "bar", 1, 1, 9999))
        if not marker and isinstance(data.get("resolved"), bool):
            edit["resolved"] = data["resolved"]
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return 404, {"ok": False, "error": "Session not found."}
            items = s[f"{what}s"]
            item = next((x for x in items if item_id and x.get("id") == item_id), None)
            if item is None:
                return 404, {"ok": False, "error": f"{what.capitalize()} not found."}
            if not host and not (owner and hmac.compare_digest(owner, str(item.get("ownerHash") or ""))):
                return 403, {"ok": False, "error": f"Only the person who added this {what}, or the host, can change it."}
            if delete:
                items.remove(item)
            else:
                item.update(edit)
                items.sort(key=lambda x: (x.get("timeSec", 0.0), str(x.get("createdAt") or "")))
            s["updatedAt"] = edit["updatedAt"]
            self._save_state()
            done = {"deleted": item_id} if delete else {what: _visible([item])[0]}
            return 200, {"ok": True, **done, f"{what}s": _visible(items)}

    # -- takes -----------------------------------------------------------------------------

    @staticmethod
    def _write_new_file(folder: Path, name: str, unique: str, data: bytes) -> Path:
        """Append-only: always a new file, never over an existing take or export."""
        stem = Path(name).stem
        for candidate in (f"{stem}.wav", f"{stem}_{unique}.wav", f"{stem}_{secrets.token_hex(6)}.wav"):
            dest = folder / candidate
            try:
                fh = open(dest, "xb")
            except FileExistsError:
                continue
            try:
                with fh:
                    fh.write(data)
            except OSError:
                dest.unlink(missing_ok=True)                 # only the half-written file made just above
                raise
            return dest
        raise OSError("no free file name")

    def ingest_mobile_take(
        self,
        session_id: str,
        wav_bytes: bytes,
        *,
        performer_name: str = "Mobile",
        track_name: str = "Overdub",
        start_sec: float = 0.0,
        duration_sec: float = 0.0,
        offset_ms: float = 0.0,
        sample_rate: int = 48000,
        channels: int = 1,
        bar_aligned: bool = False,
        idempotency_key: str = "",
        passcode: str = "",
        host: bool = False,
        client: str = "",
    ) -> Reply:
        """Save an incoming WAV take append-only to overdubs/ and queue it for its own track.

        `bar_aligned`: the phone already filled the start with silence back to bar 1, so the file belongs at 0:00.
        Its punch-in point is kept as `punchInSec` for display only."""
        refusal = self._authorize(session_id, passcode, host=host, client=client)
        if refusal:
            return refusal
        if len(wav_bytes) > MAX_TAKE_BYTES:
            return 413, {"ok": False, "error": f"This take is too large (the limit is {MAX_TAKE_BYTES // (1024 * 1024)} MB)."}
        if not looks_like_wav(wav_bytes):
            return 415, {"ok": False, "error": "A take must be a WAV audio file."}
        punch_in = finite_number(start_sec, "startSec", 0.0, 0.0, 86400.0)
        meta = {
            "performerName": clean_text(performer_name, 60) or "Mobile",
            "trackName": clean_text(track_name, 80) or "Overdub",
            "startSec": 0.0 if bar_aligned else punch_in,
            "punchInSec": punch_in,
            "alignedToBar1": bool(bar_aligned),
            "durationSec": finite_number(duration_sec, "durationSec", 0.0, 0.0, 86400.0),
            "offsetMs": finite_number(offset_ms, "offsetMs", 0.0, -10000.0, 10000.0),
            "sampleRate": int(finite_number(sample_rate, "sampleRate", 48000, 8000, 384000)),
            "channels": int(finite_number(channels, "channels", 1, 1, 2)),
        }
        key = clean_text(idempotency_key, 100)
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return 404, {"ok": False, "error": "Session not found."}
            again = next((t for t in s["takes"] if key and t.get("idempotencyKey") == key), None)
            if again:                                        # the phone re-sent a take whose first answer got lost
                pub = self._public_session(s)
                return 200, {"ok": True, "duplicate": True, "session": pub,
                             "take": next(t for t in pub["takes"] if t["id"] == again["id"])}
            if len(s["takes"]) >= MAX_TAKES_PER_SESSION:
                return 429, {"ok": False, "error": "This session has reached its limit of takes."}
            take_id, number = secrets.token_hex(5), len(s["takes"]) + 1
            name = (f"{sanitize_filename(meta['trackName'], 'overdub')}_{sanitize_filename(meta['performerName'], 'mobile')}"
                    f"_take{number}_{round(s['bpm'])}bpm.wav")
            try:
                dest = self._write_new_file(self._overdubs_dir(s["title"]), name, take_id, wav_bytes)
            except OSError as exc:
                log.warning("could not save a take: %s", exc)
                return 507, {"ok": False, "error": "The studio computer could not save this take. Check its free disk space."}
            self._append_take(s, take_id, number, dest, len(wav_bytes), {**meta, "idempotencyKey": key})
            pub = self._public_session(s)
            return 201, {"ok": True, "take": pub["takes"][-1], "session": pub}

    def _append_take(self, s: dict[str, Any], take_id: str, number: int, dest: Path, size: int, meta: dict[str, Any]) -> None:
        now = _now_iso()
        s["takes"].append({
            "id": take_id, "takeNumber": number, "fileName": dest.name, "localPath": str(dest), "bytes": size,
            "imported": False, "laneDropped": False, "createdAt": now, **meta,
        })
        s["updatedAt"] = now
        self._save_state()

    def poll_incoming_takes(
        self,
        session_id: str,
        *,
        engine: Any = None,
        drop_on_new_lane: bool = True,
        passcode: str = "",
    ) -> dict[str, Any]:
        """Fetch new remote takes, then put each waiting take on its own new track.

        A take counts as imported only once the engine confirms it. With no engine, or an engine error,
        it stays in `pending` and the next poll tries again."""
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return {"ok": False, "error": "Session not found.", "dropped": [], "pending": []}
            gate = self._import_locks.setdefault(session_id, threading.Lock())
            remote = s.get("mode") == "remote" and bool(s.get("remotePublished"))
        if not gate.acquire(blocking=False):                 # the watcher is already on it: placing twice would double takes
            return self._poll_reply(session_id, [], {}, busy=True)
        try:
            remote_error = self._sync_remote_takes(session_id, passcode) if remote else ""
            with self._lock:
                s = self._sessions.get(session_id) or {}
                waiting = [dict(t) for t in s.get("takes", []) if not t.get("imported")]
            dropped: list[dict[str, Any]] = []
            reasons: dict[str, str] = {}
            for take in waiting:
                if _is_other_song(s, engine):                # asked for each take: the song can change in between
                    reasons[take["id"]] = f"This take is for “{s['title']}”. Open that song to add it."
                    continue
                if not drop_on_new_lane:
                    reasons[take["id"]] = "Ready to place on a track."
                    continue
                if engine is None or not hasattr(engine, "call"):
                    reasons[take["id"]] = "Waiting for HypnoDAW to connect."
                    continue
                if not Path(take.get("localPath") or "").is_file():
                    reasons[take["id"]] = "The audio file was moved or deleted."
                    continue
                lane = f"{take['trackName']} ({take['performerName']}) #{take.get('takeNumber', 1)}"
                start = 0.0 if take.get("alignedToBar1") else float(take.get("startSec") or 0.0)
                try:
                    track_id = _place_take_on_new_track(engine, take["localPath"], lane, start)
                except Exception as exc:                     # whatever went wrong, the take must survive it
                    log.warning("take %s not placed: %s", take["id"], exc)
                    reasons[take["id"]] = "HypnoDAW could not place it yet. It will try again."
                    continue
                with self._lock:
                    live = next((t for t in self._sessions.get(session_id, {}).get("takes", []) if t["id"] == take["id"]), None)
                    if live is not None:
                        live["imported"] = live["laneDropped"] = True
                        self._sessions[session_id]["updatedAt"] = _now_iso()
                        self._save_state()
                dropped.append({"takeId": take["id"], "laneName": lane, "fileName": take["fileName"], "startSec": start,
                                "trackId": track_id, "nonDestructive": True, "enginePlaced": True})
            return self._poll_reply(session_id, dropped, reasons, remote_error=remote_error)
        finally:
            gate.release()

    def _poll_reply(self, session_id: str, dropped: list[dict[str, Any]], reasons: dict[str, str], *,
                    busy: bool = False, remote_error: str = "") -> dict[str, Any]:
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return {"ok": False, "error": "Session not found.", "dropped": dropped, "pending": []}
            pub = self._public_session(s)
        pending = [{"takeId": t["id"], "trackName": t["trackName"], "reason": reasons.get(t["id"], "Being placed now.")}
                   for t in pub["takes"] if not t["imported"]]
        out = {"ok": True, "sessionId": session_id, "newCount": len(dropped), "dropped": dropped,
               "pendingCount": len(pending), "pending": pending, "totalTakes": len(pub["takes"]), "session": pub}
        if busy:
            out["busy"] = True
        if remote_error:
            out["remoteError"] = remote_error
        return out

    def _sync_remote_takes(self, session_id: str, passcode: str = "") -> str:
        """Download takes this computer does not have yet. Returns "" or what went wrong, in plain words.
        Only the poll that holds this session's import lock runs it; `_lock` is taken just to read and to save."""
        with self._lock:
            s = self._sessions[session_id]
            base, title = str(s.get("remoteBaseUrl") or ""), s["title"]
            token, locked = self._host_tokens.get(session_id, ""), bool(s.get("passcodeHash"))
            known = {t["id"] for t in s["takes"]}
        try:
            base = validate_remote_url(base)                 # a session kept from an older version may still say http://
        except BadInput as exc:
            return str(exc)
        headers = {"Accept": "application/json", "User-Agent": "HypnoDAW-Collab-Bridge/1.0"}
        if token:
            headers["X-Host-Token"] = token
        elif passcode:
            try:
                headers["X-Session-Passcode"] = normalize_passcode(passcode)
            except BadInput as exc:
                return str(exc)
        elif locked:
            return "Enter the session passcode to fetch remote takes (needed once after HypnoDAW restarts)."
        try:
            data = _fetch_remote_json(
                urllib.request.Request(f"{base}/api/sessions/{session_id}", headers=headers, method="GET"), timeout=20)
        except RemoteError as exc:
            return str(exc)
        remote_takes = (data.get("session") or {}).get("takes") if isinstance(data.get("session"), dict) else None
        problem = ""
        for r in remote_takes if isinstance(remote_takes, list) else []:
            tid = str(r.get("id") or "") if isinstance(r, dict) else ""
            url = str(r.get("audioUrl") or "") if tid else ""
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tid) or tid in known:
                continue
            if not re.fullmatch(rf"/api/sessions/{re.escape(session_id)}/audio/takes/[A-Za-z0-9._-]+", url):
                continue
            if len(known) >= MAX_TAKES_PER_SESSION:
                return "This session has reached its limit of takes."
            try:
                wav = _fetch_remote(urllib.request.Request(f"{base}{url}", headers=headers, method="GET"),
                                    limit=MAX_REMOTE_BYTES, timeout=60)
                if not looks_like_wav(wav):
                    problem = "One remote take is not a WAV file, so it was skipped."
                    continue
                aligned = bool(r.get("alignedToBar1", True))
                start = finite_number(r.get("startSec"), "startSec", 0.0, 0.0, 86400.0)
                meta = {
                    "performerName": clean_text(r.get("performerName"), 60) or "Remote",
                    "trackName": clean_text(r.get("trackName"), 80) or "Overdub",
                    "startSec": 0.0 if aligned else start,
                    "punchInSec": finite_number(r.get("punchInSec"), "punchInSec", start, 0.0, 86400.0),
                    "alignedToBar1": aligned,
                    "durationSec": finite_number(r.get("durationSec"), "durationSec", 0.0, 0.0, 86400.0),
                    "offsetMs": finite_number(r.get("offsetMs"), "offsetMs", 0.0, -10000.0, 10000.0),
                    "sampleRate": int(finite_number(r.get("sampleRate"), "sampleRate", 48000, 8000, 384000)),
                    "channels": int(finite_number(r.get("channels"), "channels", 1, 1, 2)),
                }
                number = int(finite_number(r.get("takeNumber"), "takeNumber", len(known) + 1, 1, 9999))
                name = sanitize_filename(Path(str(r.get("fileName") or "")).name, f"take_{tid}")
                dest = self._write_new_file(self._overdubs_dir(title), name, tid, wav)
            except (RemoteError, BadInput) as exc:           # this one waits for the next poll; the others still come in
                problem = str(exc)
                continue
            except OSError as exc:
                log.warning("could not save a remote take: %s", exc)
                return "This computer could not save a remote take. Check its free disk space."
            with self._lock:
                live = self._sessions.get(session_id)
                if live is None:
                    return "Session not found."
                self._append_take(live, tid, number, dest, len(wav), meta)
            known.add(tid)
        return problem

    # -- the watcher ---------------------------------------------------------------------------

    def start_watch(self, session_id: str, *, engine: Any = None, interval_sec: float = 5.0) -> dict[str, Any]:
        period = finite_number(interval_sec, "intervalSec", 5.0, 2.0, 60.0)
        with self._lock:
            if session_id not in self._sessions:
                return {"ok": False, "error": "Session not found."}
        self.stop_watch()
        stop = threading.Event()                             # one per watcher, so an old one can never be woken up again

        def _loop() -> None:
            while not stop.wait(period):
                try:
                    self.poll_incoming_takes(session_id, engine=engine, drop_on_new_lane=True)
                except Exception:
                    log.exception("collab watcher")

        thread = threading.Thread(target=_loop, name="hx-collab-watch", daemon=True)
        with self._lock:
            self._watch_stop, self._watch_thread, self._watch_session_id = stop, thread, session_id
        thread.start()
        return {"ok": True, "watching": True, "sessionId": session_id, "intervalSec": period}

    def stop_watch(self) -> dict[str, Any]:
        with self._lock:
            stop, thread = self._watch_stop, self._watch_thread
            self._watch_stop = self._watch_thread = self._watch_session_id = None
        if stop:
            stop.set()
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)                         # outside the lock: the watcher may need it to finish
        return {"ok": True, "watching": False}


# ---------------------------------------------------------------------------
# Routes for daw.py
# ---------------------------------------------------------------------------

_BRIDGE: CollabBridgeManager | None = None
_BRIDGE_LOCK = threading.Lock()
_HOST_ONLY: Reply = (403, {"ok": False, "error": "Only the studio computer can do this."})


def get_bridge() -> CollabBridgeManager:
    global _BRIDGE
    with _BRIDGE_LOCK:
        if _BRIDGE is None:
            _BRIDGE = CollabBridgeManager()
        return _BRIDGE


def start_lan_guest_server(bridge: CollabBridgeManager | None = None, host: str = "") -> int:
    """See CollabBridgeManager.start_lan_guest_server."""
    return (bridge or get_bridge()).start_lan_guest_server(host)


def stop_lan_guest_server(bridge: CollabBridgeManager | None = None) -> None:
    target = bridge or _BRIDGE
    if target is not None:
        target.stop_lan_guest_server()


def shutdown() -> None:
    """The app is quitting: no more watching for takes, and nothing of this computer stays open on the Wi-Fi."""
    if _BRIDGE is not None:
        try:
            _BRIDGE.stop_lan_guest_server()
        finally:
            _BRIDGE.stop_watch()
            _BRIDGE.audio.close()


def _qval(query: dict[str, Any] | None, key: str, default: str = "") -> str:
    v = (query or {}).get(key, default)
    if isinstance(v, list):
        v = v[0] if v else default
    return str(v) if v is not None else default


def _headers(headers: Any) -> dict[str, str]:
    """Any header object (a dict, or the server's own) as a plain dict with lower-case names."""
    try:
        return {str(k).lower(): str(v) for k, v in headers.items()} if headers else {}
    except AttributeError:
        return {}


def _first(hdrs: dict[str, str], *names: str) -> str | None:
    return next((hdrs[n] for n in names if hdrs.get(n) not in (None, "")), None)


def _truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() in ("1", "true", "yes")


_SESSION_GET_RE = re.compile(r"/api/daw/collab/sessions/([A-Za-z0-9_-]{1,64})(?:/(presence|comments))?")
_AUDIO_RE = re.compile(r"/api/daw/collab/audio/([0-9a-f]{1,64})(/cancel)?")
_SESSION_POST_RE = re.compile(r"/api/daw/collab/sessions/([A-Za-z0-9_-]{1,64})/(presence|comments|takes|song)")
STEM_PATH_RE = re.compile(r"/api/daw/collab/sessions/([A-Za-z0-9_-]{1,64})/stems/([A-Za-z0-9._-]{1,200})")


def resolve_stem_audio(
    session_id: str,
    filename: str,
    passcode: str = "",
    *,
    host_context: bool = False,
    client_addr: str = "",
    bridge: CollabBridgeManager | None = None,
) -> tuple[int, dict[str, Any]]:
    """See CollabBridgeManager.resolve_stem_audio. The web server uses it for .../sessions/<id>/stems/<file>."""
    return (bridge or get_bridge()).resolve_stem_audio(session_id, filename, passcode, host=host_context, client=client_addr)


def handle_get(
    path: str,
    query: dict[str, Any] | None = None,
    *,
    engine: Any = None,
    bridge: CollabBridgeManager | None = None,
    headers: Any = None,
    host_context: bool = False,
    client_addr: str = "",
) -> Reply:
    """JSON GET routes. Stem audio is separate (STEM_PATH_RE + resolve_stem_audio), because it is not JSON."""
    mgr = bridge or get_bridge()
    hdrs = _headers(headers)

    if path in ("/api/daw/collab", "/api/daw/collab/status"):
        return 200, mgr.status(host=host_context)
    if path == "/api/daw/collab/sessions":
        return 200, {"ok": True, "sessions": mgr.list_sessions(host=host_context, engine=engine)}
    if path == "/api/daw/collab/qr":
        target = _qval(query, "url").strip()
        if not re.match(r"https?://[^\s/]", target, re.IGNORECASE):
            return 400, {"ok": False, "error": "url must be an http:// or https:// address."}
        try:
            return 200, {"ok": True, "url": target, "qrSvg": generate_qr_svg(target)}
        except ValueError:
            return 400, {"ok": False, "error": "That address is too long for a QR code."}

    m = _AUDIO_RE.fullmatch(path)
    if m:
        if not host_context:
            return _HOST_ONLY
        job = mgr.audio.public(m.group(1))
        return (200, {"ok": True, "audio": job}) if job else (404, {"ok": False, "error": "That is no longer being prepared."})

    m = _SESSION_GET_RE.fullmatch(path)
    if not m:
        return 404, {"ok": False, "error": "Unknown collab address."}
    sid, sub = m.groups()
    host = host_context or mgr.is_host_token(sid, hdrs.get("x-host-token", ""))
    code, res = mgr.get_session(sid, hdrs.get("x-session-passcode", ""), host=host, client=client_addr)
    if code != 200 or not sub:
        return code, res
    sess = res["session"]
    if sub == "presence":
        return 200, {"ok": True, "sessionId": sid, "peers": sess["activePeers"], "activeCount": sess["activeCount"],
                     "markers": sess["markers"], "commentCount": len(sess["comments"])}
    kind = _qval(query, "kind").lower()
    return 200, {"ok": True, "sessionId": sid, "markers": sess["markers"],
                 "comments": [c for c in sess["comments"] if not kind or c.get("kind") == kind]}


def _take_request(data: dict[str, Any], raw: bytes | None, hdrs: dict[str, str]) -> tuple[bytes, dict[str, Any]]:
    """The take in either shape: raw audio/wav bytes with X-* headers (what the phone page sends),
    or JSON with `wavBase64`. The same X-Take-* names work with and without the "Take" part."""
    if raw is not None:
        def field(name: str) -> str | None:
            return _first(hdrs, f"x-{name}", f"x-take-{name}")

        def text(name: str) -> str | None:
            value = field(name)
            return urllib.parse.unquote(value) if value else value

        aligned = _first(hdrs, "x-aligned-bar1", "x-take-aligned-bar1", "x-bar-aligned", "x-take-bar-aligned")
        return raw, {
            "performer_name": text("performer-name") or text("performer") or "Mobile",
            "track_name": text("track-name") or text("track") or "Overdub",
            "start_sec": field("start-sec"), "duration_sec": field("duration-sec"), "offset_ms": field("offset-ms"),
            "sample_rate": field("sample-rate"), "channels": field("channels"), "bar_aligned": _truthy(aligned),
            "idempotency_key": _first(hdrs, "x-idempotency-key", "idempotency-key") or "",
        }
    b64, direct = data.get("wavBase64"), data.get("wavBytes")
    if isinstance(direct, (bytes, bytearray)):
        wav = bytes(direct)
    elif isinstance(b64, str) and b64:
        if len(b64) > MAX_TAKE_BYTES * 4 // 3 + 1024:         # refuse before decoding, so it never fills memory twice
            raise OverflowError
        try:
            wav = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            raise BadInput("The take could not be read (wavBase64 is damaged).") from None
    else:
        raise BadInput("The take has no audio (send audio/wav, or wavBase64 in JSON).")
    return wav, {
        "performer_name": data.get("performerName") or "Mobile",
        "track_name": data.get("trackName") or "Overdub",
        "start_sec": data.get("startSec"), "duration_sec": data.get("durationSec"), "offset_ms": data.get("offsetMs"),
        "sample_rate": data.get("sampleRate"), "channels": data.get("channels"),
        "bar_aligned": _truthy(data.get("barAligned")) or _truthy(data.get("alignedToBar1")),
        "idempotency_key": str(data.get("idempotencyKey") or _first(hdrs, "x-idempotency-key") or ""),
    }


def handle_post(
    path: str,
    body: dict[str, Any] | bytes | None = None,
    engine: Any = None,
    *,
    bridge: CollabBridgeManager | None = None,
    headers: Any = None,
    host_context: bool = False,
    client_addr: str = "",
) -> Reply:
    """POST routes. `body` is the parsed JSON, or the raw bytes of an audio/wav take."""
    mgr = bridge or get_bridge()
    hdrs = _headers(headers)
    raw = bytes(body) if isinstance(body, (bytes, bytearray)) else None
    data = body if isinstance(body, dict) else {}
    try:
        return _post(mgr, path, data, raw, engine, hdrs, host_context, client_addr)
    except BadInput as exc:
        return 400, {"ok": False, "error": str(exc)}
    except daw_collab_audio.AudioError as exc:
        return 409, {"ok": False, "error": str(exc)}
    except RemoteError as exc:
        return 502, {"ok": False, "error": str(exc)}
    except LanError as exc:
        return 503, {"ok": False, "error": str(exc)}
    except OverflowError:
        return 413, {"ok": False, "error": f"This take is too large (the limit is {MAX_TAKE_BYTES // (1024 * 1024)} MB)."}
    except OSError:
        log.exception("collab request")                      # the details name files on this computer: log only
        return 500, {"ok": False, "error": "The studio computer could not save this. Check its free disk space."}


def _post(mgr: CollabBridgeManager, path: str, data: dict[str, Any], raw: bytes | None, engine: Any,
          hdrs: dict[str, str], host_context: bool, client: str) -> Reply:
    token = hdrs.get("x-host-token", "")

    m = _AUDIO_RE.fullmatch(path)
    if path == "/api/daw/collab/audio" or (m and m.group(2)):
        if not host_context:
            return _HOST_ONLY
        if not m:
            mode = "lan" if str(data.get("mode") or "").strip().lower() == "lan" else "remote"
            _code, site = mgr.check_link(mode, data.get("passcode") or "", data.get("remoteUrl"), data.get("adminKey"), True)
            if site:
                mgr.ask_site(site, data.get("adminKey"))
        job = mgr.audio.cancel(m.group(1)) if m else mgr.start_audio(engine, data.get("colors"))
        return (200, {"ok": True, "audio": job}) if job else (404, {"ok": False, "error": "That is no longer being prepared."})

    if path == "/api/daw/collab/share":
        if not host_context:
            return _HOST_ONLY
        return 201, mgr.create_share_session(
            title=data.get("title") or "",
            bpm=data.get("bpm"),
            time_sig_num=data.get("timeSigNum"),
            time_sig_den=data.get("timeSigDen"),
            tempo_map=data.get("tempoMap"),
            mode=str(data.get("mode") or "remote"),
            passcode=data.get("passcode") or "",
            host_note=data.get("hostNote") or "",
            remote_url=data.get("remoteUrl"),
            lan_host=data.get("lanHost"),
            stems=data.get("stems"),
            snapshots=data.get("snapshots"),
            markers=data.get("markers"),
            publish_remote=_truthy(data.get("publishRemote")),
            admin_key=str(data.get("adminKey") or ""),
            key=data.get("key"),
            audio_id=clean_text(data.get("audioId"), 64),
            without_sound=_truthy(data.get("withoutSound")),
            song_folder=_song_folder(engine),
        )

    if path in ("/api/daw/collab/poll", "/api/daw/collab/watch"):
        sid = clean_text(data.get("sessionId"), 64)
        if not host_context and not mgr.is_host_token(sid, token):
            return _HOST_ONLY
        if path.endswith("/watch") and str(data.get("action") or "start").lower() == "stop":
            return 200, mgr.stop_watch()
        if not sid:
            return 400, {"ok": False, "error": "sessionId is required."}
        if path.endswith("/watch"):
            res = mgr.start_watch(sid, engine=engine, interval_sec=data.get("intervalSec"))
        else:
            res = mgr.poll_incoming_takes(
                sid, engine=engine, drop_on_new_lane=data.get("dropOnNewLane", True) is not False,
                passcode=hdrs.get("x-session-passcode") or str(data.get("passcode") or ""))
        return (200 if res.get("ok") else 404), res

    m = _SESSION_POST_RE.fullmatch(path)
    if not m:
        return 404, {"ok": False, "error": "Unknown collab address."}
    sid, sub = m.groups()
    who: dict[str, Any] = {
        "passcode": hdrs.get("x-session-passcode") or str(data.get("passcode") or ""),
        "host": host_context or mgr.is_host_token(sid, token),
        "client": client,
    }
    if sub == "song":
        if not who["host"]:
            return _HOST_ONLY
        return mgr.set_song_key(sid, data.get("key"))
    if sub == "presence":
        return mgr.update_presence(sid, data, **who)
    if sub == "comments":
        return mgr.add_comment(sid, data, owner=_owner_hash(hdrs.get("x-client-token", "")), **who)
    refusal = mgr._authorize(sid, who["passcode"], host=who["host"], client=client)
    if refusal:                                              # before touching the audio: strangers can't make it work hard
        return refusal
    wav, meta = _take_request(data, raw, hdrs)
    return mgr.ingest_mobile_take(sid, wav, **meta, **who)


# ---------------------------------------------------------------------------
# The Studio Wi-Fi server: what a guest's phone can reach, and nothing else
# ---------------------------------------------------------------------------

_WAV_TYPES = frozenset({"audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"})
_GUEST_RE = re.compile(r"/api/daw/collab/sessions/([A-Za-z0-9_-]{1,64})(?:/(presence|comments|takes)|/(stems)/([A-Za-z0-9._-]{1,200}))?")
_GUEST_METHODS = {
    "": frozenset({"GET"}),
    "stems": frozenset({"GET"}),
    "presence": frozenset({"GET", "POST"}),
    "comments": frozenset({"GET", "POST", "PATCH", "DELETE"}),
    "takes": frozenset({"POST"}),
}
_GUEST_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                               "media-src 'self' blob:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; "
                               "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
}
_NOT_HERE: Reply = (404, {"ok": False, "error": "Not found."})


class LanGuestServer(ThreadingHTTPServer):
    """Opened only by a Studio Wi-Fi link. It has no way to the rest of the app: LanGuestHandler lists every address
    it answers. Connections are limited in number and in time, so one device can't use up this computer."""

    daemon_threads = True
    block_on_close = False
    allow_reuse_address = False                              # on Windows that would let another program share the port
    request_queue_size = 64                                  # may wait to be taken: a few phones open six each (core/serve.py)

    def __init__(self, address: tuple[str, int], bridge: CollabBridgeManager) -> None:
        self.bridge = bridge
        self.take_slots = threading.BoundedSemaphore(LAN_GUEST_TAKES_AT_ONCE)
        self._open_lock = threading.Lock()
        self._open: dict[Any, tuple[str, float]] = {}        # socket -> (address, hang up at)
        super().__init__(address, LanGuestHandler)

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)             # HTTPServer's own asks DNS for a name, which can take seconds
        self.server_name, self.server_port = "hypnodaw", self.server_address[1]

    def host_names(self) -> set[str]:
        """What a phone may call this computer: the address it listens on, and what the links say."""
        bound = str(self.server_address[0])
        own = {"127.0.0.1", "localhost"} if _is_this_computer(bound) else {bound} - {"0.0.0.0"}
        return own | self.bridge.lan_host_names()

    def process_request(self, request: Any, client_address: Any) -> None:
        who = str(client_address[0])
        with self._open_lock:
            full = (len(self._open) >= LAN_GUEST_MAX_CONNECTIONS
                    or sum(1 for addr, _ in self._open.values() if addr == who) >= LAN_GUEST_MAX_PER_ADDRESS)
            if not full:
                self._open[request] = (who, time.monotonic() + LAN_GUEST_IDLE_SEC)
        if full:
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:                                # no thread to spare: give the place back
            self._forget(request)
            raise

    def allow_until(self, request: Any, seconds: float) -> None:
        with self._open_lock:
            if request in self._open:
                self._open[request] = (self._open[request][0], time.monotonic() + seconds)

    def _forget(self, request: Any) -> None:
        with self._open_lock:
            self._open.pop(request, None)

    def shutdown_request(self, request: Any) -> None:
        self._forget(request)
        super().shutdown_request(request)

    def service_actions(self) -> None:
        """Several times a second: hang up on whoever is over their time, however slowly they keep sending."""
        self.hang_up(time.monotonic())

    def hang_up(self, now: float = math.inf) -> None:
        with self._open_lock:
            late = [sock for sock, (_, until) in self._open.items() if until <= now]
        for sock in late:
            try:
                sock.shutdown(socket.SHUT_RDWR)              # wakes its thread, which then closes it
            except OSError:
                pass

    def handle_error(self, request: Any, client_address: Any) -> None:
        log.debug("Studio Wi-Fi connection ended early", exc_info=True)


class LanGuestHandler(BaseHTTPRequestHandler):
    """One request (HTTP/1.0: one per connection). Everything not listed in `_answer` is 404."""

    server: LanGuestServer
    server_version = "HypnoDAW"
    sys_version = ""
    timeout = LAN_GUEST_IDLE_SEC

    def log_message(self, *args: Any) -> None:
        pass                                                 # the default prints every address to the terminal

    def do_GET(self) -> None:
        self._unread = 0
        try:
            self._answer()
        except BadInput as exc:
            self._reply(400, {"ok": False, "error": str(exc)})
        except OSError:
            self.close_connection = True                     # the phone went away
        except Exception:
            log.exception("Studio Wi-Fi request")
            self._reply(500, {"ok": False, "error": "Something went wrong on the studio computer."})

    do_POST = do_PATCH = do_DELETE = do_PUT = do_HEAD = do_OPTIONS = do_GET

    # -- checks ----------------------------------------------------------------

    def _from_our_page(self) -> bool:
        """The address must be the one this server listens on or one we handed out, so no website can point its own name
        at this computer (DNS rebinding), and a page from anywhere else can't send requests here."""
        host = (self.headers.get("Host") or "").strip().lower()
        if re.sub(r":\d{1,5}$", "", host) not in self.server.host_names():
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin.strip().lower() == f"http://{host}"

    def _length(self, limit: int, too_big: str) -> int | None:
        """The size the request says it has, or None once it was refused. Nothing is read here."""
        sizes = self.headers.get_all("Content-Length") or []
        self._unread = 1
        if self.headers.get("Transfer-Encoding") or len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,18}", sizes[0].strip()):
            self._reply(400, {"ok": False, "error": "The request must say how large it is."})
            return None
        size = int(sizes[0])
        if size > limit:
            self._reply(413, {"ok": False, "error": too_big})
            return None
        return size

    def _read(self, size: int) -> bytes | None:
        data = bytearray()
        while len(data) < size:
            part = self.rfile.read1(min(65536, size - len(data)))
            if not part:
                self._reply(400, {"ok": False, "error": "The request ended early."})
                return None
            data += part
        self._unread = 0
        return bytes(data)

    # -- the routes --------------------------------------------------------------

    def _answer(self) -> None:
        method = self.command
        path, _, query_text = self.path.partition("?")
        if method in ("POST", "PATCH", "PUT") or self.headers.get("Content-Length"):
            self._unread = 1
        if not self._from_our_page():
            return self._reply(403, {"ok": False, "error": "Open the link from the studio computer."})
        try:
            query = urllib.parse.parse_qs(query_text, max_num_fields=20)
        except ValueError:
            return self._reply(400, {"ok": False, "error": "That address can't be read."})

        if path in ("/daw/mobile.html", "/daw/mobile") or path.startswith("/daw/mobile/"):
            if method != "GET":
                return self._reply(*_NOT_HERE)
            from hypnomix.app import daw as DW               # its file list and its checks: plain names inside one folder
            return self._reply(*DW._mobile_get(path, query))

        m = _GUEST_RE.fullmatch(path)
        sid, sub, stem = (m[1], m[2] or m[3] or "", m[4]) if m else ("", "", None)
        if not m or method not in _GUEST_METHODS[sub]:
            return self._reply(*_NOT_HERE)
        bridge = self.server.bridge
        if not bridge.is_lan_session(sid):
            return self._reply(404, {"ok": False, "error": "Session not found."})
        hdrs = _headers(self.headers)
        hdrs.pop("x-host-token", None)                       # nobody is the host here, whatever they send
        who: dict[str, Any] = {"bridge": bridge, "headers": hdrs, "host_context": False,
                               "client_addr": str(self.client_address[0])}
        if stem is not None:
            code, res = resolve_stem_audio(sid, stem, hdrs.get("x-session-passcode", ""), host_context=False,
                                           client_addr=who["client_addr"], bridge=bridge)
            return self._reply(code, res) if code != 200 else self._send_audio(res["path"], res["contentType"])
        if method == "GET":
            return self._reply(*handle_get(path, query, **who))
        if method == "DELETE":
            return self._reply(*handle_note_change(path, {"id": _qval(query, "id"), "kind": _qval(query, "kind")},
                                                   delete=True, **who))
        if sub == "takes":
            return self._take(path, sid, hdrs, who)
        body = self._json_body()
        if body is None:
            return None
        if method == "PATCH":
            return self._reply(*handle_note_change(path, body, **who))
        return self._reply(*handle_post(path, body, **who))

    def _json_body(self) -> dict[str, Any] | None:
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return self._reply(415, {"ok": False, "error": "Send this as JSON."})
        size = self._length(MAX_GUEST_JSON_BYTES, "That is too long to send.")
        raw = self._read(size) if size is not None else None
        if raw is None:
            return None
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            return self._reply(400, {"ok": False, "error": "The request could not be read."})
        return body

    def _take(self, path: str, sid: str, hdrs: dict[str, str], who: dict[str, Any]) -> None:
        """A recording. The passcode, the type and the size are checked before a byte of it is read."""
        refusal = who["bridge"]._authorize(sid, hdrs.get("x-session-passcode", ""), host=False, client=who["client_addr"])
        if refusal:
            return self._reply(*refusal)
        if hdrs.get("content-type", "").split(";")[0].strip().lower() not in _WAV_TYPES:
            return self._reply(415, {"ok": False, "error": "A take must be a WAV audio file."})
        size = self._length(MAX_TAKE_BYTES, f"This take is too large (the limit is {MAX_TAKE_BYTES // (1024 * 1024)} MB).")
        if size is None:
            return None
        if not self.server.take_slots.acquire(blocking=False):
            return self._reply(503, {"ok": False, "error": "Other takes are arriving. Try again in a moment.", "retryAfterSec": 5})
        try:
            self.server.allow_until(self.connection, LAN_GUEST_TRANSFER_SEC)
            raw = self._read(size)
            if raw is not None:
                self._reply(*handle_post(path, raw, **who))
        finally:
            self.server.take_slots.release()

    # -- answers -------------------------------------------------------------------

    def _head(self, code: int, ctype: str, size: int, extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        headers = {"Content-Type": ctype, "Content-Length": str(size), "Cache-Control": "no-store", **_GUEST_HEADERS, **(extra or {})}
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()

    def _reply(self, code: int, body: Any, ctype: str = "application/json; charset=utf-8",
               extra: dict[str, str] | None = None) -> None:
        if not isinstance(body, bytes):
            wait = body.get("retryAfterSec") if isinstance(body, dict) else None
            if wait:
                extra = {**(extra or {}), "Retry-After": str(wait)}
            body = json.dumps(body, allow_nan=False).encode("utf-8")
        self.close_connection = True
        try:
            self._head(code, ctype, len(body), extra)
            if self.command != "HEAD":
                self.wfile.write(body)
            if self._unread:
                self._let_it_arrive()
        except OSError:
            pass                                             # the phone went away

    def _let_it_arrive(self) -> None:
        """A refusal sent while the phone is still uploading is lost if we hang up at once: take in a little more first."""
        self.connection.shutdown(socket.SHUT_WR)
        self.connection.settimeout(0.25)
        until = time.monotonic() + 1.0
        while time.monotonic() < until and self.connection.recv(65536):
            pass

    def _send_audio(self, path: Path, ctype: str) -> None:
        """A stem, whole or in part (Range), sent from the disk piece by piece: they can be large."""
        from hypnomix.app import daw as DW
        try:
            fh = open(path, "rb")
        except OSError:
            return self._reply(404, {"ok": False, "error": "That stem is not available."})
        with fh:
            size = os.fstat(fh.fileno()).st_size
            part = DW._byte_range(size, self.headers)
            if part == "bad":
                return self._reply(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
            extra = {"Accept-Ranges": "bytes"}
            start, end = part or (0, size - 1)
            if part:
                extra["Content-Range"] = f"bytes {start}-{end}/{size}"
            self.server.allow_until(self.connection, LAN_GUEST_TRANSFER_SEC)
            self.close_connection = True
            self._head(206 if part else 200, ctype, end - start + 1, extra)
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                data = fh.read(min(262_144, left))
                if not data:
                    break
                self.wfile.write(data)
                left -= len(data)


def handle_note_change(
    path: str,
    body: dict[str, Any],
    *,
    delete: bool = False,
    bridge: CollabBridgeManager | None = None,
    headers: Any = None,
    host_context: bool = False,
    client_addr: str = "",
) -> Reply:
    """PATCH or DELETE .../sessions/<id>/comments: `body` names the `id` and, for a marker, `kind`: "marker"."""
    m = _SESSION_POST_RE.fullmatch(path)
    if not m or m[2] != "comments":
        return 404, {"ok": False, "error": "Unknown collab address."}
    mgr, hdrs = bridge or get_bridge(), _headers(headers)
    host = host_context or mgr.is_host_token(m[1], hdrs.get("x-host-token", ""))
    try:
        return mgr.change_comment(
            m[1], clean_text(body.get("id"), 32), delete=delete, marker=body.get("kind") == "marker", body=body,
            passcode=hdrs.get("x-session-passcode") or str(body.get("passcode") or ""), host=host, client=client_addr,
            owner=_owner_hash(hdrs.get("x-client-token", "")))
    except BadInput as exc:
        return 400, {"ok": False, "error": str(exc)}
    except OSError:
        log.exception("collab request")
        return 500, {"ok": False, "error": "The studio computer could not save this. Check its free disk space."}
