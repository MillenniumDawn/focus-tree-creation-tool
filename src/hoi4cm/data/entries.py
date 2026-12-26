"""Search the lists of effects, triggers and modifiers."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Any

from .effects import MODIFIER_DEFS

_EXAMPLE = re.compile(r"e\.g\. (-?[\d.]+)")


def modifier_entries() -> dict[str, dict[str, Any]]:
    """The modifiers in the form of the other lists, with a field for the value.

    It starts with the example in the modifier's hint.
    """
    entries = {}
    for name, modifier in MODIFIER_DEFS.items():
        hint = modifier["hint"]
        example = _EXAMPLE.search(hint)
        widget, value = ("entry", example[1]) if example else ("dropdown:yes,no", "yes")
        entries[name] = {
            "label": modifier["desc"],
            "cat": modifier["cat"],
            "fields": [("value", widget, value, hint)],
        }
    return entries


def matching_entries(
    entries: Mapping[str, Mapping[str, Any]], query: str, categories: Collection[str]
) -> list[str]:
    """The names of the entries in ``categories`` that have every word of ``query``.

    A word can be in the name, the label or the category. Names that start with the
    query come first, and the others keep the order of the list.
    """
    words = query.casefold().split()
    start = "_".join(words)
    found = [
        name
        for name, entry in entries.items()
        if entry["cat"] in categories
        and all(
            word in f"{name} {entry['label']} {entry['cat']}".casefold()
            for word in words
        )
    ]
    return sorted(found, key=lambda name: not name.casefold().startswith(start))


def unknown_fields(entry: Mapping[str, Any], saved: Mapping[str, object]) -> list[str]:
    """What an older version saved in fields that ``entry`` no longer has."""
    names = {name for name, *_ in entry.get("fields", ())}
    return [
        f"{name} = {value}"
        for name, value in saved.items()
        if name not in names and name[:1] != "_" and str(value).strip()
    ]


__all__ = ["matching_entries", "modifier_entries", "unknown_fields"]
