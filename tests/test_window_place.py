"""Where the main window opens, and what a start keeps from the one before."""

import ctypes
import sys
from functools import partialmethod
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.ui.window_place import (
    geometry_inside,
    is_maximized,
    remember_window,
    restore_window,
)

# The area without the taskbar, then the border and the title bar of a window.
LINUX = ((0, 0, 1366, 768), 5, 42)
WINDOWS = ((0, 0, 1920, 1040), 8, 31)
LEFT_MONITOR = ((-1920, 200, 1920, 1040), 8, 31)


@pytest.mark.parametrize(
    ("size", "place", "around", "expected"),
    [
        # The first start: in the middle, and never larger than the screen.
        ((1440, 880), None, WINDOWS, "1440x880+232+60"),
        ((1440, 880), None, LINUX, "1356x721+0+0"),
        ((1440, 880), None, LEFT_MONITOR, "1440x880+-1688+260"),
        # The window keeps its place, also next to Windows' invisible border.
        ((900, 600), (100, 80), LINUX, "900x600+100+80"),
        ((900, 600), (-950, 300), LEFT_MONITOR, "900x600+-950+300"),
        ((944, 1001), (-8, 0), WINDOWS, "944x1001+-8+0"),
        ((944, 1001), (968, 0), WINDOWS, "944x1001+968+0"),
        # Outside, it comes back to the nearest edge.
        ((900, 600), (5000, 4000), LINUX, "900x600+461+126"),
        ((900, 600), (-5000, -4000), LINUX, "900x600+-5+0"),
        ((900, 600), (100, 80), LEFT_MONITOR, "900x600+-908+200"),
        ((1440, 880), (-37, -56), LINUX, "1356x721+-5+0"),
        # A window that nobody can use gets larger, if the screen has the room.
        ((1, 1), (0, 0), LINUX, "640x480+0+0"),
        ((1, 1), (0, 0), ((0, 0, 600, 400), 5, 42), "590x353+0+0"),
    ],
)
def test_the_geometry_fits_the_screen(size, place, around, expected):
    assert geometry_inside(size, place, *around) == expected


class _Window:
    """A root window on a Linux screen of 1366x768 that does what it is told."""

    def __init__(self, system: str = "x11", ignores_zoom: bool = False) -> None:
        self.placed = "1x1+0+0"
        self.shown = {"-zoomed": 0, "-fullscreen": 0}
        self.system = system
        self.ignores_zoom = ignores_zoom
        self.later: list[Any] = []
        self.tk = SimpleNamespace(call=lambda *_args: system)

    def winfo_vrootx(self):
        return 0

    winfo_vrooty = winfo_vrootx

    def winfo_vrootwidth(self):
        return 1366

    def winfo_vrootheight(self):
        return 768

    def geometry(self, new=None):
        if new is not None:
            self.placed = new
        return self.placed

    def _number(self, index):
        width, height, x, y = map(int, self.placed.replace("x", "+").split("+"))
        return (x, y, width, height)[index]

    winfo_rootx = partialmethod(_number, 0)
    winfo_rooty = partialmethod(_number, 1)
    winfo_width = partialmethod(_number, 2)
    winfo_height = partialmethod(_number, 3)

    def attributes(self, name, new=None):
        if new is not None:
            assert self.system == "x11"
            self.shown[name] = int(new and not self.ignores_zoom)
        return self.shown[name]

    def state(self, new=None):
        if new is not None:
            assert self.system != "x11"  # Tk knows no such state there
            self.shown["-zoomed"] = int(new == "zoomed")
        zoomed = self.shown["-zoomed"] and self.system != "x11"
        return "zoomed" if zoomed else "normal"

    def after(self, _delay, callback, *args):
        self.later.append(lambda: callback(*args))

    def after_idle(self, callback, *args):
        self.later.append(lambda: callback(*args))


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")


def _open(config, window):
    restore_window(cast(Any, window), config)
    return window


@pytest.mark.parametrize(
    ("saved", "expected"),
    [
        ("900x600+100+80", "900x600+100+80"),
        ("900x600+-300+9000", "900x600+-5+126"),
        ("", "1356x721+0+0"),
        ("full screen", "1356x721+0+0"),
        ("900x600", "1356x721+0+0"),
        ("900x600+100+80 and more", "1356x721+0+0"),
    ],
)
def test_the_window_opens_as_it_was_saved_or_as_new(linux, saved, expected):
    window = _open(AppConfig(window_geometry=saved), _Window())

    assert window.placed == expected
    assert not window.later and not is_maximized(cast(Any, window))


@pytest.mark.parametrize("system", ["x11", "win32", "aqua"])
def test_a_maximized_window_opens_maximized_and_keeps_its_own_size(linux, system):
    config = AppConfig(window_geometry="900x600+100+80")
    window = _open(config, _Window(system))
    window.shown["-zoomed"] = 1
    window.placed = "1366x749+0+0"

    remember_window(cast(Any, window), config)

    assert (config.window_geometry, config.window_maximized) == ("900x600+100+80", True)
    again = _open(config, _Window(system))
    assert is_maximized(cast(Any, again)) and again.placed == "900x600+100+80"


