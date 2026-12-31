"""Undo coverage for loading and unloading extra focus trees."""

from threading import Event
from types import MethodType, SimpleNamespace
from typing import cast
from unittest.mock import Mock

from tree_fakes import WorkspaceApp, extra_tree, live_workspace

import hoi4cm.app as m
from hoi4cm.core.undo import UndoStack
from hoi4cm.editor.extra_tree_undo import ExtraTreeUndoHistory
from hoi4cm.mod.index import ModIndex
from hoi4cm.models import Baseline, Focus, KnownFile


def _app(focuses=()):
    app = WorkspaceApp(
        live_workspace(focuses),
        index=ModIndex(),
        _undo_stack=UndoStack(),
        _tree_undo_history=ExtraTreeUndoHistory(),
        selected=None,
        zoom=1,
        offset=[0, 0],
        _lines=[],
        _lines_used=0,
        cv=Mock(),
        _delete_focus_bundle=Mock(),
        _invalidate_tree_badges=Mock(),
        _refresh_tree_meta_panel=Mock(),
        _redraw=Mock(),
        _invalidate_focus_list_structure=Mock(),
        _hide_form=Mock(),
        _clear_interaction_state=Mock(),
        _hint=Mock(),
        _fit_all=Mock(),
        _begin_document_generation=Mock(),
        _autosave=Mock(),
    )
    app._adopt_focuses = MethodType(m.App._adopt_focuses, app)
    app._push_undo = MethodType(m.App._push_undo, app)
    app._restore_extra_tree_state = MethodType(m.App._restore_extra_tree_state, app)
    app._undo = MethodType(m.App._undo, app)
    app._redo = MethodType(m.App._redo, app)
    return app


def test_unload_extra_tree_prompts_and_undo_restores_canvas(monkeypatch):
    focus = Focus(id=1)
    focus.tree_idx = 1
    app = _app([focus])
    app.workspace.extra_trees = [extra_tree("shared_tree")]
    app.workspace.main_tree.metadata.shared_focuses = ["USoE001"]
    confirm = Mock(return_value=True)
    monkeypatch.setattr(m.messagebox, "askyesno", confirm)

    m.App._unload_extra_tree(cast(m.App, app), 1)

    confirm.assert_called_once()
    assert "shared_tree" in confirm.call_args.args[1]
    assert not app.focuses
    assert len(app._undo_stack) == 1

    app._undo()

    assert focus.id in app.focuses
    assert app.focuses[focus.id].tree_idx == 1
    assert app.workspace.extra_trees[0].metadata.tree_id == "shared_tree"
    assert app.workspace.main_tree.metadata.shared_focuses == ["USoE001"]
    assert app._redraw.call_count == 2  # unload and undo each redraw the canvas

    app._redo()

    assert not app.focuses
    assert app.workspace.extra_trees == []
    assert app.workspace.main_tree.metadata.shared_focuses == [
        "USoE001"
    ], "the main tree keeps its refs"


def test_a_copy_belongs_to_the_tree_of_its_original(monkeypatch):
    focuses = [Focus(id=number) for number in (1, 2, 3)]
    for focus in focuses:
        focus.tree_idx = focus.id - 1
    app = _app(focuses)
    app.workspace.extra_trees = [extra_tree("first"), extra_tree("second")]
    app._redraw_now, app._select = Mock(), Mock()
    confirm = Mock(return_value=True)
    monkeypatch.setattr(m.messagebox, "askyesno", confirm)

    def trees() -> list[set[int]]:
        return [app.focuses.ids_in_tree(number) for number in range(3)]

    app.selected = focuses[1]
    m.App._duplicate_focus(cast(m.App, app))
    assert trees() == [{1}, {2, 4}, {3}]

    m.App._unload_extra_tree(cast(m.App, app), 1)
    assert "its 2 focus(es)" in confirm.call_args.args[1]
    assert trees() == [{1}, {3}, set()]
    app._undo()
    assert trees() == [{1}, {2, 4}, {3}]
    app._undo()
    assert trees() == [{1}, {2}, {3}]
    app._redo()
    app._redo()
    assert trees() == [{1}, {3}, set()]


