"""Short constructor for the loaded shared and joint trees that tests need."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from hoi4cm.models import TreeDocument, TreeMetadata


def extra_tree(
    tree_id: str = "",
    tree_type: str = "shared",
    *,
    file_path: str = "",
    focus_ids: Iterable[int] = (),
    had_wrapper: bool = True,
    **metadata: Any,
) -> TreeDocument:
    return TreeDocument(
        metadata=TreeMetadata(tree_id=tree_id, **metadata),
        tree_type=tree_type,
        file_path=file_path,
        had_wrapper=had_wrapper,
        focus_ids=set(focus_ids),
    )
