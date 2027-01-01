"""Short constructors for the open project that App doubles edit."""

from __future__ import annotations

from collections.abc import Iterable
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

from hoi4cm.mod.index import ModIndex
from hoi4cm.models import (
    EditorWorkspace,
    Focus,
    FocusDocument,
    TreeDocument,
    TreeMetadata,
)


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


def live_workspace(
    focuses: Iterable[Focus] = (),
    *,
    extra_trees: Iterable[TreeDocument] = (),
    file_path: str = "",
    tree_extras: dict[str, Any] | None = None,
    had_wrapper: bool = True,
    default_focus_prefix: str = "",
    **metadata: Any,
) -> EditorWorkspace:
    """An open project whose main tree has the given settings."""
    main_tree = TreeDocument(
        metadata=TreeMetadata(**metadata), file_path=file_path, had_wrapper=had_wrapper
    )
    if tree_extras:
        main_tree.tree_extras = tree_extras
    return EditorWorkspace(
        focuses=FocusDocument(focuses),
        main_tree=main_tree,
        extra_trees=list(extra_trees),
        default_focus_prefix=default_focus_prefix,
    )


class WorkspaceApp(SimpleNamespace):
    """Bare App double that, like App, reads its focuses through ``workspace``."""

    workspace: EditorWorkspace

    def __init__(self, workspace: EditorWorkspace, **attributes: Any) -> None:
        super().__init__(workspace=workspace, _tree_fields=Mock(), **attributes)
        self.__dict__.setdefault("index", ModIndex())
        self.__dict__.setdefault("_navigation_source", "")

    @property
    def focuses(self) -> FocusDocument:
        return self.workspace.focuses
