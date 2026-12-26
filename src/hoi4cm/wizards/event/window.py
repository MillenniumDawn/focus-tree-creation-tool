"""The Event Maker window: events, autosave and the event list."""

import json
import tkinter as tk
from functools import partial
from itertools import chain
from tkinter import messagebox
from typing import Any

from hoi4cm.core import autosave_path, tr
from hoi4cm.core.logger import get_logger
from hoi4cm.ui import theme
from hoi4cm.ui.block_list import Block, VirtualBlockList
from hoi4cm.ui.widgets import Debouncer, grab_when_visible
from hoi4cm.wizards._layout import WizardLayout, bind_click, button, record_list_head
from hoi4cm.wizards.event.files import EventFileActions
from hoi4cm.wizards.event.form import EventForm
from hoi4cm.wizards.event.pictures import EventPictures
from hoi4cm.wizards.event.preview import EventPreview
from hoi4cm.wizards.event.records import (
    EventRecord,
    matching_events,
    next_event_id,
    restore_events,
    sample_event,
)


class EventWizard:
    """Own the events and the window, and connect its parts.

    ``form``, ``pictures``, ``preview`` and ``file_actions`` each build one part of
    the window. They read and change the events through this class.
    """

    def __init__(self, app: Any) -> None:
        self.app = app
        self.win = tk.Toplevel(app)
        self.win.title(tr("wizard.event.title", "Event Maker"))
        self.layout = WizardLayout(
            self.win,
            tr("wizard.event.header", "EVENT MAKER"),
            properties=tr("event.properties_header", "  EVENT PROPERTIES"),
        )
        grab_when_visible(self.win)

        self.autosave_path = autosave_path("event.json")
        self.events: list[EventRecord] = []
        self.selected: EventRecord | None = None
        # Lets the event list and the open tab follow an edit in the form.
        self.show_edits = Debouncer(self.win, 80, self._show_events)

        self.form = EventForm(self)
        self.pictures = EventPictures(self)
        self.file_actions = EventFileActions(self)
        self._build_buttons()
        self._build_event_list()
        self.preview = EventPreview(self)

        self.events.extend(self._read_autosave())
        if self.events:
            self.select(self.events[0])
        else:
            self._add_event()

    def _build_buttons(self) -> None:
        header = self.layout.header
        button(header, tr("event.new", "+ New"), self._add_event, theme.GREEN)
        self.file_actions.build_buttons()
        button(header, tr("common.delete", "Delete"), self._delete_event, theme.RED)
        self.layout.actions(
            save=self.file_actions.save_to_mod,
            save_hint=tr("common.save_to_mod", "Save to Mod"),
            generate=self.file_actions.generate_txt,
            close=self.close,
        )

    # Events

    def select(self, event: EventRecord | None) -> None:
        """Show another event, once the form has saved the one it shows.

        A search that would hide the event ends.
        """
        if event is self.selected:
            return
        self.form.save()
        self.selected = event
        self.form.show_selected()
        if event and event not in self._listed():
            self._filter.set("")
        self._show_events()
        self._list.see(id(event))

    def _show_events(self) -> None:
        self._rebuild_list()
        self.preview.refresh()

    def show_status(self, text: str) -> None:
        self.layout.status.config(text=text)

    def _add_event(self) -> None:
        used = chain(
            (event.eid for event in self.events), *self.app.index.event_ids.values()
        )
        beside = self.selected.eid if self.selected else ""
        event = sample_event(next_event_id(used, beside))
        self.events.append(event)
        self.select(event)
        self.show_status(tr("event.status.new", "  ✓  New event: {id}", id=event.eid))

    def _delete_event(self) -> None:
        event = self.selected
        if event is None or not messagebox.askyesno(
            tr("common.delete", "Delete"),
            tr("event.dialog.delete.body", "Delete '{id}'?", id=event.eid),
            parent=self.win,
        ):
            return
        listed = self._listed()
        place = listed.index(event) if event in listed else 0
        self.events.remove(event)
        left = self._listed()
        following = left[place:] or left[-1:]
        self.select(following[0] if following else None)

    # Autosave and closing

    def _read_autosave(self) -> list[EventRecord]:
        """The events of the last session, if it left any."""
        try:
            with open(self.autosave_path, encoding="utf-8") as f:
                return restore_events(json.load(f))
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as exc:
            get_logger("event").debug("autosave restore failed: %s", exc)
            return []

    def _autosave(self) -> None:
        self.form.save()
        try:
            text = json.dumps([vars(event) for event in self.events], indent=2)
            with open(self.autosave_path, "w", encoding="utf-8") as f:
                f.write(text)
        except (OSError, TypeError, ValueError) as exc:
            get_logger("event").debug("autosave failed: %s", exc)

    def close(self) -> None:
        try:
            self._autosave()
        finally:
            self.win.destroy()

    # Event list

    def _build_event_list(self) -> None:
        parent = self.layout.records
        self._filter = record_list_head(
            parent, tr("event.list_header", "  EVENTS"), self._show_matches
        )
        self._list = VirtualBlockList(parent, padx=4, background=theme.BG_PANEL)
        self._list.pack(fill="both", expand=True)

    def _listed(self) -> list[EventRecord]:
        """The events that match the search."""
        return matching_events(self.events, self._filter.get())

    def _show_matches(self) -> None:
        """List what matches the search. Its end leads back to the selected event."""
        self._rebuild_list()
        if self._filter.get().strip():
            self._list.canvas.yview_moveto(0)
        else:
            self._list.see(id(self.selected))

    def _rebuild_list(self) -> None:
        self._list.set_blocks(
            [
                Block(
                    partial(self._event_row, event),
                    "event",
                    gap_before=4 if i else 2,
                    key=id(event),
                )
                for i, event in enumerate(self._listed())
            ],
            bottom_padding=2,
        )

    def _event_row(self, event: EventRecord, parent: tk.Misc) -> tk.Frame:
        selected = event is self.selected
        bg = theme.BG_CARD if selected else theme.BG_PANEL
        row = tk.Frame(
            parent,
            bg=bg,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G if selected else theme.BORDER,
        )
        tk.Label(
            row,
            text="N" if event.is_news else "C",
            bg=theme.BLUE if event.is_news else theme.GREEN,
            fg=theme.BG_DARK,
            font=(theme.UI_FONT, 8, "bold"),
            width=2,
        ).pack(side="left")
        tk.Label(
            row,
            text=event.eid,
            bg=bg,
            fg=theme.TEXT if selected else theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            anchor="w",
            cursor="hand2",
        ).pack(side="left", fill="x", expand=True, padx=4)
        bind_click(row, lambda _event: self.select(event))
        return row


def open_event_wizard(app: Any) -> None:
    """Open the Event Maker."""
    EventWizard(app)
