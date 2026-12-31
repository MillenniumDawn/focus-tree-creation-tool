import random
from collections import defaultdict
from dataclasses import fields
from typing import Any

import pytest

from hoi4cm.models import (
    EditorWorkspace,
    Focus,
    FocusDocument,
    TreeDocument,
    TreeMetadata,
)


def _focus(focus_id, *, name=None, x=0, y=0, tree_idx=0):
    focus = Focus(id=1, x=x, y=y)
    focus.id = focus_id
    focus.name = name or f"focus_{focus_id}"
    focus.tree_idx = tree_idx
    return focus


def _reference_indexes(document):
    names = defaultdict(list)
    trees = defaultdict(set)
    positions = defaultdict(set)
    prerequisites = defaultdict(set)
    mutex = defaultdict(set)
    anchored = defaultdict(set)
    for focus_id, focus in document.items():
        names[focus.name].append(focus_id)
        trees[focus.tree_idx].add(focus_id)
        positions[(focus.x, focus.y)].add(focus_id)
        for group in focus.prereqs:
            for parent_id in group:
                prerequisites[parent_id].add(focus_id)
        for other_id in focus.mutex:
            mutex[other_id].add(focus_id)
        if focus.relative_position_id:
            anchored[focus.relative_position_id].add(focus_id)
    frozen_names = {name: tuple(ids) for name, ids in names.items()}
    return {
        "names": frozen_names,
        "first": {name: ids[0] for name, ids in frozen_names.items()},
        "last": {name: ids[-1] for name, ids in frozen_names.items()},
        "trees": dict(trees),
        "positions": dict(positions),
        "prerequisites": dict(prerequisites),
        "mutex": dict(mutex),
        "anchored": dict(anchored),
    }


def _assert_indexes(document):
    expected = _reference_indexes(document)
    assert document.names == expected["names"]
    assert document.first_by_name == expected["first"]
    assert document.last_by_name == expected["last"]
    assert document.tree_membership == expected["trees"]
    assert document.occupied_positions == expected["positions"]
    assert document.reverse_prerequisites == expected["prerequisites"]
    assert document.reverse_mutex == expected["mutex"]
    assert document.anchored == expected["anchored"]
    assert document.validate_indexes()


def test_link_prerequisite_and_mode_validation():
    parent_a = _focus(1)
    parent_b = _focus(2)
    child = _focus(3)
    document = FocusDocument((parent_a, parent_b, child))

    document.link_prerequisite(child.id, (parent_a.id, parent_b.id), mode="and")

    assert child.prereqs == [[parent_a.id], [parent_b.id]]
    assert child._unresolved_prereqs == [[], []]
    with pytest.raises(ValueError, match="mode must be 'or' or 'and'"):
        document.link_prerequisite(child.id, (parent_a.id,), mode="invalid")


def test_duplicate_name_lookup_has_explicit_first_and_last_policy():
    first = _focus(10, name="duplicate")
    last = _focus(20, name="duplicate")
    document = FocusDocument((first, last))

    assert document.find_by_name("duplicate", policy="first") is first
    assert document.find_by_name("duplicate", policy="last") is last


def test_by_name_is_first_match_view_over_first_by_name():
    first = _focus(10, name="duplicate")
    last = _focus(20, name="duplicate")
    other = _focus(30, name="unique")
    document = FocusDocument((first, last, other))

    lookup = document.by_name

    assert lookup["duplicate"] is first
    assert lookup.get("unique") is other
    assert lookup.get("missing") is None
    assert set(lookup) == {"duplicate", "unique"}
    assert len(lookup) == 2
    # View tracks the live index; no rebuild or copy on access.
    first.name = "renamed"
    document.touch()
    assert document.by_name["renamed"] is first
    # The second focus still owns "duplicate" after the first renames away.
    assert document.by_name["duplicate"] is last


def test_mapping_delete_missing_id_raises_key_error():
    document = FocusDocument()

    with pytest.raises(KeyError):
        del document[42]


def test_legacy_direct_mutation_can_be_detected_and_rebuilt():
    focus = _focus(1, name="before")
    document = FocusDocument((focus,))
    revision = document.revision
    focus.name = "after"
    focus.x = 12

    assert not document.validate_indexes()
    assert not document.validate_indexes(rebuild=True)
    assert document.revision == revision + 1
    assert document.first_by_name == {"after": 1}
    assert document.occupied_positions == {(12, 0): {1}}


def test_bulk_add_and_tree_update_rebuild_once():
    document = FocusDocument()
    focuses = [_focus(index, tree_idx=1) for index in range(1, 101)]

    document.extend(focuses)
    after_extend = document.revision
    document.set_trees({focus.id: 2 for focus in focuses})

    assert after_extend == 1
    assert document.revision == 2
    assert document.tree_membership == {2: set(range(1, 101))}
    _assert_indexes(document)


