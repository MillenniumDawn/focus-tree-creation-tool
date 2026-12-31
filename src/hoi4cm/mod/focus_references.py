"""Find and rewrite the mod files that name some focuses, for a rename.

Script files under ``common/``, ``events/`` and ``history/`` name a focus in
triggers, effects and AI plans. Localisation files hold its title and
description under ``OLD`` and ``OLD_desc``, and embed them in other texts as
``$OLD$``. :func:`plan_focus_rename` reads the files and returns what would
change, for a preview. It writes nothing.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass

from hoi4cm.core.paths import read_file_with_encoding
from hoi4cm.focus_tree.loc import loc_file_language, parse_loc_values
from hoi4cm.focus_tree.rename import (
    Renames,
    any_of,
    defined_focuses,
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

    ``shared`` has the old ids that are also those of another object, such as an
    idea. It keeps the id and its text, and the focus gets a copy of the text.
    ``taken`` is a new id that the file ``taken_in`` already uses, which rules the
    rename out.
    """

    files: tuple[FileRename, ...] = ()
    shared: frozenset[str] = frozenset()
    taken: str = ""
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


def _text_line(ids: Iterable[str]) -> re.Pattern[str]:
    """A title or description line of one of these focuses."""
    return re.compile(
        rf"^(?P<indent>[ \t]*)(?P<id>{any_of(ids)})(?P<desc>(?:_desc)?)"
        r"(?P<text>[ \t]*:[^\n]*)$",
        re.MULTILINE,
    )


def rename_in_loc(
    text: str,
    renames: Renames,
    *,
    shared: Collection[str] = (),
    exported: Mapping[str, str] | None = None,
) -> tuple[str, tuple[LineChange, ...]]:
    """``text`` with the focuses' lines moved to the new ids, and what changed in it.

    The lines of a ``shared`` id are copied instead. ``exported`` has the texts that
    an export already wrote under the new ids. An old line with the same text goes
    then, and one with another text stays.
    """
    moved = Renames({old: renames[old] for old in renames if old not in shared})
    text_line = _text_line(renames)
    lines: list[str] = []
    changes: list[LineChange] = []
    for line in text.split("\n"):
        after = [rename_text_references(line, moved)]
        if found := text_line.match(line):
            old = found["id"]
            key = renames[old] + found["desc"]
            if exported and key in exported:
                same = parse_loc_values(line).get(old + found["desc"]) == exported[key]
                after = [] if same and old in moved else after
            else:
                value = rename_text_references(found["text"], moved)
                # Shared keys stay, but other focuses in their text may have moved.
                if old not in shared:
                    after.clear()
                after.append(f"{found['indent']}{key}{value}")
        for new in after:
            lines.append(new)
            if new != line:
                changes.append(LineChange(len(lines), new.strip()))
        if not after:
            changes.append(LineChange(len(lines) + 1, f"- {line.strip()}"))
    return "\n".join(lines), tuple(changes)


def _changed_lines(before: str, after: str) -> tuple[LineChange, ...]:
    """The lines of a script that a rename changed. It has as many as before."""
    pairs = zip(before.split("\n"), after.split("\n"), strict=True)
    return tuple(
        LineChange(number, new.strip())
        for number, (old, new) in enumerate(pairs, start=1)
        if new != old
    )


def _mentions(path: str, ids: re.Pattern[bytes]) -> bool:
    """A quick byte check, so files that never name a focus are not decoded."""
    try:
        with open(path, "rb") as handle:
            return ids.search(handle.read()) is not None
    except OSError:
        return False


def plan_focus_rename(
    paths: Iterable[str],
    renames: Renames,
    *,
    exported: Collection[str] = (),
    read: Reader = read_file_with_encoding,
) -> RenamePlan:
    """What the new focus ids change in the files at ``paths``.

    ``exported`` has the new ids that the mod already has from an export of the
    loaded trees. Any other one that it has rules the rename out.

    Each file keeps its encoding. Raises ``OSError`` for a file that names a
    focus but cannot be read, because leaving it out would break the mod.
    """
    new_ids = set(renames.values()) - renames.keys()
    new_id = re.compile(any_of(new_ids))
    either = re.compile(any_of([*renames, *new_ids]).encode())
    scripts: list[tuple[str, str, str]] = []  # path, text, encoding
    texts: list[tuple[str, str, str]] = []
    for path in paths:
        if not _mentions(path, either):
            continue
        text, encoding = read(path)
        if text is None or encoding is None:
            raise OSError(f"Could not read {path}")
        is_loc = path.casefold().endswith(".yml")
        (texts if is_loc else scripts).append((path, text, encoding))

    shared: set[str] = set()
    files = []
    for path, text, encoding in scripts:
        if new_id.search(text):
            for taken in new_ids.intersection(defined_focuses(text)):
                return RenamePlan(taken=taken, taken_in=path)
        result, others = rename_in_script(text, renames)
        shared |= others
        if result != text:
            changes = _changed_lines(text, result)
            files.append(FileRename(path, result, encoding, changes))

    text_line = _text_line(renames)
    titled = {
        renames[found["id"]]
        for _path, text, _encoding in texts
        for found in text_line.finditer(text)
    }
    # An overlapping prefix can target another old key. That key is only
    # available if it moves away, which a shared localisation key never does.
    new_text_line = _text_line(titled & (new_ids | shared))
    written: dict[str, dict[str, str]] = {}  # by language
    for path, text, _encoding in texts:
        for found in new_text_line.finditer(text):
            if found["id"] in shared or found["id"] not in exported:
                return RenamePlan(taken=found["id"], taken_in=path)
            language = written.setdefault(loc_file_language(path, text), {})
            language |= parse_loc_values(found.group())
    for path, text, encoding in texts:
        result, changes = rename_in_loc(
            text,
            renames,
            shared=shared,
            exported=written.get(loc_file_language(path, text)),
        )
        if changes:
            files.append(FileRename(path, result, encoding, changes))
    return RenamePlan(files=tuple(files), shared=frozenset(shared))


__all__ = [
    "FileRename",
    "LineChange",
    "RenamePlan",
    "plan_focus_rename",
    "reference_files",
    "rename_in_loc",
]
