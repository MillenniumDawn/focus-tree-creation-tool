"""Export destinations survive project save, reopen and moving the mod."""

import json
import shutil
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest

from test_document_reset_undo import _DocumentApp, _Var

import hoi4_content_maker as app_module
from hoi4cm.editor.project_codec import (
    decode_project,
    encode_project,
    read_project,
    write_project,
)
from hoi4cm.models import Focus

_MAIN = "common/national_focus/05_TST.txt"
_EXTRA = "common/national_focus/shared_tst.txt"


class _ValueVar(_Var):
    def get(self):
        return self.value


def _make_mod(root: Path) -> None:
    for relative in (_MAIN, _EXTRA):
        file = root / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("", encoding="utf-8")


def _app(mod_root: Path | None) -> _DocumentApp:
    app = _DocumentApp()
    app._tree_id = _ValueVar("TST_tree")
    app._cfp_x_var = _ValueVar("")
    app._cfp_y_var = _ValueVar("")
    app.index.root = None if mod_root is None else str(mod_root)
    return app


def _capture(app: _DocumentApp):
    return app_module.App._capture_workspace(cast(app_module.App, app))


def _saved_paths(project: Path) -> tuple[str, str]:
    workspace = json.loads(project.read_text(encoding="utf-8"))["workspace"]
    return (
        workspace["main_tree"]["file_path"],
        workspace["extra_trees"][0]["file_path"],
    )


def test_capture_saves_destinations_relative_and_reopen_resolves_them(tmp_path):
    mod = tmp_path / "mod"
    _make_mod(mod)
    saver = _app(mod)
    saver.edit_focus_file = str(mod / _MAIN)
    saver._extra_trees = [{"type": "shared", "file_path": str(mod / _EXTRA)}]
    project = tmp_path / "project.json"

    write_project(project, _capture(saver))

    assert _saved_paths(project) == (_MAIN, _EXTRA)
    assert str(tmp_path) not in project.read_text(encoding="utf-8")
    moved = tmp_path / "moved"
    shutil.copytree(mod, moved)
    for root in (mod, moved):
        opener = _app(root)
        workspace = read_project(project)
        assert getattr(workspace, "_rejected_file_paths", None) == ()

        opener._install_workspace(workspace)

        assert opener.edit_focus_file == str((root / _MAIN).resolve())
        assert vars(opener)["_navigation_source"] == opener.edit_focus_file
        assert opener._extra_trees[0]["file_path"] == str((root / _EXTRA).resolve())


def test_capture_drops_destinations_outside_the_mod(tmp_path):
    mod = tmp_path / "mod"
    mod.mkdir()
    saver = _app(mod)
    saver.edit_focus_file = str(tmp_path / "elsewhere" / "main.txt")
    saver._extra_trees = [
        {"type": "shared", "file_path": str(tmp_path / "elsewhere" / "extra.txt")}
    ]
    project = tmp_path / "project.json"

    write_project(project, _capture(saver))

    assert _saved_paths(project) == ("", "")
    assert getattr(read_project(project), "_rejected_file_paths", None) == ()


def test_capture_without_a_mod_root_saves_no_absolute_destinations(tmp_path):
    saver = _app(None)
    saver.edit_focus_file = str(tmp_path / "main.txt")
    saver._extra_trees = [
        {"type": "shared", "file_path": str(tmp_path / "extra.txt")},
        {"type": "shared", "file_path": _EXTRA},
    ]

    workspace = _capture(saver)

    assert workspace.main_tree.file_path == ""
    assert [tree.file_path for tree in workspace.extra_trees] == ["", _EXTRA]


def test_offline_resave_preserves_destinations_until_the_mod_reopens(tmp_path):
    mod = tmp_path / "mod"
    _make_mod(mod)
    saver = _app(mod)
    saver.edit_focus_file = str(mod / _MAIN)
    saver._extra_trees = [{"type": "shared", "file_path": str(mod / _EXTRA)}]
    project = tmp_path / "project.json"
    write_project(project, _capture(saver))
    opener = _app(None)
    opener.edit_focus_file = str(tmp_path / "stale.txt")

    opener._install_workspace(read_project(project))

    assert opener.edit_focus_file == ""
    assert vars(opener)["_navigation_source"] == _MAIN
    assert opener._extra_trees[0]["file_path"] == _EXTRA

    offline_copy = tmp_path / "offline.json"
    write_project(offline_copy, _capture(opener))
    assert _saved_paths(offline_copy) == (_MAIN, _EXTRA)
    assert str(tmp_path) not in offline_copy.read_text(encoding="utf-8")

    restored = _app(mod)
    restored._install_workspace(read_project(offline_copy))
    assert restored.edit_focus_file == str((mod / _MAIN).resolve())
    assert restored._extra_trees[0]["file_path"] == str((mod / _EXTRA).resolve())

    # Opening a different, destination-less project does not inherit the first.
    opener._install_workspace(_capture(_app(None)))
    assert _capture(opener).main_tree.file_path == ""


@pytest.mark.parametrize("destination", ["", "../outside.txt"])
def test_explicit_empty_or_rejected_project_never_inherits_a_write_target(
    tmp_path, monkeypatch, destination
):
    mod = tmp_path / "mod"
    _make_mod(mod)
    app = _app(mod)
    app.edit_focus_file = str(mod / _EXTRA)
    data = encode_project(_capture(_app(None)))
    data["workspace"]["main_tree"]["file_path"] = destination

    app._install_workspace(decode_project(data))
    assert app.edit_focus_file == ""
    assert _capture(app).main_tree.file_path == ""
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
    app.edit_focus_file = str(mod / _EXTRA)
    app._install_workspace(decode_project({"tree_name": "legacy", "focuses": []}))
    assert app.edit_focus_file == str(mod / _EXTRA)
