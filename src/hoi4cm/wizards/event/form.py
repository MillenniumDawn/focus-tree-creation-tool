"""The form of the Event Maker."""

import tkinter as tk
from collections.abc import Callable
from functools import partial
from tkinter import messagebox
from typing import TYPE_CHECKING

from hoi4cm.core import tr
from hoi4cm.ui import theme
from hoi4cm.ui.widgets import empty_frame
from hoi4cm.wizards._fields import FieldRows, RecordFields
from hoi4cm.wizards.event.records import EventRecord, Option, new_option

if TYPE_CHECKING:
    from hoi4cm.wizards.event.window import EventWizard


class OptionFields(RecordFields):
    """The fields of one option.

    An option named after its event, as ``my_event.1.a`` is, gets a new name with it.
    """

    def __init__(
        self, option: Option, event_id: tk.Variable, on_change: Callable[[], object]
    ) -> None:
        super().__init__(option, on_change, stripped=("name", "ai_chance"))
        self._event_id = event_id
        self._name = self.variable("name")
        self._name.trace_add("write", self._note_ending)
        self._note_ending()

    def _note_ending(self, *_: object) -> None:
        """Remember what the name has after the event's ID, if it starts with that."""
        event_id, name = self._event_id.get().strip(), self._name.get()
        self._ending = name[len(event_id) :] if name.startswith(f"{event_id}.") else ""

    def follow_event_id(self) -> None:
        if self._ending:
            self._name.set(self._event_id.get().strip() + self._ending)


class EventForm:
    """The form, which edits the selected event."""

    _option_count: tk.IntVar

    def __init__(self, wizard: EventWizard) -> None:
        self.wizard = wizard
        self.win = wizard.win
        self.body = wizard.layout.form
        self.fields = RecordFields({}, wizard.show_edits)
        self._options: list[OptionFields] = []

    def save(self) -> None:
        """Write what the form shows to its event."""
        for fields in (self.fields, *self._options):
            fields.save()

    def show_selected(self) -> None:
        """Show the selected event, or nothing when there is none.

        This drops what the form shows now, so call ``save`` first to keep that.
        """
        empty_frame(self.body)
        event = self.wizard.selected
        self._options = []
        self.fields = RecordFields(
            vars(event) if event else {},
            self.wizard.show_edits,
            stripped=("eid", "picture", "mtth_days", "mtth_months"),
        )
        if event:
            rows = FieldRows(self.fields, self.body)
            self._build_identity(rows)
            self._build_conditions(rows)
            self._build_options(rows, event)
        self.wizard.layout.canvas.yview_moveto(0)

    def set_picture(self, gfx_key: str) -> None:
        """Give the selected event another picture."""
        if self.wizard.selected:
            self.fields.variable("picture").set(gfx_key)

    def _build_identity(self, rows: FieldRows) -> None:
        rows.section(tr("event.section.type", "TYPE"), theme.BLUE)
        rows.radio(
            "etype",
            ("country_event", tr("event.type.country_event", "Country Event")),
            ("news_event", tr("event.type.news_event", "News Event")),
        )

        rows.section(tr("event.section.identity", "IDENTITY"), theme.GOLD)
        rows.entry(tr("event.field.event_id", "Event ID  (namespace.number)"), "eid")
        rows.entry(
            tr("event.field.title_text", "Title text  (shown in preview)"),
            "title_text",
            mono=False,
        )
        rows.text(tr("common.description_no_colon", "Description"), "desc_text")

        rows.section(tr("event.section.picture", "PICTURE"), theme.PURPLE)
        rows.image(
            tr("event.field.gfx_key", "GFX key"), "picture", self.wizard.pictures.browse
        )

    def _build_conditions(self, rows: FieldRows) -> None:
        """When the event fires, and what it does then."""
        rows.section(tr("event.section.flags", "FLAGS"), theme.BLUE)
        for label, key in (
            ("major", "major"),
            ("fire_only_once", "fire_once"),
            ("is_triggered_only", "triggered"),
            ("hidden", "hidden"),
        ):
            rows.toggle(label, key)

        rows.section(
            tr(
                "event.section.mtth",
                "MEAN TIME TO HAPPEN  (leave blank for is_triggered_only)",
            ),
            theme.TEAL,
        )
        rows.entry(tr("event.field.days", "days"), "mtth_days")
        rows.entry(tr("event.field.months", "months"), "mtth_months")

        rows.section(
            tr(
                "event.section.trigger",
                "TRIGGER  (raw HOI4 - leave blank if is_triggered_only)",
            ),
            theme.TEAL,
        )
        rows.script("", "trigger_code", lines=3)

        rows.section(
            tr("event.section.immediate_effects", "IMMEDIATE EFFECTS  (optional)"),
            theme.GREEN,
        )
        rows.script("", "immediate", lines=3, picker="effect")

    # Options

    def _build_options(self, rows: FieldRows, event: EventRecord) -> None:
        rows.section(tr("event.section.options", "OPTIONS"), theme.ORANGE)
        self.fields.variable("eid").trace_add("write", self._rename_options)
        self._option_count = tk.IntVar(self.win, len(event.options))
        rows.part(partial(self._build_option_cards, event), self._option_count)
        tk.Button(
            rows.parent,
            text=tr("event.add_option", "+ Add Option"),
            command=partial(self._add_option, event),
            bg=theme.BG_CARD,
            fg=theme.GREEN,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=6,
            pady=2,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        ).pack(anchor="e", padx=14, pady=(4, 12))

    def _rename_options(self, *_: object) -> None:
        for fields in self._options:
            fields.follow_event_id()

    def _build_option_cards(self, event: EventRecord, rows: FieldRows) -> None:
        event_id = self.fields.variable("eid")
        self._options = [
            OptionFields(option, event_id, self.wizard.show_edits)
            for option in event.options
        ]
        for index, fields in enumerate(self._options):
            card = rows.card(fields)
            header = tk.Frame(card.parent, bg=theme.BG_DARK)
            header.pack(fill="x")
            tk.Label(
                header,
                text=tr("event.option.header", "  Option {number}", number=index + 1),
                bg=theme.BG_DARK,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8, "bold"),
            ).pack(side="left")
            tk.Button(
                header,
                text="✕",
                command=partial(self._delete_option, event, index),
                bg=theme.BG_DARK,
                fg=theme.RED,
                relief="flat",
                font=(theme.UI_FONT, 9),
                cursor="hand2",
                padx=4,
            ).pack(side="right")
            card.entry(tr("event.option.name", "name"), "name")
            card.entry(tr("event.option.text", "text"), "text", mono=False)
            card.script("effects", "effects", lines=3, picker="effect")
            card.entry(tr("event.option.ai_chance", "ai_chance"), "ai_chance")
            card.script(
                tr("event.option.ai_modifiers", "ai_chance modifiers  (optional)"),
                "ai_modifiers",
            )

    def _add_option(self, event: EventRecord) -> None:
        self.save()
        event.options.append(new_option(event))
        self._options_changed(event)

    def _delete_option(self, event: EventRecord, index: int) -> None:
        if len(event.options) == 1:
            messagebox.showwarning(
                tr("event.dialog.options.title", "Options"),
                tr(
                    "event.dialog.options.body",
                    "An event must have at least one option.",
                ),
                parent=self.win,
            )
            return
        self.save()
        del event.options[index]
        self._options_changed(event)

    def _options_changed(self, event: EventRecord) -> None:
        self._option_count.set(len(event.options))  # builds the cards again
        self.wizard.show_edits()
