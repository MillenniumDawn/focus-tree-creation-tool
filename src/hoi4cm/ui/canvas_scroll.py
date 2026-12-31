"""Scrolling with the wheel of a mouse and with two fingers on a touchpad."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any


def bind_wheel(
    bind: Callable[[str, Callable[[tk.Event], object]], object],
    by_notches: Callable[[tk.Event, float], object],
    by_pixels: Callable[[tk.Event, int], object],
) -> None:
    """Call *by_notches* for a wheel and *by_pixels* for a touchpad.

    Both get the event and how far it goes up, or down when it is negative.
    """
    bind("<MouseWheel>", lambda event: by_notches(event, _notches(event.delta)))
    if tk.TkVersion >= 9:
        bind("<TouchpadScroll>", lambda event: by_pixels(event, _pixels(event.delta)))
    else:
        # The wheel on Linux. In Tk 9 these are the side buttons of a mouse.
        bind("<Button-4>", lambda event: by_notches(event, 1))
        bind("<Button-5>", lambda event: by_notches(event, -1))


def _notches(delta: int) -> float:
    # Tk 8.6 on macOS counts in ones.
    return delta / 120 if abs(delta) >= 120 else (delta > 0) - (delta < 0)


def _pixels(delta: int) -> int:
    """The lower half of *delta*. The upper half is the way to the side."""
    low = delta & 0xFFFF
    return low - 0x10000 if low & 0x8000 else low


class ScrolledCanvas(tk.Canvas):
    """A canvas that scrolls up and down wherever the pointer is on it.

    A notch of the wheel moves it *notch* units. A list or a text box on it comes first
    while there is more in it than it shows.
    """

    def __init__(self, master: tk.Misc, *, notch: int = 1, **options: Any) -> None:
        super().__init__(master, highlightthickness=0, **options)
        self._notch = notch
        self._rest = 0
        # The widget under the pointer gets the event, so one binding serves all.
        if not self.bind_all("<MouseWheel>"):
            bind_wheel(self.bind_all, _turn, _slide)

    def turn(self, notches: float) -> None:
        self.yview_scroll(-round(notches * self._notch), "units")

    def slide(self, pixels: int) -> None:
        """Follow two fingers that went *pixels* up."""
        unit = self.winfo_pixels(self["yscrollincrement"])
        if unit:
            self._rest += pixels
            units = int(self._rest / unit)
            self._rest -= units * unit
            self.yview_scroll(-units, "units")
        else:
            first, last = self.yview()
            self.yview_moveto(first - pixels * (last - first) / self.winfo_height())


def _turn(event: tk.Event, notches: float) -> None:
    canvas = _canvas_to_scroll(event.widget)
    if canvas is not None:
        canvas.turn(notches)


def _slide(event: tk.Event, pixels: int) -> None:
    canvas = _canvas_to_scroll(event.widget)
    if canvas is not None:
        canvas.slide(pixels)


def _canvas_to_scroll(widget: tk.Misc | None) -> ScrolledCanvas | None:
    """The canvas around *widget*, unless something in between takes the wheel."""
    while isinstance(widget, tk.Misc) and not isinstance(widget, (tk.Tk, tk.Toplevel)):
        # The wheel changes the value of the first and moves the list of the second.
        if isinstance(widget, (ttk.Combobox, ttk.Scrollbar)):
            return None
        if isinstance(widget, (ScrolledCanvas, tk.Text, tk.Listbox, ttk.Treeview)):
            if widget.yview() != (0.0, 1.0):
                return widget if isinstance(widget, ScrolledCanvas) else None
        widget = widget.master
    return None


__all__ = ["ScrolledCanvas", "bind_wheel"]
