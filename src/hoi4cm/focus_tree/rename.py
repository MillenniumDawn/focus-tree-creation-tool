"""Rename focus ids wherever script names the focuses, and nowhere else.

An id is not unique to a focus. Mods also use the same name for ideas, flags,
sprites and event namespaces, so a plain search and replace breaks those. The
key or block an id sits in tells which one it means: ``has_completed_focus`` and
``ai_national_focuses`` name a focus, ``add_ideas`` does not.

Prerequisites and mutual exclusions between loaded focuses point at each other
by number, so they follow a rename on their own.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Container, Iterable, Iterator, Mapping
from functools import cached_property

from hoi4cm.models import EditorWorkspace, Focus, FocusDocument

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


def any_of(ids: Iterable[str]) -> str:
    """A pattern for each of these ids. Without one, it matches nothing."""
    return "|".join(map(re.escape, ids)) or "(?!)"


class Renames(dict[str, str]):
    """The new focus ids by the old ones, and the patterns that find the old ones."""

    @classmethod
    def of_one(cls, old: str, new: str) -> Renames:
        """Empty if the id stays the same."""
        return cls({old: new} if new != old else {})

    @classmethod
    def of_prefix(cls, names: Iterable[str], old: str, new: str) -> Renames:
        """``new`` in place of ``old`` at the start of each id that has it there."""
        return cls(
            {name: new + name[len(old) :] for name in names if name.startswith(old)}
        )

    @cached_property
    def anywhere(self) -> re.Pattern[str]:
        """Most texts have none of the ids, so they need no closer look."""
        return re.compile(any_of(self))

    @cached_property
    def in_prose(self) -> re.Pattern[str]:
        """In comments and log lines, a whole id but not the start of an event id."""
        return re.compile(rf"(?<![\w.@$:-])(?:{any_of(self)})(?![\w-]|\.\w)")

    @cached_property
    def in_texts(self) -> re.Pattern[str]:
        """In localised texts, ``$id$`` and ``$id_desc$``."""
        return re.compile(rf"(?<=\$)(?:{any_of(self)})(?=(?:_desc)?[$|])")

    def new(self, found: re.Match[str]) -> str:
        """The new id for what one of the patterns found."""
        return self[found.group()]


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


def defined_focuses(text: str) -> Iterator[str]:
    """The id of each focus block in ``text``."""
    for match, key, block in _scan(text):
        if key == "id" and block in _FOCUS_BLOCKS:
            yield match.group().strip('"')


def rename_in_script(
    text: str, renames: Renames, block: str = ""
) -> tuple[str, set[str]]:
    """``text`` with the focuses renamed, and the old ids that also name another
    object in it. Such an object keeps its id. ``block`` is the block ``text``
    was taken from, if any.
    """
    shared: set[str] = set()
    if not renames.anywhere.search(text):
        return text, shared
    pieces: list[str] = []
    position = 0
    for match, key, holder in _scan(text, block):
        token = match.group()
        old = token.strip('"')
        if old in renames:
            if not _names_focus(key, holder):
                if key not in _SPRITE_KEYS:
                    shared.add(old)
                continue
            renamed = token.replace(old, renames[old])
        elif token[0] in '"#':
            renamed = renames.in_prose.sub(renames.new, token)
        else:
            continue
        pieces += (text[position : match.start()], renamed)
        position = match.end()
    pieces.append(text[position:])
    return "".join(pieces), shared


def rename_text_references(text: str, renames: Renames) -> str:
    """Localised ``text`` with its ``$old$`` and ``$old_desc$`` references renamed."""
    return renames.in_texts.sub(renames.new, text)


def _renamed(value: object, renames: Renames, key: str, block: str = "") -> object:
    """A field ``value`` stored under ``key``, with the focuses renamed."""
    if isinstance(value, str):
        if value in renames:
            return renames[value] if _names_focus(key, block) else value
        return rename_in_script(value, renames, key)[0]
    if isinstance(value, list):
        return [_renamed(item, renames, key, block) for item in value]
    if isinstance(value, dict):
        return {
            _renamed_place(name, renames): _renamed(item, renames, str(name), key)
            for name, item in value.items()
        }
    return value


def _renamed_place(name: object, renames: Renames) -> object:
    """Comments above a focus are stored under ``focus:<id>``."""
    if isinstance(name, str) and name.startswith("focus:"):
        old = name.removeprefix("focus:")
        return f"focus:{renames.get(old, old)}"
    return name


def focus_changes(
    focuses: Iterable[Focus], renames: Renames, *, keep_text: Container[str] = ()
) -> dict[int, dict[str, object]]:
    """``{focus id: {field: new value}}`` for the focuses a rename changes.

    ``$old$`` stays in titles and descriptions for the old ids in ``keep_text``,
    where that localisation key stays because another object uses it.
    """
    moved = Renames({old: renames[old] for old in renames if old not in keep_text})
    changes = {}
    for focus in focuses:
        fields = {}
        for field, value in vars(focus).items():
            if field not in _PROSE_FIELDS:
                renamed = _renamed(value, renames, field)
            else:
                renamed = rename_text_references(value or "", moved)
            if renamed != value:
                fields[field] = renamed
        if fields:
            changes[focus.id] = fields
    return changes


def tree_changes(info: Mapping[str, object], renames: Renames) -> dict[str, object]:
    """The tree-level fields of ``info`` that name a renamed focus, with the new ids.

    These are the shared and joint references and header blocks such as
    ``shortcut`` and ``initial_show_position``.
    """
    changes = {}
    for field in _TREE_FIELDS:
        value = info.get(field)
        renamed = _renamed(value, renames, field)
        if renamed != value:
            changes[field] = renamed
    return changes


class LoadedRename:
    """What new focus ids change in the loaded trees.

    It is known before anything changes, because undo has to keep that. ``edited`` is
    a focus that the user edits along with its id, and has its new values when
    ``apply`` runs. If another focus has the old id as well, other script keeps it.
    """

    def __init__(
        self,
        workspace: EditorWorkspace,
        renames: Renames,
        *,
        edited: Focus | None = None,
        keep_text: Container[str] = (),
    ) -> None:
        document = self._document = workspace.focuses
        self._edited = edited
        self._renames = renames
        focuses = [focus for focus in document.values() if focus is not edited]
        trees = [workspace.main_tree, *workspace.extra_trees]
        if not renames or (edited and len(document.names.get(edited.name, ())) > 1):
            focuses, trees = [], []
        self.changes = focus_changes(focuses, renames, keep_text=keep_text)
        self._in_trees = [
            (tree, tree_changes(tree.script_info(), renames)) for tree in trees
        ]

    @property
    def touched(self) -> set[int]:
        """The focuses that change."""
        return self.changes.keys() | ({self._edited.id} if self._edited else set())

    @property
    def in_trees(self) -> bool:
        """Whether script around the focuses changes, such as a ``shortcut``."""
        return any(fields for _tree, fields in self._in_trees)

    def apply(self, mod_ids: Collection[str] = ()) -> None:
        """Put the new ids into the trees. The caller has to ``touch`` the document.

        ``mod_ids`` has the focus ids in the mod's files, which keep the old ones.
        """
        for old in self._renames.keys() & set(mod_ids):
            for focus_id in self._document.names.get(old, ()):
                self._document.names_in_mod.setdefault(focus_id, old)
        if self._edited is not None:
            self.changes |= focus_changes([self._edited], self._renames)
        for focus_id, fields in self.changes.items():
            for field, value in fields.items():
                setattr(self._document[focus_id], field, value)
        for tree, fields in self._in_trees:
            for field, value in fields.items():
                setattr(tree if field == "tree_extras" else tree.metadata, field, value)


def left_in_mod(document: FocusDocument) -> Renames:
    """The ids of renamed focuses by those that the mod's files still have."""
    return Renames(
        {
            old: document[focus_id].name
            for focus_id, old in document.names_in_mod.items()
            if focus_id in document and document[focus_id].name != old
        }
    )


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
    "LoadedRename",
    "Renames",
    "any_of",
    "defined_focuses",
    "focus_changes",
    "left_in_mod",
    "rename_in_script",
    "rename_problem",
    "rename_text_references",
    "tree_changes",
]
