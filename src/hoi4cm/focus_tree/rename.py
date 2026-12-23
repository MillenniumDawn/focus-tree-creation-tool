"""Rename one focus id wherever script names the focus, and nowhere else.

An id is not unique to a focus. Mods also use the same name for ideas, flags,
sprites and event namespaces, so a plain search and replace breaks those. The
key or block an id sits in tells which one it means: ``has_completed_focus`` and
``ai_national_focuses`` name a focus, ``add_ideas`` does not.

Prerequisites and mutual exclusions between loaded focuses point at each other
by number, so they follow a rename on their own.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping

from hoi4cm.models import Focus

_TOKEN = re.compile(r'"[^"\n]*"?|#[^\n]*|[{}]|[=<>]+|[^\s{}=<>"#]+')
_NEW_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
_FOCUS_BLOCKS = ("focus", "shared_focus", "joint_focus")
# Keys that take focus ids without "focus" in their name. The last two are the
# editor's own lists of links to focuses that are not loaded.
_FOCUS_KEYS = ("relative_position_id", "_unresolved_prereqs", "_unresolved_mutex")
# Keys that take a localisation key. A focus's title is stored under its id.
_TITLE_KEYS = (
    "name",
    "title",
    "desc",
    "text",
    "tooltip",
    "localization",
    "localisation",
    "localization_key",
    "custom_effect_tooltip",
    "custom_trigger_tooltip",
)
_SPRITE_KEYS = ("icon", "picture")
_PROSE_FIELDS = ("loc_name", "desc")
_TREE_FIELDS = ("country_raw", "tree_extras", "shared_focuses", "joint_focuses")


def _names_focus(key: str, block: str) -> bool:
    """Whether the value of ``key``, or a bare entry in ``block``, is a focus."""
    place = (key or block).lower()
    if "focus" in place:
        return "focus_tree" not in place  # that names a tree
    return (
        place in _FOCUS_KEYS
        or key in _TITLE_KEYS
        or (key == "id" and block in _FOCUS_BLOCKS)
        or (key == "target" and block == "shortcut")
    )


def _scan(text: str, block: str = "") -> Iterator[tuple[re.Match[str], str, str]]:
    """Each comment, string and word in ``text``, with its key and block."""
    blocks = [block]
    key = word = ""
    for match in _TOKEN.finditer(text):
        token = match.group()
        if token == "{":
            blocks.append(key)
            key = word = ""
        elif token == "}":
            if len(blocks) > 1:
                blocks.pop()
            key = word = ""
        elif token[0] in "=<>":
            key = word
        else:
            yield match, key, blocks[-1]
            if token[0] != "#":
                key, word = "", token.strip('"')


def defines_focus(text: str, focus_id: str) -> bool:
    """Whether ``text`` holds the focus block of ``focus_id``."""
    return focus_id in text and any(
        key == "id" and block in _FOCUS_BLOCKS and match.group().strip('"') == focus_id
        for match, key, block in _scan(text)
    )


def rename_in_script(
    text: str, old: str, new: str, block: str = ""
) -> tuple[str, bool]:
    """``text`` with focus ``old`` renamed, and whether ``old`` also names another
    object in it. Such an object keeps its id. ``block`` is the block ``text``
    was taken from, if any.
    """
    if old not in text:
        return text, False
    # In comments and log lines, a whole id but not the start of an event id.
    mention = re.compile(rf"(?<![\w.@$:-]){re.escape(old)}(?![\w-]|\.\w)")
    pieces: list[str] = []
    position = 0
    shared = False
    for match, key, holder in _scan(text, block):
        token = match.group()
        if token.strip('"') == old:
            if not _names_focus(key, holder):
                shared = shared or key not in _SPRITE_KEYS
                continue
            renamed = token.replace(old, new)
        elif token[0] in '"#':
            renamed = mention.sub(new, token)
        else:
            continue
        pieces += (text[position : match.start()], renamed)
        position = match.end()
    pieces.append(text[position:])
    return "".join(pieces), shared


def rename_text_references(text: str, old: str, new: str) -> str:
    """Localised ``text`` with its ``$old$`` and ``$old_desc$`` references renamed."""
    return re.sub(rf"\${re.escape(old)}(?=(?:_desc)?[$|])", f"${new}", text)


def _renamed(value: object, old: str, new: str, key: str, block: str = "") -> object:
    """A field ``value`` stored under ``key``, with focus ``old`` renamed."""
    if isinstance(value, str):
        if value == old:
            return new if _names_focus(key, block) else value
        return rename_in_script(value, old, new, key)[0]
    if isinstance(value, list):
        return [_renamed(item, old, new, key, block) for item in value]
    if isinstance(value, dict):
        # Comments above a focus are stored under "focus:<id>".
        return {
            f"focus:{new}" if name == f"focus:{old}" else name: _renamed(
                item, old, new, str(name), key
            )
            for name, item in value.items()
        }
    return value


def focus_changes(
    focuses: Iterable[Focus], old: str, new: str, *, keep_text: bool = False
) -> dict[int, dict[str, object]]:
    """``{focus id: {field: new value}}`` for the focuses a rename changes.

    ``keep_text`` leaves ``$old$`` in titles and descriptions, for when that
    localisation key stays because another object uses it.
    """
    changes = {}
    for focus in focuses:
        fields = {}
        for field, value in vars(focus).items():
            if field not in _PROSE_FIELDS:
                renamed = _renamed(value, old, new, field)
            elif keep_text or not value:
                continue
            else:
                renamed = rename_text_references(value, old, new)
            if renamed != value:
                fields[field] = renamed
        if fields:
            changes[focus.id] = fields
    return changes


def tree_changes(info: Mapping[str, object], old: str, new: str) -> dict[str, object]:
    """The tree-level fields of ``info`` that name the focus, renamed.

    These are the shared and joint references and header blocks such as
    ``shortcut`` and ``initial_show_position``.
    """
    changes = {}
    for field in _TREE_FIELDS:
        value = info.get(field)
        renamed = _renamed(value, old, new, field)
        if renamed != value:
            changes[field] = renamed
    return changes


def rename_problem(names: Iterable[str], old: str, new: str) -> str:
    """Why renaming focus ``old`` to ``new`` is refused, or ``""`` if it isn't.

    The reason is ``"empty"``, ``"unchanged"``, ``"invalid"`` (not a script
    identifier) or ``"duplicate"`` (another focus has that id).
    """
    if not new:
        return "empty"
    if new == old:
        return "unchanged"
    if not _NEW_ID.fullmatch(new):
        return "invalid"
    if new in set(names):
        return "duplicate"
    return ""


__all__ = [
    "defines_focus",
    "focus_changes",
    "rename_in_script",
    "rename_problem",
    "rename_text_references",
    "tree_changes",
]
