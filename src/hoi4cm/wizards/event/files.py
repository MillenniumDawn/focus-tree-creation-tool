"""Import, export and save for the Event Maker."""

import os
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import TYPE_CHECKING

from hoi4cm.core import sanitize_component, tr
from hoi4cm.mod import WorkspaceFiles, glob_script_paths
from hoi4cm.ui import report_error, run_bg, theme
from hoi4cm.wizards import _generators
from hoi4cm.wizards._layout import button
from hoi4cm.wizards._saves import event_file, save_events
from hoi4cm.wizards._search_list import open_search_dialog
from hoi4cm.wizards._shared import format_save_summary
from hoi4cm.wizards.event.records import (
    EventRecord,
    import_events,
    only_sample,
    tie_events,
)

if TYPE_CHECKING:
    from hoi4cm.wizards.event.window import EventWizard


class EventFileActions:
    """Import from the mod, and export and save to it."""

    def __init__(self, wizard: EventWizard) -> None:
        self.wizard = wizard
        self.app = wizard.app
        self.win = wizard.win

    def build_buttons(self) -> None:
        """Add this part's buttons to the window's header and footer."""
        header, footer = self.wizard.layout.header, self.wizard.layout.footer
        button(
            header,
            tr("common.import_txt", "Import .txt"),
            self._choose_import,
            theme.BLUE,
        )
        if self.app.index.loaded:
            button(
                header,
                tr("common.browse_mod", "Browse Mod"),
                self._browse_mod,
                theme.BLUE,
            )
        button(footer, tr("common.export_txt", "Export .txt"), self._export_txt)
        button(footer, tr("common.copy_yml", "Copy .yml"), self._copy_yml)

    # Import

    def _browse_mod(self) -> None:
        """Let the user pick one of the mod's events files."""
        files = self._mod_events_files()
        if not files:
            return

        def import_picked(paths: list[str], dialog: tk.Toplevel) -> None:
            dialog.destroy()
            self._import(paths[0])

        open_search_dialog(
            self.win,
            [(os.path.basename(path), path) for path in files],
            import_picked,
            title=tr("event.browse.title", "Browse Mod Events"),
            header=tr("event.browser.header", "BROWSE MOD EVENTS"),
            hint=tr(
                "event.browser.description",
                "Select a file to import. Already-loaded events are preserved.",
            ),
            action=tr("common.import_file", "Import File"),
        )

    def _mod_events_files(self) -> list[str]:
        """The mod's events files. Tells the user when there are none."""
        index = self.app.index
        folder = os.path.join(index.root or "", "events")
        if not index.loaded or not index.root:
            title = tr("dialog.no_mod_loaded.title", "No Mod Loaded")
            text = tr(
                "event.dialog.load_mod_to_browse",
                "Load a mod first to browse existing events.",
            )
        elif not os.path.isdir(folder):
            title = tr("dialog.not_found.title", "Not Found")
            text = tr(
                "event.dialog.no_events_dir", "No events/ directory found in mod."
            )
        elif files := glob_script_paths(folder):
            return files
        else:
            title = tr("dialog.no_files_found.title", "No Files Found")
            text = tr("event.dialog.no_event_files", "No .txt files found in events/.")
        messagebox.showinfo(title, text, parent=self.win)
        return []

    def _choose_import(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.win,
            filetypes=[
                (tr("filetype.hoi4_events", "HOI4 Events"), "*.txt"),
                (tr("filetype.all", "All"), "*.*"),
            ],
            title=tr("filedialog.import_events", "Import HOI4 Events .txt"),
        )
        if path:
            self._import(path)

    def _import(self, path: str) -> None:
        """Read the file in the background, then take its events over."""
        mod_root = self.app.index.root
        language = self.app.app_config.loc_language
        self.wizard.show_status(
            tr("common.status.reading_localisation", "  Reading localisation…")
        )
        run_bg(
            self.win,
            lambda: import_events(path, mod_root, language),
            self._adopt_import,
            self._report_import_error,
        )

    def _report_import_error(self, error: Exception) -> None:
        self.wizard.show_status("")
        report_error(
            str(error),
            error,
            parent=self.win,
            title=tr("dialog.import_error.title", "Import Error"),
        )

    def _adopt_import(self, imported: list[EventRecord]) -> None:
        """Take the events a background import read into the window."""
        wizard = self.wizard
        wizard.form.save()
        wizard.show_status("")
        if not imported:
            messagebox.showwarning(
                tr("dialog.import.title", "Import"),
                tr("event.dialog.no_events_found", "No events found."),
                parent=self.win,
            )
            return
        loaded = [] if only_sample(wizard.events) else wizard.events
        repeated = {event.eid for event in loaded} & {event.eid for event in imported}
        if repeated and not self._import_repeated(sorted(repeated)):
            return
        wizard.events[:] = [*loaded, *imported]
        wizard.select(imported[0])
        wizard.show_status(
            tr(
                "event.status.imported",
                "  ✓  Imported {count} events",
                count=len(imported),
            )
        )

    def _import_repeated(self, event_ids: list[str]) -> bool:
        """Ask whether to import events the window already has."""
        return messagebox.askyesno(
            tr("event.dialog.duplicate_ids.title", "Duplicate IDs"),
            tr(
                "event.dialog.duplicate_ids.body",
                "These event IDs already exist:\n{ids}\n\n"
                "Import anyway? (duplicates will be added as new entries)",
                ids=", ".join(event_ids[:8]),
            ),
            parent=self.win,
        )

    # Export and save

    def generate_txt(self) -> str:
        """The script of all events."""
        self.wizard.form.save()
        return _generators.generate_events_txt(self.wizard.events)

    def _generate_yml(self) -> str:
        """The localisation of all events."""
        self.wizard.form.save()
        return _generators.generate_event_loc_yml(
            self.wizard.events, loc_language=self.app.app_config.loc_language
        )

    def _export_txt(self) -> None:
        if not self.wizard.events:
            messagebox.showwarning(
                tr("dialog.export.title", "Export"),
                tr("event.dialog.no_events", "No events."),
                parent=self.win,
            )
            return
        path = filedialog.asksaveasfilename(
            parent=self.win,
            defaultextension=".txt",
            filetypes=[
                (tr("filetype.hoi4_events", "HOI4 Events"), "*.txt"),
                (tr("filetype.all", "All"), "*.*"),
            ],
            title=tr("filedialog.export_events", "Export Events .txt"),
        )
        if not path:
            return
        try:
            WorkspaceFiles().write_text(path, self.generate_txt(), encoding="utf-8")
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            report_error(
                str(error),
                error,
                parent=self.win,
                title=tr("dialog.export_error.title", "Export Error"),
            )
            return
        self.wizard.show_status(
            tr(
                "event.status.exported",
                "  ✓  Exported {count} events",
                count=len(self.wizard.events),
            )
        )

    def _copy_yml(self) -> None:
        if not self.wizard.events:
            messagebox.showwarning(
                "YML", tr("event.dialog.no_events", "No events."), parent=self.win
            )
            return
        self.win.clipboard_clear()
        self.win.clipboard_append(self._generate_yml())
        self.wizard.show_status(
            tr("common.status.loc_yml_copied", "  ok  Localisation YML copied!")
        )
        loc_target = self.app.app_config.loc_target
        messagebox.showinfo(
            tr("event.dialog.copied.title", "Copied"),
            tr(
                "event.dialog.copied.body",
                "Localisation YML copied to clipboard.\n\nPaste into:\n"
                "  localisation/{directory}/{filename}",
                directory=loc_target.dirname(),
                filename=loc_target.filename("[modname]"),
            ),
            parent=self.win,
        )

    def save_to_mod(self) -> None:
        """Update imported events in their files, and add new ones to one file."""
        app, events = self.app, self.wizard.events
        self.wizard.form.save()
        if not events:
            messagebox.showwarning(
                tr("common.save", "Save"),
                tr("event.dialog.no_events_to_save", "No events to save."),
                parent=self.win,
            )
            return
        ns = sanitize_component(events[0].eid.split(".")[0], fallback="TAG")
        target = self._save_target(ns)
        if target is None:
            return
        mod_root, new_events_file = target
        written: dict[str, list[EventRecord]] = {}
        saved, warnings, errors = save_events(
            app.index,
            app.app_config,
            app,
            mod_root,
            new_events_file,
            on_written=app.note_mod_file_written,
            ns=ns,
            events=events,
            render_event=_generators.render_event_txt,
            render_yml=self._generate_yml,
            on_saved=lambda event, path: written.setdefault(path, []).append(event),
        )
        for path, saved_events in written.items():
            tie_events(saved_events, path)
        messagebox.showinfo(
            tr("dialog.saved_to_mod.title", "Saved to Mod"),
            format_save_summary(saved, warnings, errors),
            parent=self.win,
        )
        if saved:
            self.wizard.show_status(
                tr("common.status.saved_to_mod", "  ok  Saved to mod")
            )

    def _save_target(self, ns: str) -> tuple[str, str] | None:
        """The mod's folder and the file for new events, or None to cancel.

        This asks for the folder, unless every event was loaded from the open mod or
        the user chose a file to add events to.
        """
        root = self.app.index.root
        loaded_from = [event_file(event, root) for event in self.wizard.events]
        if all(loaded_from):
            return root, loaded_from[0]
        path = self.app.edit_events_file
        if path:
            return root or os.path.dirname(os.path.dirname(path)), path
        folder = filedialog.askdirectory(
            parent=self.win,
            title=tr(
                "filedialog.event_mod_root",
                "Select MOD ROOT folder (events appended to events/<ns>.txt)",
            ),
        )
        return (folder, os.path.join(folder, "events", f"{ns}.txt")) if folder else None
