"""Integration tests for the monolith's focus-tree import shell."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest

import hoi4_content_maker as m
import hoi4cm.focus_tree.parse as parse_module
from hoi4cm.models import Focus, FocusDocument


def _shell():
    old_focus = Focus(id=1)
    old_focus.name = "OLD_focus"
    app = SimpleNamespace(
        cv=SimpleNamespace(delete=Mock()),
        focuses=FocusDocument([old_focus]),
        selected=old_focus,
        _lines=set(),
        _grid_item=None,
        _grid_key=None,
        _grid_img=None,
        _extra_trees=[],
        _tree_id=SimpleNamespace(set=Mock()),
        _cfp_x_var=SimpleNamespace(set=Mock()),
        _cfp_y_var=SimpleNamespace(set=Mock()),
        _default_focus_prefix="",
        _tree_country_tag="OLD",
        _begin_document_generation=Mock(),
        _reset_canvas_bounds=Mock(),
        _invalidate_tree_badges=Mock(),
        _refresh_loaded_trees_panel=Mock(),
        _hide_form=Mock(),
        _clear_interaction_state=Mock(),
        _update_title=Mock(),
        _detect_and_apply_tag=Mock(),
        _refresh_tree_meta_panel=Mock(),
        _redraw=Mock(),
        _invalidate_focus_list_structure=Mock(),
        _fit_all=Mock(),
        _hint=Mock(),
        _import_generation=0,
        _confirm_discard=Mock(return_value=True),
        _push_undo=Mock(),
        _last_project_path="old-project.json",
    )
    return app, old_focus


def _patch_import_ui(monkeypatch, warnings, infos):
    monkeypatch.setattr(m.filedialog, "askopenfilename", lambda **_kwargs: "new.txt")
    monkeypatch.setattr(
        m,
        "progress_modal",
        lambda *_args, **_kwargs: SimpleNamespace(close=lambda: None),
    )
    monkeypatch.setattr(
        m.messagebox,
        "showwarning",
        lambda *args, **_kwargs: warnings.append(args),
    )
    monkeypatch.setattr(
        m.messagebox,
        "showinfo",
        lambda *args, **_kwargs: infos.append(args),
    )

    def run_background(_app, work, on_done, on_error=None, **_kwargs):
        try:
            result = work()
        except Exception as exc:  # noqa: BLE001
            if on_error is None:
                raise
            on_error(exc)
        else:
            on_done(result)

    monkeypatch.setattr(m, "run_bg", run_background)


def _write_tree(path):
    path.write_text(
        "focus_tree = {\n"
        "\tid = NEW_tree\n"
        "\tfocus = {\n"
        "\t\tid = TST_new_focus\n"
        "\t\tx = 0\n"
        "\t\ty = 0\n"
        "\t}\n"
        "}\n",
        encoding="utf-8",
    )


def _configure_mod(monkeypatch, tmp_path, app, old_focus, old_loc):
    focus_path = tmp_path / "new.txt"
    _write_tree(focus_path)
    loc_path = tmp_path / "localisation" / "english" / "MD_focus_TST_l_english.yml"
    loc_path.parent.mkdir(parents=True)
    loc_path.write_text("l_english:\n", encoding="utf-8")
    monkeypatch.setattr(m, "detect_loc_file", lambda *_args, **_kwargs: str(loc_path))
    app.index = SimpleNamespace(loaded=True, root=str(tmp_path))
    app.app_config = SimpleNamespace(loc_language="english")
    app.edit_focus_file = str(old_focus)
    app.edit_loc_file = str(old_loc)
    return focus_path, loc_path


def test_import_budget_failure_preserves_targets_and_model(tmp_path, monkeypatch):
    old_focus = tmp_path / "old.txt"
    old_loc = tmp_path / "old.yml"
    app, old_model_focus = _shell()
    focus_path, _loc_path = _configure_mod(
        monkeypatch, tmp_path, app, old_focus, old_loc
    )
    warnings: list[tuple[Any, ...]] = []
    infos: list[tuple[Any, ...]] = []
    _patch_import_ui(monkeypatch, warnings, infos)
    monkeypatch.setattr(
        m.filedialog, "askopenfilename", lambda **_kwargs: str(focus_path)
    )
    monkeypatch.setattr(parse_module, "MAX_RAW_BLOCK_RESCANS", 0)

    m.App._import_txt(cast(m.App, app))

    assert app.edit_focus_file == str(old_focus)
    assert app.edit_loc_file == str(old_loc)
    assert list(app.focuses.values()) == [old_model_focus]
    assert app._last_project_path == "old-project.json"
    assert warnings and "parse budget exhausted" in warnings[0][1]
    assert infos == []


def test_import_success_assigns_targets_after_build(tmp_path, monkeypatch):
    old_focus = tmp_path / "old.txt"
    old_loc = tmp_path / "old.yml"
    app, _old_model_focus = _shell()
    focus_path, loc_path = _configure_mod(
        monkeypatch, tmp_path, app, old_focus, old_loc
    )
    warnings: list[tuple[Any, ...]] = []
    infos: list[tuple[Any, ...]] = []
    _patch_import_ui(monkeypatch, warnings, infos)
    monkeypatch.setattr(
        m.filedialog, "askopenfilename", lambda **_kwargs: str(focus_path)
    )

    m.App._import_txt(cast(m.App, app))

    assert app.edit_focus_file == str(focus_path)
    assert app.edit_loc_file == str(loc_path)
    assert [focus.name for focus in app.focuses.values()] == ["TST_new_focus"]
    assert app._last_project_path is None
    assert warnings == []
    # The result is a status bar hint, not a modal (#536).
    assert infos == []
    app._hint.assert_called_once()


def test_import_links_the_trees_own_localisation_file(tmp_path, monkeypatch):
    """#584: another country's shared focus, listed first, does not pick the file."""
    detect = m.detect_loc_file
    app, _old_model_focus = _shell()
    focus_path, own_loc = _configure_mod(monkeypatch, tmp_path, app, "", "")
    monkeypatch.setattr(m, "detect_loc_file", detect)
    focus_path.write_text(
        "focus_tree = { id = new_tree shared_focus = CHI_treaty "
        "focus = { id = TST_new_focus } }",
        encoding="utf-8",
    )
    own_loc.write_text('l_english:\n TST_new_focus: "Own"\n', encoding="utf-8")
    other_loc = own_loc.with_name("MD_focus_CHI_l_english.yml")
    other_loc.write_text('l_english:\n CHI_treaty: "Other"\n', encoding="utf-8")
    _patch_import_ui(monkeypatch, [], [])

    m.App._import_txt(cast(m.App, app), path=str(focus_path))

    [focus] = app.focuses.values()
    assert focus.loc_name == "Own"
    assert app.edit_loc_file == str(own_loc)