def test_unload_extra_tree_cancel_does_not_change_state_or_push_undo(monkeypatch):
    focus = Focus(id=1)
    focus.tree_idx = 1
    app = _app([focus])
    app.workspace.extra_trees = [extra_tree("shared_tree")]
    monkeypatch.setattr(m.messagebox, "askyesno", Mock(return_value=False))

    m.App._unload_extra_tree(cast(m.App, app), 1)

    assert app.focuses[focus.id] is focus
    assert len(app._undo_stack) == 0
    assert app.workspace.extra_trees[0].metadata.tree_id == "shared_tree"


def test_clear_all_undo_restores_extra_tree_registry_and_focuses(monkeypatch):
    focus = Focus(id=1)
    focus.tree_idx = 1
    app = _app([focus])
    app.workspace.extra_trees = [extra_tree("shared_tree")]
    app.workspace.main_tree.metadata.shared_focuses = ["shared_tree"]
    app._focus_bundles = {}
    app._reclaim_focus_bundles = MethodType(m.App._reclaim_focus_bundles, app)
    app._reset_canvas_bounds = Mock()
    app._draw_grid = Mock()
    monkeypatch.setattr(m.messagebox, "askyesno", Mock(return_value=True))

    m.App._clear_all(cast(m.App, app))
    assert not app.focuses
    assert app.workspace.extra_trees == []
    assert app.workspace.main_tree.metadata.shared_focuses == []

    app._undo()

    assert focus.id in app.focuses
    assert app.focuses[focus.id].tree_idx == 1
    assert app.workspace.extra_trees[0].metadata.tree_id == "shared_tree"
    assert app.focuses.ids_in_tree(1) == {focus.id}
    assert app.workspace.main_tree.metadata.shared_focuses == ["shared_tree"]


def test_extra_tree_actions_do_not_roll_back_identity_or_destinations(monkeypatch):
    """An extra-tree undo restores the registry only (issue #424 guard)."""
    focus = Focus(id=1)
    focus.tree_idx = 1
    app = _app([focus])
    app.workspace.extra_trees = [extra_tree("shared_tree")]
    app.workspace.main_tree.metadata.shared_focuses = ["shared_tree"]
    monkeypatch.setattr(m.messagebox, "askyesno", Mock(return_value=True))

    m.App._unload_extra_tree(cast(m.App, app), 1)
    # Untracked edits made after the action must survive its undo.
    app.workspace.main_tree.file_path = "common/national_focus/C.txt"
    app.edit_loc_file = "localisation/english/C_l_english.yml"
    app.workspace.default_focus_prefix = "C_"

    app._undo()

    assert app.workspace.main_tree.file_path == "common/national_focus/C.txt"
    assert app.edit_loc_file == "localisation/english/C_l_english.yml"
    assert app.workspace.default_focus_prefix == "C_"
    assert app.workspace.extra_trees[0].metadata.tree_id == "shared_tree"
    assert app.workspace.main_tree.metadata.shared_focuses == ["shared_tree"]


