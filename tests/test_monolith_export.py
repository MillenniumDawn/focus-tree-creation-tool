"""Tests for the monolith's Tk shells around the export-plan pipeline."""

import os
from collections.abc import Callable
from types import MethodType, SimpleNamespace
from typing import Any

import pytest
from tree_fakes import extra_tree, live_workspace

import hoi4cm.app as m
import hoi4cm.core.logger as logmod
from hoi4cm.core.app_config import AppConfig
from hoi4cm.focus_tree.export_plan import execute_export_plans
from hoi4cm.mod.index import ModIndex, ScanSettings
from hoi4cm.mod.workspace_files import WorkspaceFiles
from hoi4cm.models import FocusDocument
from hoi4cm.ui.sprite_images import SpriteImageCache


@pytest.fixture
def dialogs(monkeypatch):
    captured = SimpleNamespace(info=[], warning=[], error=[])
    monkeypatch.setattr(
        m.messagebox, "showinfo", lambda *args, **_kwargs: captured.info.append(args)
    )
    monkeypatch.setattr(
        m.messagebox,
        "showwarning",
        lambda *args, **_kwargs: captured.warning.append(args),
    )
    monkeypatch.setattr(
        m.messagebox, "showerror", lambda *args, **_kwargs: captured.error.append(args)
    )
    monkeypatch.setattr(
        m.filedialog,
        "asksaveasfilename",
        lambda **_kwargs: pytest.fail("export must reuse the edit target, not prompt"),
    )
    logmod.clear_errors()
    yield captured
    logmod.clear_errors()


_TREE_IN_MOD = """focus_tree = {
	id = TST_focus_tree
	focus = { id = TST_old } # the user's real tree
}
"""


@pytest.fixture
def mod_files(tmp_path, monkeypatch):
    focus_file = tmp_path / "common" / "national_focus" / "05_TST.txt"
    loc_file = tmp_path / "localisation" / "english" / "MD_focus_TST_l_english.yml"
    focus_file.parent.mkdir(parents=True)
    loc_file.parent.mkdir(parents=True)
    focus_file.write_text(_TREE_IN_MOD, encoding="utf-8")
    loc_file.write_text("l_english:\n", encoding="utf-8-sig")
    index = ModIndex()
    index.root = str(tmp_path)
    return SimpleNamespace(
        root=tmp_path,
        focus=focus_file,
        loc=loc_file,
        index=index,
        focus_target=str(focus_file),
        loc_target=str(loc_file),
    )


class _App:
    _make_extra_export_plan: Callable[..., Any]
    _make_main_export_plan: Callable[..., Any]
    _run_export_plans: Any = None

    def _begin_document_generation(self):
        pass

    def _invalidate_canvas_sprites(self, names):
        pass

    def __init__(self, focuses, *, mod_files):
        self.index = mod_files.index
        self.app_config = AppConfig()
        self.images = SpriteImageCache()
        self.workspace = live_workspace(
            focuses, tree_id="TST_focus_tree", file_path=mod_files.focus_target
        )
        self.edit_loc_file = mod_files.loc_target
        self.note_mod_file_written = MethodType(m.App.note_mod_file_written, self)
        self.selected = None
        self._tree_badge_table = None

    @property
    def focuses(self):
        return self.workspace.focuses


_focus_document = FocusDocument()


def _focus(name, x=0, y=0):
    focus = _focus_document.new_focus(x, y)
    focus.name = name
    focus.tree_idx = 0
    return focus


def _custom_icon(mod_files):
    """Add the icon ``custom`` to the mod, without a sprite that declares it."""
    image = mod_files.root / "gfx" / "interface" / "goals" / "custom.dds"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")


def _scan_graphics(mod_files):
    mod_files.index.scan(str(mod_files.root), ScanSettings(use_cache=False))


def _bind_export_shells(app):
    app._focus_gfx_export = MethodType(m.App._focus_gfx_export, app)
    app._make_main_export_plan = MethodType(m.App._make_main_export_plan, app)
    app._make_extra_export_plan = MethodType(m.App._make_extra_export_plan, app)
    app._apply_export_results = MethodType(m.App._apply_export_results, app)

    def run_export_plans(plans, on_done, *, title):
        results = execute_export_plans(plans, WorkspaceFiles().write_texts)
        on_done(results)
        return results

    app._run_export_plans = run_export_plans
    app._autosave = lambda: None


