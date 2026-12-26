"""Single extra-tree load uses the same run_bg shape as _import_txt."""

from types import MethodType, SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest
from tree_fakes import WorkspaceApp, live_workspace

import hoi4cm.app as m
from hoi4cm.core.app_config import AppConfig
from hoi4cm.core.undo import UndoStack
from hoi4cm.editor.extra_tree_undo import ExtraTreeUndoHistory
from hoi4cm.focus_tree.parse import EmptyFocusTreeError
from hoi4cm.mod.index import ModIndex
from hoi4cm.models import Focus


def _shell() -> WorkspaceApp:
    app = WorkspaceApp(
        live_workspace(),
        index=ModIndex(),
        app_config=AppConfig(),
        _undo_stack=UndoStack(),
        _tree_undo_history=ExtraTreeUndoHistory(),
        _invalidate_tree_badges=Mock(),
        _refresh_tree_meta_panel=Mock(),
        _refresh_loaded_trees_panel=Mock(),
        _redraw=Mock(),
        _invalidate_focus_list_structure=Mock(),
        _fit_all=Mock(),
        _hide_form=Mock(),
        _hint=Mock(),
        cv=Mock(),
        _delete_focus_bundle=Mock(),
        selected=None,
    )
    app._install_extra_tree = MethodType(m.App._install_extra_tree, app)
    app._adopt_focuses = MethodType(m.App._adopt_focuses, app)
    app._push_undo = MethodType(m.App._push_undo, app)
    app._restore_extra_tree_state = MethodType(m.App._restore_extra_tree_state, app)
    app._undo = MethodType(m.App._undo, app)
    app._redo = MethodType(m.App._redo, app)
    app._load_extra_tree = MethodType(m.App._load_extra_tree, app)
    return app


def _patch_run_bg(monkeypatch, calls: list[dict[str, Any]]):
    def run_background(_app, work, on_done, on_error=None, **kwargs):
        calls.append(kwargs)
        try:
            on_done(work())
        except EmptyFocusTreeError as exc:
            if on_error is not None:
                on_error(exc)
            else:
                raise

    monkeypatch.setattr(m, "run_bg", run_background)


def test_load_extra_tree_parses_off_the_tk_thread(tmp_path, monkeypatch):
    tree = tmp_path / "shared.txt"
    tree.write_text(
        "focus_tree = {\n"
        "\tid = TST_shared\n"
        "\tfocus = {\n"
        "\t\tid = TST_alpha\n"
        "\t\tx = 0\n"
        "\t\ty = 0\n"
        "\t\tcost = 5\n"
        "\t}\n"
        "}\n",
        encoding="utf-8",
    )
    calls: list[dict[str, Any]] = []
    _patch_run_bg(monkeypatch, calls)
    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_k: str(tree))
    monkeypatch.setattr(m.messagebox, "showinfo", lambda *_a, **_k: None)
    monkeypatch.setattr(
        m,
        "progress_modal",
        lambda *_a, **_k: SimpleNamespace(close=lambda: None),
    )

    app = _shell()

    m.App._load_extra_tree(cast(m.App, app), "shared")

    assert calls and calls[0]["scope"] == "document"
    assert len(app.focuses) == 1
    assert next(iter(app.focuses.values())).name == "TST_alpha"
    assert app.workspace.extra_trees[0].metadata.tree_id == "TST_shared"
    known = app.workspace.extra_trees[0].baseline.files(str(tree))
    assert known and known.script == tree.read_text(encoding="utf-8")
    assert (
        app.workspace.main_tree.metadata.shared_focuses == []
    ), "the main tree gains no refs"
    app._fit_all.assert_called_once()

    app._undo()

    assert not app.focuses
    assert app.workspace.extra_trees == []

    app._redo()

    assert len(app.focuses) == 1
    assert app.workspace.extra_trees[0].metadata.tree_id == "TST_shared"
    assert (
        app.workspace.main_tree.metadata.shared_focuses == []
    ), "the main tree gains no refs"

    app._undo()
    m.App._load_extra_tree(cast(m.App, app), "shared")

    assert len(app.focuses) == 1
    assert app.workspace.extra_trees[0].metadata.tree_id == "TST_shared"


