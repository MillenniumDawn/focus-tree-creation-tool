"""Small, App-owned side history for loaded extra-tree metadata and the
main tree's identity/destinations around a document-replacing import."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from hoi4cm.core.undo import UndoStack


@dataclass(frozen=True, slots=True)
class ExtraTreeState:
    """Shallow snapshot of the registry needed to describe extra trees."""

    trees: tuple[dict[str, Any], ...]
    shared_focuses: tuple[str, ...]
    joint_focuses: tuple[str, ...]

    @classmethod
    def capture(
        cls,
        trees: Sequence[Mapping[str, Any]],
        shared_focuses: Sequence[str],
        joint_focuses: Sequence[str],
    ) -> ExtraTreeState:
        records = []
        for tree in trees:
            record = dict(tree)
            record["focus_ids"] = set(tree.get("focus_ids", ()))
            record["shared_focuses"] = list(tree.get("shared_focuses", ()))
            record["joint_focuses"] = list(tree.get("joint_focuses", ()))
            records.append(record)
        return cls(tuple(records), tuple(shared_focuses), tuple(joint_focuses))


@dataclass(frozen=True, slots=True)
class DocumentState:
    """Main-tree identity, export/project destinations, and the extra-tree
    registry.

    Captured before a document-replacing action (guarded .txt import) so undo
    and redo restore not only the focuses and loaded extra trees but the
    identity and destinations the replacement overwrote (issue #424).
    """

    extra_trees: ExtraTreeState
    tree_id: str
    country_tag: str
    country_name: str
    country_raw: str
    focus_prefix: str
    default_focus_prefix: str
    cfp_x: int | None
    cfp_y: int | None
    cfp_x_text: str
    cfp_y_text: str
    had_wrapper: bool
    tree_extras: dict[str, Any]
    edit_focus_file: str
    deferred_focus_destination: str
    edit_loc_file: str
    last_project_path: str | None
    navigation_started: bool
    navigation_source: str

    @classmethod
    def capture_from(cls, app: Any) -> DocumentState:
        """Snapshot the App host's main-tree identity and destinations.

        The identity attrs are created lazily (New Tree dialog, import, or
        project install), so a fresh App is read with the same defaults as
        ``App._workspace_fingerprint`` and a first-ever import stays undoable.
        """
        return cls(
            extra_trees=ExtraTreeState.capture(
                app._extra_trees, app._shared_focuses, app._joint_focuses
            ),
            tree_id=(
                app._tree_id.get() if hasattr(app, "_tree_id") else "TAG_focus_tree"
            ),
            country_tag=getattr(app, "_tree_country_tag", ""),
            country_name=getattr(app, "_tree_country_name", ""),
            country_raw=getattr(app, "_tree_country_raw", ""),
            focus_prefix=getattr(app, "_tree_focus_prefix", ""),
            default_focus_prefix=app._default_focus_prefix,
            cfp_x=app._cfp_x,
            cfp_y=app._cfp_y,
            cfp_x_text=app._cfp_x_var.get() if hasattr(app, "_cfp_x_var") else "",
            cfp_y_text=app._cfp_y_var.get() if hasattr(app, "_cfp_y_var") else "",
            had_wrapper=getattr(app, "_tree_had_wrapper", True),
            tree_extras=dict(getattr(app, "_tree_extras", {})),
            edit_focus_file=app.edit_focus_file or "",
            deferred_focus_destination=app.__dict__.get(
                "_deferred_focus_destination", ""
            ),
            edit_loc_file=app.edit_loc_file or "",
            last_project_path=getattr(app, "_last_project_path", None),
            navigation_started=getattr(app, "_navigation_started", False),
            navigation_source=getattr(app, "_navigation_source", ""),
        )

    def restore_into(self, app: Any) -> None:
        """Write the identity, CFP values and their UI fields, and destinations
        back onto the App host (creating fields a fresh App never had)."""
        app._tree_id.set(self.tree_id)
        app._tree_country_tag = self.country_tag
        app._tree_country_name = self.country_name
        app._tree_country_raw = self.country_raw
        app._tree_focus_prefix = self.focus_prefix
        app._default_focus_prefix = self.default_focus_prefix
        app._cfp_x = self.cfp_x
        app._cfp_y = self.cfp_y
        app._cfp_x_var.set(self.cfp_x_text)
        app._cfp_y_var.set(self.cfp_y_text)
        app._tree_had_wrapper = self.had_wrapper
        app._tree_extras = dict(self.tree_extras)
        app.edit_focus_file = self.edit_focus_file
        app._deferred_focus_destination = self.deferred_focus_destination
        app.edit_loc_file = self.edit_loc_file
        app._last_project_path = self.last_project_path
        app._navigation_started = self.navigation_started
        app._navigation_source = self.navigation_source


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
        tree_id=tree_id,
        country_tag=country_tag,
        country_name=country_name,
        country_raw="",
        focus_prefix=focus_prefix,
        default_focus_prefix=focus_prefix,
        cfp_x=None,
        cfp_y=None,
        cfp_x_text="",
        cfp_y_text="",
        had_wrapper=True,
        tree_extras={},
        edit_focus_file="",
        deferred_focus_destination="",
        edit_loc_file="",
        last_project_path=None,
        navigation_started=True,
        navigation_source="",
    )


TreeSnapshot = ExtraTreeState | DocumentState


def recapture_like(template: TreeSnapshot, app: Any) -> TreeSnapshot:
    """Re-snapshot the live app in ``template``'s own shape for the redo trail.

    The popped entry names the kind of snapshot its action replaced; the
    post-state recaptured for the opposite stack must match it, so redoing an
    extra-tree action never rolls back fields it did not own.
    """
    if isinstance(template, DocumentState):
        return DocumentState.capture_from(app)
    return app._snapshot_extra_tree_state()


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
