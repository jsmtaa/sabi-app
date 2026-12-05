"""Gather what has focus (Windows) and classify it with ``rules.classify``.

The foreground process and window class come from plain Win32 calls (well under
1 ms). The focused UI Automation element is a cross-process call that can hang
if the target app is busy, so it runs on one dedicated background thread and we
wait at most the remaining time budget for it. If it's late, we classify without
it: only rules that don't need the element can match, everything else is UNKNOWN
(which pastes with Ctrl+V anyway).
"""

from __future__ import annotations

import ctypes
import logging
import os
import queue
import sys
import threading
import time
from ctypes import wintypes
from collections.abc import Mapping
from typing import Any, Callable

from sabi.common import PasteMethod, PasteTarget
from sabi.paste.rules import ElementInfo, classify, find_rule

log = logging.getLogger(__name__)

DETECT_BUDGET_S = 0.040  # whole detection incl. the UIA call (timer granularity
# on Windows is ~15 ms, so worst case stays near 50 ms)

_IS_WINDOWS = sys.platform == "win32"

# --------------------------------------------------------------------------
# Win32: foreground window, its class and its process name
# --------------------------------------------------------------------------

if _IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    n = _user32.GetClassNameW(hwnd, buf, len(buf))
    return buf.value if n else ""


def _process_name(hwnd: int) -> str:
    """Exe name (e.g. "Code.exe") of the process owning ``hwnd``; "" if unknown.

    Uses limited-query access so it also works for most elevated processes.
    """
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if not _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value)
    finally:
        _kernel32.CloseHandle(handle)


def foreground_info() -> tuple[int, str, str]:
    """``(hwnd, process_name, window_class)`` of the foreground window."""
    hwnd = _user32.GetForegroundWindow() or 0
    if not hwnd:
        return 0, "", ""
    return hwnd, _process_name(hwnd), _window_class(hwnd)


# --------------------------------------------------------------------------
# UI Automation: the focused element, fetched on a dedicated thread
# --------------------------------------------------------------------------

# UIA property ids (UIAutomationClient.h)
_PROP_CONTROL_TYPE = 30003
_PROP_NAME = 30005
_PROP_AUTOMATION_ID = 30011
_PROP_CLASS_NAME = 30012
_PROP_FRAMEWORK_ID = 30024


