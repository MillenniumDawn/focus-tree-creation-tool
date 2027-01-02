"""Real project files through the load task, installer, and undo engine."""

import json
import threading
from collections.abc import Callable
from functools import partial
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

import pytest
from test_document_interaction_reset import (
    arm_interaction_state,
    assert_interaction_cleared,
)
from test_document_reset_undo import _DocumentApp, _seed_history, _workspace
from test_project_load_progress import ControlledExecutor

import hoi4cm.app as app_module
from hoi4cm.editor import recovery as writer
from hoi4cm.editor.project_codec import encode_project, read_project, write_project
from hoi4cm.editor.recovery_eligibility import RECOVERY_KEY, RevokedRecoveryError
from hoi4cm.models import Focus, TreeDocument, TreeMetadata
from hoi4cm.ui.lifecycle import ApplicationLifecycle


class ProjectApp(_DocumentApp):
    def __init__(self, executor, focuses):
        super().__init__(focuses)
        self.master = None
        self.callbacks: list[Callable[[], None]] = []
        self._lifecycle = ApplicationLifecycle(executor_factory=lambda: executor)
        self._invalidate_canvas_images = Mock()
        self._begin_document_generation.side_effect = lambda **kwargs: (
            app_module.App._begin_document_generation(
                cast(app_module.App, self), **kwargs
            )
        )

    def winfo_exists(self):
        return True

    def after(self, _delay, callback):
        self.callbacks.append(callback)
        return len(self.callbacks)

    def after_cancel(self, _identifier):
        pass

    def drain(self):
        for callback in self.callbacks:
            callback()
        self.callbacks.clear()


@pytest.fixture
def project_case(monkeypatch, tmp_path):
    old = Focus(id=1)
    old.name = "OLD_existing"
    executor = ControlledExecutor()
    app = ProjectApp(executor, [old])
    app._last_project_path = "old.json"
    app.selected = old
    app._lines = [123]
    app._grid_item = app._grid_key = object()

    new = Focus(id=3)
    new.name = "NEW_loaded"
    new.x, new.y = 2, 3
    source = _workspace(focuses=[new])
    meta = source.main_tree.metadata
    meta.country_name = "Loaded Country"
    meta.country_raw = "tag = NEW"
    meta.cfp_x = 4
    meta.shared_focuses = ["shared_loaded"]
    meta.joint_focuses = ["joint_loaded"]
    source.main_tree.extras = {"tree_extras": {"default": "no"}}
    source.main_tree.had_wrapper = False
    source.extra_trees = [
        TreeDocument(
            tree_type="shared",
            metadata=TreeMetadata(tree_id="shared_loaded", country_tag="NEW"),
            extras={"custom": "kept"},
        )
    ]
    source.canvas_min = (-2, -3)
    source.canvas_max = (20, 30)
    source.default_focus_prefix = "FILE_"
    path = tmp_path / "project.json"
    write_project(path, source)

    tk_thread = threading.current_thread()

    def close():
        assert threading.current_thread() is tk_thread
        modal.grabbed = False

    modal = SimpleNamespace(close=Mock(side_effect=close), grabbed=True)
    errors = Mock()
    cleared = Mock()
    monkeypatch.setattr(
        app_module.filedialog, "askopenfilename", Mock(return_value=str(path))
    )
    monkeypatch.setattr(app_module, "progress_modal", lambda *_a, **_kw: modal)
    monkeypatch.setattr(app_module, "report_error", errors)
    monkeypatch.setattr(app_module, "clear_workspace_autosave", cleared)
    yield app, executor, path, new.id, modal, errors, cleared
    app._lifecycle.close()
    executor.shutdown()


