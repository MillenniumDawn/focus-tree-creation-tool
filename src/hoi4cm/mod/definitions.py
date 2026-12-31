"""Find the file of a mod that defines an ID, so that a save doesn't define it again."""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable, Collection, Mapping

from hoi4cm.core.paths import convert_newlines, read_file
from hoi4cm.mod.discovery import glob_script_paths
from hoi4cm.script.events import EVENT_TYPES
from hoi4cm.script.ideas import child_blocks, iter_idea_blocks
from hoi4cm.script.syntax import parse_script

type _Script = Mapping[str, object]


def _blocks(script: _Script) -> list[str]:
    return [name for name, _block in child_blocks(script)]


def _spirits(script: _Script) -> list[str]:
    return [spirit_id for _slot, spirit_id, _block in iter_idea_blocks(script)]


def _events(script: _Script) -> list[str]:
    ids = (
        event.get("id") for name, event in child_blocks(script) if name in EVENT_TYPES
    )
    return [event_id for event_id in ids if isinstance(event_id, str)]


def _decisions(script: _Script) -> list[str]:
    return [
        decision_id
        for _category, block in child_blocks(script)
        for decision_id in _blocks(block)
    ]


# The folder with each kind of record, and what reads their IDs from a file in it.
_KINDS: dict[str, tuple[str, Callable[[_Script], list[str]]]] = {
    "spirit": (os.path.join("common", "ideas"), _spirits),
    "event": ("events", _events),
    "dynamic modifier": (os.path.join("common", "dynamic_modifiers"), _blocks),
    "decision": (os.path.join("common", "decisions"), _decisions),
    "category": (os.path.join("common", "decisions", "categories"), _blocks),
}
# A search of the text is faster than to read the script, unless there are many IDs.
_FEW_IDS = 50


def defined_ids(kind: str, text: str) -> list[str]:
    """The ID of each definition in the script ``text``."""
    _folder, ids_in = _KINDS[kind]
    return ids_in(parse_script(convert_newlines(text, "\n")))


def find_definitions(
    kind: str, ids: Collection[str], mod_root: str, *, also: str = ""
) -> dict[str, str]:
    """The file that defines each of these ``ids``, for those the mod has.

    It reads the files each time, because others can have changed them since the mod was
    loaded. ``also`` is a file to look in first. It can be outside the mod, or missing.
    """
    folder, _ids_in = _KINDS[kind]
    paths = glob_script_paths(os.path.join(mod_root, folder))
    if also:
        paths.insert(0, also)
    found: dict[str, str] = {}
    missing = set(ids)
    for path in paths:
        if not missing:
            break
        text = read_file(path) or ""
        if len(missing) > _FEW_IDS or any(record_id in text for record_id in missing):
            here = missing.intersection(defined_ids(kind, text))
            found |= dict.fromkeys(here, path)
            missing -= here
    return {record_id: found[record_id] for record_id in ids if record_id in found}


def find_second_definitions(
    kind: str, mod_root: str, files: Mapping[str, tuple[str, str]]
) -> dict[str, str]:
    """A file for each ID that the mod would have once more after a save.

    ``files`` has the script of each file to write as it is now, and the new one. An
    ID that the mod has twice already doesn't count.
    """
    now: Counter[str] = Counter()
    then: Counter[str] = Counter()
    places: dict[str, str] = {}
    for path, (old, new) in files.items():
        new_ids = defined_ids(kind, new)
        now.update(defined_ids(kind, old))
        then.update(new_ids)
        places |= dict.fromkeys(new_ids, path)
    added = [record_id for record_id, count in then.items() if count > now[record_id]]
    twice = {record_id: places[record_id] for record_id in added if then[record_id] > 1}
    return twice | find_definitions(kind, added, mod_root)


__all__ = ["defined_ids", "find_definitions", "find_second_definitions"]
