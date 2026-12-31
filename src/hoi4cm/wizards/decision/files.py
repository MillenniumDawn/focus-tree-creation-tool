"""Import, export and save for the Decision Maker."""

import os
import tkinter as tk
from collections.abc import Iterable, Sequence
from functools import partial
from tkinter import filedialog, messagebox
from typing import TYPE_CHECKING, Any

from hoi4cm.core import parse_loc_values, read_existing_file, sanitize_component, tr
from hoi4cm.core.logger import get_logger
from hoi4cm.mod import WorkspaceFiles, glob_script_paths
from hoi4cm.mod.localisation import localisation_root
from hoi4cm.ui import report_error, run_bg, theme
from hoi4cm.wizards import _generators
from hoi4cm.wizards._layout import button
from hoi4cm.wizards._saves import check_records, save_decisions
from hoi4cm.wizards._search_list import open_search_dialog
from hoi4cm.wizards._shared import show_save_summary
from hoi4cm.wizards.decision.records import (
    adopt_decision_imports,
    apply_record_texts,
    import_localisation,
    is_category_path,
    read_decision_imports,
    repeated_decision_ids,
    scripted_loc_blocks,
    scripted_loc_keys,
)

if TYPE_CHECKING:
    from hoi4cm.wizards.decision.window import DecisionWizard


