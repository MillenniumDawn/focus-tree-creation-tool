"""Every keyboard shortcut of the main window, in one table.

The table drives the key bindings (``bind_shortcuts``), the key hints in the
menus (``hint``) and the Help > Keyboard Shortcuts window
(``open_shortcuts_dialog``), so a shortcut cannot be bound without being shown,
or shown without being bound. ``tests/test_shortcuts.py`` also holds the user
guide's shortcut page to it.

Each ``Ctrl`` shortcut is bound for both letter cases, so it still works with
Caps Lock on, and on macOS for the Command key as well.
"""

from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from hoi4cm.core.i18n import tr
from hoi4cm.ui import theme

# Scopes: "app" always runs; "tree" edits the tree, so it waits while the
# Settings page covers it; "canvas" is a key that a field uses for its text, so it
# also waits while the user types there.
APP, TREE, CANVAS = "app", "tree", "canvas"

GROUPS: tuple[tuple[str, Callable[[], str]], ...] = (
    ("project", lambda: tr("shortcuts.group.project", "Project")),
    ("edit", lambda: tr("shortcuts.group.edit", "Editing")),
    ("view", lambda: tr("shortcuts.group.view", "View")),
    ("help", lambda: tr("shortcuts.group.help", "Help")),
)

_KEYSYMS = {",": "comma", "/": "slash", "Del": "Delete"}
_TYPING = (tk.Entry, tk.Text, tk.Spinbox, tk.Listbox)
# The bits of these keys in the state of an event. Only a Mac has Command: on the
# other systems its bit is Alt or Num Lock.
_CONTROL, _COMMAND = 0x0004, 0x0008


@dataclass(frozen=True)
class Shortcut:
    """One action and the keys that run it; the first key is the one shown."""

    id: str
    keys: tuple[str, ...]
    group: str
    # Called, not stored, so the label follows a live language switch.
    label: Callable[[], str]
    scope: str = APP
    # False for keys another widget binds itself; they are listed, not bound here.
    bound: bool = True


SHORTCUTS: tuple[Shortcut, ...] = (
    Shortcut(
        "new_tree", ("Ctrl+N",), "project", lambda: tr("menu.new_tree", "New Tree")
    ),
    Shortcut(
        "load", ("Ctrl+O",), "project", lambda: tr("menu.load_project", "Load Project")
    ),
    Shortcut(
        "save", ("Ctrl+S",), "project", lambda: tr("menu.save_project", "Save Project")
    ),
    Shortcut(
        "save_as",
        ("Ctrl+Shift+S",),
        "project",
        lambda: tr("menu.save_project_as", "Save Project As"),
    ),
    Shortcut(
        "validate",
        ("Ctrl+Shift+V",),
        "project",
        lambda: tr("menu.validate_tree", "Validate Tree"),
    ),
    Shortcut(
        "export", ("Ctrl+E",), "project", lambda: tr("menu.export_txt", "Export .txt")
    ),
    Shortcut(
        "export_mod",
        ("Ctrl+Shift+E",),
        "project",
        lambda: tr("menu.export_mod", "Export to Mod"),
    ),
    Shortcut("undo", ("Ctrl+Z",), "edit", lambda: tr("menu.undo", "Undo"), TREE),
    Shortcut(
        "redo",
        ("Ctrl+Y", "Ctrl+Shift+Z"),
        "edit",
        lambda: tr("menu.redo", "Redo"),
        TREE,
    ),
    Shortcut(
        "duplicate",
        ("Ctrl+D",),
        "edit",
        lambda: tr("menu.duplicate_focus", "Duplicate Focus"),
        CANVAS,
    ),
    Shortcut(
        "select_all",
        ("Ctrl+A",),
        "edit",
        lambda: tr("menu.select_all", "Select All"),
        CANVAS,
    ),
    Shortcut(
        "delete",
        ("Del",),
        "edit",
        lambda: tr("menu.delete_selected", "Delete Selected"),
        CANVAS,
    ),
    Shortcut(
        "search",
        ("Ctrl+F",),
        "edit",
        lambda: tr("menu.search_focuses", "Search Focuses"),
    ),
    Shortcut(
        "move",
        ("Arrows",),
        "edit",
        lambda: tr("shortcuts.move", "Move the selection one cell"),
        bound=False,
    ),
    Shortcut(
        "spotlight",
        ("Shift+F10", "Menu"),
        "edit",
        lambda: tr("shortcuts.spotlight", "Open the Spotlight for the selected focus"),
        bound=False,
    ),
    Shortcut(
        "close_editor",
        ("Esc",),
        "edit",
        lambda: tr(
            "shortcuts.close_editor",
            "Close the Spotlight, editor or menu, cancel Mutex, "
            "or clear a multi-selection",
        ),
        bound=False,
    ),
    Shortcut(
        "toggle_grid",
        ("G",),
        "view",
        lambda: tr("menu.toggle_grid", "Toggle Grid"),
        CANVAS,
    ),
    Shortcut(
        "toggle_minimap",
        ("M",),
        "view",
        lambda: tr("menu.toggle_minimap", "Toggle Minimap"),
        CANVAS,
    ),
    Shortcut(
        "toggle_focus_list",
        ("F",),
        "view",
        lambda: tr("menu.toggle_focus_list", "Toggle Focus List"),
        CANVAS,
    ),
    Shortcut(
        "fit_all",
        ("0",),
        "view",
        lambda: tr("menu.fit_all_focuses", "Fit All Focuses"),
        CANVAS,
    ),
    Shortcut(
        "tutorial", ("F1",), "help", lambda: tr("menu.start_tutorial", "Start Tutorial")
    ),
    Shortcut(
        "shortcuts",
        ("Ctrl+/",),
        "help",
        lambda: tr("menu.keyboard_shortcuts", "Keyboard Shortcuts"),
    ),
    Shortcut(
        "settings", ("Ctrl+,",), "help", lambda: tr("menu.settings_dots", "Settings...")
    ),
)
BY_ID: dict[str, Shortcut] = {shortcut.id: shortcut for shortcut in SHORTCUTS}


