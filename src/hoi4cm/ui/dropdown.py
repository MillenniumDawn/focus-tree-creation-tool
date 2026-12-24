"""Dropdown menus for the header row: hover switching, submenus and keys.

A click opens a menu. From then on the pointer alone moves between menus and
opens submenus, as in a native menu bar, and the arrow keys do the same.

The menu button keeps the keyboard focus while its menu is open, so the keys
are handled there and never reach the canvas shortcuts bound on the window.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from hoi4cm.ui import theme
from hoi4cm.ui.widgets import Tooltip, fit_on_screen

# Time the pointer rests on a row before its submenu opens, or before leaving
# the submenu's row closes it. It lets the pointer cut across other rows.
SUBMENU_DELAY = 180
MIN_WIDTH = 240


@dataclass(frozen=True)
class MenuItem:
    """One row. Without a command or a submenu it is shown but does nothing."""

    label: str
    command: Callable[[], object] | None = None
    keys: str = ""
    tip: str = ""
    item_key: str = ""
    submenu: tuple[MenuItem | None, ...] = ()

    @property
    def enabled(self) -> bool:
        return self.command is not None or bool(self.submenu)


# ``None`` is a separator line.
MenuItems = Sequence[MenuItem | None]


def next_enabled(items: Sequence[MenuItem], active: int | None, step: int) -> int:
    """The row an Up (-1) or Down (+1) key moves to, wrapping past the ends.

    Returns -1 when no row can be used.
    """
    index = active if active is not None else (-1 if step > 0 else 0)
    for _ in items:
        index = (index + step) % len(items)
        if items[index].enabled:
            return index
    return -1


class _Row:
    def __init__(self, item: MenuItem, widgets: list[Any]) -> None:
        self.item = item
        self.frame: tk.Frame = widgets[0]
        self.widgets = widgets

    def highlight(self, on: bool) -> None:
        for widget in self.widgets:
            widget.config(bg=theme.BG_HOVER if on else theme.BG_DARK)


class MenuPanel:
    """One open list of rows; a submenu is a second panel beside it."""

    def __init__(
        self, controller: MenuController, items: MenuItems, parent: MenuPanel | None
    ) -> None:
        self.controller = controller
        self.parent = parent
        self.child: MenuPanel | None = None
        self.child_index: int | None = None
        self.active: int | None = None
        self.rows: list[_Row] = []
        self._job: str | None = None
        # Where the pointer rested when the panel opened, until it moves.
        self._resting: tuple[int, int] | None = None
        self.window = tk.Toplevel(controller.app)
        self.window.withdraw()
        self.window.wm_overrideredirect(True)
        self.window.attributes("-topmost", True)
        preview = controller.preview_active
        self._inner = tk.Frame(
            self.window,
            bg=theme.BG_DARK,
            highlightthickness=3 if preview else 1,
            highlightbackground=theme.YELLOW if preview else theme.BORDER_G,
        )
        self._inner.pack(fill="both", expand=True)
        for item in items:
            if item is None:
                tk.Frame(self._inner, bg=theme.BORDER_G, height=1).pack(
                    fill="x", pady=2
                )
            else:
                self._add_row(item)
        controller.bind_keys(self.window)

    @property
    def items(self) -> list[MenuItem]:
        return [row.item for row in self.rows]

    def _add_row(self, item: MenuItem) -> None:
        index = len(self.rows)
        marked = self.controller.is_preview_item(item.item_key)
        frame = tk.Frame(
            self._inner,
            bg=theme.BG_DARK,
            highlightthickness=2 if marked else 0,
            highlightbackground=theme.YELLOW,
        )
        frame.pack(fill="x")
        color = theme.TEXT if item.enabled else theme.TEXT_FAINT
        button = tk.Button(
            frame,
            text=item.label,
            command=lambda: self.activate(index),
            bg=theme.BG_DARK,
            fg=color,
            font=(theme.UI_FONT, 9, "bold"),
            relief="flat",
            anchor="w",
            padx=16,
            pady=4,
            cursor="hand2" if item.enabled else "",
            bd=0,
            highlightthickness=0,
            takefocus=False,
            activebackground=theme.BG_HOVER if item.enabled else theme.BG_DARK,
            activeforeground=color,
        )
        button.pack(side="left", fill="x", expand=True)
        widgets: list[Any] = [frame, button]
        side_text = "▸" if item.submenu else item.keys
        if side_text:
            side = tk.Label(
                frame,
                text=side_text,
                bg=theme.BG_DARK,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8),
                padx=12,
            )
            side.pack(side="right")
            side.bind("<Button-1>", lambda _event: self.activate(index))
            widgets.append(side)
        for widget in widgets:
            widget.bind("<Enter>", lambda _event: self._hover(index))
            widget.bind("<Motion>", lambda _event: self._first_move(index))
        if item.tip:
            # Beside the panel, so it never covers the rows below.
            Tooltip(button, item.tip, beside=True)
        self.rows.append(_Row(item, widgets))
        if item.item_key:
            self.controller.register_row(item.item_key, frame)

    def show(self, x: int, y: int, *, flip_x: int | None = None) -> None:
        """Show the panel at ``x, y``, or left of ``flip_x`` without room."""
        self.window.update_idletasks()
        width = max(self.window.winfo_reqwidth(), MIN_WIDTH)
        height = self.window.winfo_reqheight()
        x, y = fit_on_screen(self.window, x, y, width, height, flip_x=flip_x)
        self.window.geometry(f"{width}x{height}+{x}+{y}")
        self._resting = self.window.winfo_pointerxy()
        self.window.deiconify()
        self.window.lift()

    def set_active(self, index: int | None) -> None:
        """Light one row, whether the pointer or a key chose it."""
        if self.active is not None:
            self.rows[self.active].highlight(False)
        self.active = index
        if index is not None:
            self.rows[index].highlight(True)

    def _first_move(self, index: int) -> None:
        if self._resting is not None:
            self._hover(index)

    def _hover(self, index: int) -> None:
        if self.controller.preview_active:
            return
        # A panel can open under a pointer at rest. That must not take the
        # highlight from the arrow keys.
        if self._resting == self.window.winfo_pointerxy():
            return
        self._resting = None
        self._cancel_job()
        if self.parent is not None:
            self.parent.keep_child()
        self.set_active(index if self.rows[index].item.enabled else None)
        if self.child_index != index:
            self._job = self.window.after(SUBMENU_DELAY, self._follow_pointer)

    def _follow_pointer(self) -> None:
        self._job = None
        self.close_child()
        if self.active is not None and self.rows[self.active].item.submenu:
            self.open_child(self.active)

    def keep_child(self) -> None:
        """The pointer reached the submenu, so keep it and its row lit."""
        self._cancel_job()
        self.set_active(self.child_index)

    def open_child(self, index: int) -> MenuPanel:
        self._cancel_job()
        if self.child is not None and self.child_index == index:
            return self.child
        self.close_child()
        row = self.rows[index]
        self.child = MenuPanel(self.controller, row.item.submenu, self)
        self.child_index = index
        self.window.update_idletasks()
        left = self.window.winfo_rootx()
        self.child.show(
            left + self.window.winfo_width() - 2,
            row.frame.winfo_rooty() - 1,
            flip_x=left + 2,
        )
        return self.child

    def close_child(self) -> None:
        if self.child is not None:
            self.child.close()
        self.child = None
        self.child_index = None

    def activate(self, index: int) -> None:
        """Run a row's command, or open its submenu."""
        item = self.rows[index].item
        if self.controller.preview_active or not item.enabled:
            return
        if item.submenu:
            self.set_active(index)
            self.open_child(index)
            return
        command = item.command
        self.controller.close()
        if command is not None:
            self.controller.app.after(10, command)

    def _cancel_job(self) -> None:
        if self._job is not None:
            self.window.after_cancel(self._job)
            self._job = None

    def close(self) -> None:
        self._cancel_job()
        self.close_child()
        try:
            self.window.destroy()
        except tk.TclError:
            pass


