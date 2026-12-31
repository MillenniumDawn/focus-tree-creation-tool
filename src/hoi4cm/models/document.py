"""The open project: its focuses, trees and indexes.

Change focuses through ``FocusDocument`` methods, which keep the lookups by
name, position and link up to date. After a direct change call ``touch()``.
"""

from __future__ import annotations

import copy
import dataclasses
import os
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, KeysView, Mapping, MutableMapping
from dataclasses import dataclass, field
from typing import Any

from .baseline import Baseline
from .focus import MAX_FOCUS_ID, Focus, grid_number, offset_countries


def _discard[K](index: dict[K, set[int]], key: K, focus_id: int) -> None:
    bucket = index.get(key)
    if bucket is None:
        return
    bucket.discard(focus_id)
    if not bucket:
        del index[key]


def shift_position(focus: Focus, **deltas: float) -> None:
    """Add to those coordinates that the focus has, such as ``x`` or ``_raw_gx``."""
    for attr, delta in deltas.items():
        value = getattr(focus, attr, None)
        if value is not None:
            setattr(focus, attr, grid_number(value + delta))


def _shift_in_file(focus: Focus, dx: float, dy: float) -> None:
    """Change the coordinates that the export of an extra tree writes.

    See render_coordinates in focus_tree/codec.py.
    """
    shift_position(focus, _raw_gx=dx, _raw_gy=dy, _rel_dx=dx, _rel_dy=dy)
    shift_position(focus, _build_gx=dx, _build_gy=dy)


def offset_in_file(focus: Focus) -> tuple[float, float] | None:
    """The offset to its ``relative_position_id`` that the file gives an imported focus.

    A move keeps it up to date, so it is right when that focus isn't loaded.
    """
    if not focus.relative_position_id:
        return None
    x, y = getattr(focus, "_rel_dx", None), getattr(focus, "_rel_dy", None)
    return None if x is None or y is None else (x, y)


def _imported(focus: Focus, kind: str) -> tuple[float, float] | None:
    """The coordinates that an import gave a focus.

    ``_raw`` are those in the file, and ``_build`` those with the offsets for the
    country of the tree, as the canvas has them.
    """
    x, y = getattr(focus, f"{kind}_gx", None), getattr(focus, f"{kind}_gy", None)
    return None if x is None or y is None else (x, y)


def _canvas_offsets(focus: Focus, country_tag: str) -> list[dict[str, Any]]:
    """The offsets of an imported focus that its place on the canvas includes.

    They are the ones for ``country_tag``, unless the tree had another when the focus
    was loaded.
    """
    raw, build = _imported(focus, "_raw"), _imported(focus, "_build")
    if raw is None or build is None or raw == build:
        return []
    moved = grid_number(build[0] - raw[0]), grid_number(build[1] - raw[1])
    countries = sorted(set().union(*map(offset_countries, focus.offsets)))
    for country in (country_tag.upper().strip(), *countries):
        applied: list[Any] = [
            offset for offset in focus.offsets if country in offset_countries(offset)
        ]
        if moved == tuple(sum(offset[axis] for offset in applied) for axis in "xy"):
            return applied
    return []


class _FocusNameMap(Mapping[str, Focus]):
    """O(1) name -> Focus view over FocusDocument.first_by_name."""

    __slots__ = ("_document",)

    def __init__(self, document: FocusDocument) -> None:
        self._document = document

    def __getitem__(self, name: str) -> Focus:
        focus_id = self._document.first_by_name[name]
        return self._document[focus_id]

    def __iter__(self) -> Iterator[str]:
        return iter(self._document.first_by_name)

    def __len__(self) -> int:
        return len(self._document.first_by_name)


def _settings(item: Any, *skip: str) -> dict[str, Any]:
    """The compared dataclass fields of ``item``, by name, without ``skip``."""
    return {
        entry.name: getattr(item, entry.name)
        for entry in dataclasses.fields(item)
        if entry.compare and entry.name not in skip
    }