def test_bulk_add_rejects_duplicate_ids_without_partial_update():
    document = FocusDocument((_focus(1),))

    with pytest.raises(KeyError, match="focus id already exists"):
        document.extend((_focus(2), _focus(1)))

    assert list(document) == [1]


def test_move_updates_positions_without_full_rebuild():
    document = FocusDocument((_focus(1, x=0, y=0), _focus(2, x=1, y=1)))
    revision = document.revision

    assert document.move(1, 5, 5) is True

    assert document.revision == revision + 1
    assert document.occupied_positions == {(5, 5): {1}, (1, 1): {2}}
    assert document.validate_indexes()
    _assert_indexes(document)


def test_move_shifts_raw_and_relative_export_coords():
    """Issue #115: a canvas move must carry through to the extra-tree raw
    coordinates, not just the plain x/y used by the main-tree exporter."""
    document = FocusDocument((_focus(1, x=0, y=0), _focus(2, x=1, y=1)))
    root, child = document[1], document[2]
    root._raw_gx, root._raw_gy = 0, 0
    child._raw_gx, child._raw_gy = 1, 1
    child._rel_dx, child._rel_dy = 1, 1
    child.relative_position_id = root.name

    assert document.move(child.id, 4, -1)

    assert (child._raw_gx, child._raw_gy) == (4, -1)
    assert (child._rel_dx, child._rel_dy) == (4, -1)
    assert (root._raw_gx, root._raw_gy) == (0, 0)


def test_move_handles_partial_imported_coordinates():
    focus = _focus(1, x=1, y=2)
    focus._raw_gx, focus._raw_gy = 3, None
    focus._rel_dy = 4
    focus._build_gx, focus._build_gy = None, 5
    document = FocusDocument((focus,))

    assert document.move(1, 4, 1)
    assert (focus._raw_gx, focus._raw_gy) == (6, None)
    assert not hasattr(focus, "_rel_dx")
    assert focus._rel_dy == 3
    assert (focus._build_gx, focus._build_gy) == (None, 4)
    _assert_indexes(document)


def test_move_leaves_focuses_without_raw_coords_untouched():
    document = FocusDocument((_focus(1, x=0, y=0),))

    assert document.move(1, 5, 5)

    assert not hasattr(document[1], "_raw_gx")
    assert not hasattr(document[1], "_rel_dx")


def _placed(focus_id, anchor, *, x, y, name=None):
    """A focus at ``x``, ``y`` that its file gives as an offset to ``anchor``."""
    focus = _focus(focus_id, name=name, x=x, y=y)
    focus.relative_position_id = anchor.name
    focus._raw_gx = focus._rel_dx = focus._build_gx = x - anchor.x
    focus._raw_gy = focus._rel_dy = focus._build_gy = y - anchor.y
    return focus


def _offset(focus):
    """The offset of an imported focus, which three pairs of fields hold."""
    offset = focus._rel_dx, focus._rel_dy
    assert (focus._raw_gx, focus._raw_gy) == offset
    assert (focus._build_gx, focus._build_gy) == offset
    return offset


def test_move_changes_the_offsets_to_the_moved_focus():
    top = _focus(1, x=5, y=1)
    middle = _placed(2, top, x=6, y=2)
    low = _placed(3, middle, x=8, y=3)
    document = FocusDocument((top, middle, low))

    assert document.move(top.id, 7, 0)

    assert (middle.x, middle.y) == (6, 2)
    assert _offset(middle) == (-1, 2)
    assert _offset(low) == (2, 1)
    _assert_indexes(document)


def test_offsets_belong_to_the_first_focus_of_a_name():
    first = _focus(1, name="twice", x=5, y=1)
    second = _focus(2, name="twice", x=0, y=0)
    low = _placed(3, first, x=6, y=2)
    document = FocusDocument((first, second, low))

    assert document.move(second.id, 0, 9)
    assert _offset(low) == (1, 1)
    document.delete_many((second.id,))
    assert _offset(low) == (1, 1)

    assert document.move(first.id, 5, 0)
    assert _offset(low) == (1, 2)


def test_an_anchor_is_unclear_while_two_focuses_have_its_name():
    other, wrong = _focus(1, x=0, y=9), _focus(2, name="anchor")
    low = _placed(3, wrong, x=2, y=2)
    document = FocusDocument((other, wrong, low))

    other.name = "anchor"
    document.touch()
    assert document.with_anchored((other.id,)) == {other.id}
    assert document.move(other.id, 5, 5)
    other.name = "free"
    document.touch()

    assert (_offset(low), low.relative_position_id) == ((2, 2), "anchor")
    _assert_indexes(document)


def test_deleting_a_focus_that_took_the_name_of_an_anchor_changes_no_other():
    other, anchor = _focus(1, x=9), _focus(2, name="anchor")
    low = _placed(3, anchor, x=2, y=2)
    document = FocusDocument((other, anchor, low))
    other.name = "anchor"
    document.touch()

    document.delete_many((other.id,))

    assert (_offset(low), low.relative_position_id) == ((2, 2), "anchor")
    _assert_indexes(document)


