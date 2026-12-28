#!/usr/bin/env python3
"""Targeted-subtree Python client for Julien Bayle's LiveOSCQuery (MIT).

LiveOSCQuery runs inside Ableton Live 12.1+ as a MIDI Remote Script on:
  - HTTP / WebSocket: port 7120  (default)
  - OSC over UDP:     port 7121  (default, discovered via ?HOST_INFO)

It coexists cleanly with AbletonOSC (UDP 11000/11001) with zero port conflicts.

Design invariant (269 MB tree safety):
  A large Live set with many Max for Live devices can expose >1M OSC addresses
  (~269 MB JSON) at "/". This client NEVER fetches the root tree "/" unless
  ``allow_root=True`` is explicitly passed, and enforces a strict byte cap
  (default 2 MiB) on every HTTP response.
"""
from __future__ import annotations

import json
import socket
import struct
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 7120
DEFAULT_OSC_PORT = 7121
DEFAULT_TIMEOUT = 10.0
DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB safety cap against giant M4L trees


class OSCQueryError(RuntimeError):
    """Raised on LiveOSCQuery connection, protocol, or safety-guard failures."""


class RootTreeGuardError(OSCQueryError):
    """Raised when a caller attempts to fetch the full root '/' tree unguarded."""


class ResponseTooLargeError(OSCQueryError):
    """Raised when an OSCQuery HTTP response exceeds max_bytes."""


def _pad4(data: bytes) -> bytes:
    rem = len(data) % 4
    return data + (b"\x00" * (4 - rem)) if rem else data + b"\x00\x00\x00\x00"


def encode_osc_message(address: str, *args: Any) -> bytes:
    """Encode an OSC 1.0 message (address + type tags + big-endian arguments)."""
    if not address.startswith("/"):
        raise ValueError(f"OSC address must start with '/': {address!r}")
    addr_bytes = _pad4(address.encode("utf-8"))
    tags = [","]
    payload = bytearray()
    for arg in args:
        if isinstance(arg, bool):
            tags.append("T" if arg else "F")
        elif isinstance(arg, int):
            tags.append("i")
            payload.extend(struct.pack(">i", arg))
        elif isinstance(arg, float):
            tags.append("f")
            payload.extend(struct.pack(">f", arg))
        elif isinstance(arg, str):
            tags.append("s")
            payload.extend(_pad4(arg.encode("utf-8")))
        else:
            raise TypeError(f"Unsupported OSC argument type: {type(arg).__name__}")
    tag_bytes = _pad4("".join(tags).encode("ascii"))
    return addr_bytes + tag_bytes + bytes(payload)


def _normalize_address(address: str) -> str:
    if not address:
        return "/"
    addr = address.strip()
    if not addr.startswith("/"):
        addr = "/" + addr
    if len(addr) > 1 and addr.endswith("/"):
        addr = addr.rstrip("/")
    return addr


