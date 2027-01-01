"""What a national spirit has from its ID, and which spirits share a name."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from hoi4cm.core import read_file_with_encoding
from hoi4cm.mod import glob_script_paths
from hoi4cm.script.ideas import iter_idea_blocks
from hoi4cm.script.syntax import parse_script
from hoi4cm.wizards._loaded import known_texts
from hoi4cm.wizards._texts import Text, TextChanges

_TAG_OF_ID = re.compile(r"([A-Z][A-Z0-9]{2})_")


@dataclass
class IdDefaults:
    """The fields that come from the ID. They follow it until the user changes them."""

    spirit_id: str
    tag: str

    def follow(
        self, spirit_id: str, fields: Mapping[str, str], *, is_new: bool
    ) -> dict[str, str]:
        """The values of those ``fields`` that a new ID changes."""
        old_id, self.spirit_id = self.spirit_id, spirit_id
        changed = {}
        if fields["name_key"] == old_id:
            changed["name_key"] = spirit_id
        # A copy of a spirit from the mod keeps the picture, which exists.
        if is_new and fields["picture"] == f"GFX_idea_{old_id}":
            changed["picture"] = f"GFX_idea_{spirit_id}"
        if found := _TAG_OF_ID.match(spirit_id):
            old_tag, self.tag = self.tag, found[1]
            if fields["allowed"] == f"original_tag = {old_tag}":
                changed["allowed"] = f"original_tag = {self.tag}"
        return changed


def spirits_named(mod_root: str, key: str) -> list[str]:
    """The IDs of the spirits in the mod that have ``key`` for their name."""
    found = []
    for path in glob_script_paths(os.path.join(mod_root, "common", "ideas")):
        try:
            text, _encoding = read_file_with_encoding(path)
            ideas = parse_script(text) if text and key in text else {}
        except OSError, ValueError, RuntimeError:
            continue
        found += [
            spirit_id
            for _slot, spirit_id, block in iter_idea_blocks(ideas)
            if block.get("name", spirit_id) == key
        ]
    return list(dict.fromkeys(found))


def spirits_with_these_texts(
    source: str, spirit_id: str, texts: Sequence[Text], mod_root: str | None
) -> list[str]:
    """The other spirits that get new texts, too, when this one is saved.

    ``source`` is the one that the spirit was loaded with, and ``texts`` are its name
    and description in the form. A new spirit never changes a text of the mod.
    """
    changes = TextChanges()
    changes.add(texts, known_texts(source, spirit_id, mod_root))
    if not changes.edited or not mod_root:
        return []
    sharing = spirits_named(mod_root, texts[0][0])
    return [other for other in sharing if other != spirit_id]
