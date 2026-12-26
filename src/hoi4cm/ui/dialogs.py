"""Give every dialog the same place on screen, owner and Escape key."""

from __future__ import annotations

import tkinter as tk
from typing import Any

from .widgets import grab_when_visible

# The bindtags of the windows that `close_work_windows` closes, by whether their work
# is part of the open project.
_WORK_TAGS = {False: "HoldsWork", True: "HoldsProjectWork"}
# The bindtag of those that the user can keep open instead.
_MAY_STAY_TAG = "MayStayOpen"


def centered_position(
    size: tuple[int, int],
    over: tuple[int, int, int, int],
    screen: tuple[int, int, int, int],
) -> tuple[int, int]:
    """Where a window of ``size`` goes to sit in the middle of ``over``.

    ``over`` and ``screen`` are ``(x, y, width, height)``. The window's top left
    corner stays on ``screen`` even when the window is too big for it.
    """
    position = []
    for axis in (0, 1):
        start = over[axis] + (over[axis + 2] - size[axis]) // 2
        last = screen[axis] + screen[axis + 2] - size[axis]
        position.append(max(screen[axis], min(start, last)))
    return position[0], position[1]


def place_over(win: tk.Toplevel, parent: Any, width: int, height: int) -> None:
    """Size ``win`` and center it on the window ``parent`` is in."""
    owner = parent.winfo_toplevel()
    # The virtual root spans every monitor, so a dialog stays on the app's one.
    screen = (
        win.winfo_vrootx(),
        win.winfo_vrooty(),
        win.winfo_vrootwidth(),
        win.winfo_vrootheight(),
    )
    over = screen
    if owner.winfo_viewable():
        over = (
            owner.winfo_rootx(),
            owner.winfo_rooty(),
            owner.winfo_width(),
            owner.winfo_height(),
        )
    x, y = centered_position((width, height), over, screen)
    win.geometry(f"{width}x{height}+{x}+{y}")


def close_dialog(win: tk.Toplevel) -> None:
    """Close ``win`` the way its title bar's X does."""
    handler = win.protocol("WM_DELETE_WINDOW")
    if handler:
        win.tk.call(handler)
    else:
        win.destroy()


def mark_work_window(
    win: tk.Toplevel, *, of_project: bool = False, may_stay: bool = False
) -> None:
    """Have ``close_work_windows`` close ``win``, whose X saves its work or asks.

    A window that ``may_stay`` asks, or refuses to close with a mistake in it.
    """
    tags = (_WORK_TAGS[of_project], *([_MAY_STAY_TAG] if may_stay else []))
    win.bindtags((*win.bindtags(), *tags))


def close_work_windows(app: tk.Misc, *, of_project: bool = False) -> bool:
    """Close every window that holds work, the way its title bar's X does.

    With ``of_project`` those with edits to the open project, otherwise the rest.
    False when one stays open, because the user cancels or its work can't be saved.
    Those that may stay come first, so that the others are still open then.
    """
    windows = [win for win in app.winfo_children() if isinstance(win, tk.Toplevel)]
    windows.sort(key=lambda win: _MAY_STAY_TAG not in win.bindtags())
    for win in windows:
        # The user can close a window while another one asks its question.
        if not win.winfo_exists():
            continue
        if _WORK_TAGS[of_project] in win.bindtags():
            close_dialog(win)
            if win.winfo_exists():
                return False
    return True


def setup_dialog(
    win: tk.Toplevel,
    parent: Any,
    width: int,
    height: int,
    *,
    modal: bool = True,
    escape: bool = True,
) -> None:
    """Center ``win`` over ``parent`` and let Escape close it.

    A ``modal`` dialog also stays in front of ``parent`` and takes its input, so
    it can't be lost behind the window it blocks. Pass ``escape=False`` where one
    stray key press would throw work away.
    """
    place_over(win, parent, width, height)
    if escape:
        win.bind("<Escape>", lambda _event: close_dialog(win))
    if modal:
        win.transient(parent.winfo_toplevel())
        grab_when_visible(win)


__all__ = [
    "centered_position",
    "close_dialog",
    "close_work_windows",
    "mark_work_window",
    "place_over",
    "setup_dialog",
]
