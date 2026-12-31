"""Renames of focus ids: one across the mod, a prefix, and one in the focus form.

The loaded trees are renamed in the editor, so undo covers them and export
writes them. Every other script and localisation file in the loaded mod that
names the focus is listed first and written only when the user applies. That is
Edit > Rename Focus Everywhere. The window also opens after a bulk rename, and
the focus editor offers it after a rename in the form.
"""

from __future__ import annotations

import os
import tkinter as tk
from collections.abc import Callable, Container
from tkinter import messagebox, ttk
from typing import Any

from hoi4cm.core.i18n import tr
from hoi4cm.focus_tree.rename import (
    LoadedRename,
    Renames,
    defined_focuses,
    focus_changes,
    left_in_mod,
    rename_problem,
)
from hoi4cm.mod.focus_references import (
    RenamePlan,
    plan_focus_rename,
    reference_files,
)
from hoi4cm.mod.workspace_files import WorkspaceFiles
from hoi4cm.models import Focus, form_focus_id
from hoi4cm.ui import theme
from hoi4cm.ui.dialogs import setup_dialog
from hoi4cm.ui.file_errors import report_write_failure
from hoi4cm.ui.tasks import run_bg


def problem_text(problem: str) -> str:
    return {
        "empty": tr("rename_everywhere.problem.empty", "Enter the new id."),
        "unchanged": tr(
            "rename_everywhere.problem.unchanged", "The new id is the same as the old."
        ),
        "invalid": tr(
            "rename_everywhere.problem.invalid",
            "Use letters, digits and underscores, not starting with a digit.",
        ),
        "duplicate": tr(
            "rename_everywhere.problem.duplicate", "Another focus already has this id."
        ),
    }.get(problem, "")


def loaded_tree_paths(app: Any) -> list[str]:
    """Files the editor exports itself, which the file scan leaves alone."""
    paths = [app.workspace.main_tree.export_path]
    paths.extend(tree.file_path for tree in app.workspace.extra_trees)
    return [path for path in paths if path]


def summary_text(focus_count: int, plan: RenamePlan) -> str:
    lines = sum(len(rename.changes) for rename in plan.files)
    files = len(plan.files)
    if focus_count:
        text = tr(
            "rename_everywhere.summary",
            "{focuses} loaded focuses change, and {lines} lines in {files} other "
            "files.",
            focuses=focus_count,
            lines=lines,
            files=files,
        )
    elif files:
        text = tr(
            "rename_everywhere.left_over",
            "{lines} lines in {files} other files still have an old ID.",
            lines=lines,
            files=files,
        )
    else:
        return tr("rename_everywhere.none_left", "No other file has an old ID.")
    if len(plan.shared) == 1:
        text += " " + tr(
            "rename_everywhere.shared",
            "{old} is also the id of something else, such as an idea. That keeps its "
            "id and text, and the focus gets a copy of the text.",
            old=next(iter(plan.shared)),
        )
    elif plan.shared:
        text += " " + tr(
            "rename_everywhere.shared_ids",
            "{count} old IDs are also those of something else, such as an idea. That "
            "keeps its ID and text, and the focus gets a copy of the text: {ids}",
            count=len(plan.shared),
            ids=", ".join(sorted(plan.shared)),
        )
    return text


def rename_with_edit(app: Any, focus: Focus, name: str) -> LoadedRename:
    """What an edit of ``focus`` changes in the loaded trees if ``name`` is a new ID."""
    renames = Renames.of_one(focus.name, name)
    return LoadedRename(app.workspace, renames, edited=focus)


def rename_with_code(app: Any, focus: Focus, code: str) -> LoadedRename:
    """The same for an edit of its script. ``ValueError`` if the new ID is taken."""
    name = next(defined_focuses(code), focus.name)
    if name != focus.name and name in app.focuses.names:
        raise ValueError(problem_text("duplicate"))
    return rename_with_edit(app, focus, name)


def rename_copy(copy: Focus, original: str) -> None:
    """Put the ID of a duplicate in place of the ``original`` one in its script."""
    changes = focus_changes([copy], Renames.of_one(original, copy.name))
    for field, value in changes.get(copy.id, {}).items():
        setattr(copy, field, value)


