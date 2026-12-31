"""Pending contextual drafts survive selection, close, save and undo boundaries."""

from dataclasses import replace
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

import pytest
from builders import make_focus

import hoi4cm.app as main
from hoi4cm.core.undo import UndoStack
from hoi4cm.models import Focus, FocusDocument, FocusSidebarValues, apply_sidebar_values
from hoi4cm.ui.focus_editor import FocusEditor, flush_pending_editor


def host(**changes):
    focus = make_focus()
    focus.ai_will_do_raw = "base = 1"
    values = FocusSidebarValues(
        **{key: getattr(focus, key) for key in FocusSidebarValues.__dataclass_fields__}
    )
    values = replace(values, offsets=tuple(focus.offsets), **changes)
    document = FocusDocument([focus])
    undo = UndoStack()

    def commit(*, keep_id=False):
        if changes:
            undo.push("edit focus", document, (focus.id,))
            name = focus.name if keep_id else values.name
            apply_sidebar_values(focus, replace(values, name=name))
            document.move(focus.id, values.x, values.y)

    app = SimpleNamespace(
        selected=focus,
        focuses=document,
        _read_sidebar_values=lambda: values,
        _autosave=Mock(side_effect=commit),
        _code_tab=Mock(lock=Mock(return_value=True)),
        _fv_cost=Mock(),
        _fv_x=Mock(),
        _fv_y=Mock(),
        _update_statusbar=Mock(),
        _redraw=Mock(),
        _undo_stack=undo,
        winfo_children=list,
    )
    app._fv_cost.get.return_value = str(values.cost)
    app._fv_x.get.return_value = str(values.x)
    app._fv_y.get.return_value = str(values.y)
    return app


def test_flush_commits_non_geometry_fields_with_one_undo():
    app = host(cost=35, desc="Keep this draft")
    revision = app.focuses.content_revision
    geometry = app.focuses.geometry_revision
    assert flush_pending_editor(app)
    assert app.selected.cost == 35
    assert app.selected.desc == "Keep this draft"
    assert app.focuses.content_revision == revision + 1
    assert app.focuses.geometry_revision == geometry
    assert len(app._undo_stack) == 1
    app._redraw.assert_called_once_with()
    result = app._undo_stack.undo(app.focuses, Focus.from_dict)
    assert result is not None
    assert app.focuses[app.selected.id].cost != 35


def test_a_typed_decimal_puts_the_focus_between_two_cells(monkeypatch):
    app = host(x=-4.5, y=1.5)
    assert flush_pending_editor(app)
    assert (app.selected.x, app.selected.y) == (-4.5, 1.5)

    warning = Mock()
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.showwarning", warning)
    app._fv_y.get.return_value = "1,5"
    assert not flush_pending_editor(app)
    warning.assert_called_once()


def overlapping_host(**changes):
    """A host whose selected focus shares its cell, as an imported tree can."""
    app = host(**changes)
    app.focuses.add(make_focus(id=2))
    return app


def test_unedited_focus_sharing_a_cell_flushes_without_warning(monkeypatch):
    app = overlapping_host()
    warning = Mock()
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.showwarning", warning)
    assert flush_pending_editor(app)
    warning.assert_not_called()
    assert len(app._undo_stack) == 0


def test_moving_onto_an_occupied_cell_is_still_refused(monkeypatch):
    app = host(x=5)
    app.focuses.add(make_focus(id=2, x=5, y=0))
    warning = Mock()
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.showwarning", warning)
    assert not flush_pending_editor(app)
    warning.assert_called_once()
    assert app.selected.x == 0


def test_overlapping_focus_does_not_block_select_save_or_close(monkeypatch):
    app = overlapping_host()
    other = app.focuses[2]

    def guard():
        return flush_pending_editor(app)

    app._focus_editor = SimpleNamespace(
        flush=guard, close=guard, flush_or_discard=guard
    )
    for name in ("_redraw", "_show_form", "_populate", "_update_focus_list_selection"):
        setattr(app, name, Mock())

    assert main.App._select(cast(main.App, app), other) is True
    assert app.selected is other

    chosen = Mock(return_value="")
    monkeypatch.setattr(main, "choose_project_save_path", chosen)
    assert main.App._save(cast(main.App, app)) is False
    chosen.assert_called_once()

    app._is_dirty = lambda: False
    app._lifecycle = Mock(begin_close=Mock(return_value=False))
    main.App._on_app_close(cast(main.App, app))
    app._lifecycle.begin_close.assert_called_once()


def test_untouched_flush_does_not_create_undo_or_revision():
    app = host()
    revision = app.focuses.revision
    assert flush_pending_editor(app)
    assert len(app._undo_stack) == 0
    assert app.focuses.revision == revision
    app._redraw.assert_not_called()


def test_invalid_code_prevents_leaving_and_preserves_draft():
    app = host()
    app._code_tab.lock.return_value = False
    assert not flush_pending_editor(app)
    app._code_tab.discard.assert_not_called()