@pytest.mark.parametrize("has_mod", [True, False])
def test_load_extra_tree_reads_its_names_from_the_mod(tmp_path, monkeypatch, has_mod):
    tree = tmp_path / "common" / "national_focus" / "shared.txt"
    names = tmp_path / "localisation" / "english" / "shared_l_english.yml"
    for path, text in (
        (tree, "shared_focus = { id = TST_alpha x = 0 y = 0 }"),
        (names, 'l_english:\n TST_alpha: "Alpha"\n TST_alpha_desc: "About it"\n'),
    ):
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf-8")
    _patch_run_bg(monkeypatch, [])
    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_k: str(tree))
    monkeypatch.setattr(m.messagebox, "showinfo", lambda *_a, **_k: None)
    monkeypatch.setattr(m, "progress_modal", lambda *_a, **_k: Mock())
    app = _shell()
    app.index.root = str(tmp_path)
    app.index.loaded = has_mod
    app._load_extra_tree("shared")
    (focus,) = app.focuses.values()
    known = app.workspace.extra_trees[0].baseline.files(str(tree))
    if has_mod:
        texts = {"TST_alpha": "Alpha", "TST_alpha_desc": "About it"}
        assert (focus.loc_name, focus.desc) == ("Alpha", "About it")
        assert (known.texts, known.language) == (texts, "english")
    else:
        assert (focus.loc_name, focus.desc) == ("", "")
        assert (known.texts, known.language) == ({}, "")


def test_later_extra_tree_adoption_reconciles_live_indexes_and_undo_redo(
    tmp_path, monkeypatch
):
    target = tmp_path / "target.txt"
    target.write_text(
        "focus_tree = { id = TST_target focus = { id = TARGET x = 5 y = 7 } }",
        encoding="utf-8",
    )
    dependent = Focus(id=41, x=2, y=3)
    dependent.name = "DEPENDENT"
    dependent.tree_idx = 1
    dependent.relative_position_id = "TARGET"
    dependent._raw_gx = dependent._build_gx = 2
    dependent._raw_gy = dependent._build_gy = 3
    dependent._rel_dx = 2
    dependent._rel_dy = 3
    dependent._relative_pending = True
    dependent.prereqs = [[]]
    dependent._unresolved_prereqs = [["TARGET"]]
    dependent._unresolved_mutex = ["TARGET"]
    app = _shell()
    app.focuses.extend([dependent])
    calls: list[dict[str, Any]] = []
    _patch_run_bg(monkeypatch, calls)
    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_k: str(target))
    monkeypatch.setattr(m.messagebox, "showinfo", lambda *_a, **_k: None)
    monkeypatch.setattr(
        m,
        "progress_modal",
        lambda *_a, **_k: SimpleNamespace(close=lambda: None),
    )

    m.App._load_extra_tree(cast(m.App, app), "shared")

    target_focus = app.focuses.find_by_name("TARGET")
    assert target_focus is not None
    live_dependent = app.focuses[dependent.id]
    assert (live_dependent.x, live_dependent.y) == (7, 10)
    assert live_dependent.prereqs == [[target_focus.id]]
    assert live_dependent.mutex == [target_focus.id]
    assert live_dependent._unresolved_prereqs == [[]]
    assert live_dependent._unresolved_mutex == []
    assert app.focuses.occupied_positions[(7, 10)] == {dependent.id}
    assert app.focuses.reverse_prerequisites == {target_focus.id: {dependent.id}}
    assert app.focuses.reverse_mutex == {target_focus.id: {dependent.id}}
    assert app.focuses.validate_indexes()

    app._undo()

    restored = app.focuses[dependent.id]
    assert (restored.x, restored.y) == (2, 3)
    assert restored.prereqs == [[]]
    assert restored._unresolved_prereqs == [["TARGET"]]
    assert restored._unresolved_mutex == ["TARGET"]
    assert app.focuses.occupied_positions[(2, 3)] == {dependent.id}
    assert app.focuses.reverse_prerequisites == {}
    assert app.focuses.reverse_mutex == {}
    assert app.focuses.validate_indexes()

    app._redo()

    redone = app.focuses[dependent.id]
    assert (redone.x, redone.y) == (7, 10)
    assert redone.prereqs == [[target_focus.id]]
    assert redone.mutex == [target_focus.id]
    assert app.focuses.validate_indexes()