def apply_rename(app: Any, rename: LoadedRename) -> None:
    """Put new IDs into the loaded trees. The caller has to ``touch`` the document."""
    rename.apply(app.index.focus_ids)
    if rename.in_trees:
        app._refresh_tree_meta_panel()


def rename_loaded_trees(
    app: Any, label: str, renames: Renames, *, keep_text: Container[str] = ()
) -> None:
    """Rename the focuses in every loaded tree as one undo step."""
    rename = LoadedRename(app.workspace, renames, keep_text=keep_text)
    app._push_undo(label, touched_ids=rename.touched, tree_state=rename.in_trees)
    apply_rename(app, rename)
    app.focuses.touch()
    app._redraw()
    app._invalidate_focus_list_structure()
    if app.selected:
        app._populate(app.selected)  # Or the form writes the old ID back.


def old_id_in_mod(app: Any) -> str:
    """The ID that other files of the mod can still have for the selected focus.

    Empty if they can't have another one than the form.
    """
    focus = app.selected
    if focus is None or not app.index.loaded:
        return ""
    document = app.focuses
    old = document.names_in_mod.get(focus.id, focus.name)
    if old == (form_focus_id(app._fv_name.get().strip(), focus.name) or focus.name):
        return ""
    known = focus.id in document.names_in_mod or old in app.index.focus_ids
    return old if known else ""


def rename_prefix(app: Any, old: str, new: str) -> None:
    """Rename the loaded focuses, and offer to change the mod's other files."""
    renames = Renames.of_prefix(app.focuses.names, old, new)
    count = sum(len(app.focuses.names[name]) for name in renames)
    rename_loaded_trees(app, "bulk_rename", renames)
    renamed = tr("bulk_rename.renamed_body", "Renamed {count} focus IDs.", count=count)
    if app.index.loaded and (left := left_in_mod(app.focuses)):
        title = tr("bulk_rename.window_title", "Bulk Rename Prefix")
        RenameWindow(app, title, renamed, left)
    else:
        messagebox.showinfo(tr("bulk_rename.renamed_title", "Renamed"), renamed)


def open_rename_everywhere(app: Any) -> None:
    """Show the window for the selected focus."""
    title = tr("rename_everywhere.title", "Rename Focus Everywhere")
    editor = app.__dict__.get("_focus_editor")
    if editor is not None and not editor.flush():
        return
    if editor is None and app.selected is not None:
        app._autosave()  # the sidebar may hold an unsaved id
    focus = app.selected
    if focus is None:
        messagebox.showinfo(
            title, tr("dialog.select_focus_first", "Select a focus first.")
        )
        return
    old = app.focuses.names_in_mod.get(focus.id, focus.name)
    heading = tr("rename_everywhere.rename", "Rename {old} to:", old=old)
    RenameWindow(app, title, heading, Renames({old: focus.name}), focus)


