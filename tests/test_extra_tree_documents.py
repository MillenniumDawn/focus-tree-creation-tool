"""Loaded shared and joint trees keep their script through save, rename and export."""

from typing import Any, cast

import pytest
from test_project_destinations import _app, _capture

import hoi4_content_maker as m
from hoi4cm.editor.project_codec import decode_project, encode_project
from hoi4cm.focus_tree import build_focuses, build_tree_document, parse_focus_tree
from hoi4cm.focus_tree.export_plan import render_export_plan
from hoi4cm.ui.rename_everywhere import _rename_loaded_trees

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
        app._extra_trees.append(tree)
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
    writes, _added = render_export_plan(plan, is_file=lambda _path: False)
    return writes[0][1]


def _reopen(data: dict[str, Any], root: str) -> Any:
    app: Any = _app(None)
    app.index.root = root
    app._install_workspace(decode_project(data))
    return app


def test_saved_extra_tree_exports_the_same_script(loaded):
    app = loaded(_SHARED)
    before = _export(app)
    assert "has_completed_focus = TST_old" in before
    assert "initial_show_position" in before

    reopened = _reopen(encode_project(_capture(app)), app.index.root)

    assert _export(reopened) == before
    assert reopened._extra_trees == app._extra_trees


def test_country_block_is_shared_with_older_versions(loaded):
    """They keep it beside the metadata, and leave the metadata's own field empty."""
    app = loaded(_SHARED)
    before = _export(app)
    data = encode_project(_capture(app))
    saved = data["workspace"]["extra_trees"][0]
    assert "has_completed_focus" in saved["country_raw"]
    assert saved["metadata"]["country_raw"] == saved["country_raw"]
    saved["metadata"]["country_raw"] = ""

    reopened = _reopen(data, app.index.root)

    assert _export(reopened) == before
    assert reopened._extra_trees == app._extra_trees


def test_unknown_saved_fields_survive_an_open_and_save(loaded):
    app = loaded(_SHARED)
    data = encode_project(_capture(app))
    saved = data["workspace"]["extra_trees"][0]
    saved["future_field"] = 1
    saved["metadata"]["future_metadata"] = 2

    reopened = _reopen(data, app.index.root)

    resaved = encode_project(_capture(reopened))["workspace"]["extra_trees"][0]
    assert resaved == saved


def test_saving_twice_leaves_the_loaded_trees_alone(loaded):
    app = loaded(_SHARED)
    path = app._extra_trees[0].file_path

    first = encode_project(_capture(app))
    second = encode_project(_capture(app))

    assert first == second
    assert first["workspace"]["extra_trees"][0]["file_path"] == (
        "common/national_focus/extra.txt"
    )
    assert [tree.file_path for tree in app._extra_trees] == [path]


def test_undo_of_a_rename_restores_the_extra_tree_script(loaded):
    app = loaded(_SHARED)
    before = _export(app)
    app._restore_extra_tree_state = m.App._restore_extra_tree_state.__get__(app)

    _rename_loaded_trees(app, "TST_old", "TST_new", keep_text=False)
    renamed = _export(app)
    m.App._undo(cast(m.App, app))

    assert "TST_old" not in renamed
    assert renamed.replace("TST_new", "TST_old") == before
    assert _export(app) == before


def test_joint_tree_exports_as_joint(loaded):
    text = _export(loaded(_JOINT, "joint"))

    assert "joint_focus = {" in text
    assert "shared_focus" not in text
