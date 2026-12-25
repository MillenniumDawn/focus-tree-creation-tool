"""Regression tests for guarded .txt imports (issues #169 and #424)."""

from pathlib import Path
from types import MethodType, SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest
from tree_fakes import WorkspaceApp, extra_tree, live_workspace

import hoi4cm.app as m
from hoi4cm.core.undo import UndoStack
from hoi4cm.editor.extra_tree_undo import ExtraTreeUndoHistory
from hoi4cm.focus_tree.loc import LocTarget
from hoi4cm.mod.index import ModIndex
from hoi4cm.models import Focus


def test_import_txt_cancel_stops_before_file_dialog(monkeypatch):
    app = SimpleNamespace(_confirm_discard=Mock(return_value=False))
    askopenfilename = Mock(side_effect=AssertionError("file dialog should not open"))
    monkeypatch.setattr(m.filedialog, "askopenfilename", askopenfilename)

    m.App._import_txt(cast(m.App, app))

    app._confirm_discard.assert_called_once_with(action="importing")
    askopenfilename.assert_not_called()


def test_explorer_import_cancel_preserves_draft_before_reading_path(monkeypatch):
    app = SimpleNamespace(_confirm_discard=Mock(return_value=False))
    reader = Mock(side_effect=AssertionError("cancelled import must not read files"))
    monkeypatch.setattr(m, "read_file_with_encoding", reader)
    m.App._import_txt(cast(m.App, app), path="existing_tree.txt")
    app._confirm_discard.assert_called_once_with(action="importing")
    reader.assert_not_called()


@pytest.mark.parametrize("from_explorer", [False, True])
def test_import_txt_pushes_undo_before_replacing_document(
    monkeypatch, tmp_path, from_explorer
):
    source = tmp_path / "tree.txt"
    source.write_text("focus_tree = { id = imported }")
    old_focus = Focus(id=1)
    old_focus.name = "existing_focus"
    new_focus = Focus(id=2)
    new_focus.name = "imported_focus"
    app = WorkspaceApp(
        live_workspace(
            [old_focus],
            tree_id="existing_tree",
            extra_trees=[extra_tree("existing_shared")],
        ),
        index=ModIndex(),
        _confirm_discard=Mock(return_value=True),
        _begin_document_generation=Mock(),
        _import_generation=0,
        _undo_stack=UndoStack(),
        _tree_undo_history=ExtraTreeUndoHistory(),
        cv=Mock(),
        _delete_focus_bundle=Mock(),
        _reset_canvas_bounds=Mock(),
        selected=None,
        _lines=set(),
        _grid_item=None,
        _grid_key=None,
        _grid_img=None,
        _invalidate_tree_badges=Mock(),
        _refresh_loaded_trees_panel=Mock(),
        _hide_form=Mock(),
        _clear_interaction_state=Mock(),
        _update_title=Mock(),
        _detect_and_apply_tag=Mock(),
        _refresh_tree_meta_panel=Mock(),
        _redraw=Mock(),
        _invalidate_focus_list_structure=Mock(),
        _fit_all=Mock(),
        _hint=Mock(),
        edit_loc_file="",
    )
    app._push_undo = lambda label="action", touched_ids=None, **kwargs: (
        m.App._push_undo(cast(m.App, app), label, touched_ids, **kwargs)
    )
    parsed = SimpleNamespace(
        tree_id="imported_tree",
        cfp_x=None,
        cfp_y=None,
        country_raw="",
        tree_extras={},
        had_wrapper=True,
        shared_refs=[],
        joint_refs=[],
        country_tag="",
        focuses_data=[],
    )
    calls: list[dict[str, Any]] = []

    def run_background(_app, work, on_done, **kwargs):
        calls.append(kwargs)
        on_done(work())

    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_kwargs: str(source))
    monkeypatch.setattr(m, "parse_focus_tree", lambda _raw, _path: parsed)
    monkeypatch.setattr(m, "build_focuses", lambda _parsed, _tree_idx: [new_focus])
    monkeypatch.setattr(m, "run_bg", run_background)
    monkeypatch.setattr(
        m,
        "progress_modal",
        lambda *_args, **_kwargs: SimpleNamespace(close=Mock()),
    )
    monkeypatch.setattr(m.messagebox, "showinfo", Mock())

    if from_explorer:
        monkeypatch.setattr(
            m.filedialog,
            "askopenfilename",
            Mock(side_effect=AssertionError("explorer path already chosen")),
        )
        m.App._import_txt(cast(m.App, app), path=str(source))
    else:
        m.App._import_txt(cast(m.App, app))

    assert calls and calls[0]["scope"] == "document"
    assert list(app.focuses.values()) == [new_focus]
    assert app.workspace.extra_trees == []

    result = app._undo_stack.undo(app.focuses, Focus.from_dict)

    assert result is not None
    assert result[0] == "import tree"
    assert list(app.focuses.values())[0].name == "existing_focus"
    assert list(app.focuses.values())[0].id == old_focus.id


