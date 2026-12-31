"""Keyboard controls and dialog dismissal bindings."""

from __future__ import annotations

import tkinter as tk
from itertools import count
from types import SimpleNamespace

import pytest

import hoi4cm.app as m
from hoi4cm.core.undo import UndoStack
from hoi4cm.focus_tree.build import BuildContext, build_focuses
from hoi4cm.focus_tree.export import export_focus_tree
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.models import Focus, FocusDocument


class _Variable:
    def __init__(self, value):
        self.value = value

    def set(self, value):
        self.value = value


class _UndoRecorder:
    def __init__(self):
        self.actions = []

    def __call__(self, label, *, touched_ids):
        self.actions.append((label, set(touched_ids)))


class _NudgeHarness:
    _nudge_selection = m.App._nudge_selection

    def __init__(self, focuses, selected=None, multi_sel=()):
        self.focuses = FocusDocument(focuses)
        self.selected = selected
        self._multi_sel = set(multi_sel)
        self._undo_pushes = _UndoRecorder()
        self._redraws = 0
        self._hints = []
        self._fv_x = _Variable(str(selected.x) if selected else "")
        self._fv_y = _Variable(str(selected.y) if selected else "")
        self._fv_name = ""

    def focus_get(self):
        return None

    def _push_undo(self, label, touched_ids):
        self._undo_pushes(label, touched_ids=touched_ids)

    def _redraw(self):
        self._redraws += 1

    def _hint(self, message):
        self._hints.append(message)


class _KeybindHarness:
    _build_keybinds = m.App._build_keybinds

    def __init__(self):
        self.bindings = {}
        self.nudges = []
        self.tutorial_calls = []
        self._tutorial = SimpleNamespace(start=self._start_tutorial)

    def bind(self, sequence, callback):
        self.bindings[sequence] = callback

    def _start_tutorial(self, **kwargs):
        self.tutorial_calls.append(kwargs)

    def _nudge_selection(self, dx, dy):
        self.nudges.append((dx, dy))

    def __getattr__(self, _name):
        # Other key commands are lazy callbacks and need no behavior here.
        return lambda *_args, **_kwargs: None


def _focus(x, y):
    return Focus(id=next(_focus_ids), x=x, y=y)


_focus_ids = count(1)


def test_arrow_shortcuts_nudge_single_selected_focus_and_record_undo():
    focus = _focus(3, 4)
    app = _NudgeHarness([focus], selected=focus)

    app._nudge_selection(1, 0)

    assert (focus.x, focus.y) == (4, 4)
    assert app._undo_pushes.actions == [("nudge focus", {focus.id})]
    assert app._redraws == 1
    assert (app._fv_x.value, app._fv_y.value) == ("4", "4")


def test_a_nudge_keeps_the_decimals_of_a_position():
    focus = _focus(-4.4, -4.4)
    app = _NudgeHarness([focus], selected=focus)

    app._nudge_selection(1, 0)
    assert (focus.x, focus.y) == (-3.4, -4.4)
    app._nudge_selection(0, 1)

    assert (focus.x, focus.y) == (-3.4, -3.4)
    assert (app._fv_x.value, app._fv_y.value) == ("-3.4", "-3.4")


def test_nudge_preserves_other_staged_sidebar_values():
    focus = _focus(3, 4)
    app = _NudgeHarness([focus], selected=focus)
    app._fv_name = "typed but not applied"

    app._nudge_selection(1, 0)

    assert (app._fv_x.value, app._fv_y.value) == ("4", "4")
    assert app._fv_name == "typed but not applied"


def test_arrow_shortcuts_move_multiselection_as_a_group():
    left, right = _focus(1, 2), _focus(2, 2)
    app = _NudgeHarness([left, right], multi_sel=(left.id, right.id))

    app._nudge_selection(0, -1)

    assert (left.x, left.y) == (1, 1)
    assert (right.x, right.y) == (2, 1)
    assert app._undo_pushes.actions == [("nudge focuses", {left.id, right.id})]


