"""Regression tests: replacing the document must reset both undo stacks."""

from typing import Any, cast
from unittest.mock import Mock

import hoi4_content_maker as app_module
from hoi4cm.core.undo import UndoStack
from hoi4cm.editor.extra_tree_undo import ExtraTreeUndoHistory
from hoi4cm.mod.index import ModIndex
from hoi4cm.models import (
    EditorWorkspace,
    Focus,
    FocusDocument,
    TreeDocument,
    TreeMetadata,
)


class _Var:
    def __init__(self, value=""):
        self.value = value

    def set(self, value):
        self.value = value


class _DocumentApp:
    """Headless App double binding the real undo plumbing.

    Tk-facing collaborators are mocked out.
    """

    focuses: FocusDocument
    workspace: EditorWorkspace
    selected: Any
    cv: Mock
    _lines: list
    _grid_item: Any
    _grid_key: Any
    _grid_img: Any
    _extra_trees: list
    _shared_focuses: list
    _joint_focuses: list
    _tree_id: _Var
    _tree_country_tag: str
    _tree_country_name: str
    _tree_country_raw: str
    _tree_focus_prefix: str
    _tree_extras: dict
    _tree_had_wrapper: bool
    _cfp_x: Any
    _cfp_y: Any
    _cfp_x_var: _Var
    _cfp_y_var: _Var
    _canvas_min: list
    _canvas_max: list
    _default_focus_prefix: str
    _last_project_path: Any
    _import_generation: int
    _undo_stack: UndoStack
    _push_undo: Any
    _is_dirty: Mock
    _confirm_discard: Mock
    _begin_document_generation: Mock
    _delete_focus_bundle: Mock
    _hide_form: Mock
    _clear_interaction_state: Mock
    _redraw: Mock
    _redraw_now: Mock
    _invalidate_focus_list_structure: Mock
    _invalidate_tree_badges: Mock
    _refresh_tree_meta_panel: Mock
    _refresh_loaded_trees_panel: Mock
    _refresh_prereqs: Mock
    _refresh_mutex: Mock
    _refresh_effects: Mock
    _populate: Mock
    _update_title: Mock
    _hint: Mock
    _detect_and_apply_tag: Mock
    _mark_clean: Mock

    def __init__(self, focuses=()):
        app = self
        self.focuses = FocusDocument(focuses)
        self.index = ModIndex()
        self.edit_focus_file = ""
        self.edit_loc_file = ""
        self.workspace = EditorWorkspace(focuses=self.focuses)
        self.selected = None
        self.cv = Mock()
        self._lines = []
        self._grid_item = None
        self._grid_key = None
        self._grid_img = None
        self._extra_trees = []
        self._shared_focuses = []
        self._joint_focuses = []
        self._tree_id = _Var("OLD_tree")
        self._tree_country_tag = "OLD"
        self._tree_country_name = ""
        self._tree_country_raw = ""
        self._tree_focus_prefix = "OLD_"
        self._tree_extras = {}
        self._tree_had_wrapper = True
        self._cfp_x = None
        self._cfp_y = None
        self._cfp_x_var = _Var("")
        self._cfp_y_var = _Var("")
        self._canvas_min = [0, 0]
        self._canvas_max = [9, 9]
        self._default_focus_prefix = "OLD_"
        self._last_project_path = None
        self._import_generation = 0
        self._undo_stack = UndoStack()
        self._tree_undo_history = ExtraTreeUndoHistory()
        self._snapshot_extra_tree_state = Mock(return_value=None)
        self._push_undo = lambda *args, **kwargs: app_module.App._push_undo(
            cast(app_module.App, app), *args, **kwargs
        )
        self._install_workspace = lambda workspace: app_module.App._install_workspace(
            cast(app_module.App, app), workspace
        )
        self._is_dirty = Mock(return_value=False)
        self._confirm_discard = Mock(return_value=True)
        self._begin_document_generation = Mock()
        self._delete_focus_bundle = Mock()
        self._hide_form = Mock()
        self._clear_interaction_state = Mock()
        self._redraw = Mock()
        self._redraw_now = Mock()
        self._invalidate_focus_list_structure = Mock()
        self._invalidate_tree_badges = Mock()
        self._refresh_tree_meta_panel = Mock()
        self._refresh_loaded_trees_panel = Mock()
        self._refresh_prereqs = Mock()
        self._refresh_mutex = Mock()
        self._refresh_effects = Mock()
        self._populate = Mock()
        self._update_title = Mock()
        self._hint = Mock()
        self._detect_and_apply_tag = Mock()
        self._mark_clean = Mock()


def _headless_app(monkeypatch, focuses=()):
    return _DocumentApp(focuses)


