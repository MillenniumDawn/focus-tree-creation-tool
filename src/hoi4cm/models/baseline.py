"""What the files of a tree held when the app last read or wrote them."""

from __future__ import annotations

import base64
import json
import os
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hoi4cm.core.logger import get_logger

_log = get_logger("baseline")

# How many files are kept besides the one that the tree was read from.
_LAST_EXPORTS = 3
# The folder of the mod, in a project that was opened before it.
MOD_FOLDER = "."

# The names and descriptions of focuses by their key, for each language.
type TreeTexts = Mapping[str, Mapping[str, str]]


@dataclass
class KnownFile:
    """A focus file with the script it had, or a mod with the texts of the tree."""

    # Relative to the mod in a project that was opened before its mod.
    path: str
    # Compressed for the project: a tree can have 1.5 MB.
    packed: str


@dataclass
class Baseline:
    """The files of a tree as the app last read or wrote them.

    Someone else can change them while the tree is open. An export compares the tree
    with this, so that it writes only the edits made here. The copies of a tree that
    undo keeps share one baseline, because it is about the files and not the tree.
    """

    # The file that the tree was read from, then the last ones it was exported to.
    known: list[KnownFile] = field(default_factory=list)
    # The texts that were read with the tree, with "" for a path. Then the ones in the
    # mods it was exported to. Copies of a tree in one mod share its localisation.
    known_texts: list[KnownFile] = field(default_factory=list)

    @classmethod
    def of(
        cls,
        path: str,
        script: str,
        texts: TreeTexts | None = None,
        *,
        place: str = "",
    ) -> Baseline:
        """What is known after a focus file was read, or written to ``place``.

        ``place`` is the folder of a mod, or a localisation file without one. A tree
        from outside a mod has no texts, and "" for their language.
        """
        found = {name: dict(known) for name, known in (texts or {}).items() if name}
        return cls(
            [KnownFile(path, _pack(script))],
            [KnownFile(place, _pack(found))] if found else [],
        )

    def update(self, other: Baseline) -> None:
        """Take over what ``other`` knows, for every copy of the tree."""
        if other.known_texts and not self.known_texts and (read := self.read_texts()):
            # A pre-release of 0.5 kept them beside the script, which changes now.
            self.known_texts.append(KnownFile("", _pack(read)))
        _take_over(self.known, other.known)
        _take_over(self.known_texts, other.known_texts)

    def script(self, path: str) -> str | None:
        """The script of the focus file ``path``, or None when it isn't known."""
        index = _index(self.known, path)
        if index == len(self.known):
            return None
        script = _unpack(self.known[index].packed)
        # Pre-releases of 0.5 kept the texts of the tree beside the script.
        return script[0] if isinstance(script, list) else script

    def read_texts(self) -> dict[str, dict[str, str]]:
        """The texts by language that the tree was read with, or first exported with.

        The first language is the one of the tree.
        """
        if self.known_texts:
            return _unpack(self.known_texts[0].packed) or {}
        old = _unpack(self.known[0].packed) if self.known else None
        return {old[2]: old[1]} if isinstance(old, list) and old[2] else {}

    def texts(self, place: str) -> dict[str, dict[str, str]]:
        """The texts by language that an export left in ``place``.

        For another language than the one of the tree, these are only the texts that
        the app wrote. The others are translations.
        """
        index = _index(self.known_texts, place)
        if index == len(self.known_texts):
            return {}
        return _unpack(self.known_texts[index].packed) or {}

    def texts_in(self, language: str) -> list[dict[str, str]]:
        """The texts in ``language`` that were read, and those of each export."""
        found = [self.read_texts()]
        found += [_unpack(file.packed) or {} for file in self.known_texts[1:]]
        return [texts[language] for texts in found if language in texts]


def _take_over(known: list[KnownFile], others: list[KnownFile]) -> None:
    for file in others:
        index = _index(known, file.path)
        if index == 0:
            known[:1] = [file]
        else:
            del known[index : index + 1]
            known.append(file)
    del known[1:-_LAST_EXPORTS]


def _index(known: list[KnownFile], path: str) -> int:
    """Where ``path`` is in the list, or its length."""
    for index, file in enumerate(known):
        if _is_same_file(path, file.path):
            return index
    return len(known)


def _pack(data: object) -> str:
    text = json.dumps(data).encode("utf-8")
    return base64.b64encode(zlib.compress(text, 1)).decode("ascii")


def _unpack(packed: str) -> Any:
    """What was packed, or None when the project has it broken."""
    try:
        return json.loads(zlib.decompress(base64.b64decode(packed)))
    except (ValueError, zlib.error) as error:
        _log.error("the project has a broken baseline: %s", error)
        return None


def _is_same_file(path: str, known: str) -> bool:
    """Whether ``path`` is the file ``known``, which can be relative to the mod."""
    if not path or not known:
        return path == known
    if known == MOD_FOLDER:
        return os.path.isdir(path)
    key = os.path.normcase(os.path.realpath(path))
    if os.path.isabs(known):
        return key == os.path.normcase(os.path.realpath(known))
    parts = Path(os.path.normcase(known)).parts
    return bool(parts) and Path(key).parts[-len(parts) :] == parts


__all__ = ["MOD_FOLDER", "Baseline", "KnownFile", "TreeTexts"]