@pytest.mark.parametrize(("dx", "dy"), [(1, 0), (0, -1)])
def test_group_nudge_preserves_relative_offsets_through_export_undo_redo(dx, dy):
    source = """
shared_focus = {
	id = TST_parent
	icon = GFX_goal_generic_political_pressure
	x = 10
	y = 20
}
shared_focus = {
	id = TST_child
	icon = GFX_goal_generic_political_pressure
	x = 1
	y = 2
	relative_position_id = TST_parent
}
"""
    imported = build_focuses(parse_focus_tree(source, "relative-tree.txt"), tree_idx=1)
    parent, child = imported[0], imported[1]
    assert parent.tree_idx == child.tree_idx == 1
    undo = UndoStack()
    app = _NudgeHarness(imported, multi_sel=(parent.id, child.id))
    app._push_undo = lambda label, touched_ids: undo.push(
        label, app.focuses, touched_ids=touched_ids
    )

    def export_and_reimport():
        current = list(app.focuses.values())
        exported = export_focus_tree(
            current,
            {
                "tree_id": "TST_focus_tree",
                "country_tag": "TST",
                "type": "shared",
                "had_wrapper": False,
                "shared_focuses": [],
                "joint_focuses": [],
            },
            focus_lookup=dict(app.focuses.items()),
        )
        return build_focuses(parse_focus_tree(exported, "nudged.txt"), tree_idx=1)

    def assert_coordinates_and_offsets(expected_parent, expected_child):
        current_parent = app.focuses[parent.id]
        current_child = app.focuses[child.id]
        assert (current_parent.x, current_parent.y) == expected_parent
        assert (current_child.x, current_child.y) == expected_child
        assert (current_parent._raw_gx, current_parent._raw_gy) == expected_parent
        assert (current_child._raw_gx, current_child._raw_gy) == (1, 2)
        assert (current_child._rel_dx, current_child._rel_dy) == (1, 2)
        roundtrip = export_and_reimport()
        assert [(focus.x, focus.y) for focus in roundtrip] == [
            expected_parent,
            expected_child,
        ]
        assert (roundtrip[0]._raw_gx, roundtrip[0]._raw_gy) == expected_parent
        assert (roundtrip[1]._raw_gx, roundtrip[1]._raw_gy) == (1, 2)
        assert (roundtrip[1]._rel_dx, roundtrip[1]._rel_dy) == (1, 2)

    app._nudge_selection(dx, dy)

    assert_coordinates_and_offsets((10 + dx, 20 + dy), (11 + dx, 22 + dy))

    undo.undo(app.focuses, Focus.from_dict)
    assert_coordinates_and_offsets((10, 20), (11, 22))
    undo.redo(app.focuses, Focus.from_dict)
    assert_coordinates_and_offsets((10 + dx, 20 + dy), (11 + dx, 22 + dy))


@pytest.mark.parametrize(("dx", "dy"), [(1, 0), (0, -1)])
def test_group_nudge_keeps_missing_import_metadata_absent_for_extra_export(dx, dy):
    parent = Focus(id=next(_focus_ids), x=10, y=20)
    parent.name = "TST_parent"
    parent.tree_idx = 1
    child = Focus(id=next(_focus_ids), x=11, y=22)
    child.name = "TST_child"
    child.tree_idx = 1
    child.relative_position_id = parent.name
    app = _NudgeHarness([parent, child], multi_sel=(parent.id, child.id))

    app._nudge_selection(dx, dy)

    moved_child = app.focuses[child.id]
    assert not hasattr(moved_child, "_raw_gx")
    assert not hasattr(moved_child, "_raw_gy")
    assert not hasattr(moved_child, "_rel_dx")
    assert not hasattr(moved_child, "_rel_dy")
    info = {
        "tree_id": "TST_focus_tree",
        "country_tag": "TST",
        "type": "shared",
        "had_wrapper": False,
        "shared_focuses": [],
        "joint_focuses": [],
    }
    exported = export_focus_tree(
        list(app.focuses.values()), info, focus_lookup=dict(app.focuses.items())
    )
    reimported = build_focuses(
        parse_focus_tree(exported, "project-created.txt"), tree_idx=1
    )
    assert [(focus.x, focus.y) for focus in reimported] == [
        (10 + dx, 20 + dy),
        (11 + dx, 22 + dy),
    ]
    assert (reimported[1]._rel_dx, reimported[1]._rel_dy) == (1, 2)


def test_group_nudge_preserves_pending_multihop_offsets():
    source = """focus_tree = { id = TST
        focus = { id = A x = 1 y = 0 relative_position_id = M }
        focus = { id = B x = 2 y = 0 relative_position_id = A }
    }"""
    imported = build_focuses(parse_focus_tree(source, "pending-tree.txt"), tree_idx=1)
    parent, child = imported
    assert (parent.x, child.x) == (1, 3)
    app = _NudgeHarness(imported, multi_sel=(parent.id, child.id))

    app._nudge_selection(1, 0)
    context = BuildContext(imported, reconcile=False)
    target = Focus(id=100, x=10, y=0)
    target.name = "M"
    context.add_focuses([target])

    assert (parent.x, child.x) == (12, 14)


def test_arrow_shortcuts_do_nothing_if_the_move_hits_an_unselected_focus():
    focus, blocker = _focus(1, 2), _focus(2, 2)
    app = _NudgeHarness([focus, blocker], selected=focus)

    app._nudge_selection(1, 0)

    assert (focus.x, focus.y) == (1, 2)
    assert app._undo_pushes.actions == []
    assert app._redraws == 0


def test_arrow_shortcuts_leave_listbox_navigation_alone():
    focus = _focus(1, 2)
    app = _NudgeHarness([focus], selected=focus)
    app.focus_get = lambda: tk.Listbox.__new__(tk.Listbox)

    app._nudge_selection(0, 1)

    assert (focus.x, focus.y) == (1, 2)
    assert app._undo_pushes.actions == []
    assert app._redraws == 0


def test_keybindings_include_arrows_and_f1_tutorial_shortcut():
    app = _KeybindHarness()
    app._build_keybinds()

    event = SimpleNamespace(widget=object())
    app.bindings["<Left>"](event)
    app.bindings["<Right>"](event)
    app.bindings["<Up>"](event)
    app.bindings["<Down>"](event)
    app.bindings["<F1>"](event)

    assert app.nudges == [(-1, 0), (1, 0), (0, -1), (0, 1)]
    assert app.tutorial_calls == [{"manual": True}]