@pytest.mark.parametrize(
    ("saved", "expected"),
    [
        # It was maximized on the monitor to the right of the one it was on before.
        ("900x600+100+80", "900x600+1316+80"),
        # It was there already, right at the top.
        ("900x600+1400+0", "900x600+1400+0"),
        ("", "1440x880+1581+66"),
    ],
)
def test_a_maximized_window_stays_on_its_monitor(saved, expected):
    config = AppConfig(window_geometry=saved)
    window = _Window("win32")
    window.state("zoomed")
    window.placed = "1920x1017+1366+23"

    remember_window(cast(Any, window), config)

    assert (config.window_geometry, config.window_maximized) == (expected, True)


def test_a_mac_gets_the_saved_place_as_it_is(monkeypatch):
    """Tk only knows its main monitor, and the Mac looks after the rest."""
    monkeypatch.setattr(sys, "platform", "darwin")

    window = _open(AppConfig(window_geometry="900x600+2500+-300"), _Window("aqua"))
    assert window.placed == "900x600+2500+-300"

    window = _open(AppConfig(), _Window("aqua"))
    assert window.placed == "1356x721+0+0"


def test_a_full_screen_window_counts_as_maximized():
    config = AppConfig(window_geometry="900x600+100+80")
    window = _Window("aqua")
    window.shown["-fullscreen"] = 1
    window.placed = "1440x900+0+0"

    remember_window(cast(Any, window), config)

    assert (config.window_geometry, config.window_maximized) == ("900x600+100+80", True)


def test_a_window_that_is_not_maximized_any_more_is_remembered_with_its_size():
    config = AppConfig(window_geometry="900x600+100+80", window_maximized=True)
    window = _Window()
    window.placed = "1000x700+20+30"

    remember_window(cast(Any, window), config)

    assert (config.window_geometry, config.window_maximized) == (
        "1000x700+20+30",
        False,
    )


@pytest.mark.parametrize(
    ("system", "now", "expected"),
    [
        # GNOME counts its invisible border of 14 and 12 pixels after a move.
        ("x11", "900x600+86+68", "900x600+100+80"),
        ("x11", "900x600+100+80", "900x600+100+80"),
        ("x11", "900x600+69+80", "900x600+69+80"),
        ("x11", "900x600+101+80", "900x600+101+80"),
        ("x11", "900x590+86+68", "900x590+86+68"),
        ("win32", "900x600+86+68", "900x600+86+68"),
    ],
)
def test_an_invisible_border_does_not_move_the_window(system, now, expected):
    config = AppConfig(window_geometry="900x600+100+80")
    window = _Window(system)
    window.placed = now

    remember_window(cast(Any, window), config)

    assert config.window_geometry == expected


def test_a_desktop_that_maximizes_only_shown_windows_is_asked_again(linux):
    """GNOME ignores the state that a window has before it shows."""
    window = _open(AppConfig(window_maximized=True), _Window(ignores_zoom=True))
    assert not is_maximized(cast(Any, window))

    window.ignores_zoom = False
    while window.later:
        window.later.pop(0)()

    assert is_maximized(cast(Any, window))


def test_a_desktop_that_maximized_the_window_is_not_asked_again(linux):
    """XFCE takes a second request for the opposite."""
    window = _open(AppConfig(window_maximized=True), _Window())
    asked = Mock(wraps=window.attributes)
    window.attributes = asked
    while window.later:
        window.later.pop(0)()

    assert asked.called and all(len(call.args) == 1 for call in asked.mock_calls)


def test_windows_gives_the_nearest_monitor_without_its_taskbar(monkeypatch):
    seen = []

    def monitor_from(rect, flags):
        window = rect._obj
        seen.append((window.left, window.top, window.right, window.bottom, flags))
        return 7

    def monitor_info(monitor, pointer):
        info = pointer._obj
        assert (monitor, info.size) == (7, ctypes.sizeof(info))
        work = info.work
        work.left, work.top, work.right, work.bottom = -1920, 0, 0, 1040
        return 1

    user32 = SimpleNamespace(
        MonitorFromRect=Mock(side_effect=monitor_from),
        GetMonitorInfoW=Mock(side_effect=monitor_info),
        GetSystemMetrics={32: 4, 92: 4, 4: 23}.__getitem__,
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda _name: user32, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    window = _open(AppConfig(window_geometry="900x600+-2500+900"), _Window("win32"))

    assert seen == [(-2500, 900, -1600, 1500, 2)]
    assert window.placed == "900x600+-1928+409"

    # No answer: the area of all monitors, from Tk.
    user32.GetMonitorInfoW.side_effect = lambda *_args: 0
    window = _open(AppConfig(window_geometry="900x600+-2500+100"), _Window("win32"))
    assert window.placed == "900x600+-5+100"