class _UiaWorker:
    """One daemon thread that owns the UI Automation client.

    Jobs run one at a time. If a job hangs (unresponsive target app), callers
    just time out; later jobs queue behind it and time out too until it returns.
    Being a daemon thread, a hung call never blocks app exit.
    """

    def __init__(self) -> None:
        self._jobs: queue.Queue[tuple[Callable[[], Any], dict, threading.Event]] = queue.Queue()
        self._ready = threading.Event()
        self.busy = False  # a job is running (maybe hung on an unresponsive app)
        self._auto: Any = None  # the uiautomation module, once imported
        self._client: Any = None  # IUIAutomation
        self._cache_request: Any = None
        self._thread = threading.Thread(target=self._run, name="sabi-uia", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            import uiautomation as auto  # slow-ish import, keep it off the caller's thread

            auto.InitializeUIAutomationInCurrentThread()
            self._auto = auto
            self._client = auto.uiautomation._AutomationClient.instance().IUIAutomation
            try:
                cr = self._client.CreateCacheRequest()
                for prop in (_PROP_CONTROL_TYPE, _PROP_NAME, _PROP_AUTOMATION_ID,
                             _PROP_CLASS_NAME, _PROP_FRAMEWORK_ID):  # fmt: skip
                    cr.AddProperty(prop)
                self._cache_request = cr
            except Exception:  # noqa: BLE001 - fall back to per-property calls
                log.debug("UIA cache request unavailable", exc_info=True)
        except Exception:  # noqa: BLE001
            log.warning("Focus detection (UI Automation) unavailable", exc_info=True)
        finally:
            self._ready.set()
        while True:
            fn, box, done = self._jobs.get()
            self.busy = True
            try:
                box["value"] = fn()
            except Exception as exc:  # noqa: BLE001
                box["error"] = exc
            finally:
                self.busy = False
                done.set()

    def call(self, fn: Callable[[], Any], timeout: float) -> tuple[bool, Any]:
        """Run ``fn`` on the UIA thread. ``(True, value)`` or ``(False, reason)``."""
        if self.busy:  # previous call still stuck: don't pile up more
            return False, "busy"
        box: dict = {}
        done = threading.Event()
        self._jobs.put((fn, box, done))
        if not done.wait(max(timeout, 0.0)):
            return False, "timeout"
        if "error" in box:
            return False, box["error"]
        return True, box.get("value")

    def focused_element(self) -> ElementInfo | None:
        """Runs ON the worker thread. None if UIA isn't available or nothing is focused."""
        if self._client is None:
            return None
        if self._cache_request is not None:
            el = self._client.GetFocusedElementBuildCache(self._cache_request)
            if not el:
                return None
            ct, cls, name = el.CachedControlType, el.CachedClassName, el.CachedName
            aid, fw = el.CachedAutomationId, el.CachedFrameworkId
        else:
            el = self._client.GetFocusedElement()
            if not el:
                return None
            ct, cls, name = el.CurrentControlType, el.CurrentClassName, el.CurrentName
            aid, fw = el.CurrentAutomationId, el.CurrentFrameworkId
        ct_name = self._auto.ControlTypeNames.get(ct, "")
        if ct_name.endswith("Control"):
            ct_name = ct_name[: -len("Control")]
        return ElementInfo(
            control_type=ct_name,
            class_name=cls or "",
            name=name or "",
            automation_id=aid or "",
            framework_id=fw or "",
        )


_worker: _UiaWorker | None = None
_worker_lock = threading.Lock()


def _get_worker() -> _UiaWorker:
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = _UiaWorker()
        return _worker


def warm_up() -> None:
    """Start the UIA thread and load the client now, so the first paste is fast.

    Optional; called automatically on first use. Safe to call more than once.
    """
    if _IS_WINDOWS:
        try:
            _get_worker()
        except Exception:  # noqa: BLE001
            log.debug("UIA warm-up failed", exc_info=True)


def focused_element(timeout: float) -> ElementInfo | None:
    """Focused UIA element, or None on failure / timeout."""
    worker = _get_worker()
    start = time.perf_counter()
    if not worker._ready.wait(timeout):
        log.debug("UIA not ready yet")
        return None
    remaining = timeout - (time.perf_counter() - start)
    ok, value = worker.call(worker.focused_element, remaining)
    if not ok:
        log.debug("Focused element unavailable: %s", value)
        return None
    return value


# --------------------------------------------------------------------------
# Public
# --------------------------------------------------------------------------


_app_shortcuts: dict[str, PasteMethod] = {}


def set_app_shortcuts(shortcuts: Mapping[str, str]) -> None:
    """Set the user's per-app paste shortcuts: exe name -> PasteMethod value
    ("ctrl+v", "ctrl+shift+v", "shift+insert"). Invalid entries are skipped."""
    global _app_shortcuts
    out: dict[str, PasteMethod] = {}
    for app, value in shortcuts.items():
        try:
            method = PasteMethod(value)
        except ValueError:
            log.warning("Ignoring paste shortcut %r for %s", value, app)
            continue
        if method is not PasteMethod.NONE:
            name = app.strip().lower()
            out[name if name.endswith(".exe") else name + ".exe"] = method
    _app_shortcuts = out  # swapped in one step; readers never see a half-built dict


def detect(budget_s: float = DETECT_BUDGET_S) -> tuple[PasteTarget, PasteMethod]:
    """Classify what has focus now. Never raises; UNKNOWN + Ctrl+V on any failure."""
    if not _IS_WINDOWS:
        return PasteTarget.UNKNOWN, PasteMethod.CTRL_V
    start = time.perf_counter()
    try:
        _hwnd, process, window_class = foreground_info()
        element = focused_element(budget_s - (time.perf_counter() - start))
        target, method = classify(process, window_class, element, _app_shortcuts)
        if log.isEnabledFor(logging.DEBUG):
            rule = find_rule(process, window_class, element)
            log.debug(
                "Target %s via %s (process=%s class=%s element=%s/%s rule=%s) in %.1f ms",
                target.value, method.value, process, window_class,
                element.control_type if element else None,
                element.class_name if element else None,
                rule.note if rule else None,
                (time.perf_counter() - start) * 1000,
            )  # fmt: skip
        return target, method
    except Exception:  # noqa: BLE001
        log.warning("Target detection failed; using fallback paste", exc_info=True)
        return PasteTarget.UNKNOWN, PasteMethod.CTRL_V
