"""Every way to give a focus another ID changes the script of the loaded trees, too."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import fields
from types import MethodType, SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest
from ui_fakes import AppFake

import hoi4cm.app as m
from hoi4cm.focus_tree import build_focuses, build_tree_document, parse_focus_tree
from hoi4cm.focus_tree.export import export_main_tree
from hoi4cm.focus_tree.rename import Renames
from hoi4cm.models import Focus, FocusSidebarValues
from hoi4cm.ui import rename_everywhere
from hoi4cm.ui.rename_everywhere import RenameWindow

_FILE = """focus_tree = {
	id = TST_tree
	country = {
		factor = 0
		modifier = {
			add = 10
			has_completed_focus = TST_old
		}
	}
	shortcut = {
		name = TST_old
		target = TST_old
	}
	shared_focus = TST_shared

	# Above the focus
	focus = {
		id = TST_old
		icon = GFX_goal
		x = 1
		y = 1
		cost = 5
		available = {
			NOT = { has_completed_focus = TST_old }
		}
		completion_reward = {
			log = "[GetDateText]: [Root.GetName]: Focus TST_old"
			add_ideas = TST_old
		}
	}

	focus = {
		id = TST_other
		icon = GFX_goal
		x = 1
		y = 1
		cost = 5
		relative_position_id = TST_old
		prerequisite = { focus = TST_old }
		bypass = {
			has_completed_focus = TST_old
		}
		completion_reward = {
			complete_national_focus = TST_old
			log = "[GetDateText]: [Root.GetName]: Focus TST_other"
		}
	}

	focus = {
		id = TST_third
		icon = GFX_goal
		x = 5
		y = 1
		cost = 5
		available = {
			has_completed_focus = TST_old
		}
	}
}
"""


@pytest.fixture
def app():
    parsed = parse_focus_tree(_FILE, "TST.txt")
    fake: Any = AppFake(build_focuses(parsed, tree_idx=0))
    fake.workspace.main_tree = build_tree_document(parsed, "main", "TST.txt")
    for name in ("_push_undo", "_restore_extra_tree_state"):
        setattr(fake, name, MethodType(getattr(m.App, name), fake))
    fake.focus_get = lambda: None
    return fake


def _focus(app: Any, name: str) -> Focus:
    return app.focuses.by_name[name]


def _exported(app: Any) -> str:
    info = app.workspace.main_tree.script_info()
    return export_main_tree([*app.focuses.values()], info, focus_lookup=app.focuses)


def _type(app: Any, focus: Focus, **changes: Any) -> None:
    """Select ``focus`` and type ``changes`` into the form."""
    app.selected = focus
    shown = {
        field.name: getattr(focus, field.name) for field in fields(FocusSidebarValues)
    }
    shown |= {
        name: text.strip() for name, text in shown.items() if isinstance(text, str)
    }
    shown["ai_will_do_raw"] = shown["ai_will_do_raw"] or f"base = {focus.ai_will_do}"
    values = FocusSidebarValues(**{**shown, "offsets": (), **changes})
    app._read_sidebar_values = lambda: values


def _save_form(app: Any, old: str, new: str) -> None:
    _type(app, _focus(app, old), name=new)
    m.App._apply(app)


def _leave_form(app: Any, old: str, new: str) -> None:
    _type(app, _focus(app, old), name=new)
    m.App._autosave(app)


def _edit_code(app: Any, old: str, new: str) -> None:
    focus = _focus(app, old)
    code = m.App._build_focus_code(app, focus)
    assert f"id = {old}" in code
    m.App._apply_focus_code(app, focus, code.replace(f"id = {old}", f"id = {new}", 1))


def _rename_prefix(app: Any, old: str, new: str) -> None:
    rename_everywhere.rename_prefix(app, old, new)


type Rename = Callable[[Any, str, str], None]
_IN_THE_FORM = [_save_form, _leave_form]


@pytest.fixture
def warned(monkeypatch):
    shown: list[str] = []
    for name in ("showwarning", "showinfo", "showerror"):
        monkeypatch.setattr(
            f"tkinter.messagebox.{name}", lambda _title, text, **_kw: shown.append(text)
        )
    return shown


@pytest.mark.parametrize("rename", [*_IN_THE_FORM, _edit_code, _rename_prefix])
def test_the_script_of_the_tree_follows_a_new_id(app, warned, rename: Rename):
    before = _exported(app)
    after = before.replace("TST_old", "TST_new")
    after = after.replace("add_ideas = TST_new", "add_ideas = TST_old")
    assert before.count("TST_old") == 12

    rename(app, "TST_old", "TST_new")

    assert _exported(app) == after
    app._refresh_tree_meta_panel.assert_called_once_with()
    m.App._undo(cast(m.App, app))
    assert _exported(app) == before
    m.App._redo(cast(m.App, app))
    assert _exported(app) == after


def test_a_rename_in_the_form_fills_the_form_again(app):
    """Its script fields still have the old ID, and the next save would write that."""
    _type(app, _focus(app, "TST_old"), name="TST_new")

    m.App._autosave(app)

    app._populate.assert_called_once_with(app.selected)
    app._populate.reset_mock()
    _type(app, _focus(app, "TST_new"), name="TST_new", cost=7)
    m.App._autosave(app)
    app._populate.assert_not_called()


def test_a_tree_rename_undone_after_save_as_keeps_the_project_file(app, warned):
    app._last_project_path = "first.json"
    _rename_prefix(app, "TST_old", "TST_new")
    app._last_project_path = "second.json"

    m.App._undo(app)

    assert app._last_project_path == "second.json"


@pytest.mark.parametrize("rename", _IN_THE_FORM)
def test_the_form_refuses_the_id_of_another_focus(app, warned, rename: Rename):
    before = _exported(app)

    rename(app, "TST_old", "TST_other")

    assert _exported(app) == before
    assert len(app._undo_stack) == 0
    if rename is _save_form:
        assert warned == ["Another focus already has this id."]


def test_leaving_the_form_keeps_the_other_edits_beside_a_taken_id(app):
    _type(app, _focus(app, "TST_old"), name="TST_other", cost=7)

    m.App._autosave(app)

    assert (app.selected.name, app.selected.cost) == ("TST_old", 7)


def test_the_timer_saves_the_form_without_a_half_typed_id(app):
    _type(app, _focus(app, "TST_old"), name="TST_ne", cost=7)

    m.App._autosave(app, keep_id=True)

    assert (app.selected.name, app.selected.cost) == ("TST_old", 7)


def test_the_code_tab_refuses_the_id_of_another_focus(app, monkeypatch):
    before = _exported(app)
    errors: list[str] = []
    monkeypatch.setattr(m, "report_error", lambda text, *_a, **_kw: errors.append(text))

    _edit_code(app, "TST_old", "TST_other")

    assert _exported(app) == before
    assert len(app._undo_stack) == 0
    assert "Another focus already has this id." in errors[0]


def test_a_duplicate_logs_its_own_id(app):
    app.selected = _focus(app, "TST_old")
    app._redraw_now = Mock()

    m.App._duplicate_focus(app)

    code = m.App._build_focus_code(app, _focus(app, "TST_old_copy"))
    assert '[Root.GetName]: Focus TST_old_copy"' in code
    assert "NOT = { has_completed_focus = TST_old_copy }" in code
    assert "add_ideas = TST_old\n" in code
    original = m.App._build_focus_code(app, _focus(app, "TST_old"))
    assert '[Root.GetName]: Focus TST_old"' in original


def _mod(app: Any, *focus_ids: str) -> None:
    app.index.loaded, app.index.root = True, "mod"
    app.index.focus_ids = [*focus_ids]


def test_the_form_knows_which_id_the_mod_still_has(app):
    def old_id(name: str, typed: str) -> str:
        app.selected = _focus(app, name)
        app._fv_name = Mock(get=lambda: typed)
        return m.App._old_id_in_mod(app)

    assert old_id("TST_old", "TST_new") == ""  # no mod
    _mod(app, "TST_old")
    assert old_id("TST_old", "TST_old ") == ""
    assert old_id("TST_old", "") == ""
    assert old_id("TST_old", "TST_new") == "TST_old"
    assert old_id("TST_other", "TST_new") == ""  # not in the mod

    _save_form(app, "TST_old", "TST_new")
    app.index.focus_ids = ["TST_new"]  # after an export of the tree

    assert old_id("TST_new", "TST_new") == "TST_old"
    assert old_id("TST_new", "TST_newer") == "TST_old"
    assert old_id("TST_new", "TST_old") == ""
    app.selected = None
    assert m.App._old_id_in_mod(app) == ""


def _window(app: Any, **renames: str) -> Any:
    """The window for the first one of these focuses."""
    focus = _focus(app, [*renames][0])
    return SimpleNamespace(
        app=app,
        _focus=focus,
        _renames=Renames(renames),
        _mod_root="mod",
        _loaded_paths=[],
    )


def test_the_window_refuses_an_id_that_another_focus_has_or_had(app):
    _mod(app, "TST_old", "TST_other")
    _save_form(app, "TST_other", "TST_new")

    problems = {
        new: RenameWindow._problem(_window(app, TST_old=new))
        for new in ("TST_new", "TST_other", "TST_old", "TST_free")
    }

    assert problems == {
        "TST_new": "duplicate",
        "TST_other": "duplicate",  # The files of the mod still have it.
        "TST_old": "unchanged",
        "TST_free": "",
    }


def test_the_search_knows_which_new_ids_an_export_has_written(app, monkeypatch):
    plan = Mock()
    monkeypatch.setattr(rename_everywhere, "plan_focus_rename", plan)
    monkeypatch.setattr(rename_everywhere, "reference_files", Mock())
    _mod(app, "TST_other", "TST_elsewhere")
    window = _window(
        app, TST_old="TST_other", TST_other="TST_third", TST_third="TST_elsewhere"
    )

    RenameWindow._search(window, window._renames)()

    assert plan.call_args.kwargs["exported"] == {"TST_other"}


@pytest.mark.parametrize("mod_ids", [None, ["TST_elsewhere"], ["TST_old"]])
def test_bulk_rename_offers_to_change_the_files_that_have_the_old_ids(
    app, warned, monkeypatch, mod_ids
):
    opened = Mock()
    monkeypatch.setattr(rename_everywhere, "RenameWindow", opened)
    if mod_ids:
        _mod(app, *mod_ids)

    _rename_prefix(app, "TST_o", "NEW_")

    assert [*app.focuses.names] == ["NEW_ld", "NEW_ther", "TST_third"]
    if mod_ids == ["TST_old"]:
        (_app, _title, text, renames), _options = opened.call_args
        assert (text, renames) == ("Renamed 2 focus IDs.", {"TST_old": "NEW_ld"})
        assert warned == []
    else:
        opened.assert_not_called()
        assert warned == ["Renamed 2 focus IDs."]
