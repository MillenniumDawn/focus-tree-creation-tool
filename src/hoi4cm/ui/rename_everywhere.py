"""Edit > Rename Focus Everywhere: rename one focus id across the mod, with a preview.

The loaded trees are renamed in the editor, so undo covers them and export
writes them. Every other script and localisation file in the loaded mod that
names the focus is listed first and written only when the user applies.
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Literal

from hoi4cm.core.i18n import tr
from hoi4cm.focus_tree.rename import focus_changes, rename_problem, tree_changes
from hoi4cm.mod.focus_references import (
    RenamePlan,
    plan_focus_rename,
    reference_files,
)
from hoi4cm.mod.workspace_files import WorkspaceFiles
from hoi4cm.ui import theme
from hoi4cm.ui.file_errors import report_write_failure
from hoi4cm.ui.tasks import run_bg
from hoi4cm.ui.widgets import grab_when_visible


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
    paths = [getattr(app, "edit_focus_file", "") or ""]
    paths.extend(tree.file_path for tree in app._extra_trees)
    return [path for path in paths if path]


def summary_text(focus_count: int, plan: RenamePlan, old: str) -> str:
    text = tr(
        "rename_everywhere.summary",
        "{focuses} loaded focuses change, and {lines} lines in {files} other files.",
        focuses=focus_count,
        lines=sum(len(rename.changes) for rename in plan.files),
        files=len(plan.files),
    )
    if plan.shared:
        text += " " + tr(
            "rename_everywhere.shared",
            "{old} is also the id of something else, such as an idea. That keeps its "
            "id and text, and the focus gets a copy of the text.",
            old=old,
        )
    return text


def _rename_loaded_trees(app: Any, old: str, new: str, *, keep_text: bool) -> None:
    """Rename the focus in every loaded tree as one undo step."""
    focuses = focus_changes(app.focuses.values(), old, new, keep_text=keep_text)
    main = tree_changes(
        {
            "country_raw": getattr(app, "_tree_country_raw", ""),
            "tree_extras": getattr(app, "_tree_extras", {}),
            "shared_focuses": list(app._shared_focuses),
            "joint_focuses": list(app._joint_focuses),
        },
        old,
        new,
    )
    extra = [tree_changes(tree.script_info(), old, new) for tree in app._extra_trees]
    app._push_undo(
        "rename everywhere",
        touched_ids=set(focuses),
        document_state=bool(main or any(extra)),
    )
    for focus_id, fields in focuses.items():
        for field, value in fields.items():
            setattr(app.focuses[focus_id], field, value)
    if "country_raw" in main:
        app._tree_country_raw = main["country_raw"]
    if "tree_extras" in main:
        app._tree_extras = main["tree_extras"]
    app._shared_focuses[:] = main.get("shared_focuses", app._shared_focuses)
    app._joint_focuses[:] = main.get("joint_focuses", app._joint_focuses)
    for tree, changes in zip(app._extra_trees, extra, strict=True):
        for field, value in changes.items():
            if field == "tree_extras":
                tree.extras[field] = value
            else:
                setattr(tree.metadata, field, value)
    app.focuses.touch()
    app._redraw()
    app._invalidate_focus_list_structure()
    app._refresh_tree_meta_panel()


def open_rename_everywhere(app: Any) -> None:
    """Show the dialog for the selected focus."""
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
    old = focus.name
    mod_root = app.index.root if app.index.loaded else ""
    loaded_paths = loaded_tree_paths(app)

    win = tk.Toplevel(app)
    win.title(title)
    win.configure(bg=theme.BG_DARK)
    win.geometry("720x480")
    win.minsize(520, 360)
    grab_when_visible(win)

    tk.Label(
        win,
        text=tr("rename_everywhere.rename", "Rename {old} to:", old=old),
        bg=theme.BG_DARK,
        fg=theme.TEXT,
        font=(theme.UI_FONT, 10, "bold"),
        anchor="w",
    ).pack(fill="x", padx=16, pady=(14, 4))
    new_var = tk.StringVar(value=old)
    entry = tk.Entry(
        win,
        textvariable=new_var,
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

    status = tk.Label(
        win,
        text="",
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        anchor="w",
        justify="left",
        wraplength=680,
    )
    status.pack(fill="x", padx=16, pady=6)

    buttons = tk.Frame(win, bg=theme.BG_DARK)
    buttons.pack(side="bottom", fill="x", padx=16, pady=10)
    tk.Label(
        win,
        text=tr(
            "rename_everywhere.undo_note",
            "Rename writes these files at once. Export the loaded trees afterwards to "
            "write the new id there too. Undo only restores the loaded trees.",
        ),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        anchor="w",
        justify="left",
        wraplength=680,
    ).pack(side="bottom", fill="x", padx=16)
    frame = tk.Frame(win, bg=theme.BG_DARK)
    frame.pack(fill="both", expand=True, padx=16)
    tree = ttk.Treeview(frame, show="tree", style="Project.Treeview")
    scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)

    # The new id and its plan, while the plan on show can be applied.
    ready: list[tuple[str, RenamePlan]] = []

    def forget_plan(*_args: object) -> None:
        ready.clear()
        apply_button.config(state="disabled")

    def scan(new: str) -> RenamePlan:
        return plan_focus_rename(reference_files(mod_root, loaded_paths), old, new)

    def relative(path: str) -> str:
        return os.path.relpath(path, mod_root)

    def show_plan(new: str, plan: RenamePlan) -> None:
        if new != new_var.get().strip():
            return
        tree.delete(*tree.get_children())
        if plan.taken_in:
            status.config(
                text=tr(
                    "rename_everywhere.taken",
                    "The mod already uses {new}, in {file}.",
                    new=new,
                    file=relative(plan.taken_in),
                )
            )
            return
        for rename in plan.files:
            node = tree.insert(
                "", "end", text=f"{relative(rename.path)}  ({len(rename.changes)})"
            )
            for change in rename.changes:
                tree.insert(node, "end", text=f"{change.line}: {change.text}")
        changed = focus_changes(app.focuses.values(), old, new, keep_text=plan.shared)
        status.config(text=summary_text(len(changed), plan, old))
        ready[:] = [(new, plan)]
        apply_button.config(state="normal")

    def scan_failed(error: Exception) -> None:
        status.config(text=str(error))

    def find_uses(*_args: object) -> None:
        new = new_var.get().strip()
        forget_plan()
        problem = rename_problem((f.name for f in app.focuses.values()), old, new)
        if problem:
            status.config(text=problem_text(problem))
            return
        if not mod_root:
            show_plan(new, RenamePlan())
            return
        status.config(text=tr("rename_everywhere.searching", "Searching the mod…"))
        run_bg(
            win,
            lambda: scan(new),
            lambda plan: show_plan(new, plan),
            scan_failed,
            scope="document",
        )

    def set_writing(writing: bool) -> None:
        # Closing now would leave the files renamed and the loaded trees not.
        win.protocol("WM_DELETE_WINDOW", (lambda: None) if writing else win.destroy)
        state: Literal["normal", "disabled"] = "disabled" if writing else "normal"
        entry.config(state=state)
        cancel_button.config(state=state)
        find_button.config(state=state)

    def apply() -> None:
        new, plan = ready[0]
        forget_plan()
        set_writing(True)

        def write() -> RenamePlan:
            """Write the plan if the mod still matches it; return the current one."""
            current = scan(new) if plan.files else plan
            if current == plan:
                WorkspaceFiles().write_texts(
                    [(file.path, file.text, file.encoding) for file in plan.files]
                )
            return current

        def written(current: RenamePlan) -> None:
            set_writing(False)
            if current != plan:
                show_plan(new, current)
                changed = tr(
                    "rename_everywhere.changed",
                    "The mod's files changed since the search. Check the new list.",
                )
                status.config(text=f"{changed} {status.cget('text')}")
                return
            for file in plan.files:
                app.note_mod_file_written(file.path)
            _rename_loaded_trees(app, old, new, keep_text=plan.shared)
            app._populate(focus)
            win.destroy()

        def failed(error: Exception) -> None:
            set_writing(False)
            report_write_failure(win, plan.files[0].path, error)

        run_bg(win, write, written, failed, scope="document")

    apply_button = tk.Button(
        buttons,
        text=tr("rename_everywhere.apply", "Rename"),
        command=apply,
        state="disabled",
        bg=theme.GREEN_BG,
        fg=theme.GREEN_LIGHT,
        relief="flat",
        padx=14,
        pady=5,
        font=(theme.UI_FONT, 10, "bold"),
    )
    apply_button.pack(side="right")
    cancel_button = tk.Button(
        buttons,
        text=tr("common.cancel", "Cancel"),
        command=win.destroy,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        padx=12,
        pady=5,
        font=(theme.UI_FONT, 9, "bold"),
    )
    cancel_button.pack(side="right", padx=4)
    find_button = tk.Button(
        buttons,
        text=tr("rename_everywhere.find", "Find Uses"),
        command=find_uses,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        padx=12,
        pady=5,
        font=(theme.UI_FONT, 9, "bold"),
    )
    find_button.pack(side="left")
    entry.bind("<Return>", find_uses)
    new_var.trace_add("write", forget_plan)


__all__ = ["open_rename_everywhere"]