def _export(app, **kwargs):
    _bind_export_shells(app)
    return MethodType(m.App._export, app)(**kwargs)


def _export_extra_tree(app, index, **kwargs):
    _bind_export_shells(app)
    return MethodType(m.App._export_extra_tree, app)(index, **kwargs)


def _fail_replace(monkeypatch, message="No space left on device"):
    monkeypatch.setattr(
        "hoi4cm.mod.workspace_files.os.replace",
        lambda *_args: (_ for _ in ()).throw(OSError(message)),
    )


def test_export_writes_both_tracked_files(dialogs, mod_files):
    _export(_App([_focus("TST_root")], mod_files=mod_files))

    assert "TST_root" in mod_files.focus.read_text(encoding="utf-8")
    assert "TST_root" in mod_files.loc.read_text(encoding="utf-8-sig")
    assert len(dialogs.info) == 1
    assert dialogs.error == []


def test_export_reprompts_for_targets_outside_loaded_mod(
    dialogs, mod_files, monkeypatch
):
    outside_focus = mod_files.root.parent / "outside.txt"
    outside_loc = mod_files.root.parent / "outside.yml"
    outside_focus.write_text("user file\n", encoding="utf-8")
    outside_loc.write_text("user file\n", encoding="utf-8")
    chosen_focus = mod_files.root / "common" / "national_focus" / "new.txt"
    prompts = []
    mod_files.focus_target = str(outside_focus)
    mod_files.loc_target = str(outside_loc)
    monkeypatch.setattr(
        m.filedialog,
        "asksaveasfilename",
        lambda **kwargs: prompts.append(kwargs) or str(chosen_focus),
    )

    app = _App([_focus("TST_root")], mod_files=mod_files)
    _bind_export_shells(app)
    plan = app._make_main_export_plan(
        list(app.focuses.values()),
        dict(app.focuses),
        {"TST_root": next(iter(app.focuses.values()))},
        show_dialog=False,
    )

    assert plan is not None
    assert plan.focus_path == str(chosen_focus)
    assert plan.loc_path == str(
        mod_files.root / "localisation" / "english" / "TST_focus_l_english.yml"
    )
    assert len(prompts) == 1


def test_extra_export_reprompts_without_a_mod_root(dialogs, mod_files, monkeypatch):
    focus = _focus("TST_shared")
    focus.tree_idx = 1
    app = _App([focus], mod_files=mod_files)
    app.workspace.extra_trees = [
        extra_tree(
            "TST_shared_focuses",
            file_path=str(mod_files.focus),
            country_tag="TST",
            had_wrapper=False,
        )
    ]
    chosen = mod_files.root / "new_shared.txt"
    prompts = []
    app.index.root = None
    monkeypatch.setattr(
        m.filedialog,
        "asksaveasfilename",
        lambda **kwargs: prompts.append(kwargs) or str(chosen),
    )

    _bind_export_shells(app)
    plan = app._make_extra_export_plan(
        1,
        [focus],
        dict(app.focuses),
        {focus.name: focus},
        show_dialog=False,
    )

    assert plan is not None
    assert plan.focus_path == str(chosen)
    assert len(prompts) == 1


def test_default_localisation_filename_is_generic(mod_files, monkeypatch):
    mod_files.focus_target = ""
    mod_files.loc_target = ""
    focus_path = mod_files.root / "common" / "national_focus" / "05_TST.txt"
    monkeypatch.setattr(
        m.filedialog,
        "asksaveasfilename",
        lambda **_kwargs: str(focus_path),
    )

    app = _App([_focus("TST_root")], mod_files=mod_files)
    _bind_export_shells(app)
    focuses = list(app.focuses.values())
    names = {focus.name: focus for focus in focuses}
    plan = app._make_main_export_plan(focuses, app.focuses, names, show_dialog=False)

    assert plan is not None
    assert plan.loc_path.endswith("TST_focus_l_english.yml")