class LiveOSCQuery:
    """Targeted-subtree client for Ableton Live via LiveOSCQuery."""

    transport = "oscquery"

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        http_port: int = DEFAULT_HTTP_PORT,
        osc_port: int | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        self.host = host
        self.http_port = int(http_port)
        self._osc_port: int | None = int(osc_port) if osc_port is not None else None
        self.timeout = float(timeout)
        self.max_bytes = int(max_bytes)
        self._host_info_cache: dict[str, Any] | None = None
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.http_port}"

    def _http_get_json(self, path_and_query: str) -> dict[str, Any]:
        url = f"{self.base_url}{path_and_query}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read(self.max_bytes + 1)
        except urllib.error.HTTPError as exc:
            raise OSCQueryError(f"HTTP {exc.code} for {url}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise OSCQueryError(f"Cannot reach LiveOSCQuery at {url}: {exc}") from exc

        if len(raw) > self.max_bytes:
            raise ResponseTooLargeError(
                f"Response for {path_and_query} exceeded max_bytes ({self.max_bytes}). "
                "Query a narrower subtree (e.g. a single track or device)."
            )
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OSCQueryError(f"Invalid JSON from {url}: {exc}") from exc

    def host_info(self, refresh: bool = False) -> dict[str, Any]:
        """Fetch /?HOST_INFO and cache the advertised OSC_PORT."""
        if self._host_info_cache is not None and not refresh:
            return dict(self._host_info_cache)
        info = self._http_get_json("/?HOST_INFO")
        self._host_info_cache = info
        if self._osc_port is None and isinstance(info.get("OSC_PORT"), int):
            self._osc_port = info["OSC_PORT"]
        return dict(info)

    def osc_port(self) -> int:
        if self._osc_port is not None:
            return self._osc_port
        try:
            info = self.host_info()
            port = info.get("OSC_PORT")
            if isinstance(port, int):
                self._osc_port = port
                return port
        except OSCQueryError:
            pass
        return DEFAULT_OSC_PORT

    def is_available(self) -> bool:
        try:
            info = self.host_info(refresh=True)
            return bool(info.get("NAME"))
        except OSCQueryError:
            return False

    def ping(self) -> bool:
        return self.is_available()

    def close(self) -> None:
        return None

    def get_node(self, address: str, *, allow_root: bool = False) -> dict[str, Any]:
        """Fetch a targeted OSCQuery subtree node (refuses '/' unless allow_root=True)."""
        addr = _normalize_address(address)
        if addr == "/" and not allow_root:
            raise RootTreeGuardError(
                "Refusing to fetch full root '/' tree (can be >250 MB on large M4L sets). "
                "Query a targeted subtree like '/live/tracks/0/devices' or pass allow_root=True."
            )
        quoted = urllib.parse.quote(addr, safe="/")
        return self._http_get_json(quoted)

    def get_value(self, address: str, default: Any = None) -> Any:
        """Read a single OSCQuery VALUE (returns first element if 1-element list)."""
        addr = _normalize_address(address)
        quoted = urllib.parse.quote(addr, safe="/")
        try:
            data = self._http_get_json(f"{quoted}?VALUE")
        except OSCQueryError:
            return default
        val = data.get("VALUE")
        if isinstance(val, list):
            if len(val) == 1:
                return val[0]
            return val
        return default if val is None else val

    def set_value(self, address: str, *values: Any) -> None:
        """Send an OSC write packet over UDP to LiveOSCQuery's OSC_PORT."""
        addr = _normalize_address(address)
        packet = encode_osc_message(addr, *values)
        port = self.osc_port()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.sendto(packet, (self.host, port))

    # --- High-level Ableton Live helpers (targeted queries only) ---

    def get_tempo(self) -> float | None:
        val = self.get_value("/live/tempo")
        return float(val) if isinstance(val, (int, float)) else None

    def tempo(self) -> float:
        bpm = self.get_tempo()
        if bpm is None:
            raise OSCQueryError("LiveOSCQuery did not return a tempo at /live/tempo")
        return bpm

    def set_tempo(self, bpm: float) -> None:
        self.set_value("/live/tempo", float(bpm))

    def play(self) -> None:
        self.set_value("/live/song/start_playing", 1)

    def stop(self) -> None:
        self.set_value("/live/song/stop_playing", 1)

    def list_tracks(self, max_tracks: int = 256) -> list[dict[str, Any]]:
        """Read mixer tracks via single GET /tracks (fast, mixer-only, never fetches '/')."""
        try:
            node = self.get_node("/tracks")
            contents = node.get("CONTENTS") or {}
            tracks: list[dict[str, Any]] = []
            for key, sub in sorted(
                ((k, v) for k, v in contents.items() if k.isdigit() and isinstance(v, dict)),
                key=lambda kv: int(kv[0]),
            ):
                idx_1 = int(key)
                if idx_1 > max_tracks:
                    break
                sc = sub.get("CONTENTS") or {}

                def _first(field: str) -> Any:
                    v = (sc.get(field) or {}).get("VALUE")
                    return v[0] if isinstance(v, list) and v else v

                tracks.append(
                    {
                        "index": idx_1 - 1,  # 0-based LOM index
                        "number": idx_1,     # 1-based /tracks/<n> index
                        "name": str(_first("name") or sub.get("DESCRIPTION") or f"Track {idx_1}"),
                        "volume_db": _first("volume"),
                        "mute": _first("mute"),
                        "solo": _first("solo"),
                    }
                )
            if tracks:
                return tracks
        except OSCQueryError:
            pass

        tracks = []
        for idx_1 in range(1, max_tracks + 1):
            name = self.get_value(f"/tracks/{idx_1}/name")
            if name is None:
                break
            tracks.append(
                {
                    "index": idx_1 - 1,
                    "number": idx_1,
                    "name": str(name),
                    "volume_db": self.get_value(f"/tracks/{idx_1}/volume"),
                    "mute": self.get_value(f"/tracks/{idx_1}/mute"),
                    "solo": self.get_value(f"/tracks/{idx_1}/solo"),
                }
            )
        return tracks

    def tracks(self, refresh: bool = False) -> list[tuple[int, str]]:
        """Compatibility helper matching Live.tracks() -> [(index, name), ...]."""
        return [(int(t["index"]), str(t["name"])) for t in self.list_tracks()]

    def find_track(self, query: int | str) -> dict[str, Any]:
        """Resolve a track by 0-based index, 1-based string/number, or case-insensitive prefix."""
        tracks = self.list_tracks()
        if isinstance(query, int):
            if 0 <= query < len(tracks):
                return tracks[query]
            raise KeyError(f"Track index {query} out of range (0..{len(tracks) - 1})")
        q = str(query).strip()
        if q.isdigit():
            num = int(q)
            if 0 <= num < len(tracks):
                return tracks[num]
        ql = q.lower()
        exact = [t for t in tracks if t["name"].lower() == ql]
        if len(exact) == 1:
            return exact[0]
        prefix = [t for t in tracks if t["name"].lower().startswith(ql)]
        if len(prefix) == 1:
            return prefix[0]
        if len(prefix) > 1:
            names = ", ".join(t["name"] for t in prefix)
            raise KeyError(f"Ambiguous track prefix {query!r}: matches {names}")
        raise KeyError(f"Track not found: {query!r}")

    def set_track_volume_db(self, track: int | str, db: float) -> dict[str, Any]:
        t = self.find_track(track)
        self.set_value(f"/tracks/{t['number']}/volume", float(db))
        return t

    def set_track_mute(self, track: int | str, muted: bool) -> dict[str, Any]:
        t = self.find_track(track)
        self.set_value(f"/tracks/{t['number']}/mute", 1 if muted else 0)
        return t

    def set_track_solo(self, track: int | str, soloed: bool) -> dict[str, Any]:
        t = self.find_track(track)
        self.set_value(f"/tracks/{t['number']}/solo", 1 if soloed else 0)
        return t

    def get_track_devices(self, track: int | str) -> list[dict[str, Any]]:
        """Targeted subtree query for a single track's devices (empty list if 404)."""
        t = self.find_track(track)
        try:
            node = self.get_node(f"/live/tracks/{t['index']}/devices")
        except OSCQueryError as exc:
            if "HTTP 404" in str(exc):
                return []
            raise
        contents = node.get("CONTENTS") or {}
        devices: list[dict[str, Any]] = []
        for key, sub in sorted(contents.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else kv[0]):
            if not isinstance(sub, dict):
                continue
            sub_contents = sub.get("CONTENTS") or {}
            name_node = sub_contents.get("name") or {}
            name_val = name_node.get("VALUE")
            dev_name = name_val[0] if isinstance(name_val, list) and name_val else sub.get("DESCRIPTION", key)
            devices.append(
                {
                    "index": int(key) if key.isdigit() else key,
                    "name": str(dev_name),
                    "full_path": sub.get("FULL_PATH", f"/live/tracks/{t['index']}/devices/{key}"),
                }
            )
        return devices

    def get_device_params(self, track: int | str, device_index: int) -> list[dict[str, Any]]:
        """Targeted subtree query for a single device's parameters."""
        t = self.find_track(track)
        node = self.get_node(f"/live/tracks/{t['index']}/devices/{int(device_index)}/parameters")
        contents = node.get("CONTENTS") or {}
        params: list[dict[str, Any]] = []
        for key, sub in sorted(contents.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else kv[0]):
            if not isinstance(sub, dict):
                continue
            sub_contents = sub.get("CONTENTS") or {}
            val_node = sub_contents.get("value") or sub
            name_node = sub_contents.get("name") or {}
            nval = name_node.get("VALUE")
            vval = val_node.get("VALUE")
            rng = val_node.get("RANGE") or []
            params.append(
                {
                    "index": int(key) if key.isdigit() else key,
                    "name": str(nval[0] if isinstance(nval, list) and nval else sub.get("DESCRIPTION", key)),
                    "value": vval[0] if isinstance(vval, list) and vval else vval,
                    "range": rng[0] if isinstance(rng, list) and rng else None,
                    "full_path": val_node.get(
                        "FULL_PATH",
                        f"/live/tracks/{t['index']}/devices/{int(device_index)}/parameters/{key}/value",
                    ),
                }
            )
        return params

    def snapshot(self) -> dict[str, Any]:
        """Lightweight mixer-only snapshot (never fetches the full device tree)."""
        return {
            "host": self.host,
            "http_port": self.http_port,
            "osc_port": self.osc_port(),
            "tempo": self.get_tempo(),
            "tracks": self.list_tracks(),
        }


def detect_live_transport(
    host: str = DEFAULT_HOST,
    oscquery_port: int = DEFAULT_HTTP_PORT,
    timeout: float = 0.4,
) -> str:
    """Return 'oscquery' if LiveOSCQuery is answering on oscquery_port, else 'abletonosc'."""
    client = LiveOSCQuery(host=host, http_port=oscquery_port, timeout=timeout)
    return "oscquery" if client.is_available() else "abletonosc"