def test_an_anchor_in_the_same_tree_goes_before_others():
    far = _focus(1, name="anchor", x=1, tree_idx=1)
    near = _focus(2, name="anchor", x=5, tree_idx=2)
    low = _placed(3, near, x=7, y=2)
    low.tree_idx = 2
    document = FocusDocument((far, near, low))

    assert document.move(far.id, 8, 0)
    assert _offset(low) == (2, 2)
    document.delete_many((far.id,))
    assert (_offset(low), low.relative_position_id) == ((2, 2), "anchor")
    assert document.move(near.id, 6, 0)
    assert _offset(low) == (1, 2)


def test_deleting_an_anchor_whose_own_one_is_unloaded_keeps_the_offsets():
    top = _focus(1, x=10, y=2, tree_idx=1)
    middle = _placed(2, top, x=11, y=3)
    low = _placed(3, middle, x=13, y=4)
    document = FocusDocument((top, middle, low))
    document.delete_many((top.id,), clean_references=False)  # unloads its tree

    document.delete_many((middle.id,))

    assert (_offset(low), low.relative_position_id) == ((3, 2), top.name)


def test_a_focus_placed_relative_to_itself_moves_once():
    loop = _focus(1, x=2, y=3)
    loop.relative_position_id = loop.name
    loop._raw_gx, loop._raw_gy = 2, 3
    document = FocusDocument((loop,))

    assert document.move(loop.id, 4, 4)
    assert (loop._raw_gx, loop._raw_gy) == (4, 4)
    assert document.with_anchored((loop.id,)) == {loop.id}

    loop.name = "renamed"
    document.touch()
    assert loop.relative_position_id == "renamed"
    _assert_indexes(document)


def test_touch_follows_a_rename():
    top = _focus(1)
    middle = _placed(2, top, x=1, y=1)
    low = _placed(3, middle, x=2, y=2)
    document = FocusDocument((top, middle, low))

    top.name, middle.name = "new_top", "new_middle"
    document.touch()

    assert middle.relative_position_id == "new_top"
    assert low.relative_position_id == "new_middle"
    _assert_indexes(document)


def test_touch_keeps_a_new_anchor():
    """A Code tab edit can change the anchor and its name's owner at once."""
    top, other = _focus(1), _focus(2)
    low = _placed(3, top, x=1, y=1)
    document = FocusDocument((top, other, low))

    top.name = "new_top"
    low.relative_position_id = other.name
    document.touch()

    assert low.relative_position_id == other.name
    _assert_indexes(document)


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (("same", "same", "free"), "same"),
        (("same", "taken", "taken"), "same"),
    ],
    ids=["the old name is still in use", "the new name is in use"],
)
def test_touch_leaves_an_ambiguous_anchor_alone(names, expected):
    first, second, new_name = names
    top, other = _focus(1, name=first), _focus(2, name=second)
    low = _placed(3, top, x=1, y=1)
    document = FocusDocument((top, other, low))

    top.name = new_name
    document.touch()

    assert low.relative_position_id == expected
    _assert_indexes(document)


@pytest.mark.parametrize(
    ("deleted", "anchor", "offset"),
    [
        ((3,), "focus_2", (3, 5)),
        ((3, 5), "focus_2", (3, 5)),
        ((2,), "focus_3", (2, 4)),
        ((2, 3), "focus_1", (4, 6)),
        ((1, 2, 3), "missing", (9, 8)),
    ],
)
def test_deleting_anchors_places_a_focus_relative_to_the_next_one(
    deleted, anchor, offset
):
    top = _focus(1, x=5, y=2)
    top.relative_position_id = "missing"
    top._relative_pending = True
    middle = _placed(2, top, x=6, y=3)
    low = _placed(3, middle, x=7, y=4)
    last = _placed(4, low, x=9, y=8)
    document = FocusDocument((top, middle, low, last, _focus(5)))

    document.delete_many(deleted)

    assert last.relative_position_id == anchor
    assert _offset(last) == offset
    assert (last.x, last.y) == (9, 8)
    _assert_indexes(document)


def test_deleting_the_topmost_anchor_makes_a_place_absolute():
    top = _focus(1, x=5, y=2)
    low = _placed(2, top, x=6, y=4)
    document = FocusDocument((top, low))

    document.delete_many((top.id,))

    assert low.relative_position_id is None
    assert _offset(low) == (6, 4)
    _assert_indexes(document)


def test_the_canvas_gives_the_place_of_an_anchor_that_was_not_imported():
    top, middle = _focus(1, x=5, y=2), _focus(2, x=6, y=4)
    middle.relative_position_id = top.name
    low = _placed(3, middle, x=8, y=7)
    document = FocusDocument((top, middle, low))

    document.delete_many((middle.id,))

    assert (_offset(low), low.relative_position_id) == ((3, 5), top.name)