@dataclass
class TreeMetadata:
    tree_id: str = "TAG_focus_tree"
    country_tag: str = ""
    country_name: str = ""
    country_raw: str = ""
    focus_prefix: str = ""
    cfp_x: int | None = None
    cfp_y: int | None = None
    shared_focuses: list[str] = field(default_factory=list)
    joint_focuses: list[str] = field(default_factory=list)


@dataclass
class TreeDocument:
    """One focus tree without its focuses: identity, script and destination.

    ``file_path`` is absolute while the file belongs to the loaded mod. A relative
    path comes from a project whose mod isn't loaded: a save keeps it, an export of
    the main tree does not write to it.
    """

    metadata: TreeMetadata = field(default_factory=TreeMetadata)
    tree_type: str = "main"
    file_path: str = ""
    had_wrapper: bool = True
    metadata_extras: dict[str, Any] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)
    # From a version that put a focus at 0, 0 when its x or y has a decimal.
    decimals_lost: bool = False
    destination_specified: bool = field(default=False, compare=False, repr=False)
    # Not part of what a user edits. Copies share it.
    baseline: Baseline = field(default_factory=Baseline, compare=False, repr=False)

    @property
    def tree_extras(self) -> dict[str, Any]:
        """Tree-level script that no other field holds."""
        return self.extras.get("tree_extras", {})

    @tree_extras.setter
    def tree_extras(self, value: dict[str, Any]) -> None:
        self.extras["tree_extras"] = value

    @property
    def export_path(self) -> str:
        """The file an export writes back to, or "" when there is none."""
        return self.file_path if os.path.isabs(self.file_path) else ""

    def settings(self) -> dict[str, Any]:
        """Every saved field."""
        return _settings(self)

    def copy(self) -> TreeDocument:
        """Return a copy that later edits to this tree do not reach."""
        metadata = dataclasses.replace(
            self.metadata,
            shared_focuses=list(self.metadata.shared_focuses),
            joint_focuses=list(self.metadata.joint_focuses),
        )
        return dataclasses.replace(
            self,
            metadata=metadata,
            metadata_extras=dict(self.metadata_extras),
            extras=dict(self.extras),
        )

    def script_info(self) -> dict[str, Any]:
        """Return the tree-level fields that the exporters and renames read."""
        return {
            **dataclasses.asdict(self.metadata),
            "type": self.tree_type,
            "had_wrapper": self.had_wrapper,
            "tree_extras": self.tree_extras,
            "decimals_lost": self.decimals_lost,
        }


