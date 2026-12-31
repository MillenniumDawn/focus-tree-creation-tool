"""Where an export writes a tree, and the texts that the mod doesn't have yet."""

from __future__ import annotations

import os
from pathlib import Path
from tkinter import filedialog
from typing import Any

from hoi4cm.core.i18n import tr
from hoi4cm.core.paths import read_file
from hoi4cm.editor import resolve_project_paths
from hoi4cm.focus_tree.loc import LocTarget, loc_file_language


def find_tree_files(app: Any) -> None:
    """Point the trees of a project at their files in the loaded mod.

    A project can be opened before its mod. Undo then brings back copies of its trees
    from before the mod was loaded.
    """
    main_tree = app.workspace.main_tree
    stored = main_tree.file_path
    root = app.index.root or ""
    resolve_project_paths(app.workspace, root if os.path.isdir(root) else None)
    if app._navigation_source == stored:
        app._navigation_source = main_tree.file_path


def new_loc_file(
    focus_path: str, stem: str, mod_root: str | None, target: LocTarget
) -> tuple[str | None, str]:
    """The mod of a focus file, and the localisation file for its new texts.

    ``mod_root`` is the loaded mod, which can be another one. ``stem`` is the name of
    the localisation file without its language. The user chooses it without a mod.
    """
    name = target.filename(stem)
    folder = os.path.dirname(os.path.abspath(focus_path))
    if not mod_root or not _is_in(folder, mod_root):
        mod_root = _mod_of(folder) or mod_root
    if mod_root:
        return mod_root, os.path.join(mod_root, "localisation", target.dirname(), name)
    chosen = filedialog.asksaveasfilename(
        defaultextension=".yml",
        filetypes=[
            (tr("filetype.yml_localisation", "YML localisation"), "*.yml"),
            (tr("filetype.all", "All"), "*.*"),
        ],
        initialfile=name,
        title=tr(
            "filedialog.save_localisation_yml",
            "Save Localisation .yml  (should go in localisation/{language}/)",
            language=target.dirname(),
        ),
    )
    return None, chosen or os.path.join(folder, name)


def is_loc_file_for(path: str, language: str) -> bool:
    """Whether ``path`` is a localisation file that can take texts in ``language``.

    After a change of the language, the tree still has the file of the other one.
    """
    if not os.path.isfile(path):
        return False
    return loc_file_language(path, read_file(path)) in ("", language)


def _is_in(folder: str, mod_root: str) -> bool:
    return Path(folder).resolve().is_relative_to(Path(mod_root).resolve())


def _mod_of(folder: str) -> str | None:
    """The nearest of the five folders above ``folder`` that looks like a mod."""
    for _ in range(5):
        folder = os.path.dirname(folder)
        if all(
            os.path.isdir(os.path.join(folder, name))
            for name in ("common", "localisation")
        ):
            return folder
    return None


__all__ = ["find_tree_files", "is_loc_file_for", "new_loc_file"]
