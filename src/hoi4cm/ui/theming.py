"""Switch the running app to another theme without rebuilding any window.

``theme.apply_theme`` rebinds the roles, which covers everything built or drawn
afterwards. This module recolors what already exists: every widget, canvas
item, text tag, menu entry and ttk style that still shows an old role color.
Colors that are not role values, such as the in-game previews, stay put.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator, Mapping
from tkinter import ttk
from typing import Any

from hoi4cm.core.logger import get_logger
from hoi4cm.ui import theme

log = get_logger("theming")

WIDGET_OPTIONS = (
    "background",
    "foreground",
    "activebackground",
    "activeforeground",
    "disabledforeground",
    "disabledbackground",
    "readonlybackground",
    "highlightbackground",
    "highlightcolor",
    "insertbackground",
    "selectbackground",
    "selectforeground",
    "selectcolor",
    "troughcolor",
)
ITEM_OPTIONS = (
    "fill",
    "outline",
    "activefill",
    "activeoutline",
    "disabledfill",
    "disabledoutline",
)
TAG_OPTIONS = ("background", "foreground", "selectbackground", "selectforeground")
MENU_OPTIONS = (
    "background",
    "foreground",
    "activebackground",
    "activeforeground",
    "selectcolor",
)
# The app's own ttk styles and the color options each one sets.
TTK_STYLES = {
    "Project.Treeview": ("background", "fieldbackground", "foreground"),
    "Project.Vertical.TScrollbar": (
        "background",
        "troughcolor",
        "arrowcolor",
        "bordercolor",
        "lightcolor",
        "darkcolor",
    ),
    "Val.Treeview": ("background", "fieldbackground", "foreground"),
    "Val.Treeview.Heading": ("background", "foreground"),
}


def _swap(value: object, mapping: Mapping[str, str]) -> str | None:
    """The new color for *value*, or None when it is not an old role color."""
    return mapping.get(str(value).lower())


def walk(root: tk.Misc) -> Iterator[tk.Misc]:
    """Every widget under *root*, Toplevels and withdrawn windows included."""
    stack = [root]
    while stack:
        widget = stack.pop()
        yield widget
        stack.extend(widget.winfo_children())


def _recolor_options(get, set_, options, mapping) -> None:
    for option in options:
        try:
            new = _swap(get(option), mapping)
        except tk.TclError:
            continue  # this widget or item type has no such option
        if new is not None:
            set_(option, new)


def recolor_widget(widget: tk.Misc, mapping: Mapping[str, str]) -> None:
    """Recolor one widget and, for canvases, texts and menus, its contents."""
    _recolor_options(
        widget.cget,
        lambda option, new: widget.configure({option: new}),
        WIDGET_OPTIONS,
        mapping,
    )
    if isinstance(widget, tk.Canvas):
        for item in widget.find_all():
            _recolor_options(
                lambda option, i=item: widget.itemcget(i, option),
                lambda option, new, i=item: widget.itemconfigure(i, {option: new}),
                ITEM_OPTIONS,
                mapping,
            )
    elif isinstance(widget, tk.Text):
        for tag in widget.tag_names():
            _recolor_options(
                lambda option, t=tag: widget.tag_cget(t, option),
                lambda option, new, t=tag: widget.tag_configure(t, {option: new}),
                TAG_OPTIONS,
                mapping,
            )
    elif isinstance(widget, tk.Menu):
        last = widget.index("end")
        for index in range(0 if last is None else last + 1):
            _recolor_options(
                lambda option, i=index: widget.entrycget(i, option),
                lambda option, new, i=index: widget.entryconfigure(i, {option: new}),
                MENU_OPTIONS,
                mapping,
            )
    elif isinstance(widget, ttk.Treeview):
        tags = {
            tag for item in _tree_items(widget) for tag in widget.item(item, "tags")
        }
        for tag in tags:
            _recolor_options(
                lambda option, t=tag: widget.tag_configure(t, option),
                lambda option, new, t=tag: widget.tag_configure(t, **{option: new}),
                TAG_OPTIONS[:2],
                mapping,
            )


def _tree_items(tree: ttk.Treeview) -> Iterator[str]:
    stack = list(tree.get_children(""))
    while stack:
        item = stack.pop()
        yield item
        stack.extend(tree.get_children(item))


def recolor_styles(root: tk.Misc, mapping: Mapping[str, str]) -> None:
    """Recolor the app's ttk styles, plain settings and state maps alike."""
    style = ttk.Style(root)
    for name, options in TTK_STYLES.items():
        for option in options:
            new = _swap(style.lookup(name, option), mapping)
            if new is not None:
                style.configure(name, **{option: new})
            states = style.map(name, option)
            if states:
                # Each spec is (state, ..., value); only the value can change.
                remapped: Any = [
                    (*spec[:-1], _swap(spec[-1], mapping) or spec[-1])
                    for spec in states
                ]
                style.map(name, **{option: remapped})


def recolor_tree(root: tk.Misc, mapping: Mapping[str, str]) -> int:
    """Recolor every widget under *root*; return how many were visited."""
    count = 0
    for widget in walk(root):
        try:
            recolor_widget(widget, mapping)
        except tk.TclError:
            log.debug("skipped a widget destroyed mid-recolor", exc_info=True)
        count += 1
    recolor_styles(root, mapping)
    return count


def switch_theme(root: tk.Misc, theme_id: object) -> str:
    """Make *theme_id* current and recolor *root*'s live widgets to match.

    Returns the theme id actually applied, the default for an unknown one.
    """
    mapping = theme.apply_theme(theme_id)
    if mapping:
        recolor_tree(root, mapping)
    return theme.current_theme_id()


__all__ = [
    "recolor_styles",
    "recolor_tree",
    "recolor_widget",
    "switch_theme",
    "walk",
]