def test_unload_first_of_two_restores_save_all_tree_assignments(monkeypatch):
    shared_focus = Focus(id=1)
    shared_focus.tree_idx = 1
    joint_focus = Focus(id=2)
    joint_focus.tree_idx = 2
    app = _app([shared_focus, joint_focus])
    app.workspace.extra_trees = [
        extra_tree(
            "shared_tree",
            file_path="shared.txt",
            shared_focuses=["SHARED_ref"],
        ),
        extra_tree(
            "joint_tree",
            "joint",
            file_path="joint.txt",
            joint_focuses=["JOINT_ref"],
        ),
    ]
    app.workspace.main_tree.metadata.shared_focuses = ["SHARED_ref"]
    app.workspace.main_tree.metadata.joint_focuses = ["JOINT_ref"]
    monkeypatch.setattr(m.messagebox, "askyesno", Mock(return_value=True))
    m.App._unload_extra_tree(cast(m.App, app), 1)

    assert app.workspace.extra_trees[0].metadata.tree_id == "joint_tree"
    assert app.focuses[joint_focus.id].tree_idx == 1
    app._undo()

    assert [tree.file_path for tree in app.workspace.extra_trees] == [
        "shared.txt",
        "joint.txt",
    ]
    assert app.focuses[shared_focus.id].tree_idx == 1
    assert app.focuses[joint_focus.id].tree_idx == 2
    assert app.workspace.main_tree.metadata.shared_focuses == ["SHARED_ref"]
    assert app.workspace.main_tree.metadata.joint_focuses == ["JOINT_ref"]

    def save_all_plans():
        plans = []
        app._autosave()
        app._make_main_export_plan = lambda *_a, **_k: None

        def make_extra_plan(tree_idx, tree_focuses, *_args, **_kwargs):
            plans.append(
                (
                    app.workspace.extra_trees[tree_idx - 1].file_path,
                    {focus.id for focus in tree_focuses},
                )
            )
            return (app.workspace.extra_trees[tree_idx - 1].file_path,)

        app._make_extra_export_plan = make_extra_plan
        app._run_export_plans = lambda *_a, **_k: None
        m.App._save_all_trees(cast(m.App, app))
        return plans

    assert save_all_plans() == [
        ("shared.txt", {shared_focus.id}),
        ("joint.txt", {joint_focus.id}),
    ]

    app._redo()
    assert len(app.workspace.extra_trees) == 1
    assert app.workspace.extra_trees[0].file_path == "joint.txt"
    assert app.focuses[joint_focus.id].tree_idx == 1


def test_extra_tree_metadata_history_tracks_unsaved_changes(monkeypatch):
    focus = Focus(id=1)
    focus.tree_idx = 1
    app = _app([focus])
    app.workspace.extra_trees = [extra_tree("shared_tree", file_path="shared.txt")]
    app.workspace.main_tree.metadata.shared_focuses = ["shared_tree"]
    baseline = app.workspace.signature()
    monkeypatch.setattr(m.messagebox, "askyesno", Mock(return_value=True))

    m.App._unload_extra_tree(cast(m.App, app), 1)

    assert app.workspace.signature() != baseline
    app._undo()
    assert app.workspace.signature() == baseline
    app._redo()
    assert app.workspace.signature() != baseline


def test_sidecar_stays_aligned_across_eviction_clear_and_redo_branch():
    app = _app()
    app._undo_stack = UndoStack(maxlen=2)
    app._tree_undo_history = ExtraTreeUndoHistory(maxlen=2)
    app._push_undo("load tree", touched_ids=(), tree_state=True)
    app.workspace.extra_trees.append(extra_tree("tree"))
    app._push_undo("ordinary edit", touched_ids=())
    app._push_undo("another edit", touched_ids=())

    assert app._tree_undo_history.is_aligned(len(app._undo_stack))
    assert len(app._undo_stack) == 2

    app._undo()
    app._push_undo("new branch", touched_ids=())
    app._redo()

    assert app._hint.call_args.args == ("Nothing to redo.",)
    assert app.workspace.extra_trees[0].metadata.tree_id == "tree"
    assert app._tree_undo_history.is_aligned(len(app._undo_stack))


def test_what_is_typed_in_tree_settings_is_a_step_of_its_own():
    app = _app()
    app.edit_loc_file, app._update_title = "", Mock()
    metadata = app.workspace.main_tree.metadata
    app._push_undo("import tree", document_state=True)
    app.focuses.add(app.focuses.new_focus())
    metadata.tree_id = "IMPORTED"
    for tree_id in ("IMPORTED_", "IMPORTED_2"):
        app._push_undo("edit tree settings", (), "tree_id", tree_fields=True)
        metadata.tree_id = tree_id
    for x, y in ((None, 4), (None, 40)):
        app._push_undo("edit tree settings", (), "cfp_y", tree_fields=True)
        metadata.cfp_x, metadata.cfp_y = x, y
    app.workspace.extra_trees.append(extra_tree("loaded since"))
    assert len(app._undo_stack) == len(app._tree_undo_history) == 3

    def settings() -> tuple[str, int | None]:
        main = app.workspace.main_tree.metadata
        return main.tree_id, main.cfp_y

    app._undo()
    assert settings() == ("IMPORTED_2", None)
    app.edit_loc_file = "chosen since"
    app._redo()
    assert (*settings(), app.edit_loc_file) == ("IMPORTED_2", 40, "chosen since")
    app._undo()
    app._undo()
    assert settings() == ("IMPORTED", None)
    assert len(app.focuses) == len(app.workspace.extra_trees) == 1
    app._undo()
    assert settings()[0] != "IMPORTED"
    assert not app.focuses
    for _ in range(3):
        app._redo()
    assert settings() == ("IMPORTED_2", 40)
    assert app._tree_fields.show.call_count == 8