def is_mac(platform: str | None = None) -> bool:
    return (platform or sys.platform) == "darwin"


def display(key: str, platform: str | None = None) -> str:
    """*key* as the user reads it: ``Cmd`` for ``Ctrl`` on macOS."""
    if key == "Arrows":
        return tr("shortcuts.arrow_keys", "Arrow keys")
    if is_mac(platform):
        return key.replace("Ctrl+", "Cmd+")
    return key


def ctrl_held(state: int, platform: str | None = None) -> bool:
    """Whether Ctrl was down during an event, or Command on macOS."""
    return bool(state & (_CONTROL | _COMMAND if is_mac(platform) else _CONTROL))


def hint(shortcut_id: str, platform: str | None = None) -> str:
    """The key hint a menu shows beside *shortcut_id*'s item."""
    return display(BY_ID[shortcut_id].keys[0], platform)


def sequences(key: str, platform: str | None = None) -> list[str]:
    """The Tk event sequences that *key* ("Ctrl+Shift+S", "G", "F1") binds.

    A letter is bound in both cases, so Caps Lock does not disable it. On
    macOS a ``Ctrl`` key is also bound with Command, and ``Del`` with the key that
    a Mac calls Delete.
    """
    if key == "Del" and is_mac(platform):
        return ["<Delete>", "<BackSpace>"]
    *mods, name = key.split("+") if key != "+" else [key]
    keysym = _KEYSYMS.get(name, name)
    keysyms = (
        [keysym.lower(), keysym.upper()]
        if len(keysym) == 1 and keysym.isalpha()
        else [keysym]
    )
    tk_mods = ["Control" if mod == "Ctrl" else mod for mod in mods]
    variants = [tk_mods]
    if "Control" in tk_mods and is_mac(platform):
        variants.append(["Command" if mod == "Control" else mod for mod in tk_mods])
    out = []
    for prefix in variants:
        for sym in keysyms:
            # A bare digit needs KeyPress: "<1>" would be a mouse button.
            parts = prefix or (["KeyPress"] if len(sym) == 1 else [])
            out.append("<" + "-".join([*parts, sym]) + ">")
    return out


def bind_shortcuts(
    root: tk.Misc,
    actions: Mapping[str, Callable[[], object]],
    *,
    blocked: Callable[[], bool] = lambda: False,
    platform: str | None = None,
) -> list[str]:
    """Bind every table shortcut on *root* to its action; return the sequences.

    *actions* maps each bound shortcut's id to what it runs, and must cover
    every one of them and nothing else. *blocked* says when tree keys wait,
    such as while the Settings page covers the tree.
    """
    wanted = {shortcut.id for shortcut in SHORTCUTS if shortcut.bound}
    if set(actions) != wanted:
        raise ValueError(
            f"missing {sorted(wanted - set(actions))}, "
            f"unknown {sorted(set(actions) - wanted)}"
        )
    # On Linux, Tk pastes with Ctrl+Y, so in a field it would paste and then redo.
    root.event_delete("<<Paste>>", "<Control-y>", "<Control-Lock-Y>")
    root.event_add("<<Redo>>", "<Control-y>", "<Control-Lock-Y>")
    bound = []
    for shortcut in SHORTCUTS:
        if not shortcut.bound:
            continue
        handler = _handler(shortcut.scope, actions[shortcut.id], blocked)
        for key in shortcut.keys:
            for sequence in sequences(key, platform):
                root.bind(sequence, handler)
                bound.append(sequence)
    return bound