def test_export_accepts_custom_focus_icon_declaration(dialogs, mod_files, monkeypatch):
    _custom_icon(mod_files)
    _scan_graphics(mod_files)
    questions = []

    def accept(_title, question, **_kwargs):
        questions.append(question)
        return True

    monkeypatch.setattr(m.messagebox, "askyesno", accept)

    focus = _focus("TST_root")
    focus.gfx = "GFX_focus_custom"
    vanilla = _focus("TST_child")
    vanilla.gfx = "GFX_focus_of_the_base_game"
    _export(_App([focus, vanilla], mod_files=mod_files))

    gfx = mod_files.root / "interface" / "TST_focus.gfx"
    assert gfx.exists()
    assert 'name = "GFX_focus_custom"' in gfx.read_text()
    assert 'texturefile = "gfx/interface/goals/custom.dds"' in gfx.read_text()
    assert mod_files.index.graphics_catalog.declares("GFX_focus_custom")
    (question,) = questions
    assert "GFX_focus_custom" in question
    assert "GFX_focus_of_the_base_game" not in question


def test_noninteractive_export_does_not_prompt_for_custom_focus_icon(
    dialogs, mod_files, monkeypatch
):
    _custom_icon(mod_files)
    _scan_graphics(mod_files)
    monkeypatch.setattr(
        m.messagebox,
        "askyesno",
        lambda *_args, **_kwargs: pytest.fail("noninteractive export prompted"),
    )

    focus = _focus("TST_root")
    focus.gfx = "GFX_focus_custom"
    _export(_App([focus], mod_files=mod_files), show_dialog=False)

    assert not (mod_files.root / "interface" / "TST_focus.gfx").exists()


def test_export_declining_custom_focus_icon_declaration_leaves_no_gfx_file(
    dialogs, mod_files, monkeypatch
):
    _custom_icon(mod_files)
    _scan_graphics(mod_files)
    monkeypatch.setattr(m.messagebox, "askyesno", lambda *_args, **_kwargs: False)

    focus = _focus("TST_root")
    focus.gfx = "GFX_focus_custom"
    _export(_App([focus], mod_files=mod_files))

    assert not (mod_files.root / "interface" / "TST_focus.gfx").exists()


def test_export_does_not_prompt_for_an_icon_the_mod_declares(
    dialogs, mod_files, monkeypatch
):
    gfx = mod_files.root / "interface" / "flags.gfx"
    gfx.parent.mkdir(parents=True)
    gfx.write_text(
        'spriteTypes = { spriteType = { name = "a_flag" '
        'texturefile = "gfx/flags/a.dds" } }\n'
    )
    _scan_graphics(mod_files)
    monkeypatch.setattr(
        m.messagebox,
        "askyesno",
        lambda *_args, **_kwargs: pytest.fail("prompted for a declared icon"),
    )

    focus = _focus("TST_root")
    focus.gfx = "a_flag"
    _export(_App([focus], mod_files=mod_files))

    assert not (mod_files.root / "interface" / "TST_focus.gfx").exists()


def test_export_deduplicates_an_icon_declared_since_the_scan(
    dialogs, mod_files, monkeypatch
):
    _custom_icon(mod_files)
    _scan_graphics(mod_files)
    gfx = mod_files.root / "interface" / "TST_focus.gfx"
    gfx.parent.mkdir(parents=True)
    gfx.write_text(
        "spriteTypes = {\n"
        '\tspriteType = { name = "GFX_focus_custom" '
        'texturefile = "gfx/interface/goals/custom.dds" }\n'
        "}\n"
    )
    monkeypatch.setattr(m.messagebox, "askyesno", lambda *_args, **_kwargs: True)

    focus = _focus("TST_root")
    focus.gfx = "GFX_focus_custom"
    _export(_App([focus], mod_files=mod_files))

    assert gfx.read_text().count('name = "GFX_focus_custom"') == 1


def test_export_does_not_ask_about_an_icon_without_a_file(
    dialogs, mod_files, monkeypatch
):
    _scan_graphics(mod_files)
    monkeypatch.setattr(
        m.messagebox,
        "askyesno",
        lambda *_args, **_kwargs: pytest.fail("there is nothing to declare"),
    )

    focus = _focus("TST_root")
    focus.gfx = "GFX_focus_of_the_base_game"
    _export(_App([focus], mod_files=mod_files))

    assert not (mod_files.root / "interface" / "TST_focus.gfx").exists()


def test_failed_export_leaves_the_tracked_files_untouched(
    dialogs, mod_files, monkeypatch
):
    app = _App([_focus("TST_root")], mod_files=mod_files)
    tree_before = mod_files.focus.read_text(encoding="utf-8")
    loc_before = mod_files.loc.read_text(encoding="utf-8-sig")
    _fail_replace(monkeypatch)

    _export(app)

    assert mod_files.focus.read_text(encoding="utf-8") == tree_before
    assert mod_files.loc.read_text(encoding="utf-8-sig") == loc_before
    assert list(mod_files.focus.parent.glob(".*.tmp")) == []
    assert list(mod_files.loc.parent.glob(".*.tmp")) == []