def test_the_offsets_of_a_deleted_anchor_are_copied():
    top = _focus(1)
    top.offsets = [{"x": 1, "y": 2, "trigger": "has_war = yes"}]
    one, two = (_placed(number, top, x=number, y=1) for number in (2, 3))
    document = FocusDocument((top, one, two))

    document.delete_many((top.id,))

    assert one.offsets == two.offsets == top.offsets
    assert len({id(focus.offsets[0]) for focus in (top, one, two)}) == 3


def test_deleting_anchors_in_a_circle_ends():
    one, two = _focus(1), _focus(2, x=1)
    one.relative_position_id, two.relative_position_id = two.name, one.name
    low = _placed(3, one, x=4, y=4)
    document = FocusDocument((one, two, low))

    document.delete_many((one.id, two.id))

    assert list(document) == [low.id]
    _assert_indexes(document)


def test_unloading_a_tree_keeps_the_anchors_of_the_others():
    """Its focuses are gone from the canvas, not from the mod."""
    top = _focus(1, x=5, y=2, tree_idx=1)
    low = _placed(2, top, x=6, y=4)
    document = FocusDocument((top, low))

    document.delete_many((top.id,), clean_references=False)

    assert low.relative_position_id == top.name
    assert _offset(low) == (1, 2)
    _assert_indexes(document)


def test_with_anchored_adds_what_is_placed_relative_to_a_focus():
    top, other = _focus(1), _focus(2)
    middle = _placed(3, top, x=1, y=1)
    low = _placed(4, middle, x=2, y=2)
    document = FocusDocument((top, other, middle, low))

    assert document.with_anchored(()) == set()
    assert document.with_anchored((top.id,)) == {top.id, middle.id}
    assert document.with_anchored((other.id, middle.id)) == {2, 3, 4}
    assert document.with_anchored((low.id, 99)) == {low.id, 99}


def test_position_free_respects_except_id_and_occupants():
    document = FocusDocument((_focus(1, x=0, y=0), _focus(2, x=1, y=1)))

    assert document.position_free(2, 2) is True
    assert document.position_free(1, 1) is False
    assert document.position_free(1, 1, except_id=2) is True
    assert document.position_free(1, 1, except_id=1) is False
    assert document.move(1, 1, 1) is False
    assert document.move(1, 1, 1, allow_occupied=True) is True


def test_a_focus_can_stay_in_a_cell_that_it_shares():
    document = FocusDocument((_focus(1, x=1, y=1), _focus(2, x=1, y=1)))
    revision = document.content_revision

    assert document.move(1, 1, 1) is True

    assert document.content_revision == revision
    assert document.occupied_positions == {(1, 1): {1, 2}}


def test_rename_prefix_bumps_revision_so_cached_ui_refreshes():
    document = FocusDocument((_focus(1, name="OLD_a"), _focus(2, name="keep")))
    revision = document.revision

    renamed = document.rename_prefix("OLD_", "NEW_")

    assert renamed == 1
    assert document.revision == revision + 1
    assert document.first_by_name == {"NEW_a": 1, "keep": 2}


def test_rename_prefix_updates_exact_relative_anchors_and_preserves_indexes():
    root = _focus(1, name="OLD_root")
    child = _focus(2, name="child")
    grandchild = _focus(3, name="OTHER_grandchild")
    unrelated = _focus(4, name="OLDish_root")
    root.prereqs = [[2]]
    child.mutex = [3]
    child.relative_position_id = root.name
    grandchild.relative_position_id = child.name
    unrelated.relative_position_id = root.name
    document = FocusDocument((root, child, grandchild, unrelated))

    renamed = document.rename_prefix("OLD_", "NEW_")

    assert renamed == 1
    assert root.name == "NEW_root"
    assert child.relative_position_id == "NEW_root"
    assert grandchild.relative_position_id == "child"
    assert unrelated.name == "OLDish_root"
    assert unrelated.relative_position_id == "NEW_root"
    assert root.prereqs == [[2]]
    assert child.mutex == [3]
    assert document.find_by_name("NEW_root") is root
    assert document.find_by_name("OLD_root") is None
    _assert_indexes(document)


def test_randomized_mutations_match_reference_indexes():
    rng = random.Random(4815162342)
    document = FocusDocument()
    next_id = 1
    previous_revision = document.revision

    for _ in range(300):
        operation = rng.choice(("add", "move", "prereq", "mutex", "delete", "tree"))
        ids = list(document)
        if operation == "add" or not ids:
            focus = _focus(
                next_id,
                name=f"name_{rng.randrange(5)}",
                x=rng.randrange(8),
                y=rng.randrange(8),
                tree_idx=rng.randrange(3),
            )
            document.add(focus)
            next_id += 1
        elif operation == "move":
            document.move(
                rng.choice(ids), rng.randrange(8), rng.randrange(8), allow_occupied=True
            )
        elif operation == "prereq" and len(ids) > 1:
            child, parent = rng.sample(ids, 2)
            document.link_prerequisite(child, (parent,))
        elif operation == "mutex" and len(ids) > 1:
            left, right = rng.sample(ids, 2)
            document.link_mutex(left, right)
        elif operation == "delete":
            document.delete_many(
                rng.sample(ids, rng.randrange(1, min(3, len(ids)) + 1))
            )
        elif operation == "tree":
            document.set_tree(rng.choice(ids), rng.randrange(3))

        assert document.revision >= previous_revision
        previous_revision = document.revision
        _assert_indexes(document)