class MenuController:
    """The header's menus: at most one is open, and tutorial previews run nothing."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.buttons: dict[str, tk.Button] = {}
        self.preview_active = False
        self._items: dict[str, Callable[[], MenuItems]] = {}
        self._rows: dict[str, tk.Widget] = {}
        self._preview_items: frozenset[str] = frozenset()
        self._open_key: str | None = None
        self._panel: MenuPanel | None = None
        self._previous_focus: tk.Misc | None = None
        app.bind("<Button-1>", self._click_elsewhere, add="+")

    @property
    def is_open(self) -> bool:
        return self._panel is not None

    @property
    def menu_keys(self) -> tuple[str, ...]:
        return tuple(self._items)

    def add_menu(
        self, key: str, button: tk.Button, items: Callable[[], MenuItems]
    ) -> None:
        """Attach a menu to ``button``. ``items`` runs at each opening, so a
        language switch reaches the rows."""
        self.buttons[key] = button
        self._items[key] = items
        button.config(command=lambda: self.toggle(key))
        button.bind("<Enter>", lambda _event: self._enter_button(key))
        button.bind("<Leave>", lambda _event: self._paint(key))
        button.bind("<FocusOut>", self._focus_left, add="+")
        self.bind_keys(button)

    def register_row(self, item_key: str, row: tk.Widget) -> None:
        self._rows[item_key] = row

    def is_preview_item(self, item_key: str) -> bool:
        return self.preview_active and item_key in self._preview_items

    # ── Opening and closing ─────────────────────────────────────

    def toggle(self, key: str) -> None:
        if self.preview_active:
            return
        if self._open_key == key:
            self.close()
        else:
            self.open(key)

    def open(self, key: str) -> None:
        self._show(key)
        button = self.buttons[key]
        if self._previous_focus is None:
            self._previous_focus = self.app.focus_get()
        button.focus_set()

    def _show(self, key: str) -> None:
        self._close_panel()
        self._open_key = key
        self._panel = MenuPanel(self, self._items[key](), None)
        button = self.buttons[key]
        button.update_idletasks()
        self._panel.show(
            button.winfo_rootx(), button.winfo_rooty() + button.winfo_height()
        )
        self._paint(key)

    def show_preview(
        self, menu_key: str, item_keys: tuple[str, ...]
    ) -> list[tk.Widget]:
        """Open *menu_key* for the tutorial without letting its commands run."""
        self.close()
        if menu_key not in self._items:
            return []
        self.preview_active = True
        self._preview_items = frozenset(item_keys)
        self._show(menu_key)
        panel = self._panel
        if panel is not None:
            for index, item in enumerate(panel.items):
                if any(sub and sub.item_key in item_keys for sub in item.submenu):
                    panel.set_active(index)
                    panel.open_child(index)
                    break
        return [self._rows[key] for key in item_keys if key in self._rows]

    def close(self) -> None:
        had_focus = self._has_focus()
        self._close_panel()
        self.preview_active = False
        self._preview_items = frozenset()
        previous, self._previous_focus = self._previous_focus, None
        if had_focus and previous is not None:
            try:
                previous.focus_set()
            except tk.TclError:
                pass

    def _close_panel(self) -> None:
        panel, self._panel = self._panel, None
        key, self._open_key = self._open_key, None
        self._rows.clear()
        if panel is not None:
            panel.close()
        if key is not None:
            self._paint(key)

    def _paint(self, key: str, *, hover: bool = False) -> None:
        opened = self._open_key == key
        try:
            self.buttons[key].config(
                bg=theme.BG_HOVER if opened else theme.BG_DEEP,
                fg=theme.TEXT if opened or hover else theme.TEXT_DIM,
            )
        except tk.TclError:
            pass

    # ── Pointer and focus ───────────────────────────────────────

    def _enter_button(self, key: str) -> None:
        if self.is_open and not self.preview_active and self._open_key != key:
            self.open(key)
        self._paint(key, hover=True)

    def _click_elsewhere(self, event: Any) -> None:
        # The buttons toggle their own menu when the click is released.
        if not self.is_open or self.preview_active or self._owns(event.widget):
            return
        self.close()

    def _owns(self, widget: object) -> bool:
        path = str(widget)
        panel = self._panel
        while panel is not None:
            window = str(panel.window)
            if path == window or path.startswith(window + "."):
                return True
            panel = panel.child
        return any(path == str(button) for button in self.buttons.values())

    def _has_focus(self) -> bool:
        try:
            widget = self.app.focus_get()
        except KeyError, tk.TclError:
            return False
        return widget is not None and self._owns(widget)

    def _focus_left(self, _event: Any) -> None:
        if self.is_open and not self.preview_active:
            # Windows moves the focus to the panel on a click inside it.
            self.app.after(100, self._close_without_focus)

    def _close_without_focus(self) -> None:
        if self.is_open and not self.preview_active and not self._has_focus():
            self.close()

    # ── Keys ────────────────────────────────────────────────────

    def bind_keys(self, widget: tk.Misc) -> None:
        actions: dict[str, Callable[[], None]] = {
            "<Up>": lambda: self._move(-1),
            "<Down>": lambda: self._move(1),
            "<Left>": self._key_left,
            "<Right>": self._key_right,
            "<Return>": self._key_activate,
            "<space>": self._key_activate,
            "<Escape>": self._key_escape,
        }
        for sequence, action in actions.items():

            def handle(_event: Any, run: Callable[[], None] = action) -> str | None:
                if not self.is_open or self.preview_active:
                    return None
                run()
                return "break"

            widget.bind(sequence, handle)

    def _deepest(self) -> MenuPanel:
        panel = self._panel
        assert panel is not None  # the key handlers check is_open
        while panel.child is not None and panel.child.active is not None:
            panel = panel.child
        return panel

    def _move(self, step: int) -> None:
        panel = self._deepest()
        index = next_enabled(panel.items, panel.active, step)
        if index >= 0:
            panel.close_child()
            panel.set_active(index)

    def _key_right(self) -> None:
        panel = self._deepest()
        if panel.active is not None and panel.items[panel.active].submenu:
            self._enter_child(panel, panel.active)
        else:
            self._step_menu(1)

    def _key_left(self) -> None:
        panel = self._deepest()
        if panel.parent is not None:
            panel.parent.close_child()
        else:
            self._step_menu(-1)

    def _key_activate(self) -> None:
        panel = self._deepest()
        if panel.active is None:
            return
        if panel.items[panel.active].submenu:
            self._enter_child(panel, panel.active)
        else:
            panel.activate(panel.active)

    def _key_escape(self) -> None:
        panel = self._deepest()
        if panel.parent is not None:
            panel.parent.close_child()
        else:
            self.close()

    @staticmethod
    def _enter_child(panel: MenuPanel, index: int) -> None:
        child = panel.open_child(index)
        first = next_enabled(child.items, None, 1)
        if first >= 0:
            child.set_active(first)

    def _step_menu(self, step: int) -> None:
        keys = self.menu_keys
        if self._open_key in keys:
            self.open(keys[(keys.index(self._open_key) + step) % len(keys)])


__all__ = ["MenuController", "MenuItem", "MenuItems", "MenuPanel", "next_enabled"]
