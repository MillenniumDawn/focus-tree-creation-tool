"""Rows of labelled fields for the wizards' forms, tied to a record."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Collection, Sequence
from functools import partial
from typing import Any, Literal, Protocol

from hoi4cm.core import tr
from hoi4cm.ui import theme
from hoi4cm.ui.widgets import empty_frame
from hoi4cm.wizards._layout import badge, on_text_change
from hoi4cm.wizards._pickers import picker_button

# The least and the most lines that the box of a longer text shows.
_LINES = (4, 12)


class EditHistory(Protocol):
    """The Undo and Redo of a wizard, for the edits in its form."""

    def before_edit(self, keys: tuple[str, ...]) -> None:
        """Called before the record gets the new values of these fields."""

    def undo_edit(self) -> None:
        """Take back the last edit in the form."""

    def redo_edit(self) -> None:
        """Bring back the last edit in the form that was taken back."""


class RecordFields:
    """The fields that edit one record, by the key of the value each one shows.

    Values with a key in ``stripped`` lose the spaces around them in the record.
    A wizard with Undo passes its ``history``.
    """

    def __init__(
        self,
        record: dict[str, Any],
        on_change: Callable[[], object],
        *,
        stripped: Collection[str] = (),
        history: EditHistory | None = None,
    ) -> None:
        self.record = record
        self.history = history
        self._on_change = on_change
        self._stripped = stripped
        self._fields: dict[str, tk.Variable | tk.Text] = {}
        # What each field showed when the record was last the same.
        self._saved: dict[str, object] = {}
        self._widgets: dict[str, tk.Widget] = {}

    def variable(self, key: str, value: object = None) -> tk.Variable:
        """The variable of a field, made on first use.

        It starts with ``value``, or else with what the record holds.
        """
        field = self._fields.get(key)
        if isinstance(field, tk.Variable):
            return field
        if value is None:
            value = self.record.get(key, "")
        variable = (
            tk.BooleanVar(value=value)
            if isinstance(value, bool)
            else tk.StringVar(value=str(value))
        )
        variable.trace_add("write", self._changed)
        self._fields[key] = variable
        self._saved[key] = self._read(key, variable)
        return variable

    def add_text(self, key: str, widget: tk.Text) -> None:
        """Fill a Text widget with the record's value, and use it as its field."""
        widget.insert("1.0", self.record.get(key, ""))
        widget.edit_reset()  # so that an undo doesn't take the value out again
        self._fields[key] = widget
        self._saved[key] = self._read(key, widget)
        self.add_widget(key, widget)
        on_text_change(widget, self._changed)

    def add_widget(self, key: str, widget: tk.Widget) -> None:
        """Remember where the user edits a field, and add the keys for Undo there.

        The upper widget counts when a form has two for the same field.
        """
        if self.widget([key]) is None:
            self._widgets[key] = widget
        if self.history:
            undo = partial(_step, "canundo", self.history.undo_edit)
            redo = partial(_step, "canredo", self.history.redo_edit)
            widget.bind("<<Undo>>", undo)
            widget.bind("<<Redo>>", redo)

    def widget(self, keys: Sequence[str]) -> tk.Widget | None:
        """The widget of the first of these fields that the form shows now."""
        widgets = (self._widgets.get(key) for key in keys)
        return next((w for w in widgets if w is not None and w.winfo_exists()), None)

    def save(self) -> None:
        """Write what the fields show to the record."""
        shown = {
            key: self._read(key, field)
            for key, field in self._fields.items()
            if isinstance(field, tk.Variable) or field.winfo_exists()
        }
        edited = tuple(key for key in shown if shown[key] != self._saved[key])
        if edited and self.history:
            self.history.before_edit(edited)
        self._saved |= shown
        self.record.update(shown)

    def _read(self, key: str, field: tk.Variable | tk.Text) -> object:
        if isinstance(field, tk.Text):
            return field.get("1.0", "end-1c")
        value = field.get()
        return value.strip() if key in self._stripped else value

    def _changed(self, *_: object) -> None:
        self.save()
        self._on_change()


