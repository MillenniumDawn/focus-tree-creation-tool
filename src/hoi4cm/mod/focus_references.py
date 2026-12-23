"""Find and rewrite the mod files that name a focus, for a rename.

Script files under ``common/``, ``events/`` and ``history/`` name a focus in
triggers, effects and AI plans. Localisation files hold its title and
description under ``OLD`` and ``OLD_desc``, and embed them in other texts as
``$OLD$``. :func:`plan_focus_rename` reads the files and returns what would
change, for a preview. It writes nothing.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from hoi4cm.core.paths import read_file_with_encoding
from hoi4cm.focus_tree.rename import (
    defines_focus,
    rename_in_script,
    rename_text_references,
)

SCRIPT_DIRS = ("common", "events", "history")
LOC_DIR = "localisation"
Reader = Callable[[str], tuple[str | None, str | None]]


@dataclass(frozen=True)
class LineChange:
    line: int
    text: str


@dataclass(frozen=True)
class FileRename:
    """One file's text after a rename, and its lines that changed."""

    path: str
    text: str
    encoding: str
    changes: tuple[LineChange, ...]


@dataclass(frozen=True)
class RenamePlan:
    """What a rename would write.

    ``shared`` means another object, such as an idea, has the old id. It keeps
    the id and its text, and the focus gets a copy of the text. ``taken_in`` is
    a file that already uses the new id, which rules the rename out.
    """

    files: tuple[FileRename, ...] = ()
    shared: bool = False
    taken_in: str = ""


def reference_files(mod_root: str, skip: Iterable[str] = ()) -> Iterator[str]:
    """Script ``.txt`` and localisation ``.yml`` files below ``mod_root``.

    ``skip`` holds files the editor writes itself, such as the loaded trees.
    """
    skipped = {os.path.normcase(os.path.normpath(path)) for path in skip}
    for folder, extension in (
        *((name, ".txt") for name in SCRIPT_DIRS),
        (LOC_DIR, ".yml"),
    ):
        top = os.path.join(mod_root, folder)
        for directory, dirnames, filenames in os.walk(top):
            dirnames.sort()
            for filename in sorted(filenames):
                if not filename.casefold().endswith(extension):
                    continue
                path = os.path.join(directory, filename)
                if os.path.normcase(os.path.normpath(path)) not in skipped:
                    yield path


def _loc_line(focus_id: str) -> re.Pattern[str]:
    """The title and description lines of ``focus_id``, split after the id."""
    return re.compile(
        rf"^([ \t]*){re.escape(focus_id)}((?:_desc)?[ \t]*:[^\r\n]*)(\r?\n|\Z)",
        re.MULTILINE,
    )


def rename_in_loc(text: str, old: str, new: str, *, copy: bool = False) -> str:
    """``text`` with the focus's lines moved to ``new``, or copied to it."""
    if copy:
        return _loc_line(old).sub(
            lambda m: f"{m[1]}{old}{m[2]}{m[3] or '\n'}{m[1]}{new}{m[2]}{m[3]}", text
        )
    moved = _loc_line(old).sub(rf"\g<1>{new}\g<2>\g<3>", text)
    return rename_text_references(moved, old, new)


def _changed_lines(before: str, after: str) -> tuple[LineChange, ...]:
    """The lines of ``after`` that differ or are new. No line is ever removed."""
    old_lines = before.split("\n")
    new_lines = after.split("\n")
    added = len(new_lines) > len(old_lines)
    changes = []
    position = 0
    for number, line in enumerate(new_lines, start=1):
        if position < len(old_lines) and line == old_lines[position]:
            position += 1
        else:
            changes.append(LineChange(number, line.strip()))
            position += not added
    return tuple(changes)


def _mentions(path: str, needles: Iterable[bytes]) -> bool:
    """A quick byte check, so files that never name the focus are not decoded."""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return False
    return any(needle in data for needle in needles)


def plan_focus_rename(
    paths: Iterable[str],
    old: str,
    new: str,
    *,
    read: Reader = read_file_with_encoding,
) -> RenamePlan:
    """What renaming focus ``old`` to ``new`` changes in the files at ``paths``.

    Each file keeps its encoding. Raises ``OSError`` for a file that names the
    focus but cannot be read, because leaving it out would break the mod.
    """
    needles = (old.encode(), new.encode())
    scripts: list[tuple[str, str, str]] = []  # path, text, encoding
    texts: list[tuple[str, str, str]] = []
    for path in paths:
        if not _mentions(path, needles):
            continue
        text, encoding = read(path)
        if text is None or encoding is None:
            raise OSError(f"Could not read {path}")
        is_loc = path.casefold().endswith(".yml")
        (texts if is_loc else scripts).append((path, text, encoding))

    shared = False
    renamed = []
    for path, text, encoding in scripts:
        if defines_focus(text, new):
            return RenamePlan(taken_in=path)
        result, also_other = rename_in_script(text, old, new)
        shared = shared or also_other
        renamed.append((path, text, result, encoding))
    if any(_loc_line(old).search(text) for _path, text, _encoding in texts):
        for path, text, _encoding in texts:
            if _loc_line(new).search(text):
                return RenamePlan(taken_in=path)
    for path, text, encoding in texts:
        result = rename_in_loc(text, old, new, copy=shared)
        renamed.append((path, text, result, encoding))
    return RenamePlan(
        files=tuple(
            FileRename(path, result, encoding, _changed_lines(text, result))
            for path, text, result, encoding in renamed
            if result != text
        ),
        shared=shared,
    )


__all__ = [
    "FileRename",
    "LineChange",
    "RenamePlan",
    "plan_focus_rename",
    "reference_files",
    "rename_in_loc",
]
