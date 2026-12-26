"""Listboxes with a search box above them, for picking from many records."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

from hoi4cm.core import tr
from hoi4cm.data import matching_entries
from hoi4cm.ui import theme
from hoi4cm.ui.dialogs import setup_dialog
from hoi4cm.ui.widgets import ScrollableDropdown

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
        *,
        focus: bool = True,
        **options: Any,
    ) -> None:
        self._rows = list(rows)
        self._shown: list[Row] = []
        self._on_pick = on_pick
        self._query = tk.StringVar(parent)
        self.head = tk.Frame(parent, bg=parent["bg"])
        self.head.pack(fill="x", padx=10, pady=6)
        tk.Label(
            self.head,
            text="🔍",
            bg=parent["bg"],
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 10),
        ).pack(side="left", padx=(0, 4))
        self.entry = tk.Entry(
            self.head,
            textvariable=self._query,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=3)
        frame = tk.Frame(parent, bg=parent["bg"])
        frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        self.listbox = make_scrolled_listbox(frame, **options)
        self.listbox.bind("<Double-Button-1>", self._pick)
        for widget in (self.entry, self.listbox):
            for key in ("<Return>", "<KP_Enter>"):
                widget.bind(key, self._pick)
        self.entry.bind("<Down>", self._enter_list)
        self._query.trace_add("write", self._refresh)
        self._refresh()
        if focus:
            self.entry.focus_set()

    def _matches(self, query: str) -> list[Row]:
        return matching_rows(self._rows, query)

    def _refresh(self, *_args: object) -> None:
        self._shown = self._matches(self._query.get())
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


class EntryList(SearchList):
    """The effects, triggers or modifiers in ``categories``, to search or narrow down.

    ``entries`` have the form of ``EFFECT_DEFS``. The first match is selected until the
    user selects another one. ``on_select`` gets the name of the selected entry each
    time that changes, and "" when nothing matches.
    """

    def __init__(
        self,
        parent: tk.Misc,
        entries: Mapping[str, Mapping[str, Any]],
        categories: Collection[str],
        on_pick: Callable[[], object],
        *,
        on_select: Callable[[str], object] = lambda _name: None,
        **options: Any,
    ) -> None:
        self._entries = entries
        self._categories = categories
        self._category = tk.StringVar(parent)
        self._on_select = on_select
        self._selected: str | None = None
        super().__init__(parent, (), on_pick, exportselection=False, **options)
        choices = [("", tr("picker.all_categories", "All categories"))]
        choices += ((category, category) for category in categories)
        ScrollableDropdown(self.head, self._category, choices, width=16).pack(
            side="right", padx=(6, 0)
        )
        self._category.trace_add("write", self._refresh)
        self.listbox.bind("<<ListboxSelect>>", self._tell)

    def _matches(self, query: str) -> list[Row]:
        chosen = self._category.get()
        categories = (chosen,) if chosen else self._categories
        return [
            (_entry_text(name, self._entries[name]["label"]), name)
            for name in matching_entries(self._entries, query, categories)
        ]

    def _refresh(self, *_args: object) -> None:
        super()._refresh()
        if self._shown:
            self._select(0)
        self._tell()

    def _tell(self, _event: object = None) -> None:
        name = next(iter(self.selected()), "")
        if name != self._selected:
            self._selected = name
            self._on_select(name)


def _entry_text(name: str, label: str) -> str:
    """The name, and the label where it isn't the name in other letters."""
    if label.casefold().replace(" ", "_") == name.casefold():
        return name
    return f"{name}  —  {label}"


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


__all__ = ["EntryList", "SearchList", "matching_rows", "open_search_dialog"]