def _workspace(tree_id="NEW_tree", focuses=()):
    """A fresh workspace whose FocusDocument is a different object."""
    return EditorWorkspace(
        focuses=FocusDocument(focuses),
        main_tree=TreeDocument(
            metadata=TreeMetadata(
                tree_id=tree_id, country_tag="NEW", focus_prefix="NEW_"
            )
        ),
    )


def _seed_history(app, *, with_redo=False):
    """Push two sparse undo entries; ``with_redo`` moves one to the redo stack."""
    app_module.App._push_undo(cast(app_module.App, app), "add focus", touched_ids=())
    created = app.focuses.new_focus()
    created.name = "seed_created"
    app.focuses.add(created)
    app_module.App._push_undo(
        cast(app_module.App, app), "edit seed", touched_ids=(created.id,)
    )
    created.name = "seed_renamed"
    if with_redo:
        app_module.App._undo(cast(app_module.App, app))
    return created


def _assert_stacks_empty(app):
    assert len(app._undo_stack) == 0
    assert app._undo_stack.undo(app.focuses, Focus.from_dict) is None
    assert app._undo_stack.redo(app.focuses, Focus.from_dict) is None


def _assert_new_focus_survives_undo_and_redo(app, new_focus):
    app_module.App._undo(cast(app_module.App, app))
    assert app.focuses[new_focus.id] is new_focus
    app_module.App._redo(cast(app_module.App, app))
    assert app.focuses[new_focus.id] is new_focus


# ── _install_workspace (Load Project + autosave restore) ────────────


def test_install_workspace_clears_undo_and_redo_history(monkeypatch):
    old = Focus(id=1)
    old.name = "OLD_focus"
    app = _headless_app(monkeypatch, [old])
    _seed_history(app, with_redo=True)
    new_ws = _workspace(focuses=[Focus(id=1)])
    new_focus = next(iter(new_ws.focuses.values()))

    app_module.App._install_workspace(cast(app_module.App, app), new_ws)

    assert app.workspace is new_ws
    assert app.focuses is new_ws.focuses
    _assert_new_focus_survives_undo_and_redo(app, new_focus)
    _assert_stacks_empty(app)


def test_undo_tracks_edits_again_after_install(monkeypatch):
    app = _headless_app(monkeypatch)
    app_module.App._install_workspace(
        cast(app_module.App, app), _workspace(focuses=[Focus(id=1)])
    )
    new_focus = next(iter(app.focuses.values()))
    original_name = new_focus.name

    app_module.App._push_undo(
        cast(app_module.App, app), "edit new", touched_ids=(new_focus.id,)
    )
    new_focus.name = "renamed_after_install"
    app_module.App._undo(cast(app_module.App, app))
    assert app.focuses[new_focus.id].name == original_name

    app_module.App._redo(cast(app_module.App, app))
    assert app.focuses[new_focus.id].name == "renamed_after_install"


# ── Load Project (_load → _install_workspace) ───────────────────────


def _patch_load_infrastructure(monkeypatch):
    monkeypatch.setattr(app_module, "progress_modal", lambda *_a, **_kw: Mock())
    monkeypatch.setattr(app_module, "clear_workspace_autosave", Mock())
    monkeypatch.setattr(app_module.messagebox, "showwarning", Mock())


def run_bg_sync(_app, work, on_done, **_kw):
    on_done(work())


def run_bg_fails(_app, _work, _on_done, on_error, **_kw):
    on_error(ValueError("corrupt project"))


def test_successful_load_clears_undo_and_redo_history(monkeypatch):
    app = _headless_app(monkeypatch, [Focus(id=1)])
    _seed_history(app, with_redo=True)
    new_ws = _workspace(focuses=[Focus(id=1)])
    new_focus = next(iter(new_ws.focuses.values()))
    _patch_load_infrastructure(monkeypatch)
    monkeypatch.setattr(
        app_module.filedialog, "askopenfilename", Mock(return_value="/proj.json")
    )
    monkeypatch.setattr(app_module, "read_project", Mock(return_value=new_ws))
    monkeypatch.setattr(app_module, "run_bg", run_bg_sync)

    app_module.App._load(cast(app_module.App, app))

    assert app.workspace is new_ws
    assert app.focuses is new_ws.focuses
    _assert_new_focus_survives_undo_and_redo(app, new_focus)
    _assert_stacks_empty(app)