_B_TREE = """focus_tree = {
\tid = NEW_tree
\tcountry = {
\t\tbase = 0
\t\tmodifier = {
\t\t\tadd = 100
\t\t\toriginal_tag = NEW
\t\t}
\t}
\tfocus = {
\t\tid = NEW_alpha
\t\tx = 0
\t\ty = 0
\t}
\tfocus = {
\t\tid = NEW_beta
\t\tx = 1
\t\ty = 0
\t}
}
"""


def _run_bg_sync(_app, work, on_done, **_kwargs):
    on_done(work())


def _a_to_b_app(tmp_path: Path, monkeypatch):
    """Headless App double with real undo plumbing over two mod files (A -> B).

    The mod root holds two distinct main-tree files: A (the current export
    destination) and B (about to be imported), plus each tree's loc file.
    """
    mod_root = tmp_path / "mod"
    a_path = mod_root / "common" / "national_focus" / "A.txt"
    b_path = mod_root / "common" / "national_focus" / "B.txt"
    old_loc = mod_root / "localisation" / "english" / "OLD_focus_l_english.yml"
    b_loc = mod_root / "localisation" / "english" / "NEW_focus_l_english.yml"
    for path in (a_path, b_path, old_loc, b_loc):
        path.parent.mkdir(parents=True, exist_ok=True)
    a_path.write_text("# tree A placeholder\n", encoding="utf-8")
    b_path.write_text(_B_TREE, encoding="utf-8")
    old_loc.write_text("l_english:\n", encoding="utf-8")
    b_loc.write_text("l_english:\n", encoding="utf-8")

    old_focus = Focus(id=1)
    old_focus.name = "OLD_focus"
    app = WorkspaceApp(
        live_workspace(
            [old_focus],
            tree_id="OLD_tree",
            country_tag="OLD",
            country_name="Oldland",
            country_raw="base = 5",
            focus_prefix="OLD_",
            cfp_x=300,
            cfp_y=400,
            shared_focuses=["OLD_shared"],
            joint_focuses=["OLD_joint"],
            file_path=str(a_path),
            tree_extras={"reset_on_civilwar": "yes"},
            had_wrapper=False,
            default_focus_prefix="OLD_",
        ),
        index=SimpleNamespace(loaded=True, root=str(mod_root)),
        app_config=SimpleNamespace(loc_language="english"),
        edit_loc_file=str(old_loc),
        _navigation_started=True,
        _navigation_source="original.txt",
        _confirm_discard=Mock(return_value=True),
        _begin_document_generation=Mock(),
        _import_generation=0,
        _undo_stack=UndoStack(),
        _tree_undo_history=ExtraTreeUndoHistory(),
        cv=Mock(),
        _delete_focus_bundle=Mock(),
        _reset_canvas_bounds=Mock(),
        selected=None,
        _lines=set(),
        _grid_item=None,
        _grid_key=None,
        _grid_img=None,
        _invalidate_tree_badges=Mock(),
        _refresh_loaded_trees_panel=Mock(),
        _hide_form=Mock(),
        _clear_interaction_state=Mock(),
        _update_title=Mock(),
        _last_project_path="projectA.json",
        _refresh_tree_meta_panel=Mock(),
        _redraw=Mock(),
        _invalidate_focus_list_structure=Mock(),
        _fit_all=Mock(),
        _populate=Mock(),
        _refresh_prereqs=Mock(),
        _refresh_mutex=Mock(),
        _refresh_effects=Mock(),
        _hint=Mock(),
        note_mod_file_written=Mock(),
    )
    app._push_undo = MethodType(m.App._push_undo, app)
    app._restore_extra_tree_state = MethodType(m.App._restore_extra_tree_state, app)
    app._detect_and_apply_tag = MethodType(m.App._detect_and_apply_tag, app)
    app._undo = MethodType(m.App._undo, app)
    app._redo = MethodType(m.App._redo, app)
    app._focus_gfx_export = MethodType(m.App._focus_gfx_export, app)
    app._make_main_export_plan = MethodType(m.App._make_main_export_plan, app)
    app._run_export_plans = MethodType(m.App._run_export_plans, app)
    app._apply_export_results = MethodType(m.App._apply_export_results, app)

    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_k: str(b_path))
    monkeypatch.setattr(m, "detect_loc_file", lambda *_a, **_k: str(b_loc))
    monkeypatch.setattr(m, "run_bg", _run_bg_sync)
    monkeypatch.setattr(
        m, "progress_modal", lambda *_a, **_k: SimpleNamespace(close=Mock())
    )
    monkeypatch.setattr(m, "make_progress", lambda *_a, **_k: lambda *_c: None)
    monkeypatch.setattr(m.messagebox, "showinfo", Mock())
    monkeypatch.setattr(m.messagebox, "showwarning", Mock())
    return app, a_path, b_path, old_loc, b_loc


