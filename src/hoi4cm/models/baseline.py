"""What the files of a tree held when the app last read or wrote them."""

from __future__ import annotations

import base64
import json
import os
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from hoi4cm.core.logger import get_logger

_log = get_logger("baseline")

# How many files are kept besides the one that the tree was read from.
_LAST_EXPORTS = 3


@dataclass(frozen=True)
class TreeFiles:
    """The script of a focus file, and the names and descriptions of its focuses."""

    script: str
    texts: Mapping[str, str] = field(default_factory=dict)
    # The language of the texts.
    language: str = ""


@dataclass
class KnownFile:
    """A focus file with the :class:`TreeFiles` it had."""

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

    @classmethod
    def of(cls, path: str, files: TreeFiles) -> Baseline:
        data = json.dumps([files.script, dict(files.texts), files.language])
        packed = base64.b64encode(zlib.compress(data.encode("utf-8"), 1))
        return cls([KnownFile(path, packed.decode("ascii"))])

    def update(self, other: Baseline) -> None:
        """Take over what ``other`` knows, for every copy of the tree."""
        for file in other.known:
            index = self._index(file.path)
            if index == 0:
                self.known[:1] = [file]
            else:
                del self.known[index : index + 1]
                self.known.append(file)
        del self.known[1:-_LAST_EXPORTS]

    def files(self, path: str) -> TreeFiles | None:
        """The files, or None when nothing is known about the focus file ``path``."""
        index = self._index(path)
        if index == len(self.known):
            return None
        try:
            packed = base64.b64decode(self.known[index].packed)
            script, texts, language = json.loads(zlib.decompress(packed))
        except (ValueError, zlib.error) as error:
            _log.error("the project has a broken baseline for %s: %s", path, error)
            return None
        return TreeFiles(script, texts, language)

    def _index(self, path: str) -> int:
        """Where the focus file ``path`` is in the list, or its length."""
        for index, file in enumerate(self.known):
            if _is_same_file(path, file.path):
                return index
        return len(self.known)


def _is_same_file(path: str, known: str) -> bool:
    """Whether ``path`` is the file ``known``, which can be relative to the mod."""
    key = os.path.normcase(os.path.realpath(path))
    if os.path.isabs(known):
        return key == os.path.normcase(os.path.realpath(known))
    parts = Path(os.path.normcase(known)).parts
    return bool(parts) and Path(key).parts[-len(parts) :] == parts


__all__ = ["Baseline", "KnownFile", "TreeFiles"]
