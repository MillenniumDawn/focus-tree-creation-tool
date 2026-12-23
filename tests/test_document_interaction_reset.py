"""Replacing the document drops selection and relationship state (issue #434)."""

from types import MethodType, SimpleNamespace
from typing import cast
from unittest.mock import Mock

from test_import_undo import _a_to_b_app

import hoi4_content_maker as m
from hoi4cm.ui.canvas import CanvasMixin


def arm_interaction_state(app, source_focus):
    """Give ``app`` a live multi-selection, drag and pending mutex on ``source``."""
    app._clear_interaction_state = MethodType(CanvasMixin._clear_interaction_state, app)
    app._end_mutex = MethodType(m.App._end_mutex, app)
    app._mutex_btn = Mock()
    app._hint = Mock()
    app._redraw = Mock()
    app._temp_line = "templine"
    app._multisel_mode = True
    app._multi_sel = {source_focus.id}
    app._drag = {"id": source_focus.id}
    app.mutex_mode = True
    app.mutex_src = source_focus


def assert_interaction_cleared(app):
    assert app._multi_sel == set()
    assert app._drag == {}
    assert app.mutex_mode is False
    assert app.mutex_src is None
    assert app._temp_line is None
    app._mutex_btn.config.assert_called()


def test_import_clears_selection_and_pending_mutex(tmp_path, monkeypatch):
    app, *_paths = _a_to_b_app(tmp_path, monkeypatch)
    old = next(iter(app.focuses.values()))
    arm_interaction_state(app, old)

    m.App._import_txt(cast(m.App, app))

    assert old.id in app.focuses, "the new tree reuses the old focus ID"
    assert_interaction_cleared(app)
    assert app._multisel_mode is True


def test_superseded_import_keeps_the_old_selection(tmp_path, monkeypatch):
    app, *_paths = _a_to_b_app(tmp_path, monkeypatch)
    old = next(iter(app.focuses.values()))
    arm_interaction_state(app, old)

    def superseded(_app, work, on_done, **_kwargs):
        result = work()
        app._import_generation += 1
        on_done(result)

    monkeypatch.setattr(m, "run_bg", superseded)

    m.App._import_txt(cast(m.App, app))

    assert app._multi_sel == {old.id}
    assert app._drag == {"id": old.id}
    assert app.mutex_mode is True
    assert app.mutex_src is old


def test_import_undo_and_redo_clear_selection_and_pending_mutex(tmp_path, monkeypatch):
    app, *_paths = _a_to_b_app(tmp_path, monkeypatch)
    old_id = next(iter(app.focuses.values())).id
    m.App._import_txt(cast(m.App, app))

    arm_interaction_state(app, app.focuses[old_id])
    app._undo()

    assert app.focuses[old_id].name == "OLD_focus", "both trees use this focus ID"
    assert_interaction_cleared(app)

    arm_interaction_state(app, app.focuses[old_id])
    app._redo()

    assert app.focuses[old_id].name != "OLD_focus"
    assert_interaction_cleared(app)


def test_clear_interaction_state_without_pending_mutex_leaves_controls():
    app = SimpleNamespace(
        _multi_sel={1}, _drag={"id": 1}, mutex_mode=False, mutex_src=None
    )
    app._end_mutex = Mock()

    CanvasMixin._clear_interaction_state(cast(CanvasMixin, app))

    assert app._multi_sel == set()
    assert app._drag == {}
    app._end_mutex.assert_not_called()
