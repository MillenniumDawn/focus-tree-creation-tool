"""Tie a record a wizard loaded from the mod to the block it came from.

The Dynamic Modifier and National Spirit forms hold one record each. Loading
one stores a *source*: the file, the ID, the block as written, what the wizard
rendered for it unedited, and its name and description. It is kept as JSON text,
so it fits in a session sidecar next to the other form values.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from hoi4cm.core import convert_newlines, newline_style
from hoi4cm.script.merge import merge_versions
from hoi4cm.script.syntax import match_brace
from hoi4cm.wizards._generators import keep_source
from hoi4cm.wizards._texts import KnownTexts

_NESTED = ("modifier",)
# A session of an older version has no "texts" with these.
_FIELDS = ("file", "id", "text", "rendered")


def find_definition(text: str, block_id: str) -> tuple[int, int] | None:
    """Where ``block_id = { ... }`` starts and ends in ``text``."""
    pattern = rf"^[ \t]*({re.escape(block_id)}\s*=\s*\{{)"
    match = re.search(pattern, text, re.MULTILINE)
    if match is None:
        return None
    end = match_brace(text, match.end() - 1)
    return (match.start(1), end + 1) if end < len(text) else None


def _definition(text: str, block_id: str) -> str:
    span = find_definition(text, block_id)
    return convert_newlines(text[slice(*span)], "\n") if span else ""


def make_source(
    path: str,
    file_text: str | None,
    block_id: str,
    output: str,
    texts: KnownTexts | None,
) -> str:
    """The source for ``block_id`` in ``path``, or "" when it can't be tied.

    ``file_text`` is the script that the wizard has read, or what it has written itself.
    Don't pass the file after a save: others can have added something to the block that
    the form doesn't show, and the next edit would remove it.

    ``output`` is what the wizard renders for the record before any edit, and
    ``texts`` are the ones the mod has for it.
    """
    text = _definition(file_text or "", block_id)
    rendered = _definition(output, block_id)
    if not text or not rendered:
        return ""
    source = {"file": path, "id": block_id, "text": text, "rendered": rendered}
    return json.dumps({**source, "texts": texts})


def read_source(raw: str) -> dict[str, Any] | None:
    """The fields of a stored source, or None when there is none."""
    try:
        source = json.loads(raw) if raw else None
    except ValueError:
        return None
    if not isinstance(source, dict):
        return None
    valid = all(isinstance(source.get(name), str) for name in _FIELDS)
    return source if valid else None


def apply_source(raw: str, output: str, block_id: str) -> str:
    """``output`` with its ``block_id`` block written over the loaded one."""
    source = read_source(raw)
    span = find_definition(output, block_id)
    if source is None or span is None:
        return output
    block = keep_source(source, output[slice(*span)], nested=_NESTED)
    return output[: span[0]] + block + output[span[1] :]


def is_in_mod(path: str, mod_root: str) -> bool:
    """Whether ``path`` is in the mod's folder, or in the one it links to."""
    return Path(path).resolve().is_relative_to(Path(mod_root).resolve())


def existing_mod_file(path: str, mod_root: str | None) -> str | None:
    """The absolute ``path`` of a file, or None if this mod has no such file."""
    found = mod_root and os.path.isfile(path) and is_in_mod(path, mod_root)
    return os.path.abspath(path) if found else None


def source_file(raw: str, block_id: str, mod_root: str | None) -> str | None:
    """The file to save ``block_id`` to, if it was loaded from this mod.

    None for a new or renamed record, or one whose file is gone.
    """
    source = read_source(raw)
    if source is None or source["id"] != block_id:
        return None
    return existing_mod_file(source["file"], mod_root)


def known_texts(raw: str, block_id: str, mod_root: str | None) -> KnownTexts | None:
    """The texts this mod had for a record, as :meth:`TextChanges.add` takes them.

    They count when the file of the record is gone, too. It can have a new name.
    """
    source = read_source(raw)
    if source is None or source["id"] != block_id:
        return ()
    if not mod_root or not is_in_mod(source["file"], mod_root):
        return ()
    return source.get("texts")


def update_definition(raw: str, file_text: str, block_id: str, block: str) -> str:
    """``file_text`` with the edits made to a loaded record since it was loaded.

    An edit someone else made to the same block in the meantime is kept.
    """
    source = read_source(raw)
    span = find_definition(file_text, block_id)
    if source is None or span is None or block == source["text"]:
        return file_text
    current = file_text[slice(*span)]
    updated = merge_versions(current, source["text"], block) or block
    updated = convert_newlines(updated, newline_style(file_text))
    return file_text[: span[0]] + updated + file_text[span[1] :]