def _surviving_references(document, deleted):
    """What the old full-survivor scan left on each survivor."""
    expected = {}
    for focus_id, focus in document.items():
        if focus_id in deleted:
            continue
        groups = [[p for p in group if p not in deleted] for group in focus.prereqs]
        expected[focus_id] = (
            [group for group in groups if group],
            [other for other in focus.mutex if other not in deleted],
        )
    return expected


def _random_focus(rng, focus_id, pool):
    focus = _focus(
        focus_id,
        name=f"name_{rng.randrange(5)}",
        x=rng.randrange(6),
        y=rng.randrange(6),
        tree_idx=rng.randrange(3),
    )
    for _ in range(rng.randrange(3)):
        focus.prereqs.append([rng.choice(pool) for _ in range(rng.randrange(1, 3))])
    focus.mutex = [rng.choice(pool) for _ in range(rng.randrange(2))]
    focus.relative_position_id = rng.choice((None, f"name_{rng.randrange(7)}"))
    return focus


_RANDOM_OPERATIONS = (
    "add",
    "replace",
    "extend",
    "extend_replace",
    "move",
    "delete_clean",
    "delete_keep",
    "link_prerequisite",
    "unlink_prerequisite",
    "link_mutex",
    "unlink_mutex",
    "set_tree",
    "set_trees",
    "rename_touch",
)
_DANGLING_IDS = (9001, 9002)


@pytest.mark.parametrize("seed", [4815162342, 7, 1234567, 99991])
def test_randomized_mixed_operations_keep_indexes_exact(seed):
    rng = random.Random(seed)
    document = FocusDocument()
    next_id = 1
    previous_revision = document.revision

    for _ in range(400):
        ids = list(document)
        pool = [*ids, *_DANGLING_IDS]
        operation = rng.choice(_RANDOM_OPERATIONS)
        if len(ids) > 30:
            operation = "delete_clean"
        elif not ids:
            operation = "add"

        if operation == "add":
            document.add(_random_focus(rng, next_id, pool))
            next_id += 1
        elif operation == "replace":
            document.add(_random_focus(rng, rng.choice(ids), pool), replace=True)
        elif operation == "extend":
            batch = [
                _random_focus(rng, next_id + offset, pool)
                for offset in range(rng.randrange(1, 6))
            ]
            next_id += len(batch)
            document.extend(batch)
        elif operation == "extend_replace":
            reused = rng.sample(ids, rng.randrange(1, min(4, len(ids)) + 1))
            batch = [_random_focus(rng, focus_id, pool) for focus_id in reused]
            batch.append(_random_focus(rng, next_id, pool))
            next_id += 1
            document.extend(batch, replace=True)
        elif operation == "move":
            document.move(
                rng.choice(ids), rng.randrange(6), rng.randrange(6), allow_occupied=True
            )
        elif operation in ("delete_clean", "delete_keep"):
            victims = rng.sample(ids, rng.randrange(1, min(5, len(ids)) + 1))
            victims.append(rng.choice(pool))
            clean = operation == "delete_clean"
            existing = set(victims) & set(ids)
            expected = _surviving_references(document, existing)
            assert document.delete_many(victims, clean_references=clean) == existing
            if clean:
                assert {
                    focus_id: (focus.prereqs, focus.mutex)
                    for focus_id, focus in document.items()
                } == expected
        elif operation == "link_prerequisite":
            parents = rng.sample(pool, rng.randrange(1, 4))
            document.link_prerequisite(
                rng.choice(ids), parents, mode=rng.choice(("or", "and"))
            )
        elif operation == "unlink_prerequisite":
            child = document[rng.choice(ids)]
            if child.prereqs:
                document.unlink_prerequisite_group(
                    child.id, rng.randrange(len(child.prereqs))
                )
        elif operation == "link_mutex":
            document.link_mutex(rng.choice(ids), rng.choice(ids))
        elif operation == "unlink_mutex":
            document.unlink_mutex(rng.choice(ids), rng.choice(pool))
        elif operation == "set_tree":
            document.set_tree(rng.choice(ids), rng.randrange(4))
        elif operation == "set_trees":
            targets = rng.sample(ids, rng.randrange(1, min(5, len(ids)) + 1))
            document.set_trees({focus_id: rng.randrange(4) for focus_id in targets})
        else:
            document[rng.choice(ids)].name = f"name_{rng.randrange(7)}"
            document.touch()

        assert document.revision >= previous_revision
        previous_revision = document.revision
        assert document.id_set == frozenset(document)
        _assert_indexes(document)