def bind_text_keys(root: tk.Misc, platform: str | None = None) -> None:
    """Change the keys of Tk's text fields that don't fit the shortcuts."""
    # Tk doesn't have it on Windows. On a Mac it waits for a small z, but with Shift the
    # Mac sends a capital one.
    root.event_add("<<Redo>>", *sequences("Ctrl+Shift+Z", platform))
    if is_mac(platform):
        root.event_add("<<Redo>>", *sequences("Ctrl+Y", platform))
        return
    # On Linux, Tk moves the cursor to the start of the line instead.
    root.event_delete("<<LineStart>>", "<Control-a>", "<Control-Lock-A>")
    root.event_add("<<SelectAll>>", "<Control-a>", "<Control-Lock-A>")
    # Tk has these from Emacs: one deletes a character, the other adds a line.
    for widget_class in ("Entry", "Text", "Spinbox", "TEntry", "TCombobox", "TSpinbox"):
        root.unbind_class(widget_class, "<Control-d>")
    root.unbind_class("Text", "<Control-o>")


def bind_in_editor(window: tk.Misc, root: tk.Misc) -> None:
    """Give the window that edits a focus the keys that *root* got from the table.

    It saves, undoes and redoes by itself, and the keys of the view don't belong there.
    """
    for shortcut in SHORTCUTS:
        if (
            shortcut.bound
            and shortcut.group != "view"
            and shortcut.id not in ("save", "undo", "redo")
        ):
            for key in shortcut.keys:
                for sequence in sequences(key):
                    window.bind(sequence, root.bind(sequence))


def _handler(scope, action, blocked):
    def run(event):
        if scope != APP and blocked():
            return None
        if scope == CANVAS and isinstance(event.widget, _TYPING):
            return None
        action()
        return None

    return run


def open_shortcuts_dialog(app: tk.Misc) -> tk.Toplevel:
    """Show every shortcut, grouped as in the table, in its own window."""
    existing = getattr(app, "_shortcuts_dialog", None)
    if existing is not None and existing.winfo_exists():
        existing.deiconify()
        existing.lift()
        existing.focus_set()
        return existing
    win = tk.Toplevel(app)
    app._shortcuts_dialog = win  # type: ignore[attr-defined]
    win.title(tr("shortcuts.title", "Keyboard Shortcuts"))
    win.configure(bg=theme.BG_PANEL)
    win.resizable(False, False)
    win.transient(app.winfo_toplevel())
    body = tk.Frame(win, bg=theme.BG_PANEL, padx=18, pady=12)
    body.pack(fill="both", expand=True)
    row = 0
    for group, group_label in GROUPS:
        tk.Label(
            body,
            text=group_label().upper(),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "bold"),
            anchor="w",
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(10 if row else 0, 2))
        row += 1
        for shortcut in SHORTCUTS:
            if shortcut.group != group:
                continue
            keys = tr("shortcuts.or", " or ").join(display(k) for k in shortcut.keys)
            tk.Label(
                body,
                text=keys,
                bg=theme.BG_PANEL,
                fg=theme.TEXT,
                font=(theme.MONO_FONT, 9),
                anchor="w",
            ).grid(row=row, column=0, sticky="w", padx=(0, 24))
            tk.Label(
                body,
                text=shortcut.label(),
                bg=theme.BG_PANEL,
                fg=theme.TEXT_SOFT,
                font=(theme.UI_FONT, 9),
                anchor="w",
            ).grid(row=row, column=1, sticky="w")
            row += 1
    tk.Button(
        win,
        text=tr("common.close", "Close"),
        command=win.destroy,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        activebackground=theme.BG_HOVER,
        activeforeground=theme.TEXT,
        relief="flat",
        padx=14,
        pady=4,
        cursor="hand2",
    ).pack(side="right", padx=12, pady=(0, 12))
    win.bind("<Escape>", lambda _e: win.destroy())
    win.focus_set()
    return win


__all__ = [
    "SHORTCUTS",
    "BY_ID",
    "Shortcut",
    "bind_shortcuts",
    "display",
    "hint",
    "open_shortcuts_dialog",
    "sequences",
]