def test_timer_flush_does_not_lock_code_or_raise_typing_dialog(monkeypatch):
    app = host(desc="timer recovery")
    assert flush_pending_editor(app, autosave=True)
    assert app.selected.desc == "timer recovery"
    app._code_tab.lock.assert_not_called()
    warning = Mock()
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.showwarning", warning)
    app._fv_cost.get.return_value = "-"
    assert not flush_pending_editor(app, autosave=True)
    warning.assert_not_called()


def test_timer_flush_leaves_a_new_id_to_the_user():
    """It can be half typed, and other script would follow it."""
    app = host(name="kee", desc="timer recovery")
    assert flush_pending_editor(app, autosave=True)
    assert (app.selected.name, app.selected.desc) == ("keep", "timer recovery")
    assert flush_pending_editor(app)
    assert app.selected.name == "kee"


@pytest.mark.parametrize("quiet", [False, True])
def test_the_id_of_another_focus_is_refused(monkeypatch, quiet):
    app = host(name="taken")
    app.focuses.add(make_focus(id=2, name="taken", x=5))
    warning = Mock()
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.showwarning", warning)
    assert not flush_pending_editor(app, quiet=quiet)
    assert warning.call_count == (not quiet)
    assert app.selected.name == "keep"


def test_a_flush_compares_the_form_that_a_new_id_filled_again():
    """The new ID is in the script of the focus, too, and the form shows that."""
    app = host(name="new", available_cond="has_completed_focus = keep")
    typed = app._read_sidebar_values()
    commit = app._autosave.side_effect

    def follow(**options):
        commit(**options)
        app.selected.available_cond = "has_completed_focus = new"
        app._read_sidebar_values = lambda: replace(
            typed, available_cond="has_completed_focus = new"
        )

    app._autosave.side_effect = follow
    assert flush_pending_editor(app)


def test_selection_guard_keeps_invalid_draft_on_original_focus():
    app = host()
    original = app.selected
    app._focus_editor = SimpleNamespace(close=lambda: False)
    assert main.App._select(cast(main.App, app), Focus(id=999)) is False
    assert app.selected is original


def test_reselecting_same_focus_never_repopulates_widgets():
    app = host()
    app._focus_editor = Mock()
    app._update_focus_list_selection = Mock()
    assert main.App._select(cast(main.App, app), app.selected)
    app._focus_editor.close.assert_not_called()


def test_save_cancelled_when_editor_has_invalid_code():
    app = host()
    app._focus_editor = SimpleNamespace(flush=lambda: False)
    assert main.App._save(cast(main.App, app)) is False


def draft_editor(cost="-"):
    """A FocusEditor over a host whose cost field holds ``cost``."""
    app = host()
    app._fv_cost.get.return_value = cost
    app._populate = Mock()
    editor = object.__new__(FocusEditor)
    editor.app = app
    editor.window = Mock()
    editor.window.winfo_viewable.return_value = False
    return editor, app


def test_valid_draft_is_applied_without_asking(monkeypatch):
    editor, app = draft_editor(cost="10")
    ask = Mock()
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.askyesno", ask)
    assert editor.flush_or_discard()
    ask.assert_not_called()
    app._populate.assert_not_called()


@pytest.mark.parametrize("answer", [True, False])
def test_invalid_draft_asks_and_only_yes_discards(monkeypatch, answer):
    editor, app = draft_editor()
    ask = Mock(return_value=answer)
    warning = Mock()
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.askyesno", ask)
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.showwarning", warning)
    assert editor.flush_or_discard() is answer
    ask.assert_called_once()
    warning.assert_not_called()
    assert app._populate.called is answer


def test_discarding_an_unlocked_code_draft_relocks_it_from_the_focus():
    editor, app = draft_editor()
    editor.discard_draft()
    app._populate.assert_called_once_with(app.selected)
    app._code_tab.discard.assert_called_once_with()


def test_save_and_select_away_still_warn_and_refuse(monkeypatch):
    editor, app = draft_editor()
    ask = Mock()
    warning = Mock()
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.askyesno", ask)
    monkeypatch.setattr("hoi4cm.ui.focus_editor.messagebox.showwarning", warning)
    assert not editor.flush()
    assert not editor.close()
    assert warning.call_count == 2
    ask.assert_not_called()
    app._populate.assert_not_called()


@pytest.mark.parametrize("answer", [True, False])
def test_closing_the_app_asks_about_an_invalid_draft(monkeypatch, answer):
    editor, app = draft_editor()
    app._focus_editor = editor
    app._is_dirty = lambda: False
    app._lifecycle = Mock(begin_close=Mock(return_value=False))
    monkeypatch.setattr(
        "hoi4cm.ui.focus_editor.messagebox.askyesno", Mock(return_value=answer)
    )
    main.App._on_app_close(cast(main.App, app))
    assert app._lifecycle.begin_close.called is answer
    assert app._populate.called is answer