class FocusDocument(MutableMapping[int, Focus]):
    """Focus ownership boundary with derived indexes and dict compatibility."""

    def __init__(self, focuses: Iterable[Focus] = ()) -> None:
        self._last_allocated_id = 0
        self._focuses: dict[int, Focus] = {}
        self._id_set_cache: KeysView[int] | None = None
        self.geometry_revision = 0
        self.content_revision = 0
        # Advances with every change except a pure move, so lists that show
        # ids, names, labels and tree ownership can ignore drags and nudges.
        self.structure_revision = 0
        # Advances when other focuses take the place of all, which can have their ids.
        self.loads = 0
        self.names: dict[str, tuple[int, ...]] = {}
        self.first_by_name: dict[str, int] = {}
        self.last_by_name: dict[str, int] = {}
        self.tree_membership: dict[int, set[int]] = {}
        self.occupied_positions: dict[tuple[float, float], set[int]] = {}
        self.reverse_prerequisites: dict[int, set[int]] = {}
        self.reverse_mutex: dict[int, set[int]] = {}
        # For each name, the focuses that have it as their relative_position_id.
        self.anchored: dict[str, set[int]] = {}
        self.load(focuses)

    @property
    def revision(self) -> int:
        return self.geometry_revision

    @property
    def last_allocated_id(self) -> int:
        """Highest id ever allocated or reserved by this document."""
        return self._last_allocated_id

    @property
    def by_name(self) -> Mapping[str, Focus]:
        """First-match-wins name lookup backed by first_by_name (no rebuild)."""
        return _FocusNameMap(self)

    @property
    def by_id(self) -> MutableMapping[int, Focus]:
        return self._focuses

    @property
    def id_set(self) -> KeysView[int]:
        """All focus ids in their order, cached until ids change.

        Undo entries reference this instead of allocating a fresh set per
        push, so a long edit sequence on a large tree retains one shared
        set instead of rebuilding a 20k+ element set per action.
        """
        if self._id_set_cache is None:
            self._id_set_cache = dict.fromkeys(self._focuses).keys()
        return self._id_set_cache

    def __getitem__(self, focus_id: int) -> Focus:
        return self._focuses[focus_id]

    def __setitem__(self, focus_id: int, focus: Focus) -> None:
        if focus_id != focus.id:
            raise ValueError("mapping key must match focus.id")
        self.add(focus, replace=focus_id in self._focuses)

    def __delitem__(self, focus_id: int) -> None:
        if focus_id not in self._focuses:
            raise KeyError(focus_id)
        self.delete_many((focus_id,), clean_references=False)

    def __iter__(self) -> Iterator[int]:
        return iter(self._focuses)

    def __len__(self) -> int:
        return len(self._focuses)

    def allocate_id(self) -> int:
        """Return the next id owned by this document."""
        if self._last_allocated_id >= MAX_FOCUS_ID:
            raise ValueError("focus id allocator exhausted")
        self._last_allocated_id += 1
        return self._last_allocated_id

    def reserve_id(self, focus_id: int) -> None:
        """Advance past an explicitly assigned id without adding a focus."""
        self._last_allocated_id = max(self._last_allocated_id, focus_id)

    def new_focus(self, x: float = 0, y: float = 0) -> Focus:
        """Create a focus with an id unique to this document."""
        return Focus(id=self.allocate_id(), x=grid_number(x), y=grid_number(y))

    def clear(self) -> None:
        if self._focuses:
            self._focuses.clear()
            self._id_set_cache = None
            self._changed()
        self.rebuild_indexes()

    def add(self, focus: Focus, *, replace: bool = False) -> Focus:
        if focus.id in self._focuses and not replace:
            raise KeyError(f"focus id already exists: {focus.id}")
        self.reserve_id(focus.id)
        self._put(focus)
        self._id_set_cache = None
        self._changed()
        return focus

    def extend(self, focuses: Iterable[Focus], *, replace: bool = False) -> None:
        additions = list(focuses)
        addition_ids = [focus.id for focus in additions]
        if len(addition_ids) != len(set(addition_ids)):
            raise ValueError("focus batch contains duplicate ids")
        if not replace:
            existing = set(addition_ids) & self._focuses.keys()
            if existing:
                raise KeyError(f"focus id already exists: {min(existing)}")
        if not additions:
            return
        previous_count = len(self._focuses)
        for focus in additions:
            self.reserve_id(focus.id)
        if len(additions) >= previous_count or any(
            focus.id in self._focuses and self._focuses[focus.id].name != focus.name
            for focus in additions
        ):
            # One full build beats patching a batch this large, and beats the
            # build each renamed replacement would otherwise take on its own.
            self._focuses.update((focus.id, focus) for focus in additions)
            self.rebuild_indexes()
        else:
            for focus in additions:
                self._put(focus)
        if len(self._focuses) != previous_count:
            self._id_set_cache = None
        self._changed()

    def arrange(self, focus_ids: Iterable[int]) -> None:
        """Put the focuses in this order, which an export follows as well."""
        focuses = self._focuses
        self._focuses = {i: focuses[i] for i in focus_ids if i in focuses} | focuses
        self._id_set_cache = None
        self._changed()
        self.rebuild_indexes()

    def position_free(
        self, x: float, y: float, *, except_id: int | None = None
    ) -> bool:
        """True when no focus (other than except_id) occupies (x, y)."""
        place = grid_number(x), grid_number(y)
        occupants = self.occupied_positions.get(place, set())
        if except_id is not None:
            occupants = occupants - {except_id}
        return not occupants

    def move(
        self, focus_id: int, x: float, y: float, *, allow_occupied: bool = False
    ) -> bool:
        focus = self._focuses[focus_id]
        old = (focus.x, focus.y)
        # First, because an imported tree can have two focuses in one place.
        if old == (x, y):
            return True
        if not allow_occupied and not self.position_free(x, y, except_id=focus_id):
            return False
        dgx, dgy = x - old[0], y - old[1]
        # Without this, a dragged (or sidebar-edited) focus would be exported at
        # the position it has in its file.
        _shift_in_file(focus, dgx, dgy)
        anchored = self._placed_relative_to(focus)
        self.keep_in_place([other.id for other in anchored], dgx, dgy)
        focus.x, focus.y = x, y
        # Only occupied_positions depends on x/y, so update it in place rather
        # than rebuilding every index. This keeps a drag cheap on a big tree.
        old_bucket = self.occupied_positions.get(old)
        if old_bucket is not None:
            old_bucket.discard(focus_id)
            if not old_bucket:
                del self.occupied_positions[old]
        self.occupied_positions.setdefault((x, y), set()).add(focus_id)
        self.geometry_revision += 1
        self.content_revision += 1
        return True

    def link_prerequisite(
        self, child_id: int, parent_ids: Iterable[int], *, mode: str = "or"
    ) -> None:
        parents = list(parent_ids)
        if not parents:
            return
        child = self._focuses[child_id]
        unresolved = getattr(child, "_unresolved_prereqs", [])
        while len(unresolved) < len(child.prereqs):
            unresolved.append([])
        if mode == "or":
            child.prereqs.append(parents)
            unresolved.append([])
        elif mode == "and":
            child.prereqs.extend([parent_id] for parent_id in parents)
            unresolved.extend([] for _parent_id in parents)
        else:
            raise ValueError("mode must be 'or' or 'and'")
        child._unresolved_prereqs = unresolved
        for parent_id in parents:
            self.reverse_prerequisites.setdefault(parent_id, set()).add(child_id)
        self._changed()

    def unlink_prerequisite_group(self, child_id: int, group_index: int) -> None:
        child = self._focuses[child_id]
        for parent_id in child.prereqs.pop(group_index):
            if not any(parent_id in group for group in child.prereqs):
                _discard(self.reverse_prerequisites, parent_id, child_id)
        unresolved = getattr(child, "_unresolved_prereqs", [])
        while len(unresolved) < len(child.prereqs):
            unresolved.append([])
        if group_index < len(unresolved):
            unresolved.pop(group_index)
        child._unresolved_prereqs = unresolved
        self._changed()

    def link_mutex(self, left_id: int, right_id: int) -> None:
        left = self._focuses[left_id]
        right = self._focuses[right_id]
        if right_id not in left.mutex:
            left.mutex.append(right_id)
        if left_id not in right.mutex:
            right.mutex.append(left_id)
        self.reverse_mutex.setdefault(right_id, set()).add(left_id)
        self.reverse_mutex.setdefault(left_id, set()).add(right_id)
        self._changed()

    def unlink_mutex(self, left_id: int, right_id: int) -> None:
        left = self._focuses[left_id]
        right = self._focuses.get(right_id)
        left.mutex = [focus_id for focus_id in left.mutex if focus_id != right_id]
        _discard(self.reverse_mutex, right_id, left_id)
        if right is not None:
            right.mutex = [focus_id for focus_id in right.mutex if focus_id != left_id]
            _discard(self.reverse_mutex, left_id, right_id)
        self._changed()

    def delete_many(
        self,
        focus_ids: Iterable[int],
        *,
        clean_references: bool = True,
        country_tag: str = "",
    ) -> set[int]:
        """Delete focuses. ``country_tag`` is the one of the main tree."""
        deleted = set(focus_ids) & self._focuses.keys()
        if not deleted:
            return set()
        if clean_references:
            self._clean_references(deleted, country_tag)
        removed = [self._focuses.pop(focus_id) for focus_id in deleted]
        self._id_set_cache = None
        self._changed()
        if len(removed) >= len(self._focuses):
            # Patching a batch this large costs more than one full build.
            self.rebuild_indexes()
        else:
            self._unindex(removed)
        return deleted

    def replace(self, focus: Focus) -> Focus:
        return self.add(focus, replace=True)

    def load(self, focuses: Iterable[Focus] | Mapping[int, Focus]) -> None:
        if isinstance(focuses, Mapping):
            focuses = focuses.values()
        loaded: dict[int, Focus] = {}
        for focus in focuses:
            if focus.id in loaded:
                raise ValueError(f"focus batch contains duplicate id: {focus.id}")
            loaded[focus.id] = focus
        self.reserve_id(max(loaded, default=0))
        changed = loaded != self._focuses
        self.loads += 1
        self._focuses = loaded
        if changed:
            self._id_set_cache = None
            self._changed()
        self.rebuild_indexes()

    def prefix_rename_touched_ids(self, old: str) -> set[int]:
        """Return focuses whose names or relative-position anchors would change."""
        if not old:
            raise ValueError("old prefix cannot be empty")
        renamed_names = {
            focus.name for focus in self._focuses.values() if focus.name.startswith(old)
        }
        return {
            focus.id
            for focus in self._focuses.values()
            if focus.name.startswith(old)
            or getattr(focus, "relative_position_id", None) in renamed_names
        }

    def rename_prefix(self, old: str, new: str) -> int:
        if not old:
            raise ValueError("old prefix cannot be empty")
        name_map: dict[str, str] = {}
        for focus in self._focuses.values():
            if focus.name.startswith(old):
                name_map.setdefault(focus.name, new + focus.name[len(old) :])
        if not name_map:
            return 0

        renamed = 0
        for focus in self._focuses.values():
            replacement = name_map.get(focus.name)
            if replacement is not None:
                focus.name = replacement
                renamed += 1
            relative_position_id = getattr(focus, "relative_position_id", None)
            if relative_position_id in name_map:
                focus.relative_position_id = name_map[relative_position_id]

        if renamed:
            # Bump the revision too: names don't affect the SceneIndex
            # signature, so without this the canvas keeps the old labels until
            # something else forces a rebuild.
            self.touch()
        return renamed

    def _anchored_to(self, name: str) -> list[Focus]:
        focuses = map(self._focuses.get, self.anchored.get(name, ()))
        return [
            focus for focus in focuses if focus and focus.relative_position_id == name
        ]

    def _anchor_of(self, focus: Focus) -> Focus | None:
        """The focus that ``focus`` is placed relative to.

        One of the same tree goes before others, as in an import. None when it isn't
        loaded, or when several have the name, because any of them can be meant.
        """
        ids = self.names.get(focus.relative_position_id or "", ())
        named = [self._focuses[other] for other in ids if other in self._focuses]
        near = [other for other in named if other.tree_idx == focus.tree_idx]
        found = near or named
        return found[0] if len(found) == 1 else None

    def _placed_relative_to(self, focus: Focus) -> list[Focus]:
        """The focuses that have their position relative to ``focus``."""
        return [
            other
            for other in self._anchored_to(focus.name)
            if other is not focus and self._anchor_of(other) is focus
        ]

    def keep_in_place(self, focus_ids: Iterable[int], dx: float, dy: float) -> None:
        """Leave these focuses where the canvas has them.

        For when the focus that they are placed relative to moved by ``dx`` and ``dy``.
        """
        for focus_id in focus_ids:
            _shift_in_file(self._focuses[focus_id], -dx, -dy)

    def with_anchored(self, focus_ids: Iterable[int]) -> set[int]:
        """These focuses and those that have their position relative to them.

        Moving, renaming or deleting a focus changes the others as well.
        """
        found = set(focus_ids)
        for focus_id in found & self._focuses.keys():
            others = self._placed_relative_to(self._focuses[focus_id])
            found = found | {other.id for other in others}
        return found

    def _follow_renames(self) -> None:
        """Give the new name to focuses that are placed relative to a renamed one.

        The indexes still have the old names. When another focus has one of the two
        names, there is no telling which focus is meant, so nothing changes.
        """
        renamed = {
            name: focus.name
            for name, focus_id in self.first_by_name.items()
            if (focus := self._focuses.get(focus_id)) and focus.name != name
        }
        if not renamed:
            return
        names = Counter(focus.name for focus in self._focuses.values())
        for old, new in renamed.items():
            if names[old] or names[new] > 1:
                continue
            for focus in self._anchored_to(old):
                focus.relative_position_id = new

    def ids_in_tree(self, tree_idx: int) -> set[int]:
        """The focuses of a tree: 0 is the main tree, 1 the first extra tree."""
        return set(self.tree_membership.get(tree_idx, ()))

    def set_tree(self, focus_id: int, tree_idx: int) -> None:
        if self._assign_tree(self._focuses[focus_id], tree_idx):
            self._changed()

    def set_trees(self, tree_by_focus_id: Mapping[int, int]) -> None:
        changed = False
        for focus_id, tree_idx in tree_by_focus_id.items():
            changed |= self._assign_tree(self._focuses[focus_id], tree_idx)
        if changed:
            self._changed()

    def find_by_name(self, name: str, *, policy: str = "first") -> Focus | None:
        index = self.first_by_name if policy == "first" else self.last_by_name
        if policy not in {"first", "last"}:
            raise ValueError("policy must be 'first' or 'last'")
        focus_id = index.get(name)
        return self._focuses.get(focus_id) if focus_id is not None else None

    def validate_indexes(self, *, rebuild: bool = False) -> bool:
        expected = self._build_indexes()
        actual = self._index_tuple()
        valid = actual == expected
        if rebuild and not valid:
            self._assign_indexes(expected)
            self._changed()
        return valid

    def rebuild_indexes(self) -> None:
        self._assign_indexes(self._build_indexes())

    def touch(self) -> None:
        """Mark legacy direct field mutations and rebuild derived indexes."""
        self._follow_renames()
        self._changed()
        self.rebuild_indexes()

    def mark_content_changed(self) -> None:
        """Record content edits that do not affect focus indexes or geometry."""
        self.content_revision += 1

    def mark_labels_changed(self) -> None:
        """Record a display-label edit (such as a localized name)."""
        self.structure_revision += 1
        self.content_revision += 1

    def _put(self, focus: Focus) -> None:
        old = self._focuses.get(focus.id)
        self._focuses[focus.id] = focus
        if old is None:
            self._set_names(focus.name, self.names.get(focus.name, ()) + (focus.id,))
        elif old.name != focus.name:
            # The id keeps its slot in dict order, which sets its place in the
            # new name's tuple, so take the full build.
            self.rebuild_indexes()
            return
        else:
            self._unindex_links(old)
        self._index_links(focus)

    def _clean_references(self, deleted: set[int], country_tag: str) -> None:
        """Strip deleted ids from the survivors that the reverse indexes name."""
        referrers: set[int] = set()
        for focus_id in deleted:
            referrers.update(self.reverse_prerequisites.pop(focus_id, ()))
            referrers.update(self.reverse_mutex.pop(focus_id, ()))
        for focus_id in referrers - deleted:
            focus = self._focuses.get(focus_id)
            if focus is None:
                continue
            unresolved = getattr(focus, "_unresolved_prereqs", [])
            retained_groups = []
            retained_unresolved = []
            for index, group in enumerate(focus.prereqs):
                filtered = [parent for parent in group if parent not in deleted]
                names = unresolved[index] if index < len(unresolved) else []
                if filtered or names:
                    retained_groups.append(filtered)
                    retained_unresolved.append(names)
            focus.prereqs = retained_groups
            focus._unresolved_prereqs = retained_unresolved
            focus.mutex = [other for other in focus.mutex if other not in deleted]
        for focus_id in self.with_anchored(deleted) - deleted:
            self._leave_anchor(self._focuses[focus_id], deleted, country_tag)

    def _leave_anchor(self, focus: Focus, deleted: set[int], country_tag: str) -> None:
        """Place ``focus`` relative to what its deleted anchor is placed relative to."""
        for _step in deleted:  # The next anchor can be a deleted one, too.
            anchor = self._anchor_of(focus)
            if anchor is None or anchor.id not in deleted:
                return
            x, y = anchor.x, anchor.y
            if (base := self._anchor_of(anchor)) is not None:
                x, y = x - base.x, y - base.y
            # The main tree is written with its places on the canvas, and those have the
            # offsets for its country already when the anchor is in another tree.
            is_main = not getattr(focus, "tree_idx", 0)
            applied = _canvas_offsets(anchor, country_tag) if is_main else []
            x, y = _imported(anchor, "_build" if applied else "_raw") or (x, y)
            shift_position(focus, _raw_gx=x, _raw_gy=y, _rel_dx=x, _rel_dy=y)
            x, y = _imported(anchor, "_build") or (x, y)
            shift_position(focus, _build_gx=x, _build_gy=y)
            # In the game, the offsets of the anchor move this focus along with it.
            focus.offsets = [
                *focus.offsets,
                *copy.deepcopy([o for o in anchor.offsets if o not in applied]),
            ]
            _discard(self.anchored, anchor.name, focus.id)
            focus.relative_position_id = anchor.relative_position_id
            if focus.relative_position_id:
                self.anchored.setdefault(focus.relative_position_id, set()).add(
                    focus.id
                )

    def _unindex(self, removed: Iterable[Focus]) -> None:
        removed_by_name: dict[str, set[int]] = defaultdict(set)
        for focus in removed:
            removed_by_name[focus.name].add(focus.id)
            self._unindex_links(focus)
        for name, ids in removed_by_name.items():
            kept = tuple(i for i in self.names.get(name, ()) if i not in ids)
            self._set_names(name, kept)

    def _set_names(self, name: str, ids: tuple[int, ...]) -> None:
        if ids:
            self.names[name] = ids
            self.first_by_name[name] = ids[0]
            self.last_by_name[name] = ids[-1]
        else:
            self.names.pop(name, None)
            self.first_by_name.pop(name, None)
            self.last_by_name.pop(name, None)

    def _index_links(self, focus: Focus) -> None:
        focus_id = focus.id
        self.tree_membership.setdefault(getattr(focus, "tree_idx", 0), set()).add(
            focus_id
        )
        self.occupied_positions.setdefault((focus.x, focus.y), set()).add(focus_id)
        for group in focus.prereqs:
            for parent_id in group:
                self.reverse_prerequisites.setdefault(parent_id, set()).add(focus_id)
        for other_id in focus.mutex:
            self.reverse_mutex.setdefault(other_id, set()).add(focus_id)
        if focus.relative_position_id:
            self.anchored.setdefault(focus.relative_position_id, set()).add(focus_id)

    def _unindex_links(self, focus: Focus) -> None:
        focus_id = focus.id
        _discard(self.tree_membership, getattr(focus, "tree_idx", 0), focus_id)
        _discard(self.occupied_positions, (focus.x, focus.y), focus_id)
        for group in focus.prereqs:
            for parent_id in group:
                _discard(self.reverse_prerequisites, parent_id, focus_id)
        for other_id in focus.mutex:
            _discard(self.reverse_mutex, other_id, focus_id)
        if focus.relative_position_id:
            _discard(self.anchored, focus.relative_position_id, focus_id)

    def _assign_tree(self, focus: Focus, tree_idx: int) -> bool:
        old = getattr(focus, "tree_idx", 0)
        if old == tree_idx:
            return False
        focus.tree_idx = tree_idx
        _discard(self.tree_membership, old, focus.id)
        self.tree_membership.setdefault(tree_idx, set()).add(focus.id)
        return True

    def _build_indexes(self) -> tuple[dict[Any, Any], ...]:
        names: dict[str, list[int]] = defaultdict(list)
        trees: dict[int, set[int]] = defaultdict(set)
        positions: dict[tuple[float, float], set[int]] = defaultdict(set)
        reverse_prerequisites: dict[int, set[int]] = defaultdict(set)
        reverse_mutex: dict[int, set[int]] = defaultdict(set)
        anchored: dict[str, set[int]] = defaultdict(set)
        for focus_id, focus in self._focuses.items():
            names[focus.name].append(focus_id)
            trees[getattr(focus, "tree_idx", 0)].add(focus_id)
            positions[(focus.x, focus.y)].add(focus_id)
            for group in focus.prereqs:
                for parent_id in group:
                    reverse_prerequisites[parent_id].add(focus_id)
            for other_id in focus.mutex:
                reverse_mutex[other_id].add(focus_id)
            if focus.relative_position_id:
                anchored[focus.relative_position_id].add(focus_id)
        frozen_names = {name: tuple(ids) for name, ids in names.items()}
        return (
            frozen_names,
            {name: ids[0] for name, ids in frozen_names.items()},
            {name: ids[-1] for name, ids in frozen_names.items()},
            dict(trees),
            dict(positions),
            dict(reverse_prerequisites),
            dict(reverse_mutex),
            dict(anchored),
        )

    def _index_tuple(self) -> tuple[dict[Any, Any], ...]:
        return (
            self.names,
            self.first_by_name,
            self.last_by_name,
            self.tree_membership,
            self.occupied_positions,
            self.reverse_prerequisites,
            self.reverse_mutex,
            self.anchored,
        )

    def _assign_indexes(self, indexes: tuple[dict[Any, Any], ...]) -> None:
        (
            self.names,
            self.first_by_name,
            self.last_by_name,
            self.tree_membership,
            self.occupied_positions,
            self.reverse_prerequisites,
            self.reverse_mutex,
            self.anchored,
        ) = indexes

    def _changed(self) -> None:
        self.geometry_revision += 1
        self.content_revision += 1
        self.structure_revision += 1


