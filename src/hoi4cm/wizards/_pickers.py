"""Windows to choose an effect, trigger or modifier and insert it into a text box."""

from __future__ import annotations

import os
import re
import textwrap
import tkinter as tk
from collections.abc import Callable, Collection, Mapping
from functools import partial
from typing import Any, Literal

from hoi4cm.core import (
    EFFECT_CATS,
    EFFECT_DEFS,
    MODIFIER_CATS,
    TRIGGER_CATS,
    TRIGGER_DEFS,
    tr,
)
from hoi4cm.data import modifier_entries
from hoi4cm.script.statements import write_statement
from hoi4cm.ui import theme
from hoi4cm.ui.dialogs import setup_dialog
from hoi4cm.ui.entry_form import EntryForm
from hoi4cm.ui.widgets import empty_frame
from hoi4cm.wizards._layout import (
    button,
    on_text_change,
    script_preview,
    scrolling_form,
)
from hoi4cm.wizards._search_list import EntryList


def insert_script(box: tk.Text, script: str) -> None:
    """Add ``script`` below the last line of ``box``, indented like the lines there."""
    last = box.search(r"\S", "end-1c", stopindex="1.0", backwards=True, regexp=True)
    end = f"{last} + 1 char" if last else "1.0"
    lines = [line for line in box.get("1.0", end).splitlines() if line.strip()]
    margin = re.match(r"[ \t]*", os.path.commonprefix(lines))
    assert margin is not None
    added = textwrap.indent(script, margin[0])
    box.replace(end, "end-1c", f"\n{added}" if lines else added)
    box.edit_separator()  # so that an undo takes back only this one
    box.mark_set("insert", "end-1c")
    box.see("insert")