def _bystanders(count=6):
    """Unrelated focuses so small deletes and adds take the patch path."""
    return [
        _focus(100 + index, name=f"bystander_{index}", x=100 + index, y=100)
        for index in range(count)
    ]


def test_names_keep_insertion_order_through_add_and_delete():
    document = FocusDocument(_bystanders())
    for focus_id in (30, 10, 20):
        document.add(_focus(focus_id, name="dup"))

    assert document.names["dup"] == (30, 10, 20)
    assert (document.first_by_name["dup"], document.last_by_name["dup"]) == (30, 20)

    document.delete_many((10,))
    assert document.names["dup"] == (30, 20)

    document.delete_many((30,))
    assert document.names["dup"] == (20,)
    assert (document.first_by_name["dup"], document.last_by_name["dup"]) == (20, 20)

    document.delete_many((20,))
    assert "dup" not in document.names
    assert "dup" not in document.first_by_name
    assert "dup" not in document.last_by_name


def test_replace_keeps_the_slot_in_the_name_tuple():
    document = FocusDocument(
        (_focus(10, name="dup"), _focus(20, name="dup"), _focus(30, name="dup"))
    )

    document.add(_focus(20, name="dup", x=4), replace=True)

    assert document.names["dup"] == (10, 20, 30)
    assert document.occupied_positions == {(0, 0): {10, 30}, (4, 0): {20}}
    _assert_indexes(document)


def test_replace_with_rename_into_shared_name_follows_dict_order():
    document = FocusDocument(
        (_focus(10, name="x"), _focus(20, name="y"), _focus(30, name="y"))
    )

    document.add(_focus(10, name="y"), replace=True)

    assert document.names == {"y": (10, 20, 30)}
    assert document.first_by_name == {"y": 10}
    assert document.last_by_name == {"y": 30}
    _assert_indexes(document)


def test_extend_replace_keeps_existing_slots_and_appends_new_ids():
    document = FocusDocument(
        (_focus(10, name="dup"), _focus(20, name="dup"), _focus(30, name="other"))
    )

    document.extend((_focus(40, name="dup"), _focus(10, name="dup", y=2)), replace=True)

    assert list(document) == [10, 20, 30, 40]
    assert document.names["dup"] == (10, 20, 40)
    _assert_indexes(document)


def test_arrange_puts_unknown_focuses_last():
    document = FocusDocument(_focus(index, name="same") for index in (1, 2, 3, 4))
    assert list(document.id_set) == [1, 2, 3, 4]

    document.arrange((3, 9, 1))

    assert list(document) == list(document.id_set) == [3, 1, 2, 4]
    assert document.by_name["same"] is document[3]
    _assert_indexes(document)


def test_deleting_the_last_occupant_leaves_no_empty_buckets():
    parent = _focus(1, x=1, tree_idx=1)
    child = _focus(2, x=2, tree_idx=2)
    child.prereqs = [[1]]
    child.mutex = [1]
    document = FocusDocument((parent, child, *_bystanders()))

    document.delete_many((2,))

    assert (2, 0) not in document.occupied_positions
    assert 2 not in document.tree_membership
    assert 1 not in document.reverse_prerequisites
    assert 1 not in document.reverse_mutex
    assert "focus_2" not in document.names
    _assert_indexes(document)


def test_unlink_prerequisite_group_keeps_parents_another_group_still_names():
    parent = _focus(1)
    child = _focus(2)
    child.prereqs = [[1], [1, 3]]
    document = FocusDocument((parent, child, _focus(3)))

    document.unlink_prerequisite_group(2, 0)
    assert document.reverse_prerequisites == {1: {2}, 3: {2}}

    document.unlink_prerequisite_group(2, 0)
    assert document.reverse_prerequisites == {}
    _assert_indexes(document)


def test_unlink_prerequisite_group_keeps_unresolved_or_group_alignment():
    child = _focus(2)
    child.prereqs = [[], [3]]
    child._unresolved_prereqs = [["MISSING_A"], ["MISSING_B"]]
    document = FocusDocument((child, _focus(3)))

    document.unlink_prerequisite_group(child.id, 0)

    assert child.prereqs == [[3]]
    assert child._unresolved_prereqs == [["MISSING_B"]]


def test_unlink_mutex_drops_emptied_buckets_even_for_a_missing_partner():
    left = _focus(1)
    right = _focus(2)
    document = FocusDocument((left, right))
    document.link_mutex(1, 2)
    left.mutex.append(77)
    document.touch()

    document.unlink_mutex(1, 2)
    assert document.reverse_mutex == {77: {1}}

    document.unlink_mutex(1, 77)
    assert document.reverse_mutex == {}
    _assert_indexes(document)


def test_set_tree_drops_the_emptied_tree_bucket():
    document = FocusDocument((_focus(1, tree_idx=1), _focus(2)))

    document.set_tree(1, 3)
    assert document.tree_membership == {3: {1}, 0: {2}}

    document.set_trees({1: 0, 2: 5})
    assert document.tree_membership == {0: {1}, 5: {2}}
    _assert_indexes(document)