def _load_for_history(app):
    app._push_undo("load tree", touched_ids=(), tree_state=True)
    focus = app.focuses.new_focus()
    focus.tree_idx = 1
    app.focuses.add(focus)
    app.workspace.extra_trees.append(extra_tree("tree"))
    app.workspace.main_tree.metadata.shared_focuses.append("tree")
    return focus


def test_tree_history_coalesces_typing_with_focus_entries():
    app = _app()
    focus = _load_for_history(app)
    before = focus.cost
    for _ in range(3):
        app._push_undo("typing", (focus.id,), run=(focus.id, "cost"))
        focus.cost += 1

    assert len(app._undo_stack) == len(app._tree_undo_history) == 2
    app._undo()
    assert app.focuses[focus.id].cost == before
    assert app.focuses.ids_in_tree(1) == {focus.id}
    app._undo()
    assert not app.focuses
    assert not app.workspace.extra_trees
    app._redo()
    app._redo()
    assert app.focuses[focus.id].cost == before + 3
    assert app.focuses.ids_in_tree(1) == {focus.id}


def test_code_records_keep_tree_history_and_no_op_redo_aligned(monkeypatch):
    app = _app()
    focus = _load_for_history(app)
    before = focus.cost
    monkeypatch.setattr(
        m, "apply_focus_code", lambda f, *_a, **_k: setattr(f, "cost", 7)
    )
    assert m.App._apply_focus_code(cast(m.App, app), focus, "changed") is True
    assert len(app._undo_stack) == len(app._tree_undo_history) == 2
    app._undo()
    assert app.focuses[focus.id].cost == before

    monkeypatch.setattr(m, "apply_focus_code", lambda *_a, **_k: None)
    assert (
        m.App._apply_focus_code(cast(m.App, app), app.focuses[focus.id], "no-op")
        is True
    )
    assert len(app._undo_stack) == len(app._tree_undo_history) == 1
    app._redo()
    assert app.focuses[focus.id].cost == 7
    app._undo()
    app._undo()
    assert not app.focuses
    assert not app.workspace.extra_trees
    app._redo()
    app._redo()
    assert app.focuses[focus.id].cost == 7
    assert app.workspace.main_tree.metadata.shared_focuses == ["tree"]


def test_partial_code_error_commits_metadata_marker(monkeypatch):
    app = _app()
    focus = _load_for_history(app)
    before = focus.cost

    def partial_edit(f, *_args, **_kwargs):
        f.cost = 7
        raise ValueError("partial parse")

    errors = Mock()
    monkeypatch.setattr(m, "apply_focus_code", partial_edit)
    monkeypatch.setattr(m, "report_error", errors)
    assert m.App._apply_focus_code(cast(m.App, app), focus, "changed") is False
    errors.assert_called_once()
    assert len(app._undo_stack) == len(app._tree_undo_history) == 2
    app._undo()
    assert app.focuses[focus.id].cost == before
    app._undo()
    assert not app.workspace.extra_trees
    assert not app.focuses