class RenameWindow:
    """Lists what new focus ids change in the mod's other files, and writes that.

    With ``focus``, ``renames`` has only this one. The user can enter another new id
    then, and the loaded trees get it as well.
    """

    def __init__(
        self,
        app: Any,
        title: str,
        heading: str,
        renames: Renames,
        focus: Focus | None = None,
    ) -> None:
        self.app = app
        self._mod_root = app.index.root if app.index.loaded else ""
        self._loaded_paths = loaded_tree_paths(app)
        self._renames = renames
        self._focus = focus
        # The plan in the list, while it can be applied.
        self._plan: RenamePlan | None = None
        # What the user can use while no file is being written.
        self._inputs: list[tk.Entry | tk.Button] = []
        self.win = tk.Toplevel(app)
        self.win.title(title)
        self.win.configure(bg=theme.BG_DARK)
        setup_dialog(self.win, app, 720, 480)
        self.win.minsize(520, 360)
        self._label(heading, theme.TEXT, 10, "bold").pack(
            fill="x", padx=16, pady=(14, 4)
        )
        if focus is not None:
            self._build_entry(focus.name)
        self._status = self._label("", theme.TEXT_DIM, 9)
        self._status.pack(fill="x", padx=16, pady=6)
        self._build_buttons()
        self._label(
            tr(
                "rename_everywhere.undo_note",
                "Rename writes these files at once. Export the loaded trees "
                "afterwards to write the new id there too. Undo only restores the "
                "loaded trees.",
            ),
            theme.TEXT_DIM,
            8,
        ).pack(side="bottom", fill="x", padx=16)
        self._build_list()
        if any(old != new for old, new in renames.items()):
            self._find_uses()

    def _label(self, text: str, color: str, size: int, style: str = "") -> tk.Label:
        return tk.Label(
            self.win,
            text=text,
            bg=theme.BG_DARK,
            fg=color,
            font=(theme.UI_FONT, size, style),
            anchor="w",
            justify="left",
            wraplength=680,
        )

    def _build_entry(self, name: str) -> None:
        self._new = tk.StringVar(value=name)
        self._new.trace_add("write", self._typed)
        entry = tk.Entry(
            self.win,
            textvariable=self._new,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        entry.pack(fill="x", padx=16, ipady=4)
        entry.select_range(0, "end")
        entry.focus_set()
        entry.bind("<Return>", self._find_uses)
        self._inputs.append(entry)

    def _build_buttons(self) -> None:
        row = tk.Frame(self.win, bg=theme.BG_DARK)
        row.pack(side="bottom", fill="x", padx=16, pady=10)
        self._apply_button = tk.Button(
            row,
            text=tr("rename_everywhere.apply", "Rename"),
            command=self._apply,
            state="disabled",
            bg=theme.GREEN_BG,
            fg=theme.GREEN_LIGHT,
            relief="flat",
            padx=14,
            pady=5,
            font=(theme.UI_FONT, 10, "bold"),
        )
        self._apply_button.pack(side="right")
        if self._focus is None:  # The bulk rename is done, so there's no cancelling it.
            leave = tr("common.close", "Close")
        else:
            leave = tr("common.cancel", "Cancel")
            find = tr("rename_everywhere.find", "Find Uses")
            self._button(row, find, self._find_uses).pack(side="left")
        self._button(row, leave, self.win.destroy).pack(side="right", padx=4)

    def _button(
        self, row: tk.Frame, text: str, command: Callable[[], None]
    ) -> tk.Button:
        button = tk.Button(
            row,
            text=text,
            command=command,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            relief="flat",
            padx=12,
            pady=5,
            font=(theme.UI_FONT, 9, "bold"),
        )
        self._inputs.append(button)
        return button

    def _build_list(self) -> None:
        frame = tk.Frame(self.win, bg=theme.BG_DARK)
        frame.pack(fill="both", expand=True, padx=16)
        self._list = ttk.Treeview(frame, show="tree", style="Project.Treeview")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self._list.yview)
        self._list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self._list.pack(side="left", fill="both", expand=True)

    def _typed(self, *_args: object) -> None:
        """Another new id needs another search."""
        self._renames = Renames(dict.fromkeys(self._renames, self._new.get().strip()))
        self._forget_plan()

    def _forget_plan(self) -> None:
        self._plan = None
        self._apply_button.config(state="disabled")

    def _problem(self) -> str:
        """Why the new id is refused.

        Another focus can have it in the editor or, if it was renamed there, in files.
        """
        document = self.app.focuses
        others = [focus for focus in document.values() if focus is not self._focus]
        taken = {focus.name for focus in others}
        taken |= {document.names_in_mod.get(focus.id, focus.name) for focus in others}
        ((old, new),) = self._renames.items()
        return rename_problem(taken, old, new)

    def _find_uses(self, *_args: object) -> None:
        self._forget_plan()
        if self._focus is not None and (problem := self._problem()):
            self._status.config(text=problem_text(problem))
            return
        renames = self._renames
        if not self._mod_root:
            self._show_plan(renames, RenamePlan())
            return
        self._status.config(
            text=tr("rename_everywhere.searching", "Searching the mod…")
        )
        run_bg(
            self.win,
            self._search(renames),
            lambda plan: self._show_plan(renames, plan),
            lambda error: self._status.config(text=str(error)),
            scope="document",
        )

    def _search(self, renames: Renames) -> Callable[[], RenamePlan]:
        """The search for a background thread, which can't look at the trees."""
        new_ids = self.app.focuses.names.keys() & renames.values()
        exported = new_ids.intersection(self.app.index.focus_ids)
        return lambda: plan_focus_rename(
            reference_files(self._mod_root, self._loaded_paths),
            renames,
            exported=exported,
        )

    def _show_plan(self, renames: Renames, plan: RenamePlan) -> None:
        if renames is not self._renames:
            return  # The user has typed on.
        self._list.delete(*self._list.get_children())
        if plan.taken_in:
            self._status.config(
                text=tr(
                    "rename_everywhere.taken",
                    "The mod already uses {new}, in {file}.",
                    new=plan.taken,
                    file=self._relative(plan.taken_in),
                )
            )
            return
        for file in plan.files:
            text = f"{self._relative(file.path)}  ({len(file.changes)})"
            node = self._list.insert("", "end", text=text)
            for change in file.changes:
                self._list.insert(node, "end", text=f"{change.line}: {change.text}")
        in_trees = LoadedRename(
            self.app.workspace, self._for_trees(), keep_text=plan.shared
        ).touched
        self._status.config(text=summary_text(len(in_trees), plan))
        if in_trees or plan.files:
            self._plan = plan
            self._apply_button.config(state="normal")
        else:
            self._note_in_mod()

    def _relative(self, path: str) -> str:
        return os.path.relpath(path, self._mod_root)

    def _for_trees(self) -> Renames:
        """The new id for the loaded trees, unless they have it."""
        if self._focus is None:
            return Renames()
        return Renames.of_one(self._focus.name, *self._renames.values())

    def _note_in_mod(self) -> None:
        """The mod's other files have the new ids."""
        document = self.app.focuses
        for new in self._renames.values():
            for focus_id in document.names.get(new, ()):
                document.names_in_mod[focus_id] = new

    def _set_writing(self, writing: bool) -> None:
        # Closing now would leave the files renamed and the loaded trees not.
        close = (lambda: None) if writing else self.win.destroy
        self.win.protocol("WM_DELETE_WINDOW", close)
        for widget in self._inputs:
            widget.config(state="disabled" if writing else "normal")

    def _apply(self) -> None:
        plan = self._plan
        if plan is None:
            return
        self._forget_plan()
        self._set_writing(True)
        search = self._search(self._renames)

        def write() -> RenamePlan:
            """Write the plan if the mod still matches it; return the current one."""
            current = search() if plan.files else plan
            if current == plan:
                WorkspaceFiles().write_texts(
                    [(file.path, file.text, file.encoding) for file in plan.files]
                )
            return current

        def failed(error: Exception) -> None:
            self._set_writing(False)
            report_write_failure(self.win, plan.files[0].path, error)

        run_bg(
            self.win,
            write,
            lambda current: self._written(plan, current),
            failed,
            scope="document",
        )

    def _written(self, plan: RenamePlan, current: RenamePlan) -> None:
        self._set_writing(False)
        if current != plan:
            self._show_plan(self._renames, current)
            changed = tr(
                "rename_everywhere.changed",
                "The mod's files changed since the search. Check the new list.",
            )
            self._status.config(text=f"{changed} {self._status.cget('text')}")
            return
        for file in plan.files:
            self.app.note_mod_file_written(file.path)
        if renames := self._for_trees():
            rename_loaded_trees(
                self.app, "rename everywhere", renames, keep_text=plan.shared
            )
        self._note_in_mod()
        self.win.destroy()


__all__ = [
    "RenameWindow",
    "apply_rename",
    "old_id_in_mod",
    "open_rename_everywhere",
    "problem_text",
    "rename_copy",
    "rename_prefix",
    "rename_with_code",
    "rename_with_edit",
]