class FieldRows:
    """Adds rows to one part of a form: the form itself, or a card inside it."""

    def __init__(
        self, fields: RecordFields, parent: tk.Frame, *, in_card: bool = False
    ) -> None:
        self.fields = fields
        self.parent = parent
        self.in_card = in_card
        self.background = theme.BG_CARD if in_card else theme.BG_PANEL
        self.field_background = theme.BG_DARK if in_card else theme.BG_CARD
        self.margin = 6 if in_card else 14

    def value(self, key: str) -> Any:
        """What the field with this key shows."""
        return self.fields.variable(key).get()

    def card(self, fields: RecordFields | None = None) -> FieldRows:
        """A bordered box of rows, for another record when it gets its ``fields``."""
        frame = tk.Frame(
            self.parent,
            bg=theme.BG_CARD,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            pady=4,
        )
        frame.pack(fill="x", padx=14, pady=4)
        return FieldRows(fields or self.fields, frame, in_card=True)

    def part(
        self, build: Callable[[FieldRows], None], *switches: str | tk.Variable
    ) -> None:
        """Rows that ``build`` adds again whenever one of ``switches`` changes.

        A switch is the key of a field, or a variable of its own.
        """
        host = tk.Frame(self.parent, bg=self.background)
        host.pack(fill="x")
        rows = FieldRows(self.fields, host, in_card=self.in_card)

        def rebuild(*_: object) -> None:
            if host.winfo_exists():
                empty_frame(host)
                build(rows)

        for switch in switches:
            if isinstance(switch, str):
                switch = self.fields.variable(switch)
            switch.trace_add("write", rebuild)
        rebuild()

    def section(self, title: str, color: str) -> None:
        """A heading with a line under it."""
        tk.Label(
            self._row((12, 4)),
            text=title.upper(),
            bg=self.background,
            fg=color,
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Frame(self.parent, bg=color, height=1).pack(
            fill="x", padx=self.margin, pady=(0, 4)
        )

    def entry(
        self,
        label: str,
        key: str,
        *,
        value: str | None = None,
        mono: bool = True,
        hint: str = "",
    ) -> None:
        """A one-line text field."""
        row = self._row(2)
        self._name(row, label).pack(fill="x")
        self.fields.variable(key, value)
        self._entry(row, key, mono=mono).pack(
            fill="x",
            ipady=3 if self.in_card else 4,
            pady=(2, 4) if self.in_card else (2, 0),
        )
        if hint:
            self._hint(row, hint)

    def text(self, label: str, key: str, *, hint: str = "") -> None:
        """A box for a longer text."""
        row = self._row(2)
        self._name(row, label).pack(fill="x")
        box = _prose_box(row, self.field_background)
        box.pack(fill="x", pady=(2, 0))
        self.fields.add_text(key, box)
        _fit(box)
        if hint:
            self._hint(row, hint)

    def script(
        self,
        label: str,
        key: str,
        *,
        lines: int = 2,
        picker: Literal["trigger", "effect", "modifier"] = "trigger",
        note: str = "",
    ) -> None:
        """A box for a block of script, with a button that opens the ``picker``."""
        row = self._row(2)
        header = tk.Frame(row, bg=self.background)
        header.pack(fill="x")
        text = _text_box(
            row,
            self.field_background,
            fg=theme.GREEN,
            font=(theme.MONO_FONT, 9),
            height=lines,
            wrap="none",
        )
        # Packed first, so a long name can't push the button out.
        picker_button(header, text, picker).pack(side="right")
        self._name(header, label).pack(side="left")
        if note:
            self._note(header, note, theme.TEAL, theme.CYAN_BG, theme.CYAN_BD)
        text.pack(fill="x", pady=(2, 0))
        self.fields.add_text(key, text)

    def toggle(
        self, label: str, key: str, *, value: bool | None = None, note: str = ""
    ) -> None:
        """A checkbox for a yes or no value."""
        wanted = self.fields.record[key] if value is None else value
        self.fields.variable(key, bool(wanted))
        self._checkbox(label, key, note)

    def choice(
        self, label: str, key: str, value: str, otherwise: str, *, note: str = ""
    ) -> None:
        """A checkbox that sets the field to ``value``, or else to ``otherwise``."""
        self._checkbox(label, key, note, onvalue=value, offvalue=otherwise)

    def radio(self, key: str, *choices: tuple[str, str]) -> None:
        """Side by side buttons for a few fixed values, each a value and its label."""
        row = self._row(2)
        for value, label in choices:
            tk.Radiobutton(
                row,
                text=label,
                value=value,
                variable=self.fields.variable(key),
                bg=self.background,
                activebackground=self.background,
                selectcolor=theme.BG_DARK,
                fg=theme.TEXT,
                font=(theme.UI_FONT, 9),
                cursor="hand2",
            ).pack(side="left", padx=(0, 14))

    def options(
        self, label: str, key: str, values: tuple[str, ...], *, hint: str = ""
    ) -> None:
        """A drop-down with fixed values."""
        row = self._row(2)
        self._name(row, label).pack(fill="x")
        variable = self.fields.variable(key)
        assert isinstance(variable, tk.StringVar)
        menu = tk.OptionMenu(row, variable, *values)
        menu.config(
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            activebackground=theme.BORDER_G,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            font=(theme.MONO_FONT, 9),
        )
        menu["menu"].config(bg=theme.BG_DARK, fg=theme.TEXT)
        menu.pack(fill="x", pady=2)
        self.fields.add_widget(key, menu)
        if hint:
            self._hint(row, hint)

    def image(
        self,
        label: str,
        key: str,
        browse: Callable[[Callable[[str], None]], None],
        *,
        note: str = "",
        warning: str = "",
    ) -> None:
        """The GFX key of an image, with a button that lets the user browse for one.

        ``browse`` gets the function to call with the key the user picks.
        """
        row = self._row(2)
        self._name(row, label).pack(fill="x", pady=(0, 2))
        box = tk.Frame(
            row,
            bg=theme.BG_CARD,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        box.pack(fill="x")
        tk.Label(
            box,
            text="🖼",
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 14),
        ).pack(side="left", padx=6, pady=5)
        entry = self._entry(box, key)
        entry.config(highlightthickness=0)
        entry.pack(side="left", fill="x", expand=True, ipady=4)
        tk.Button(
            box,
            text=tr("common.browse", "Browse"),
            command=lambda: browse(self.fields.variable(key).set),
            bg=theme.BG_CARD,
            fg=theme.PURPLE,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=8,
            pady=4,
            highlightthickness=1,
            highlightbackground=theme.PURPLE_BD,
        ).pack(side="right", padx=4)
        for sign, text, color in (
            ("ℹ", note, theme.TEAL),
            ("⚠", warning, theme.ORANGE),
        ):
            if text:
                tk.Label(
                    row,
                    text=f"{sign}  {text}",
                    bg=self.background,
                    fg=color,
                    font=(theme.UI_FONT, 8),
                    anchor="w",
                    justify="left",
                    wraplength=380,
                ).pack(fill="x")

    def banner(self, text: str, *, danger: bool = False) -> None:
        """A warning in a colored box."""
        bg = theme.RED_BG if danger else theme.ORANGE_BG
        box = tk.Frame(
            self.parent,
            bg=bg,
            highlightthickness=1,
            highlightbackground=theme.RED_BD if danger else theme.ORANGE_BD,
        )
        box.pack(fill="x", padx=self.margin, pady=(2, 4))
        tk.Label(
            box,
            text=text,
            bg=bg,
            fg=theme.RED if danger else theme.ORANGE,
            font=(theme.UI_FONT, 9 if danger else 8),
            justify="left",
            padx=6,
            pady=4,
        ).pack(fill="x")

    def _row(self, pady: int | tuple[int, int]) -> tk.Frame:
        row = tk.Frame(self.parent, bg=self.background)
        row.pack(fill="x", padx=self.margin, pady=pady)
        return row

    def _name(self, parent: tk.Frame, text: str) -> tk.Label:
        return tk.Label(
            parent,
            text=text.upper(),
            bg=self.background,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
            justify="left",
            wraplength=380,
        )

    def _hint(self, parent: tk.Frame, text: str) -> None:
        tk.Label(
            parent,
            text=text,
            bg=self.background,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
        ).pack(fill="x")

    @staticmethod
    def _note(parent: tk.Frame, text: str, fg: str, bg: str, border: str) -> None:
        """A small tag beside a field's name."""
        badge(parent, text, fg, bg, border, padx=4, pady=0, inset=(4, 1))

    def _entry(self, parent: tk.Frame, key: str, *, mono: bool = True) -> tk.Entry:
        font = theme.MONO_FONT if mono else theme.UI_FONT
        entry = tk.Entry(
            parent,
            textvariable=self.fields.variable(key),
            bg=self.field_background,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(font, 9 if self.in_card else 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        self.fields.add_widget(key, entry)
        return entry

    def _checkbox(self, label: str, key: str, note: str, **values: Any) -> None:
        row = self._row(1 if self.in_card else 3)
        box = tk.Checkbutton(
            row,
            variable=self.fields.variable(key),
            bg=self.background,
            activebackground=self.background,
            selectcolor=theme.GREEN,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            relief="flat",
            bd=0,
            **values,
        )
        box.pack(side="left")
        self.fields.add_widget(key, box)
        tk.Label(
            row,
            text=label,
            bg=self.background,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(side="left")
        if note:
            self._note(row, note, theme.ORANGE, theme.ORANGE_BG, theme.ORANGE_BD)


def _step(own: str, action: Callable[[], object], event: tk.Event) -> str | None:
    """Undo or redo in the form, or first in a text box that has steps of its own.

    ``action`` builds the form again, so nothing else can run for the same key.
    """
    if isinstance(event.widget, tk.Text) and event.widget.edit(own):
        return None
    action()
    return "break"


def text_field(parent: tk.Misc, variable: tk.StringVar) -> tk.Text:
    """A box for a longer text, which shows and changes ``variable``."""
    box = _prose_box(parent, theme.BG_CARD)

    def show(*_: object) -> None:
        if box.winfo_exists() and box.get("1.0", "end-1c") != variable.get():
            box.replace("1.0", "end", variable.get())
            box.edit_reset()  # an undo must not bring back the text of another record
            _fit(box)

    def keep() -> None:
        text = box.get("1.0", "end-1c")
        if text != variable.get():
            variable.set(text)

    variable.trace_add("write", show)
    on_text_change(box, keep)
    show()
    return box


def _prose_box(parent: tk.Misc, background: str) -> tk.Text:
    """A box for a longer text, where Tab goes to the next field."""
    box = _text_box(
        parent,
        background,
        fg=theme.TEXT,
        font=(theme.UI_FONT, 10),
        height=_LINES[0],
        wrap="word",
    )

    def go_to(field: tk.Misc | None) -> str:
        if field is not None:
            box.tk.call("tk::TabToWindow", field)
        return "break"

    box.bind("<Tab>", lambda _event: go_to(box.tk_focusNext()))
    box.bind("<<PrevWindow>>", lambda _event: go_to(box.tk_focusPrev()))
    return box


def _fit(box: tk.Text) -> None:
    """Make a box about as high as its text needs."""
    lines = box.get("1.0", "end-1c").split("\n")
    height = sum(len(line) // 70 + 1 for line in lines)
    least, most = _LINES
    box.config(height=min(max(height, least), most))


def _text_box(parent: tk.Misc, background: str, **options: Any) -> tk.Text:
    return tk.Text(
        parent,
        bg=background,
        insertbackground=theme.BLUE,
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        undo=True,
        **options,
    )


__all__ = ["FieldRows", "RecordFields", "text_field"]