def test_code_commit_at_capacity_keeps_retained_tree_snapshot(monkeypatch):
    app = _app()
    app._undo_stack = UndoStack(maxlen=2)
    app._tree_undo_history = ExtraTreeUndoHistory(maxlen=2)
    app._push_undo("evicted", ())
    focus = _load_for_history(app)
    monkeypatch.setattr(
        m, "apply_focus_code", lambda f, *_a, **_k: setattr(f, "cost", 7)
    )
    assert m.App._apply_focus_code(cast(m.App, app), focus, "changed") is True
    assert len(app._undo_stack) == len(app._tree_undo_history) == 2
    app._undo()
    app._undo()
    assert not app.focuses
    assert not app.workspace.extra_trees
    app._redo()
    app._redo()
    assert app.focuses[focus.id].cost == 7
    assert app.focuses.ids_in_tree(1) == {focus.id}


def test_direct_tree_adoption_preserves_earlier_redo_and_allocator():
    focus = Focus(id=1)
    app = _app([focus])
    before = focus.cost
    app._push_undo("edit", (focus.id,))
    focus.cost = 7
    app._undo()
    parsed = SimpleNamespace(
        tree_id="tree",
        cfp_x=None,
        cfp_y=None,
        shared_refs=[],
        joint_refs=[],
        country_tag="",
        country_raw="",
        tree_extras={},
        had_wrapper=True,
        focuses_data=[],
    )
    imported = app.focuses.new_focus()
    imported.tree_idx = 1
    m.App._install_extra_tree(
        cast(m.App, app), parsed, [imported], "tree.txt", "shared", Baseline()
    )

    app._redo()
    assert app.focuses[focus.id].cost == 7
    assert imported.id in app.focuses
    assert app.focuses.ids_in_tree(1) == {imported.id}
    app._undo()
    assert app.focuses[focus.id].cost == before
    assert imported.id in app.focuses
    assert app.focuses.new_focus().id == imported.id + 1


def test_sidecar_discards_stale_history_after_undo_stack_clear():
    app = _app()
    app._push_undo("load tree", touched_ids=(), tree_state=True)
    app.workspace.extra_trees.append(extra_tree("tree"))
    app._undo_stack.clear()

    app._push_undo("new document action", touched_ids=())
    app._undo()

    assert app.workspace.extra_trees[0].metadata.tree_id == "tree"
    assert app._tree_undo_history.is_aligned(len(app._undo_stack))


def test_sidecar_label_guard_ignores_untracked_stack_entries():
    app = _app()
    app._push_undo("load tree", touched_ids=(), tree_state=True)
    app.workspace.extra_trees.append(extra_tree("tree"))
    app._undo_stack.clear()
    app._undo_stack.push("untracked test entry", app.focuses, touched_ids=())

    app._undo()

    assert app.workspace.extra_trees[0].metadata.tree_id == "tree"
    assert len(app._tree_undo_history) == 0


