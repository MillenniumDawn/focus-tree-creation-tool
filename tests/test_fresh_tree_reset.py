"""New Tree and Draw.io import must not inherit the previous tree (issue #425)."""

from pathlib import Path
from types import MethodType, SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from tree_fakes import WorkspaceApp, extra_tree, live_workspace

import hoi4cm.app as m
from hoi4cm.core.app_config import AppConfig
from hoi4cm.editor import DocumentState, fresh_document_state
from hoi4cm.models import Focus, TreeDocument, TreeMetadata


def _populated_app(tmp_path: Path) -> tuple[Any, Path, Path]:
    """Imported tree A with two attached extra trees and an existing export."""
    mod_root = tmp_path / "mod"
    a_path = mod_root / "common" / "national_focus" / "A.txt"
    old_loc = mod_root / "localisation" / "english" / "OLD_focus_l_english.yml"
    for path in (a_path, old_loc):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "focus_tree = { id = OLD_tree focus = { id = OLD_focus } }\n",
            encoding="utf-8",
        )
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
            extra_trees=[
                extra_tree("OLD_shared", file_path="S.txt"),
                extra_tree("OLD_joint", "joint", file_path="J.txt"),
            ],
        ),
        index=SimpleNamespace(loaded=True, root=str(mod_root)),
        app_config=AppConfig(),
        edit_loc_file=str(old_loc),
        _update_title=Mock(),
        _last_project_path="projectA.json",
        _invalidate_tree_badges=Mock(),
        _refresh_tree_meta_panel=Mock(),
        _refresh_loaded_trees_panel=Mock(),
    )
    app._restore_extra_tree_state = MethodType(m.App._restore_extra_tree_state, app)
    app._reset_to_fresh_tree = MethodType(m.App._reset_to_fresh_tree, app)
    app._make_main_export_plan = MethodType(m.App._make_main_export_plan, app)
    app._focus_gfx_export = MethodType(m.App._focus_gfx_export, app)
    return app, a_path, old_loc


def _plan(app: Any) -> Any:
    return app._make_main_export_plan(
        list(app.focuses.values()),
        dict(app.focuses),
        m.build_focus_name_lookup(app.focuses.values()),
        show_dialog=False,
    )


def test_fresh_document_state_carries_only_the_new_identity() -> None:
    state = fresh_document_state(
        tree_id="NEW_focus",
        country_tag="NEW",
        country_name="newland",
        focus_prefix="NEW_",
    )

    assert state.extra_trees.trees == ()
    assert state.extra_trees.shared_focuses == ()
    assert state.extra_trees.joint_focuses == ()
    assert state.main_tree == TreeDocument(
        metadata=TreeMetadata(
            tree_id="NEW_focus",
            country_tag="NEW",
            country_name="newland",
            focus_prefix="NEW_",
        )
    )
    assert state.default_focus_prefix == "NEW_"
    assert state.edit_loc_file == ""
    assert state.last_project_path is None


def test_populated_workspace_targets_the_old_file_until_reset(tmp_path: Path) -> None:
    """Control: without the helper nothing changes (the cancellation path)."""
    app, a_path, old_loc = _populated_app(tmp_path)

    plan = _plan(app)

    assert plan.focus_path == str(a_path)
    assert plan.loc_path == str(old_loc)
    assert plan.tree_info["country_raw"] == "base = 5"
    assert plan.tree_info["tree_extras"] == {"reset_on_civilwar": "yes"}
    assert plan.tree_info["shared_focuses"] == ["OLD_shared"]
    assert plan.tree_info["joint_focuses"] == ["OLD_joint"]
    assert len(app.workspace.extra_trees) == 2
    app._refresh_loaded_trees_panel.assert_not_called()


@pytest.mark.parametrize(
    ("tree_id", "tag", "name", "prefix"),
    [
        ("newland_focus", "NEW", "newland", "NEW_"),  # New Tree dialog
        ("drawio_focus", "DRW", "", "DRW_"),  # Draw.io import setup
    ],
)
def test_reset_drops_old_tree_state_from_the_export_plan(
    tmp_path: Path, monkeypatch, tree_id: str, tag: str, name: str, prefix: str
) -> None:
    app, a_path, old_loc = _populated_app(tmp_path)
    new_path = tmp_path / "mod" / "common" / "national_focus" / "new.txt"
    ask_save = Mock(return_value=str(new_path))
    monkeypatch.setattr(m.filedialog, "asksaveasfilename", ask_save)

    app._reset_to_fresh_tree(tree_id=tree_id, tag=tag, name=name, prefix=prefix)
    plan = _plan(app)

    ask_save.assert_called_once()
    assert plan.focus_path == str(new_path)
    assert plan.focus_path != str(a_path)
    assert plan.loc_path != str(old_loc)
    assert tag in Path(plan.loc_path).name
    assert plan.tree_info["tree_id"] == tree_id
    assert plan.tree_info["country_raw"] == ""
    assert plan.tree_info["tree_extras"] == {}
    assert plan.tree_info["shared_focuses"] == []
    assert plan.tree_info["joint_focuses"] == []
    assert plan.tree_info["cfp_x"] is None
    assert plan.tree_info["cfp_y"] is None
    assert app.workspace.extra_trees == []
    assert app.workspace.main_tree.metadata.country_tag == tag
    assert app.workspace.main_tree.metadata.country_name == name
    assert (
        app.workspace.main_tree.metadata.focus_prefix
        == app.workspace.default_focus_prefix
        == prefix
    )
    assert app.workspace.main_tree.had_wrapper is True
    assert app._last_project_path is None
    app._invalidate_tree_badges.assert_called()
    app._refresh_tree_meta_panel.assert_called()
    app._refresh_loaded_trees_panel.assert_called()
    app._update_title.assert_called()


def test_reset_is_undoable_through_document_state(tmp_path: Path, monkeypatch) -> None:
    """Draw.io import snapshots a DocumentState first, so undo restores it all."""
    app, a_path, old_loc = _populated_app(tmp_path)
    before = DocumentState.capture_from(app)
    monkeypatch.setattr(
        m.filedialog, "asksaveasfilename", Mock(return_value=str(tmp_path / "n.txt"))
    )

    app._reset_to_fresh_tree(tree_id="n_focus", tag="NN", name="", prefix="NN_")
    before.restore_into(app)
    app._restore_extra_tree_state(before.extra_trees)
    plan = _plan(app)

    assert plan.focus_path == str(a_path)
    assert plan.loc_path == str(old_loc)
    assert plan.tree_info["country_raw"] == "base = 5"
    assert [tree.metadata.tree_id for tree in app.workspace.extra_trees] == [
        "OLD_shared",
        "OLD_joint",
    ]
    assert app.workspace.main_tree.metadata.shared_focuses == ["OLD_shared"]
    assert app.workspace.main_tree.metadata.joint_focuses == ["OLD_joint"]