@pytest.mark.parametrize(
    "ai_clause",
    [
        "ai_will_do = 1e999",
        "ai_will_do = { base = -1e999 modifier = { factor = 2 has_war = yes } }",
    ],
)
def test_import_nonfinite_ai_commits_the_built_document(
    tmp_path, monkeypatch, ai_clause
):
    app, _old_model_focus = _shell()
    focus_path, loc_path = _configure_mod(
        monkeypatch, tmp_path, app, tmp_path / "old.txt", tmp_path / "old.yml"
    )
    focus_path.write_text(
        "focus_tree = { id = NEW_tree focus = { id = TST_new_focus "
        f"{ai_clause} }} }}",
        encoding="utf-8",
    )
    warnings: list[tuple[Any, ...]] = []
    infos: list[tuple[Any, ...]] = []
    _patch_import_ui(monkeypatch, warnings, infos)
    monkeypatch.setattr(
        m.filedialog, "askopenfilename", lambda **_kwargs: str(focus_path)
    )

    m.App._import_txt(cast(m.App, app))

    [focus] = app.focuses.values()
    assert focus.name == "TST_new_focus"
    assert focus.ai_will_do == 1
    assert app.edit_focus_file == str(focus_path)
    assert app.edit_loc_file == str(loc_path)
    assert app._last_project_path is None
    assert warnings == []
    assert infos == []
    app._hint.assert_called_once()