@pytest.mark.parametrize("history", ["undo", "redo", "both"])
def test_real_file_load_installs_document_and_resets_history(project_case, history):
    app, executor, path, focus_id, modal, errors, cleared = project_case
    _seed_history(app, with_redo=history == "both")
    app.focuses.touch()
    if history == "redo":
        app_module.App._undo(cast(app_module.App, app))
        app_module.App._undo(cast(app_module.App, app))
        assert len(app._undo_stack) == 0
    app.cv.reset_mock()
    old_workspace = app.workspace
    before = path.read_bytes()

    app_module.App._load(cast(app_module.App, app))
    assert app.workspace is old_workspace
    executor.start()
    executor.shutdown()
    assert app.workspace is old_workspace
    modal.close.assert_not_called()
    app.drain()

    modal.close.assert_called_once()
    assert not modal.grabbed
    errors.assert_not_called()
    cleared.assert_called_once()
    assert path.read_bytes() == before
    assert app.workspace is not old_workspace
    assert app.focuses is app.workspace.focuses
    assert set(app.focuses) == {focus_id}
    assert app.focuses[focus_id].name == "NEW_loaded"
    assert app.focuses.validate_indexes()
    assert app._last_project_path == str(path)
    assert app.workspace.main_tree.metadata.tree_id == "NEW_tree"
    assert app.workspace.main_tree.metadata.country_tag == "NEW"
    assert app.workspace.main_tree.metadata.country_name == "Loaded Country"
    assert app.workspace.main_tree.metadata.country_raw == "tag = NEW"
    assert app.workspace.main_tree.metadata.focus_prefix == "NEW_"
    assert app.workspace.main_tree.tree_extras == {"default": "no"}
    assert not app.workspace.main_tree.had_wrapper
    assert (
        app.workspace.main_tree.metadata.cfp_x,
        app.workspace.main_tree.metadata.cfp_y,
    ) == (4, None)
    app._tree_fields.show.assert_called_once()
    assert app.workspace.main_tree.metadata.shared_focuses == ["shared_loaded"]
    assert app.workspace.main_tree.metadata.joint_focuses == ["joint_loaded"]
    assert app.workspace.extra_trees[0].metadata.tree_id == "shared_loaded"
    assert app.workspace.extra_trees[0].extras == {"custom": "kept"}
    assert app.workspace.canvas_min == (-2, -3)
    assert app.workspace.canvas_max == (20, 30)
    assert app.workspace.default_focus_prefix == "FILE_"
    assert app.selected is None
    assert app._lines == []
    assert (app._grid_item, app._grid_key) == (None, None)
    app.cv.delete.assert_called_once_with("all")
    app._mark_clean.assert_called_once()
    assert app._begin_document_generation.call_args_list == [
        ((), {"preserve_recovery": True}),
        ((), {}),
    ]
    assert len(app._undo_stack) == 0
    loaded = app.focuses[focus_id]
    app_module.App._undo(cast(app_module.App, app))
    app_module.App._redo(cast(app_module.App, app))
    assert app.focuses[focus_id] is loaded
    assert set(app.focuses) == {focus_id}

    app_module.App._push_undo(
        cast(app_module.App, app), "move loaded", touched_ids=(focus_id,)
    )
    assert app.focuses.move(focus_id, 8, 9)
    app_module.App._undo(cast(app_module.App, app))
    assert (app.focuses[focus_id].x, app.focuses[focus_id].y) == (2, 3)
    assert app.focuses.validate_indexes()
    app_module.App._redo(cast(app_module.App, app))
    assert (app.focuses[focus_id].x, app.focuses[focus_id].y) == (8, 9)
    assert app.focuses.validate_indexes()
    assert set(app.focuses) == {focus_id}


@pytest.mark.parametrize(
    ("saved", "expected"), [("CUSTOM_", "CUSTOM_"), ("", ""), (None, "NEW_")]
)
def test_project_prefix_applies_before_clean_and_to_new_focus(
    project_case, saved, expected
):
    app, executor, path, _focus_id, _modal, errors, _cleared = project_case
    data = json.loads(path.read_text(encoding="utf-8"))
    workspace = data["workspace"]
    existing = workspace["focuses"][0]
    workspace["focuses"].append(dict(existing, id=4, name="NEW_second"))
    if saved is None:
        del workspace["default_focus_prefix"]
    else:
        workspace["default_focus_prefix"] = saved
    path.write_text(json.dumps(data), encoding="utf-8")

    shell = cast(app_module.App, app)
    app._detect_and_apply_tag.side_effect = partial(
        app_module.App._detect_and_apply_tag, shell
    )
    app._mark_clean.side_effect = lambda: app_module.App._mark_clean(shell)
    app._select = Mock()

    app_module.App._load(shell)
    executor.start()
    executor.shutdown()
    app.drain()

    errors.assert_not_called()
    assert app.workspace.default_focus_prefix == expected
    assert not app_module.App._is_dirty(shell)
    app_module.App._new_focus_at(shell, 8, 9)
    created = app.focuses[max(app.focuses)]
    assert created.name == f"{expected}focus_{created.id}"


@pytest.mark.parametrize("failure", ["missing", "corrupt", "unrelated"])
def test_real_file_load_failure_preserves_document_and_history(
    project_case, monkeypatch, failure
):
    app, executor, path, _focus_id, modal, errors, cleared = project_case
    created = _seed_history(app, with_redo=True)
    app.focuses.touch()
    app.cv.reset_mock()
    old_workspace = app.workspace
    old_document = app.focuses
    bad_path = path.parent / "bad.json"
    unrelated = '{"name": "package", "version": "1.0"}'
    if failure == "corrupt":
        bad_path.write_text("{invalid JSON", encoding="utf-8")
    elif failure == "unrelated":
        bad_path.write_text(unrelated, encoding="utf-8")
    monkeypatch.setattr(
        app_module.filedialog, "askopenfilename", Mock(return_value=str(bad_path))
    )

    app_module.App._load(cast(app_module.App, app))
    executor.start()
    executor.shutdown()
    app.drain()

    modal.close.assert_called_once()
    errors.assert_called_once()
    assert isinstance(errors.call_args.args[1], (FileNotFoundError, ValueError))
    if failure == "unrelated":
        assert "not a HOI4 Content Maker project" in errors.call_args.args[0]
        assert bad_path.read_text(encoding="utf-8") == unrelated
    assert app.workspace is old_workspace
    assert app.focuses is old_document
    assert app._last_project_path == "old.json"
    app.cv.delete.assert_not_called()
    app._mark_clean.assert_not_called()
    cleared.assert_not_called()
    assert len(app._undo_stack) == 1
    app_module.App._redo(cast(app_module.App, app))
    assert app.focuses[created.id].name == "seed_renamed"
    app_module.App._undo(cast(app_module.App, app))
    assert app.focuses[created.id].name == "seed_created"
    assert app.focuses.validate_indexes()


