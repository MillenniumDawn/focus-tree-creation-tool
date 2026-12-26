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


@dataclass(frozen=True)
class TreeFiles:
    """The script of a focus file, and the names and descriptions of its focuses."""

    script: str
    texts: Mapping[str, str] = field(default_factory=dict)
    # The language of the texts.
    language: str = ""


@dataclass
class Baseline:
    """The files of a tree as the app last read or wrote them.

    Someone else can change them while the tree is open. An export compares the tree
    with this, so that it writes only the edits made here. The copies of a tree that
    undo keeps share one baseline, because it is about the files and not the tree.
    """

    # The focus file. Without one, nothing is known. It is relative to the mod in a
    # project that was opened before its mod.
    path: str = ""
    # The files, compressed for the project: a tree can have 1.5 MB.
    packed: str = ""

    @classmethod
    def of(cls, path: str, files: TreeFiles) -> Baseline:
        data = json.dumps([files.script, dict(files.texts), files.language])
        packed = base64.b64encode(zlib.compress(data.encode("utf-8"), 1))
        return cls(path, packed.decode("ascii"))

    def replace(self, other: Baseline) -> None:
        """Take over what ``other`` knows, for every copy of the tree."""
        self.path, self.packed = other.path, other.packed

    def files(self, path: str) -> TreeFiles | None:
        """The files, or None when nothing is known about the focus file ``path``."""
        if not self.packed or not _is_same_file(path, self.path):
            return None
        try:
            data = json.loads(zlib.decompress(base64.b64decode(self.packed)))
            script, texts, language = data
        except (ValueError, zlib.error) as error:
            _log.error("the project has a broken baseline for %s: %s", self.path, error)
            return None
        return TreeFiles(script, texts, language)


def _is_same_file(path: str, known: str) -> bool:
    """Whether ``path`` is the file ``known``, which can be relative to the mod."""
    key = os.path.normcase(os.path.realpath(path))
    if os.path.isabs(known):
        return key == os.path.normcase(os.path.realpath(known))
    parts = Path(os.path.normcase(known)).parts
    return bool(parts) and Path(key).parts[-len(parts) :] == parts


__all__ = ["Baseline", "TreeFiles"]
