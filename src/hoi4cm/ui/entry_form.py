"""The fields of an effect, trigger or modifier as a form."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable, Sequence
from typing import Literal

from hoi4cm.ui import theme
from hoi4cm.ui.widgets import ScrollableDropdown


class EntryForm:
    """Rows with a field's name, what you type or choose, and a hint.

    ``fields`` have the form that the top of ``data/effects.py`` describes. ``Enter``
    calls ``on_enter``, apart from a box for script, where it starts a new line.
    """

    def __init__(
        self,
        parent: tk.Frame,
        fields: Iterable[Sequence[str]],
        on_enter: Callable[[], object],
    ) -> None:
        #: What each field holds.
        self.fields: dict[str, tk.StringVar | tk.Text] = {}
        self._on_enter = on_enter
        self._first: tk.Widget | None = None
        for name, kind, value, hint in fields:
            row = tk.Frame(parent, bg=parent["bg"])
            row.pack(fill="x", pady=4)
            _line(row, name, theme.TEXT, 9, "bold")
            if kind == "multiline":
                self._add_text(row, name, value)
            elif kind.startswith("dropdown:"):
                self._add_choice(row, name, value, kind.partition(":")[2].split(","))
            else:
                self._add_entry(row, name, value)
            if hint:
                _line(row, hint, theme.TEXT_DIM, 8, "italic")

    def values(self) -> dict[str, str]:
        """What the fields hold now."""
        return {
            name: (
                field.get("1.0", "end-1c")
                if isinstance(field, tk.Text)
                else field.get()
            )
            for name, field in self.fields.items()
        }

    def focus(self) -> None:
        """Let the user type in the first field."""
        if self._first is not None:
            self._first.focus_set()
        if isinstance(self._first, tk.Entry):
            self._first.select_range(0, "end")

    def _add_entry(self, row: tk.Frame, name: str, value: str) -> None:
        self.fields[name] = variable = tk.StringVar(row, value)
        entry = tk.Entry(
            row,
            textvariable=variable,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        entry.pack(fill="x", ipady=3, pady=(2, 0))
        self._add(entry)

    def _add_choice(
        self, row: tk.Frame, name: str, value: str, choices: Sequence[str]
    ) -> None:
        self.fields[name] = variable = tk.StringVar(row, value)
        menu = ScrollableDropdown(row, variable, [(item, item) for item in choices])
        menu.pack(fill="x", pady=(2, 0))
        self._add(menu.btn)

    def _add_text(self, row: tk.Frame, name: str, value: str) -> None:
        self.fields[name] = text = tk.Text(
            row,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            width=48,
            height=4,
            wrap="none",
        )
        text.insert("1.0", value)
        text.pack(fill="x", pady=(2, 0))
        self._add(text)

    def _add(self, widget: tk.Widget) -> None:
        if self._first is None:
            self._first = widget
        if not isinstance(widget, tk.Text):
            for key in ("<Return>", "<KP_Enter>"):
                widget.bind(key, lambda _event: self._on_enter())


def _line(
    row: tk.Frame, text: str, color: str, size: int, style: Literal["bold", "italic"]
) -> None:
    tk.Label(
        row,
        text=text,
        bg=row["bg"],
        fg=color,
        font=(theme.UI_FONT, size, style),
        anchor="w",
        justify="left",
        wraplength=380,
    ).pack(fill="x")


__all__ = ["EntryForm"]
