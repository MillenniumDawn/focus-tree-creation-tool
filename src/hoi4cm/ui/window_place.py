"""The size and place of the main window, kept from one start to the next."""

from __future__ import annotations

import ctypes
import re
import sys
import tkinter as tk
from ctypes import wintypes

from hoi4cm.core.app_config import AppConfig

_DEFAULT_SIZE = (1440, 880)
# The app is no use in a smaller window.
_LEAST_SIZE = (640, 480)
_GEOMETRY = re.compile(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)")


class _MonitorInfo(ctypes.Structure):
    """What Windows tells about a monitor (MONITORINFO)."""

    _fields_ = (
        ("size", wintypes.DWORD),
        ("monitor", wintypes.RECT),
        ("work", wintypes.RECT),
        ("flags", wintypes.DWORD),
    )


def geometry_inside(
    size: tuple[int, int],
    place: tuple[int, int] | None,
    area: tuple[int, int, int, int],
    border: int,
    title: int,
) -> str:
    """The Tk geometry for ``size`` and ``place``, changed until it fits ``area``.

    Without a ``place`` the window goes in the middle. ``area`` is ``(x, y, width,
    height)``. ``border`` and ``title`` are what the window's frame adds at the sides
    and on top. The border can stand outside, as it does where Windows snaps a window.
    """
    room = (area[2] - 2 * border, area[3] - title - border)
    fitted, corner = [], []
    for axis in (0, 1):
        length = min(max(size[axis], _LEAST_SIZE[axis]), room[axis])
        first = area[axis] - (border, 0)[axis]
        last = area[axis] + area[axis + 2] - length - (border, title)[axis]
        middle = area[axis] + (room[axis] - length) // 2
        fitted.append(length)
        corner.append(max(first, min(place[axis], last)) if place else middle)
    return f"{fitted[0]}x{fitted[1]}+{corner[0]}+{corner[1]}"


def _surroundings(
    win: tk.Tk, size: tuple[int, int], place: tuple[int, int]
) -> tuple[tuple[int, int, int, int], int, int]:
    """The area, border and title bar for ``geometry_inside``, near ``place``."""
    # A sys.platform branch lets type checkers skip the Windows-only ctypes API.
    if sys.platform == "win32":
        user32 = ctypes.WinDLL("user32")
        user32.MonitorFromRect.restype = wintypes.HMONITOR
        user32.GetMonitorInfoW.argtypes = (
            wintypes.HMONITOR,
            ctypes.POINTER(_MonitorInfo),
        )
        x, y = place
        window = wintypes.RECT(x, y, x + size[0], y + size[1])
        # MONITOR_DEFAULTTONEAREST
        monitor = user32.MonitorFromRect(ctypes.byref(window), 2)
        info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
        if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            work = info.work
            width, height = work.right - work.left, work.bottom - work.top
            # SM_CXSIZEFRAME and SM_CXPADDEDBORDER, then SM_CYCAPTION.
            border = user32.GetSystemMetrics(32) + user32.GetSystemMetrics(92)
            title = user32.GetSystemMetrics(4) + border
            return (work.left, work.top, width, height), border, title
    area = (
        win.winfo_vrootx(),
        win.winfo_vrooty(),
        win.winfo_vrootwidth(),
        win.winfo_vrootheight(),
    )
    # The widest frame that a common Linux desktop draws.
    return area, 5, 42


def is_maximized(win: tk.Tk) -> bool:
    """Whether ``win`` fills the screen. A Mac's full screen counts, too."""
    if win.attributes("-fullscreen"):
        return True
    if win.tk.call("tk", "windowingsystem") == "x11":
        return bool(win.attributes("-zoomed"))
    return win.state() == "zoomed"


def _maximize(win: tk.Tk) -> None:
    """Maximize ``win`` unless it is already, which XFCE takes for the opposite."""
    if is_maximized(win):
        return
    if win.tk.call("tk", "windowingsystem") == "x11":
        win.attributes("-zoomed", True)
    else:
        win.state("zoomed")


def _size_and_place(geometry: str) -> tuple[tuple[int, int], tuple[int, int] | None]:
    """The numbers in a Tk geometry, or the size for a first start."""
    match = _GEOMETRY.fullmatch(geometry)
    if match is None:
        return _DEFAULT_SIZE, None
    width, height, x, y = map(int, match.groups())
    return (width, height), (x, y)


def restore_window(win: tk.Tk, config: AppConfig) -> None:
    """Open ``win`` the way ``remember_window`` found it, but inside the screen.

    Call it before the window shows.
    """
    size, place = _size_and_place(config.window_geometry)
    if place and sys.platform == "darwin":
        # A Mac brings the window back to its monitors. Tk only knows the main one.
        win.geometry(config.window_geometry)
    else:
        around = _surroundings(win, size, place or (0, 0))
        win.geometry(geometry_inside(size, place, *around))
    if config.window_maximized:
        _maximize(win)
        # GNOME only does it for a window that it shows already.
        win.after_idle(win.after, 300, _maximize, win)


def _only_seems_moved(before: str, after: str) -> bool:
    """Whether the place differs by no more than the invisible border of a window.

    GNOME counts it once a window was moved or maximized. Without this check, the
    window would end up a little further up and to the left at every start.
    """
    (size, place), (new_size, new_place) = map(_size_and_place, (before, after))
    if place is None or new_place is None or size != new_size:
        return False
    return all(0 <= was - now <= 30 for was, now in zip(place, new_place, strict=True))


def remember_window(win: tk.Tk, config: AppConfig) -> None:
    """Note the size and place of ``win`` for the next start."""
    config.window_maximized = is_maximized(win)
    if config.window_maximized:
        # It keeps the size it had before, on the monitor that it fills now. Its place
        # is that of its frame, which starts above and to the left of what Tk measures.
        x, y = win.winfo_rootx() - 50, win.winfo_rooty() - 50
        filled = (x, y, win.winfo_width() + 50, win.winfo_height() + 50)
        size, place = _size_and_place(config.window_geometry)
        config.window_geometry = geometry_inside(size, place, filled, 0, 0)
        return
    geometry = win.geometry()
    on_linux = win.tk.call("tk", "windowingsystem") == "x11"
    if not (on_linux and _only_seems_moved(config.window_geometry, geometry)):
        config.window_geometry = geometry


__all__ = ["geometry_inside", "is_maximized", "remember_window", "restore_window"]
