"""Tie a record a wizard loaded from the mod to the block it came from.

The Dynamic Modifier and National Spirit forms hold one record each. Loading
one stores a *source*: the file, the ID, the block as written and what the
wizard rendered for it unedited. It is kept as JSON text, so it fits in a
session sidecar next to the other form values.
"""

from __future__ import annotations

import json
import os
import re

from hoi4cm.core import convert_newlines, newline_style
from hoi4cm.script.syntax import match_brace
from hoi4cm.wizards._generators import keep_source

_NESTED = ("modifier",)
_FIELDS = {"file", "id", "text", "rendered"}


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


def make_source(path: str, file_text: str | None, block_id: str, output: str) -> str:
    """The source for ``block_id`` in ``path``, or "" when it can't be tied.

    ``output`` is what the wizard renders for the record before any edit.
    """
    text = _definition(file_text or "", block_id)
    rendered = _definition(output, block_id)
    if not text or not rendered:
        return ""
    return json.dumps(
        {"file": path, "id": block_id, "text": text, "rendered": rendered}
    )


def read_source(raw: str) -> dict[str, str] | None:
    """The fields of a stored source, or None when there is none."""
    try:
        source = json.loads(raw) if raw else None
    except ValueError:
        return None
    if not isinstance(source, dict) or set(source) != _FIELDS:
        return None
    return source if all(isinstance(v, str) for v in source.values()) else None


def apply_source(raw: str, output: str, block_id: str) -> str:
    """``output`` with its ``block_id`` block written over the loaded one."""
    source = read_source(raw)
    span = find_definition(output, block_id)
    if source is None or span is None:
        return output
    block = keep_source(source, output[slice(*span)], nested=_NESTED)
    return output[: span[0]] + block + output[span[1] :]


def source_file(raw: str, block_id: str, mod_root: str | None) -> str | None:
    """The file to save ``block_id`` to, if it was loaded from this mod.

    None for a new or renamed record, or one whose file is gone.
    """
    source = read_source(raw)
    if source is None or source["id"] != block_id or not mod_root:
        return None
    path = os.path.abspath(source["file"])
    root = os.path.abspath(mod_root)
    if not path.startswith(root + os.sep) or not os.path.isfile(path):
        return None
    return path


def update_definition(raw: str, file_text: str, block_id: str, block: str) -> str:
    """``file_text`` with the edits made to a loaded record since it was loaded.

    An edit someone else made to the same block in the meantime is kept.
    """
    source = read_source(raw)
    span = find_definition(file_text, block_id)
    if source is None or span is None:
        return file_text
    current = {
        "text": convert_newlines(file_text[slice(*span)], "\n"),
        "rendered": source["text"],
    }
    if block == source["text"]:
        return file_text
    updated = keep_source(current, block, nested=_NESTED)
    updated = convert_newlines(updated, newline_style(file_text))
    return file_text[: span[0]] + updated + file_text[span[1] :]