def test_cancelled_load_file_picker_preserves_history(monkeypatch):
    app = _headless_app(monkeypatch, [Focus(id=1)])
    created = _seed_history(app)
    ask_open = Mock(return_value="")
    monkeypatch.setattr(app_module.filedialog, "askopenfilename", ask_open)

    app_module.App._load(cast(app_module.App, app))

    ask_open.assert_called_once()
    app._begin_document_generation.assert_not_called()
    assert len(app._undo_stack) == 2
    assert app.focuses[created.id].name == "seed_renamed"
    # The surviving entry still applies to the unchanged old document.
    result = app._undo_stack.undo(app.focuses, Focus.from_dict)
    assert result is not None
    assert result[0] == "edit seed"
    assert app.focuses[created.id].name == "seed_created"


def test_declined_discard_preserves_history(monkeypatch):
    app = _headless_app(monkeypatch, [Focus(id=1)])
    _seed_history(app)
    app._confirm_discard = Mock(return_value=False)
    ask_open = Mock(side_effect=AssertionError("picker should not open"))
    monkeypatch.setattr(app_module.filedialog, "askopenfilename", ask_open)

    app_module.App._load(cast(app_module.App, app))

    app._confirm_discard.assert_called_once_with(action="loading")
    ask_open.assert_not_called()
    app._begin_document_generation.assert_not_called()
    assert len(app._undo_stack) == 2


def test_failed_load_preserves_history_and_old_document(monkeypatch):
    app = _headless_app(monkeypatch, [Focus(id=1)])
    original_ids = set(app.focuses)
    created = _seed_history(app)
    old_workspace = app.workspace
    _patch_load_infrastructure(monkeypatch)
    monkeypatch.setattr(
        app_module.filedialog, "askopenfilename", Mock(return_value="/proj.json")
    )
    monkeypatch.setattr(
        app_module, "read_project", Mock(side_effect=ValueError("corrupt project"))
    )
    monkeypatch.setattr(app_module, "run_bg", run_bg_fails)
    monkeypatch.setattr(app_module, "report_error", Mock())

    app_module.App._load(cast(app_module.App, app))

    assert app.workspace is old_workspace
    assert set(app.focuses) == original_ids | {created.id}
    assert app.focuses[created.id].name == "seed_renamed"
    assert len(app._undo_stack) == 2
    # The surviving entries still apply to the unchanged old document.
    app_module.App._undo(cast(app_module.App, app))
    assert app.focuses[created.id].name == "seed_created"


# ── Autosave restore (_maybe_offer_autosave_restore) ────────────────


def _patch_autosave_offer(monkeypatch, tmp_path, workspace, *, answer):
    """Patch the autosave offer for one ``answer``; returns ``(ask, cleared)``."""
    path = str(tmp_path / "autosave.json")
    monkeypatch.setattr(app_module, "workspace_autosave_path", lambda: path)
    monkeypatch.setattr(app_module.os.path, "isfile", Mock(return_value=True))
    monkeypatch.setattr(app_module, "read_project", Mock(return_value=workspace))
    ask = Mock(return_value=answer)
    monkeypatch.setattr(app_module.messagebox, "askyesnocancel", ask)
    cleared = []
    monkeypatch.setattr(
        app_module, "clear_workspace_autosave", lambda p: cleared.append(p)
    )
    return ask, cleared


def test_autosave_restore_clears_undo_and_redo_history(monkeypatch, tmp_path):
    app = _headless_app(monkeypatch, [Focus(id=1)])
    _seed_history(app, with_redo=True)
    saved_ws = _workspace(focuses=[Focus(id=1)])
    new_focus = next(iter(saved_ws.focuses.values()))
    _patch_autosave_offer(monkeypatch, tmp_path, saved_ws, answer=True)

    app_module.App._maybe_offer_autosave_restore(cast(app_module.App, app))

    assert app.workspace is saved_ws
    assert app.focuses is saved_ws.focuses
    _assert_new_focus_survives_undo_and_redo(app, new_focus)
    _assert_stacks_empty(app)


def test_autosave_restore_declined_preserves_history(monkeypatch, tmp_path):
    app = _headless_app(monkeypatch, [Focus(id=1)])
    _seed_history(app)
    old_workspace = app.workspace
    _patch_autosave_offer(monkeypatch, tmp_path, _workspace(), answer=False)

    app_module.App._maybe_offer_autosave_restore(cast(app_module.App, app))

    assert app.workspace is old_workspace
    app._begin_document_generation.assert_not_called()
    assert len(app._undo_stack) == 2


def test_autosave_restore_cancelled_preserves_history(monkeypatch, tmp_path):
    app = _headless_app(monkeypatch, [Focus(id=1)])
    _seed_history(app)
    old_workspace = app.workspace
    _patch_autosave_offer(monkeypatch, tmp_path, _workspace(), answer=None)

    app_module.App._maybe_offer_autosave_restore(cast(app_module.App, app))

    assert app.workspace is old_workspace
    app._begin_document_generation.assert_not_called()
    assert len(app._undo_stack) == 2
