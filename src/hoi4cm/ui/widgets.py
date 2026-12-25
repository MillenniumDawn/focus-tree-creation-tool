"""Reusable Tk widgets: dark tooltip, scrollable dropdown, safe ``after()``.

These helpers were inlined as closures in the monolith — they're now plain
functions/classes here so the App and every wizard can share them.
"""

import time
import tkinter as tk
import tkinter.font as tkfont
import weakref
from collections.abc import Callable
from typing import Any

from hoi4cm.ui import theme
from hoi4cm.ui.chrome_style import ThemedScrollbar


class UnderlinedTabButton(tk.Button):
    """Tab button with an app-owned underline widget."""

    _line: tk.Frame


def grab_when_visible(window: Any) -> bool:
    """Set a local grab once mapped, unless the caller's window was destroyed.

    Already-viewable windows are grabbed immediately. For a new toplevel,
    defer the grab until its map event instead of entering a nested Tk wait.
    An intentionally withdrawn but live window is left alone and the builder
    may continue creating its widgets.

    Return ``False`` only when the window was destroyed. ``True`` means the
    caller may safely continue, including when the live window is withdrawn.
    """
    try:
        if not window.winfo_exists():
            return False
        if window.state() == "withdrawn":
            return True
        viewable = window.winfo_viewable()
        if viewable:
            window.grab_set()
            return True
        if viewable is None:
            # Minimal Tk shims often return None for unknown widget methods.
            # Leave their builders alone and skip modality.
            return True

        binding_ids: list[tuple[str, str | None]] = []

        def cleanup():
            for sequence, funcid in binding_ids:
                if funcid:
                    try:
                        window.unbind(sequence, funcid)
                    except tk.TclError:
                        pass
            binding_ids.clear()

        def try_grab(event=None):
            if event is not None and event.widget is not window:
                return
            try:
                if not window.winfo_exists() or window.state() == "withdrawn":
                    cleanup()
                elif window.winfo_viewable():
                    window.grab_set()
                    cleanup()
            except tk.TclError:
                cleanup()

        def check_state(event=None):
            if event is None or event.widget is window:
                try_grab(event)

        def on_destroy(event):
            if event.widget is window:
                cleanup()

        for sequence, callback in (
            ("<Map>", check_state),
            ("<Visibility>", check_state),
            ("<Unmap>", check_state),
            ("<Destroy>", on_destroy),
        ):
            binding_ids.append((sequence, window.bind(sequence, callback, "+")))
    except tk.TclError:
        return False
    return True


# ── Safe after() wrappers ────────────────────────────────────────
# Guard only a destroyed widget (TclError, or AttributeError from the
# Python 3.14 _tclCommands bug) -- not exceptions from *fn* itself.
_DESTROYED_WIDGET_ERRORS = (AttributeError, tk.TclError)


def _safe_after(widget, ms, fn):
    """Schedule *fn* after *ms* milliseconds, only if *widget* still exists."""

    def guarded():
        try:
            exists = widget.winfo_exists()
        except _DESTROYED_WIDGET_ERRORS:
            return
        if exists:
            fn()

    try:
        widget.after(ms, guarded)
    except _DESTROYED_WIDGET_ERRORS:
        pass


def _safe_after_idle(widget, fn):
    """Schedule *fn* via ``after_idle``, only if *widget* still exists."""

    def guarded():
        try:
            exists = widget.winfo_exists()
        except _DESTROYED_WIDGET_ERRORS:
            return
        if exists:
            fn()

    try:
        widget.after_idle(guarded)
    except _DESTROYED_WIDGET_ERRORS:
        pass


class Debouncer:
    """Call *fn* once, *delay_ms* after the last of a burst of calls.

    A new call replaces the pending one, and destroying *widget* cancels it.
    """

    def __init__(self, widget: Any, delay_ms: int, fn: Callable[[], object]) -> None:
        self._widget = widget
        self._delay_ms = delay_ms
        self._fn = fn
        self._job: str | None = None
        widget.bind("<Destroy>", self._on_destroy, add="+")

    def __call__(self, *_args: object) -> None:
        self.cancel()
        try:
            self._job = self._widget.after(self._delay_ms, self._run)
        except _DESTROYED_WIDGET_ERRORS:
            self._job = None

    def cancel(self) -> None:
        job, self._job = self._job, None
        if job is not None:
            try:
                self._widget.after_cancel(job)
            except _DESTROYED_WIDGET_ERRORS:
                pass

    def _run(self) -> None:
        self._job = None
        self._fn()

    def _on_destroy(self, event: Any) -> None:
        if event.widget is self._widget:
            self.cancel()