def test_delete_many_cleans_references_through_the_reverse_indexes():
    root = _focus(1)
    other = _focus(2)
    gone = _focus(3)
    chained = _focus(4)
    chained.prereqs = [[1, 3], [3], [2]]
    chained.mutex = [3, 2]
    solo = _focus(5)
    solo.prereqs = [[3]]
    solo.mutex = [3]
    untouched = _focus(6)
    untouched.prereqs = [[1]]
    untouched.mutex = [2]
    untouched_prereqs, untouched_mutex = untouched.prereqs, untouched.mutex
    mutex_only = _focus(7)
    mutex_only.mutex = [2, 3]
    document = FocusDocument((root, other, gone, chained, solo, untouched, mutex_only))

    assert document.delete_many((3,)) == {3}

    assert chained.prereqs == [[1], [2]]
    assert chained.mutex == [2]
    assert (solo.prereqs, solo.mutex) == ([], [])
    assert mutex_only.mutex == [2]
    # Survivors that never named the deleted id are not rewritten.
    assert untouched.prereqs is untouched_prereqs
    assert untouched.mutex is untouched_mutex
    assert document.reverse_prerequisites == {1: {4, 6}, 2: {4}}
    assert document.reverse_mutex == {2: {4, 6, 7}}
    _assert_indexes(document)


def test_delete_many_without_cleanup_keeps_dangling_references_indexed():
    gone = _focus(3)
    gone.prereqs = [[1]]
    survivor = _focus(4)
    survivor.prereqs = [[3]]
    survivor.mutex = [3]
    document = FocusDocument((_focus(1), gone, survivor))

    document.delete_many((3,), clean_references=False)

    assert survivor.prereqs == [[3]]
    assert survivor.mutex == [3]
    assert document.reverse_prerequisites == {3: {4}}
    assert document.reverse_mutex == {3: {4}}
    _assert_indexes(document)


def test_incremental_operations_do_not_rebuild_indexes(monkeypatch):
    document = FocusDocument(_focus(index, x=index) for index in range(1, 201))
    builds = []
    real_build = document._build_indexes

    def counted_build():
        builds.append(1)
        return real_build()

    monkeypatch.setattr(document, "_build_indexes", counted_build)

    document.add(_focus(500, name="fresh", x=500))
    document.add(_focus(500, name="fresh", x=501), replace=True)
    document.extend((_focus(501, x=502), _focus(502, x=503)))
    document.link_prerequisite(1, (2, 3), mode="and")
    document.unlink_prerequisite_group(1, 0)
    document.link_mutex(4, 5)
    document.unlink_mutex(4, 5)
    document.set_tree(6, 2)
    document.set_trees({6: 0, 7: 1})
    document.move(8, 600, 0)
    document.delete_many((500,))
    document.delete_many((501, 502), clean_references=False)

    assert builds == []
    assert document.validate_indexes()
    builds.clear()

    document.touch()
    assert builds == [1]


def test_extend_replacing_with_renames_builds_once(monkeypatch):
    document = FocusDocument(_focus(index, x=index) for index in range(1, 201))
    builds = []
    real_build = document._build_indexes

    def counted_build():
        builds.append(1)
        return real_build()

    monkeypatch.setattr(document, "_build_indexes", counted_build)

    document.extend(
        (_focus(index, name=f"renamed_{index}", x=index) for index in range(1, 51)),
        replace=True,
    )

    assert builds == [1]
    assert document.validate_indexes()


def test_batches_as_large_as_the_document_take_the_full_build():
    document = FocusDocument((_focus(1), _focus(2)))

    document.extend((_focus(3, name="dup"), _focus(4, name="dup")))
    assert document.names["dup"] == (3, 4)
    _assert_indexes(document)

    document.delete_many((1, 2, 3))
    assert list(document) == [4]
    _assert_indexes(document)


def test_incremental_operations_tolerate_stale_indexes():
    first, second, third = _focus(1), _focus(2), _focus(3)
    document = FocusDocument((first, second, third))
    # Legacy direct edits leave the indexes stale until touch().
    first.name = "renamed"
    second.x = 9
    second.prereqs = [[1]]
    second.mutex = [3]
    third.tree_idx = 4
    document.reverse_prerequisites[3] = {99}
    document.reverse_mutex[2] = {98}

    document.link_prerequisite(3, (1,))
    document.unlink_prerequisite_group(2, 0)
    document.link_mutex(1, 2)
    document.unlink_mutex(1, 2)
    document.unlink_mutex(1, 2)
    document.set_tree(3, 0)
    document.add(_focus(1, name="again"), replace=True)
    document.add(_focus(4, name="renamed"))
    document.extend((_focus(5),))
    document.delete_many((3, 4))
    document.delete_many((2,), clean_references=False)

    document.touch()
    assert document.validate_indexes()


