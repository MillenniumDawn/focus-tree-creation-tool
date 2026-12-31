"""Export destinations survive project save, reopen and moving the mod."""

import json
import shutil
from pathlib import Path
from types import MethodType
from typing import Any, cast
from unittest.mock import Mock

import pytest
from test_document_reset_undo import _DocumentApp
from tree_fakes import extra_tree

import hoi4cm.app as app_module
from hoi4cm.editor.project_codec import (
    decode_project,
    encode_project,
    read_project,
    write_project,
)
from hoi4cm.models import EditorWorkspace, Focus, TreeDocument, TreeMetadata
from hoi4cm.ui.export_targets import find_tree_files

_MAIN = "common/national_focus/05_TST.txt"
_EXTRA = "common/national_focus/shared_tst.txt"


def _make_mod(root: Path) -> None:
    for relative in (_MAIN, _EXTRA):
        file = root / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("", encoding="utf-8")


def _app(mod_root: Path | None) -> _DocumentApp:
    app = _DocumentApp()
    app.index.root = None if mod_root is None else str(mod_root)
    return app


def _save(app: _DocumentApp, project: Path) -> None:
    write_project(project, app.workspace, app.index.root)


def _encode(app: _DocumentApp) -> dict[str, Any]:
    return encode_project(app.workspace, app.index.root)


def _saved_paths(project: Path) -> tuple[str, str]:
    workspace = json.loads(project.read_text(encoding="utf-8"))["workspace"]
    return (
        workspace["main_tree"]["file_path"],
        workspace["extra_trees"][0]["file_path"],
    )


def test_save_saves_destinations_relative_and_reopen_resolves_them(tmp_path):
    mod = tmp_path / "mod"
    _make_mod(mod)
    saver = _app(mod)
    saver.workspace.main_tree.file_path = str(mod / _MAIN)
    saver.workspace.extra_trees = [extra_tree(file_path=str(mod / _EXTRA))]
    project = tmp_path / "project.json"

    _save(saver, project)

    assert _saved_paths(project) == (_MAIN, _EXTRA)
    assert str(tmp_path) not in project.read_text(encoding="utf-8")
    moved = tmp_path / "moved"
    shutil.copytree(mod, moved)
    for root in (mod, moved):
        opener = _app(root)
        workspace = read_project(project)
        assert getattr(workspace, "_rejected_file_paths", None) == ()

        opener._open_workspace(workspace)

        assert opener.workspace.main_tree.file_path == str((root / _MAIN).resolve())
        assert (
            vars(opener)["_navigation_source"] == opener.workspace.main_tree.file_path
        )
        assert opener.workspace.extra_trees[0].file_path == str(
            (root / _EXTRA).resolve()
        )


def test_save_drops_destinations_outside_the_mod(tmp_path):
    mod = tmp_path / "mod"
    mod.mkdir()
    saver = _app(mod)
    saver.workspace.main_tree.file_path = str(tmp_path / "elsewhere" / "main.txt")
    saver.workspace.extra_trees = [
        extra_tree(file_path=str(tmp_path / "elsewhere" / "extra.txt"))
    ]
    project = tmp_path / "project.json"

    _save(saver, project)

    assert _saved_paths(project) == ("", "")
    assert getattr(read_project(project), "_rejected_file_paths", None) == ()


def test_save_without_a_mod_root_saves_no_absolute_destinations(tmp_path):
    saver = _app(None)
    saver.workspace.main_tree.file_path = str(tmp_path / "main.txt")
    saver.workspace.extra_trees = [
        extra_tree(file_path=str(tmp_path / "extra.txt")),
        extra_tree(file_path=_EXTRA),
    ]

    workspace = _encode(saver)["workspace"]

    assert workspace["main_tree"]["file_path"] == ""
    assert [tree["file_path"] for tree in workspace["extra_trees"]] == ["", _EXTRA]