# ── Scrollable dropdown ─────────────────────────────────────────
class ScrollableDropdown(tk.Frame):
    """An OptionMenu replacement that scales to hundreds of entries.

    Native Tk menus cannot scroll: a category with 150+ modifiers posts a
    menu taller than the screen, entries below the bottom are unreachable
    except via keyboard, and a wheel event unposts the menu while selecting
    whatever is under the pointer (issue #72). This widget instead posts a
    borderless popup holding a scrollable Listbox, sized to the remaining
    screen space and flipped above the anchor when there is more room up
    there. The wheel scrolls, arrows move the highlight, Return commits,
    Escape or focus loss closes without selecting.

    ``items`` is a list of ``(value, label)`` pairs. ``variable`` is the
    StringVar holding the selected value; writing it from outside updates
    the displayed label.
    """

    POPUP_MARGIN = 8  # px gap between popup and screen edges
    ROW_PAD = 3  # extra px per listbox row
    MIN_ROWS = 1
    MAX_ROWS = 40

    def __init__(
        self,
        master,
        variable=None,
        items=None,
        width=26,
        bg=None,
        fg=None,
        activebg=None,
        font=None,
    ):
        super().__init__(master)
        self._items = list(items or [])
        self._var = variable if variable is not None else tk.StringVar(master=self)
        self._width = width
        # None means "follow the theme", resolved each time a popup opens.
        self._bg = bg
        self._fg = fg
        self._activebg = activebg
        font = font or (theme.UI_FONT, 9)
        self._font = font
        self._popup: tk.Toplevel | None = None
        self._lb: tk.Listbox | None = None
        self._closed_at = 0.0
        self._trace_id = None
        self.btn = tk.Button(
            self,
            text=self._display(self._var.get()),
            command=self._toggle,
            bg=bg or theme.BG_CARD,
            fg=fg or theme.TEXT,
            activebackground=activebg or theme.SEL_BG,
            font=font,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            anchor="w",
            width=width,
            cursor="hand2",
            padx=6,
        )
        self.btn.pack(fill="x", expand=True)
        self._register_trace()
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _display(self, value):
        for v, label in self._items:
            if v == value:
                return f"{label}  ▾"
        return f"{value}  ▾"

    def _register_trace(self):
        if self._trace_id is None:
            self._trace_id = self._var.trace_add("write", self._on_var_write)

    def _on_var_write(self, *_):
        if not self.winfo_exists():
            return
        self.btn.config(text=self._display(self._var.get()))

    def _on_destroy(self, *_):
        if self._trace_id is not None:
            try:
                self._var.trace_remove("write", self._trace_id)
            except tk.TclError:
                pass
            self._trace_id = None
        self._close_popup()

    def _toggle(self):
        if self._popup is not None and self._popup.winfo_exists():
            self._close_popup()
            return
        # The click that landed here first moved focus off the popup and
        # closed it via FocusOut; don't immediately reopen it.
        if time.monotonic() - self._closed_at < 0.15:
            return
        self._open_popup()

    def _open_popup(self):
        self._close_popup()
        if not self._items:
            return
        pop = tk.Toplevel(self)
        self._popup = pop
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)
        pop.configure(bg=theme.BORDER_G)
        lb = tk.Listbox(
            pop,
            bg=self._bg or theme.BG_CARD,
            fg=self._fg or theme.TEXT,
            selectbackground=self._activebg or theme.SEL_BG,
            selectforeground=theme.TEXT,
            font=self._font,
            relief="flat",
            highlightthickness=0,
            activestyle="none",
            exportselection=False,
            width=self._width,
        )
        sb = ThemedScrollbar(pop, orient="vertical", command=lb.yview)
        lb.configure(yscrollcommand=sb.set)
        for _v, label in self._items:
            lb.insert("end", label)
        lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._lb = lb

        def _wheel(e):
            if e.delta:
                lb.yview_scroll(int(-e.delta / 120), "units")
            elif e.num == 4:
                lb.yview_scroll(-1, "units")
            elif e.num == 5:
                lb.yview_scroll(1, "units")
            return "break"

        def _move(delta):
            sel = lb.curselection()
            idx = sel[0] if sel else -1 if delta > 0 else len(self._items)
            nxt = max(0, min(len(self._items) - 1, idx + delta))
            lb.selection_clear(0, "end")
            lb.selection_set(nxt)
            lb.see(nxt)
            return "break"

        lb.bind("<ButtonRelease-1>", lambda e: self._commit())
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            lb.bind(ev, _wheel)
            pop.bind(ev, _wheel)
        lb.bind("<Up>", lambda e: _move(-1))
        lb.bind("<Down>", lambda e: _move(1))
        lb.bind("<Return>", lambda e: self._commit())
        lb.bind("<KP_Enter>", lambda e: self._commit())
        lb.bind("<Escape>", lambda e: self._close_popup())
        pop.bind("<Escape>", lambda e: self._close_popup())
        pop.bind("<FocusOut>", self._on_popup_focus_out)

        # Size to the remaining screen space, flipping above the anchor
        # when there is more room there than below it.
        self.btn.update_idletasks()
        row_h = tkfont.Font(font=self._font).metrics("linespace") + self.ROW_PAD
        screen_h = self.winfo_screenheight()
        anchor_y = self.btn.winfo_rooty()
        below = screen_h - anchor_y - self.btn.winfo_height() - self.POPUP_MARGIN
        above = anchor_y - self.POPUP_MARGIN
        wanted = min(len(self._items), self.MAX_ROWS)
        rows_below = min(wanted, max(self.MIN_ROWS, int(below // row_h)))
        rows_above = min(wanted, max(self.MIN_ROWS, int(above // row_h)))
        if rows_below >= rows_above:
            rows, y = rows_below, anchor_y + self.btn.winfo_height()
        else:
            rows, y = rows_above, None
        lb.configure(height=rows)
        pop.update_idletasks()
        if y is None:
            y = max(self.POPUP_MARGIN, anchor_y - pop.winfo_reqheight())
        x = self.btn.winfo_rootx()
        x = max(
            self.POPUP_MARGIN,
            min(x, self.winfo_screenwidth() - pop.winfo_reqwidth() - self.POPUP_MARGIN),
        )
        pop.geometry(f"+{x}+{y}")

        cur = self._var.get()
        for i, (v, _label) in enumerate(self._items):
            if v == cur:
                lb.selection_set(i)
                lb.see(i)
                break
        lb.focus_force()

    def _commit(self):
        if self._lb is None:
            return
        sel = self._lb.curselection()
        if sel:
            self._var.set(self._items[sel[0]][0])
        self._close_popup()

    def _close_popup(self):
        pop = self._popup
        self._popup = None
        self._lb = None
        if pop is not None:
            try:
                if pop.winfo_exists():
                    pop.destroy()
            except tk.TclError:
                pass

    def _on_popup_focus_out(self, _e):
        pop = self._popup
        if pop is None:
            return
        try:
            focused = pop.focus_get()
        except tk.TclError:
            focused = None
        if focused is None or not (
            str(focused) == str(pop) or str(focused).startswith(str(pop) + ".")
        ):
            self._close_popup()
            self._closed_at = time.monotonic()


def fit_on_screen(
    window: tk.Misc, x: int, y: int, width: int, height: int, *, flip_x: int | None
) -> tuple[int, int]:
    """Move a popup that would leave the screen back onto it.

    A popup with no room on the right ends at ``flip_x`` instead when given.
    Tk only knows the first monitor's size, so a popup that starts on another
    one keeps its place.
    """
    screen_width, screen_height = (
        window.winfo_screenwidth(),
        window.winfo_screenheight(),
    )
    if not (0 <= x <= screen_width and 0 <= y <= screen_height):
        return x, y
    if x + width > screen_width:
        x = (screen_width if flip_x is None else flip_x) - width
    return max(0, x), max(0, min(y, screen_height - height))


def empty_frame(frame: tk.Frame) -> None:
    """Destroy everything in `frame` and let it shrink.

    A frame keeps its size when its last child goes, which leaves a blank gap."""
    for child in frame.winfo_children():
        child.destroy()
    frame.config(height=1)


# ── Dark tooltip ─────────────────────────────────────────────────
class Tooltip:
    """Show a dark tooltip after a short hover delay (1.2s by default)."""

    DELAY = 1200  # ms before showing
    # Every live tooltip, so a language switch can retranslate their text.
    live: weakref.WeakSet[Tooltip] = weakref.WeakSet()

    def __init__(self, widget, text, *, beside=False):
        """``beside`` shows it right of the widget's window, not below the widget."""
        self.widget = widget
        self.text = text
        self._beside = beside
        Tooltip.live.add(self)
        self._job = None
        self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._cancel, add="+")
        widget.bind("<Button>", self._cancel, add="+")

    def _schedule(self, _=None):
        self._cancel()
        self._job = self.widget.after(self.DELAY, self._show)

    def _cancel(self, _=None):
        if self._job:
            self.widget.after_cancel(self._job)
            self._job = None
        if self._tip:
            self._tip.destroy()
            self._tip = None

    def _show(self):
        if self._tip:
            return
        self._tip = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_attributes("-topmost", True)
        outer = tk.Frame(tw, bg=theme.BLUE, bd=1)
        outer.pack()
        tk.Label(
            outer,
            text=self.text,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_SOFT,
            font=(theme.UI_FONT, 9),
            padx=10,
            pady=5,
            justify="left",
            wraplength=260,
        ).pack()
        tw.update_idletasks()
        width, height = tw.winfo_reqwidth(), tw.winfo_reqheight()
        flip_x = None
        if self._beside:
            window = self.widget.winfo_toplevel()
            flip_x = window.winfo_rootx() - 6
            x = window.winfo_rootx() + window.winfo_width() + 6
            y = self.widget.winfo_rooty()
        else:
            x = self.widget.winfo_rootx() + (self.widget.winfo_width() - width) // 2
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        x, y = fit_on_screen(self.widget, x, y, width, height, flip_x=flip_x)
        tw.wm_geometry(f"+{x}+{y}")


__all__ = [
    "Debouncer",
    "Tooltip",
    "UnderlinedTabButton",
    "empty_frame",
    "fit_on_screen",
    "grab_when_visible",
    "_safe_after",
    "_safe_after_idle",
]