def test_failed_export_reports_instead_of_raising(dialogs, mod_files, monkeypatch):
    _fail_replace(monkeypatch, "Permission denied")

    _export(_App([_focus("TST_root")], mod_files=mod_files))

    assert len(dialogs.error) == 1
    assert "05_TST.txt" in dialogs.error[0][1]
    assert "Permission denied" in dialogs.error[0][1]
    assert dialogs.info == []
    assert len(logmod.get_error_entries()) == 1


def test_export_does_not_apply_half_the_pair(dialogs, mod_files, monkeypatch):
    app = _App([_focus("TST_root")], mod_files=mod_files)
    tree_before = mod_files.focus.read_text(encoding="utf-8")
    real_replace = m.os.replace
    calls = []

    def failing_replace(source, target):
        calls.append(target)
        if len(calls) == 1:
            return real_replace(source, target)
        raise OSError("disk full")

    monkeypatch.setattr("hoi4cm.mod.workspace_files.os.replace", failing_replace)

    _export(app)

    assert len(calls) == 2, "both files must be attempted as one group"
    assert mod_files.focus.read_text(encoding="utf-8") == tree_before
    assert len(dialogs.error) == 1


def test_failed_extra_tree_export_keeps_the_source_file(
    dialogs, mod_files, tmp_path, monkeypatch
):
    shared = tmp_path / "MD_shared_focuses.txt"
    shared.write_text("shared_focus = { # real content }\n", encoding="utf-8")
    focus = _focus("TST_shared")
    focus.tree_idx = 1
    app = _App([focus], mod_files=mod_files)
    app.workspace.extra_trees = [
        extra_tree(file_path=str(shared), country_tag="TST", had_wrapper=False)
    ]
    app.index.loaded = False
    app.index.root = str(tmp_path)
    _fail_replace(monkeypatch)

    _export_extra_tree(app, 1)

    assert shared.read_text(encoding="utf-8") == "shared_focus = { # real content }\n"
    assert len(dialogs.error) == 1
    assert "MD_shared_focuses.txt" in dialogs.error[0][1]


def test_run_export_plans_uses_document_scope_and_closes_modal(monkeypatch, mod_files):
    app = _App([_focus("TST_root")], mod_files=mod_files)
    _bind_export_shells(app)
    plan = MethodType(m.App._make_main_export_plan, app)(
        list(app.focuses.values()),
        dict(app.focuses),
        {"TST_root": next(iter(app.focuses.values()))},
        show_dialog=False,
    )
    modal = SimpleNamespace(closed=False)
    calls = []

    monkeypatch.setattr(
        m,
        "progress_modal",
        lambda _app, _title: SimpleNamespace(
            set_text=lambda _text: None,
            set_fraction=lambda _fraction: None,
            close=lambda: setattr(modal, "closed", True),
        ),
    )
    monkeypatch.setattr(m, "make_progress", lambda _app, callback, **_kwargs: callback)

    def run_background(_app, work, on_done, **kwargs):
        calls.append(kwargs)
        on_done(work())

    monkeypatch.setattr(m, "run_bg", run_background)

    results = []
    MethodType(m.App._run_export_plans, app)(
        [plan],
        results.extend,
        title="Export",
    )

    assert results[0].ok
    assert modal.closed
    assert len(calls) == 1
    assert calls[0]["scope"] == "document"
    assert callable(calls[0]["on_error"])


def _plans(app):
    """What "Save All Trees" would export."""
    _bind_export_shells(app)
    plans = []
    app._run_export_plans = lambda queued, _on_done, *, title: plans.extend(queued)
    MethodType(m.App._save_all_trees, app)()
    return plans


@pytest.mark.parametrize(
    ("name", "text", "language", "is_kept"),
    [
        ("MD_focus_TST_l_english.yml", "l_english:\n", "english", True),
        ("MD_focus_TST_l_english.yml", "l_english:\n", "german", False),
        ("names.yml", "", "german", True),  # the user chose it
        ("names.yml", "l_german:\n", "german", True),
        ("names.yml", "l_english:\n", "german", False),
    ],
)
def test_texts_go_into_a_file_of_the_language(mod_files, name, text, language, is_kept):
    path = mod_files.loc.with_name(name)
    path.write_text(text, encoding="utf-8")
    app = _App([_focus("TST_main")], mod_files=mod_files)
    app.edit_loc_file = str(path)
    app.app_config.loc_language = language
    [plan] = _plans(app)
    german = mod_files.root / "localisation" / "german" / "TST_focus_l_german.yml"
    assert plan.loc_path == str(path if is_kept else german)
    assert plan.finds_loc_file is not is_kept
    assert (plan.loc_language, plan.mod_root) == (language, str(mod_files.root))


