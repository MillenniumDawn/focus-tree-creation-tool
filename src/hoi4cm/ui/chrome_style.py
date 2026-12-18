"""App-wide widget polish that individual call sites never had to opt into.

Tk's classic widgets draw a 1 px focus ring in ``highlightbackground`` even
when they are not focused. Its default is the platform's light button face, so
on a dark theme every Button, Radiobutton and Checkbutton that did not set it
gets a pale box around it. The native radio and check indicators are drawn in
system colors too, which leaves light, jagged rings on dark panels. And on
Windows ``tk.Scrollbar`` is native and ignores every color option.

``install`` fixes all three in one place, for widgets that already exist and
every one created later, including dialogs:

* the unfocused ring takes the parent's background, so it disappears, while
  the focused ring keeps the theme's ``BLUE``;
* radio and check indicators become antialiased images in theme colors;
* ``ThemedScrollbar`` takes ``tk.Scrollbar``'s arguments and draws a themed
  ``ttk.Scrollbar``; every call site uses it.

``refresh`` redraws the indicator images after a theme switch. The ring colors
and ttk styles follow the switch through the normal recolor pass.
"""

from __future__ import annotations

import struct
import tkinter as tk
import zlib
from tkinter import ttk
from typing import Any, overload

from hoi4cm.ui import theme

_POLISHED = "_hoi4cm_polished"
_CLASSES = ("Button", "Radiobutton", "Checkbutton", "Entry", "Spinbox", "Listbox")
_images: dict[str, tk.PhotoImage] = {}
_size = 14


# ── Indicator images ─────────────────────────────────────────────────
def _rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def _png(width: int, height: int, pixels: list[tuple[int, int, int, int]]) -> bytes:
    rows = b"".join(
        b"\x00"
        + b"".join(struct.pack("4B", *pixels[y * width + x]) for x in range(width))
        for y in range(height)
    )

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def _render(size: int, gap: int, layers) -> bytes:
    """Rasterise *layers* (inside(x, y) -> bool, color) with 4x4 supersampling.

    Later layers paint over earlier ones. *gap* transparent columns on the
    right separate the indicator from its label, which Tk has no option for.
    """
    width = size + gap
    pixels = []
    samples = 4
    for py in range(size):
        for px in range(width):
            acc = [0.0, 0.0, 0.0, 0.0]
            for sy in range(samples):
                for sx in range(samples):
                    x = (px + (sx + 0.5) / samples) / size
                    y = (py + (sy + 0.5) / samples) / size
                    color = None
                    for inside, rgb in layers:
                        if inside(x, y):
                            color = rgb
                    if color is not None:
                        acc[0] += color[0]
                        acc[1] += color[1]
                        acc[2] += color[2]
                        acc[3] += 1
            n = acc[3]
            if n:
                pixels.append(
                    (
                        round(acc[0] / n),
                        round(acc[1] / n),
                        round(acc[2] / n),
                        round(255 * n / samples**2),
                    )
                )
            else:
                pixels.append((0, 0, 0, 0))
    return _png(width, size, pixels)


def _circle(radius: float):
    return lambda x, y: (x - 0.5) ** 2 + (y - 0.5) ** 2 <= radius**2


def _box(inset: float, corner: float):
    lo, hi = inset, 1 - inset

    def inside(x, y):
        if not (lo <= x <= hi and lo <= y <= hi):
            return False
        cx = min(max(x, lo + corner), hi - corner)
        cy = min(max(y, lo + corner), hi - corner)
        return (x - cx) ** 2 + (y - cy) ** 2 <= corner**2

    return inside