def test_load_extra_tree_after_undo_does_not_reuse_redo_id(tmp_path, monkeypatch):
    tree = tmp_path / "shared.txt"
    tree.write_text(
        "focus_tree = {\n"
        "\tid = TST_shared\n"
        "\tfocus = {\n"
        "\t\tid = EXTRA_one\n"
        "\t\tx = 0\n"
        "\t\ty = 0\n"
        "\t}\n"
        "}\n",
        encoding="utf-8",
    )
    calls: list[dict[str, Any]] = []
    _patch_run_bg(monkeypatch, calls)
    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_k: str(tree))
    monkeypatch.setattr(m.messagebox, "showinfo", lambda *_a, **_k: None)
    monkeypatch.setattr(
        m,
        "progress_modal",
        lambda *_a, **_k: SimpleNamespace(close=lambda: None),
    )

    app = _shell()
    app.focuses.add(Focus(id=1))
    app._undo_stack = UndoStack()
    app._undo_stack.push("add focus", app.focuses, touched_ids=())
    added = app.focuses.new_focus()
    added.name = "MAIN_added"
    app.focuses.add(added)

    assert added.id == 2
    assert app._undo_stack.undo(app.focuses, Focus.from_dict) is not None
    assert list(app.focuses) == [1]
    assert app.focuses.last_allocated_id == 2

    m.App._load_extra_tree(cast(m.App, app), "shared")

    imported = next(
        focus for focus in app.focuses.values() if focus.name == "EXTRA_one"
    )
    assert imported.id == 3
    # An undoable load starts a new branch, but must still reserve the old ID.
    assert app._undo_stack.redo(app.focuses, Focus.from_dict) is None
    app._undo()
    assert list(app.focuses) == [1]
    assert app.workspace.extra_trees == []
    app._redo()
    assert 2 not in app.focuses
    assert app.focuses[3].name == "EXTRA_one"
    assert len(app.focuses) == 2
    assert app.focuses.new_focus().id == 4


def test_import_tree_rejects_oversized_file(tmp_path, monkeypatch):
    tree = tmp_path / "oversized.txt"
    with tree.open("wb") as stream:
        stream.truncate(32 * 1024 * 1024 + 1)
    errors = []
    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_k: str(tree))
    monkeypatch.setattr(m, "report_error", lambda *args, **_k: errors.append(args))

    app = SimpleNamespace(index=ModIndex(), _confirm_discard=Mock(return_value=True))

    m.App._import_txt(cast(m.App, app))

    assert errors


def test_load_extra_tree_rejects_oversized_file(tmp_path, monkeypatch):
    tree = tmp_path / "oversized.txt"
    with tree.open("wb") as stream:
        stream.truncate(32 * 1024 * 1024 + 1)
    errors = []
    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_k: str(tree))
    monkeypatch.setattr(m, "report_error", lambda *args, **_k: errors.append(args))

    app = _shell()

    m.App._load_extra_tree(cast(m.App, app), "joint")

    assert errors


def test_load_extra_tree_empty_file_warns(tmp_path, monkeypatch):
    tree = tmp_path / "empty.txt"
    tree.write_text("focus_tree = { id = empty }\n", encoding="utf-8")
    warnings: list[tuple] = []
    calls: list[dict[str, Any]] = []
    _patch_run_bg(monkeypatch, calls)
    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_k: str(tree))
    monkeypatch.setattr(
        m.messagebox, "showwarning", lambda *args, **_k: warnings.append(args)
    )
    monkeypatch.setattr(
        m,
        "progress_modal",
        lambda *_a, **_k: SimpleNamespace(close=lambda: None),
    )

    app = _shell()

    m.App._load_extra_tree(cast(m.App, app), "shared")

    assert calls and calls[0]["scope"] == "document"
    assert warnings
    assert not app.focuses
    assert not app.workspace.extra_trees