@dataclass
class EditorWorkspace:
    """The open project. The app edits this object and saves it as it is."""

    focuses: FocusDocument = field(default_factory=FocusDocument)
    main_tree: TreeDocument = field(default_factory=TreeDocument)
    extra_trees: list[TreeDocument] = field(default_factory=list)
    canvas_min: tuple[int, int] = (0, 0)
    canvas_max: tuple[int, int] = (9, 9)
    canvas_extras: dict[str, Any] = field(default_factory=dict)
    default_focus_prefix: str = ""
    workspace_extras: dict[str, Any] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)
    # Decoder-only: a stored empty prefix is an explicit preference, not missing.
    infer_focus_prefix: bool = field(default=False, repr=False, compare=False)

    def signature(self) -> tuple[Any, ...]:
        """Detached copy of everything a project saves besides the focuses.

        ``FocusDocument.content_revision`` covers the focuses and which tree owns
        them. A new field on one of the dataclasses is part of this by itself. The
        baselines are the second item, because an export changes them and nothing else.
        """
        trees = (self.main_tree, *self.extra_trees)
        settings = (
            _settings(self, "focuses", "main_tree", "extra_trees"),
            [tree.settings() for tree in trees],
        )
        baselines = [dataclasses.astuple(tree.baseline) for tree in trees]
        return copy.deepcopy(settings), baselines


__all__ = [
    "EditorWorkspace",
    "FocusDocument",
    "TreeDocument",
    "TreeMetadata",
    "offset_in_file",
]
