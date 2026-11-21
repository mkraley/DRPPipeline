"""Keep a headed Chromium window minimized without changing page layout."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes

from playwright.sync_api import Frame, Page

from utils.Logger import Logger
from utils.windows_process import _windows_processes

AWAKE_WHEN_MINIMIZED_ARGS = [
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
]
START_MINIMIZED_ARG = "--start-minimized"
_SW_FORCEMINIMIZE = 11
_WM_SYSCOMMAND = 0x0112
_SC_MINIMIZE = 0xF020
_WINDOW_RETRY_COUNT = 4
_WINDOW_RETRY_SEC = 0.25
_ENUM_WINDOWS = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_CHROME_NAMES = frozenset({"chrome.exe", "chromium.exe"})


def minimize_browser_window(page: Page) -> None:
    """Iconify the Chromium window that owns ``page``. Failures are ignored."""
    if _minimize_on_windows(page):
        return
    _minimize_via_cdp(page)


def minimize_again_soon(page: Page) -> None:
    """Minimize now, then twice more. Page script can restore the window late."""
    minimize_browser_window(page)
    pid = _browser_pid(page)
    if pid is None:
        return
    threading.Thread(
        target=_minimize_later,
        args=(pid,),
        daemon=True,
        name="minimize-browser",
    ).start()


def _minimize_later(pid: int) -> None:
    """Minimize again without touching Playwright from this thread."""
    for delay in (0.4, 1.2):
        time.sleep(delay)
        try:
            _minimize_process_windows(pid)
        except Exception as exc:
            Logger.debug("Could not minimize browser window: %s", exc)


def keep_browser_window_minimized(page: Page) -> None:
    """Minimize now, and again after a navigation shows the window."""
    minimize_browser_window(page)
    page.on("framenavigated", lambda frame: _minimize_main_frame(page, frame))
    page.on("load", lambda *_args: minimize_browser_window(page))


def _minimize_main_frame(page: Page, frame: Frame) -> None:
    """Minimize when the navigated frame is the page's main frame."""
    if frame == page.main_frame:
        minimize_browser_window(page)


def _minimize_on_windows(page: Page) -> bool:
    """Minimize the Playwright browser with the Win32 API. Return True on success."""
    if sys.platform != "win32":
        return False
    pid = _browser_pid(page)
    if pid is None:
        return False
    for attempt in range(_WINDOW_RETRY_COUNT):
        try:
            if _minimize_process_windows(pid):
                return True
        except Exception as exc:
            Logger.debug("Could not minimize browser window: %s", exc)
            return False
        if attempt + 1 < _WINDOW_RETRY_COUNT:
            time.sleep(_WINDOW_RETRY_SEC)
    return False


def _browser_pid(page: Page) -> int | None:
    """Return the Playwright browser process id, or None when it is unavailable."""
    try:
        browser = page.context.browser
        process = None if browser is None else browser.process
        if process is None:
            return None
        pid = int(process.pid)
    except (AttributeError, TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    return pid


def _minimize_process_windows(pid: int) -> bool:
    """Minimize visible windows for the Playwright browser that owns ``pid``."""
    pids = _playwright_window_pids(pid, _windows_processes())
    user32 = _user32()
    minimized = False

    def visit(hwnd: int, _lparam: int) -> bool:
        nonlocal minimized
        if not user32.IsWindowVisible(hwnd):
            return True
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if int(owner.value) not in pids:
            return True
        _iconify(user32, hwnd)
        minimized = True
        return True

    callback = _ENUM_WINDOWS(visit)
    user32.EnumWindows(callback, 0)
    return minimized


def _iconify(user32: ctypes.WinDLL, hwnd: int) -> None:
    """Ask Windows to minimize ``hwnd``. ShowWindow alone leaves Chrome open."""
    user32.PostMessageW(hwnd, _WM_SYSCOMMAND, _SC_MINIMIZE, 0)
    user32.ShowWindow(hwnd, _SW_FORCEMINIMIZE)


def _playwright_window_pids(
    browser_pid: int,
    processes: list[tuple[int, int, str]],
) -> set[int]:
    """Return the driver process and the Chrome processes it launched.

    The visible Chrome for Testing window can be a sibling of
    ``browser.process``, both started by the Playwright node driver.
    """
    by_pid = {pid: (parent, name) for pid, parent, name in processes}
    root = _driver_pid(browser_pid, by_pid)
    children: dict[int, list[int]] = {}
    for pid, parent, _name in processes:
        children.setdefault(parent, []).append(pid)
    found = {root}
    pending = [root]
    while pending:
        parent = pending.pop()
        for child in children.get(parent, []):
            if child in found:
                continue
            found.add(child)
            pending.append(child)
    return found


def _driver_pid(browser_pid: int, by_pid: dict[int, tuple[int, str]]) -> int:
    """Return the node driver above ``browser_pid``, or ``browser_pid`` itself."""
    current = browser_pid
    seen: set[int] = set()
    while current not in seen and current in by_pid:
        seen.add(current)
        parent, _name = by_pid[current]
        parent_info = by_pid.get(parent)
        if parent_info is None:
            return current
        parent_name = parent_info[1].lower()
        if parent_name == "node.exe":
            return parent
        if parent_name not in _CHROME_NAMES:
            return current
        current = parent
    return browser_pid


def _user32() -> ctypes.WinDLL:
    """Return user32 with the prototypes EnumWindows needs."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.EnumWindows.argtypes = [_ENUM_WINDOWS, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    return user32


def _minimize_via_cdp(page: Page) -> None:
    """Ask Chromium to minimize. Used where the Win32 window lookup is unavailable."""
    try:
        session = page.context.new_cdp_session(page)
        try:
            info = session.send("Browser.getWindowForTarget")
            session.send(
                "Browser.setWindowBounds",
                {
                    "windowId": info["windowId"],
                    "bounds": {"windowState": "minimized"},
                },
            )
        finally:
            session.detach()
    except Exception as exc:
        Logger.debug("Could not minimize browser window: %s", exc)
