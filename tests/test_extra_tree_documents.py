"""Loaded shared and joint trees keep their script through save, rename and export."""

from dataclasses import replace
from typing import Any, cast

import pytest
from test_project_destinations import _app, _encode

import hoi4cm.app as m
from hoi4cm.editor.project_codec import decode_project
from hoi4cm.focus_tree import build_focuses, build_tree_document, parse_focus_tree
from hoi4cm.focus_tree.export_plan import render_export_plan
from hoi4cm.focus_tree.rename import Renames
from hoi4cm.ui.rename_everywhere import rename_loaded_trees

_SHARED = """focus_tree = {
	id = TST_shared
	country = {
		factor = 0
		modifier = {
			add = 10
			has_completed_focus = TST_old
		}
	}
	initial_show_position = { focus = TST_old }
	shared_focus = TST_old
	focus = { id = TST_old icon = GFX_x x = 0 y = 0 cost = 5 }
}
"""
_JOINT = "joint_focus = { id = TST_joint icon = GFX_x x = 0 y = 0 cost = 5 }\n"


@pytest.fixture
def loaded(tmp_path):
    """Return a function that loads one extra tree from a file in a new mod."""

    def load(source: str, tree_type: str = "shared") -> Any:
        path = tmp_path / "common" / "national_focus" / "extra.txt"
        path.parent.mkdir(parents=True)
        path.write_text(source, encoding="utf-8")
        app: Any = _app(tmp_path)
        parsed = parse_focus_tree(source, str(path))
        tree = build_tree_document(parsed, tree_type, str(path))
        focuses = build_focuses(parsed, tree_idx=1)
        tree.focus_ids.update(focus.id for focus in focuses)
        app.workspace.extra_trees.append(tree)
        app.focuses.extend(focuses)
        return app

    return load


def _export(app: Any) -> str:
    plan = m.App._make_extra_export_plan(
        cast(m.App, app),
        1,
        list(app.focuses.values()),
        dict(app.focuses),
        {focus.name: focus for focus in app.focuses.values()},
        show_dialog=False,
    )
    assert plan is not None
    writes = render_export_plan(plan, is_file=lambda _path: False).writes
    return writes[0][1]


def _reopen(data: dict[str, Any], root: str) -> Any:
    app: Any = _app(None)
    app.index.root = root
    app._open_workspace(decode_project(data))
    return app


def test_saved_extra_tree_exports_the_same_script(loaded):
    app = loaded(_SHARED)
    before = _export(app)
    assert "has_completed_focus = TST_old" in before
    assert "initial_show_position" in before

    reopened = _reopen(_encode(app), app.index.root)

    assert _export(reopened) == before
    assert reopened.workspace.extra_trees == app.workspace.extra_trees


def test_country_block_is_shared_with_older_versions(loaded):
    """They keep it beside the metadata, and leave the metadata's own field empty."""
    app = loaded(_SHARED)
    before = _export(app)
    data = _encode(app)
    saved = data["workspace"]["extra_trees"][0]
    assert "has_completed_focus" in saved["country_raw"]
    assert saved["metadata"]["country_raw"] == saved["country_raw"]
    saved["metadata"]["country_raw"] = ""

    reopened = _reopen(data, app.index.root)

    assert _export(reopened) == before
    assert reopened.workspace.extra_trees == app.workspace.extra_trees


def test_unknown_saved_fields_survive_an_open_and_save(loaded):
    app = loaded(_SHARED)
    data = _encode(app)
    saved = data["workspace"]["extra_trees"][0]
    saved["future_field"] = 1
    saved["metadata"]["future_metadata"] = 2

    reopened = _reopen(data, app.index.root)

    resaved = _encode(reopened)["workspace"]["extra_trees"][0]
    assert resaved == saved


def test_the_main_tree_round_trips_like_a_loaded_tree(loaded):
    """Both kinds of tree keep the same fields, unknown ones included."""
    app = loaded(_SHARED)
    app.workspace.main_tree = app.workspace.extra_trees[0].copy()
    app.workspace.main_tree.tree_type = "main"
    app.workspace.main_tree.metadata.focus_prefix = "TST_"
    data = _encode(app)
    saved = data["workspace"]["main_tree"]
    assert "has_completed_focus" in saved["metadata"]["country_raw"]
    saved["future_field"] = 1
    saved["metadata"]["future_metadata"] = 2

    reopened = _reopen(data, app.index.root)

    main, extra = reopened.workspace.main_tree, reopened.workspace.extra_trees[0]
    assert _encode(reopened)["workspace"]["main_tree"] == saved
    assert replace(main.metadata, focus_prefix="") == extra.metadata
    assert (main.tree_extras, main.file_path) == (extra.tree_extras, extra.file_path)


def test_saving_twice_leaves_the_loaded_trees_alone(loaded):
    app = loaded(_SHARED)
    path = app.workspace.extra_trees[0].file_path

    first = _encode(app)
    second = _encode(app)

    assert first == second
    assert first["workspace"]["extra_trees"][0]["file_path"] == (
        "common/national_focus/extra.txt"
    )
    assert [tree.file_path for tree in app.workspace.extra_trees] == [path]


def test_undo_of_a_rename_restores_the_extra_tree_script(loaded):
    app = loaded(_SHARED)
    before = _export(app)
    app._restore_extra_tree_state = lambda state: state.restore_into(app.workspace)

    rename_loaded_trees(app, "rename everywhere", Renames({"TST_old": "TST_new"}))
    renamed = _export(app)
    m.App._undo(cast(m.App, app))

    assert "TST_old" not in renamed
    assert renamed.replace("TST_new", "TST_old") == before
    assert _export(app) == before


def test_joint_tree_exports_as_joint(loaded):
    text = _export(loaded(_JOINT, "joint"))

    assert "joint_focus = {" in text
    assert "shared_focus" not in text