class DecisionFileActions:
    """Import from the mod, and export and save to it."""

    def __init__(self, wizard: DecisionWizard) -> None:
        self.wizard = wizard
        self.app = wizard.app
        self.win = wizard.win

    def build_buttons(self) -> None:
        """Add this part's buttons to the window's header and footer."""
        header, footer = self.wizard.layout.header, self.wizard.layout.footer
        for label, command in (
            (tr("common.import_txt", "Import .txt"), self._choose_import),
            (tr("common.import_yml_loc", "Import .yml loc"), self._import_yml_loc),
            (
                tr("common.import_scripted_loc", "Import scripted_loc"),
                self._import_scripted_loc,
            ),
        ):
            button(header, label, command, theme.TEAL)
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
        """Let the user pick from the mod's decisions files."""
        files = self._mod_decisions_files()
        if not files:
            return

        def import_picked(paths: list[str], dialog: tk.Toplevel) -> None:
            dialog.destroy()
            self._import(paths)

        open_search_dialog(
            self.win,
            [(os.path.basename(path), path) for path in files],
            import_picked,
            title=tr("decision.browse_mod_decisions.title", "Browse Mod Decisions"),
            header=tr("decision.browse_mod_decisions.header", "BROWSE MOD DECISIONS"),
            hint=tr(
                "decision.browse_mod_decisions.hint",
                "Select a file to import. Already-loaded decisions are preserved.",
            ),
            action=tr("common.import_selected", "Import Selected"),
            selectmode="extended",
        )

    def _mod_decisions_files(self) -> list[str]:
        """The mod's decisions files. Tells the user when there are none."""
        index = self.app.index
        folder = os.path.join(index.root or "", "common", "decisions")
        if not index.loaded or not index.root:
            title = tr("dialog.no_mod_loaded.title", "No Mod Loaded")
            text = tr(
                "decision.dialog.load_mod_to_browse",
                "Load a mod first to browse existing decisions.",
            )
        elif not os.path.isdir(folder):
            title = tr("dialog.not_found.title", "Not Found")
            text = tr(
                "decision.dialog.no_decisions_dir",
                "No common/decisions/ directory found in mod.",
            )
        elif files := glob_script_paths(folder):
            return files
        else:
            title = tr("dialog.no_files_found.title", "No Files Found")
            text = tr(
                "decision.dialog.no_decision_files",
                "No .txt files found in common/decisions/.",
            )
        messagebox.showinfo(title, text, parent=self.win)
        return []

    def _choose_import(self) -> None:
        paths = filedialog.askopenfilenames(
            parent=self.win,
            title=tr(
                "filedialog.import_decisions",
                "Import decisions .txt (+ optionally loc .yml)",
            ),
            filetypes=[
                (tr("filetype.hoi4_files", "HOI4 files"), "*.txt *.yml"),
                (tr("filetype.txt", "TXT"), "*.txt"),
                (tr("filetype.yml", "YML"), "*.yml"),
                (tr("filetype.all", "All"), "*.*"),
            ],
        )
        if paths:
            self._import(paths)

    def _import(self, paths: Sequence[str]) -> None:
        """Read the files in the background, then take their records over."""
        txt_paths = [path for path in paths if path.lower().endswith(".txt")]
        yml_paths = [path for path in paths if path.lower().endswith(".yml")]
        source_path = (txt_paths or paths)[0]
        # Decisions files come first, so their order sets the order of the categories.
        txt_paths.sort(key=is_category_path)
        mod_root = self.app.index.root
        language = self.app.app_config.loc_language
        # The texts of .yml files picked here can differ from those in the mod.
        texts_from = None if yml_paths else localisation_root(mod_root, source_path)
        self.wizard.show_status(
            tr("common.status.reading_localisation", "  Reading localisation…")
        )
        run_bg(
            self.win,
            lambda: read_decision_imports(
                txt_paths,
                is_category_path,
                import_localisation(yml_paths, mod_root, source_path, language),
            ),
            lambda results: self._adopt_imports(results, texts_from),
            lambda error: self._adopt_imports([(source_path, False, [], [], 0, error)]),
        )

    def _adopt_imports(
        self, results: list[tuple[Any, ...]], texts_from: str | None = None
    ) -> None:
        """Take the records a background import read into the window.

        ``texts_from`` is the mod that their texts were read from.
        """
        wizard = self.wizard
        wizard.form.save()
        repeated = repeated_decision_ids(results, wizard.decs)
        if repeated and not self._import_repeated(repeated):
            wizard.show_status("")
            return
        wizard.snapshot()
        known = len(wizard.cats)
        count, errors = adopt_decision_imports(results, wizard.cats, wizard.decs)
        wizard.files.note_imports(results, texts_from)
        if added := wizard.cats[known:]:
            wizard.open_new("cat", added[0]["uid"])
        else:
            wizard.refresh()
        wizard.autosave()
        wizard.show_status(
            tr(
                "decision.status.imported",
                "  ✓  Imported {count} decisions",
                count=count,
            )
        )
        # Last, because an autosave of the old form can run while a message is open.
        for error in errors:
            report_error(
                str(error),
                error,
                parent=self.win,
                title=tr("dialog.import_error.title", "Import Error"),
            )

    def _import_repeated(self, decision_ids: list[str]) -> bool:
        """Ask whether to import decisions the window already has."""
        return messagebox.askyesno(
            tr("decision.dialog.duplicate_ids.title", "Duplicate Decisions"),
            tr(
                "decision.dialog.duplicate_ids.body",
                "These decisions are in the list already ({count}):\n{ids}\n\n"
                "Import anyway? You can't save while a decision is in the list twice.",
                count=len(decision_ids),
                ids="\n".join(decision_ids[:8])
                + ("\n…" if len(decision_ids) > 8 else ""),
            ),
            parent=self.win,
        )

    def _import_scripted_loc(self) -> None:
        """Apply the keys of scripted_localisation files to the loaded records."""
        paths = filedialog.askopenfilenames(
            parent=self.win,
            title=tr(
                "filedialog.import_scripted_localisation",
                "Import scripted_localisation .txt files",
            ),
            filetypes=[
                (tr("filetype.hoi4_txt", "HOI4 txt"), "*.txt"),
                (tr("filetype.all", "All"), "*.*"),
            ],
        )
        keys: dict[str, str] = {}
        for path in paths:
            try:
                raw, _encoding = read_existing_file(
                    path, "scripted localisation file could not be read"
                )
                keys.update(scripted_loc_keys(raw))
            except (OSError, ValueError) as error:
                get_logger("decision").debug(
                    "scripted loc read failed %s: %s", path, error
                )
        if keys:
            count = self._apply_texts(keys, "GET_{id}_name", "GET_{id}_desc")
            self.wizard.show_status(
                tr(
                    "decision.status.scripted_loc_applied",
                    "  ✓  Scripted loc applied — {count} entries matched",
                    count=count,
                )
            )
        elif paths:
            self.wizard.show_status(
                tr(
                    "decision.status.no_defined_text",
                    "  ⚠  No defined_text blocks found",
                )
            )

    def _import_yml_loc(self) -> None:
        """Apply the names and descriptions of localisation files to the records."""
        paths = filedialog.askopenfilenames(
            parent=self.win,
            title=tr(
                "filedialog.import_localisation_yml", "Import localisation .yml files"
            ),
            filetypes=[
                (tr("filetype.yml_localisation", "YML localisation"), "*.yml"),
                (tr("filetype.all", "All"), "*.*"),
            ],
        )
        texts: dict[str, str] = {}
        for path in paths:
            try:
                raw, _encoding = read_existing_file(
                    path, "localisation file could not be read"
                )
            except OSError as error:
                report_error(
                    str(error),
                    error,
                    parent=self.win,
                    title=tr("dialog.yml_error.title", "YML Error"),
                )
                return
            texts.update(parse_loc_values(raw))
        if paths:
            count = self._apply_texts(texts, "{id}", "{id}_desc")
            self.wizard.show_status(
                tr(
                    "decision.status.localisation_applied",
                    "  ✓  Localisation applied — {count} entries matched",
                    count=count,
                )
            )

    def _apply_texts(self, texts: dict[str, str], name_key: str, desc_key: str) -> int:
        """Set the names and descriptions in ``texts``; return how many matched."""
        wizard = self.wizard
        wizard.snapshot()
        count = apply_record_texts(wizard.cats, wizard.decs, texts, name_key, desc_key)
        wizard.refresh()
        return count

    # Export and save

    def _export_txt(self) -> None:
        if not self.wizard.code.apply():
            return
        path = filedialog.asksaveasfilename(
            parent=self.win,
            title=tr("filedialog.export_decisions", "Export decisions .txt"),
            defaultextension=".txt",
            filetypes=[
                (tr("filetype.hoi4_decisions", "HOI4 decisions"), "*.txt"),
                (tr("filetype.all", "All"), "*.*"),
            ],
        )
        if not path:
            return
        wizard, code = self.wizard, self.wizard.code
        wizard.form.save()
        stem, extension = os.path.splitext(path)
        categories_path = f"{stem}_categories{extension}"
        try:
            check_records(_generators.decision_scripts(wizard.cats, wizard.decs))
            # Both files or neither: a half-written pair is worse than no export.
            WorkspaceFiles().write_texts(
                [
                    (path, code.gen_decisions_file(), "utf-8"),
                    (categories_path, code.gen_categories_file(), "utf-8"),
                ]
            )
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            report_error(
                str(error),
                error,
                parent=self.win,
                title=tr("dialog.export_error.title", "Export Error"),
            )
            return
        self.wizard.show_status(tr("decision.status.exported", "  ✓  Exported"))

    def _copy_yml(self) -> None:
        if not self.wizard.code.apply():
            return
        self.win.clipboard_clear()
        self.win.clipboard_append(self.wizard.code.gen_yml())
        self.wizard.show_status(
            tr("common.status.yml_copied", "  ok  YML copied to clipboard")
        )

    def save_to_mod(self) -> None:
        """Write the records to the files they came from, or to new ones."""
        app, wizard, files = self.app, self.wizard, self.wizard.files
        wizard.form.save()
        wizard.history.end_edit()  # so that an undo leads back to what was saved
        if not wizard.code.apply():
            return
        if not wizard.cats:
            messagebox.showwarning(
                tr("decision.dialog.empty.title", "Empty"),
                tr("decision.dialog.empty.body", "No categories to save."),
                parent=self.win,
            )
            return
        mod_root = self._save_root()
        if not mod_root:
            return
        folder = os.path.join(mod_root, "common", "decisions")
        ns = sanitize_component(wizard.cats[0]["cat_id"].split("_")[0], fallback="TAG")
        decision_files = files.decision_files(
            wizard.cats, mod_root, os.path.join(folder, f"{ns}_decisions.txt")
        )
        # A second definition of a category would take the place of the first one.
        in_mod = files.categories_in_mod(wizard.cats, mod_root)
        category_files = files.category_files(
            [cat for cat in wizard.cats if cat["cat_id"] not in in_mod],
            mod_root,
            os.path.join(folder, "categories", f"{ns}_categories.txt"),
        )
        if not self._may_overwrite(decision_files, category_files):
            return

        def note_saved(path: str) -> None:
            if path in decision_files:
                files.note_decisions_saved(path, decision_files[path], wizard.decs)
            else:
                files.note_categories_saved(path, category_files[path])

        saved, warnings, errors = save_decisions(
            app.index,
            app.app_config,
            app,
            mod_root,
            on_saved=note_saved,
            on_written=app.note_mod_file_written,
            on_texts_saved=partial(
                files.note_texts_saved, mod_root, wizard.cats, wizard.decs
            ),
            ns=ns,
            records=_generators.decision_scripts(wizard.cats, wizard.decs),
            decisions={
                path: partial(files.render_decisions, path, cats, wizard.decs)
                for path, cats in decision_files.items()
            },
            categories={
                path: partial(files.render_categories, path, cats)
                for path, cats in category_files.items()
            },
            in_mod=in_mod,
            texts=files.text_changes(mod_root, wizard.cats, wizard.decs),
            sloc_blocks=(
                scripted_loc_blocks(wizard.cats, wizard.decs_for)
                if app.edit_scripted_loc_file
                else []
            ),
        )
        show_save_summary(self.win, saved, warnings, errors)
        if saved:
            wizard.show_status(tr("common.status.saved_to_mod", "  ok  Saved to mod"))

    def _save_root(self) -> str:
        """The loaded mod's folder, or else one the user picks."""
        root = self.app.index.root
        if root and os.path.isdir(root):
            return root
        return filedialog.askdirectory(
            parent=self.win,
            title=tr("filedialog.decision_mod_root", "Select MOD ROOT folder"),
        )

    def _may_overwrite(
        self, decision_files: Iterable[str], category_files: Iterable[str]
    ) -> bool:
        """Ask before a save replaces a file the records did not come from."""
        files, cats = self.wizard.files, self.wizard.cats
        for paths, holds, title, question in (
            (
                decision_files,
                files.holds_decisions,
                tr(
                    "decision.dialog.overwrite_decisions.title",
                    "Overwrite Existing Decisions",
                ),
                tr(
                    "decision.dialog.overwrite_decisions.body",
                    "This decisions file was not imported by the wizard.\n"
                    "Overwrite its existing contents?",
                ),
            ),
            (
                category_files,
                files.holds_categories,
                tr(
                    "decision.dialog.overwrite_categories.title",
                    "Overwrite Existing Decision Categories",
                ),
                tr(
                    "decision.dialog.overwrite_categories.body",
                    "This decision categories file was not imported by the wizard.\n"
                    "Overwrite its existing contents?",
                ),
            ),
        ):
            replaces = any(
                os.path.isfile(path) and not holds(path, cats) for path in paths
            )
            if replaces and not messagebox.askyesno(title, question, parent=self.win):
                return False
        return True
