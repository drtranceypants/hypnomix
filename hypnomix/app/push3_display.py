"""Ableton Push 3 (and Push 2) 960x160 RGB565 USB bulk-transfer display driver.

Implements the official Ableton Push 2/3 display interface specification:
  - USB Vendor ID  : 0x2982 (Ableton AG)
  - USB Product ID : 0x1969 (Ableton Push 3 Controller Mode — primary target)
                     0x1967 (Ableton Push 2 — compatible bonus sharing the exact protocol)
  - Interface 0    : Vendor-specific display interface, Bulk OUT endpoint 0x01
  - Resolution     : 960 x 160 pixels, 16-bit BGR565 little-endian
                     [b4 b3 b2 b1 b0 g5 g4 g3 g2 g1 g0 r4 r3 r2 r1 r0]
  - Line stride    : 2048 bytes (960 * 2 = 1920 pixel bytes + 128 filler bytes)
  - Frame payload  : 160 * 2048 = 327,680 bytes
  - Frame header   : 16 bytes (0xFF 0xCC 0xAA 0x88 + 12 zero bytes) sent first
  - Signal shaping : Each 32-bit little-endian word in the 327,680-byte payload
                     is XORed with 0xFFE7F3E7 (bytes [0xE7, 0xF3, 0xE7, 0xFF]).

Hardware transport uses a zero-external-Python-dependency ctypes wrapper around
libusb-1.0 (with optional pyusb fallback), automatic USB hot-plug reconnect,
30-60 fps dirty-frame rate limiting, and graceful virtual-mode fallback when no
hardware is connected.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import hashlib
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import numpy as np

# ── Push 3 / Push 2 USB & Display Protocol Constants ───────────────────────────

ABLETON_VENDOR_ID = 0x2982
PUSH3_PRODUCT_ID = 0x1969
PUSH2_PRODUCT_ID = 0x1967

# Priority order: Push 3 first, Push 2 as compatible fallback
SUPPORTED_PRODUCTS: Tuple[Tuple[int, str], ...] = (
    (PUSH3_PRODUCT_ID, "Ableton Push 3"),
    (PUSH2_PRODUCT_ID, "Ableton Push 2"),
)

DISPLAY_INTERFACE = 0
DISPLAY_BULK_OUT_EP = 0x01
DISPLAY_USB_TIMEOUT_MS = 1000

DISPLAY_WIDTH = 960
DISPLAY_HEIGHT = 160
PIXEL_BYTES_PER_LINE = DISPLAY_WIDTH * 2       # 1920 bytes
LINE_STRIDE_BYTES = 2048                       # 1920 + 128 padding bytes
LINE_PADDING_BYTES = LINE_STRIDE_BYTES - PIXEL_BYTES_PER_LINE  # 128 bytes
FRAME_PAYLOAD_BYTES = DISPLAY_HEIGHT * LINE_STRIDE_BYTES       # 327,680 bytes

FRAME_HEADER = bytes([
    0xFF, 0xCC, 0xAA, 0x88,
    0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00,
])
assert len(FRAME_HEADER) == 16

SIGNAL_SHAPING_XOR_U32 = np.uint32(0xFFE7F3E7)
# Repeating 4-byte pattern for 0xFFE7F3E7 in little-endian: E7 F3 E7 FF
SIGNAL_SHAPING_XOR_BYTES = bytes([0xE7, 0xF3, 0xE7, 0xFF])

# Precomputed XOR line mask (512 uint32 words = 2048 bytes) for fast broadcasting
_LINE_XOR_MASK_U32 = np.full(LINE_STRIDE_BYTES // 4, SIGNAL_SHAPING_XOR_U32, dtype="<u4")
_FRAME_XOR_MASK_U32 = np.full(FRAME_PAYLOAD_BYTES // 4, SIGNAL_SHAPING_XOR_U32, dtype="<u4")


# ── RGB565 / Push Framebuffer Encoding & Decoding ────────────────────────────

def pack_bgr565(rgb: np.ndarray) -> np.ndarray:
    """Pack an (H, W, 3) uint8 RGB array into (H, W) little-endian uint16 BGR565.

    Push 2/3 bit layout per pixel (16-bit LE):
      bits 15..11 = B[7:3]
      bits 10..5  = G[7:2]
      bits  4..0  = R[7:3]
    """
    arr = np.asarray(rgb)
    if arr.ndim != 3 or arr.shape[2] not in (3, 4):
        raise ValueError(f"Expected (H, W, 3|4) RGB/RGBA array, got shape {arr.shape}")
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    r = arr[:, :, 0].astype(np.uint16)
    g = arr[:, :, 1].astype(np.uint16)
    b = arr[:, :, 2].astype(np.uint16)
    packed = ((b & 0xF8) << 8) | ((g & 0xFC) << 3) | (r >> 3)
    return packed.astype("<u2", copy=False)


def unpack_bgr565(packed_u16: np.ndarray) -> np.ndarray:
    """Unpack (H, W) uint16 BGR565 back to (H, W, 3) uint8 RGB (with bit replication)."""
    p = np.asarray(packed_u16, dtype="<u2")
    r5 = (p & 0x001F).astype(np.uint8)
    g6 = ((p >> 5) & 0x003F).astype(np.uint8)
    b5 = ((p >> 11) & 0x001F).astype(np.uint8)
    r = (r5 << 3) | (r5 >> 2)
    g = (g6 << 2) | (g6 >> 4)
    b = (b5 << 3) | (b5 >> 2)
    return np.stack([r, g, b], axis=-1)


def encode_rgb_to_push_frame(
    rgb: np.ndarray,
    *,
    include_header: bool = False,
) -> bytes:
    """Encode a 960x160 RGB/RGBA uint8 image into a Push 2/3 wire-ready frame buffer.

    Layout:
      - 160 lines x 2048 bytes = 327,680 bytes
      - First 1920 bytes of each line = 960 BGR565 LE pixels
      - Remaining 128 bytes of each line = zero filler
      - Entire 327,680-byte payload XORed in 32-bit LE words with 0xFFE7F3E7
      - If include_header=True, prefixes the 16-byte Push frame header (327,696 bytes)
    """
    arr = np.asarray(rgb)
    if arr.ndim != 3 or arr.shape[0] != DISPLAY_HEIGHT or arr.shape[1] != DISPLAY_WIDTH:
        raise ValueError(
            f"Push display requires ({DISPLAY_HEIGHT}, {DISPLAY_WIDTH}, 3|4), got {arr.shape}"
        )
    pixels_u16 = pack_bgr565(arr)
    # Allocate zero-padded (160, 1024) uint16 buffer = 160 * 2048 bytes
    stride_u16 = np.zeros((DISPLAY_HEIGHT, LINE_STRIDE_BYTES // 2), dtype="<u2")
    stride_u16[:, :DISPLAY_WIDTH] = pixels_u16
    # View as uint32 words and XOR with 0xFFE7F3E7
    words_u32 = stride_u16.view("<u4").reshape(-1)
    shaped = np.bitwise_xor(words_u32, _FRAME_XOR_MASK_U32)
    payload = shaped.tobytes()
    return (FRAME_HEADER + payload) if include_header else payload


def encode_bgr565_to_push_frame(
    bgr565_u16: np.ndarray,
    *,
    include_header: bool = False,
) -> bytes:
    """Encode an already-packed (160, 960) uint16 BGR565 array into a Push 2/3 frame."""
    p = np.asarray(bgr565_u16, dtype="<u2")
    if p.shape != (DISPLAY_HEIGHT, DISPLAY_WIDTH):
        raise ValueError(f"Expected ({DISPLAY_HEIGHT}, {DISPLAY_WIDTH}) uint16, got {p.shape}")
    stride_u16 = np.zeros((DISPLAY_HEIGHT, LINE_STRIDE_BYTES // 2), dtype="<u2")
    stride_u16[:, :DISPLAY_WIDTH] = p
    words_u32 = stride_u16.view("<u4").reshape(-1)
    shaped = np.bitwise_xor(words_u32, _FRAME_XOR_MASK_U32)
    payload = shaped.tobytes()
    return (FRAME_HEADER + payload) if include_header else payload


def decode_push_frame_to_rgb(frame_bytes: bytes) -> np.ndarray:
    """Decode a Push 2/3 wire frame (327,680 payload or 327,696 header+payload) back to RGB uint8."""
    raw = bytes(frame_bytes)
    if len(raw) == len(FRAME_HEADER) + FRAME_PAYLOAD_BYTES:
        if raw[:len(FRAME_HEADER)] != FRAME_HEADER:
            raise ValueError("Invalid Push 2/3 16-byte frame header")
        raw = raw[len(FRAME_HEADER):]
    elif len(raw) != FRAME_PAYLOAD_BYTES:
        raise ValueError(
            f"Expected {FRAME_PAYLOAD_BYTES} or {len(FRAME_HEADER) + FRAME_PAYLOAD_BYTES} bytes, got {len(raw)}"
        )
    words_u32 = np.frombuffer(raw, dtype="<u4")
    unshaped = np.bitwise_xor(words_u32, _FRAME_XOR_MASK_U32)
    stride_u16 = unshaped.view("<u2").reshape((DISPLAY_HEIGHT, LINE_STRIDE_BYTES // 2))
    pixels_u16 = stride_u16[:, :DISPLAY_WIDTH]
    return unpack_bgr565(pixels_u16)


def frame_digest(payload: bytes) -> bytes:
    """Fast 16-byte dirty-frame fingerprint for deduplicating identical frames."""
    return hashlib.blake2b(payload, digest_size=16).digest()


# ── libusb-1.0 ctypes Backend (zero third-party Python dependencies) ─────────

class _LibusbDeviceDescriptor(ctypes.Structure):
    _fields_ = [
        ("bLength", ctypes.c_uint8),
        ("bDescriptorType", ctypes.c_uint8),
        ("bcdUSB", ctypes.c_uint16),
        ("bDeviceClass", ctypes.c_uint8),
        ("bDeviceSubClass", ctypes.c_uint8),
        ("bDeviceProtocol", ctypes.c_uint8),
        ("bMaxPacketSize0", ctypes.c_uint8),
        ("idVendor", ctypes.c_uint16),
        ("idProduct", ctypes.c_uint16),
        ("bcdDevice", ctypes.c_uint16),
        ("iManufacturer", ctypes.c_uint8),
        ("iProduct", ctypes.c_uint8),
        ("iSerialNumber", ctypes.c_uint8),
        ("bNumConfigurations", ctypes.c_uint8),
    ]


def _load_libusb() -> Optional[ctypes.CDLL]:
    """Locate and load libusb-1.0 shared library across macOS / Linux / Windows."""
    candidates: List[str] = []
    if sys.platform == "darwin":
        candidates.extend([
            "/opt/homebrew/lib/libusb-1.0.dylib",
            "/usr/local/lib/libusb-1.0.dylib",
            "/opt/local/lib/libusb-1.0.dylib",
        ])
    elif sys.platform.startswith("linux"):
        candidates.extend([
            "libusb-1.0.so.0",
            "libusb-1.0.so",
            "/usr/lib/x86_64-linux-gnu/libusb-1.0.so.0",
            "/usr/lib/aarch64-linux-gnu/libusb-1.0.so.0",
        ])
    elif sys.platform == "win32":
        candidates.extend(["libusb-1.0.dll"])

    found = ctypes.util.find_library("usb-1.0")
    if found:
        candidates.append(found)

    for path in candidates:
        if not path:
            continue
        if os.path.isabs(path) and not os.path.exists(path):
            continue
        try:
            lib = ctypes.CDLL(path)
            lib.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
            lib.libusb_init.restype = ctypes.c_int
            lib.libusb_exit.argtypes = [ctypes.c_void_p]
            lib.libusb_exit.restype = None
            lib.libusb_get_device_list.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))]
            lib.libusb_get_device_list.restype = ctypes.c_ssize_t
            lib.libusb_free_device_list.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
            lib.libusb_free_device_list.restype = None
            lib.libusb_get_device_descriptor.argtypes = [ctypes.c_void_p, ctypes.POINTER(_LibusbDeviceDescriptor)]
            lib.libusb_get_device_descriptor.restype = ctypes.c_int
            lib.libusb_open.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            lib.libusb_open.restype = ctypes.c_int
            lib.libusb_close.argtypes = [ctypes.c_void_p]
            lib.libusb_close.restype = None
            lib.libusb_claim_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.libusb_claim_interface.restype = ctypes.c_int
            lib.libusb_release_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.libusb_release_interface.restype = ctypes.c_int
            lib.libusb_bulk_transfer.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint8,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.POINTER(ctypes.c_int),
                ctypes.c_uint,
            ]
            lib.libusb_bulk_transfer.restype = ctypes.c_int
            return lib
        except (OSError, AttributeError):
            continue
    return None


@dataclass
class UsbDeviceInfo:
    vendor_id: int
    product_id: int
    model: str
    backend: str


class UsbBulkTransport:
    """Abstract USB bulk transport so tests can inject a mock hardware sink."""

    def probe_devices(self) -> List[UsbDeviceInfo]:
        return []

    def open(self) -> Optional[UsbDeviceInfo]:
        return None

    def close(self) -> None:
        pass

    def write_bulk(self, data: bytes, timeout_ms: int = DISPLAY_USB_TIMEOUT_MS) -> int:
        raise NotImplementedError

    @property
    def is_open(self) -> bool:
        return False


class LibusbDisplayTransport(UsbBulkTransport):
    """Real USB bulk transport over libusb-1.0 ctypes (with pyusb fallback)."""

    def __init__(self) -> None:
        self._lib = _load_libusb()
        self._ctx: Optional[ctypes.c_void_p] = None
        self._handle: Optional[ctypes.c_void_p] = None
        self._pyusb_dev = None
        self._info: Optional[UsbDeviceInfo] = None
        if self._lib is not None:
            ctx = ctypes.c_void_p()
            if self._lib.libusb_init(ctypes.byref(ctx)) == 0:
                self._ctx = ctx

    @property
    def backend_name(self) -> str:
        if self._lib is not None and self._ctx is not None:
            return "libusb-1.0"
        try:
            import usb.core  # noqa: F401
            return "pyusb"
        except Exception:
            return "virtual"

    @property
    def is_open(self) -> bool:
        return self._handle is not None or self._pyusb_dev is not None

    def probe_devices(self) -> List[UsbDeviceInfo]:
        found: List[UsbDeviceInfo] = []
        if self._lib is not None and self._ctx is not None:
            dev_list = ctypes.POINTER(ctypes.c_void_p)()
            count = self._lib.libusb_get_device_list(self._ctx, ctypes.byref(dev_list))
            if count > 0:
                try:
                    for i in range(count):
                        desc = _LibusbDeviceDescriptor()
                        if self._lib.libusb_get_device_descriptor(dev_list[i], ctypes.byref(desc)) != 0:
                            continue
                        if desc.idVendor != ABLETON_VENDOR_ID:
                            continue
                        for pid, label in SUPPORTED_PRODUCTS:
                            if desc.idProduct == pid:
                                found.append(UsbDeviceInfo(
                                    vendor_id=desc.idVendor,
                                    product_id=desc.idProduct,
                                    model=label,
                                    backend="libusb-1.0",
                                ))
                finally:
                    self._lib.libusb_free_device_list(dev_list, 1)
            # Order Push 3 ahead of Push 2
            found.sort(key=lambda d: 0 if d.product_id == PUSH3_PRODUCT_ID else 1)
            return found

        # Optional pyusb fallback
        try:
            import usb.core  # type: ignore
            for pid, label in SUPPORTED_PRODUCTS:
                dev = usb.core.find(idVendor=ABLETON_VENDOR_ID, idProduct=pid)
                if dev is not None:
                    found.append(UsbDeviceInfo(
                        vendor_id=ABLETON_VENDOR_ID,
                        product_id=pid,
                        model=label,
                        backend="pyusb",
                    ))
        except Exception:
            pass
        return found

    def open(self) -> Optional[UsbDeviceInfo]:
        self.close()
        if self._lib is not None and self._ctx is not None:
            dev_list = ctypes.POINTER(ctypes.c_void_p)()
            count = self._lib.libusb_get_device_list(self._ctx, ctypes.byref(dev_list))
            if count <= 0:
                return None
            try:
                # Match Push 3 first, then Push 2
                for target_pid, label in SUPPORTED_PRODUCTS:
                    for i in range(count):
                        desc = _LibusbDeviceDescriptor()
                        if self._lib.libusb_get_device_descriptor(dev_list[i], ctypes.byref(desc)) != 0:
                            continue
                        if desc.idVendor == ABLETON_VENDOR_ID and desc.idProduct == target_pid:
                            handle = ctypes.c_void_p()
                            rc = self._lib.libusb_open(dev_list[i], ctypes.byref(handle))
                            if rc != 0:
                                continue
                            claim_rc = self._lib.libusb_claim_interface(handle, DISPLAY_INTERFACE)
                            if claim_rc != 0:
                                self._lib.libusb_close(handle)
                                continue
                            self._handle = handle
                            self._info = UsbDeviceInfo(
                                vendor_id=desc.idVendor,
                                product_id=desc.idProduct,
                                model=label,
                                backend="libusb-1.0",
                            )
                            return self._info
            finally:
                self._lib.libusb_free_device_list(dev_list, 1)
            return None

        # Optional pyusb fallback
        try:
            import usb.core  # type: ignore
            import usb.util  # type: ignore
            for target_pid, label in SUPPORTED_PRODUCTS:
                dev = usb.core.find(idVendor=ABLETON_VENDOR_ID, idProduct=target_pid)
                if dev is not None:
                    try:
                        dev.set_configuration()
                    except Exception:
                        pass
                    usb.util.claim_interface(dev, DISPLAY_INTERFACE)
                    self._pyusb_dev = dev
                    self._info = UsbDeviceInfo(
                        vendor_id=ABLETON_VENDOR_ID,
                        product_id=target_pid,
                        model=label,
                        backend="pyusb",
                    )
                    return self._info
        except Exception:
            pass
        return None

    def write_bulk(self, data: bytes, timeout_ms: int = DISPLAY_USB_TIMEOUT_MS) -> int:
        if self._handle is not None and self._lib is not None:
            transferred = ctypes.c_int(0)
            rc = self._lib.libusb_bulk_transfer(
                self._handle,
                DISPLAY_BULK_OUT_EP,
                data,
                len(data),
                ctypes.byref(transferred),
                int(timeout_ms),
            )
            if rc != 0:
                raise OSError(f"libusb_bulk_transfer failed with code {rc}")
            if int(transferred.value) != len(data):
                raise OSError(f"short USB bulk transfer: {transferred.value}/{len(data)} bytes")
            return int(transferred.value)
        if self._pyusb_dev is not None:
            return int(self._pyusb_dev.write(DISPLAY_BULK_OUT_EP, data, timeout=int(timeout_ms)))
        raise OSError("Push USB display device is not open")

    def close(self) -> None:
        if self._handle is not None and self._lib is not None:
            try:
                self._lib.libusb_release_interface(self._handle, DISPLAY_INTERFACE)
            except Exception:
                pass
            try:
                self._lib.libusb_close(self._handle)
            except Exception:
                pass
            self._handle = None
        if self._pyusb_dev is not None:
            try:
                import usb.util  # type: ignore
                usb.util.release_interface(self._pyusb_dev, DISPLAY_INTERFACE)
            except Exception:
                pass
            self._pyusb_dev = None
        self._info = None

    def shutdown(self) -> None:
        self.close()
        if self._ctx is not None and self._lib is not None:
            try:
                self._lib.libusb_exit(self._ctx)
            except Exception:
                pass
            self._ctx = None


# ── Display Driver with Dirty-Frame Rate Limiting & Hot-Plug Reconnect ───────

@dataclass
class DisplayStats:
    connected: bool = False
    model: str = "Virtual 960x160 Mirror"
    backend: str = "virtual"
    vendor_id: Optional[int] = None
    product_id: Optional[int] = None
    target_fps: float = 60.0
    frames_encoded: int = 0
    frames_sent: int = 0
    frames_skipped_clean: int = 0
    usb_errors: int = 0
    last_error: str = ""
    last_push_ts: float = 0.0
    measured_fps: float = 0.0
    hotplug_scans: int = 0
    _fps_window: List[float] = field(default_factory=list, repr=False)

    def to_dict(self) -> dict:
        return {
            "connected": self.connected,
            "model": self.model,
            "backend": self.backend,
            "vendor_id": f"0x{self.vendor_id:04x}" if self.vendor_id else None,
            "product_id": f"0x{self.product_id:04x}" if self.product_id else None,
            "width": DISPLAY_WIDTH,
            "height": DISPLAY_HEIGHT,
            "target_fps": self.target_fps,
            "measured_fps": round(self.measured_fps, 1),
            "frames_encoded": self.frames_encoded,
            "frames_sent": self.frames_sent,
            "frames_skipped_clean": self.frames_skipped_clean,
            "usb_errors": self.usb_errors,
            "last_error": self.last_error,
            "hotplug_scans": self.hotplug_scans,
        }


class Push3DisplayDriver:
    """Thread-safe Push 3 / Push 2 960x160 display driver with dirty-frame push & hot-plug."""

    def __init__(
        self,
        transport: Optional[UsbBulkTransport] = None,
        target_fps: float = 60.0,
        hotplug_interval_s: float = 2.0,
        keepalive_interval_s: float = 0.5,
    ) -> None:
        self._transport = transport if transport is not None else LibusbDisplayTransport()
        self._target_fps = max(1.0, min(60.0, float(target_fps)))
        self._hotplug_interval_s = max(0.25, float(hotplug_interval_s))
        self._keepalive_interval_s = max(1.0 / 60.0, float(keepalive_interval_s))
        self._lock = threading.RLock()
        # Re-entrant: push_now() holds it when a failed write disconnects. connect()/disconnect() take it FIRST (then
        # _lock), the same order as push_now(), so the USB handle is never opened or closed under a running transfer.
        self._io_lock = threading.RLock()
        self._stats = DisplayStats(
            target_fps=self._target_fps,
            backend=getattr(self._transport, "backend_name", "custom"),
        )
        self._device_info: Optional[UsbDeviceInfo] = None
        self._latest_rgb: Optional[np.ndarray] = None
        self._latest_payload: Optional[bytes] = None
        self._last_sent_digest: Optional[bytes] = None
        self._pending_payload: Optional[bytes] = None
        self._pending_digest: Optional[bytes] = None
        self._stop_event = threading.Event()
        self._frame_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._last_hotplug_scan = 0.0
        self._on_status_change: Optional[Callable[[dict], None]] = None

    @property
    def stats(self) -> DisplayStats:
        with self._lock:
            return self._stats

    def status(self) -> dict:
        with self._lock:
            return self._stats.to_dict()

    def set_target_fps(self, fps: float) -> None:
        with self._lock:
            self._target_fps = max(1.0, min(60.0, float(fps)))
            self._stats.target_fps = self._target_fps

    def probe(self) -> List[dict]:
        """Scan USB bus for Push 3 / Push 2 hardware without disrupting active transfers."""
        with self._lock:
            self._stats.hotplug_scans += 1
            devices = self._transport.probe_devices()
            return [
                {
                    "vendor_id": f"0x{d.vendor_id:04x}",
                    "product_id": f"0x{d.product_id:04x}",
                    "model": d.model,
                    "backend": d.backend,
                }
                for d in devices
            ]

    def connect(self) -> bool:
        """Attempt to claim Push 3 (or Push 2) USB display interface 0."""
        with self._io_lock, self._lock:
            if self._transport.is_open and self._device_info is not None:
                return True
            self._stats.hotplug_scans += 1
            transport = self._transport
            info = transport.open()
            if info is not None:
                self._device_info = info
                self._stats.connected = True
                self._stats.model = info.model
                self._stats.backend = info.backend
                self._stats.vendor_id = info.vendor_id
                self._stats.product_id = info.product_id
                self._stats.last_error = ""
                self._last_sent_digest = None  # force fresh frame on reconnect
                if self._on_status_change:
                    try:
                        self._on_status_change(self._stats.to_dict())
                    except Exception:
                        pass
                return True
            self._device_info = None
            self._stats.connected = False
            self._stats.model = "Virtual 960x160 Mirror"
            self._stats.vendor_id = None
            self._stats.product_id = None
            return False

    def disconnect(self) -> None:
        # _io_lock first: closing the libusb handle while the display thread is inside libusb_bulk_transfer on it
        # (stop() from another thread, a request) would free it under a running transfer and crash the app natively.
        with self._io_lock, self._lock:
            self._transport.close()
            self._device_info = None
            self._stats.connected = False
            self._stats.model = "Virtual 960x160 Mirror"
            self._stats.vendor_id = None
            self._stats.product_id = None
            self._last_sent_digest = None

    def submit_rgb(self, rgb: np.ndarray, *, force: bool = False) -> bool:
        """Encode a 960x160 RGB/RGBA frame and queue it for dirty-frame USB push.

        Returns True if the frame differed from the last encoded/queued frame (dirty).
        """
        payload = encode_rgb_to_push_frame(rgb, include_header=False)
        return self.submit_encoded_payload(payload, rgb_cache=rgb, force=force)

    def submit_bgr565(self, bgr565_u16: np.ndarray, *, force: bool = False) -> bool:
        """Encode a (160, 960) BGR565 buffer and queue it for dirty-frame USB push."""
        payload = encode_bgr565_to_push_frame(bgr565_u16, include_header=False)
        return self.submit_encoded_payload(payload, force=force)

    def submit_encoded_payload(
        self,
        payload: bytes,
        *,
        rgb_cache: Optional[np.ndarray] = None,
        force: bool = False,
    ) -> bool:
        """Queue an already XOR-shaped 327,680-byte Push payload."""
        if len(payload) != FRAME_PAYLOAD_BYTES:
            raise ValueError(f"Expected {FRAME_PAYLOAD_BYTES} payload bytes, got {len(payload)}")
        digest = frame_digest(payload)
        with self._lock:
            self._stats.frames_encoded += 1
            if rgb_cache is not None:
                self._latest_rgb = np.asarray(rgb_cache, dtype=np.uint8)
            self._latest_payload = payload
            if not force and digest == self._last_sent_digest and digest == self._pending_digest:
                self._stats.frames_skipped_clean += 1
                return False
            self._pending_payload = payload
            self._pending_digest = digest
            self._frame_event.set()
            return True

    def push_now(self, *, force: bool = False) -> bool:
        """Synchronously send the latest dirty frame over USB if hardware is connected.

        Snapshots the pending payload under _lock and performs USB bulk I/O under _io_lock
        so incoming submit_bgr565/submit_rgb frames never stall behind an active USB write.
        """
        with self._io_lock:
            with self._lock:
                payload = self._pending_payload or self._latest_payload
                digest = self._pending_digest or (frame_digest(payload) if payload is not None else None)
                if payload is None:
                    return False
                if not force and digest == self._last_sent_digest:
                    self._stats.frames_skipped_clean += 1
                    self._pending_payload = None
                    return False
                if not self._transport.is_open:
                    self._last_sent_digest = digest
                    self._pending_payload = None
                    return False
                # Clear pending only if nothing newer arrives while USB bulk writes run
                sent_payload = payload
                sent_digest = digest
            try:
                # Standard Push 2/3 transfer: 16-byte header followed by 327,680-byte payload
                self._transport.write_bulk(FRAME_HEADER, DISPLAY_USB_TIMEOUT_MS)
                self._transport.write_bulk(sent_payload, DISPLAY_USB_TIMEOUT_MS)
                now = time.monotonic()
                with self._lock:
                    self._last_sent_digest = sent_digest
                    if self._pending_digest == sent_digest:
                        self._pending_payload = None
                    self._stats.frames_sent += 1
                    self._stats.last_push_ts = now
                    self._stats._fps_window.append(now)
                    cutoff = now - 1.0
                    self._stats._fps_window = [t for t in self._stats._fps_window if t >= cutoff]
                    self._stats.measured_fps = float(len(self._stats._fps_window))
                    self._stats.last_error = ""
                return True
            except Exception as exc:
                with self._lock:
                    self._stats.usb_errors += 1
                    self._stats.last_error = str(exc)
                    self.disconnect()
                return False

    def get_latest_rgb(self) -> Optional[np.ndarray]:
        with self._lock:
            if self._latest_rgb is not None:
                return self._latest_rgb.copy()
            if self._latest_payload is not None:
                return decode_push_frame_to_rgb(self._latest_payload)
            return None

    def get_latest_payload(self) -> Optional[bytes]:
        with self._lock:
            return self._latest_payload

    def start(self) -> None:
        """Start background 30-60 fps dirty-frame pusher + USB hot-plug reconnect loop."""
        with self._lock:
            if self._worker_thread is not None and self._worker_thread.is_alive():
                return
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._run_loop,
                name="hypnomix-push3-display",
                daemon=True,
            )
            self._worker_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._frame_event.set()
        t = self._worker_thread
        if t is not None and t.is_alive() and t is not threading.current_thread():   # stop() from a status callback
            t.join(timeout=1.5)
        self._worker_thread = None
        self.disconnect()

    def _run_loop(self) -> None:
        """Low-latency event-driven USB display loop with 2Hz idle keepalive (prevents flicker & lag)."""
        while not self._stop_event.is_set():
            tick_start = time.monotonic()
            # Hot-plug reconnect check when disconnected
            if not self._transport.is_open and (tick_start - self._last_hotplug_scan) >= self._hotplug_interval_s:
                self._last_hotplug_scan = tick_start
                try:
                    self.connect()
                except Exception:
                    pass

            min_gap = 1.0 / max(1.0, self._target_fps)
            if self._transport.is_open:
                # Wake immediately on newly submitted dirty frames (sub-ms dispatch) while
                # maintaining a steady keepalive at keepalive_interval_s when idle so Push 2/3 never blanks.
                self._frame_event.clear()
                has_dirty = self._pending_payload is not None
                since_push = tick_start - self._stats.last_push_ts
                need_keepalive = (
                    self._latest_payload is not None
                    and since_push >= self._keepalive_interval_s
                )
                if has_dirty:
                    if since_push < min_gap:
                        wait_s = min_gap - since_push
                        if wait_s > 0.001:
                            self._stop_event.wait(timeout=wait_s)
                        if self._stop_event.is_set():
                            break
                    self.push_now(force=False)
                elif need_keepalive:
                    self.push_now(force=True)
                # Sleep until either a fresh dirty frame arrives OR the next keepalive is due
                if self._pending_payload is None:
                    now = time.monotonic()
                    until_keepalive = max(0.004, self._keepalive_interval_s - (now - self._stats.last_push_ts))
                    self._frame_event.wait(timeout=min(0.05, until_keepalive))
            else:
                triggered = self._frame_event.wait(timeout=min(0.25, min_gap))
                if self._stop_event.is_set():
                    break
                if triggered:
                    self._frame_event.clear()
                    self.push_now()