def test_import_undo_restores_identity_and_export_destinations(tmp_path, monkeypatch):
    app, a_path, b_path, old_loc, b_loc = _a_to_b_app(tmp_path, monkeypatch)

    m.App._import_txt(cast(m.App, app))

    assert app.workspace.main_tree.file_path == str(b_path)
    assert app.edit_loc_file == str(b_loc)
    assert app.workspace.main_tree.metadata.tree_id == "NEW_tree"
    assert app.workspace.main_tree.metadata.country_tag == "NEW"
    assert app.workspace.default_focus_prefix == "NEW_"

    app._update_title.reset_mock()
    app._undo()

    assert app.workspace.main_tree.file_path == str(a_path)
    assert app.edit_loc_file == str(old_loc)
    assert app._navigation_source == "original.txt"
    assert app.workspace.main_tree.metadata.tree_id == "OLD_tree"
    assert app.workspace.main_tree.metadata.country_tag == "OLD"
    assert app.workspace.main_tree.metadata.country_name == "Oldland"
    assert app.workspace.main_tree.metadata.country_raw == "base = 5"
    assert app.workspace.main_tree.metadata.focus_prefix == "OLD_"
    assert app.workspace.default_focus_prefix == "OLD_"
    assert app.workspace.main_tree.metadata.cfp_x == 300
    assert app.workspace.main_tree.metadata.cfp_y == 400
    assert app._tree_fields.show.call_count == 2  # the import and its undo
    assert app.workspace.main_tree.had_wrapper is False
    assert app.workspace.main_tree.tree_extras == {"reset_on_civilwar": "yes"}
    assert app._last_project_path == "projectA.json"
    assert [focus.name for focus in app.focuses.values()] == ["OLD_focus"]
    assert app.workspace.main_tree.metadata.shared_focuses == ["OLD_shared"]
    assert app.workspace.main_tree.metadata.joint_focuses == ["OLD_joint"]
    assert app._update_title.called

    app._redo()

    assert app.workspace.main_tree.file_path == str(b_path)
    assert app._navigation_source == str(b_path)
    assert app.edit_loc_file == str(b_loc)
    assert app.workspace.main_tree.metadata.tree_id == "NEW_tree"
    assert app.workspace.main_tree.metadata.country_tag == "NEW"
    assert app.workspace.default_focus_prefix == "NEW_"
    assert app.workspace.main_tree.had_wrapper is True
    assert app._last_project_path is None
    assert [focus.name for focus in app.focuses.values()] == ["NEW_alpha", "NEW_beta"]


def test_export_after_import_undo_writes_restored_file_and_spares_import(
    tmp_path, monkeypatch
):
    app, a_path, b_path, _old_loc, _b_loc = _a_to_b_app(tmp_path, monkeypatch)
    b_before = b_path.read_bytes()

    m.App._import_txt(cast(m.App, app))
    app._undo()

    plan = app._make_main_export_plan(
        list(app.focuses.values()),
        dict(app.focuses),
        m.build_focus_name_lookup(app.focuses.values()),
        show_dialog=False,
    )
    assert plan is not None
    assert plan.focus_path == str(a_path)
    assert plan.loc_path == str(_old_loc)

    m.App._export(cast(m.App, app), show_dialog=False)

    a_text = a_path.read_text(encoding="utf-8")
    assert "OLD_tree" in a_text
    assert "OLD_focus" in a_text
    assert b_path.read_bytes() == b_before

    app._redo()

    plan = app._make_main_export_plan(
        list(app.focuses.values()),
        dict(app.focuses),
        m.build_focus_name_lookup(app.focuses.values()),
        show_dialog=False,
    )
    assert plan is not None
    assert plan.focus_path == str(b_path)
    assert plan.loc_path == str(_b_loc)


def test_import_without_loc_match_drops_previous_loc_target(tmp_path, monkeypatch):
    """Issue #474: B with no loc match must not export into A's loc file."""
    app, a_path, b_path, old_loc, b_loc = _a_to_b_app(tmp_path, monkeypatch)
    b_loc.unlink()
    monkeypatch.setattr(m, "detect_loc_file", lambda *_a, **_k: "")
    app.app_config = SimpleNamespace(
        loc_language="english", loc_target=LocTarget("english")
    )
    old_loc_before = old_loc.read_bytes()

    m.App._import_txt(cast(m.App, app))

    assert app.workspace.main_tree.file_path == str(b_path)
    assert app.edit_loc_file == ""
    plan = app._make_main_export_plan(
        list(app.focuses.values()),
        dict(app.focuses),
        m.build_focus_name_lookup(app.focuses.values()),
        show_dialog=False,
    )
    assert plan is not None
    assert plan.loc_path != str(old_loc)

    m.App._export(cast(m.App, app), show_dialog=False)

    assert old_loc.read_bytes() == old_loc_before
    assert "NEW_alpha" in Path(plan.loc_path).read_text(encoding="utf-8-sig")

    app._undo()
    assert app.workspace.main_tree.file_path == str(a_path)
    assert app.edit_loc_file == str(old_loc)

    app._redo()
    assert app.workspace.main_tree.file_path == str(b_path)
    assert app.edit_loc_file == ""
