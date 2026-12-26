"""A listbox with a search box above it, for picking from a mod's many files."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from typing import Any

from hoi4cm.ui import theme
from hoi4cm.ui.dialogs import setup_dialog

from ._shared import make_scrolled_listbox, pack_action_footer

Row = tuple[str, Any]


def matching_rows(rows: Sequence[Row], query: str) -> list[Row]:
    """The ``(text, value)`` rows whose text has every word of ``query``."""
    words = query.casefold().split()
    return [row for row in rows if all(word in row[0].casefold() for word in words)]


class SearchList:
    """Pack a search box and a list of ``rows`` into ``parent``.

    Typing filters the list. ``Enter`` or a double-click calls ``on_pick``, and
    ``Down`` moves from the search box into the list.
    """

    def __init__(
        self,
        parent: tk.Misc,
        rows: Sequence[Row],
        on_pick: Callable[[], object],
        **options: Any,
    ) -> None:
        self._rows = list(rows)
        self._shown: list[Row] = []
        self._on_pick = on_pick
        self._query = tk.StringVar(parent)
        self.entry = tk.Entry(
            parent,
            textvariable=self._query,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        self.entry.pack(fill="x", padx=10, pady=6, ipady=3)
        frame = tk.Frame(parent, bg=theme.BG_DARK)
        frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        self.listbox = make_scrolled_listbox(frame, **options)
        self.listbox.bind("<Double-Button-1>", self._pick)
        for widget in (self.entry, self.listbox):
            widget.bind("<Return>", self._pick)
        self.entry.bind("<Down>", self._enter_list)
        self._query.trace_add("write", self._filter)
        self._filter()
        self.entry.focus_set()

    def _filter(self, *_args: object) -> None:
        self._shown = matching_rows(self._rows, self._query.get())
        self.listbox.delete(0, "end")
        self.listbox.insert("end", *(f"  {text}" for text, _value in self._shown))
        if self._query.get().strip() and self._shown:
            self._select(0)

    def _select(self, index: int) -> None:
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(index)
        self.listbox.activate(index)
        self.listbox.see(index)

    def _enter_list(self, _event: object = None) -> str:
        if self._shown:
            if not self.listbox.curselection():
                self._select(0)
            self.listbox.focus_set()
        return "break"

    def _pick(self, _event: object = None) -> str:
        if self.selected():
            self._on_pick()
        return "break"

    def selected(self) -> list[Any]:
        """The values of the selected rows."""
        return [self._shown[index][1] for index in self.listbox.curselection()]


def open_search_dialog(
    parent: tk.Toplevel,
    rows: Sequence[Row],
    on_pick: Callable[[list[Any], tk.Toplevel], object],
    *,
    title: str,
    header: str,
    hint: str,
    action: str,
    **options: Any,
) -> None:
    """Let the user pick from ``rows`` in a dialog with a search box.

    ``on_pick`` gets the picked values and the dialog, which stays open until
    ``on_pick`` closes it.
    """
    dialog = tk.Toplevel(parent)
    dialog.title(title)
    dialog.configure(bg=theme.BG_DARK)
    setup_dialog(dialog, parent, 520, 440)
    dialog.resizable(True, True)
    tk.Label(
        dialog,
        text=header,
        bg=theme.BG_DARK,
        fg=theme.TEXT,
        font=(theme.UI_FONT, 11, "bold"),
        pady=8,
    ).pack(fill="x", padx=12)
    tk.Label(
        dialog,
        text=hint,
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(fill="x", padx=12)
    tk.Frame(dialog, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(4, 0))

    def pick() -> None:
        values = picker.selected()
        if values:
            on_pick(values, dialog)

    picker = SearchList(dialog, rows, pick, **options)
    pack_action_footer(dialog, action, pick)


__all__ = ["SearchList", "matching_rows", "open_search_dialog"]
