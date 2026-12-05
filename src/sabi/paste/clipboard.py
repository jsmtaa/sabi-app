"""Windows clipboard: snapshot every memory-based format, set text, restore.

Plain Win32 via ctypes so we can copy *all* HGLOBAL formats as raw bytes (text,
rich text, HTML, images as DIB, copied files, app-private formats), not just
text. GDI-handle formats (bitmap, palette, metafiles) are skipped; Windows
synthesizes CF_BITMAP from CF_DIB, so copied images still come back.

The text we put on the clipboard is marked so Windows clipboard history, cloud
clipboard and clipboard managers ignore it (dictated text stays private).
"""

from __future__ import annotations

import ctypes
import logging
import time
from ctypes import wintypes

log = logging.getLogger(__name__)

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_HGLOBAL = wintypes.HANDLE
_user32.OpenClipboard.argtypes = [wintypes.HWND]
_user32.OpenClipboard.restype = wintypes.BOOL
_user32.CloseClipboard.argtypes = []
_user32.CloseClipboard.restype = wintypes.BOOL
_user32.EmptyClipboard.argtypes = []
_user32.EmptyClipboard.restype = wintypes.BOOL
_user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
_user32.EnumClipboardFormats.restype = wintypes.UINT
_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE
_user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
_user32.RegisterClipboardFormatW.restype = wintypes.UINT
_user32.GetClipboardSequenceNumber.argtypes = []
_user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]  # fmt: skip
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.DestroyWindow.restype = wintypes.BOOL
_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = _HGLOBAL
_kernel32.GlobalFree.argtypes = [_HGLOBAL]
_kernel32.GlobalFree.restype = _HGLOBAL
_kernel32.GlobalLock.argtypes = [_HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [_HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL
_kernel32.GlobalSize.argtypes = [_HGLOBAL]
_kernel32.GlobalSize.restype = ctypes.c_size_t

_GMEM_MOVEABLE = 0x0002
_HWND_MESSAGE = wintypes.HWND(-3)

CF_TEXT = 1
CF_BITMAP = 2
CF_METAFILEPICT = 3
CF_OEMTEXT = 7
CF_PALETTE = 9
CF_UNICODETEXT = 13
CF_ENHMETAFILE = 14
CF_LOCALE = 16
CF_OWNERDISPLAY = 0x0080
CF_DSPBITMAP = 0x0082
CF_DSPMETAFILEPICT = 0x0083
CF_DSPENHMETAFILE = 0x008E

# Formats whose data is a GDI handle (or owner-drawn), not HGLOBAL memory.
_NON_MEMORY_FORMATS = {
    CF_BITMAP, CF_METAFILEPICT, CF_PALETTE, CF_ENHMETAFILE,
    CF_OWNERDISPLAY, CF_DSPBITMAP, CF_DSPMETAFILEPICT, CF_DSPENHMETAFILE,
}  # fmt: skip
# Synthesized by Windows from CF_UNICODETEXT; skip when that is present.
_SYNTH_TEXT_FORMATS = {CF_TEXT, CF_OEMTEXT}

MAX_FORMAT_BYTES = 64 * 1024 * 1024  # don't snapshot giant formats (skip them)

# "Don't record this" markers honoured by Windows clipboard history, cloud
# clipboard and most clipboard managers.
_PRIVACY_FORMATS = (
    ("ExcludeClipboardContentFromMonitorProcessing", b"\x00\x00\x00\x00"),
    ("CanIncludeInClipboardHistory", b"\x00\x00\x00\x00"),
    ("CanUploadToCloudClipboard", b"\x00\x00\x00\x00"),
)


class ClipboardError(Exception):
    """The clipboard could not be opened or written."""


Snapshot = list[tuple[int, bytes]]


class _Open:
    """``with _Open():`` opens the clipboard with a private owner window, retrying."""

    def __init__(self, retries: int = 20, delay_s: float = 0.010) -> None:
        self.retries = retries
        self.delay_s = delay_s
        self.hwnd = None

    def __enter__(self) -> "_Open":
        # A message-only window as owner: EmptyClipboard with a NULL owner makes
        # SetClipboardData unreliable.
        self.hwnd = _user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0,
                                            _HWND_MESSAGE, None, None, None)  # fmt: skip
        for _ in range(self.retries):
            if _user32.OpenClipboard(self.hwnd):
                return self
            time.sleep(self.delay_s)  # another app has it open
        self._destroy()
        raise ClipboardError("clipboard is busy")

    def __exit__(self, *exc: object) -> None:
        _user32.CloseClipboard()
        self._destroy()

    def _destroy(self) -> None:
        if self.hwnd:
            _user32.DestroyWindow(self.hwnd)
            self.hwnd = None


def _read_global(handle: int) -> bytes | None:
    size = _kernel32.GlobalSize(handle)
    if not size or size > MAX_FORMAT_BYTES:
        return None
    ptr = _kernel32.GlobalLock(handle)
    if not ptr:
        return None
    try:
        return ctypes.string_at(ptr, size)
    finally:
        _kernel32.GlobalUnlock(handle)


def _alloc_global(data: bytes) -> int:
    handle = _kernel32.GlobalAlloc(_GMEM_MOVEABLE, max(len(data), 1))
    if not handle:
        raise ClipboardError("out of memory")
    ptr = _kernel32.GlobalLock(handle)
    if not ptr:
        _kernel32.GlobalFree(handle)
        raise ClipboardError("out of memory")
    try:
        ctypes.memmove(ptr, data, len(data))
    finally:
        _kernel32.GlobalUnlock(handle)
    return handle


def _set(fmt: int, data: bytes) -> bool:
    handle = _alloc_global(data)
    if not _user32.SetClipboardData(fmt, handle):
        _kernel32.GlobalFree(handle)  # ownership only passes on success
        return False
    return True


def _set_privacy_markers() -> None:
    for name, value in _PRIVACY_FORMATS:
        fmt = _user32.RegisterClipboardFormatW(name)
        if fmt:
            _set(fmt, value)


def sequence_number() -> int:
    """Changes every time anyone writes the clipboard."""
    return int(_user32.GetClipboardSequenceNumber())


def save() -> Snapshot:
    """Copy every memory-based format currently on the clipboard."""
    with _Open():
        formats: list[int] = []
        fmt = _user32.EnumClipboardFormats(0)
        while fmt:
            formats.append(fmt)
            fmt = _user32.EnumClipboardFormats(fmt)
        has_unicode = CF_UNICODETEXT in formats
        snapshot: Snapshot = []
        for fmt in formats:
            if fmt in _NON_MEMORY_FORMATS or (has_unicode and fmt in _SYNTH_TEXT_FORMATS):
                continue
            try:
                handle = _user32.GetClipboardData(fmt)
                data = _read_global(handle) if handle else None
            except Exception:  # noqa: BLE001 - one bad format must not lose the rest
                data = None
            if data is not None:
                snapshot.append((fmt, data))
            else:
                log.debug("Clipboard format %d not saved", fmt)
        return snapshot


def set_text(text: str) -> int:
    """Replace the clipboard with ``text`` (marked private). Returns the new sequence number."""
    data = (text + "\0").encode("utf-16-le")
    with _Open():
        if not _user32.EmptyClipboard():
            raise ClipboardError("could not empty clipboard")
        if not _set(CF_UNICODETEXT, data):
            raise ClipboardError("could not set clipboard text")
        _set_privacy_markers()
    return sequence_number()


def restore(snapshot: Snapshot) -> None:
    """Put a snapshot back (an empty snapshot leaves the clipboard empty)."""
    with _Open():
        _user32.EmptyClipboard()
        saved = {fmt for fmt, _ in snapshot}
        failed = 0
        for fmt, data in snapshot:
            if not _set(fmt, data):
                failed += 1
        # Avoid a duplicate entry in clipboard history for content that's already there.
        if snapshot and not saved & {_user32.RegisterClipboardFormatW(n) for n, _ in _PRIVACY_FORMATS}:
            _set_privacy_markers()
        if failed:
            log.debug("%d clipboard format(s) could not be restored", failed)


def get_text() -> str | None:
    """Current clipboard text, or None. (Used by checks/tests.)"""
    with _Open():
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        data = _read_global(handle) if handle else None
    if data is None:
        return None
    return data.decode("utf-16-le", errors="replace").split("\0", 1)[0]