def test_an_exported_shared_tree_takes_its_texts_along(dialogs, mod_files, tmp_path):
    shared = tmp_path / "MD_shared_focuses.txt"
    extra = _focus("TST_shared")
    extra.tree_idx = 1
    extra.loc_name = "Shared"
    app = _App([extra], mod_files=mod_files)
    app.workspace.extra_trees = [
        extra_tree("TST_shared_focuses", file_path=str(shared), had_wrapper=False)
    ]
    shared.write_text("", encoding="utf-8")
    _export_extra_tree(app, 1)
    loc_file = mod_files.loc.with_name("MD_shared_focuses_l_english.yml")
    assert ' TST_shared: "Shared"\n' in loc_file.read_text(encoding="utf-8-sig")
    [(_title, message)] = dialogs.info
    assert loc_file.name in message
    _export_extra_tree(app, 1)
    assert loc_file.name not in dialogs.info[-1][1]


def test_texts_of_a_shared_tree_outside_a_mod(mod_files, tmp_path, monkeypatch):
    shared = tmp_path / "common" / "national_focus" / "shared.txt"
    extra = _focus("TST_shared")
    extra.tree_idx = 1
    app = _App([extra], mod_files=mod_files)
    app.index.root = None
    app.app_config.loc_language = "german"
    app.workspace.extra_trees = [extra_tree("TST_shared_focuses", had_wrapper=False)]
    monkeypatch.setattr(m.filedialog, "asksaveasfilename", lambda **_options: shared)
    [plan] = _plans(app)
    assert plan.loc_path is None
    extra.desc = "Typed here"
    [plan] = _plans(app)
    assert (plan.mod_root, plan.loc_language) == (str(tmp_path), "german")
    german = tmp_path / "localisation" / "german" / "shared_l_german.yml"
    assert plan.loc_path == str(german)


def test_save_all_uses_one_plan_per_loaded_tree(dialogs, mod_files, tmp_path):
    shared = tmp_path / "MD_shared_focuses.txt"
    shared.write_text("shared_focus = { }\n", encoding="utf-8")
    main = _focus("TST_main")
    extra = _focus("TST_shared")
    extra.tree_idx = 1
    app = _App([main, extra], mod_files=mod_files)
    app.workspace.extra_trees = [
        extra_tree(
            "TST_shared_focuses",
            file_path=str(shared),
            country_tag="TST",
            had_wrapper=False,
        )
    ]
    _bind_export_shells(app)

    MethodType(m.App._save_all_trees, app)()

    assert "TST_main" in mod_files.focus.read_text(encoding="utf-8")
    assert "TST_shared" in shared.read_text(encoding="utf-8")
    assert len(dialogs.info) == 1


def test_save_all_shares_one_lookup_across_plans(dialogs, mod_files, tmp_path):
    shared = tmp_path / "MD_shared_focuses.txt"
    shared.write_text("shared_focus = { }\n", encoding="utf-8")
    main = _focus("TST_main")
    extra = _focus("TST_shared")
    extra.tree_idx = 1
    app = _App([main, extra], mod_files=mod_files)
    app.workspace.extra_trees = [
        extra_tree(
            "TST_shared_focuses",
            file_path=str(shared),
            country_tag="TST",
            had_wrapper=False,
        )
    ]
    captured = []

    def run_export_plans(plans, on_done, *, title):
        captured.extend(plans)
        results = execute_export_plans(plans, WorkspaceFiles().write_texts)
        on_done(results)
        return results

    _bind_export_shells(app)
    app._run_export_plans = run_export_plans
    MethodType(m.App._save_all_trees, app)()

    assert len(captured) == 2
    assert captured[0].focus_lookup is captured[1].focus_lookup
    assert captured[0].focus_name_lookup is captured[1].focus_name_lookup