def _tick(x, y):
    # Two strokes of a check mark, as distance-to-segment tests.
    def seg(ax, ay, bx, by, w):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        return (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2 <= w * w

    return seg(0.26, 0.52, 0.43, 0.69, 0.075) or seg(0.43, 0.69, 0.75, 0.33, 0.075)


def _indicator_data() -> dict[str, bytes]:
    ring = _rgb(theme.TEXT_DIM)
    fill = _rgb(theme.BG_CARD)
    accent = _rgb(theme.BLUE)
    mark = _rgb(theme.GOLD_LT)
    gap = max(4, _size // 3)
    return {
        "radio_off": _render(
            _size, gap, [(_circle(0.47), ring), (_circle(0.36), fill)]
        ),
        "radio_on": _render(
            _size,
            gap,
            [(_circle(0.47), accent), (_circle(0.36), fill), (_circle(0.22), accent)],
        ),
        "check_off": _render(
            _size, gap, [(_box(0.03, 0.18), ring), (_box(0.13, 0.1), fill)]
        ),
        "check_on": _render(_size, gap, [(_box(0.03, 0.18), accent), (_tick, mark)]),
    }


def _ensure_images(root: tk.Misc) -> None:
    for name, data in _indicator_data().items():
        image = _images.get(name)
        if image is None:
            _images[name] = tk.PhotoImage(master=root, data=data, format="png")
        else:
            image.configure(data=data, format="png")


# ── Per-widget polish ────────────────────────────────────────────────
def _parent_bg(widget: tk.Misc) -> str | None:
    parent = widget.master
    while parent is not None:
        try:
            return str(parent.cget("bg"))
        except tk.TclError:
            parent = parent.master
    return None


def _is_default(widget: tk.Misc, option: str) -> bool:
    try:
        spec = widget.configure(option)
    except tk.TclError:
        return False
    return str(spec[3]) == str(spec[4])  # default == current


def polish(widget: Any) -> None:
    """Fix one widget's ring and indicator; safe to call more than once."""
    if getattr(widget, _POLISHED, False):
        return
    setattr(widget, _POLISHED, True)
    if _is_default(widget, "highlightbackground"):
        bg = _parent_bg(widget)
        if bg:
            widget.configure(highlightbackground=bg)
    if _is_default(widget, "highlightcolor"):
        widget.configure(highlightcolor=theme.BLUE)
    cls = widget.winfo_class()
    if cls not in ("Radiobutton", "Checkbutton"):
        return
    if not int(widget.cget("indicatoron")):
        return  # already a pill or toolbar toggle
    kind = "radio" if cls == "Radiobutton" else "check"
    bg = widget.cget("bg")
    widget.configure(
        indicatoron=False,
        image=_images[f"{kind}_off"],
        selectimage=_images[f"{kind}_on"],
        compound="left",
        bd=0,
        relief="flat",
        offrelief="flat",
        overrelief="flat",
        selectcolor=bg,
        anchor="w",
        padx=2,
    )


def _on_map(event: tk.Event) -> None:
    try:
        polish(event.widget)
    except tk.TclError:
        pass


def _polish_tree(root: tk.Misc) -> None:
    stack = [root]
    while stack:
        widget = stack.pop()
        if widget.winfo_class() in _CLASSES:
            try:
                polish(widget)
            except tk.TclError:
                pass
        stack.extend(widget.winfo_children())


# ── Themed scrollbars and comboboxes ─────────────────────────────────
_TK_ONLY = {
    "bg",
    "background",
    "troughcolor",
    "activebackground",
    "highlightthickness",
    "highlightbackground",
    "highlightcolor",
    "bd",
    "borderwidth",
    "relief",
    "elementborderwidth",
    "width",
    "activerelief",
    "jump",
    "repeatdelay",
    "repeatinterval",
}


class ThemedScrollbar(ttk.Scrollbar):
    """``tk.Scrollbar``'s signature, drawn by the themed ttk style."""

    def __init__(self, master=None, cnf=None, **kw):
        kw = {**(cnf or {}), **kw}
        orient = kw.get("orient", "vertical")
        kw = {k: v for k, v in kw.items() if k not in _TK_ONLY}
        kw.setdefault(
            "style",
            (
                "Vertical.TScrollbar"
                if str(orient).startswith("v")
                else "Horizontal.TScrollbar"
            ),
        )
        super().__init__(master, **kw)

    @overload
    def configure(
        self, cnf: dict[str, Any] | None = None, **kw: Any
    ) -> dict[str, tuple[str, str, str, Any, Any]] | None: ...

    @overload
    def configure(self, cnf: str) -> tuple[str, str, str, Any, Any]: ...

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, str):
            return super().configure(cnf)
        kw = {k: v for k, v in {**(cnf or {}), **kw}.items() if k not in _TK_ONLY}
        return super().configure(**kw) if kw else super().configure()

    config = configure


def _configure_ttk(root: tk.Misc) -> None:
    style = ttk.Style(root)
    for name in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(
            name,
            background=theme.BORDER_G,
            troughcolor=theme.BG_PANEL,
            bordercolor=theme.BG_PANEL,
            lightcolor=theme.BORDER_G,
            darkcolor=theme.BORDER_G,
            arrowcolor=theme.TEXT_MUTED,
            gripcount=0,
            arrowsize=12,
        )
        style.map(name, background=[("active", theme.TEXT_FAINT)])
    style.configure(
        "TCombobox",
        fieldbackground=theme.BG_CARD,
        background=theme.BG_CARD,
        foreground=theme.TEXT,
        arrowcolor=theme.TEXT_MUTED,
        bordercolor=theme.BORDER_G,
        lightcolor=theme.BG_CARD,
        darkcolor=theme.BG_CARD,
        selectbackground=theme.BG_CARD,
        selectforeground=theme.TEXT,
        padding=(6, 3),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", theme.BG_CARD)],
        foreground=[("readonly", theme.TEXT)],
        background=[("active", theme.BG_HOVER), ("readonly", theme.BG_CARD)],
        bordercolor=[("focus", theme.BLUE)],
        arrowcolor=[("active", theme.TEXT)],
    )
    root.option_add("*TCombobox*Listbox.background", theme.BG_CARD)
    root.option_add("*TCombobox*Listbox.foreground", theme.TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", theme.SEL_BG)
    root.option_add("*TCombobox*Listbox.selectForeground", theme.GOLD_LT)
    root.option_add("*TCombobox*Listbox.font", (theme.UI_FONT, 10))


# ── Entry points ─────────────────────────────────────────────────────
def install(root: tk.Misc) -> None:
    """Polish every current and future widget under *root*."""
    global _size
    scale = root.winfo_fpixels("1i") / 96
    _size = max(12, round(14 * scale))
    _ensure_images(root)
    # Only clam honours field and arrow colors; vista and aqua ignore them.
    # Set once, before any other style is configured, so none is lost.
    ttk.Style(root).theme_use("clam")
    _configure_ttk(root)
    for cls in _CLASSES:
        root.bind_class(cls, "<Map>", _on_map, add="+")
    _polish_tree(root)


def refresh(root: tk.Misc) -> None:
    """Redraw the indicator images and ttk styles in the current theme."""
    _ensure_images(root)
    _configure_ttk(root)


__all__ = ["ThemedScrollbar", "install", "polish", "refresh"]
