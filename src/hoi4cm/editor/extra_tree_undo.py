"""Small, App-owned side history for loaded extra-tree metadata and the
main tree's identity/destinations around a document-replacing import."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from hoi4cm.models import TreeDocument, TreeMetadata

if TYPE_CHECKING:
    from hoi4cm.core.undo import UndoStack
    from hoi4cm.models import EditorWorkspace


@dataclass(frozen=True, slots=True)
class ExtraTreeState:
    """Shallow snapshot of the extra trees, and of the main tree's script around its
    focuses. A rename changes both."""

    trees: tuple[TreeDocument, ...]
    shared_focuses: tuple[str, ...]
    joint_focuses: tuple[str, ...]
    country_raw: str = ""
    tree_extras: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def capture_from(cls, workspace: EditorWorkspace) -> ExtraTreeState:
        main = workspace.main_tree.metadata
        return cls(
            tuple(tree.copy() for tree in workspace.extra_trees),
            tuple(main.shared_focuses),
            tuple(main.joint_focuses),
            main.country_raw,
            workspace.main_tree.tree_extras,
        )

    def restore_into(self, workspace: EditorWorkspace) -> None:
        main = workspace.main_tree.metadata
        workspace.extra_trees = [tree.copy() for tree in self.trees]
        main.shared_focuses = list(self.shared_focuses)
        main.joint_focuses = list(self.joint_focuses)
        main.country_raw = self.country_raw
        if workspace.main_tree.tree_extras != self.tree_extras:
            workspace.main_tree.tree_extras = self.tree_extras


@dataclass(frozen=True, slots=True)
class DocumentState:
    """Main tree, export/project destinations, and the extra-tree registry.

    Captured before a document-replacing action (guarded .txt import) so undo
    and redo restore not only the focuses and loaded extra trees but the
    identity and destinations the replacement overwrote (issue #424).
    """

    extra_trees: ExtraTreeState
    main_tree: TreeDocument
    default_focus_prefix: str
    edit_loc_file: str
    last_project_path: str | None
    navigation_started: bool
    navigation_source: str

    @classmethod
    def capture_from(cls, app: Any) -> DocumentState:
        """Snapshot the App host's main tree and destinations."""
        workspace = app.workspace
        return cls(
            extra_trees=ExtraTreeState.capture_from(workspace),
            main_tree=workspace.main_tree.copy(),
            default_focus_prefix=workspace.default_focus_prefix,
            edit_loc_file=app.edit_loc_file or "",
            last_project_path=getattr(app, "_last_project_path", None),
            navigation_started=getattr(app, "_navigation_started", False),
            navigation_source=getattr(app, "_navigation_source", ""),
        )

    def restore_into(self, app: Any) -> None:
        """Write the main tree, its entry fields and the destinations back."""
        app.workspace.main_tree = self.main_tree.copy()
        app.workspace.default_focus_prefix = self.default_focus_prefix
        app._tree_fields.show()
        app.edit_loc_file = self.edit_loc_file
        app._last_project_path = self.last_project_path
        app._navigation_started = self.navigation_started
        app._navigation_source = self.navigation_source


@dataclass(frozen=True, slots=True)
class TreeFieldsState:
    """The values of the main tree that are typed in Tree Settings."""

    tree_id: str
    cfp_x: int | None
    cfp_y: int | None

    @classmethod
    def capture_from(cls, app: Any) -> TreeFieldsState:
        """Copy the values the main tree has now."""
        metadata = app.workspace.main_tree.metadata
        return cls(metadata.tree_id, metadata.cfp_x, metadata.cfp_y)

    def restore_into(self, app: Any) -> None:
        """Write the values back to the main tree and its entry fields."""
        metadata = app.workspace.main_tree.metadata
        metadata.tree_id = self.tree_id
        metadata.cfp_x, metadata.cfp_y = self.cfp_x, self.cfp_y
        app._tree_fields.show()


def fresh_document_state(
    *, tree_id: str, country_tag: str, country_name: str, focus_prefix: str
) -> DocumentState:
    """Tree-level state for a brand-new main tree (issue #425).

    Nothing from the previous tree survives except what the caller names:
    no extra trees, shared/joint refs, country script, tree extras, or file
    destinations. Apply with ``restore_into`` plus the extra-tree registry.
    """
    return DocumentState(
        extra_trees=ExtraTreeState((), (), ()),
        main_tree=TreeDocument(
            metadata=TreeMetadata(
                tree_id=tree_id,
                country_tag=country_tag,
                country_name=country_name,
                focus_prefix=focus_prefix,
            )
        ),
        default_focus_prefix=focus_prefix,
        edit_loc_file="",
        last_project_path=None,
        navigation_started=True,
        navigation_source="",
    )


TreeSnapshot = ExtraTreeState | DocumentState | TreeFieldsState


def recapture_like(template: TreeSnapshot, app: Any) -> TreeSnapshot:
    """Re-snapshot the live app in ``template``'s own shape for the redo trail.

    The popped entry names the kind of snapshot its action replaced; the
    post-state recaptured for the opposite stack must match it, so redoing an
    extra-tree action never rolls back fields it did not own.
    """
    if isinstance(template, ExtraTreeState):
        return ExtraTreeState.capture_from(app.workspace)
    return type(template).capture_from(app)


def apply_tree_state(app: Any, state: TreeSnapshot | None) -> None:
    """Put back what an undo or redo step has besides the focuses, and show it."""
    if isinstance(state, ExtraTreeState):
        app._restore_extra_tree_state(state)
    elif isinstance(state, TreeFieldsState):
        state.restore_into(app)
        app._update_title()
    elif state is not None:
        app._clear_interaction_state()
        state.restore_into(app)
        app._restore_extra_tree_state(state.extra_trees)
        app._update_title()


class ExtraTreeUndoHistory:
    """Metadata snapshots aligned with committed focus undo entries.

    Ordinary entries carry a ``None`` marker, so they incur no tree snapshot
    cost. The caller supplies the current state lazily when undoing or redoing
    a tree action, in the same shape as the popped entry (``recapture_like``).
    ``maxlen`` must match the corresponding focus undo stack.
    """

    def __init__(self, maxlen: int = 60) -> None:
        self._undo: deque[tuple[str, TreeSnapshot | None]] = deque(maxlen=maxlen)
        self._redo: deque[tuple[str, TreeSnapshot | None]] = deque(maxlen=maxlen)

    def __len__(self) -> int:
        return len(self._undo)

    def is_aligned(self, undo_depth: int) -> bool:
        return len(self._undo) == undo_depth

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def push(self, label: str, state: TreeSnapshot | None = None) -> None:
        self._undo.append((label, state))
        self._redo.clear()

    @contextmanager
    def track(
        self, stack: UndoStack, label: str, state: TreeSnapshot | None = None
    ) -> Iterator[None]:
        """Mirror one push/record, including commits made while unwinding errors.

        Every commit appends a new immutable entry tuple. Comparing its identity
        detects commits even at capacity, while dropped runs and no-op records
        leave both the metadata history and its redo trail alone.
        """
        if not self.is_aligned(len(stack)):
            self.clear()
        previous = stack._stack[-1] if stack else None
        try:
            yield
        finally:
            current = stack._stack[-1] if stack else None
            if current is not None and current is not previous:
                self.push(label, state)

    def undo(
        self,
        label: str,
        recapture: Callable[[TreeSnapshot], TreeSnapshot],
        *,
        aligned: bool,
    ) -> TreeSnapshot | None:
        """Pop the matching entry and recapture the post-state for the redo
        trail via ``recapture``, which receives the popped entry as a kind
        template."""
        if not aligned or not self._undo:
            self.clear()
            return None
        entry_label, state = self._undo.pop()
        if entry_label != label:
            self.clear()
            return None
        self._redo.append((label, recapture(state) if state is not None else None))
        return state

    def redo(
        self,
        label: str,
        recapture: Callable[[TreeSnapshot], TreeSnapshot],
        *,
        aligned: bool,
    ) -> TreeSnapshot | None:
        """Restore the most recent undo's snapshot, mirroring ``undo``'s
        same-kind recapture back onto the undo stack."""
        if not aligned or not self._redo:
            if not aligned:
                self.clear()
            return None
        entry_label, state = self._redo.pop()
        if entry_label != label:
            self.clear()
            return None
        self._undo.append((label, recapture(state) if state is not None else None))
        return state