def test_batch_load_is_one_undo_redo_action(monkeypatch, tmp_path):
    class Widget:
        def __init__(self, *args, **kwargs):
            self.command = kwargs.get("command")

        def __getattr__(self, _name):
            return lambda *args, **kwargs: None

    class Variable:
        def __init__(self, value: str | bool = "") -> None:
            self.value = value

        def get(self):
            return self.value

    buttons = []

    def button(*args, **kwargs):
        widget = Widget(*args, **kwargs)
        buttons.append(widget)
        return widget

    for name in ("Toplevel", "Label", "Frame"):
        monkeypatch.setattr(m.tk, name, Widget)
    monkeypatch.setattr(m.tk, "Button", button)
    monkeypatch.setattr(m.tk, "BooleanVar", lambda value=False: Variable(value))
    monkeypatch.setattr(m.tk, "StringVar", lambda value="": Variable(value))
    monkeypatch.setattr(m, "VirtualChecklist", Widget)
    monkeypatch.setattr(m, "setup_dialog", lambda *_a, **_k: None)
    loadable_calls = []

    def is_loadable(item):
        loadable_calls.append((item.key, item.checked.get(), item.type_var.get()))
        return True

    monkeypatch.setattr(
        m,
        "is_loadable",
        is_loadable,
    )
    monkeypatch.setattr(m.filedialog, "askdirectory", lambda **_kwargs: str(tmp_path))
    monkeypatch.setattr(
        m.os,
        "walk",
        lambda _path: [(str(tmp_path), [], ["shared.txt", "joint.txt"])],
    )
    monkeypatch.setattr(m.messagebox, "showinfo", Mock())
    monkeypatch.setattr(m.messagebox, "showwarning", Mock())

    shared_focus = Focus(id=1, x=10, y=0)
    joint_focus = Focus(id=2)
    shared_focus.name = "TARGET"
    shared_focus.tree_idx = 1
    joint_focus.tree_idx = 2
    pending = Focus(id=50, x=1, y=0)
    pending.name = "PENDING"
    pending.relative_position_id = "TARGET"
    pending.prereqs = [[]]
    pending._unresolved_prereqs = [["TARGET"]]
    pending._unresolved_mutex = ["TARGET"]
    pending._relative_pending = True
    pending._build_gx = 1
    pending._build_gy = 0

    def parsed(tree_id):
        return SimpleNamespace(
            tree_id=tree_id,
            cfp_x=None,
            cfp_y=None,
            shared_refs=[],
            joint_refs=[],
            country_tag="",
            country_raw="",
            tree_extras={},
            had_wrapper=True,
            focuses_data=[],
        )

    payload = (
        [
            {
                "path": "shared.txt",
                "ok": True,
                "type": "shared",
                "parsed": parsed("shared_tree"),
                "new_focuses": [shared_focus],
                "baseline": Baseline([KnownFile("shared.txt", "")]),
                "unmatched_brace": "",
            },
            {
                "path": "joint.txt",
                "ok": True,
                "type": "joint",
                "parsed": parsed("joint_tree"),
                "new_focuses": [joint_focus],
                "baseline": Baseline([KnownFile("joint.txt", "")]),
                "unmatched_brace": "",
            },
        ],
        False,
    )
    monkeypatch.setattr(m, "make_progress", lambda *_a, **_k: lambda *_a, **_k: None)
    monkeypatch.setattr(
        m,
        "progress_modal",
        lambda *_a, **_k: SimpleNamespace(
            cancelled=Event(),
            close=lambda: None,
            set_text=lambda *_a: None,
            set_fraction=lambda *_a: None,
        ),
    )
    monkeypatch.setattr(m, "run_bg", lambda _app, work, done, **_k: done(work()))

    app = _app([pending])
    app._batch_load_trees_worker = lambda *_a, **_k: payload

    m.App._load_all_trees(cast(m.App, app))
    buttons[-2].command()

    assert loadable_calls
    assert len(app.focuses) == 3
    assert len(app.workspace.extra_trees) == 2
    assert (app.focuses[pending.id].x, app.focuses[pending.id].y) == (11, 0)
    assert app.focuses[pending.id].prereqs == [[shared_focus.id]]
    assert app.focuses[pending.id].mutex == [shared_focus.id]
    assert app.focuses.reverse_prerequisites == {shared_focus.id: {pending.id}}
    assert app.focuses.reverse_mutex == {shared_focus.id: {pending.id}}
    assert len(app._undo_stack) == 1
    app._undo()
    assert list(app.focuses) == [pending.id]
    assert (app.focuses[pending.id].x, app.focuses[pending.id].y) == (1, 0)
    assert app.focuses[pending.id].prereqs == [[]]
    assert app.focuses[pending.id]._unresolved_prereqs == [["TARGET"]]
    assert app.focuses.reverse_prerequisites == {}
    assert app.focuses.reverse_mutex == {}
    assert app.workspace.extra_trees == []
    app._redo()
    assert len(app.focuses) == 3
    assert [tree.baseline.known[0].path for tree in app.workspace.extra_trees] == [
        "shared.txt",
        "joint.txt",
    ]
    assert (app.focuses[pending.id].x, app.focuses[pending.id].y) == (11, 0)
    assert app.focuses.reverse_prerequisites == {shared_focus.id: {pending.id}}
    assert [tree.metadata.tree_id for tree in app.workspace.extra_trees] == [
        "shared_tree",
        "joint_tree",
    ]