class _ScriptPicker:
    """The entries on the left, and the chosen one's fields and script on the right."""

    def __init__(
        self,
        parent: tk.Misc,
        box: tk.Text,
        entries: Mapping[str, Mapping[str, Any]],
        categories: Collection[str],
        *,
        title: str,
        insert: str,
        none_found: str,
        on_insert: Callable[[], object] | None = None,
        write: Callable[..., str] = write_statement,
    ) -> None:
        self._box = box
        self._entries = entries
        self._none_found = none_found
        self._on_insert = on_insert
        self._write = write
        self._name = ""
        self._form: EntryForm | None = None
        self.window = tk.Toplevel(parent, bg=theme.BG_DARK)
        self.window.title(title)
        setup_dialog(self.window, parent, 900, 600)
        self.window.minsize(720, 420)
        footer = tk.Frame(self.window, bg=theme.BG_DARK)
        footer.pack(side="bottom", fill="x", padx=9, pady=8)
        button(footer, tr("common.cancel", "Cancel"), self.window.destroy, side="right")
        self._insert_button = button(
            footer, insert, self._insert, side="right", primary=True
        )
        self._insert_button.configure(disabledforeground=theme.TEXT_DIM)
        tk.Label(
            footer,
            text=tr("picker.hint", "Goes on a new line at the end of the field."),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(side="left", padx=3)
        body = tk.Frame(self.window, bg=theme.BG_DARK)
        body.pack(fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        for column in (0, 1):
            body.columnconfigure(column, weight=1, uniform="halves")
        left, right = (tk.Frame(body, bg=theme.BG_DARK) for _ in range(2))
        left.grid(row=0, column=0, sticky="nsew")
        right.grid(row=0, column=1, sticky="nsew")
        script = tk.Frame(right, bg=theme.BG_DARK)
        script.pack(side="bottom", fill="x")
        _label(script, tr("common.preview", "Preview:"), theme.TEXT_DIM, 9, "bold")
        self._preview = script_preview(script)
        self._preview.configure(height=7)
        self._canvas, self._details = scrolling_form(right)
        EntryList(left, entries, categories, self._fill_in, on_select=self._show)

    def _show(self, name: str) -> None:
        """Show the entry with this name, or that there is none."""
        self._name, self._form = name, None
        empty_frame(self._details)
        self._canvas.yview_moveto(0)
        self._insert_button.configure(
            state="normal" if name else "disabled",
            bg=theme.GREEN_BG if name else theme.BG_CARD,
        )
        if name:
            entry = self._entries[name]
            _label(self._details, entry["label"], theme.TEXT, 11, "bold", pady=(8, 0))
            _label(self._details, f"{entry['cat']}  ·  {name}", theme.TEXT_DIM, 9)
            if note := entry.get("_note"):
                _label(self._details, note, theme.TEXT_MUTED, 9, pady=(4, 0))
            rows = tk.Frame(self._details, bg=self._details["bg"])
            rows.pack(fill="x", padx=10, pady=4)
            self._form = EntryForm(rows, entry["fields"], self._insert)
            for field in self._form.fields.values():
                if isinstance(field, tk.Text):
                    on_text_change(field, self._update_preview)
                else:
                    field.trace_add("write", self._update_preview)
        else:
            _label(self._details, self._none_found, theme.TEXT_DIM, 10, pady=8)
        self._update_preview()

    def _script(self) -> str:
        if self._form is None:
            return ""
        return self._write(self._name, self._entries[self._name], self._form.values())

    def _update_preview(self, *_: object) -> None:
        self._preview.configure(state="normal")
        self._preview.delete("1.0", "end")
        self._preview.insert("1.0", self._script())
        self._preview.configure(state="disabled")

    def _fill_in(self) -> None:
        """Go on to the fields of the entry, or insert it if it has none."""
        if self._form is not None and self._form.fields:
            self._form.focus()
        else:
            self._insert()

    def _insert(self) -> None:
        script = self._script()
        self.window.destroy()
        insert_script(self._box, script)
        self._box.focus_set()
        if self._on_insert is not None:
            self._on_insert()


def _label(
    parent: tk.Frame,
    text: str,
    color: str,
    size: int,
    style: Literal["normal", "bold"] = "normal",
    *,
    pady: int | tuple[int, int] = 0,
) -> None:
    tk.Label(
        parent,
        text=text,
        bg=parent["bg"],
        fg=color,
        font=(theme.UI_FONT, size, style),
        anchor="w",
        justify="left",
    ).pack(fill="x", padx=10, pady=pady)


def open_effect_picker(
    parent: tk.Misc, box: tk.Text, on_insert: Callable[[], object] | None = None
) -> tk.Toplevel:
    """Let the user insert an effect into ``box``."""
    return _ScriptPicker(
        parent,
        box,
        EFFECT_DEFS,
        EFFECT_CATS,
        title=tr("effect_picker.title", "Effect Picker"),
        insert=tr("effect_picker.insert_effect", "+ Insert Effect"),
        none_found=tr("focus.effects.none_found", "No effects found"),
        on_insert=on_insert,
    ).window


def open_trigger_picker(
    parent: tk.Misc, box: tk.Text, on_insert: Callable[[], object] | None = None
) -> tk.Toplevel:
    """Let the user insert a trigger into ``box``."""
    return _ScriptPicker(
        parent,
        box,
        TRIGGER_DEFS,
        TRIGGER_CATS,
        title=tr("trigger_picker.title", "Trigger Picker"),
        insert=tr("trigger_picker.insert_item", "+ Insert Trigger"),
        none_found=tr("trigger_picker.none_found", "No triggers found"),
        on_insert=on_insert,
    ).window


def open_modifier_picker(
    parent: tk.Misc, box: tk.Text, *, variables: bool = False
) -> tk.Toplevel:
    """Let the user insert a modifier into ``box``.

    With ``variables`` its value comes from one, in a line for ``parse_dyn_mod_lines``.
    """
    entries = modifier_entries()
    if variables:
        variable = tr("modifier_picker.hint.variable", "The variable with the value.")
        tooltip = tr(
            "modifier_picker.hint.tooltip",
            "Localisation key of the text in the tooltip. Can be empty.",
        )
        for name, entry in entries.items():
            entry["fields"] = [
                ("variable", "entry", f"TAG_{name}_var", variable),
                ("tooltip", "entry", f"{name}_tt", tooltip),
            ]
    return _ScriptPicker(
        parent,
        box,
        entries,
        MODIFIER_CATS,
        title=tr("modifier_picker.title", "Modifier Picker"),
        insert=tr("modifier_picker.insert", "+ Insert Modifier"),
        none_found=tr("modifier.none_found", "No modifiers found"),
        write=_variable_line if variables else write_statement,
    ).window


def _variable_line(name: str, _entry: object, values: Mapping[str, str]) -> str:
    variable = values["variable"].strip() or f"TAG_{name}_var"
    return " = ".join(filter(None, (name, variable, values["tooltip"].strip())))


def picker_button(
    parent: tk.Misc,
    box: tk.Text,
    picker: Literal["effect", "trigger", "modifier", "variable"],
) -> tk.Button:
    """A button that opens a picker for ``box``. Pack it yourself.

    The ``variable`` one inserts a modifier with a variable for its value.
    """
    open_picker: Callable[[tk.Misc, tk.Text], object]
    if picker == "effect":
        label, border = tr("effect_picker.button", "+ Effect Picker"), theme.BLUE_BD
        open_picker = open_effect_picker
    elif picker == "trigger":
        label, border = tr("trigger_picker.button", "+ Insert trigger"), theme.CYAN_BD
        open_picker = open_trigger_picker
    else:
        label = tr("modifier_picker.button", "+ Insert modifier")
        border = theme.PURPLE_BD
        open_picker = partial(open_modifier_picker, variables=picker == "variable")
    return tk.Button(
        parent,
        text=label,
        command=lambda: open_picker(parent.winfo_toplevel(), box),
        bg=theme.BG_CARD,
        fg=theme.BLUE,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=6,
        pady=1,
        highlightthickness=1,
        highlightbackground=border,
    )


__all__ = [
    "insert_script",
    "open_effect_picker",
    "open_modifier_picker",
    "open_trigger_picker",
    "picker_button",
]