def test_a_stale_anchor_index_changes_no_other_focus():
    top = _focus(1)
    low = _placed(2, top, x=1, y=1)
    document = FocusDocument((top, low))
    document.anchored[top.name].add(99)
    document.first_by_name["gone"] = 98
    assert document.with_anchored((top.id,)) == {top.id, low.id}

    low.relative_position_id = "elsewhere"
    assert document.move(top.id, 5, 5)
    top.name = "renamed"
    document.touch()

    assert low.relative_position_id == "elsewhere"
    assert _offset(low) == (1, 1)
    _assert_indexes(document)


@pytest.mark.parametrize(
    ("mutate", "structural"),
    [
        (lambda doc: doc.add(_focus(9)), True),
        (lambda doc: doc.add(_focus(1, name="other"), replace=True), True),
        (lambda doc: doc.extend((_focus(9),)), True),
        (lambda doc: doc.delete_many((1,)), True),
        (lambda doc: doc.link_prerequisite(1, (2,)), False),
        (lambda doc: doc.unlink_prerequisite_group(2, 0), False),
        (lambda doc: doc.link_mutex(1, 2), False),
        (lambda doc: doc.unlink_mutex(1, 2), False),
        (lambda doc: doc.set_tree(1, 3), False),
        (lambda doc: doc.set_trees({1: 3, 2: 4}), False),
    ],
)
def test_mutations_bump_the_revision_once_and_id_set_only_when_structural(
    mutate, structural
):
    child = _focus(2)
    child.prereqs = [[1]]
    document = FocusDocument((_focus(1), child))
    revision = document.revision
    cached = document.id_set

    mutate(document)

    assert document.revision == revision + 1
    assert document.id_set == frozenset(document)
    assert (document.id_set is cached) is not structural
    assert document.validate_indexes()


def test_move_advances_geometry_and_content_but_not_structure():
    document = FocusDocument((_focus(1), _focus(2)))
    geometry = document.revision
    content = document.content_revision
    structure = document.structure_revision

    assert document.move(1, 9, 9)

    assert document.revision == geometry + 1
    assert document.content_revision == content + 1
    assert document.structure_revision == structure


@pytest.mark.parametrize(
    "mutate",
    [
        lambda doc: doc.add(_focus(3)),
        lambda doc: doc.delete_many((2,)),
        lambda doc: doc.set_tree(1, 3),
        lambda doc: doc.touch(),
        lambda doc: doc.mark_labels_changed(),
    ],
)
def test_structure_revision_advances_for_everything_but_a_move(mutate):
    document = FocusDocument((_focus(1), _focus(2)))
    structure = document.structure_revision
    content = document.content_revision

    mutate(document)

    assert document.structure_revision > structure
    assert document.content_revision > content


def _changed(value: Any) -> Any:
    """A different value of the same kind."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, dict):
        return {**value, "new": 1}
    if isinstance(value, list):
        return [*value, "new"]
    if isinstance(value, tuple):
        return (*value[:-1], value[-1] + 1)
    return "new" if isinstance(value, str) else 1


def _signature_cases() -> list[tuple[str, str]]:
    """Every field that is compared, which is every field that is saved."""
    own = {"focuses", "main_tree", "extra_trees"}
    tree = {"metadata", "focus_ids"}
    names = [
        ("workspace", f.name)
        for f in fields(EditorWorkspace)
        if f.compare and f.name not in own
    ]
    for owner in ("main_tree", "extra_tree"):
        names += [
            (owner, f.name)
            for f in fields(TreeDocument)
            if f.compare and f.name not in tree
        ]
        names += [(f"{owner}.metadata", f.name) for f in fields(TreeMetadata)]
    return names


@pytest.mark.parametrize(("owner", "name"), _signature_cases())
def test_the_signature_notices_a_change_of_every_saved_field(owner, name):
    workspace = EditorWorkspace(extra_trees=[TreeDocument(tree_type="shared")])
    target = {
        "workspace": workspace,
        "main_tree": workspace.main_tree,
        "main_tree.metadata": workspace.main_tree.metadata,
        "extra_tree": workspace.extra_trees[0],
        "extra_tree.metadata": workspace.extra_trees[0].metadata,
    }[owner]
    before = workspace.signature()
    assert workspace.signature() == before

    setattr(target, name, _changed(getattr(target, name)))

    assert workspace.signature() != before


def test_the_signature_notices_an_edit_inside_a_nested_value():
    workspace = EditorWorkspace()
    workspace.main_tree.tree_extras = {"shortcut": [{"name": "a"}]}
    before = workspace.signature()

    workspace.main_tree.tree_extras["shortcut"][0]["name"] = "b"

    assert workspace.signature() != before


def test_a_relative_destination_is_no_export_target(tmp_path):
    absolute = str(tmp_path / "tree.txt")
    assert TreeDocument(file_path=absolute).export_path == absolute
    assert TreeDocument(file_path="common/tree.txt").export_path == ""