@pytest.mark.parametrize("export", ["main", "extra", "all"])
def test_an_export_tells_which_files_changed_since_the_last_one(
    dialogs, mod_files, tmp_path, export
):
    shared = tmp_path / "MD_shared_focuses.txt"
    shared.write_text("shared_focus = { }\n", encoding="utf-8")
    main, extra = _focus("TST_main"), _focus("TST_shared")
    extra.tree_idx = 1
    app = _App([main, extra], mod_files=mod_files)
    app.workspace.extra_trees = [
        extra_tree("TST_shared_focuses", file_path=str(shared), had_wrapper=False)
    ]
    _bind_export_shells(app)
    run = {
        "main": lambda: _export(app),
        "extra": lambda: _export_extra_tree(app, 1),
        "all": MethodType(m.App._save_all_trees, app),
    }[export]
    changed = shared if export == "extra" else mod_files.focus

    run()
    text = changed.read_text(encoding="utf-8")
    assert text.count("cost = 10") == 1
    changed.write_text(text.replace("cost = 10", "cost = 20"), encoding="utf-8")
    run()

    first, second = (message for _title, message in dialogs.info)
    assert "These files have changed" not in first
    assert "These files have changed" in second
    assert f"\n  {changed.name}\nImport again" in second
    assert "cost = 20" in changed.read_text(encoding="utf-8")


def _new_tree_app(mod_files):
    """A tree with no file in the mod yet, as after File > New Tree."""
    mod_files.focus_target = ""
    mod_files.loc_target = ""
    return _App([_focus("TST_root")], mod_files=mod_files)


def test_export_to_mod_writes_a_new_tree_without_a_file_dialog(
    dialogs, mod_files, monkeypatch
):
    mod_files.focus.unlink()
    monkeypatch.setattr(
        m.messagebox, "askyesno", lambda *_a, **_k: pytest.fail("nothing to replace")
    )
    app = _new_tree_app(mod_files)

    _export(app, to_mod=True)

    assert "TST_root" in mod_files.focus.read_text(encoding="utf-8")
    assert os.path.samefile(app.workspace.main_tree.file_path, mod_files.focus)
    assert dialogs.error == []


def test_export_to_mod_writes_back_after_the_first_export(
    dialogs, mod_files, monkeypatch
):
    mod_files.focus.unlink()
    monkeypatch.setattr(
        m.messagebox, "askyesno", lambda *_a, **_k: pytest.fail("own file prompted")
    )
    app = _new_tree_app(mod_files)

    _export(app, to_mod=True)
    _export(app, to_mod=True)

    assert "TST_root" in mod_files.focus.read_text(encoding="utf-8")


@pytest.mark.parametrize("replace", [True, False])
def test_export_to_mod_asks_before_replacing_another_file(
    dialogs, mod_files, monkeypatch, replace
):
    asked = []
    monkeypatch.setattr(
        m.messagebox, "askyesno", lambda *args, **_k: asked.append(args) or replace
    )

    _export(_new_tree_app(mod_files), to_mod=True)

    assert len(asked) == 1
    text = mod_files.focus.read_text(encoding="utf-8")
    assert ("TST_root" in text) is replace
    assert ("the user's real tree" in text) is not replace


@pytest.mark.parametrize("replace", [True, False])
@pytest.mark.parametrize("to_mod", [True, False])
def test_an_export_asks_before_it_replaces_another_tree(
    dialogs, mod_files, monkeypatch, to_mod, replace
):
    """Set Edit Targets can pick the file of another country."""
    others = _TREE_IN_MOD.replace("TST", "FRA")
    mod_files.focus.write_text(others, encoding="utf-8")
    app = _App([_focus("TST_root")], mod_files=mod_files)
    asked = []
    monkeypatch.setattr(
        m.messagebox, "askyesno", lambda *args, **_k: asked.append(args) or replace
    )

    _export(app, to_mod=to_mod)

    assert len(asked) == 1
    text = mod_files.focus.read_text(encoding="utf-8")
    assert ("TST_root" in text) is replace
    assert (text == others) is not replace

    _export(app, to_mod=to_mod)
    assert len(asked) == (1 if replace else 2)  # from now on it is this tree's file


def test_export_to_mod_without_a_mod_asks_for_one(dialogs, mod_files):
    app = _new_tree_app(mod_files)
    app.index.root = None

    assert _export(app, to_mod=True) is None
    assert len(dialogs.warning) == 1
    assert "the user's real tree" in mod_files.focus.read_text(encoding="utf-8")