@pytest.mark.parametrize("cancel", ["picker", "discard", "pending", "superseded"])
def test_real_file_load_cancellation_preserves_document_and_history(
    project_case, monkeypatch, cancel
):
    app, executor, _path, _focus_id, modal, errors, cleared = project_case
    created = _seed_history(app, with_redo=True)
    app.focuses.touch()
    app.cv.reset_mock()
    old_workspace = app.workspace
    old_document = app.focuses
    if cancel == "picker":
        monkeypatch.setattr(
            app_module.filedialog, "askopenfilename", Mock(return_value="")
        )
    elif cancel == "discard":
        app._confirm_discard.return_value = False
    loaded = []
    original_read_project = app_module.read_project
    monkeypatch.setattr(
        app_module,
        "read_project",
        lambda project_path: loaded.append(original_read_project(project_path))
        or loaded[-1],
    )
    app_module.App._load(cast(app_module.App, app))
    if cancel == "pending":
        assert executor.future.cancel()
        executor.start()
        executor.shutdown()
        app.drain()
    elif cancel == "superseded":
        executor.start()
        executor.shutdown()
        assert loaded[0].focuses
        app._begin_document_generation()
        app.drain()
    else:
        assert executor.work is None
    if cancel != "superseded":
        assert not loaded

    if cancel in ("pending", "superseded"):
        modal.close.assert_called_once()
    else:
        modal.close.assert_not_called()
        app._begin_document_generation.assert_not_called()
    errors.assert_not_called()
    cleared.assert_not_called()
    app.cv.delete.assert_not_called()
    app._mark_clean.assert_not_called()
    assert app.workspace is old_workspace
    assert app.focuses is old_document
    assert app._last_project_path == "old.json"
    assert len(app._undo_stack) == 1
    app_module.App._redo(cast(app_module.App, app))
    assert app.focuses[created.id].name == "seed_renamed"
    app_module.App._undo(cast(app_module.App, app))
    assert app.focuses[created.id].name == "seed_created"
    assert app.focuses.validate_indexes()


def test_manual_recovery_load_requires_an_ordinary_save(project_case, monkeypatch):
    app, executor, path, focus_id, _modal, errors, _cleared = project_case
    source = read_project(path)
    second = Focus(id=4)
    second.name = "NEW_second"
    source.focuses.add(second)
    app._detect_and_apply_tag.side_effect = partial(
        app_module.App._detect_and_apply_tag, cast(app_module.App, app)
    )
    gate = writer.RecoveryCommitGate()
    paths = (str(path),)
    snapshot = writer.capture_recovery_snapshot(
        source, paths, gate.generation, eligibility=gate.eligibility()
    )
    gate.activate(paths)
    assert writer.write_recovery(snapshot, gate) == writer.RecoveryResult()
    app_module.App._load(cast(app_module.App, app))
    executor.start()
    executor.shutdown()
    app.drain()
    errors.assert_not_called()
    app._mark_clean.assert_not_called()
    assert app._last_project_path is None
    assert app_module.App._is_dirty(cast(app_module.App, app))
    assert "_loaded_from_recovery" not in vars(app.workspace)
    assert app.workspace.default_focus_prefix == "FILE_"
    gate.invalidate()
    with pytest.raises(RevokedRecoveryError):
        read_project(path)
    manual = path.with_name("manual.json")
    monkeypatch.setattr(
        app_module.filedialog, "asksaveasfilename", lambda **_kw: str(manual)
    )
    monkeypatch.setattr(app_module.messagebox, "showinfo", Mock())
    assert app_module.App._save(cast(app_module.App, app))
    assert read_project(manual).focuses[focus_id].id == focus_id
    assert RECOVERY_KEY not in encode_project(app.workspace)


def test_project_load_clears_selection_and_pending_mutex(project_case):
    app, executor, _path, new_id, *_rest = project_case
    old = next(iter(app.focuses.values()))
    arm_interaction_state(app, old)
    app._multi_sel.add(new_id)

    app_module.App._load(cast(app_module.App, app))
    executor.start()
    executor.shutdown()
    assert app._multi_sel == {old.id, new_id}
    app.drain()

    assert new_id in app.focuses
    assert_interaction_cleared(app)