def test_offline_resave_preserves_destinations_until_the_mod_reopens(tmp_path):
    mod = tmp_path / "mod"
    _make_mod(mod)
    saver = _app(mod)
    saver.workspace.main_tree.file_path = str(mod / _MAIN)
    saver.workspace.extra_trees = [extra_tree(file_path=str(mod / _EXTRA))]
    project = tmp_path / "project.json"
    _save(saver, project)
    opener = _app(None)
    opener.workspace.main_tree.file_path = str(tmp_path / "stale.txt")

    opener._open_workspace(read_project(project))

    assert opener.workspace.main_tree.export_path == ""
    assert vars(opener)["_navigation_source"] == _MAIN
    assert opener.workspace.extra_trees[0].file_path == _EXTRA

    offline_copy = tmp_path / "offline.json"
    _save(opener, offline_copy)
    assert _saved_paths(offline_copy) == (_MAIN, _EXTRA)
    assert str(tmp_path) not in offline_copy.read_text(encoding="utf-8")

    restored = _app(mod)
    restored._open_workspace(read_project(offline_copy))
    assert restored.workspace.main_tree.file_path == str((mod / _MAIN).resolve())
    assert restored.workspace.extra_trees[0].file_path == str((mod / _EXTRA).resolve())

    # The mod can be loaded after the project.
    opener.index.root = str(mod)
    find_tree_files(opener)
    assert opener.workspace.main_tree.export_path == str((mod / _MAIN).resolve())
    assert vars(opener)["_navigation_source"] == opener.workspace.main_tree.file_path
    assert opener.workspace.extra_trees[0].file_path == str((mod / _EXTRA).resolve())

    # Opening a different, destination-less project does not inherit the first.
    opener._open_workspace(decode_project(_encode(_app(None))))
    assert opener.workspace.main_tree.file_path == ""


def test_undo_brings_a_tree_back_to_its_file_in_a_mod_loaded_since(tmp_path):
    mod = tmp_path / "mod"
    _make_mod(mod)
    app = _app(None)
    tree = TreeDocument(TreeMetadata(tree_id="TST_tree"), file_path=_MAIN)
    app._open_workspace(EditorWorkspace(main_tree=tree))
    host = cast(app_module.App, app)
    app._restore_extra_tree_state = MethodType(
        app_module.App._restore_extra_tree_state, app
    )
    app._push_undo("import tree", document_state=True)
    app_module.App._reset_to_fresh_tree(
        host, tree_id="NEW_tree", tag="NEW", name="", prefix="NEW_"
    )
    app._push_undo("load tree", touched_ids=(), tree_state=True)
    app.workspace.extra_trees = [extra_tree(file_path=_EXTRA)]

    app.index.root = str(mod)
    find_tree_files(app)
    app_module.App._undo(host)
    app_module.App._undo(host)

    assert app.workspace.main_tree.metadata.tree_id == "TST_tree"
    assert app.workspace.main_tree.export_path == str((mod / _MAIN).resolve())
    assert vars(app)["_navigation_source"] == app.workspace.main_tree.file_path
    app_module.App._redo(host)
    app_module.App._redo(host)
    assert app.workspace.extra_trees[0].file_path == str((mod / _EXTRA).resolve())


@pytest.mark.parametrize("destination", ["", "../outside.txt"])
def test_explicit_empty_or_rejected_project_never_inherits_a_write_target(
    tmp_path, monkeypatch, destination
):
    mod = tmp_path / "mod"
    _make_mod(mod)
    app = _app(mod)
    app.workspace.main_tree.file_path = str(mod / _EXTRA)
    data = _encode(_app(None))
    data["workspace"]["main_tree"]["file_path"] = destination

    app._open_workspace(decode_project(data))
    assert app.workspace.main_tree.file_path == ""
    choose = Mock(return_value="")
    monkeypatch.setattr(app_module.filedialog, "asksaveasfilename", choose)
    focus = Focus(id=1)
    plan = app_module.App._make_main_export_plan(
        cast(app_module.App, app), [focus], {1: focus}, {}, show_dialog=False
    )
    assert plan is None
    choose.assert_called_once()


def test_legacy_project_without_destination_field_keeps_the_edit_target(tmp_path):
    mod = tmp_path / "mod"
    _make_mod(mod)
    app = _app(mod)
    app.workspace.main_tree.file_path = str(mod / _EXTRA)
    app._open_workspace(decode_project({"tree_name": "legacy", "focuses": []}))
    assert app.workspace.main_tree.file_path == str(mod / _EXTRA)


def test_new_tree_does_not_save_script_of_the_tree_before_it():
    app = _app(None)
    app.workspace.main_tree.tree_extras = {"reset_on_civilwar": "no"}
    app.workspace.main_tree.metadata_extras["unknown"] = 1

    app_module.fresh_document_state(
        tree_id="NEW_focus", country_tag="NEW", country_name="", focus_prefix="NEW_"
    ).restore_into(app)

    saved = _encode(app)["workspace"]["main_tree"]
    assert "tree_extras" not in saved
    assert "unknown" not in saved["metadata"]
