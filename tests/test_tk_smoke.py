"""Tk smoke: the real App, its dialogs, and the canvas regressions.

The only file allowed to construct Tk. It guards the #45 class of bug, a
missing name that only surfaces on click, and keeps the focus-callback and
wheel-zoom regressions that need a real canvas. It runs in its own process
so Tk objects never share an interpreter with the headless suite:

    xvfb-run -a pytest -m tk
"""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
import time
import tkinter as tk
from functools import partial
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace
from typing import Any, cast

import pytest
from tree_fakes import extra_tree
from ui_fakes import AppFake

import hoi4cm.app as main_mod
from hoi4cm.core import EFFECT_CATS, EFFECT_DEFS, MODIFIER_CATS, MODIFIER_DEFS, tr
from hoi4cm.data import modifier_entries
from hoi4cm.editor.project_codec import read_project
from hoi4cm.editor.workspace_autosave import sibling_autosave_path
from hoi4cm.mod.index import ModIndex, ScanSettings
from hoi4cm.models import Focus, TreeDocument, TreeMetadata
from hoi4cm.ui import canvas as main_canvas
from hoi4cm.ui import settings_dialog, theme, theming
from hoi4cm.ui.block_list import Block, VirtualBlockList
from hoi4cm.ui.canvas import CanvasMixin
from hoi4cm.ui.canvas_scheduler import RedrawChannel
from hoi4cm.ui.canvas_scroll import ScrolledCanvas
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.dialogs import (
    centered_position,
    close_dialog,
    close_work_windows,
    mark_work_window,
    setup_dialog,
)
from hoi4cm.ui.editor_chrome import pending_editor_changes
from hoi4cm.ui.focus_code import CodeTab
from hoi4cm.ui.gfx_browser import (
    open_focus_icon_browser,
    open_folder_gfx_browser,
    open_gfx_placement_editor,
    open_universal_gfx_browser,
)
from hoi4cm.ui.lifecycle import TkOwner
from hoi4cm.ui.theme import XGRID, YGRID
from hoi4cm.ui.thumbnail_grid import ThumbnailItem, VirtualThumbnailGrid
from hoi4cm.ui.widgets import grab_when_visible
from hoi4cm.wizards import _layout, dyn_mod, national_spirit
from hoi4cm.wizards._pickers import (
    insert_script,
    open_effect_picker,
    open_modifier_picker,
    open_trigger_picker,
)
from hoi4cm.wizards._search_list import EntryList, SearchList
from hoi4cm.wizards.decision import files as decision_files
from hoi4cm.wizards.decision import form as decision_form
from hoi4cm.wizards.decision import window as decision_window
from hoi4cm.wizards.decision.images import DecisionImages, _bind_cache_release
from hoi4cm.wizards.decision.records import new_category_record, new_decision_record
from hoi4cm.wizards.event import files as event_files
from hoi4cm.wizards.event import window as event_window

ROOT = Path(__file__).resolve().parents[1]
# CI does not install the package, so a child process needs its path.
PACKAGE_ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}

pytestmark = pytest.mark.tk


@pytest.fixture(scope="module")
def app():
    with pytest.MonkeyPatch.context() as patch:
        # The 800 ms startup prompts would open the tutorial mid-test.
        patch.setattr(main_mod.App, "_run_startup_prompts", lambda self: None)
        root = main_mod.App()
        root.update()
        yield root
        root.destroy()
        gc.collect()


@pytest.fixture(autouse=True)
def quiet_dialogs(monkeypatch):
    for name in ("showinfo", "showwarning", "showerror"):
        monkeypatch.setattr(f"tkinter.messagebox.{name}", lambda *a, **kw: None)
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **kw: False)
    monkeypatch.setattr("tkinter.filedialog.askdirectory", lambda **kw: "")
    monkeypatch.setattr("tkinter.filedialog.askopenfilename", lambda **kw: "")


@pytest.fixture
def opened(app):
    """Return the Toplevels a test opened, and destroy them afterwards."""
    before = set(app.winfo_children())

    def new_windows() -> list[tk.Toplevel]:
        app.update()
        return [
            child
            for child in app.winfo_children()
            if child not in before and isinstance(child, tk.Toplevel)
        ]

    yield new_windows
    for window in new_windows():
        window.destroy()
    app.update()
    # Finalize dead widgets here, before a worker thread's collection can (#319).
    gc.collect()


def _assert_built(windows: list[tk.Toplevel]) -> None:
    assert windows, "no Toplevel was created"
    assert windows[0].winfo_children(), "the Toplevel is empty"


def test_app_builds_its_chrome(app):
    assert app.cv.winfo_exists()
    assert app._add_focus_btn.winfo_exists()
    assert app._errlog_btn.winfo_exists()
    assert not app._focus_editor.window.winfo_ismapped()
    assert not hasattr(app, "_sash")
    assert all(line.winfo_exists() for _button, _panel, line in app._tab_btns.values())
    assert app._project_sidebar.empty.winfo_ismapped()
    assert list(app._editor_chrome.navigation_buttons) == [
        "Focus Trees",
        "Decisions",
        "Events",
        "Ideas",
        "Dynamic Modifiers",
        "Character Editor",
        "Add Income",
    ]
    income = app._editor_chrome.navigation_buttons["Add Income"]
    assert app._project_sidebar._income_row.winfo_manager() == ""
    app.index.is_md = True
    app._apply_md_visibility()
    app.update_idletasks()
    assert income.winfo_ismapped()
    app.index.is_md = False
    app._apply_md_visibility()
    assert app._project_sidebar._income_row.winfo_manager() == ""


def test_validation_preserves_sidebar_theme_and_style(app, opened):
    from tkinter import ttk

    style = ttk.Style(app)
    ttk_theme = style.theme_use()
    properties = ("background", "fieldbackground", "foreground", "rowheight")
    before = {name: style.lookup("Project.Treeview", name) for name in properties}
    scrollbar = style.lookup("Project.Vertical.TScrollbar", "troughcolor")
    assert before["background"] == theme.SIDEBAR_BG
    app._validate_tree()
    _assert_built(opened())
    app._refresh_validation_dialog(app._validation_win)
    app.update()
    assert style.theme_use() == ttk_theme
    assert {
        name: style.lookup("Project.Treeview", name) for name in properties
    } == before
    assert style.lookup("Project.Vertical.TScrollbar", "troughcolor") == scrollbar
    assert style.lookup("Val.Treeview", "background") == theme.BG_DEEP


def test_project_explorer_search_expansion_selection_and_keyboard(app, monkeypatch):
    sidebar = app._project_sidebar
    app._new_focus_at(72, 72)
    first = app.selected
    app._new_focus_at(76, 72)
    second = app.selected
    first.name = "EXPLORER_first"
    first.loc_name = ("Long readable name " * 12).strip()
    second.name = "EXPLORER_second"
    app._populate(second)
    second.tree_idx = 1
    app.workspace.extra_trees.append(
        extra_tree("joint_explorer", "joint", file_path="joint.txt")
    )
    app.focuses.touch()
    app._invalidate_focus_list_structure()
    app.update()
    tree = sidebar.tree
    before = [focus.to_dict() for focus in app.focuses.values()]
    undo_count = len(app._undo_stack)
    tree.item("tree:0", open=False)
    app._lp_search_var.set("EXPLORER_first")
    sidebar.render()
    assert tree.exists(f"focus:{first.id}")
    assert tree.exists("project")
    assert not tree.exists(f"focus:{second.id}")
    assert tree.item("tree:0", "open")
    app._lp_search_var.set("")
    sidebar.render()
    assert not tree.item("tree:0", "open")
    assert tree.exists(f"focus:{second.id}")
    assert tree.selection() == (f"focus:{second.id}",)
    # #528: a collapsed group's rows are inserted when it opens, as ttk does.
    assert not tree.exists(f"focus:{first.id}")
    tree.focus("tree:0")
    tree.event_generate("<<TreeviewOpen>>")
    tree.item("tree:0", open=True)
    assert tree.exists(f"focus:{first.id}")
    tree.selection_set(f"focus:{first.id}")
    tree.focus(f"focus:{first.id}")
    tree.focus_force()
    app.update()
    assert app.selected is first
    assert not app._focus_actions.blocks_canvas
    tree.event_generate("<Down>")
    app.update()
    assert [focus.to_dict() for focus in app.focuses.values()] == before
    assert len(app._undo_stack) == undo_count
    app._select(second)
    app.update()
    assert tree.selection() == (f"focus:{second.id}",)
    called = []
    monkeypatch.setattr(app._focus_actions, "show", lambda fid: called.append(fid))
    sidebar.activate()
    assert called == [second.id]
    app._lp_search_var.set("no-matching-explorer-entry")
    sidebar.render()
    assert "No results" in sidebar.message.cget("text")
    app._lp_search_var.set("")
    sidebar.render()
    app.workspace.extra_trees.pop()
    second.tree_idx = 0
    app.focuses.touch()
    sidebar.refresh()


def test_project_explorer_inserts_collapsed_rows_on_demand(app):
    """#528: rows under a collapsed group wait until it opens or is selected."""
    sidebar = app._project_sidebar
    tree = sidebar.tree
    app._new_focus_at(70, 70)
    focus = app.selected
    app.selected = None
    sidebar.sync_selection()
    app.update()
    sidebar.render()
    tree.item("tree:0", open=False)
    sidebar.render()
    key = f"focus:{focus.id}"
    assert not tree.exists(key)
    assert tree.get_children("tree:0")  # a stand-in keeps the expand arrow
    app.selected = focus
    sidebar.sync_selection()
    assert tree.exists(key)
    assert tree.selection() == (key,)
    assert not any(k.startswith("lazy:") for k in tree.get_children("tree:0"))


def test_canvas_deselect_clears_only_focus_highlights(app):
    tree = app._project_sidebar.tree
    app._new_focus_at(79, 79)
    app.update()
    assert tree.selection() == (f"focus:{app.selected.id}",)
    app._deselect()
    assert app.selected is None
    app._redraw_now(RedrawChannel.VIEW, reason="test")
    app.update()
    assert tree.selection() == ()
    tree.selection_set("project")
    app._update_focus_list_selection()
    assert tree.selection() == ("project",)


def test_project_explorer_invalid_draft_blocks_selection_and_tools(app):
    app._new_focus_at(80, 80)
    first = app.selected
    app._new_focus_at(84, 80)
    second = app.selected
    app._fv_cost.set("invalid draft")
    sidebar = app._project_sidebar
    sidebar.refresh()
    sidebar.tree.selection_set(f"focus:{first.id}")
    app.update()
    assert app.selected is second
    assert app._fv_cost.get() == "invalid draft"
    assert sidebar.tree.selection() == (f"focus:{second.id}",)
    app._editor_chrome.navigate("Decisions", lambda: pytest.fail("invalid draft left"))
    assert app._editor_chrome.active_content == "Focus Trees"
    app._fv_cost.set(str(second.cost))
    app._focus_editor.close()


def test_explorer_rebuilds_never_move_the_canvas(app, monkeypatch):
    sidebar = app._project_sidebar
    app._new_focus_at(150, 60)
    first = app.selected
    app._new_focus_at(154, 60)
    app.update()
    tree = sidebar.tree
    parked = [1234.0, 5678.0]
    # A canvas redraw would otherwise move the highlight back to the focus row.
    monkeypatch.setattr(app, "_update_focus_list_selection", lambda: None)

    tree.selection_set("tree:0")
    app.update()
    assert app.offset != parked, "choosing a tree row still recenters the canvas"

    def search():
        app._lp_search_var.set(first.name)
        sidebar.render()

    def revision_bump():
        app.focuses.touch()
        sidebar.refresh()

    for rebuild in (sidebar.render, search, revision_bump):
        app.offset[:] = parked
        rebuild()
        app.update()
        assert app.offset == parked, rebuild.__name__
        assert tree.selection() == ("tree:0",), rebuild.__name__
    app._lp_search_var.set("")
    sidebar.render()
    app.update()

    app.offset[:] = parked
    tree.selection_set("tree:0")
    app.update()
    assert app.offset != parked, "a real click must still recenter"


def test_explorer_ignores_pure_moves_but_follows_structure(app, monkeypatch):
    sidebar = app._project_sidebar
    app._new_focus_at(160, 60)
    focus = app.selected
    app.update()
    renders = []
    original = sidebar.render
    monkeypatch.setattr(sidebar, "render", lambda: renders.append(1) or original())

    app.focuses.move(focus.id, 160, 61)
    app.focuses.move(focus.id, 161, 61)
    sidebar.refresh()
    assert not renders, "dragging or nudging must not rebuild the explorer"

    focus.name = "EXPLORER_renamed_by_structure"
    app.focuses.touch()
    sidebar.refresh()
    assert len(renders) == 1
    assert sidebar.tree.exists(f"focus:{focus.id}")
    sidebar.refresh()
    assert len(renders) == 1, "a refresh with nothing new must not render"


def test_explorer_label_follows_localized_name_edits(app):
    sidebar = app._project_sidebar
    app._new_focus_at(170, 60)
    focus = app.selected
    key = f"focus:{focus.id}"
    app.update()

    app._fv_loc_name.set("Applied Localized Name")
    app._apply()
    app.update()
    assert sidebar.tree.item(key, "text").strip() == "Applied Localized Name"

    app._fv_loc_name.set("Flushed Localized Name")
    assert app._focus_editor.flush()
    sidebar.refresh()
    assert sidebar.tree.item(key, "text").strip() == "Flushed Localized Name"


def test_project_sidebar_collapse_resize_and_scaled_rows(app):
    sidebar = app._project_sidebar
    geometry = app.geometry()
    selected = app.selected
    query = app._lp_search_var.get()
    sidebar.panes.sash_place(0, 310, 0)
    app.update()

    width = sidebar.panel.winfo_width()
    sidebar.toggle()
    app.update()
    assert not app._left_panel_visible
    sidebar.toggle()
    app.update()
    assert abs(sidebar.panel.winfo_width() - width) <= 5
    assert app.selected is selected
    assert app._lp_search_var.get() == query
    app.geometry("760x640")
    app.update()
    assert sidebar.panel.winfo_width() >= int(230 * sidebar.scale)
    assert app.cv.winfo_width() > 200
    assert int(sidebar.tree.cget("height")) > 0
    assert sidebar.tree.cget("takefocus")
    app.geometry(geometry)
    app.update()


def test_project_resource_discovery_is_cached_and_reveals_existing_sources(
    app, tmp_path, monkeypatch
):
    import hoi4cm.ui.project_sidebar as sidebar_module

    source = tmp_path / "localisation" / "english" / "real_l_english.yml"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"l_english:\n")
    calls = []

    def immediate(_app, work, done):
        calls.append("discover")
        done(work())

    monkeypatch.setattr(sidebar_module, "run_bg", immediate)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(app.index, "mod_name", "Resource test")
    sidebar = app._project_sidebar
    sidebar.refresh()
    assert len(calls) == 1
    app._lp_search_var.set("real_l_english")
    sidebar.render()
    item = next(item for item in sidebar.resources if item.path == str(source))
    assert sidebar.tree.exists(item.key)
    assert sidebar.tree.exists(item.parent)
    sidebar.refresh()
    assert len(calls) == 1
    revealed = []
    monkeypatch.setattr(sidebar_module, "reveal_source", revealed.append)
    sidebar.tree.selection_set(item.key)
    sidebar.activate()
    assert revealed == [str(source)]
    assert source.read_bytes() == b"l_english:\n"
    sidebar.reload_resources()
    assert len(calls) == 2
    app._lp_search_var.set("")
    sidebar.render()


def test_project_sidebar_at_simulated_200_percent_dpi():
    code = """
import hoi4cm.app as main
main.App._run_startup_prompts = lambda self: None

def simulate_dpi(app):
    app.tk.call('tk', 'scaling', 192 / 72)
    app.maxsize(1440, 1000)

main._apply_tk_dpi_scaling = simulate_dpi
app = main.App()
try:
    app.minsize(1440, 1000)
    app.geometry('1440x1000')
    app.update()
    sidebar = app._project_sidebar
    layout = {
        'tk': app.tk.call('package', 'provide', 'Tk'),
        'window': app.geometry(),
        'minimum': app.minsize(),
        'maximum': app.maxsize(),
        'screen': (app.winfo_screenwidth(), app.winfo_screenheight()),
        'scale': sidebar.scale,
        'panel_width': sidebar.panel.winfo_width(),
        'panes_width': sidebar.panes.winfo_width(),
    }
    assert (app.winfo_width(), app.winfo_height()) == (1440, 1000), layout
    assert sidebar.scale > 1.9, layout
    assert sidebar.panel.winfo_width() >= 540, layout
    assert int(sidebar.tree.tk.call('ttk::style', 'configure',
               'Project.Treeview', '-rowheight')) >= 64
    assert sidebar.icons[0].width() >= 60
    assert app.cv.winfo_width() > 600
finally:
    app.destroy()
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=PACKAGE_ENV,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_all_mod_tree_files_are_cached_searchable_and_open_explicitly(
    app, tmp_path, monkeypatch, opened
):
    import hoi4cm.ui.project_sidebar as sidebar_module

    root = tmp_path / "common" / "national_focus"
    root.mkdir(parents=True)
    first = root / "alpha.txt"
    second = root / "nested" / "beta.TXT"
    second.parent.mkdir()
    first.write_text("focus_tree = { id = alpha }", encoding="utf-8")
    second.write_text("focus_tree = { id = beta }", encoding="utf-8")
    (root / "notes.md").write_text("Not a focus tree", encoding="utf-8")
    scans = []

    def immediate(_app, work, done):
        scans.append(True)
        done(work())

    monkeypatch.setattr(sidebar_module, "run_bg", immediate)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(app.index, "mod_name", "Tree catalog")
    sidebar = app._project_sidebar
    sidebar.refresh()
    assert {item.path for item in sidebar.catalog if item.kind == "tree_file"} == {
        str(first),
        str(second),
    }
    before = app.workspace.signature()
    imported = []
    monkeypatch.setattr(app, "_import_txt", lambda *, path: imported.append(path))
    app._lp_search_var.set("beta.TXT")
    sidebar.first_result()
    assert sidebar.tree.exists("focus-trees")
    assert not imported  # Arrow/search selection never replaces the workspace.
    sidebar.refresh()
    assert len(scans) == 1
    sidebar.activate()
    assert imported == [str(second)]
    assert app.workspace.signature() == before
    app._lp_search_var.set("")
    sidebar.render()
    sidebar.new_tree_button.invoke()
    assert any(window.title() == "New Focus Tree" for window in opened())
    assert first.read_text(encoding="utf-8") == "focus_tree = { id = alpha }"


def test_context_editor_close_keeps_fields_and_undo(app):
    app._new_focus_at(44, 44)
    focus = app.selected
    before = len(app._undo_stack)
    app._focus_editor.open()
    app._fv_desc.delete("1.0", "end")
    app._fv_desc.insert("1.0", "Context draft survives closing")
    app._fv_cost.set("35")
    app._focus_editor.toggle_advanced()
    app._focus_editor.toggle_advanced()
    assert app._focus_editor.close()
    assert focus.cost == 35
    assert focus.desc == "Context draft survives closing"
    assert len(app._undo_stack) == before + 1
    app._undo()
    assert app.selected.cost != 35
    app._redo()
    assert app.selected.cost == 35


def test_successive_applied_fields_refresh_both_recovery_files(
    app, tmp_path, monkeypatch
):
    primary = tmp_path / "workspace.json"
    project = tmp_path / "project.json"
    sibling = Path(sibling_autosave_path(str(project)))
    monkeypatch.setattr(
        "hoi4cm.ui.recovery.workspace_autosave_path", lambda: str(primary)
    )
    monkeypatch.setattr(app, "_last_project_path", str(project))
    monkeypatch.setattr(app, "_schedule_autosave", lambda: None)
    app._cancel_autosave()
    app._new_focus_at(48, 44)
    focus = app.selected
    app._mark_clean()

    def finish_when_idle():
        if app._recovery.busy:
            app.after(10, finish_when_idle)
        else:
            app.quit()

    for cost, description, apply in (
        (25, "First recovery edit", True),
        (30, "Second recovery edit", True),
        (35, "Pending recovery edit", False),
    ):
        app._fv_cost.set(str(cost))
        app._fv_desc.delete("1.0", "end")
        app._fv_desc.insert("1.0", description)
        if apply:
            app._apply()
            assert focus.cost == cost
            assert focus.desc == description
        # The worker posts its completion through Tk's main loop.
        timeout = app.after(5000, app.quit)
        app.after(0, app._autosave_tick)
        app.after(1, finish_when_idle)
        app.mainloop()
        app.after_cancel(timeout)
        assert not app._recovery.busy
        assert not app._autosave_failing
        for path in (primary, sibling):
            recovered = read_project(path).focuses[focus.id]
            assert recovered.cost == cost
            assert recovered.desc == description
        assert primary.read_bytes() == sibling.read_bytes()


def test_keyboard_action_list_has_all_labels_and_escape_is_noop(app):
    app._new_focus_at(46, 44)
    before = len(app._undo_stack)
    app._focus_actions.show(app.selected.id)
    app.update()
    assert [button.cget("text") for button in app._focus_actions.buttons] == [
        "Edit Focus",
        "Add Prerequisite",
        "Add Effect",
        "Add Child",
        "Duplicate",
        "Delete",
    ]
    assert len(app._focus_actions.images) == 6
    assert app.focus_get() is app._focus_actions.buttons[0]
    app._focus_actions.buttons[0].event_generate("<Tab>")
    app.update()
    assert app.focus_get() is app._focus_actions.buttons[1]
    app._focus_actions.buttons[1].event_generate("<Shift-Tab>")
    app.update()
    assert app.focus_get() is app._focus_actions.buttons[0]
    app._focus_actions.buttons[0].event_generate("<Escape>")
    app.update()
    assert app._focus_actions.focus_id is None
    assert app.focus_get() is app.cv
    assert len(app._undo_stack) == before


def test_spotlight_reflow_keyboard_and_dismissal_preserve_document(app):
    TRANSPARENT = theme.TRANSPARENT_KEY

    app._new_focus_at(60, 44)
    focus = app.selected
    before = focus.to_dict()
    undo_count = len(app._undo_stack)
    geometry, minimum = app.geometry(), app.minsize()
    original_view = app.zoom, tuple(app.offset)
    try:
        app.minsize(280, 300)
        for zoom, size in ((0.35, "1200x820"), (2.5, "560x600"), (1.0, "320x400")):
            app.zoom = zoom
            app.offset[:] = [-32.5, 67.25]
            app.geometry("1200x820")
            app.update()
            app._add_focus_btn.focus_force()
            app._focus_actions.show(focus.id)
            app.update()
            app.geometry(size)
            app.update()
            spotlight = app._focus_actions.spotlight
            assert spotlight.window.winfo_width() == app.winfo_width()
            if app.tk.call("tk", "windowingsystem") == "win32":
                assert (
                    str(spotlight.window.attributes("-transparentcolor")) == TRANSPARENT
                )
            else:
                assert spotlight.window.cget("background") == TRANSPARENT
                assert float(spotlight.window.attributes("-alpha")) == 1.0
            assert float(app.attributes("-alpha")) == 1.0
            assert int(spotlight.preview.cget("highlightthickness")) == 0
            assert spotlight.name_label.cget("text") == focus.name
            assert not hasattr(spotlight, "id_label")
            # Cycle through all actions and Close in both directions. Even in
            # a short window, the focused action must scroll fully into view.
            for _ in range(7):
                spotlight.step(1)
                app.update()
                button = app.focus_get()
                assert button is not None, (
                    zoom,
                    size,
                    spotlight.window.state(),
                    spotlight.buttons[0].winfo_viewable(),
                    app.grab_current(),
                )
                if button is not spotlight.close_button:
                    assert button.winfo_rooty() >= spotlight.scroll.winfo_rooty()
                    assert button.winfo_rooty() + button.winfo_height() <= (
                        spotlight.scroll.winfo_rooty() + spotlight.scroll.winfo_height()
                    )
            spotlight.step(-1)
            app.update()
            assert app.focus_get() is spotlight.close_button
            spotlight.close_button.invoke()
            app.update()
            assert app.focus_get() is app._add_focus_btn
            assert app.zoom == zoom and app.offset == [-32.5, 67.25]
            assert focus.to_dict() == before
            assert len(app._undo_stack) == undo_count
    finally:
        app._focus_actions.dismiss()
        app.geometry(geometry)
        app.minsize(*minimum)
        app.zoom, offset = original_view
        app.offset[:] = offset
        app._redraw()
        app.cv.focus_force()


@pytest.mark.parametrize(
    "action",
    [
        "edit_focus",
        "add_effect",
        "add_prerequisite",
        "duplicate",
        "add_child",
        "delete",
    ],
)
def test_spotlight_buttons_run_existing_actions(app, opened, action):
    from hoi4cm.ui.focus_actions import ACTIONS

    app._new_focus_at(80 + len(app.focuses) * 2, 44)
    target = app.selected
    target_id = target.id
    before_ids = set(app.focuses)
    undo_count = len(app._undo_stack)
    app._focus_actions.show(target_id)
    app.update()
    index = ACTIONS.index(action)
    app._focus_actions.buttons[index].invoke()
    app.update()
    assert app._focus_actions.focus_id is None
    if action in {"edit_focus", "add_effect"}:
        assert app._focus_editor.window.winfo_ismapped()
        assert app._active_tab.get() == (
            "Effects" if action == "add_effect" else "Properties"
        )
        assert app._focus_editor.close()
    elif action == "add_prerequisite":
        windows = opened()
        assert len(windows) == 1
        assert "Prerequisite" in windows[0].title()
        assert app.grab_current() is windows[0]
        windows[0].grab_release()
        windows[0].destroy()
    else:
        assert len(app._undo_stack) == undo_count + 1
        after_ids = set(app.focuses)
        if action == "delete":
            assert after_ids == before_ids - {target_id}
        else:
            assert len(after_ids - before_ids) == 1
            if action == "add_child":
                assert app.selected.prereqs == [[target_id]]
        app._undo()
        assert set(app.focuses) == before_ids
        app._redo()
        assert set(app.focuses) == after_ids


def _buttons(widget: tk.Misc) -> list[tk.Button]:
    found = [widget] if isinstance(widget, tk.Button) else []
    for child in widget.winfo_children():
        found.extend(_buttons(child))
    return found


def test_effects_add_and_remove_through_the_real_app(app, opened):
    from hoi4cm.core.i18n import tr
    from hoi4cm.data.effects import EFFECT_DEFS

    plain = next(key for key, defn in EFFECT_DEFS.items() if not defn.get("fields"))
    with_fields = next(key for key, defn in EFFECT_DEFS.items() if defn.get("fields"))
    app._new_focus_at(120 + len(app.focuses) * 2, 44)
    focus = app.selected
    undo_count = len(app._undo_stack)

    app._open_effect_params(plain)
    assert [effect["type"] for effect in focus.effects] == [plain]

    app._open_effect_params(with_fields)
    (form,) = opened()
    add = next(
        button
        for button in _buttons(form)
        if button.cget("text") == tr("focus.effects.add_this", "＋  Add Effect")
    )
    add.invoke()
    app.update()
    assert not form.winfo_exists(), "the parameter form must close after Add"
    assert [effect["type"] for effect in focus.effects] == [plain, with_fields]

    app._rm_effect(1)
    app._rm_effect(0)
    assert focus.effects == []
    assert len(app._undo_stack) == undo_count + 4


def test_effect_form_takes_script_of_several_lines(app, opened):
    app._new_focus_at(120 + len(app.focuses) * 2, 48)
    focus = app.selected
    app._open_effect_params("if")
    (form,) = opened()
    form.update()
    limit, effect = (w for w in _descendants(form) if isinstance(w, tk.Text))
    limit.delete("1.0", "end")
    limit.focus_force()
    limit.event_generate("<Return>")
    form.update()
    assert form.winfo_exists(), "Enter makes a new line in a script"
    assert limit.get("1.0", "end-1c") == "\n"

    typed = {"limit": "tag = GER\nhas_war = no", "effect": "add_stability = 0.1"}
    for box, text in zip((limit, effect), typed.values(), strict=True):
        box.delete("1.0", "end")
        box.insert("1.0", text)
    add = tr("focus.effects.add_this", "＋  Add Effect")
    next(b for b in _buttons(form) if b.cget("text") == add).invoke()

    assert focus.effects == [{"type": "if", "fields": typed}]
    app._rm_effect(0)


def test_enter_adds_the_effect_from_its_first_field(app, opened):
    app._new_focus_at(120 + len(app.focuses) * 2, 48)
    focus = app.selected
    app._open_effect_params("add_timed_idea")
    (form,) = opened()
    field = form.focus_lastfor()
    assert isinstance(field, tk.Entry)
    field.delete(0, "end")
    field.insert(0, "GER_idea")
    # Windows sends Return for the Enter key of the number pad, too.
    on_windows = app.tk.call("tk", "windowingsystem") == "win32"
    _press(app, field, "<Return>" if on_windows else "<KP_Enter>")

    assert not form.winfo_exists()
    fields = {"idea": "GER_idea", "days": "180"}
    assert focus.effects == [{"type": "add_timed_idea", "fields": fields}]
    app._rm_effect(0)


def test_spotlight_background_click_dismisses_without_editing(app):
    x = max((item.x for item in app.focuses.values()), default=0) + 1
    app._new_focus_at(x, 44)
    focus = app.selected
    assert (focus.x, focus.y) == (x, 44)
    before = focus.to_dict()
    undo_count = len(app._undo_stack)
    previous_grab = app.grab_current()
    app._focus_actions.show(focus.id)
    app.update()
    spotlight = app._focus_actions.spotlight
    assert app.grab_current() is spotlight.window
    spotlight.scroll.event_generate("<ButtonRelease-1>", x=0, y=0)
    app.update()
    assert not app._focus_actions.blocks_canvas
    assert app.grab_current() is previous_grab
    assert focus.to_dict() == before
    assert len(app._undo_stack) == undo_count


@pytest.mark.parametrize("route", ["escape", "window-close"])
def test_dismissing_the_editor_asks_before_dropping_an_invalid_draft(
    app, monkeypatch, route
):
    app._new_focus_at(190 + len(app.focuses) * 2, 60)
    focus = app.selected
    editor = app._focus_editor
    editor.open()
    app.update()
    answers = []

    def dismiss():
        if route == "escape":
            editor.window.event_generate("<Escape>")
        else:
            app.tk.call(editor.window.protocol("WM_DELETE_WINDOW"))
        app.update()

    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **kw: answers.pop(0))
    app._fv_cost.set("not a number")

    answers.append(False)
    dismiss()
    assert editor.window.winfo_ismapped(), "No keeps the editor open"
    assert app._fv_cost.get() == "not a number"

    answers.append(True)
    dismiss()
    assert not editor.window.winfo_ismapped(), "Yes discards and closes"
    assert app._fv_cost.get() == str(focus.cost)
    assert not answers


def test_discarding_a_code_draft_leaves_undo_and_dirty_state_alone(app, monkeypatch):
    app._new_focus_at(260 + len(app.focuses) * 2, 60)
    focus = app.selected
    editor = app._focus_editor
    editor.open(tab="Code")
    app.update()
    tab = app._code_tab
    tab.edit_button.invoke()
    assert tab.editing
    tab.text.delete("1.0", "end")
    tab.text.insert("1.0", "this is { not a focus block")
    undo_count = len(app._undo_stack)
    revision = app.focuses.content_revision
    dirty = app._is_dirty()

    asked = []
    monkeypatch.setattr(
        "tkinter.messagebox.askyesno", lambda *a, **kw: asked.append(a) or True
    )
    assert editor.dismiss()

    assert asked, "an unparsable Code draft must be offered for discard"
    assert not tab.editing, "discard must lock the Code tab again"
    assert "not a focus block" not in tab.text.get("1.0", "end")
    assert len(app._undo_stack) == undo_count
    assert app.focuses.content_revision == revision
    assert app._is_dirty() == dirty
    assert app.selected is focus


def test_tree_settings_keeps_loaded_trees_and_references_accessible(app):
    app._focus_editor.open_tree_settings()
    app.update()
    assert app._focus_editor.tree_panel.winfo_ismapped()
    assert app._tree_meta_sf_box.winfo_ismapped()
    assert not app._focus_editor.focus_panel.winfo_ismapped()
    assert app._focus_editor.close()


def test_dialog_grab_is_deferred_until_mapping(app, opened):
    dialog = tk.Toplevel(app)
    guard = dialog.after(
        300, lambda: dialog.destroy() if dialog.winfo_exists() else None
    )

    assert grab_when_visible(dialog)
    dialog.after_cancel(guard)
    if not dialog.winfo_viewable():
        assert app.grab_current() is not dialog
    app.update()
    assert dialog.winfo_viewable()
    assert app.grab_current() is dialog


def test_withdrawn_before_mapping_does_not_block_or_grab(app, opened):
    dialog = tk.Toplevel(app)
    dialog.after_idle(dialog.withdraw)
    guard = dialog.after(
        300, lambda: dialog.destroy() if dialog.winfo_exists() else None
    )

    assert grab_when_visible(dialog)
    dialog.after_cancel(guard)
    app.update()
    assert dialog.winfo_exists()
    assert dialog.state() == "withdrawn"
    assert app.grab_current() is not dialog


def test_destroy_before_mapping_cancels_deferred_grab(app):
    app.tk.eval(
        "set ::dialog_map_bgerrors {}; "
        "proc bgerror {message} {lappend ::dialog_map_bgerrors $message}"
    )
    dialog = tk.Toplevel(app)
    dialog.after_idle(dialog.destroy)
    guard = dialog.after(
        300, lambda: dialog.destroy() if dialog.winfo_exists() else None
    )

    assert grab_when_visible(dialog)
    dialog.after_cancel(guard)
    app.update()
    assert not dialog.winfo_exists()
    assert app.tk.eval("llength $::dialog_map_bgerrors") == "0"


def test_a_dialog_opens_over_the_app_and_escape_closes_it(app, opened):
    app._new_focus_at(76, 76)
    app._bulk_rename_dialog()
    (dialog,) = opened()
    app.update()

    expected = centered_position(
        (dialog.winfo_width(), dialog.winfo_height()),
        (app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()),
        (0, 0, app.winfo_vrootwidth(), app.winfo_vrootheight()),
    )
    # A window manager may add a title bar, so allow for its height.
    placed = (dialog.winfo_rootx(), dialog.winfo_rooty())
    assert placed == pytest.approx(expected, abs=60)
    assert str(dialog.transient()) == str(app)
    dialog.event_generate("<Escape>")
    assert not opened()


def test_escape_does_what_the_title_bar_close_does(app, opened):
    dialog = tk.Toplevel(app)
    closed = []
    dialog.protocol("WM_DELETE_WINDOW", lambda: closed.append(True))
    setup_dialog(dialog, app, 300, 200, modal=False)

    close_dialog(dialog)

    assert closed == [True]
    assert dialog.winfo_exists()


def _open_focus_code(app, opened, at: int) -> tuple[Focus, tk.Toplevel, tk.Text]:
    """Open the script of a new focus."""
    app._new_focus_at(at, 75)
    app._view_code()
    (window,) = opened()
    (text,) = [w for w in _descendants(window) if isinstance(w, tk.Text)]
    return app.selected, window, text


def _edit_code(window, text, old: str, new: str) -> None:
    """Replace a part of the script in the Focus Code window, and apply that."""
    edit = _wizard_button(window, tr("focus_code.edit_code", "Edit Code"))
    edit.invoke()
    assert edit["text"] == tr("focus_code.apply_changes", "Apply Changes")
    start = text.search(old, "1.0")
    assert start, f"{old} is not in {text.get('1.0', 'end')}"
    text.replace(start, f"{start}+{len(old)}c", new)
    edit.invoke()


def test_escape_keeps_focus_code_open_while_it_is_edited(app, opened):
    _focus, window, _text = _open_focus_code(app, opened, 75)
    edit = _wizard_button(window, tr("focus_code.edit_code", "Edit Code"))
    # Tk sends keys to the focused window, which can still be the app itself.
    window.focus_force()
    app.update()

    edit.invoke()
    window.event_generate("<Escape>")
    assert opened() == [window]

    edit.invoke()  # applies the code and goes back to read-only
    window.event_generate("<Escape>")
    assert not opened()


def _type_code(window, text, old: str, new: str) -> None:
    """Replace a part of the script in the Focus Code window without applying it."""
    _wizard_button(window, tr("focus_code.edit_code", "Edit Code")).invoke()
    start = text.search(old, "1.0")
    text.replace(start, f"{start}+{len(old)}c", new)


def test_closing_focus_code_asks_about_edits(app, opened, monkeypatch):
    answers = [None, True, False]  # and no answer left for a needless question
    monkeypatch.setattr(
        "tkinter.messagebox.askyesnocancel", lambda *_a, **_kw: answers.pop(0)
    )
    monkeypatch.setattr("tkinter.messagebox.showerror", lambda *_a, **_kw: None)
    focus, window, text = _open_focus_code(app, opened, 78)
    _type_code(window, text, "cost = 10", "cost = 3")
    close = _wizard_button(window, "✕")
    close.invoke()  # Cancel
    assert opened() == [window] and "cost = 3" in text.get("1.0", "end")
    broken = text.search("{", "1.0")
    text.delete(broken)
    close_dialog(window)  # Yes, but the code can't be applied
    assert opened() == [window] and focus.cost == 10
    text.insert(broken, "{")
    close.invoke()  # No
    assert not opened() and focus.cost == 10

    focus, window, _text = _open_focus_code(app, opened, 81)
    _wizard_button(window, tr("focus_code.edit_code", "Edit Code")).invoke()
    close_dialog(window)  # nothing was typed
    assert not opened() and not answers


def test_closing_the_app_applies_the_code_before_it_saves(app, opened, monkeypatch):
    focus, window, text = _open_focus_code(app, opened, 84)
    _type_code(window, text, "cost = 10", "cost = 3")
    wizard = tk.Toplevel(app)
    mark_work_window(wizard)
    # Cancel closing, then apply the code and save. That fails, so the app stays open.
    answers = [None, True, True]
    monkeypatch.setattr(
        "tkinter.messagebox.askyesnocancel", lambda *_a, **_kw: answers.pop(0)
    )
    saved = []
    monkeypatch.setattr(app, "_is_dirty", lambda: True)
    monkeypatch.setattr(app, "_save", lambda: saved.append(focus.cost))
    app._on_app_close()
    assert not saved and len(opened()) == 2
    app._on_app_close()
    assert saved == [3] and not answers
    assert opened() == [wizard]


def test_the_error_badge_counts_what_is_in_the_log(app, opened, monkeypatch):
    monkeypatch.setattr(app._end_error_flash, "_delay_ms", 60)
    entries = app._error_entries
    before = entries.copy()

    def badge() -> str:
        return app._errlog_btn.cget("text")

    app._log_error("first")
    _pump(app, 0.04)
    app._log_error("second")
    seen = {badge()}
    _pump(app, 2, until=lambda: seen.add(badge()) or len(seen) > 1)
    count = len(entries)
    assert seen == {
        tr("error_log.badge_errors", "! Errors ({count})", count=count),
        tr("error_log.badge_log_count", "! Log ({count})", count=count),
    }

    app._log_error("third")
    app._show_error_log()
    (log,) = opened()
    _wizard_button(log, tr("common.clear", "Clear")).invoke()
    _pump(app, 0.15)
    assert badge() == tr("error_log.badge_log", "! Log")
    entries[:] = before


def test_focus_code_edits_reach_the_tree_after_an_undo(app, opened):
    focus, window, text = _open_focus_code(app, opened, 180)
    _edit_code(window, text, "cost = 10", "cost = 3")
    assert focus.cost == 3
    app._undo()  # puts a new object in the place of the focus
    _edit_code(window, text, "cost = 10", "cost = 5")
    assert app.focuses[focus.id].cost == 5
    assert "cost = 5" in text.get("1.0", "end")


def test_focus_code_keeps_what_the_form_changed(app, opened):
    focus, window, text = _open_focus_code(app, opened, 190)
    app._fv_cost.set("7")  # the window still shows the old cost
    _edit_code(window, text, "base = 1", "base = 4")
    assert (focus.cost, focus.ai_will_do) == (7, 4)


@pytest.mark.parametrize("typed", ["", "base = 4"])
def test_focus_code_keeps_what_the_form_changes_during_an_edit(app, opened, typed):
    focus, window, text = _open_focus_code(app, opened, 195)
    edit = _wizard_button(window, tr("focus_code.edit_code", "Edit Code"))
    edit.invoke()
    if typed:
        start = text.search("base = 1", "1.0")
        text.replace(start, f"{start}+8c", typed)
    app._fv_cost.set("7")
    edit.invoke()
    assert (focus.cost, focus.ai_will_do) == (7, 4 if typed else 1)
    assert "cost = 7" in text.get("1.0", "end")


def test_focus_code_shows_and_colors_the_script_the_focus_has_now(app, opened):
    app._new_focus_at(200, 75)
    app._fv_name.set("TAG_first_name")
    app._view_code()
    (window,) = opened()
    (text,) = [w for w in _descendants(window) if isinstance(w, tk.Text)]
    assert "id = TAG_first_name" in text.get("1.0", "end")

    _edit_code(window, text, "TAG_first_name", "TAG_second_name")
    assert "TAG_second_name" in window.title()
    assert text["state"] == "disabled"
    colored = {
        tag: text.get(*text.tag_nextrange(tag, "1.0"))
        for tag in ("key", "number", "name", "comment", "brace")
    }
    assert colored == {
        "key": "focus",
        "number": "= 200",
        "name": "= TAG_second_name",
        "comment": "# add effects here",
        "brace": "{",
    }

    _wizard_button(window, tr("focus_code.edit_code", "Edit Code")).invoke()
    text.delete("1.0", "end")
    _wizard_button(window, tr("focus_code.discard", "Discard")).invoke()
    assert "id = TAG_second_name" in text.get("1.0", "end")
    assert _wizard_button(window, tr("focus_code.edit_code", "Edit Code"))


def test_focus_code_says_when_its_focus_is_gone(app, opened, monkeypatch):
    warned: list[str] = []
    monkeypatch.setattr(
        "tkinter.messagebox.showwarning",
        lambda _title, text, **_kw: warned.append(text),
    )
    focus, window, _text = _open_focus_code(app, opened, 210)
    edit = _wizard_button(window, tr("focus_code.edit_code", "Edit Code"))
    apply = tr("focus_code.apply_changes", "Apply Changes")
    app._delete_focus()
    edit.invoke()
    assert len(warned) == 1 and edit["text"] != apply
    app._undo()
    edit.invoke()
    assert len(warned) == 1 and edit["text"] == apply
    app._lifecycle.begin("document")  # as an export does
    edit.invoke()
    assert len(warned) == 1 and edit["text"] != apply
    # Another tree can have a focus with the same ID, also after an undone import.
    app.focuses.load(list(app.focuses.values()))
    edit.invoke()
    assert len(warned) == 2 and edit["text"] != apply
    assert focus.id in app.focuses


def _open_code_tab(app, x: int, y: int = 90) -> tuple[Focus, CodeTab]:
    """Open the form of a new focus at its Code tab."""
    app._new_focus_at(x, y)
    app._focus_editor.open(tab="Code")
    app.update()
    return app.selected, app._code_tab


def _type_over(text: tk.Text, old: str, new: str) -> None:
    start = text.search(old, "1.0")
    assert start, f"{old} is not in {text.get('1.0', 'end')}"
    text.replace(start, f"{start}+{len(old)}c", new)


@pytest.mark.parametrize(("when", "row"), [("before Edit", 92), ("before Lock", 94)])
def test_code_tab_keeps_what_the_canvas_changes(app, when, row):
    app._new_focus_at(300, row)
    other = app.selected
    focus, tab = _open_code_tab(app, 304, row)
    if when == "before Lock":
        tab.edit_button.invoke()
        _type_over(tab.text, "cost = 10", "cost = 3")

    app.cv.focus_force()
    app._nudge_selection(1, 0)
    app._make_mutex(focus, other)
    app._editor_chrome.refresh()  # happens a few times each second
    if when == "before Edit":
        assert "x = 305" in tab.text.get("1.0", "end"), "the tab shows it live"
        app._nudge_selection(1, 0)
        tab.edit_button.invoke()
        assert "x = 306" in tab.text.get("1.0", "end"), "also right after the change"
        app._nudge_selection(-1, 0)
        _type_over(tab.text, "cost = 10", "cost = 3")
    tab.edit_button.invoke()

    assert not tab.editing
    assert (focus.cost, focus.x, focus.mutex) == (3, 305, [other.id])
    assert f"focus = {other.name}" in tab.text.get("1.0", "end")


def test_code_tab_keeps_what_is_typed_on_the_other_tabs(app):
    focus, tab = _open_code_tab(app, 308)
    app._switch_tab_fn("Properties")
    app._fv_cost.set("7")
    app._switch_tab_fn("Code")
    assert "cost = 7" in tab.text.get("1.0", "end")

    tab.edit_button.invoke()
    _type_over(tab.text, "base = 1", "base = 4")
    app._switch_tab_fn("Properties")
    app._fv_cost.set("8")
    app._fv_loc_name.set("Typed during the edit")
    app._switch_tab_fn("Code")
    assert tab.editing, "going to another tab doesn't lock it"
    tab.edit_button.invoke()

    assert (focus.cost, focus.ai_will_do) == (8, 4)
    assert focus.loc_name == app._fv_loc_name.get() == "Typed during the edit"


def test_code_tab_stays_open_until_its_script_can_be_read(app):
    focus, tab = _open_code_tab(app, 312)
    steps = len(app._undo_stack)
    tab.edit_button.invoke()
    assert not pending_editor_changes(app)
    tab.edit_button.invoke()
    assert len(app._undo_stack) == steps, "nothing was typed"

    tab.edit_button.invoke()
    _type_over(tab.text, "cost = 10", "cost = { ")
    assert pending_editor_changes(app)
    tab.edit_button.invoke()
    assert tab.editing and "cost = {" in tab.text.get("1.0", "end")
    assert not app._focus_editor.flush()
    assert focus.cost == 10
    tab.discard()
    assert not pending_editor_changes(app)


def test_code_tab_keeps_its_place_until_another_focus_is_selected(app):
    effects = "\n".join(f"add_stability = 0.{number}" for number in range(10, 99))
    focuses = []
    for x in (300, 304):
        focus, tab = _open_code_tab(app, x, 96)
        code = app._build_focus_code(focus)
        assert app._apply_focus_code(focus, code.replace("# add effects here", effects))
        focuses.append(focus)
    tab.text.yview_moveto(0.5)
    top = tab.text.index("@0,0")
    assert top != "1.0"

    app.cv.focus_force()
    app._nudge_selection(1, 0)
    tab.follow()
    assert tab.text.index("@0,0") == top
    app._select(focuses[0])
    assert tab.text.index("@0,0") == "1.0"


def test_a_new_tree_does_not_get_the_script_that_was_open(app, opened, monkeypatch):
    focus, tab = _open_code_tab(app, 316)
    app._add_effect_type("add_political_power")
    tab.edit_button.invoke()
    _type_over(tab.text, "cost = 10", "cost = 3")
    monkeypatch.setattr("tkinter.messagebox.askyesnocancel", lambda *a, **kw: False)
    app._new_tree_dialog()
    (dialog,) = opened()
    entries = [w for w in _descendants(dialog) if isinstance(w, tk.Entry)]
    entries[0].insert(0, "NEW")
    _wizard_button(dialog, tr("focus.new_tree.create", "Create Tree")).invoke()
    assert focus not in app.focuses.values()

    app._new_focus_at(0, 0)
    assert app._focus_editor.flush()

    assert app.selected.name != focus.name
    assert (app.selected.cost, app.selected.effects) == (10, [])


@pytest.mark.parametrize("how", ["undo", "discard"])
def test_the_offsets_that_were_typed_go_away_again(app, how):
    app._new_focus_at(320, 90)
    app._add_offset()
    x_var, _y_var, trigger = app._offset_entries[0]
    x_var.set("3")
    trigger.insert("1.0", "tag = AAA")
    if how == "undo":
        app._undo()  # saves the form first
    else:
        app._focus_editor.discard_draft()

    blank = {"x": 0, "y": 0, "trigger": ""}
    assert app._read_offsets_from_form() == app.selected.offsets == [blank]


def _bulk_rename(app, opened, old: str, new: str) -> None:
    app._bulk_rename_dialog()
    (dialog,) = opened()
    entries = [w for w in _descendants(dialog) if isinstance(w, tk.Entry)]
    for entry, prefix in zip(entries, (old, new), strict=True):
        entry.delete(0, "end")
        entry.insert(0, prefix)
    count = sum(focus.name.startswith(old) for focus in app.focuses.values())
    label = tr("bulk_rename.apply_count", "Rename {count} IDs", count=count)
    _wizard_button(dialog, label).invoke()


def test_the_form_follows_a_bulk_rename(app, opened):
    app._new_focus_at(324, 90)
    focus = app.selected
    app._fv_name.set("OLDPREFIX_focus")  # typed, but not saved yet
    app._focus_editor.open()
    _bulk_rename(app, opened, "OLDPREFIX_", "NEWPREFIX_")

    app._select(app.focuses[focus.id])
    assert app._focus_editor.flush()
    assert focus.name == app._fv_name.get() == "NEWPREFIX_focus"
    assert "NEWPREFIX_focus" in app._focus_editor.heading["text"]


def test_the_form_has_what_the_tree_has_after_each_action(app, opened):
    """Or the next click writes the old values back."""
    app._new_focus_at(330, 90)
    parent = app.selected
    app._new_focus_at(338, 90)
    rival = app.selected
    app._new_focus_at(334, 90)
    focus = app.selected
    app.focuses.link_prerequisite(focus.id, [parent.id])
    focus.relative_position_id = parent.name
    app.focuses.touch()
    app._populate(focus)

    def rename(other: Focus, name: str) -> None:
        code = app._build_focus_code(app.focuses[other.id])
        code = code.replace(f"id = {other.name}", f"id = {name}")
        assert app._apply_focus_code(app.focuses[other.id], code)

    actions = {
        "nudge": lambda: app._nudge_selection(1, 0),
        "link": lambda: app._make_mutex(app.selected, app.focuses[rival.id]),
        "picture": lambda: app._set_gfx("GFX_other_picture"),
        "effect": lambda: app._add_effect_type("add_political_power"),
        "new offset": app._add_offset,
        "rename the parent": lambda: rename(parent, "RENAMED_parent"),
        "rename the other branch": lambda: rename(rival, "RENAMED_rival"),
        "undo": app._undo,
        "redo": app._redo,
        "bulk rename": lambda: _bulk_rename(app, opened, "RENAMED_", "AGAIN_"),
        "undo the bulk rename": app._undo,
        "remove the link": lambda: app._rm_mutex(0),
        "remove the parent": lambda: app._rm_prereq(0),
    }
    app.cv.focus_force()
    for action, run in actions.items():
        run()
        app._editor_chrome.refresh()  # happens a few times each second
        assert not pending_editor_changes(app), action
        code = app._build_focus_code(app.selected)
        assert app._code_tab.text.get("1.0", "end-1c") == code, action
        rows = _descendants(app._prereq_box) + _descendants(app._mutex_box)
        shown = " ".join(row["text"] for row in rows if "text" in row.keys())
        for linked in (*app.selected.prereqs, app.selected.mutex):
            assert all(app.focuses[other].name in shown for other in linked), action


def test_search_list_filters_and_picks_the_first_match(app, opened):
    window = tk.Toplevel(app)
    picked = []
    files = ("05_france.txt", "05_russia.txt", "france_events.txt")
    picker = SearchList(
        window, [(name, name) for name in files], lambda: picked.extend(chosen())
    )
    chosen = picker.selected

    picker._pick()
    assert picked == []
    picker.entry.insert(0, "France ev")
    picker._pick()

    assert picked == ["france_events.txt"]
    picker.entry.delete(0, "end")
    assert picker.listbox.size() == 3
    picker._enter_list()
    assert picker.selected() == ["05_france.txt"]
    picker.entry.insert(0, "nothing here")
    picker._enter_list()
    assert picker.selected() == []


def test_settings_page_covers_the_canvas_until_navigation_leaves_it(app, opened):
    gear = app._settings_btn
    gear.invoke()
    app.update()
    page = app._settings_page

    assert page.winfo_ismapped()
    assert page.winfo_toplevel() is app
    assert opened() == []  # a page in the main window, not a pop-up
    assert app._editor_chrome.active_content == "Settings"
    assert gear.cget("background") == theme.SIDEBAR_ACTIVE
    assert page.winfo_children()

    app._editor_chrome.navigate("Focus Trees")
    app.update()

    assert not page.winfo_exists()
    assert app._settings_page is None
    assert app._editor_chrome.active_content == "Focus Trees"
    assert gear.cget("background") == theme.BG_DEEP


def test_settings_page_closes_when_a_wizard_opens(app, opened):
    app._open_settings()
    app.update()
    page = app._settings_page

    app._editor_chrome.navigate("Events", app._event_wizard)
    _assert_built(opened())

    assert not page.winfo_exists()
    assert app._editor_chrome.active_content == "Events"


def test_a_renamed_country_tag_replaces_its_old_mapping(app, monkeypatch):
    names = {"AAA": "First", "ZZZ": "Last"}
    monkeypatch.setattr(app.app_config, "country_tag_names", names)
    app._open_settings()
    app.update()
    page = app._settings_page
    tag = next(
        w for w in theming.walk(page) if isinstance(w, tk.Entry) and w.get() == "AAA"
    )

    for name in ("BBB", "CCC"):
        _set_entry(tag, name)
        _press(app, tag, "<Return>")

    assert names == {"CCC": "First", "ZZZ": "Last"}

    _set_entry(tag, "ZZZ")  # in use for another name
    _press(app, tag, "<Return>")
    assert tag.get() == "CCC"
    assert names == {"CCC": "First", "ZZZ": "Last"}

    row = cast(tk.Misc, tag.master)
    next(w for w in row.winfo_children() if isinstance(w, tk.Button)).invoke()

    assert names == {"ZZZ": "Last"}
    app._editor_chrome.navigate("Focus Trees")


def test_an_undo_in_a_text_box_does_not_bring_back_the_last_focus(app):
    app._new_focus_at(64, 60)
    app._fv_avail.insert("1.0", "has_war = yes")
    app._new_focus_at(66, 60)
    for box, value in ((app._fv_avail, ""), (app._fv_ai_raw, "    base = 1")):
        box.event_generate("<<Undo>>")
        assert box.get("1.0", "end-1c") == value


def test_tree_keys_do_nothing_while_the_settings_page_is_open(app):
    app._new_focus_at(64, 40)
    focus = app.selected
    position = (focus.x, focus.y)
    app._open_settings()
    app.update()
    button = next(
        w for w in theming.walk(app._settings_page) if isinstance(w, tk.Button)
    )
    button.focus_force()
    app.update()

    button.event_generate("<Left>")
    app.update()

    assert (focus.x, focus.y) == position
    app._editor_chrome.navigate("Focus Trees")


def _leaves(value):
    if isinstance(value, (list, tuple)):
        for part in value:
            yield from _leaves(part)
    else:
        yield str(value).lower()


def _stale_options(where, options, others, stale):
    for option, value in (options or {}).items():
        if isinstance(value, tuple) and len(value) == 5 and value[0] == option:
            value = value[4]  # a configure() row: name, db name, class, default, value
        stale.extend((where, option, leaf) for leaf in _leaves(value) if leaf in others)


def _stale_colors(app, theme_id):
    """Anything still showing a color from another theme.

    Reads every option Tk reports, not the recolor pass's own option lists, so
    an option that pass skips shows up here.
    """
    from tkinter import ttk

    current = set(theme.THEMES[theme_id].colors.values())
    others = {
        value for other in theme.THEMES.values() for value in other.colors.values()
    } - current
    stale = []
    style = ttk.Style(app)
    styles = {"."}
    for widget in theming.walk(app):
        if str(widget).rsplit(".", 1)[-1].startswith("swatch"):
            continue  # the Settings page previews every theme on purpose
        name = str(widget)
        _stale_options(name, widget.configure(), others, stale)
        if isinstance(widget, tk.Canvas):
            for item in widget.find_all():
                _stale_options(
                    f"{name} item {item}", widget.itemconfigure(item), others, stale
                )
        elif isinstance(widget, tk.Text):
            for tag in widget.tag_names():
                _stale_options(
                    f"{name} tag {tag}", widget.tag_configure(tag), others, stale
                )
        elif isinstance(widget, tk.Menu):
            last = widget.index("end")
            for index in range(0 if last is None else last + 1):
                _stale_options(
                    f"{name} entry {index}",
                    widget.entryconfigure(index),
                    others,
                    stale,
                )
        if isinstance(widget, ttk.Treeview):
            for tag in widget.tk.splitlist(widget.tk.call(widget, "tag", "names")):
                _stale_options(
                    f"{name} tag {tag}", widget.tag_configure(tag), others, stale
                )
        if isinstance(widget, ttk.Widget):
            used = str(widget.cget("style")) or widget.winfo_class()
            styles.update({used, f"{used}.Heading"})
    for name in styles:
        _stale_options(f"style {name}", style.configure(name), others, stale)
        _stale_options(f"style map {name}", style.map(name), others, stale)
    return stale


def test_theme_switch_keeps_the_tree_and_recolors_every_widget(app, opened):
    from tkinter import ttk

    from hoi4cm.core.app_config import AppConfig
    from hoi4cm.ui.editor_chrome import pending_editor_changes

    # The check below must see a widget and a ttk style the recolor pass missed.
    nord = theme.THEMES["nord"].colors["BG_PANEL"]
    ttk.Style(app).map("Probe.Treeview", background=[("selected", nord)])
    frame = tk.Frame(app, bg=nord)
    tree = ttk.Treeview(app, style="Probe.Treeview")
    stale = _stale_colors(app, theme.current_theme_id())
    assert {where for where, *_ in stale} == {str(frame), "style map Probe.Treeview"}
    frame.destroy()
    tree.destroy()
    # Open wizards are recolored in place too.
    app._decision_wizard()
    app._event_wizard()
    assert len(opened()) == 2
    app._new_focus_at(72, 46)
    focus = app.selected
    app._fv_loc_name.set("Unsaved draft name")
    app.zoom = 1.6
    app.offset[:] = [14.0, -9.0]
    app._redraw_now()
    app.update()
    before = (
        focus.to_dict(),
        app.selected.id,
        app.zoom,
        tuple(app.offset),
        app._fv_loc_name.get(),
        len(app._undo_stack),
    )
    assert pending_editor_changes(app)

    try:
        for theme_id in ("cursor_dark", "monokai", "nord"):
            app._set_theme(theme_id)
            app.update()

            assert theme.current_theme_id() == theme_id
            assert (
                focus.to_dict(),
                app.selected.id,
                app.zoom,
                tuple(app.offset),
                app._fv_loc_name.get(),
                len(app._undo_stack),
            ) == before
            assert pending_editor_changes(app)
            assert app.cv.cget("background") == theme.CANVAS_BG
            style = ttk.Style(app)
            assert style.lookup("Project.Treeview", "background") == theme.SIDEBAR_BG
            assert _stale_colors(app, theme_id) == []
            # A restart reads the saved choice back.
            assert AppConfig.load().ui_theme == theme_id

        app._open_settings()
        app.update()
        page = app._settings_page
        widgets = list(theming.walk(page))
        radio = next(
            w
            for w in widgets
            if isinstance(w, tk.Radiobutton) and w.cget("value") == "dark_professional"
        )
        # The new-profile name is only stored on "+ Add Profile".
        draft = next(
            w for w in widgets if isinstance(w, tk.Entry) and w.get() == "My Mod"
        )
        draft.delete(0, "end")
        draft.insert(0, "Unsaved profile")
        radio.invoke()
        app.update()

        assert theme.current_theme_id() == "dark_professional"
        assert AppConfig.load().ui_theme == "dark_professional"
        assert app._settings_page is page and draft.winfo_exists()
        assert draft.get() == "Unsaved profile"
        swatch_colors = {
            w.cget("background")
            for w in widgets
            if str(w).rsplit(".", 1)[-1].startswith("swatch")
        }
        assert swatch_colors == {
            preset.colors[role]
            for preset in theme.THEMES.values()
            for role in settings_dialog.SWATCH_ROLES
        }
        assert _stale_colors(app, "dark_professional") == []
    finally:
        app._set_theme(theme.DEFAULT_THEME)
        app._focus_editor.discard_draft()
        app._editor_chrome.navigate("Focus Trees")


def _labels(app):
    """Every widget label and tooltip text, by where it is shown."""
    from hoi4cm.ui.widgets import Tooltip

    labels = {}
    for widget in theming.walk(app):
        try:
            labels[str(widget)] = widget.cget("text")
        except tk.TclError:
            pass
    for tip in Tooltip.live:
        labels[f"tooltip {tip.widget} {id(tip)}"] = tip.text
    return labels


def test_language_switch_relabels_the_open_app_and_keeps_edits(app, opened):
    from tkinter import ttk

    from hoi4cm.core import i18n
    from hoi4cm.core.config import cfg_load
    from hoi4cm.ui.widgets import Tooltip

    app._event_wizard()
    assert len(opened()) == 1
    app._new_focus_at(72, 46)
    focus = app.selected
    app._fv_loc_name.set("Unsaved draft name")
    file_menu = app._menu_controller.buttons["file"]
    try:
        app._open_settings()
        app.update()
        before_state = (
            focus.to_dict(),
            app._fv_loc_name.get(),
            len(app._undo_stack),
        )
        # The shared app can still be flashing the previous test's parse error.
        count = len(app._error_entries)
        if app._errlog_btn.cget("text") == tr(
            "error_log.badge_errors", "! Errors ({count})", count=count
        ):
            settled = tr("error_log.badge_log_count", "! Log ({count})", count=count)
            _pump(app, 4, until=lambda: app._errlog_btn.cget("text") == settled)
            assert app._errlog_btn.cget("text") == settled
        english = _labels(app)
        english_tips = {tip.widget: tip.text for tip in Tooltip.live}
        combo = next(
            w
            for w in theming.walk(app._settings_page)
            if isinstance(w, ttk.Combobox) and "de" in w.cget("values")
        )
        combo.set("de")
        combo.event_generate("<<ComboboxSelected>>")
        app.update()

        assert i18n.get_language() == "de"
        assert cfg_load()["language"] == "de"  # a restart keeps it
        assert file_menu.cget("text") == tr("menu.file", "File") == "Datei"
        assert app._sb_focus_lbl.cget("text").startswith("Foki: ")
        header_tips = {
            tip.widget: tip.text for tip in Tooltip.live if tip.widget.winfo_exists()
        }
        assert header_tips[app._settings_btn] == tr(
            "menu.settings_shortcut", "Settings (Ctrl+,)"
        )
        assert header_tips[app._settings_btn] != english_tips[app._settings_btn]
        assert app._editor_context_lbl.cget("text").startswith(
            tr("menu.settings", "Settings")
        )
        # The canvas commands reflow to the new widths instead of overlapping.
        row = app._add_focus_btn.master
        placed = sorted(
            (w.winfo_x(), w.winfo_x() + w.winfo_reqwidth(), w.winfo_y())
            for w in row.winfo_children()
            if w.winfo_manager() == "place"
        )
        for (_, end, y), (start, _, next_y) in zip(placed, placed[1:], strict=False):
            assert y != next_y or end <= start
        # Menus are built when opened, so their items are German too.
        file_menu.invoke()
        app.update()
        menu = opened()[-1]
        texts = {w.cget("text") for w in theming.walk(menu) if isinstance(w, tk.Button)}
        assert tr("menu.new_tree", "New Tree") in texts
        app._menu_controller.close()
        assert (
            focus.to_dict(),
            app._fv_loc_name.get(),
            len(app._undo_stack),
        ) == before_state

        combo.set("en")
        combo.event_generate("<<ComboboxSelected>>")
        app.update()
        assert _labels(app) == english
    finally:
        if i18n.get_language() != "en":
            app._set_language("en")
        app._focus_editor.discard_draft()
        app._editor_chrome.navigate("Focus Trees")


def test_keyboard_shortcuts_window_opens_from_the_menu_and_its_key(app, opened):
    from hoi4cm.ui.shortcuts import display

    help_menu = app._menu_controller.buttons["help"]
    help_menu.invoke()
    app.update()
    panel = app._menu_controller._panel
    label = tr("menu.keyboard_shortcuts", "Keyboard Shortcuts")
    panel.activate([item.label for item in panel.items].index(label))
    app.update()
    app.after(50)
    time.sleep(0.05)
    app.update()
    window = app._shortcuts_dialog
    assert window.winfo_exists()
    texts = {w.cget("text") for w in theming.walk(window) if isinstance(w, tk.Label)}
    # macOS shows Cmd in place of Ctrl.
    expected = {display("Ctrl+S"), display("Ctrl+Shift+V")}
    expected.add(f"{display('Ctrl+Y')} or {display('Ctrl+Shift+Z')}")
    assert expected <= texts
    window.destroy()

    # Caps Lock reports Ctrl+/ unchanged and Ctrl+S as Control-S: both bound.
    assert app.bind("<Control-S>") and app.bind("<Control-s>")
    app.cv.focus_force()
    app.update()
    app.cv.event_generate("<Control-slash>")
    app.update()
    assert app._shortcuts_dialog.winfo_exists()
    app._shortcuts_dialog.destroy()


@pytest.mark.parametrize(
    "command",
    [
        "_new_tree_dialog",
        "_show_error_log",
        "_validate_tree",
        "_national_spirit_wizard",
        "_dyn_mod_wizard",
        "_decision_wizard",
        "_event_wizard",
    ],
)
def test_app_command_opens_its_dialog(app, opened, command):
    getattr(app, command)()
    _assert_built(opened())


def _close_wizard_window(win: tk.Toplevel, app: tk.Tk) -> None:
    """Run the window's registered close handler like the window manager does."""
    handler = win.protocol("WM_DELETE_WINDOW")
    win.tk.call(handler)
    app.update()
    assert not win.winfo_exists()


def test_decision_wizard_releases_its_preview_cache_when_closed(app, opened):
    """Repeated open/close cycles must not grow the app's cache registry."""
    baseline = len(app.wiz_img_caches.window_caches)
    for _ in range(2):
        app._decision_wizard()
        windows = opened()
        assert len(windows) == 1
        assert len(app.wiz_img_caches.window_caches) == baseline + 1
        _close_wizard_window(windows[0], app)
        assert len(app.wiz_img_caches.window_caches) == baseline


def test_destroyed_decision_wizard_releases_its_preview_cache(app, opened):
    """Direct win.destroy() without the WM protocol must still release."""
    baseline = len(app.wiz_img_caches.window_caches)
    app._decision_wizard()
    windows = opened()
    assert len(windows) == 1
    assert len(app.wiz_img_caches.window_caches) == baseline + 1
    windows[0].destroy()
    app.update()
    assert len(app.wiz_img_caches.window_caches) == baseline


def test_decision_cache_release_runs_once_and_not_for_children(app):
    """#565: destroying a row does not reach the window's cache-release handler."""
    released = []
    fake_app = SimpleNamespace(
        wiz_img_caches=SimpleNamespace(release_window_cache=released.append)
    )
    win = tk.Toplevel(app)
    cache = object()
    _bind_cache_release(win, fake_app, cache)
    rows = [tk.Frame(win) for _ in range(20)]
    for row in rows:
        tk.Label(row).pack()
    app.update()

    # Every child carries the window's path in its bindtags, so a <Destroy>
    # binding there would run once per destroyed row.
    assert str(win) in rows[0].bindtags()
    assert not win.bind("<Destroy>")
    for row in rows:
        row.destroy()
    assert released == []

    win.destroy()
    assert released == [cache]


def _saved_decisions(count: int) -> dict[str, list[dict[str, object]]]:
    cat = new_category_record()
    decs = [new_decision_record(cat["uid"]) for _ in range(count)]
    return {"cats": [cat], "decs": decs}


def _saved_events(count: int) -> list[dict[str, object]]:
    return [{"eid": f"big.{index}", "title_text": "Event"} for index in range(count)]


@pytest.mark.parametrize(
    ("module", "command", "sidecar", "saved"),
    [
        (decision_window, "_decision_wizard", "decision.json", _saved_decisions(2000)),
        (event_window, "_event_wizard", "event.json", _saved_events(2000)),
    ],
    ids=["decisions", "events"],
)
def test_a_large_import_builds_only_the_rows_on_screen(
    app, opened, monkeypatch, tmp_path, module, command, sidecar, saved
):
    """#570: X11 kills the app when it draws a widget taller than 32,767 px, so
    no widget may grow with the number of records."""
    (tmp_path / sidecar).write_text(json.dumps(saved), encoding="utf-8")
    monkeypatch.setattr(module, "autosave_path", lambda name: str(tmp_path / name))
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **kw: True)
    getattr(app, command)()
    (win,) = opened()

    def lists() -> list[VirtualBlockList]:
        return [w for w in _descendants(win) if isinstance(w, VirtualBlockList)]

    def settle(ready) -> None:
        deadline = time.monotonic() + 10
        while not ready():
            assert time.monotonic() < deadline, "the wizard never showed the records"
            app.update()

    def check(rows: VirtualBlockList) -> None:
        for position in (0.0, 0.5, 1.0):
            rows.canvas.yview_moveto(position)
            rows.refresh()
            app.update()
            assert 0 < rows.live_count < 80
            assert all(w.winfo_reqheight() < 5000 for w in _descendants(win))

    settle(lambda: lists()[0].block_count >= 2000)
    check(lists()[0])
    if module is decision_window:
        settle(lambda: len(lists()) == 2 and lists()[1].block_count >= 2000)
        check(lists()[1])
        _wizard_button(win, tr("decision.tab.chain_view", "Chain View")).invoke()
        settle(lambda: len(lists()) == 2 and lists()[1].block_count > 2001)
        check(lists()[1])
        # Coloring this much code must not take minutes.
        start = time.monotonic()
        assert _decision_code(app, win).tag_ranges("kw_block")
        assert time.monotonic() - start < 30


def _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes, **category):
    """Open the Decision Maker on one saved decision per dict in `changes`."""
    saved = _saved_decisions(len(changes))
    saved["cats"][0].update(category)
    for index, (dec, change) in enumerate(zip(saved["decs"], changes, strict=True)):
        names = {"dec_id": f"TST_{index}", "loc_name": f"Decision {index}"}
        dec.update(names | change)
    (tmp_path / "decision.json").write_text(json.dumps(saved), encoding="utf-8")
    monkeypatch.setattr(
        decision_window, "autosave_path", lambda name: str(tmp_path / name)
    )
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **kw: True)
    app._decision_wizard()
    win = opened()[-1]
    _until(app, lambda: _labels_reading(win, "Decision 0"))
    return win


def _until(app, ready) -> None:
    deadline = time.monotonic() + 10
    while not ready():
        assert time.monotonic() < deadline, "the window never got there"
        app.update()


def _labels_reading(win, text: str) -> list[tk.Widget]:
    return [
        w for w in _descendants(win) if isinstance(w, tk.Label) and w["text"] == text
    ]


def _select_decision(app, win, name: str) -> None:
    _until(app, lambda: _labels_reading(win, name))
    _labels_reading(win, name)[0].event_generate("<Button-1>")
    _until(
        app,
        lambda: any(
            isinstance(w, tk.Entry) and w.get() == name for w in _descendants(win)
        ),
    )


def _record_list(win) -> VirtualBlockList:
    return next(w for w in _descendants(win) if isinstance(w, VirtualBlockList))


def _record_search(win) -> tk.Entry:
    return next(w for w in _descendants(win) if isinstance(w, tk.Entry))


def _record_id(win) -> str:
    """The ID of the record in the form of a wizard, empty without a record."""
    entries, _texts = _event_form(win)
    return entries[0].get() if entries else ""


def _in_view(blocks: VirtualBlockList, text: str) -> bool:
    """Whether a list shows this name on the screen, all of it."""
    top = blocks.canvas.winfo_rooty()
    names = _labels_reading(blocks, text) + _texts_reading(blocks, text)
    return any(
        top <= name.winfo_rooty()
        and name.winfo_rooty() + name.winfo_height()
        <= top + blocks.canvas.winfo_height()
        for name in names
    )


def _texts_reading(win, text: str) -> list[tk.Widget]:
    return [
        w
        for w in _descendants(win)
        if isinstance(w, tk.Text) and w.get("1.0", "end-1c") == text
    ]


def _decision_preview(win) -> VirtualBlockList:
    _records, preview = (
        w for w in _descendants(win) if isinstance(w, VirtualBlockList)
    )
    return preview


def _decision_code(app, win) -> tk.Text:
    _wizard_button(win, tr("tab.code", "Code")).invoke()
    (code,) = [
        w
        for w in _descendants(win)
        if isinstance(w, tk.Text) and "kw_block" in w.tag_names()
    ]
    _until(app, code.winfo_ismapped)
    return code


def _callback_errors(app, monkeypatch) -> list[object]:
    errors: list[object] = []
    monkeypatch.setattr(
        app, "report_callback_exception", lambda *exc: errors.append(exc)
    )
    return errors


@pytest.mark.parametrize("targeted", ["none", "country", "state"])
def test_decision_form_is_complete_and_leaves_other_decisions_alone(
    app, opened, monkeypatch, tmp_path, targeted
):
    errors = _callback_errors(app, monkeypatch)
    win = _open_saved_decisions(
        app,
        opened,
        monkeypatch,
        tmp_path,
        {"cost": "11"},
        {"cost": "99", "targeted": targeted, "target_array": "allies"},
    )
    _select_decision(app, win, "Decision 0")
    _select_decision(app, win, "Decision 1")
    ai_warning = "AI will NEVER take this decision by default - ai_will_do is required"
    assert _labels_reading(win, tr("decision.warning.ai_will_do_required", ai_warning))
    _select_decision(app, win, "Decision 0")

    code = _decision_code(app, win).get("1.0", "end")
    assert code.count("TST_0 = {") == code.count("TST_1 = {") == 1
    assert code.count("cost = 11") == code.count("cost = 99") == 1
    assert errors == []


def test_each_decision_war_warning_has_its_own_tag(app, opened, monkeypatch, tmp_path):
    errors = _callback_errors(app, monkeypatch)
    win = _open_saved_decisions(
        app, opened, monkeypatch, tmp_path, {"war_remove_tag": "GER"}
    )
    _select_decision(app, win, "Decision 0")
    (tag,) = [
        w for w in _descendants(win) if isinstance(w, tk.Entry) and w.get() == "GER"
    ]
    tag.delete(0, "end")
    tag.insert(0, "FRA")
    code = _decision_code(app, win).get("1.0", "end")
    assert "war_with_on_remove = FRA" in code
    assert "war_with_on_complete" not in code

    (label,) = _labels_reading(win, "war_with_on_remove = TAG")
    (toggle,) = [
        w for w in label.master.winfo_children() if isinstance(w, tk.Checkbutton)
    ]
    toggle.invoke()
    _wizard_button(win, "decisions .txt").invoke()
    assert "war_with_on" not in _decision_code(app, win).get("1.0", "end")
    assert errors == []


def _boxes_reading(win, text: str) -> list[tk.Text]:
    boxes = [w for w in _descendants(win) if isinstance(w, tk.Text)]
    return [box for box in boxes if box.get("1.0", "end-1c") == text]


def test_a_description_has_a_box_that_shows_its_lines(
    app, opened, monkeypatch, tmp_path
):
    text = "Icon\n\nThree\nFour\nFive\nSix"
    changes = {"loc_desc": text}, {"loc_desc": "\n" * 40}
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    _select_decision(app, win, "Decision 0")
    (box,) = _boxes_reading(win, text)
    assert int(box["height"]) == 6
    box.insert("end", "\nMore")
    # Tab leaves the box, as it leaves the fields around it.
    _press(app, box, "<Tab>")
    icon = win.focus_lastfor()
    _press(app, box, "<Shift-Tab>")
    name = win.focus_lastfor()
    assert isinstance(icon, tk.Entry) and isinstance(name, tk.Entry)
    assert name.get() == "Decision 0" and icon.winfo_rooty() > box.winfo_rooty()
    assert box.get("1.0", "end-1c") == text + "\nMore"

    _select_decision(app, win, "Decision 1")
    (box,) = _boxes_reading(win, "\n" * 40)
    assert int(box["height"]) == 12
    # Categories have a box, too.
    _labels_reading(win, "My Category")[0].event_generate("<Button-1>")
    app.update()
    assert int(_boxes_reading(win, "")[0]["height"]) == 4
    _decision_code(app, win)
    _wizard_button(win, "localisation .yml").invoke()
    assert 'TST_0_desc: "Icon\\n\\nThree\\nFour\\nFive\\nSix\\nMore"' in _decision_code(
        app, win
    ).get("1.0", "end")


def test_a_long_id_leaves_room_for_the_buttons_of_a_decision(
    app, opened, monkeypatch, tmp_path
):
    record_id = "TST_" + "long_" * 20
    win = _open_saved_decisions(
        app, opened, monkeypatch, tmp_path, {"dec_id": record_id}
    )
    _select_decision(app, win, "Decision 0")
    title = next(w for w in _labels_reading(win, record_id) if w["anchor"] == "w")
    app.update()
    buttons = _buttons(title.master)
    assert len(buttons) == 2
    assert all(button.winfo_width() >= button.winfo_reqwidth() for button in buttons)


def test_a_text_field_shows_and_changes_its_variable(app, monkeypatch):
    from hoi4cm.wizards._fields import text_field

    errors = _callback_errors(app, monkeypatch)
    variable = tk.StringVar(app, "One")
    box = text_field(app, variable)
    assert box.get("1.0", "end-1c") == "One" and int(box["height"]) == 4
    variable.set("word " * 60)  # wraps
    assert int(box["height"]) == 5
    variable.set("Two\n" * 6)
    app.update()
    assert box.get("1.0", "end-1c") == "Two\n" * 6 and int(box["height"]) == 7
    # Ctrl+Z takes back what was typed, not the text of another record.
    box.insert("end", "!")
    app.update()
    assert variable.get() == "Two\n" * 6 + "!"
    box.edit_undo()
    app.update()
    assert variable.get() == "Two\n" * 6 and not box.edit("canundo")
    box.destroy()
    variable.set("Three")
    assert errors == []


def test_imported_texts_reach_the_decision_open_in_the_form(
    app, opened, monkeypatch, tmp_path
):
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {}, {})
    _select_decision(app, win, "Decision 0")
    texts = tmp_path / "x_l_english.yml"
    texts.write_text(
        'l_english:\n TST_0: "First"\n TST_1: "Second"\n', encoding="utf-8-sig"
    )
    monkeypatch.setattr(
        "tkinter.filedialog.askopenfilenames", lambda **_kw: [str(texts)]
    )
    _wizard_button(win, tr("common.import_yml_loc", "Import .yml loc")).invoke()
    _until(app, lambda: _labels_reading(win, "Second"))
    assert _labels_reading(win, "First")
    assert [
        w for w in _descendants(win) if isinstance(w, tk.Entry) and w.get() == "First"
    ]


def test_a_category_file_fills_in_the_category_open_in_the_form(
    app, opened, monkeypatch, tmp_path
):
    decisions = tmp_path / "TST.txt"
    decisions.write_text("TST_cat = {\n\tTST_buy = { }\n}\n", encoding="utf-8")
    categories = tmp_path / "TST_categories.txt"
    categories.write_text("TST_cat = {\n\tpriority = 7\n}\n", encoding="utf-8")
    picked: list[str] = []
    monkeypatch.setattr(
        decision_files,
        "run_bg",
        lambda _widget, work, on_done, _on_error: on_done(work()),
    )
    monkeypatch.setattr(
        decision_window, "autosave_path", lambda name: str(tmp_path / name)
    )
    monkeypatch.setattr("tkinter.filedialog.askopenfilenames", lambda **_kw: picked)
    app._decision_wizard()
    (win,) = opened()
    for path in (decisions, categories):
        picked[:] = [str(path)]
        _wizard_button(win, tr("common.import_txt", "Import .txt")).invoke()
        _until(app, lambda: _labels_reading(win, "TST_cat"))
        _labels_reading(win, "TST_cat")[0].event_generate("<Button-1>")
        app.update()
    _decision_code(app, win)
    _wizard_button(win, "categories .txt").invoke()
    assert "priority = 7" in _decision_code(app, win).get("1.0", "end")


def test_browse_mod_asks_before_it_imports_a_decision_twice(
    app, opened, monkeypatch, tmp_path
):
    folder = tmp_path / "common" / "decisions"
    folder.mkdir(parents=True)
    for tag in ("AAA", "BBB"):
        text = f"{tag}_cat = {{\n\t{tag}_buy = {{ }}\n}}\n"
        (folder / f"{tag}.txt").write_text(text, encoding="utf-8")
    asked: list[str] = []
    answers = [False, True]

    def ask(_title, text, **_kw):
        asked.append(text)
        return answers.pop(0)

    monkeypatch.setattr("tkinter.messagebox.askyesno", ask)
    refused: list[str] = []
    monkeypatch.setattr(
        "tkinter.messagebox.showerror", lambda _title, text, **_kw: refused.append(text)
    )
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(
        decision_window, "autosave_path", lambda name: str(tmp_path / name)
    )
    monkeypatch.setattr(
        decision_files,
        "run_bg",
        lambda _widget, work, on_done, _on_error: on_done(work()),
    )
    app._decision_wizard()
    (win,) = opened()

    def pick_first_file() -> tk.Toplevel:
        _wizard_button(win, tr("common.browse_mod", "Browse Mod")).invoke()
        (dialog,) = [w for w in _descendants(win) if isinstance(w, tk.Toplevel)]
        (files,) = [w for w in _descendants(dialog) if isinstance(w, tk.Listbox)]
        assert files.get(0, "end") == ("  AAA.txt", "  BBB.txt")
        action = _wizard_button(dialog, tr("common.import_selected", "Import Selected"))
        action.invoke()  # nothing is selected yet
        files.selection_set(0)
        action.invoke()
        app.update()
        return dialog

    records = _record_list(win)
    assert not pick_first_file().winfo_exists()
    assert len(_labels_reading(records, "AAA_cat")) == 2  # its name and its ID
    assert _record_id(win) == "AAA_cat"
    assert asked == []

    assert not pick_first_file().winfo_exists()
    assert "AAA_buy" in asked[0] and "AAA_cat" not in asked[0]
    assert len(_labels_reading(records, "AAA_cat")) == 2
    assert not pick_first_file().winfo_exists()
    assert len(_labels_reading(records, "AAA_cat")) == 4

    before = (folder / "AAA.txt").read_bytes()
    _wizard_button(win, tr("common.save", "Save")).invoke()
    assert "AAA.txt: AAA_buy" in refused[0]
    assert (folder / "AAA.txt").read_bytes() == before


def test_an_edit_shows_in_the_decision_list_and_leaves_the_preview_in_place(
    app, opened, monkeypatch, tmp_path
):
    changes: list[dict[str, str]] = [{} for _ in range(60)]
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    _select_decision(app, win, "Decision 0")
    canvas = _decision_preview(win).canvas
    canvas.yview_moveto(0.5)
    app.update()
    before = canvas.yview()
    assert before[0] > 0

    (name,) = [
        w
        for w in _descendants(win)
        if isinstance(w, tk.Entry) and w.get() == "Decision 0"
    ]
    name.insert("end", " renamed")
    _until(app, lambda: _labels_reading(win, "Decision 0 renamed"))
    assert canvas.yview() == before


def test_a_decision_icon_in_the_preview_opens_it_and_offers_its_key(
    app, opened, monkeypatch, tmp_path
):
    menus: list[tk.Menu] = []
    monkeypatch.setattr(tk.Menu, "post", lambda menu, _x, _y: menus.append(menu))
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {}, {"icon": "oil"})
    (icon,) = [
        w
        for w in _descendants(_decision_preview(win))
        if isinstance(w, tk.Label) and w.bind("<Button-3>")
    ]
    icon.event_generate("<Button-3>")
    (menu,) = menus
    menu.invoke(0)
    assert win.clipboard_get() == "GFX_decision_oil"

    icon.event_generate("<Button-1>")
    app.update()
    assert [
        w
        for w in _descendants(win)
        if isinstance(w, tk.Entry) and w.get() == "Decision 1"
    ]


def _entries_reading(win, text: str) -> list[tk.Entry]:
    entries = [w for w in _descendants(win) if isinstance(w, tk.Entry)]
    return [entry for entry in entries if entry.get() == text]


def _requested_images(monkeypatch) -> set[tuple[str, int]]:
    """The icons and pictures that the Decision Maker looks for, with their sizes."""
    images: set[tuple[str, int]] = set()
    for kind in ("icon", "picture"):
        monkeypatch.setattr(
            DecisionImages, kind, lambda _images, *image: images.add(image)
        )
    return images


def test_icons_with_conditions_stay_until_one_is_wanted(
    app, opened, monkeypatch, tmp_path
):
    errors = _callback_errors(app, monkeypatch)
    requested = _requested_images(monkeypatch)
    script = "icon = { key = oil trigger = { has_war = yes } }\nicon = { key = gas }"
    changes = {"icon": "coal"}, {"icon_script": script}
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    # The list looks for the key as it is written, and the preview for the sprite.
    assert {("coal", 20), ("oil", 20)} < requested
    assert {("GFX_decision_coal", 24), ("GFX_decision_oil", 24)} < requested
    _select_decision(app, win, "Decision 1")
    code = _decision_code(app, win)
    label = tr("decision.button.use_one_image", "Use one image instead")

    def code_shows(icon: str) -> None:
        _until(app, lambda: f"\t\ticon = {icon}\n" in code.get("1.0", "end"))

    for typed in ("", " # peace"):
        (box,) = _boxes_reading(win, script)
        assert int(box["height"]) == 2
        box.insert("end", typed)
        script += typed
        code_shows("{ key = gas }" + typed)
        form = box.master
        while not isinstance(form, tk.Canvas):
            form = form.master
        form.yview_scroll(3, "units")
        app.update()
        top = form.canvasy(0)

        _wizard_button(win, label).invoke()
        code_shows("GFX_decision_oil")
        assert "gas" not in code.get("1.0", "end")
        assert _entries_reading(win, "oil") and not box.winfo_exists()
        assert not [button for button in _buttons(win) if button["text"] == label]
        assert form.canvasy(0) == top > 0

        _wizard_button(win, tr("common.undo", "Undo")).invoke()
        code_shows("{ key = gas }" + typed)
        assert _boxes_reading(win, script) and not _entries_reading(win, "oil")
    assert errors == []


def test_the_placement_editor_leaves_images_with_conditions(
    app, opened, monkeypatch, tmp_path
):
    requested = _requested_images(monkeypatch)
    editor: dict[str, Any] = {}
    monkeypatch.setattr(
        decision_form,
        "open_gfx_placement_editor",
        lambda _win, **options: editor.update(options),
    )
    icon = "icon = { key = GFX_calm }"
    picture = "picture = {\n\tGFX_ruins = { has_war = yes }\n}"
    category = {"icon_script": icon, "picture_script": picture}
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {}, **category)
    # In the list, and in the preview.
    assert {("GFX_calm", 24), ("GFX_calm", 32), ("GFX_ruins", 64)} < requested

    def confirm(new_key: str) -> list[str]:
        """Give the shown images another key in the editor, and return theirs."""
        label = tr("gfx_placement.open_visual_editor", "Visual Placement Editor ->")
        _wizard_button(win, label).invoke()
        items = editor["initial_items"]
        editor["on_confirm"]([{**item, "gfx_key": new_key} for item in items], "")
        app.update()
        return [item["gfx_key"] for item in items]

    _labels_reading(win, "My Category")[0].event_generate("<Button-1>")
    app.update()
    assert confirm("GFX_new") == ["GFX_calm", "GFX_ruins"]
    assert _boxes_reading(win, icon) and _boxes_reading(win, picture)
    use_one = tr("decision.button.use_one_image", "Use one image instead")
    next(button for button in _buttons(win) if button["text"] == use_one).invoke()
    app.update()
    assert confirm("GFX_new") == ["GFX_calm", "GFX_ruins"]
    (box,) = _boxes_reading(win, picture)
    box.delete("1.0", "end")
    app.update()
    _decision_code(app, win)
    _wizard_button(win, "categories .txt").invoke()
    code = _decision_code(app, win).get("1.0", "end")
    assert "\ticon = GFX_new\n" in code and "picture" not in code


def test_an_unticked_option_leaves_no_gap_in_the_decision_form(
    app, opened, monkeypatch, tmp_path
):
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {})
    _select_decision(app, win, "Decision 0")
    text = "Turn into a MISSION (adds days_mission_timeout)"
    (label,) = _labels_reading(win, tr("decision.toggle.mission_mode", text))
    (toggle,) = [
        w for w in label.master.winfo_children() if isinstance(w, tk.Checkbutton)
    ]
    form = label.master.master
    app.update()
    before = form.winfo_reqheight()
    toggle.invoke()
    app.update()
    assert form.winfo_reqheight() > before
    toggle.invoke()
    app.update()
    assert form.winfo_reqheight() == before


def test_decision_code_tab_keeps_its_colors_and_layout(
    app, opened, monkeypatch, tmp_path
):
    errors = _callback_errors(app, monkeypatch)
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {"cost": "11"})
    code = _decision_code(app, win)
    app.update()
    # Measure against the pane, not the window: the window's height follows the
    # screen, and a short screen makes the fixed chrome eat the text's share (#731).
    pane = code
    while not isinstance(pane.master, tk.PanedWindow):
        pane = pane.master
    assert code.winfo_height() > pane.winfo_height() * 0.6
    edit = _wizard_button(win, tr("common.edit", "Edit"))
    for label, state in (("categories .txt", "disabled"), ("decisions .txt", "normal")):
        _wizard_button(win, label).invoke()
        assert (edit["state"], code["state"]) == (state, "disabled")
    app.update()
    shown = code.get("1.0", "end-1c")
    size = tr(
        "decision.code.line_count",
        "{lines} lines · {chars} chars",
        lines=shown.count("\n") + 1,
        chars=len(shown),
    )
    assert _labels_reading(win, size)
    edit.invoke()
    code.event_generate("<<Undo>>")  # must not bring back the other file
    app.update()
    assert code.get("1.0", "end-1c") == shown
    assert code.tag_ranges("kw_block")
    assert not _labels_reading(win, size)  # makes room for the buttons
    _wizard_button(win, tr("focus_code.apply_changes", "Apply Changes")).invoke()
    app.update()
    assert _labels_reading(win, size)
    _wizard_button(win, tr("common.undo", "Undo")).invoke()
    nothing = tr("common.status.nothing_to_undo", "  !  Nothing to undo")
    assert _labels_reading(win, nothing)

    right = code.master
    before = [str(w) for w in right.grid_slaves()]
    _type_in_preview(win, "cost = 11", "cost = 22", code)
    _wizard_button(win, tr("focus_code.apply_changes", "Apply Changes")).invoke()
    _until(app, lambda: _labels_reading(_record_list(win), "22PP"))
    assert [str(w) for w in right.grid_slaves()] == before
    assert "cost = 22" in code.get("1.0", "end")
    assert code.tag_ranges("kw_block")
    _wizard_button(win, tr("decision.tab.preview", "Preview")).invoke()
    app.update()
    assert not code.winfo_ismapped()
    assert _decision_preview(win).winfo_height() > win.winfo_height() * 0.6
    assert errors == []


def test_decision_code_colors_the_lines_on_the_screen(
    app, opened, monkeypatch, tmp_path
):
    changes = [{"cost": "11"} for _ in range(300)]
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    code = _decision_code(app, win)
    app.update()
    middle, last = (
        code.search("11", code.search(f"TST_{number}", "1.0")) for number in (150, 299)
    )
    assert "kw_number" in code.tag_names(code.search("11", "1.0"))
    assert not code.tag_names(last)
    code.see(last)
    app.update()
    assert "kw_number" in code.tag_names(last) and not code.tag_names(middle)
    (bar,) = [
        w for w in code.master.grid_slaves(column=1) if isinstance(w, ttk.Scrollbar)
    ]
    assert bar.get() == code.yview()

    _wizard_button(win, tr("common.edit", "Edit")).invoke()  # stays at this line
    app.update()
    code.replace(last, f"{last}+2c", "no")
    app.update()
    assert "kw_value" in code.tag_names(last)
    _wizard_button(win, tr("focus_code.discard", "Discard")).invoke()
    assert code.yview()[0] > 0.5
    _wizard_button(win, "localisation .yml").invoke()
    assert code.yview()[0] == 0


def test_an_edit_of_decision_code_is_applied_when_it_is_left_or_used(
    app, opened, monkeypatch, tmp_path
):
    errors = _callback_errors(app, monkeypatch)
    exported, mod = tmp_path / "out.txt", tmp_path / "mod"
    mod.mkdir()
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(mod))
    monkeypatch.setattr(
        "tkinter.filedialog.asksaveasfilename", lambda **_kw: str(exported)
    )
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {"cost": "10"})

    def saved_in_mod() -> str:
        return "".join(path.read_text("utf-8-sig") for path in mod.rglob("*.txt"))

    for cost, (label, result) in enumerate(
        (
            (tr("decision.tab.preview", "Preview"), None),
            ("localisation .yml", None),
            (tr("common.generate", "Generate"), win.clipboard_get),
            (tr("common.export_txt", "Export .txt"), exported.read_text),
            (tr("common.save", "Save"), saved_in_mod),
            (tr("common.close", "Close"), None),
        ),
        11,
    ):
        code = _decision_code(app, win)
        _wizard_button(win, "decisions .txt").invoke()
        _type_in_preview(win, f"cost = {cost - 1}", f"cost = {cost}", code)
        _wizard_button(win, label).invoke()
        session = json.loads((tmp_path / "decision.json").read_text("utf-8"))
        assert session["decs"][0]["cost"] == str(cost), label
        assert result is None or f"cost = {cost}" in result(), label
    assert not win.winfo_exists()
    assert errors == []


def test_an_edit_of_decision_code_keeps_what_changes_meanwhile(
    app, opened, monkeypatch, tmp_path
):
    errors = _callback_errors(app, monkeypatch)
    win = _open_saved_decisions(
        app, opened, monkeypatch, tmp_path, {"cost": "11"}, {"cost": "12"}
    )
    code = _decision_code(app, win)
    # A new ID, too, which must not cost the decision its name.
    _type_in_preview(win, "TST_0 = {", "TST_first = { # typed", code)
    _select_decision(app, win, "Decision 1")
    (cost,) = [
        w for w in _descendants(win) if isinstance(w, tk.Entry) and w.get() == "12"
    ]
    _set_entry(cost, "13")
    _wizard_button(win, tr("decision.new_decision", "+ New Decision")).invoke()
    app.update()
    assert "# typed" in code.get("1.0", "end") and "13" not in code.get("1.0", "end")

    _wizard_button(win, tr("focus_code.apply_changes", "Apply Changes")).invoke()
    shown = code.get("1.0", "end")
    assert "TST_first = {" in shown and "cost = 13" in shown
    assert "TST_0 = {" not in shown
    session = json.loads((tmp_path / "decision.json").read_text("utf-8"))
    names = [dec["loc_name"] for dec in session["decs"]]
    assert names[:2] == ["Decision 0", "Decision 1"] and len(names) == 3
    _select_decision(app, win, "Decision 0")
    assert _record_id(win) == "TST_first"
    _wizard_button(win, tr("common.undo", "Undo")).invoke()
    shown = code.get("1.0", "end")
    assert "TST_0 = {" in shown and shown.count("ai_will_do = {") == 3
    assert errors == []


def test_decision_code_with_a_mistake_stays_open(app, opened, monkeypatch, tmp_path):
    shown: list[str] = []
    monkeypatch.setattr(
        "tkinter.messagebox.showerror", lambda _title, text, **_kw: shown.append(text)
    )
    monkeypatch.setattr(
        "tkinter.filedialog.asksaveasfilename", lambda **_kw: pytest.fail("exported")
    )
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path / "mod"))
    other = tk.Toplevel(app)
    mark_work_window(other)
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {"cost": "11"})
    code = _decision_code(app, win)
    _type_in_preview(win, "cost = 11", "cost = { 22", code)
    for label in (
        tr("decision.tab.preview", "Preview"),
        "localisation .yml",
        tr("common.generate", "Generate"),
        tr("common.export_txt", "Export .txt"),
        tr("common.copy_yml", "Copy .yml"),
        tr("common.save", "Save"),
        tr("common.close", "Close"),
    ):
        _wizard_button(win, label).invoke()
        assert shown.pop() and not shown, label
        assert "cost = { 22" in code.get("1.0", "end") and code.winfo_ismapped()
    assert not (tmp_path / "mod").exists()
    # The app can't close either, and the other windows are still there.
    assert not close_work_windows(app)
    assert shown.pop() and win.winfo_exists() and other.winfo_exists()

    _wizard_button(win, tr("focus_code.discard", "Discard")).invoke()
    assert "cost = 11" in code.get("1.0", "end")
    _wizard_button(win, tr("common.close", "Close")).invoke()
    assert not win.winfo_exists() and shown == []


def test_edited_scripted_loc_goes_into_its_file_only_if_the_user_agrees(
    app, opened, monkeypatch, tmp_path
):
    target = tmp_path / "scripted.txt"
    target.write_text("# kept\n", encoding="utf-8")
    monkeypatch.setattr(app, "edit_scripted_loc_file", str(target))
    answers = [None, False, True, True]
    monkeypatch.setattr(
        "tkinter.messagebox.askyesnocancel", lambda *a, **kw: answers.pop(0)
    )
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {})
    code = _decision_code(app, win)
    other_file = _wizard_button(win, "decisions .txt")

    def edit() -> None:
        _wizard_button(win, "scripted_loc .txt").invoke()
        _wizard_button(win, tr("common.edit", "Edit")).invoke()

    edit()
    other_file.invoke()  # nothing to ask about
    edit()
    code.replace("1.0", "end", "defined_text = { name = TST_typed }")
    _wizard_button(win, tr("common.generate", "Generate")).invoke()
    assert "TST_0 = {" in win.clipboard_get()
    other_file.invoke()  # cancel
    assert "TST_typed" in code.get("1.0", "end")
    other_file.invoke()  # no
    assert "TST_typed" not in code.get("1.0", "end")
    assert target.read_text("utf-8") == "# kept\n"
    edit()
    code.replace("1.0", "end", "defined_text = { name = TST_typed }")
    target.unlink()
    target.mkdir()  # can't be written
    other_file.invoke()  # yes
    assert "TST_typed" in code.get("1.0", "end")
    target.rmdir()
    target.write_text("# kept\n", encoding="utf-8")
    _wizard_button(win, tr("common.close", "Close")).invoke()  # yes
    assert not win.winfo_exists() and answers == []
    text = target.read_text("utf-8")
    assert text.startswith("# kept\n") and "TST_typed" in text


def test_decision_list_forgets_rows_that_scroll_out(app, opened, monkeypatch, tmp_path):
    """Selecting recolors every registered row, so scrolling must not pile up rows
    that no longer exist."""
    registries: list[decision_window.RecordRows] = []

    class Recorded(decision_window.RecordRows):
        def __init__(self) -> None:
            super().__init__()
            registries.append(self)

    errors: list[object] = []
    monkeypatch.setattr(
        app, "report_callback_exception", lambda *exc: errors.append(exc)
    )
    monkeypatch.setattr(decision_window, "RecordRows", Recorded)
    monkeypatch.setattr(
        decision_window, "autosave_path", lambda name: str(tmp_path / name)
    )
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **kw: True)
    saved = _saved_decisions(300)
    (tmp_path / "decision.json").write_text(json.dumps(saved), encoding="utf-8")
    app._decision_wizard()
    (win,) = opened()
    (registry,) = registries
    rows = next(w for w in _descendants(win) if isinstance(w, VirtualBlockList))
    deadline = time.monotonic() + 10
    while rows.block_count < 301:
        assert time.monotonic() < deadline, "the wizard never showed the records"
        app.update()

    def shown() -> list[tuple[tk.Frame, str, tk.Frame]]:
        return list(registry.live.values())

    def scroll(direction: int) -> set[str]:
        seen = set()
        while True:
            app.update()
            assert len(registry.live) == rows.live_count
            assert all(body.winfo_exists() for _bar, _color, body in shown())
            seen |= registry.live.keys()
            before = rows.canvas.yview()
            rows._scroll("scroll", str(direction), "pages")
            if rows.canvas.yview() == before:
                return seen

    top = set(registry.live)
    assert len(scroll(1)) == 301
    assert not top & registry.live.keys()
    assert len(scroll(-1)) == 301
    assert registry.live.keys() == top

    def colors(uid: str) -> tuple[str, set[str]]:
        bar, _color, body = registry.live[uid]
        return bar["bg"], {w["bg"] for w in (body, *_descendants(body))}

    first, second = (str(dec["uid"]) for dec in saved["decs"][:2])
    for picked, other in ((first, second), (second, first)):
        registry.live[picked][2].event_generate("<Button-1>")
        app.update()
        # The badge with the cost keeps its color.
        assert colors(picked) == (theme.BLUE, {theme.FC_SEL, theme.YELLOW_BG})
        assert colors(other) == (theme.BG_PANEL, {theme.BG_PANEL, theme.YELLOW_BG})
    assert errors == []


def test_a_new_decision_comes_into_view_and_an_undo_leads_back(
    app, opened, monkeypatch, tmp_path
):
    changes: list[dict[str, str]] = [{} for _ in range(60)]
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    lists = _record_list(win), _decision_preview(win)
    # On a small screen the list shows only the first rows, and a click needs one.
    _select_decision(app, win, "Decision 1")
    for button, new_id, name in (
        (tr("decision.new_decision", "+ New Decision"), "TAG_my_decision", None),
        (tr("common.duplicate", "Duplicate"), "TST_1_copy", "Decision 1"),
        (tr("decision.new_category", "+ New Category"), "TAG_my_category", None),
    ):
        # The search leaves the new record out, so it ends.
        _record_search(win).insert(0, "TST_4")
        app.update()
        _wizard_button(win, button).invoke()
        app.update()
        assert _record_search(win).get() == ""
        assert _record_id(win) == new_id
        assert all(
            _in_view(rows, name or _event_form(win)[0][1].get()) for rows in lists
        )
        assert not any(_in_view(rows, "Decision 4") for rows in lists)

        _wizard_button(win, tr("common.undo", "Undo")).invoke()
        app.update()
        assert _record_id(win) == "TST_1"
        assert all(_in_view(rows, "Decision 1") for rows in lists)


_ONCE = "fire_only_once — disappears after first use"
_COMPLETE = "complete_effect  (fires immediately on selection)"


def _field(win, name):
    """The field with this name in the form of the Decision Maker."""
    (label,) = _labels_reading(win, name.upper()) or _labels_reading(win, name)
    row = label.master
    while True:
        for widget in _descendants(row):
            if isinstance(widget, (tk.Entry, tk.Text, tk.Checkbutton, tk.Menubutton)):
                return widget
        row = row.master


def _shown_in_form(win, field):
    """Whether the form is scrolled to a place where a field is on the screen."""
    win.update()
    canvas = field.master
    while not isinstance(canvas, tk.Canvas):
        canvas = canvas.master
    top = field.winfo_rooty() - canvas.winfo_rooty()
    return 0 <= top <= canvas.winfo_height() - field.winfo_height()


def test_undo_in_the_decision_maker_takes_back_one_edit_at_a_time(
    app, opened, monkeypatch, tmp_path
):
    """#658: one Undo took back everything since the last button, and what it did."""
    errors = _callback_errors(app, monkeypatch)
    changes = {"cost": "1"}, {"cost": "2"}
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    cost = tr("decision.cost_pp", "COST (POLITICAL POWER)")
    once = tr("decision.toggle.fire_only_once", _ONCE)
    effect = tr("decision.field.complete_effect", _COMPLETE)

    def state() -> tuple[str, ...]:
        """What the form shows, and whether the script has it, too."""
        if _record_id(win) not in ("TST_0", "TST_1"):
            return (_record_id(win),)
        shown = _field(win, cost).get(), _field(win, effect).get("1.0", "end-1c")
        badge = "ONCE" if _labels_reading(win, "ONCE") else ""
        return (_record_id(win), *shown, badge)

    def go(name: str, field: str = "") -> tuple[str, ...]:
        """Click Undo or Redo. The cursor has to be in the field that has changed."""
        _wizard_button(win, tr(f"common.{name.lower()}", name)).invoke()
        app.update()
        if field:
            assert win.focus_lastfor() is _field(win, field)
            assert _shown_in_form(win, _field(win, field))
        return state()

    assert go("Undo") == go("Redo") == ("TAG_my_category",)
    _wizard_button(win, tr("decision.new_category", "+ New Category")).invoke()
    _select_decision(app, win, "Decision 0")
    for number in "05":
        _field(win, cost).insert("end", number)
    _field(win, once).invoke()
    _field(win, effect).insert("end", "add_stability = 0.1")
    app.update()
    _select_decision(app, win, "Decision 1")
    _field(win, cost).insert("end", "0")
    _wizard_button(win, tr("decision.new_decision", "+ New Decision")).invoke()
    app.update()

    code = _decision_code(app, win)
    edited = "TST_0", "105", "add_stability = 0.1", "ONCE"
    back = [
        (go("Undo"), ("TST_1", "20", "", "")),
        (go("Undo", cost), ("TST_1", "2", "", "")),
        (go("Undo", effect), ("TST_0", "105", "", "ONCE")),
        (go("Undo", once), ("TST_0", "105", "", "")),
        (go("Undo", cost), ("TST_0", "1", "", "")),
    ]
    assert [shown for shown, _expected in back] == [
        expected for _shown, expected in back
    ]
    assert "cost = 1\n" in code.get("1.0", "end") and "cost = 2\n" in code.get(
        "1.0", "end"
    )
    assert len(_labels_reading(_record_list(win), "TAG_my_category")) == 2
    assert go("Undo") == ("TAG_my_category",)
    assert len(_labels_reading(_record_list(win), "TAG_my_category")) == 1
    nothing = tr("common.status.nothing_to_undo", "  !  Nothing to undo")
    go("Undo")
    assert _labels_reading(win, nothing)

    go("Redo")
    assert len(_labels_reading(_record_list(win), "TAG_my_category")) == 2
    assert go("Redo", cost) == ("TST_0", "105", "", "")
    assert go("Redo", once) == ("TST_0", "105", "", "ONCE")
    assert go("Redo", effect) == edited
    assert go("Redo", cost) == ("TST_1", "20", "", "")
    assert go("Redo") == ("TAG_my_decision",)
    assert "add_stability = 0.1" in code.get("1.0", "end")
    go("Redo")
    assert _labels_reading(
        win, tr("common.status.nothing_to_redo", "  !  Nothing to redo")
    )

    # A text box tells about an edit a moment later, and Undo doesn't wait for that.
    _select_decision(app, win, "Decision 1")
    _field(win, effect).insert("end", "x")
    assert go("Undo", effect) == ("TST_1", "20", "", "")
    assert errors == []


def test_undo_keys_in_the_decision_form_take_back_edits_only(
    app, opened, monkeypatch, tmp_path
):
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {"cost": "1"})
    cost = tr("decision.cost_pp", "COST (POLITICAL POWER)")
    once = tr("decision.toggle.fire_only_once", _ONCE)
    effect = tr("decision.field.complete_effect", _COMPLETE)
    _wizard_button(win, tr("decision.new_decision", "+ New Decision")).invoke()
    _select_decision(app, win, "Decision 0")

    def press(field: str, key: str) -> tuple[str, str, bool, str]:
        """Press a key in a field: what has the keyboard then, and all values."""
        if key in ("<<Undo>>", "<<Redo>>"):
            # The key itself, because the window has a binding for it, too.
            key = app.event_info(key)[0]
        _press(app, _field(win, field), key)
        fields = {name: _field(win, name) for name in (cost, once, effect)}
        (now,) = [name for name, w in fields.items() if w is win.focus_get()]
        ticked = bool(_labels_reading(win, "ONCE"))
        return now, fields[cost].get(), ticked, fields[effect].get("1.0", "end-1c")

    _field(win, cost).icursor("end")
    press(cost, "<Key-0>")
    assert press(cost, "<Key-5>") == (cost, "105", False, "")
    _field(win, once).invoke()
    box = _field(win, effect)
    assert press(effect, "<Key-x>") == (effect, "105", True, "x")

    # A text box has steps of its own, which go first. The button is never undone.
    assert press(effect, "<<Undo>>") == (effect, "105", True, "")
    assert _field(win, effect) is box
    assert press(effect, "<<Undo>>") == (once, "105", False, "")
    assert press(once, "<<Undo>>") == (cost, "1", False, "")
    assert press(cost, "<<Undo>>") == (cost, "1", False, "")
    assert _labels_reading(win, "My Decision")
    assert press(cost, "<Control-y>") == (cost, "105", False, "")
    assert press(cost, "<Control-Shift-Z>") == (once, "105", True, "")
    assert press(once, "<<Redo>>") == (once, "105", True, "")
    # The next letter goes where the last one was.
    press(cost, "<<Undo>>")
    press(once, "<<Undo>>")
    press(cost, "<<Redo>>")
    assert press(cost, "<Key-7>") == (cost, "1057", False, "")

    # Outside of the form the keys go through all steps.
    for _ in range(3):
        _press(app, win, "<Control-z>")
    assert not _labels_reading(win, "My Decision")
    category = tr("decision.field.category_id", "Category ID")
    _press(app, _field(win, category), app.event_info("<<Redo>>")[0])
    assert not _labels_reading(win, "My Decision")
    for key in ("<Control-y>", "<Control-Shift-Z>", "<Control-y>"):
        _press(app, win, key)
    assert _labels_reading(win, "My Decision")
    assert _field(win, cost).get() == "1057"


def test_the_heading_of_a_decision_follows_its_fields(
    app, opened, monkeypatch, tmp_path
):
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {})
    _select_decision(app, win, "Decision 0")

    def heading() -> list[str]:
        """The badges and the ID above the form."""
        (button,) = [
            w for w in _buttons(win) if w["text"] == tr("common.duplicate", "Duplicate")
        ]
        return [
            w["text"] for w in _descendants(button.master) if isinstance(w, tk.Label)
        ]

    assert heading() == ["DECISION", "TST_0"]
    _field(win, tr("decision.field.decision_id", "Decision ID")).insert("end", "_new")
    assert heading() == ["DECISION", "TST_0_new"]
    boxes = [
        ("TARGETED", "decision.targeted_state", "State targeted (FROM = target state)"),
        (
            "MISSION",
            "decision.toggle.mission_mode",
            "Turn into a MISSION (adds days_mission_timeout)",
        ),
        ("ONCE", "decision.toggle.fire_only_once", _ONCE),
    ]
    expected = ["DECISION"]
    for badge, key, text in boxes:
        _field(win, tr(key, text)).invoke()
        expected.append(badge)
        assert heading() == [*expected, "TST_0_new"]
    _field(win, tr(*boxes[1][1:])).invoke()
    assert heading() == ["DECISION", "TARGETED", "ONCE", "TST_0_new"]

    _labels_reading(win, "My Category")[0].event_generate("<Button-1>")
    app.update()
    _field(win, tr("decision.field.category_id", "Category ID")).insert("end", "_new")
    assert heading() == ["CATEGORY", "TAG_my_category_new"]


def test_the_decision_form_stays_at_its_place_after_an_undo(
    app, opened, monkeypatch, tmp_path
):
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {}, {})
    last = tr("decision.field.priority_raw", "priority")
    canvas = max(
        (w for w in _descendants(_wizard_panes(win)[0]) if isinstance(w, tk.Canvas)),
        key=lambda w: w.winfo_rooty(),
    )
    undo = _wizard_button(win, tr("common.undo", "Undo"))
    _select_decision(app, win, "Decision 0")
    assert not _shown_in_form(win, _field(win, last))
    canvas.yview_moveto(1)
    app.update()
    place = canvas.yview()
    assert place[0] > 0 and _shown_in_form(win, _field(win, last))
    for _ in range(2):
        _field(win, last).insert("end", "0")
        undo.invoke()
        app.update()
        assert _field(win, last).get() == "1"
        assert canvas.yview() == pytest.approx(place)

    # From another decision the way leads to the field, not to the top of the form.
    _field(win, last).insert("end", "0")
    _select_decision(app, win, "Decision 1")
    assert canvas.yview()[0] == 0
    undo.invoke()
    app.update()
    assert _record_id(win) == "TST_0" and _shown_in_form(win, _field(win, last))


def test_undo_opens_the_tab_of_the_field(app, opened, monkeypatch, tmp_path):
    changes = {"targeted": "state"}, {"targeted": "state"}
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    _select_decision(app, win, "Decision 0")
    array = tr("decision.field.target_array", "TARGET_ARRAY (GAME ARRAY NAME)")

    def go(name: str, field: str) -> str:
        """Click Undo or Redo; the field it leads to has to be on the screen."""
        _wizard_button(win, tr(f"common.{name.lower()}", name)).invoke()
        app.update()
        widget = _field(win, field)
        assert win.focus_lastfor() is widget and _shown_in_form(win, widget)
        return widget["text"] if isinstance(widget, tk.Menubutton) else widget.get()

    _wizard_button(win, "target_array").invoke()
    _field(win, array).insert("end", "allies")
    mode = _field(win, "ON_MAP_MODE")["text"]
    _field(win, "ON_MAP_MODE")["menu"].invoke(1)
    assert _field(win, "ON_MAP_MODE")["text"] != mode
    # The tab stays open, and another one makes room for a field that is not on it.
    assert go("Undo", "ON_MAP_MODE") == mode
    assert _field(win, array).get() == "allies"
    _wizard_button(win, "targets = {}").invoke()
    assert not _labels_reading(win, array)
    assert go("Undo", array) == ""
    assert go("Redo", array) == "allies"
    assert go("Redo", "ON_MAP_MODE") != mode
    _select_decision(app, win, "Decision 1")
    assert not _labels_reading(win, array)


def test_a_box_that_clears_another_field_is_one_step(
    app, opened, monkeypatch, tmp_path
):
    changes = {"war_remove_tag": "GER"}
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, changes)
    _select_decision(app, win, "Decision 0")
    name = "war_with_on_remove = TAG"
    tag = tr("decision.field.target_tag", "TARGET TAG")
    assert _field(win, tag).get() == "GER"
    _field(win, name).invoke()
    app.update()
    assert not _labels_reading(win, tag)
    _wizard_button(win, tr("common.undo", "Undo")).invoke()
    app.update()
    assert _field(win, tag).get() == "GER"
    assert win.focus_lastfor() is _field(win, name)
    _wizard_button(win, tr("common.redo", "Redo")).invoke()
    app.update()
    assert not _labels_reading(win, tag)


def test_a_category_closes_with_its_arrow_or_another_click(
    app, opened, monkeypatch, tmp_path
):
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {}, {})
    records = _record_list(win)

    def click(text: str) -> None:
        _labels_reading(records, text)[0].event_generate("<Button-1>")
        app.update()

    def is_open() -> bool:
        return _in_view(records, "Decision 0")

    _select_decision(app, win, "Decision 0")
    click("My Category")
    assert is_open() and _record_id(win) == "TAG_my_category"
    form = _event_form(win)
    click("My Category")
    assert not is_open() and _event_form(win) == form
    (in_preview,) = _texts_reading(_decision_preview(win), "Decision 1")
    in_preview.event_generate("<Button-1>")
    app.update()
    assert is_open() and _record_id(win) == "TST_1"
    form = _event_form(win)
    click("▼")
    assert not is_open() and _event_form(win) == form
    click("My Category")
    assert is_open() and _record_id(win) == "TAG_my_category"

    # A search lists every match, so there is nothing to close.
    _record_search(win).insert(0, "Decision")
    app.update()
    click("▼")
    assert is_open()
    _record_search(win).delete(0, "end")
    app.update()
    assert is_open()


def test_a_click_on_the_open_decision_keeps_the_form(
    app, opened, monkeypatch, tmp_path
):
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, {}, {})
    _select_decision(app, win, "Decision 1")
    form = _event_form(win)
    _labels_reading(win, "Decision 1")[0].event_generate("<Button-1>")
    app.update()
    assert _event_form(win) == form
    _select_decision(app, win, "Decision 0")
    assert _event_form(win) != form


def test_a_search_in_the_decision_list_starts_at_its_top_and_ends_at_the_open_row(
    app, opened, monkeypatch, tmp_path
):
    changes: list[dict[str, str]] = [{} for _ in range(60)]
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    records, search = _record_list(win), _record_search(win)
    records._scroll("moveto", "1.0")
    app.update()
    assert not _in_view(records, "My Category")
    search.insert(0, "Decision")
    app.update()
    assert _in_view(records, "My Category")
    search.delete(0, "end")
    app.update()
    _labels_reading(records, "▼")[0].event_generate("<Button-1>")
    search.insert(0, "Decision 55")
    app.update()
    _select_decision(app, win, "Decision 55")
    search.delete(0, "end")
    app.update()
    assert _in_view(records, "Decision 55") and not _in_view(records, "My Category")


def test_a_tab_of_the_decision_maker_opens_at_the_selected_decision(
    app, opened, monkeypatch, tmp_path
):
    errors: list[object] = []
    monkeypatch.setattr(
        app, "report_callback_exception", lambda *exc: errors.append(exc)
    )
    changes: list[dict[str, str]] = [{} for _ in range(60)]
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    _wizard_button(win, tr("tab.code", "Code")).invoke()
    _record_list(win)._scroll("moveto", "1.0")
    _select_decision(app, win, "Decision 59")
    for tab in (
        tr("decision.tab.chain_view", "Chain View"),
        tr("decision.tab.preview", "Preview"),
    ):
        _wizard_button(win, tab).invoke()
        app.update()
        assert _in_view(_decision_preview(win), "Decision 59")
    assert errors == []


def test_a_deleted_decision_makes_way_for_the_next_match_of_a_search(
    app, opened, monkeypatch, tmp_path
):
    changes: list[dict[str, str]] = [{} for _ in range(12)]
    win = _open_saved_decisions(app, opened, monkeypatch, tmp_path, *changes)
    _record_search(win).insert(0, "Decision 1")  # and 10 and 11
    app.update()
    _select_decision(app, win, "Decision 10")
    opened_ids = []
    for _ in range(3):
        opened_ids.append(_record_id(win))
        _wizard_button(win, tr("common.delete", "Delete")).invoke()
        app.update()
    assert opened_ids == ["TST_10", "TST_11", "TST_1"]
    assert _record_id(win) == "" and _record_search(win).get() == "Decision 1"

    _wizard_button(win, tr("common.undo", "Undo")).invoke()
    app.update()
    assert _record_id(win) == "TST_1" and _in_view(_record_list(win), "Decision 1")


def test_block_list_rows_keep_their_height_and_scroll_with_the_wheel(app, opened):
    win = tk.Toplevel(app)
    win.geometry("300x200")
    rows = VirtualBlockList(win)
    rows.pack(fill="both", expand=True)
    sizes = [20, 70, 35]

    def build(height):
        def make(parent):
            frame = tk.Frame(parent, height=height)
            tk.Label(frame, text="row").place(x=0, y=0)
            return frame

        return make

    rows.set_blocks(
        [Block(build(sizes[i % 3]), sizes[i % 3], gap_before=5) for i in range(300)]
    )
    opened()
    rows.refresh()
    app.update()
    shown = rows.canvas.winfo_children()
    assert [w.winfo_height() for w in shown[:3]] == sizes
    assert [w.winfo_y() for w in shown[:3]] == [5, 30, 105]

    label = shown[0].winfo_children()[0]
    label.event_generate("<MouseWheel>", delta=-120)
    app.update()
    assert rows.canvas.canvasy(0) > 0
    rows.canvas.event_generate("<MouseWheel>", delta=-120 * 50)
    app.update()
    assert any(w.winfo_viewable() for w in rows.canvas.winfo_children())

    # A refresh still queued for the long list must not run on the short one.
    rows._schedule_refresh()
    rows.set_blocks([Block(build(20), 20)])
    app.update()
    assert rows.live_count == 1
    rows.set_blocks([])
    app.update()
    assert rows.live_count == 0
    assert rows.canvas.winfo_children() == []


def test_a_block_list_scrolls_to_a_block_once_it_is_on_the_screen(app, opened):
    win = tk.Toplevel(app)
    win.geometry("300x210")
    opened()
    rows = VirtualBlockList(win)

    def block(number: int) -> Block:
        return Block(
            lambda parent: tk.Label(parent, text=str(number), height=2),
            "row",
            key=f"row {number}",
        )

    rows.set_blocks([block(number) for number in range(100)], bottom_padding=8)
    rows.see("row 70")
    app.update()
    rows.pack(fill="both", expand=True)
    app.update()
    assert _in_view(rows, "70") and not _in_view(rows, "71")
    for key, shown in (
        ("row 71", "71"),
        ("row 71", "70"),  # nothing moves for a row that shows already
        ("row 99", "99"),
        ("row 0", "0"),
        ("row 100", "0"),  # there is no such row
        (None, "0"),
    ):
        rows.see(key)
        app.update()
        assert _in_view(rows, shown)
    rows.see("row 100")
    app.update()
    rows.set_blocks([block(number) for number in range(150)])
    app.update()
    assert _in_view(rows, "0")


def _press(app: tk.Tk, widget: tk.Misc, sequence: str) -> None:
    widget.focus_force()
    app.update()
    widget.event_generate(sequence, when="now")
    app.update()


def _ctrl(key: str) -> str:
    """*key* with Ctrl, or with Command on macOS."""
    return f"<{'Command' if sys.platform == 'darwin' else 'Control'}-{key}>"


def test_shortcuts_in_the_window_of_a_focus_leave_its_text_alone(app, monkeypatch):
    calls: list[str] = []
    for name in ("_load", "_save", "_export", "_validate_tree", "_undo", "_redo"):
        monkeypatch.setattr(app, name, lambda n=name, **_: calls.append(n))
    app._add_focus()
    app._focus_editor.open()
    app.update()
    fields = [
        w for w in _descendants(app._focus_editor.focus_panel) if w.winfo_viewable()
    ]
    entry = next(w for w in fields if isinstance(w, tk.Entry))
    text = next(w for w in fields if isinstance(w, tk.Text))
    commands = {
        "o": "_load",
        "s": "_save",
        "Shift-E": "_export",
        "Shift-V": "_validate_tree",
    }
    focuses = len(app.focuses)
    try:
        entry.delete(0, "end")
        entry.insert(0, "abc")
        entry.icursor(0)
        text.delete("1.0", "end")
        text.insert("1.0", "abc")
        text.mark_set("insert", "1.0")
        for field in (entry, text):
            _press(app, field, _ctrl("d"))
            _press(app, field, _ctrl("a"))
            assert field.selection_get().strip("\n") == "abc"
            for key, command in commands.items():
                _press(app, field, _ctrl(key))
                assert calls == [command], key
                calls.clear()
        assert entry.get() == text.get("1.0", "end-1c") == "abc"
        assert len(app.focuses) == focuses
        assert not app._multisel_mode and not app._multi_sel
        _press(app, entry, _ctrl("z"))
        _press(app, entry, _ctrl("y"))
        assert calls == ["_undo", "_redo"]
    finally:
        app._focus_editor.discard_draft()
        app._focus_editor.close()


def test_redo_in_a_text_box_has_the_keys_of_the_app(app, opened):
    text = tk.Text(tk.Toplevel(app), undo=True)
    text.pack()
    opened()
    for key in ("Shift-Z", "y") if sys.platform != "linux" else ("Shift-Z",):
        text.insert("1.0", "abc")
        text.edit_undo()
        assert text.get("1.0", "end-1c") == ""
        _press(app, text, _ctrl(key))
        assert text.get("1.0", "end-1c") == "abc", key
        text.delete("1.0", "end")
        text.edit_reset()


def test_a_click_with_ctrl_selects_more_and_a_drag_moves_the_view(app):
    app.geometry("1024x600")
    app.update()
    chosen = {901, 902}
    app.focuses.extend([Focus(id=901, x=60, y=60), Focus(id=902, x=61, y=61)])
    app._center_on_focus(901)
    app._redraw_now(RedrawChannel.VIEW | RedrawChannel.SCENE, reason="test")
    app.update()

    def mouse(event: str, x: float, y: float) -> None:
        app.cv.event_generate(event, x=round(x), y=round(y))
        app.update()

    try:
        for x, y in (app.w2c(60, 60), app.w2c(61, 61)):
            assert 0 < x < app.cv.winfo_width() and 0 < y < app.cv.winfo_height()
            mouse("<Motion>", x, y)
            mouse(_ctrl("ButtonPress-1"), x, y)
            mouse(_ctrl("ButtonRelease-1"), x, y)
        assert app._multi_sel == chosen
        left, top = app.offset
        x, y = app.w2c(59, 60)
        mouse(_ctrl("ButtonPress-1"), x, y)
        mouse(_ctrl("B1-Motion"), x + 30, y - 20)
        mouse(_ctrl("ButtonRelease-1"), x + 30, y - 20)
        assert app.offset == [left + 30, top - 20]
        assert app._multi_sel == chosen
    finally:
        app._escape()
        app.focuses.delete_many(list(chosen))
        app._redraw()


def test_ctrl_selects_more_rows_in_the_prerequisites_window(app, opened):
    before = app.selected
    focuses = [Focus(id=n, x=n - 900, y=60) for n in (901, 902, 903, 904)]
    app.focuses.extend(focuses)
    app.selected = focuses[0]
    try:
        app._pick_prereq()
        [win] = opened()
        [entry] = [w for w in win.winfo_children() if isinstance(w, tk.Entry)]
        [counter] = _labels_reading(win, "0 selected")
        [first] = _labels_reading(win, f"  {focuses[1].name}")
        _press(app, first, _ctrl("ButtonPress-1"))
        assert counter["text"] == "1 selected"
        # The delayed startup focus can reach the filter after the first click.
        entry.focus_force()
        app.update()
        [second] = _labels_reading(win, f"  {focuses[3].name}")
        _press(app, second, _ctrl("ButtonPress-1"))
        assert counter["text"] == "2 selected"
        _press(app, win, _ctrl("a"))
        assert counter["text"] == f"{len(app.focuses) - 1} selected"
    finally:
        app.selected = before
        app.focuses.delete_many([focus.id for focus in focuses])
        app._redraw()


def test_decision_wizard_record_shortcuts_stay_inside_the_wizard(
    app, opened, monkeypatch, tmp_path
):
    """#445: Delete, Undo and Duplicate act on records only inside the wizard,
    leave text fields alone, and do not outlive the window."""
    wizard_events: list[str] = []
    editor_events: list[str] = []
    callback_errors: list[object] = []
    delete_title = tr("decision.dialog.delete_category.title", "Delete Category")

    monkeypatch.setattr(
        decision_window, "autosave_path", lambda name: str(tmp_path / name)
    )
    real_add = decision_window.DecisionHistory.add
    real_restore = decision_window.restore_decision_state

    def counting_add(history, now):
        if not now.fields:
            wizard_events.append("snapshot")
        real_add(history, now)

    def counting_restore(*args, **kwargs):
        wizard_events.append("undo")
        return real_restore(*args, **kwargs)

    def confirm(title, *args, **kwargs):
        if title == delete_title:
            wizard_events.append("delete")
        return False

    monkeypatch.setattr(decision_window.DecisionHistory, "add", counting_add)
    monkeypatch.setattr(decision_window, "restore_decision_state", counting_restore)
    monkeypatch.setattr("tkinter.messagebox.askyesno", confirm)
    monkeypatch.setattr(app, "_undo", lambda: editor_events.append("undo"))
    monkeypatch.setattr(app, "_key_delete", lambda: editor_events.append("delete"))
    monkeypatch.setattr(
        app, "_duplicate_focus", lambda: editor_events.append("duplicate")
    )
    monkeypatch.setattr(
        app, "report_callback_exception", lambda *exc: callback_errors.append(exc)
    )

    record_keys = ("<Delete>", "<Control-z>", "<Control-Z>", "<Control-d>")
    editor_commands = ["undo", "delete", "duplicate"]
    for sequence in record_keys:
        assert app.bind_all(sequence) == ""

    for cycle in (1, 2):
        wizard_events.clear()
        app._decision_wizard()
        (win,) = opened()
        new_category = next(
            widget
            for widget in _descendants(win)
            if isinstance(widget, tk.Button)
            and widget.cget("text") == tr("decision.new_category", "+ New Category")
        )
        new_category.invoke()
        assert wizard_events == ["snapshot"]
        for sequence in record_keys:
            assert app.bind_all(sequence) == ""

        # Text fields keep their native Delete, Undo and Ctrl+D.
        entry = next(w for w in _descendants(win) if isinstance(w, tk.Entry))
        entry.delete(0, "end")
        entry.insert(0, "abc")
        entry.icursor(0)
        _press(app, entry, "<Delete>")
        assert entry.get() == "bc"
        text = next(w for w in _descendants(win) if isinstance(w, tk.Text))
        text.delete("1.0", "end")
        text.insert("1.0", "abc")
        text.mark_set("insert", "1.0")
        _press(app, text, "<Delete>")
        assert text.get("1.0", "end-1c") == "bc"
        _press(app, entry, "<Control-d>")
        for sequence in ("<Control-z>", "<Control-Z>", "<Control-d>"):
            _press(app, text, sequence)
        assert wizard_events == ["snapshot"]

        # Outside text fields each shortcut runs one record action.
        _press(app, win, "<Delete>")
        assert wizard_events == ["snapshot", "delete"]
        _press(app, win, "<Control-d>")
        assert wizard_events == ["snapshot", "delete", "snapshot"]
        _press(app, win, "<Control-z>")
        assert wizard_events == ["snapshot", "delete", "snapshot", "undo"]
        assert editor_events == editor_commands * (2 * (cycle - 1))

        # Keys in the main editor run its commands once and skip the wizard.
        wizard_events.clear()
        for sequence in ("<Control-z>", "<Delete>", "<Control-d>"):
            _press(app, app.cv, sequence)
        assert editor_events == editor_commands * (2 * (cycle - 1) + 1)
        assert wizard_events == []

        _close_wizard_window(win, app)
        for sequence in record_keys:
            assert app.bind_all(sequence) == ""

        # With the wizard gone, no callback is left behind.
        for sequence in ("<Control-z>", "<Delete>", "<Control-d>"):
            _press(app, app.cv, sequence)
        assert editor_events == editor_commands * (2 * cycle)
        assert wizard_events == []

    assert callback_errors == []


def test_additional_income_wizard_opens_in_md_mode(app, opened, monkeypatch):
    monkeypatch.setattr(app.index, "is_md", True)
    app._additional_income_wizard()
    _assert_built(opened())


def test_add_income_checks_its_fields_before_it_writes(
    app, opened, monkeypatch, tmp_path
):
    money = tmp_path / "common" / "scripted_effects" / "00_money_system.txt"
    money.parent.mkdir(parents=True)
    script = b"calculate_additional_income_rate = {\n\tset_variable = { base = 1 }\n}\n"
    money.write_bytes(script)
    index = {"root": str(tmp_path), "loaded": True, "is_md": True}
    for name, value in (index | {"idea_ids": ["UKR_grain"]}).items():
        monkeypatch.setattr(app.index, name, value)
    shown: list[str] = []
    for name in ("showwarning", "askyesno"):
        monkeypatch.setattr(
            f"tkinter.messagebox.{name}", lambda _title, text, **_: shown.append(text)
        )
    app._additional_income_wizard()
    (win,) = opened()
    idea, _tag, variable, amount, key, *_ = (
        w for w in _descendants(win) if isinstance(w, tk.Entry)
    )
    save = _wizard_button(win, tr("common.save", "Save"))

    save.invoke()  # the examples are only hints
    assert tr("income.field.variable_name", "Variable Name") in shown.pop()

    _set_entry(idea, "UKR_wheat")
    _set_entry(variable, "UKR other")
    _set_entry(amount, "5%")
    _set_entry(key, "UKR_grain_TT")
    save.invoke()
    assert "UKR other\n" in shown[0] and "5%\n" in shown.pop()

    _set_entry(variable, "UKR_other")
    _set_entry(amount, "0.05")
    save.invoke()  # and the user says No
    assert "UKR_wheat" in shown.pop()
    assert money.read_bytes() == script
    assert [path for path in tmp_path.rglob("*") if path.is_file()] == [money]

    _set_entry(idea, "UKR_grain")
    _set_entry(amount, "base")  # a variable of the money file
    save.invoke()
    assert not shown
    assert b"set_variable = { UKR_other = base }" in money.read_bytes()
    texts = tmp_path / "localisation" / "english" / "UKR_grain_l_english.yml"
    line = ' UKR_grain_TT: "$$[?UKR_other|+3] from §Y$UKR_grain$§!\\n"'
    assert line in texts.read_text(encoding="utf-8-sig").splitlines()


def test_character_wizard_opens_with_a_loaded_mod(app, opened, tmp_path, monkeypatch):
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    app._character_wizard()
    _assert_built(opened())


def test_undo_in_the_character_editor_stops_at_the_file_that_is_open(
    app, opened, tmp_path, monkeypatch
):
    folder = tmp_path / "common" / "characters"
    folder.mkdir(parents=True)
    files = {}
    for tag in ("UKR", "FRA"):
        files[tag] = f"characters = {{\n\t{tag}_one = {{\n\t}}\n}}\n"
        (folder / f"{tag}.txt").write_bytes(files[tag].encode())
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    app._character_wizard()
    (win,) = opened()
    widgets = _descendants(win)
    (script,) = [w for w in widgets if isinstance(w, tk.Text)]
    tag_field, id_field, *_others = [w for w in widgets if isinstance(w, tk.Entry)]

    def undo_all() -> str:
        for _ in range(4):
            _press(app, script, "<<Undo>>")  # not the same key on macOS
        return script.get("1.0", "end-1c")

    for tag, text in files.items():
        chosen = str(folder / f"{tag}.txt")
        monkeypatch.setattr(
            "tkinter.filedialog.askopenfilename", lambda chosen=chosen, **_: chosen
        )
        _wizard_button(win, tr("wizard.character.open", "Open file")).invoke()
        assert undo_all() == text
        script.insert("2.0", "# mine\n")
        assert undo_all() == text

    for field, text in ((tag_field, "GER"), (id_field, "GER_new")):
        field.delete(0, "end")
        field.insert(0, text)
    _wizard_button(win, tr("wizard.character.new", "New")).invoke()
    assert "GER_new" in undo_all()


@pytest.fixture
def sessions(monkeypatch, tmp_path) -> Path:
    """The folder where the four wizards of this test keep their sessions."""
    for module in ("decision.window", "event.window", "dyn_mod", "national_spirit"):
        monkeypatch.setattr(
            f"hoi4cm.wizards.{module}.autosave_path", lambda name: str(tmp_path / name)
        )
    return tmp_path


_SESSION_WIZARDS = {
    "_decision_wizard": "decision.json",
    "_event_wizard": "event.json",
    "_dyn_mod_wizard": "dyn_mod.json",
    "_national_spirit_wizard": "national_spirit.json",
}


def _type_id(win: tk.Toplevel, new_id: str) -> None:
    """Fill in the ID of a wizard's entry, a new category in the Decision Maker."""
    if win.title() == tr("wizard.decision.title", "Decision Maker"):
        _wizard_button(win, tr("decision.new_category", "+ New Category")).invoke()
    win.update()
    _set_entry(_event_form(win)[0][0], new_id)


@pytest.mark.parametrize("command", _SESSION_WIZARDS)
def test_a_wizard_saves_its_session_while_it_is_open(
    app, opened, sessions, monkeypatch, command
):
    monkeypatch.setattr("hoi4cm.wizards._session._AUTOSAVE_MS", 10)
    getattr(app, command)()
    (win,) = opened()
    _pump(app, 0.1)
    path = sessions / _SESSION_WIZARDS[command]
    assert not path.exists()  # nothing to save yet
    for new_id in ("TST_one", "TST_two"):
        _type_id(win, new_id)
        _until(app, lambda new=new_id: path.exists() and new in path.read_text("utf-8"))


@pytest.mark.parametrize("command", ["_decision_wizard", *list(_SESSION_WIZARDS)[2:]])
def test_a_declined_session_stays_until_something_changes(
    app, opened, sessions, monkeypatch, command
):
    questions: list[str] = []
    monkeypatch.setattr(
        "tkinter.messagebox.askyesno", lambda *a, **_: questions.append(a[0])
    )
    path = sessions / _SESSION_WIZARDS[command]
    for asked, new_id in enumerate(["TST_first", "", "TST_second"]):
        getattr(app, command)()
        (win,) = opened()
        _until(app, lambda count=asked: len(questions) == count)
        if new_id:
            _type_id(win, new_id)
        _wizard_button(win, tr("common.close", "Close")).invoke()
        assert (new_id or "TST_first") in path.read_text("utf-8")


def test_the_decision_maker_opens_only_once(app, opened, sessions):
    app._decision_wizard()
    (win,) = opened()
    app._decision_wizard()
    assert opened() == [win]
    _wizard_button(win, tr("common.close", "Close")).invoke()
    assert not opened()
    app._decision_wizard()
    assert len(opened()) == 1


def test_a_restored_spirit_keeps_its_modifiers(app, opened, sessions, monkeypatch):
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **_: True)
    path = sessions / "national_spirit.json"
    modifiers = [{"key": "stability_factor", "value": "0.1"}]
    for new_id in ("TST_first", "TST_second"):
        app._national_spirit_wizard()
        (win,) = opened()
        _pump(app, 0.1)  # it restores the session after a moment
        _type_id(win, new_id)
        _wizard_button(win, tr("common.close", "Close")).invoke()
        saved = json.loads(path.read_text("utf-8"))
        path.write_text(json.dumps({**saved, "modifiers": modifiers}), "utf-8")
    assert saved["mod_id"] == "TST_second" and saved["modifiers"] == modifiers


def test_closing_the_app_saves_the_sessions_of_open_wizards(
    app, opened, sessions, monkeypatch
):
    for command in _SESSION_WIZARDS:
        getattr(app, command)()
        _type_id(opened()[-1], "TST_mine")
    # The other tests still need this app, so its close stops after the wizards.
    monkeypatch.setattr(app, "_is_dirty", lambda: False)
    monkeypatch.setattr(app, "_recovery", None)
    monkeypatch.setattr(app._lifecycle, "begin_close", lambda: False)
    app._on_app_close()
    assert not opened()
    for name in _SESSION_WIZARDS.values():
        assert "TST_mine" in (sessions / name).read_text("utf-8")


def test_the_app_stays_open_with_a_wizard_that_the_user_keeps(
    app, opened, monkeypatch, tmp_path
):
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(app, "_is_dirty", lambda: False)
    questions: list[str] = []
    monkeypatch.setattr(
        "tkinter.messagebox.askyesnocancel", lambda *a, **_: questions.append(a[0])
    )
    app._event_wizard()
    (events,) = opened()
    app._character_wizard()
    win = next(other for other in opened() if other is not events)
    (script,) = [w for w in _descendants(win) if isinstance(w, tk.Text)]
    script.insert("end", "# mine")
    app._on_app_close()  # and Cancel
    assert questions == [tr("wizard.character.title", "Character Editor")]
    assert win.winfo_exists() and app._lifecycle.accepting
    assert events.winfo_exists()

    monkeypatch.setattr("tkinter.messagebox.askyesnocancel", lambda *a, **_: False)
    assert close_work_windows(app)
    assert not win.winfo_exists()


def test_closing_work_windows_leaves_the_others_open(app, opened):
    other, first, second = (tk.Toplevel(app) for _ in range(3))
    other.protocol("WM_DELETE_WINDOW", lambda: None)
    for win in (first, second):
        mark_work_window(win)
    # The user can close the second one while the first asks its question.
    first.protocol("WM_DELETE_WINDOW", lambda: (second.destroy(), first.destroy()))
    assert close_work_windows(app)
    assert opened() == [other]


def _wizard_panes(win: tk.Toplevel) -> tuple[tk.Misc, tk.Misc]:
    (body,) = [w for w in win.winfo_children() if isinstance(w, tk.PanedWindow)]
    assert str(body.cget("orient")) == "horizontal"
    left, right = (win.nametowidget(str(pane)) for pane in body.panes())
    assert left.winfo_rootx() < right.winfo_rootx()
    return left, right


def _wizard_button(win: tk.Toplevel, label: str) -> tk.Button:
    (button,) = [w for w in _buttons(win) if w.cget("text") == label]
    return button


@pytest.mark.parametrize(
    ("command", "text"),
    [
        ("_national_spirit_wizard", "A spirit granting special bonuses."),
        ("_dyn_mod_wizard", "Scaling bonuses from economic variables."),
        ("_additional_income_wizard", ""),
    ],
)
def test_a_line_break_in_a_description_reaches_the_script(
    app, opened, command, text, monkeypatch
):
    monkeypatch.setattr(app.index, "is_md", True)
    getattr(app, command)()
    (win,) = opened()
    for choice in _descendants(win):
        if isinstance(choice, tk.Radiobutton) and choice["value"] == "also_spirit":
            choice.invoke()
    (box,) = (b for b in _boxes_reading(win, text) if b["state"] == "normal")
    box.insert("1.0", "New\nline")
    app.update()
    _wizard_button(win, tr("common.generate", "Generate")).invoke()
    assert f'_desc: "New\\nline{text}"' in win.clipboard_get()


@pytest.mark.parametrize(
    "command",
    [
        "_national_spirit_wizard",
        "_dyn_mod_wizard",
        "_additional_income_wizard",
        "_character_wizard",
        "_decision_wizard",
        "_event_wizard",
    ],
)
def test_wizard_layout_and_output(app, opened, command, tmp_path, monkeypatch):
    from tkinter import ttk

    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(app.index, "is_md", True)
    errors = []
    monkeypatch.setattr(app, "report_callback_exception", lambda *e: errors.append(e))
    getattr(app, command)()
    (win,) = opened()
    win.geometry("840x480")
    if command == "_decision_wizard":
        _wizard_button(win, tr("decision.new_category", "+ New Category")).invoke()
    win.update()
    left, right = _wizard_panes(win)
    assert right.winfo_ismapped()
    form = max(
        (w for w in _descendants(left) if isinstance(w, tk.Canvas)),
        key=lambda w: w.winfo_rooty(),
    )
    assert form.winfo_ismapped() and form.cget("yscrollcommand")
    bar = next(w for w in form.master.winfo_children() if isinstance(w, ttk.Scrollbar))
    assert bar.configure("command")[-1] == bar.cget("command")
    fields = [w for w in _descendants(form) if isinstance(w, tk.Entry)]
    marker = "TEST_preview"
    if command == "_character_wizard":
        _set_entry(fields[0], "TAG")
        combo = next(w for w in _descendants(form) if isinstance(w, ttk.Combobox))
        combo.set(marker)
    else:
        _set_entry(fields[0], marker)
        if command in ("_decision_wizard", "_event_wizard"):
            _set_entry(fields[1], marker)
        fields[0].event_generate("<MouseWheel>", delta=-120)
        assert form.yview()[0] > 0
    if command == "_event_wizard":
        canvas = next(
            w
            for w in _descendants(right)
            if isinstance(w, tk.Canvas) and w.winfo_ismapped()
        )

        def preview_text():
            return [
                canvas.itemcget(i, "text")
                for i in canvas.find_all()
                if canvas.type(i) == "text"
            ]

        _pump(win, 2, until=lambda: marker.upper() in preview_text())
        assert not errors
        assert marker.upper() in preview_text()
        description, trigger, *_ = (
            w for w in _descendants(form) if isinstance(w, tk.Text)
        )
        description.insert("1.0", "Pasted description")

        def pasted():
            return any("Pasted description" in text for text in preview_text())

        _pump(win, 2, until=pasted)
        assert pasted()
        trigger.insert("1.0", "has_country_flag = just_inserted")
    else:
        _pump(win, 0.15)
        assert not errors
        assert any(
            marker in w.get("1.0", "end")
            for w in _descendants(right)
            if isinstance(w, tk.Text) and w.winfo_ismapped()
        )
    save, generate, close = (
        _wizard_button(win, label)
        for label in (
            tr("common.save", "Save"),
            tr("common.generate", "Generate"),
            tr("common.close", "Close"),
        )
    )
    assert save.master is generate.master is close.master
    assert save.winfo_x() < generate.winfo_x() < close.winfo_x()
    for action in (save, generate, close):
        assert action.winfo_ismapped()
        assert action.winfo_width() >= action.winfo_reqwidth()
        assert action.winfo_rooty() >= right.winfo_rooty() + right.winfo_height()
    generate.invoke()
    assert marker in win.clipboard_get()
    if command == "_event_wizard":
        assert "has_country_flag = just_inserted" in win.clipboard_get()
    assert not list(tmp_path.rglob("*.txt"))
    close.invoke()
    assert not win.winfo_exists()
    assert not errors


_SPIRITS = """ideas = {
	country = {
		UKR_spirit = {
			picture = ukr
			cost = 5
			available = { has_war = no } # in peace
			research_bonus = { infantry = 0.1 }
			modifier = {
				stability_factor = 0.05 # small
			}
			ai_will_do = { base = 1 }
		}
	}
}
"""
_MODIFIERS = """UKR_modifier = {
	enable = { has_war = no } # in peace
	remove_trigger = { has_war = yes }
	stability_factor = UKR_stability

	political_power_gain = 0.05 # small
}
"""


# What the button to load a record says in the two wizards.
_BROWSE = ("Browse Existing", "Browse Mod")


@pytest.fixture
def record_file(request, app, monkeypatch, tmp_path) -> Path:
    """The only file of a loaded mod, with one record for the wizard under test."""
    folder, script = {
        "_national_spirit_wizard": ("ideas", _SPIRITS),
        "_dyn_mod_wizard": ("dynamic_modifiers", _MODIFIERS),
    }[request.getfixturevalue("command")]
    path = tmp_path / "mod" / "common" / folder / "UKR.txt"
    path.parent.mkdir(parents=True)
    path.write_text(script, encoding="utf-8")
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path / "mod"))
    monkeypatch.setattr(app, "edit_ideas_file", "")
    for module in (national_spirit, dyn_mod):
        monkeypatch.setattr(module, "autosave_path", lambda name: str(tmp_path / name))
    return path


def _browse_record(app, win) -> None:
    """Load the only record of the mod into an open wizard."""
    (browse,) = [b for b in _buttons(win) if b["text"] in _BROWSE]
    browse.invoke()
    (dialog,) = [w for w in _descendants(win) if isinstance(w, tk.Toplevel)]
    (records,) = [w for w in _descendants(dialog) if isinstance(w, tk.Listbox)]
    records.selection_set(0)
    _wizard_button(dialog, tr("common.load_selected", "Load Selected")).invoke()
    app.update()
    assert not dialog.winfo_exists()


def _open_with_record(app, opened, command) -> tk.Toplevel:
    getattr(app, command)()
    (win,) = opened()
    _browse_record(app, win)
    return win


def _wizard_preview(win) -> tk.Text:
    _form, right = _wizard_panes(win)
    (text,) = [w for w in _descendants(right) if isinstance(w, tk.Text)]
    return text


def _type_in_preview(win, old: str, new: str, preview: tk.Text | None = None) -> None:
    """Edit the script in the preview, without applying that."""
    _wizard_button(win, tr("common.edit", "Edit")).invoke()
    text = preview or _wizard_preview(win)
    start = text.search(old, "1.0")
    assert start, f"{old} is not in {text.get('1.0', 'end')}"
    text.replace(start, f"{start}+{len(old)}c", new)


def _form_values(win) -> str:
    """Everything that the fields of a wizard hold."""
    form, _right = _wizard_panes(win)
    fields = _descendants(form)
    values = [w.get() for w in fields if isinstance(w, tk.Entry)]
    values += [w.get("1.0", "end") for w in fields if isinstance(w, tk.Text)]
    return "\n".join(values)


_PREVIEW_WIZARDS = pytest.mark.parametrize(
    "command", ["_national_spirit_wizard", "_dyn_mod_wizard"]
)


@_PREVIEW_WIZARDS
def test_an_edit_in_the_preview_reaches_the_form_and_the_file(
    app, opened, command, record_file
):
    loaded = record_file.read_text("utf-8")
    win = _open_with_record(app, opened, command)
    preview = _wizard_preview(win)
    assert "# FILE" in preview.get("1.0", "end")

    _type_in_preview(win, "0.05 # small", "0.25 # large")
    # Only the script of the record, as it stands in the file.
    typed = preview.get("1.0", "end-1c")
    assert typed.replace("0.25 # large", "0.05 # small") in loaded
    assert typed.count("UKR_") and "ideas = {" not in typed
    _wizard_button(win, tr("focus_code.apply_changes", "Apply Changes")).invoke()

    shown = preview.get("1.0", "end")
    assert "# FILE" in shown and "0.25 # large" in shown
    assert preview["state"] == "disabled"
    assert "0.25" in _form_values(win) and "0.05" not in _form_values(win)
    _wizard_button(win, tr("common.save", "Save")).invoke()
    assert record_file.read_text("utf-8") == loaded.replace(
        "0.05 # small", "0.25 # large"
    )


@_PREVIEW_WIZARDS
def test_an_edit_is_saved_to_the_file_when_that_has_a_new_name(
    app, opened, command, record_file
):
    loaded = record_file.read_text("utf-8")
    win = _open_with_record(app, opened, command)
    renamed = record_file.rename(record_file.with_name("renamed.txt"))
    _type_in_preview(win, "# small", "# saved")
    _wizard_button(win, tr("common.save", "Save")).invoke()
    assert renamed.read_text("utf-8") == loaded.replace("# small", "# saved")
    assert [file.name for file in renamed.parent.iterdir()] == [renamed.name]


@_PREVIEW_WIZARDS
def test_a_new_record_is_refused_when_the_mod_has_its_id(
    app, opened, command, record_file, monkeypatch
):
    before = record_file.read_bytes()
    refused: list[str] = []
    monkeypatch.setattr(
        "tkinter.messagebox.showerror", lambda _title, text, **_kw: refused.append(text)
    )
    getattr(app, command)()
    (win,) = opened()
    form, _right = _wizard_panes(win)
    entries = [w for w in _descendants(form) if isinstance(w, tk.Entry)]
    taken = "UKR_spirit" if command == "_national_spirit_wizard" else "UKR_modifier"
    _set_entry(entries[0], taken)
    _wizard_button(win, tr("common.save", "Save")).invoke()
    assert f"UKR.txt already has {taken}" in refused[0]
    files = [path for path in record_file.parents[2].rglob("*") if path.is_file()]
    assert files == [record_file]
    assert record_file.read_bytes() == before


@_PREVIEW_WIZARDS
def test_an_open_edit_is_part_of_what_a_wizard_saves_copies_and_restores(
    app, opened, command, record_file, monkeypatch
):
    loaded = record_file.read_text("utf-8")
    win = _open_with_record(app, opened, command)
    _type_in_preview(win, "# small", "# saved")
    _wizard_button(win, tr("common.save", "Save")).invoke()
    assert record_file.read_text("utf-8") == loaded.replace("# small", "# saved")

    _type_in_preview(win, "# saved", "# copied")
    _wizard_button(win, tr("common.generate", "Generate")).invoke()
    assert "0.05 # copied" in win.clipboard_get()

    _type_in_preview(win, "# copied", "# closed")
    _wizard_button(win, tr("common.close", "Close")).invoke()
    assert not win.winfo_exists()
    sessions = record_file.parents[3]
    _until(app, lambda: list(sessions.glob("*.json")))

    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **kw: True)
    getattr(app, command)()
    (win,) = opened()
    _until(app, lambda: "# closed" in _wizard_preview(win).get("1.0", "end"))
    _wizard_button(win, tr("common.save", "Save")).invoke()
    assert record_file.read_text("utf-8") == loaded.replace("# small", "# closed")


@_PREVIEW_WIZARDS
def test_a_broken_edit_is_refused_and_stays_open(
    app, opened, command, record_file, monkeypatch
):
    loaded = record_file.read_text("utf-8")
    shown: list[str] = []
    monkeypatch.setattr(
        "tkinter.messagebox.showerror", lambda _title, text, **_kw: shown.append(text)
    )
    win = _open_with_record(app, opened, command)
    _type_in_preview(win, "0.05 # small", "{ 0.05")
    for label in ("Save", "Generate", "Close"):
        _wizard_button(win, tr(f"common.{label.lower()}", label)).invoke()
    assert len(shown) == 3 and all("{ 0.05" in text for text in shown)
    assert record_file.read_text("utf-8") == loaded
    assert "{ 0.05" in _wizard_preview(win).get("1.0", "end")

    _wizard_button(win, tr("focus_code.discard", "Discard")).invoke()
    assert "0.05 # small" in _wizard_preview(win).get("1.0", "end")
    _wizard_button(win, tr("common.close", "Close")).invoke()
    assert not win.winfo_exists()


@_PREVIEW_WIZARDS
def test_a_record_with_a_broken_field_is_not_saved_or_edited(
    app, opened, command, record_file, monkeypatch
):
    loaded = record_file.read_text("utf-8")
    shown: list[str] = []
    monkeypatch.setattr(
        "tkinter.messagebox.showerror", lambda _title, text, **_kw: shown.append(text)
    )
    win = _open_with_record(app, opened, command)
    form, _right = _wizard_panes(win)
    (trigger,) = [
        w
        for w in _descendants(form)
        if isinstance(w, tk.Text) and w.get("1.0", "end-1c") == "has_war = no"
    ]
    trigger.insert("end-1c", " }")
    app.update()
    _wizard_button(win, tr("common.save", "Save")).invoke()
    _wizard_button(win, tr("common.edit", "Edit")).invoke()
    assert len(shown) == 2 and all("has_war = no }" in text for text in shown)
    assert record_file.read_text("utf-8") == loaded
    assert _wizard_button(win, tr("common.edit", "Edit"))


@_PREVIEW_WIZARDS
def test_loading_a_record_ends_an_edit_of_the_preview(
    app, opened, command, record_file
):
    win = _open_with_record(app, opened, command)
    _type_in_preview(win, "# small", "# lost")
    _browse_record(app, win)
    shown = _wizard_preview(win).get("1.0", "end")
    assert "# FILE" in shown and "# small" in shown and "# lost" not in shown
    assert _wizard_button(win, tr("common.edit", "Edit"))


@pytest.mark.parametrize("command", ["_national_spirit_wizard"])
def test_a_field_can_change_while_the_preview_is_edited(
    app, opened, command, record_file
):
    loaded = record_file.read_text("utf-8")
    win = _open_with_record(app, opened, command)
    _type_in_preview(win, "# small", "# typed")
    form, _right = _wizard_panes(win)
    entries = [w for w in _descendants(form) if isinstance(w, tk.Entry)]
    (cost,) = [w for w in entries if w.get() == "5"]
    _set_entry(cost, "7")
    assert "cost = 5" in _wizard_preview(win).get("1.0", "end")

    _wizard_button(win, tr("common.save", "Save")).invoke()

    expected = loaded.replace("# small", "# typed").replace("cost = 5", "cost = 7")
    assert record_file.read_text("utf-8") == expected
    assert cost.get() == "7"


@pytest.mark.parametrize(
    ("command", "old", "new", "file"),
    [
        (
            "_national_spirit_wizard",
            "{ factor = 1 }",
            "{ factor = 2 } # often",
            "TAG_my_spirit.txt",
        ),
        (
            "_dyn_mod_wizard",
            "TAG_stability_factor_var",
            "TAG_other_var # mine",
            "TAG_my_dynamic_modifier.txt",
        ),
    ],
)
def test_an_edit_of_a_new_record_is_saved_as_typed(
    app, opened, command, record_file, old, new, file
):
    getattr(app, command)()
    (win,) = opened()
    _type_in_preview(win, old, new)
    _wizard_button(win, tr("common.save", "Save")).invoke()
    assert new in record_file.with_name(file).read_text("utf-8")
    if command == "_dyn_mod_wizard":
        # A script doesn't have the tooltips of the form.
        assert "TAG_other_var = stability_factor_tt" in _form_values(win)


@pytest.mark.parametrize("is_new", [True, False])
def test_an_icon_that_the_mod_does_not_have_is_added_only_after_a_yes(
    app, opened, tmp_path, monkeypatch, is_new
):
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    app._dyn_mod_wizard()
    (win,) = opened()
    form, _right = _wizard_panes(win)
    _id, icon, *_others = [w for w in _descendants(form) if isinstance(w, tk.Entry)]
    _set_entry(icon, "GFX_idea_mine")
    questions = []
    monkeypatch.setattr(
        "tkinter.messagebox.askyesno",
        lambda _title, text, **_: questions.append(text) or is_new,
    )

    for _ in range(2):
        _wizard_button(win, tr("common.save", "Save")).invoke()

    (question,) = questions
    assert "GFX_idea_mine" in question
    declared = [p.read_text("utf-8") for p in tmp_path.glob("interface/*.gfx")]
    assert len(declared) == is_new
    assert all('name = "GFX_idea_mine"' in text for text in declared)


@_PREVIEW_WIZARDS
def test_a_wizard_whose_preview_fails_logs_that_and_stays_usable(
    app, opened, command, record_file, monkeypatch
):
    errors = _callback_errors(app, monkeypatch)
    logged: list[str] = []
    monkeypatch.setattr(_layout, "add_error", logged.append)
    win = _open_with_record(app, opened, command)
    before = _wizard_preview(win).get("1.0", "end")

    def fail(*_args):
        raise RuntimeError("no output")

    module = dyn_mod if command == "_dyn_mod_wizard" else national_spirit
    form, _right = _wizard_panes(win)
    record_id = next(w for w in _descendants(form) if isinstance(w, tk.Entry))
    with monkeypatch.context() as patch:
        patch.setattr(module, "apply_source", fail)
        _set_entry(record_id, "UKR_new")
    assert "Preview build failed: no output" in logged[-1]
    assert _wizard_preview(win).get("1.0", "end") == before

    _set_entry(record_id, "UKR_newer")
    assert "UKR_newer = {" in _wizard_preview(win).get("1.0", "end")
    assert not errors


@_PREVIEW_WIZARDS
def test_a_changed_field_leaves_the_preview_where_it_is(
    app, opened, command, record_file
):
    win = _open_with_record(app, opened, command)
    form, _right = _wizard_panes(win)
    trigger = next(w for w in _descendants(form) if isinstance(w, tk.Text))
    trigger.insert("end", "\n".join(["", *["always = yes"] * 80]))
    app.update()
    preview = _wizard_preview(win)
    preview.yview(20)
    app.update()

    trigger.insert("1.0", "is_ai = yes\n")
    app.update()

    assert "is_ai = yes" in preview.get("1.0", "end")
    assert preview.index("@0,0") == "21.0"


def test_a_new_spirit_has_its_name_picture_and_tag_from_its_id(app, opened):
    app._national_spirit_wizard()
    (win,) = opened()
    form, _right = _wizard_panes(win)
    spirit_id, name_key, picture = [
        w for w in _descendants(form) if isinstance(w, tk.Entry)
    ][:3]

    _set_entry(spirit_id, "UKR_spirit")
    app.update()

    assert (name_key.get(), picture.get()) == ("UKR_spirit", "GFX_idea_UKR_spirit")
    script = _wizard_preview(win).get("1.0", "end")
    assert "picture = UKR_spirit" in script and "original_tag = UKR" in script
    assert "TAG" not in script

    _set_entry(name_key, "UKR_shared")
    _set_entry(spirit_id, "POL_spirit")
    app.update()

    assert (name_key.get(), picture.get()) == ("UKR_shared", "GFX_idea_POL_spirit")
    script = _wizard_preview(win).get("1.0", "end")
    assert "name = UKR_shared" in script and "original_tag = POL" in script
    assert ' UKR_shared: "' in script and ' UKR_shared_desc: "' in script


@pytest.mark.parametrize("command", ["_national_spirit_wizard"])
def test_a_copy_of_a_spirit_gets_its_own_name_and_keeps_the_picture(
    app, opened, command, record_file
):
    script = _SPIRITS.replace("\t\t\tpicture = ukr\n", "")
    record_file.write_text(script, encoding="utf-8")
    win = _open_with_record(app, opened, command)
    form, _right = _wizard_panes(win)
    spirit_id, name_key, picture = [
        w for w in _descendants(form) if isinstance(w, tk.Entry)
    ][:3]
    assert "picture" not in _wizard_preview(win).get("1.0", "end")

    _set_entry(spirit_id, "UKR_copy")
    app.update()

    assert (name_key.get(), picture.get()) == ("UKR_copy", "GFX_idea_UKR_spirit")
    copy = _wizard_preview(win).get("1.0", "end")
    assert "picture = UKR_spirit\n" in copy and "name =" not in copy
    assert ' UKR_copy: "' in copy


@pytest.mark.parametrize("command", ["_national_spirit_wizard"])
def test_a_spirit_shows_and_saves_the_name_that_the_game_reads(
    app, opened, command, record_file, monkeypatch
):
    other = "\t\tUKR_old = { name = UKR_shared }\n\t}\n}\n"
    script = _SPIRITS.replace("picture = ukr", "name = UKR_shared\n\t\t\tpicture = ukr")
    record_file.write_text(script.replace("\t}\n}\n", other), encoding="utf-8")
    texts = record_file.parents[2] / "localisation" / "english" / "UKR_l_english.yml"
    texts.parent.mkdir(parents=True)
    loaded = 'l_english:\n UKR_shared: "Reform"\n UKR_shared_desc: "Text"\n'
    texts.write_bytes(loaded.encode("utf-8-sig"))
    asked: list[str] = []
    answers = [False, True]

    def ask(_title, message, **_options):
        asked.append(message)
        return answers.pop(0)

    monkeypatch.setattr(national_spirit.messagebox, "askyesno", ask)
    win = _open_with_record(app, opened, command)
    form, _right = _wizard_panes(win)
    (name,) = [
        w for w in _descendants(form) if isinstance(w, tk.Entry) and w.get() == "Reform"
    ]
    assert "Text" in _form_values(win)
    save = _wizard_button(win, tr("common.save", "Save"))

    _set_entry(name, "New name")
    save.invoke()
    assert "UKR_old" in asked[0] and "UKR_spirit" not in asked[0]
    assert texts.read_bytes().decode("utf-8-sig") == loaded

    for _ in range(2):  # The second save has nothing to change or ask.
        save.invoke()
        assert texts.read_bytes().decode("utf-8-sig") == loaded.replace(
            "Reform", "New name"
        )
    assert len(asked) == 2
    assert list(texts.parent.iterdir()) == [texts]


@pytest.mark.parametrize("command", ["_national_spirit_wizard"])
def test_an_edit_takes_the_extra_modifiers_into_the_list(
    app, opened, command, record_file
):
    win = _open_with_record(app, opened, command)
    form, _right = _wizard_panes(win)
    boxes = [w for w in _descendants(form) if isinstance(w, tk.Text)]
    extra = [box for box in boxes if box["wrap"] == "none"][-1]
    extra.insert("1.0", "UKR_factor = 1")
    app.update()

    _type_in_preview(win, "0.05 # small", "0.25")
    _wizard_button(win, tr("focus_code.apply_changes", "Apply Changes")).invoke()

    assert extra.get("1.0", "end-1c") == ""
    assert _wizard_preview(win).get("1.0", "end").count("UKR_factor = 1") == 1


@pytest.mark.parametrize("command", ["_national_spirit_wizard"])
def test_the_modifier_search_does_not_touch_the_ai_value(
    app, opened, command, record_file
):
    win = _open_with_record(app, opened, command)
    form, _right = _wizard_panes(win)
    widgets = list(_descendants(form))
    add = _wizard_button(win, tr("modifier.add", "+ Add Modifier"))
    entries = [w for w in widgets if isinstance(w, tk.Entry)]
    ai = entries[-1]
    # The search box is the last field before the button.
    search = [w for w in entries if widgets.index(w) < widgets.index(add)][-1]
    hint = search.get()
    _set_entry(ai, "")
    search.event_generate("<FocusIn>")
    search.event_generate("<FocusOut>")
    assert (ai.get(), search.get()) == ("", hint)

    _set_entry(search, "war_support_weekly")
    add.invoke()

    assert "war_support_weekly = " in _wizard_preview(win).get("1.0", "end")
    _set_entry(ai, "3")
    assert "ai_will_do = { base = 3 }" in _wizard_preview(win).get("1.0", "end")


def test_decision_commands_fit_with_long_translations(app, opened, monkeypatch):
    from hoi4cm.core import i18n

    monkeypatch.setattr(i18n, "I18N_STRINGS", i18n.load_strings("de"))
    monkeypatch.setattr(app.index, "loaded", True)
    app._decision_wizard()
    (win,) = opened()
    win.geometry("800x460")
    win.update()
    for frame in win.winfo_children():
        if isinstance(frame, tk.Frame):
            for command in _buttons(frame):
                assert command.winfo_ismapped(), command.cget("text")
                assert command.winfo_width() >= command.winfo_reqwidth(), command.cget(
                    "text"
                )
                assert command.winfo_x() + command.winfo_width() <= frame.winfo_width()


def test_edit_targets_prompt_opens_with_a_loaded_mod(
    app, opened, tmp_path, monkeypatch
):
    for rel in ("common/ideas/a.txt", "events/b.txt", "common/national_focus/f.txt"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True)
        path.write_text("", encoding="utf-8")
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    app._show_post_load_prompt()
    _assert_built(opened())


def test_edit_targets_take_a_file_from_the_list_on_double_click_only(
    app, opened, tmp_path, monkeypatch
):
    folder = tmp_path / "common" / "national_focus"
    folder.mkdir(parents=True)
    france, ukraine = (str(folder / f"05_{tag}.txt") for tag in ("FRA", "UKR"))
    for path in (france, ukraine):
        Path(path).write_text("", encoding="utf-8")
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(app.workspace.main_tree, "file_path", ukraine)
    app._show_post_load_prompt()
    (win,) = opened()
    win.update()
    widgets = _descendants(win)
    paths = [entry for entry in widgets if isinstance(entry, tk.Entry)]
    (target,) = [entry for entry in paths if entry.get()]
    (files,) = [rows for rows in widgets if isinstance(rows, tk.Listbox)]

    def click(row: int, *milliseconds: int) -> str:
        x, y, _width, _height = files.bbox(row)
        for moment in milliseconds:
            files.event_generate("<Button-1>", x=x, y=y, time=moment)
            files.event_generate("<ButtonRelease-1>", x=x, y=y, time=moment)
        assert files.curselection() == (row,)
        return target.get()

    assert click(0, 1000) == ukraine
    assert click(0, 5000, 5100) == france
    assert click(1, 9000) == france
    _press(app, files, "<Return>")
    assert target.get() == ukraine

    click(0, 20000, 20100)
    _wizard_button(win, tr("common.confirm", "Confirm")).invoke()
    assert app.workspace.main_tree.export_path == france


def test_tree_fields_write_to_the_open_project_and_show_a_replaced_one(
    app, monkeypatch
):
    monkeypatch.setattr(app.workspace, "main_tree", TreeDocument())
    fields = app._tree_fields
    fields.show()

    fields.tree_id.set("TST_tree")
    fields.cfp_x.set("120")
    fields.cfp_x.set("-")  # half typed, so the last number stays
    metadata = app.workspace.main_tree.metadata
    assert (metadata.tree_id, metadata.cfp_x, metadata.cfp_y) == ("TST_tree", 120, None)
    fields.cfp_x.set("")
    assert metadata.cfp_x is None

    replacement = TreeMetadata(tree_id="NEW_tree", cfp_y=7)
    monkeypatch.setattr(app.workspace, "main_tree", TreeDocument(metadata=replacement))
    fields.show()
    shown = (fields.tree_id.get(), fields.cfp_x.get(), fields.cfp_y.get())
    assert shown == ("NEW_tree", "", "7")
    assert replacement == TreeMetadata(tree_id="NEW_tree", cfp_y=7)


def test_ctrl_y_redoes_in_a_text_box_instead_of_pasting(app):
    box = tk.Text(app, undo=True)
    box.pack()
    box.insert("1.0", "typed")
    app.clipboard_clear()
    app.clipboard_append("from the clipboard")
    _press(app, box, "<<Undo>>")  # not the same key on macOS
    assert box.get("1.0", "end-1c") == ""
    _press(app, box, "<Control-y>")
    assert box.get("1.0", "end-1c") == "typed"
    box.destroy()


def test_undo_takes_back_what_is_typed_in_tree_settings(app, monkeypatch, tmp_path):
    path = tmp_path / "05_TST.txt"
    script = "focus_tree = { id = TST_tree focus = { id = TST_a x = 1 y = 1 } }"
    path.write_text(script, encoding="utf-8")
    monkeypatch.setattr(app, "_confirm_discard", lambda **_kw: True)
    before = [focus.name for focus in app.focuses.values()]
    app._import_txt(path=str(path))
    _run_loop_until(app, lambda: app.workspace.main_tree.file_path == str(path))
    editor, fields = app._focus_editor, app._tree_fields
    editor.open_tree_settings()
    tree_id, x, y = (
        entry
        for entry in _descendants(editor.tree_panel)
        if isinstance(entry, tk.Entry)
    )

    def type_in(entry: tk.Entry, text: str) -> None:
        entry.focus_force()
        app.update()
        for letter in text:
            entry.insert("end", letter)
        editor.window.focus_force()
        app.update()

    def shown() -> tuple[str, str, str]:
        metadata = app.workspace.main_tree.metadata
        texts = fields.tree_id.get(), fields.cfp_x.get(), fields.cfp_y.get()
        stored = metadata.tree_id, metadata.cfp_x or "", metadata.cfp_y or ""
        assert texts == tuple(str(value) for value in stored)
        assert f" {metadata.tree_id} " in app.title()
        assert [focus.name for focus in app.focuses.values()] == ["TST_a"]
        return texts

    for entry, text in ((x, "77"), (x, "7"), (tree_id, "_new"), (y, "-")):
        type_in(entry, text)
    assert fields.cfp_y.get() == "-"  # not a number yet
    _press(app, x, "<Control-z>")
    assert shown() == ("TST_tree_new", "777", "")
    _press(app, x, "<Control-z>")
    assert shown() == ("TST_tree", "777", "")
    _press(app, x, "<Control-z>")
    assert shown() == ("TST_tree", "77", "")
    _press(app, x, "<Control-z>")
    assert shown() == ("TST_tree", "", "")
    app.clipboard_clear()
    app.clipboard_append("5")
    _press(app, x, "<Control-y>")
    assert shown() == ("TST_tree", "77", "")
    for _ in range(2):
        _press(app, x, "<Control-z>")
    assert [focus.name for focus in app.focuses.values()] == before
    editor.close()


@pytest.mark.parametrize(("action", "keep"), [("Skip", True), ("Confirm", False)])
def test_edit_targets_retains_offline_destination_only_on_skip(
    app, opened, tmp_path, monkeypatch, action, keep
):
    relative = "common/national_focus/TST.txt"
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(app.workspace.main_tree, "file_path", relative)

    app._show_post_load_prompt()
    (win,) = opened()
    _wizard_button(win, tr(f"common.{action.lower()}", action)).invoke()

    assert app.workspace.main_tree.export_path == ""
    assert app.workspace.main_tree.file_path == (relative if keep else "")


@pytest.fixture
def script_box(app):
    """A script field with undo, as the wizards have it."""
    box = tk.Text(app, undo=True)
    yield box
    box.destroy()


def _open_picker(app, opened, open_picker, box):
    """The picker's window, search box, list and preview."""
    open_picker(app, box)
    (win,) = opened()
    return win, *(
        next(w for w in _descendants(win) if isinstance(w, kind))
        for kind in (tk.Entry, tk.Listbox, tk.Text)
    )


@pytest.mark.parametrize(
    ("picker", "script"),
    [
        (open_effect_picker, "add_political_power = 100"),
        (open_trigger_picker, "always = yes"),
        (open_modifier_picker, "ai_badass_factor = 0.1"),
        (
            partial(open_modifier_picker, variables=True),
            "ai_badass_factor = TAG_ai_badass_factor_var = ai_badass_factor_tt",
        ),
    ],
)
def test_script_picker_inserts_the_entry_it_shows(
    app, opened, script_box, picker, script
):
    win, _search, _rows, preview = _open_picker(app, opened, picker, script_box)
    assert preview.get("1.0", "end-1c") == script

    next(b for b in _buttons(win) if "Insert" in b.cget("text")).invoke()

    assert script_box.get("1.0", "end-1c") == script
    assert not win.winfo_exists()


def test_picker_preview_follows_the_search_the_list_and_the_fields(
    app, opened, script_box
):
    win, search, rows, preview = _open_picker(
        app, opened, open_effect_picker, script_box
    )

    def shown() -> str:
        return preview.get("1.0", "end-1c")

    def field(kind):
        """The last field of this kind; the search box is the first entry."""
        return [w for w in _descendants(win) if isinstance(w, kind)][-1]

    search.insert(0, "add popularity")
    assert shown().startswith("add_popularity = {")
    field(tk.Entry).insert("end", "9")
    assert "popularity = 0.059" in shown()
    search.insert("end", "")
    assert "popularity = 0.059" in shown(), "the entry stays, and so do its values"

    search.delete(0, "end")
    search.insert(0, "if")
    field(tk.Text).insert("end", "\nadd_stability = 0.1")
    win.update()
    assert shown().startswith("if = {")
    assert "\n\tadd_stability = 0.1\n" in shown()

    _press(app, search, "<Down>")
    _press(app, rows, "<Down>")
    assert shown().split()[0] == rows.get(1).split()[0] != "if"


def test_picker_without_a_match_has_nothing_to_insert(app, opened, script_box):
    win, search, rows, preview = _open_picker(
        app, opened, open_trigger_picker, script_box
    )
    search.insert(0, "no such trigger")

    assert rows.size() == 0 and preview.get("1.0", "end-1c") == ""
    assert _labels_reading(win, tr("trigger_picker.none_found", "No triggers found"))
    insert = next(b for b in _buttons(win) if "Insert" in b.cget("text"))
    assert insert["state"] == "disabled"
    _press(app, search, "<Return>")
    assert win.winfo_exists()

    search.delete(0, "end")
    assert insert["state"] == "normal"


# Windows sends <Return> for the Enter key of the number pad, too.
_ENTER_KEYS = ["<Return>"] if sys.platform == "win32" else ["<Return>", "<KP_Enter>"]


@pytest.mark.parametrize("enter", _ENTER_KEYS)
def test_enter_leads_through_the_picker(app, opened, script_box, enter):
    win, search, _rows, _preview = _open_picker(
        app, opened, open_effect_picker, script_box
    )
    search.insert(0, "add stability")
    _press(app, search, enter)
    field = win.focus_get()
    assert isinstance(field, tk.Entry) and field.selection_get() == "0.05"
    field.delete(0, "end")
    field.insert(0, "0.2")
    _press(app, field, "<Return>")
    assert not win.winfo_exists()

    win, search, _rows, _preview = _open_picker(
        app, opened, open_trigger_picker, script_box
    )
    search.insert(0, "has_attache")
    _press(app, search, "<Return>")  # it has no fields
    assert not win.winfo_exists()
    lines = script_box.get("1.0", "end-1c").splitlines()
    assert lines == ["add_stability = 0.2", "has_attache = yes"]


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("", "x = {\n\ty = z\n}"),
        ("  \n\n", "x = {\n\ty = z\n}"),
        ("a = b", "a = b\nx = {\n\ty = z\n}"),
        ("a = {\n\tb = c\n}\n \n", "a = {\n\tb = c\n}\nx = {\n\ty = z\n}"),
        # A wizard's older session can have all of it indented.
        ("\ta = b\n\n\tc = {\n\t}", "\ta = b\n\n\tc = {\n\t}\n\tx = {\n\t\ty = z\n\t}"),
    ],
)
def test_inserted_script_gets_its_own_lines_and_can_be_undone(
    script_box, typed, expected
):
    script_box.insert("1.0", typed)

    insert_script(script_box, "x = {\n\ty = z\n}")
    assert script_box.get("1.0", "end-1c") == expected

    insert_script(script_box, "last = yes")
    script_box.edit_undo()
    assert script_box.get("1.0", "end-1c") == expected
    script_box.edit_undo()
    assert script_box.get("1.0", "end-1c") == typed


def test_entry_list_narrows_a_search_to_a_category(app, opened):
    window, told = tk.Toplevel(app), []
    entries = {
        "a_flag": {"label": "A Flag", "cat": "Flags"},
        "war_flag": {"label": "At War", "cat": "War"},
        "war": {"label": "War", "cat": "War"},
        "hidden_war": {"label": "Hidden", "cat": "Other mod"},
    }
    picker = EntryList(
        window, entries, ["Flags", "War"], lambda: None, on_select=told.append
    )
    picker.entry.insert(0, "flag")
    picker._category.set("War")
    assert picker.listbox.get(0, "end") == ("  war_flag  —  At War",)
    picker.entry.delete(0, "end")
    assert picker.selected() == ["war_flag"]
    picker._category.set("Flags")
    picker.entry.insert(0, "war")
    assert picker.selected() == []
    picker._category.set("")

    assert picker.listbox.get(0, "end") == ("  war_flag  —  At War", "  war")
    assert told == ["a_flag", "war_flag", "a_flag", "", "war_flag"]


def test_modifier_fields_have_a_picker_for_their_format(
    app, opened, monkeypatch, tmp_path
):
    label = tr("modifier_picker.button", "+ Insert modifier")

    def insert(win, button, box):
        button.invoke()
        picker = next(w for w in win.winfo_children() if isinstance(w, tk.Toplevel))
        search = next(w for w in _descendants(picker) if isinstance(w, tk.Entry))
        search.insert(0, "army_org")
        next(b for b in _buttons(picker) if "+ Insert" in b.cget("text")).invoke()
        return box.get("1.0", "end-1c").splitlines()[-1]

    app._dyn_mod_wizard()
    (win,) = opened()
    boxes = [w for w in _descendants(win) if isinstance(w, tk.Text)]
    variables = next(b for b in boxes if "= TAG_" in b.get("1.0", "end"))
    constants = boxes[boxes.index(variables) + 1]
    first, second = (b for b in _buttons(win) if b.cget("text") == label)
    line = "army_org = TAG_army_org_var = army_org_tt"
    constants.insert("1.0", "stability_factor = 0.1")
    for button, box, added in (
        (first, variables, line),
        (second, constants, "army_org = 5"),
    ):
        before = box.get("1.0", "end-1c")
        assert insert(win, button, box) == added
        box.edit_undo()
        assert box.get("1.0", "end-1c") == before
    win.destroy()

    win = _open_saved_decisions(
        app, opened, monkeypatch, tmp_path, {"modifier": "a = b", "days_remove": "5"}
    )
    _select_decision(app, win, "Decision 0")
    box = next(
        w
        for w in _descendants(win)
        if isinstance(w, tk.Text) and w.get("1.0", "end-1c") == "a = b"
    )
    assert insert(win, _wizard_button(win, label), box) == "army_org = 5"


def test_national_spirit_adds_the_modifier_with_a_usual_value(app, opened):
    app._national_spirit_wizard()
    (win,) = opened()
    rows = next(w for w in _descendants(win) if isinstance(w, tk.Listbox))
    search = next(
        w for w in _descendants(rows.master.master) if isinstance(w, tk.Entry)
    )
    search.insert(0, "army org")
    _wizard_button(win, tr("modifier.add", "+ Add Modifier")).invoke()
    search.delete(0, "end")
    search.insert(0, "political_power_f")
    _press(app, search, "<Return>")

    entries = modifier_entries()
    for name in ("army_org", "political_power_factor"):
        value = entries[name]["fields"][0][2]
        assert any(
            isinstance(w, tk.Text) and f"{name} = {value}" in w.get("1.0", "end")
            for w in _descendants(win)
        )


def test_lists_offer_millennium_dawn_only_for_that_mod(app):
    lists = ((EFFECT_CATS, EFFECT_DEFS), (MODIFIER_CATS, MODIFIER_DEFS))
    for is_md in (True, False):
        app.index.is_md = is_md
        app._apply_md_visibility()
        for shown, entries in lists:
            categories = {entry["cat"] for entry in entries.values()}
            of_md = {name for name in categories if name.startswith("MD ")}
            assert of_md and set(shown) == categories - (set() if is_md else of_md)


def test_gfx_browsers_open(app, opened, tmp_path, monkeypatch) -> None:
    image = pytest.importorskip("PIL.Image")
    goals = tmp_path / "gfx" / "interface" / "goals"
    goals.mkdir(parents=True)
    # A real image: a failed decode would log from a worker thread (#319).
    image.new("RGBA", (8, 8), "#123456").save(goals / "icon.png")
    monkeypatch.setattr("tkinter.filedialog.askdirectory", lambda **kw: str(goals))
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(
        app.app_config, "path_goals", os.path.join("gfx", "interface", "goals")
    )

    open_universal_gfx_browser(
        app, on_select=lambda *a: None, index=app.index, config=app.app_config
    )
    open_gfx_placement_editor(
        app,
        initial_items=[],
        on_confirm=lambda *a: None,
        index=app.index,
        config=app.app_config,
    )
    open_focus_icon_browser(
        app,
        on_select=lambda *a: None,
        current_gfx="",
        index=app.index,
        config=app.app_config,
    )

    windows = opened()
    assert len(windows) == 3
    assert all(window.winfo_children() for window in windows)


def _set_entry(entry: tk.Entry, value: str) -> None:
    entry.delete(0, "end")
    entry.insert(0, value)


def test_gfx_placement_editor_edits_one_picture_and_follows_drags(app, opened) -> None:
    confirmed: list[tuple[list[dict], str]] = []
    first: dict[str, object] = {"gfx_key": "GFX_a", "abs_path": "", "role": "picture"}
    first |= {"x": 20, "y": 40, "w": 60, "h": 60}
    second: dict[str, object] = {"gfx_key": "GFX_b", "abs_path": "", "role": "icon"}
    second |= {"x": 200, "y": 40, "w": 60, "h": 60}
    open_gfx_placement_editor(
        app,
        initial_items=[first, second],
        on_confirm=lambda items, code: confirmed.append((items, code)),
    )
    (win,) = opened()
    nodes = _descendants(win)
    entries = [w for w in nodes if isinstance(w, tk.Entry)]
    canvas = next(w for w in nodes if isinstance(w, tk.Canvas))
    code_box = next(w for w in nodes if isinstance(w, tk.Text))
    assert len(entries) == 8

    def shapes(kind: str, option: str) -> list[tuple[list[float], str]]:
        """Where the shapes of this kind are that have a value for this option."""
        found = [
            (canvas.coords(shape), str(canvas.itemcget(shape, option)))
            for shape in canvas.find_all()
            if canvas.type(shape) == kind
        ]
        return sorted(shape for shape in found if shape[1])

    def outlines() -> list[list[float]]:
        return [coords for coords, _dash in shapes("rectangle", "dash")]

    def question_marks() -> list[list[float]]:
        return [coords for coords, text in shapes("text", "text") if text == "?"]

    for entry, value in zip(entries[:4], ("100", "60", "80", "50"), strict=True):
        _set_entry(entry, value)
    win.update()

    assert (first["x"], first["y"], first["w"], first["h"]) == (100, 60, 80, 50)
    assert outlines() == [[100, 60, 180, 110], [200, 40, 260, 100]]
    # A picture that can't be loaded shows one question mark in its center.
    assert question_marks() == [[140, 85], [230, 70]]
    code = code_box.get("1.0", "end")
    assert "x=100 y=60" in code
    assert "width=80 height=50" in code
    assert (second["x"], second["y"], second["w"], second["h"]) == (200, 40, 60, 60)
    assert [e.get() for e in entries[4:]] == ["200", "40", "60", "60"]

    # A drag by the question mark takes the whole picture along. It snaps to the
    # 20 px grid and is reflected in the entries.
    win.update()
    canvas.event_generate("<Motion>", x=140, y=85, warp=True)
    win.update()
    canvas.event_generate("<ButtonPress-1>", x=140, y=85)
    canvas.event_generate("<B1-Motion>", x=173, y=112)
    assert outlines() == [[133, 87, 213, 137], [200, 40, 260, 100]]
    assert question_marks() == [[173, 112], [230, 70]]
    canvas.event_generate("<ButtonRelease-1>", x=173, y=112)
    win.update()
    assert (first["x"], first["y"]) == (140, 80)
    assert question_marks() == [[180, 105], [230, 70]]
    assert [e.get() for e in entries[:4]] == ["140", "80", "80", "50"]
    assert "x=140 y=80" in code_box.get("1.0", "end")
    assert (second["x"], second["y"]) == (200, 40)

    confirm = next(
        w
        for w in nodes
        if isinstance(w, tk.Button) and "Confirm" in str(w.cget("text"))
    )
    confirm.invoke()
    assert len(confirmed) == 1
    got, got_code = confirmed[0]
    assert [(i["x"], i["y"], i["w"], i["h"]) for i in got] == [
        (140, 80, 80, 50),
        (200, 40, 60, 60),
    ]
    assert "x=140 y=80" in got_code


def _descendants(widget: tk.Misc) -> list[tk.Misc]:
    found: list[tk.Misc] = []
    for child in widget.winfo_children():
        found.append(child)
        found.extend(_descendants(child))
    return found


def _pump(window: tk.Misc, seconds: float, *, until=None) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        window.update()
        if until is not None and until():
            return
        time.sleep(0.01)


@pytest.mark.parametrize("browser", ["universal", "focus_icon", "folder"])
def test_gfx_browser_search_rebuilds_once_for_a_typing_burst(
    app, opened, tmp_path, monkeypatch, browser
) -> None:
    image = pytest.importorskip("PIL.Image")
    goals = tmp_path / "gfx" / "interface" / "goals"
    goals.mkdir(parents=True)
    for name in ("alpha", "beta", "gamma"):
        image.new("RGBA", (8, 8), "#123456").save(goals / f"{name}.png")
    index = ModIndex()
    index.scan(str(tmp_path), ScanSettings(use_cache=False))
    rebuilds: list[list[str]] = []
    original_set_items = VirtualThumbnailGrid.set_items

    def recording_set_items(self, items, **kwargs):
        rebuilds.append([item.key for item in items])
        original_set_items(self, items, **kwargs)

    monkeypatch.setattr(VirtualThumbnailGrid, "set_items", recording_set_items)

    if browser == "universal":
        open_universal_gfx_browser(app, on_select=lambda *a: None, index=index)
    elif browser == "focus_icon":
        open_focus_icon_browser(app, on_select=lambda *a: None, index=index)
    else:
        open_folder_gfx_browser(
            app,
            title="Pictures",
            folders=[("goals", str(goals))],
            collect_pairs=lambda folder, search: [
                (path.stem, str(path))
                for path in sorted(Path(folder).glob("*.png"))
                if search.lower() in path.stem
            ],
            on_select=lambda *a: None,
            label_prefixes=[],
        )
    (window,) = opened()
    (entry,) = [w for w in _descendants(window) if isinstance(w, tk.Entry)]
    _pump(window, 0.05)
    assert rebuilds
    rebuilds.clear()

    for text in ("a", "al", "x", "be", "bet"):
        entry.delete(0, "end")
        entry.insert(0, text)
        window.update()
    _pump(window, 0.5)

    assert len(rebuilds) == 1
    (key,) = rebuilds[0]
    assert "beta" in key.lower()

    entry.insert("end", "a")
    window.destroy()
    _pump(app, 0.5)
    assert len(rebuilds) == 1


def test_tutorial_starts_and_closes(app, opened):
    assert app._tutorial.start(manual=True)
    _assert_built(opened())
    app._tutorial.close()


def test_content_navigation_tracks_a_wizard_window_and_returns_to_trees(app, opened):
    chrome = app._editor_chrome
    created = []

    def command():
        created.append(tk.Toplevel(app))

    chrome.navigate("Decisions", command)
    app.update()
    assert chrome.active_content == "Decisions"
    assert chrome.windows["Decisions"] is created[0]
    assert app._editor_context_lbl.cget("text").startswith(chrome.titles["Decisions"])

    chrome.navigate("Focus Trees")
    assert chrome.active_content == "Focus Trees"
    chrome.navigate("Decisions", command)
    assert chrome.active_content == "Decisions" and len(created) == 1

    created[0].destroy()
    app.update()
    assert "Decisions" not in chrome.windows
    assert chrome.active_content == "Focus Trees"


def test_zoom_and_search_buttons_update_the_chrome(app):
    chrome = app._editor_chrome
    before = app.zoom
    chrome.zoom(1.2)
    assert app.zoom > before
    assert app._editor_zoom_lbl.cget("text") == f"{int(app.zoom * 100)}%"
    chrome.zoom(1 / 1.2)
    chrome.search()
    assert app._left_panel_visible


def test_tutorial_steps_highlight_widgets_that_are_on_screen(app):
    from hoi4cm.ui.tutorial import TUTORIAL_STEPS

    app.update()
    for step in TUTORIAL_STEPS:
        targets = app._tutorial._resolve_app_targets(step)
        assert len(targets) == len(step.widget_keys), step.title_key


def test_canvas_state_initializes_and_pools_recover(app):
    """#167: canvas-owned state is ready once and pools recover after a sweep."""
    cv = tk.Canvas(app)
    try:
        fake = AppFake(cv=cv)
        # One shared initializer must have produced the whole contract.
        for attribute in (
            "_canvas_probe",
            "_scene_index",
            "_redraw_state",
            "_lines",
            "_lines_used",
            "_lines_excess_frames",
            "_lines_key",
            "_grid_pool",
            "_grid_used",
            "_grid_key",
            "_legend_pool",
            "_legend_used",
            "_legend_key",
            "_legend_stack_key",
            "_coord_label_pools",
            "_coord_label_key",
            "_mm_visible",
            "_mm_canvas",
            "_image_broker",
            "_image_poll_job",
            "_focus_bounds_cache",
        ):
            assert hasattr(fake, attribute), attribute
        assert fake._mm_visible is False and fake._mm_canvas is None
        assert (
            fake.workspace.main_tree.metadata.cfp_x is None
            and fake.workspace.main_tree.metadata.cfp_y is None
        )

        # Immediate first render: schedulers, scene index and pools all live.
        CanvasMixin._redraw_now(
            fake, RedrawChannel.VIEW | RedrawChannel.SCENE, reason="test"
        )
        assert fake._rendering_frame is False
        probe = fake._canvas_probe
        assert fake._canvas_item_exists(probe)

        # An external cv.delete("all") sweep invalidates pooled item ids; the
        # sentinel probe recovers and the pools reset without re-initializing.
        cv.delete("all")
        fake._validate_canvas_probe()
        assert fake._canvas_probe != probe
        assert fake._canvas_item_exists(fake._canvas_probe)
        assert fake._lines == [] and fake._lines_used == 0
        assert fake._grid_pool == [] and fake._grid_used == 0
        assert fake._legend_pool == [] and fake._legend_used == 0
    finally:
        cv.destroy()
        gc.collect()


def _shown_line_items(root):
    return [item for item in root._lines if root.cv.itemcget(item, "state") != "hidden"]


def test_link_pool_reclaims_sustained_excess_and_redraws_every_link(monkeypatch):
    """#462: a wide zoom-out's link items are reclaimed once the view stays small."""
    monkeypatch.setattr(main_mod.App, "_run_startup_prompts", lambda self: None)
    root = main_mod.App()
    try:
        columns, rows = 30, 20
        grid = []
        for row in range(rows):
            for column in range(columns):
                focus = Focus(id=row * columns + column + 1, x=column, y=row)
                if row:
                    focus.prereqs = [[focus.id - columns]]
                grid.append(focus)
        root.focuses.extend(grid)
        edges = columns * (rows - 1)
        everything = (-5.0, -5.0, columns + 5.0, rows + 5.0)

        root._draw_lines(everything)
        peak = len(root._lines)
        assert peak == 2 * edges
        assert len(_shown_line_items(root)) == 2 * edges

        # Small pans in one corner reuse items until the excess has lasted.
        corner = [(0.0, 0.0, 2.0 + step * 0.01, 2.0) for step in range(40)]
        root._draw_lines(corner[0])
        kept = list(root._lines)
        for rect in corner[1 : main_canvas._LINE_POOL_TRIM_FRAMES - 1]:
            root._draw_lines(rect)
        assert root._lines == kept

        for rect in corner[main_canvas._LINE_POOL_TRIM_FRAMES - 1 :]:
            root._draw_lines(rect)
        assert len(root._lines) == main_canvas._LINE_POOL_FLOOR
        assert root._lines == kept[: main_canvas._LINE_POOL_FLOOR]
        assert all(root.cv.type(item) for item in root._lines)
        assert not any(root.cv.type(item) for item in kept[len(root._lines) :])
        live = len(root.cv.find_withtag("line"))
        assert live == main_canvas._LINE_POOL_FLOOR

        root._draw_lines(everything)
        assert len(root._lines) == peak
        assert len(_shown_line_items(root)) == 2 * edges
    finally:
        assert root._lifecycle is not None
        root._lifecycle.finish_close()
        root.destroy()
        gc.collect()


def test_minimap_toggle_and_cfp_are_optional_handles(app):
    """#167: genuinely optional handles stay optional but typed."""
    cv = tk.Canvas(app)
    try:
        fake = AppFake(cv=cv)
        assert fake._mm_scale is None  # geometry only after a visible render
        fake._toggle_minimap()
        assert fake._mm_visible is True
        assert fake._mm_canvas is not None
        assert fake._mm_canvas in cv.winfo_children()
        fake._draw_minimap()  # no focuses: overlay cleared, no geometry yet
        assert fake._mm_scale is None or fake._mm_scale > 0
        fake._toggle_minimap()
        assert fake._mm_visible is False

        # CFP values are host-owned document state drawn only when set.
        (
            fake.workspace.main_tree.metadata.cfp_x,
            fake.workspace.main_tree.metadata.cfp_y,
        ) = (96, 260)
        fake.zoom = 1.0
        fake._draw_cfp_markers()
        assert cv.find_withtag("cfp_marker")
    finally:
        cv.destroy()
        gc.collect()


def test_real_app_recovers_a_populated_canvas_after_external_delete(monkeypatch):
    monkeypatch.setattr(main_mod.App, "_run_startup_prompts", lambda self: None)
    root = main_mod.App()
    try:
        parent = Focus(id=1, x=1, y=1)
        child = Focus(id=2, x=2, y=2)
        child.tree_idx = 1
        child.prereqs = [[parent.id]]
        root.focuses.extend([parent, child])
        root.workspace.extra_trees = [extra_tree("EXTRA", cfp_x=96, cfp_y=260)]
        root.update_idletasks()
        root._redraw_now(RedrawChannel.VIEW | RedrawChannel.SCENE, reason="test")
        assert root._lines and root._grid_pool and root._legend_pool
        assert set(root._focus_bundles) == {parent.id, child.id}
        old_line = root._lines[0]
        scene = root._scene_index
        scheduler = root._redraw_state

        root.cv.delete("all")
        root._redraw_now(RedrawChannel.VIEW | RedrawChannel.SCENE, reason="test")

        assert not root.cv.type(old_line)
        assert root._scene_index is scene
        assert root._redraw_state is scheduler
        assert set(root._focus_bundles) == {parent.id, child.id}
        assert root.focuses[child.id].prereqs == [[parent.id]]
        for pool in (root._lines, root._grid_pool, root._legend_pool):
            assert pool and all(root.cv.type(item) for item in pool)
    finally:
        assert root._lifecycle is not None
        root._lifecycle.finish_close()
        root.destroy()
        gc.collect()


def test_close_with_pending_canvas_after_jobs_destroys_cleanly(monkeypatch):
    """Close sweeps widget-scheduled canvas timers and leaves their commands
    destroyable."""
    monkeypatch.setattr(main_mod.App, "_run_startup_prompts", lambda self: None)
    root = main_mod.App()
    nested = tk.Canvas(root.cv)
    tracked_owner = tk.Canvas(root.cv)
    try:
        root.cv.after(500, lambda: None)
        root.cv.after_idle(lambda: None)
        nested.after(500, lambda: None)
        nested.after_idle(lambda: None)
        assert root._lifecycle is not None
        # Canvas matches TkOwner at runtime; the stub signatures differ.
        root._lifecycle.after(cast(TkOwner, tracked_owner), 500, lambda: None)
        assert root.tk.call("after", "info"), "no pending jobs were scheduled"

        root._lifecycle.finish_close()
        assert not root.tk.call("after", "info"), "pending jobs survived close"
        for canvas in (root.cv, nested, tracked_owner):
            for name in _tcl_commands(canvas):
                assert canvas.tk.call(
                    "info", "commands", name
                ), "stale command left in a widget registry by close"
        root.destroy()
        gc.collect()
    finally:
        for window in (nested, tracked_owner):
            try:
                window.destroy()
            except tk.TclError:
                pass
        try:
            root.destroy()
        except tk.TclError:
            pass
        gc.collect()


def test_close_tolerates_owner_cancelled_and_destroyed_jobs(monkeypatch):
    """Close sweeps past jobs already cancelled or left by destroyed owners."""
    monkeypatch.setattr(main_mod.App, "_run_startup_prompts", lambda self: None)
    root = main_mod.App()
    dead = tk.Canvas(root.cv)
    try:
        job = root.cv.after(500, lambda: None)
        root.cv.after_cancel(job)
        assert root._lifecycle is not None
        assert root._lifecycle.after(cast(TkOwner, dead), 500, lambda: None)
        dead.destroy()

        root._lifecycle.finish_close()
        assert not root.tk.call("after", "info")
        root.destroy()
        gc.collect()
    finally:
        try:
            dead.destroy()
        except tk.TclError:
            pass
        try:
            root.destroy()
        except tk.TclError:
            pass
        gc.collect()


@pytest.mark.parametrize(
    ("command", "env"),
    [
        # The launcher finds the package by itself.
        ([str(ROOT / "hoi4_content_maker.py")], None),
        ([str(ROOT / "src" / "hoi4cm" / "__main__.py")], PACKAGE_ENV),
        (["-m", "hoi4cm"], PACKAGE_ENV),
    ],
    ids=["clone", "frozen build", "installed"],
)
def test_entry_point_smoke_check(tmp_path, command, env):
    # Each way to start the application, in a fresh process.
    subprocess.run(
        [sys.executable, *command, "--smoke-test"],
        env=env,
        cwd=tmp_path,
        check=True,
        timeout=30,
    )


def test_minimap_first_show_uses_requested_size_before_geometry_settles(monkeypatch):
    monkeypatch.setattr(main_mod.App, "_run_startup_prompts", lambda self: None)
    root = main_mod.App()
    try:
        parent = Focus(id=1, x=1, y=1)
        child = Focus(id=2, x=2, y=2)
        child.prereqs = [[parent.id]]
        root.focuses.extend([parent, child])
        root.update_idletasks()

        root._toggle_minimap()

        mm = root._mm_canvas
        assert mm is not None and mm.winfo_exists()
        assert root._mm_world_bounds == (0.0, 0.0, 3.0, 3.0)
        assert root._mm_scale is not None
        assert root._mm_scale > 0
        assert root._mm_scale == pytest.approx(min(200 / 3, 130 / 3))
        assert len(root._mm_dot_pool) == 2
        for item in root._mm_dot_pool:
            left, top, right, bottom = mm.coords(item)
            assert 0 <= left < right <= 220
            assert 0 <= top < bottom <= 150

        scale = root._mm_scale
        root.update_idletasks()
        assert (mm.winfo_width(), mm.winfo_height()) == (220, 150)
        root._draw_minimap()
        assert root._mm_scale == scale

        root._mm_click(SimpleNamespace(x=110, y=75))
        assert root.offset[0] == pytest.approx(
            root.cv.winfo_width() / 2 - 1.5 * XGRID * root.zoom
        )
        assert root.offset[1] == pytest.approx(
            root.cv.winfo_height() / 2 - 1.5 * YGRID * root.zoom
        )
        root._toggle_minimap()
        assert root._mm_visible is False
        root._toggle_minimap()
        assert root._mm_canvas is mm
        assert root._mm_scale is not None
        assert root._mm_scale > 0
    finally:
        assert root._lifecycle is not None
        root._lifecycle.finish_close()
        root.destroy()
        gc.collect()


_FAR_RECT = (0.0, 0.0, 10.0, 10.0)


def _tcl_commands(cv: tk.Canvas) -> set[str]:
    """tk.Canvas._tclCommands is a private Tk attribute (not in stubs)."""
    return set(getattr(cv, "_tclCommands", None) or ())


def test_focus_cards_register_no_per_item_commands(app):
    """#529: culling and LOD swaps register and release no Tcl commands."""
    cv = tk.Canvas(app)
    try:
        fake = AppFake(cv=cv)
        focus = Focus(id=1, x=1, y=1)
        baseline = _tcl_commands(cv)
        for _ in range(3):
            fake.zoom = 1.0
            fake._draw_focus(focus, _FAR_RECT)
            assert _tcl_commands(cv) == baseline
            fake.zoom = 0.3
            fake._draw_focus(focus, _FAR_RECT)
            assert _tcl_commands(cv) == baseline
            cv.delete("all")
            fake._validate_canvas_probe()
            fake.zoom = 1.0
            fake._draw_focus(focus, _FAR_RECT)
            fake._reclaim_focus_bundles(set())
            assert _tcl_commands(cv) == baseline
            assert not cv.find_withtag("F1")
    finally:
        cv.destroy()
        gc.collect()


def _click_card(root: main_mod.App, focus: Focus) -> None:
    x, y = root.w2c(focus.x, focus.y)
    root.cv.event_generate("<Motion>", x=x, y=y)
    root.cv.event_generate("<ButtonPress-1>", x=x, y=y)
    root.cv.event_generate("<ButtonRelease-1>", x=x, y=y)
    root.update()


def _assert_card_live(root: main_mod.App, focus: Focus, lod: str) -> None:
    """The bundle owns exactly the live Tk items drawn at the focus position."""
    root.update()
    x, y = root.w2c(focus.x, focus.y)
    assert 0 <= x < root.cv.winfo_width()
    assert 0 <= y < root.cv.winfo_height()
    bundle = root._focus_bundles[focus.id]
    assert bundle.lod == lod
    assert all(root.cv.type(item) for item in bundle.items)
    assert set(root.cv.find_withtag(f"F{focus.id}")) == set(bundle.items)
    box = bundle.items[1 if lod == "compact" else 2]
    x1, y1, x2, y2 = root.cv.coords(box)
    assert ((x1 + x2) / 2, (y1 + y2) / 2) == pytest.approx((x, y))
    root.selected = None
    _click_card(root, focus)
    assert root.selected is focus
    assert root._focus_actions.focus_id == focus.id
    root._focus_actions.dismiss()
    assert not root._focus_actions.blocks_canvas


def test_a_focus_between_two_cells_stays_there_until_it_is_moved(app):
    app._new_focus_at(320, 90)
    focus = app.selected
    try:
        app._fv_x.set("-2.2")
        app._fv_y.set("91.5")
        app._autosave()
        app._center_on_focus(focus.id)
        app._redraw_now(RedrawChannel.VIEW | RedrawChannel.SCENE, reason="test")
        _assert_card_live(app, focus, "full")
        assert not pending_editor_changes(app)

        # Less than half a cell is no move, and more than that is a whole one.
        x, y = app.w2c(-2.2, 91.5)
        app.cv.event_generate("<Motion>", x=x, y=y)
        app.cv.event_generate("<ButtonPress-1>", x=x, y=y)
        for part, place in ((0.4, (-2.2, 91.5)), (0.6, (-1.2, 92.5))):
            step = part * XGRID * app.zoom, part * YGRID * app.zoom
            app.cv.event_generate("<B1-Motion>", x=x + step[0], y=y + step[1])
            assert (focus.x, focus.y) == place
        app.cv.event_generate("<ButtonRelease-1>", x=x, y=y)
        app.update()
        assert (app._fv_x.get(), app._fv_y.get()) == ("-1.2", "92.5")
        assert "\ty = 92.5\n" in app._build_focus_code(focus)

        app.cv.focus_force()
        app._nudge_selection(0, -1)
        app._duplicate_focus()
        assert (app.selected.x, app.selected.y) == (-0.2, 91.5)
        app._undo()
        app._undo()
        assert (app.focuses[focus.id].x, app.focuses[focus.id].y) == (-1.2, 92.5)
    finally:
        # Other tests in this window give their focuses fixed IDs, and it could be one.
        app._escape()
        app.focuses.delete_many([focus.id])
        app._redraw()


@pytest.mark.parametrize(("zoom", "lod"), [(1.0, "full"), (0.3, "compact")])
def test_undo_redo_keep_the_canvas_card_live_and_clickable(monkeypatch, zoom, lod):
    """#432: undo/redo drop a changed focus's bundle with its Tk items."""
    monkeypatch.setattr(main_mod.App, "_run_startup_prompts", lambda self: None)
    root = main_mod.App()
    try:
        focus = Focus(id=1, x=3, y=2)
        root.focuses.extend([focus])
        root.zoom = zoom
        root.geometry("1024x600")
        root.update()
        # Center the full (3, 2) to (5, 4) path so no test card gets culled.
        root.offset[:] = [
            root.cv.winfo_width() / 2 - 4 * XGRID * zoom,
            root.cv.winfo_height() / 2 - 3 * YGRID * zoom,
        ]
        root._redraw_now(RedrawChannel.VIEW | RedrawChannel.SCENE, reason="test")
        _assert_card_live(root, focus, lod)
        _pump(root, 0.1)  # settle redraw jobs, which register Tcl commands too
        baseline = _tcl_commands(root.cv)
        broker = root._image_broker
        assert broker is not None
        released = []
        release = broker.release
        monkeypatch.setattr(
            broker, "release", lambda owner: (released.append(owner), release(owner))
        )

        # Drag the card two cells right through the real item bindings.
        x, y = root.w2c(focus.x, focus.y)
        step = round(2 * XGRID * zoom)
        root.cv.event_generate("<Motion>", x=x, y=y)
        root.cv.event_generate("<ButtonPress-1>", x=x, y=y)
        root.cv.event_generate("<B1-Motion>", x=x + step, y=y)
        root.cv.event_generate("<ButtonRelease-1>", x=x + step, y=y)
        root.update()
        assert (focus.x, focus.y) == (5, 2)
        root._redraw_now(RedrawChannel.VIEW | RedrawChannel.SCENE, reason="test")
        _assert_card_live(root, focus, lod)

        # Edit it through the sidebar autosave.
        root._select(focus)
        root._fv_loc_name.set("Renamed")
        root._fv_y.set("4")
        root._autosave()
        assert (focus.x, focus.y, focus.loc_name) == (5, 4, "Renamed")
        root._redraw_now(RedrawChannel.VIEW | RedrawChannel.SCENE, reason="test")
        _assert_card_live(root, focus, lod)

        for step_fn, state in (
            (root._undo, (5, 2, "")),
            (root._undo, (3, 2, "")),
            (root._redo, (5, 2, "")),
            (root._redo, (5, 4, "Renamed")),
        ):
            released.clear()
            step_fn()
            # The stale bundle and its image pin go before any frame draws.
            assert 1 not in root._focus_bundles
            assert ("canvas", 1) in released
            root._redraw_now(RedrawChannel.VIEW | RedrawChannel.SCENE, reason="test")
            focus = root.focuses[1]
            assert (focus.x, focus.y, focus.loc_name) == state
            _assert_card_live(root, focus, lod)
            _pump(root, 0.1)
            # Names embed object ids, so compare counts: a leak would grow them.
            assert len(_tcl_commands(root.cv)) == len(baseline)
    finally:
        assert root._lifecycle is not None
        root._lifecycle.finish_close()
        root.destroy()
        gc.collect()


def test_scroll_burst_coalesces_and_keeps_pointer_anchor(app, monkeypatch):
    cv = tk.Canvas(app)
    try:
        fake = AppFake(cv=cv)
        jobs = []
        frames = []
        monkeypatch.setattr(cv, "after", lambda delay, cb: jobs.append(cb) or "job")
        monkeypatch.setattr(fake, "_render_frame", frames.append)
        fake._redraw(RedrawChannel.SCENE, reason="edit")
        for x, y, notches in [(70, 90, 1), (90, 30, -1), (50, 60, 0.25)] * 6:
            world = ((x - fake.offset[0]) / fake.zoom, (y - fake.offset[1]) / fake.zoom)
            fake._scroll(SimpleNamespace(x=x, y=y), notches)
            assert (x - fake.offset[0]) / fake.zoom == pytest.approx(world[0])
            assert (y - fake.offset[1]) / fake.zoom == pytest.approx(world[1])
        assert len(jobs) == 1
        assert frames == []
        jobs[0]()
        assert frames == [RedrawChannel.SCENE | RedrawChannel.VIEW]
        fake.zoom = 4.0
        fake._scroll(SimpleNamespace(x=70, y=90), 1)
        assert len(jobs) == 1
    finally:
        cv.destroy()
        gc.collect()


# ── The wheel and a touchpad (#692) ──────────────────────────────────────


def _fingers(up: int, left: int = 0) -> int:
    """How Tk 9 puts both directions of a touchpad into one number."""
    return (left << 16) | (up & 0xFFFF)


needs_tk_9 = pytest.mark.skipif(
    tk.TkVersion < 9, reason="Tk 8.6 has no event for a touchpad"
)
needs_tk_8 = pytest.mark.skipif(
    tk.TkVersion >= 9, reason="Tk 9 has <MouseWheel> on Linux too"
)
# Each of them goes down.
WHEEL_AND_TOUCHPAD = [
    pytest.param("<MouseWheel>", {"delta": -240}, id="wheel"),
    pytest.param("<Button-5>", {}, id="wheel-on-linux", marks=needs_tk_8),
    pytest.param(
        "<TouchpadScroll>", {"delta": _fingers(-80)}, id="touchpad", marks=needs_tk_9
    ),
]


def test_the_tree_zooms_with_the_wheel_and_with_a_touchpad(app):
    for up, factor in ((1, 1.1), (-1, 0.9)):
        notches = [[("<MouseWheel>", {"delta": 120 * up})]]
        if tk.TkVersion < 9:
            notches.append([("<Button-4>" if up > 0 else "<Button-5>", {})])
        else:
            quarter = up * (60 if sys.platform == "darwin" else 120) // 4
            fingers = {"delta": _fingers(quarter, left=9)}
            notches.append([("<TouchpadScroll>", fingers)] * 4)
        for notch in notches:
            app.zoom = 1.0
            for event, options in notch:
                app.cv.event_generate(event, x=70, y=50, **options)
            assert app.zoom == pytest.approx(factor), notch
    app.zoom = 1.0
    app._redraw()


@needs_tk_9
def test_fingers_to_the_side_and_the_side_buttons_do_not_zoom(app):
    app.zoom = 1.0
    app.cv.event_generate("<TouchpadScroll>", x=70, y=50, delta=_fingers(0, left=-90))
    for button in ("<Button-4>", "<Button-5>"):
        app.cv.event_generate(button, x=70, y=50)
    assert app.zoom == 1.0


@pytest.mark.parametrize(("event", "options"), WHEEL_AND_TOUCHPAD)
def test_a_form_scrolls_wherever_the_pointer_is(app, opened, event, options):
    win = tk.Toplevel(app)
    win.geometry("300x200")
    canvas = ScrolledCanvas(win)
    canvas.pack(fill="both", expand=True)
    form = tk.Frame(canvas)
    canvas.create_window(0, 0, window=form, anchor="nw")
    inner = tk.Frame(form)
    label, entry = tk.Label(inner, text="Name"), tk.Entry(inner)
    short, long = (tk.Text(inner, height=2, width=20) for _ in range(2))
    names, many = (tk.Listbox(inner, height=2) for _ in range(2))
    rows = ttk.Treeview(inner, height=2)
    bar = ThemedScrollbar(inner, command=many.yview)
    choice = ttk.Combobox(inner, values=["a", "b", "c"])
    popup = tk.Toplevel(label)
    for widget in (inner, label, entry, short, long, names, many, rows, bar, choice):
        widget.pack()
    tk.Frame(form, height=900).pack()
    long.insert("1.0", "line\n" * 30)
    many.insert("end", *range(30))
    for number in range(30):
        rows.insert("", "end", text=str(number))
    opened()
    canvas.configure(scrollregion=canvas.bbox("all"))
    app.update()

    def scrolled(widget: tk.Misc) -> bool:
        canvas.yview_moveto(0)
        widget.event_generate(event, **options)
        app.update()
        return canvas.yview()[0] > 0

    for widget in (canvas, form, inner, label, entry, short, names):
        assert scrolled(widget), widget
    # These have more to show, or another value to choose.
    for widget in (long, many, rows, bar, choice, popup):
        assert not scrolled(widget), widget


@needs_tk_9
def test_a_touchpad_moves_a_form_by_pixels_and_a_list_by_rows(app, opened):
    win = tk.Toplevel(app)
    form = ScrolledCanvas(win, height=100, scrollregion=(0, 0, 0, 5000))
    rows = ScrolledCanvas(
        win, height=100, scrollregion=(0, 0, 0, 5000), yscrollincrement=20
    )
    for canvas in (form, rows):
        canvas.pack()
    opened()
    tops = []
    for up in (-7, -7, -7, -7, 3, -200, 500):
        for canvas in (form, rows):
            canvas.event_generate("<TouchpadScroll>", delta=_fingers(up))
        tops.append((form.canvasy(0), rows.canvasy(0)))
    assert tops == [(7, 0), (14, 0), (21, 20), (28, 20), (25, 20), (225, 220), (0, 0)]


@pytest.mark.parametrize(("event", "options"), WHEEL_AND_TOUCHPAD)
@pytest.mark.parametrize("place", ["edit focus", "settings", "prerequisites"])
def test_the_wheel_works_over_what_is_on_a_form(app, opened, place, event, options):
    focuses = [Focus(id=n, x=n - 900, y=60) for n in range(900, 960)]
    app.focuses.extend(focuses)
    app._select(focuses[0])
    try:
        if place == "edit focus":
            app._focus_editor.open()
            app._focus_editor.window.geometry("560x300")
            app.update()
            fields = _descendants(app._focus_editor.focus_panel)
            over = next(
                w for w in fields if isinstance(w, tk.Entry) and w.winfo_viewable()
            )
        elif place == "settings":
            app._open_settings()
            app.update()
            page = app._settings_page
            _wizard_button(page, "Load Vanilla HOI4 Tags").invoke()
            app.update()
            fields = _descendants(page)
            over = next(
                w for w in fields if isinstance(w, tk.Entry) and w.get() == "GER"
            )
        else:
            app._pick_prereq()
            [win] = opened()
            over = _labels_reading(win, f"  {focuses[1].name}")[0]
        canvas: tk.Misc | None = over
        while not isinstance(canvas, ScrolledCanvas):
            assert canvas is not None
            canvas = canvas.master
        canvas.yview_moveto(0)
        over.event_generate(event, **options)
        app.update()
        assert canvas.yview()[0] > 0
    finally:
        app._editor_chrome.navigate("Focus Trees")
        app._deselect()
        app.focuses.delete_many([focus.id for focus in focuses])
        app._redraw()


# ── Raw effect field rows (#368) ─────────────────────────────────────────


def _raw_row_entries(app):
    """The key/value entry pairs of each raw field row, in card order."""
    rows = []
    for card in app._eff_box.winfo_children():
        if not isinstance(card, tk.Frame):
            continue
        for child in card.winfo_children():
            entries = [w for w in child.winfo_children() if isinstance(w, tk.Entry)]
            if len(entries) == 2:
                rows.append((entries[0], entries[1]))
    return rows


def _effect_fields(focus, idx=0):
    """The field dict of the raw effect under test, narrowed for assertions."""
    fields = focus.effects[idx]["fields"]
    assert isinstance(fields, dict)
    return fields


def test_pending_raw_key_entry_is_flagged_until_it_resolves(app):
    """Pending key text is flagged in red on the entry until a name commits."""
    focus = Focus(id=901)
    focus.effects = [{"type": "custom_imported", "fields": {"old": "1", "taken": "2"}}]
    app.focuses[901] = focus
    app.selected = focus
    app._refresh_effects(force=True)

    key_entry, _value = _raw_row_entries(app)[0]
    name = key_entry.cget("textvariable")

    app.setvar(name, "taken")

    assert app.getvar(name) == "taken"  # pending text kept
    assert key_entry.cget("fg") == theme.RED
    assert key_entry.cget("highlightbackground") == theme.RED
    assert _effect_fields(focus) == {"old": "1", "taken": "2"}

    app.setvar(name, "freename")

    assert key_entry.cget("fg") == theme.TEXT_DIM
    assert key_entry.cget("highlightbackground") == theme.BORDER_G
    assert list(_effect_fields(focus)) == ["freename", "taken"]

    # The form never showed this focus, so the next selection would refuse it.
    app.selected = None
    app._refresh_effects()


def test_each_sidebar_row_changes_its_own_entry(app):
    """The controls of a second row change the second entry, never the first."""
    left, right, focus = Focus(id=903), Focus(id=904), Focus(id=905)
    focus.effects = [
        {"type": "add_popularity", "fields": {"ideology": party, "popularity": "1"}}
        for party in ("democratic", "communism")
    ]
    focus.offsets = [{"x": 1, "y": 1, "trigger": ""}, {"x": 2, "y": 2, "trigger": ""}]
    app.focuses.extend((left, right, focus))
    for rival in (left, right):
        app.focuses.link_mutex(focus.id, rival.id)
    assert app._select(focus)

    card = app._eff_box.winfo_children()[1]
    menu = next(w for w in _descendants(card) if isinstance(w, tk.OptionMenu))
    entry = next(w for w in _descendants(card) if isinstance(w, tk.Entry))
    app.setvar(menu.cget("textvariable"), "fascism")
    app.setvar(entry.cget("textvariable"), "5")

    assert _effect_fields(focus, 0) == {"ideology": "democratic", "popularity": "1"}
    assert _effect_fields(focus, 1) == {"ideology": "fascism", "popularity": "5"}

    for box in (app._eff_box, app._mutex_box, app._offset_box):
        row = box.winfo_children()[1]
        next(b for b in _buttons(row) if b.cget("text") == "✕").invoke()

    assert _effect_fields(focus)["ideology"] == "democratic"
    assert len(focus.effects) == 1
    assert focus.mutex == [left.id]
    assert [offset["x"] for offset in focus.offsets] == [1]


def test_effect_cards_show_what_an_older_project_saved(app):
    """The list no longer has this choice, and the effect had other fields."""
    focus = Focus(id=907)
    saved = {"effect": "two_random_synthetic_refinery", "treasury_change": "-7.50"}
    focus.effects = [{"type": "md_build_random", "fields": dict(saved)}]
    app.focuses[907] = focus
    assert app._select(focus)

    card = app._eff_box.winfo_children()[0]
    menu = next(w for w in _descendants(card) if isinstance(w, tk.OptionMenu))
    entry = next(w for w in _descendants(card) if isinstance(w, tk.Entry))
    assert (menu.cget("text"), entry.get()) == (saved["effect"], "")
    assert menu["menu"].entrycget(0, "label") == saved["effect"]
    assert _effect_fields(focus) == saved
    left_out = tr(
        "focus.effects.left_out",
        "Saved by an older version, not exported: {fields}",
        fields="treasury_change = -7.50",
    )
    assert left_out in [
        w.cget("text") for w in _descendants(card) if isinstance(w, tk.Label)
    ]

    menu["menu"].invoke(1)
    assert _effect_fields(focus) == saved | {"effect": "one_random_industrial_complex"}


def test_every_field_of_an_effect_card_shows_its_hint(app):
    focus = Focus(id=909)
    fields = {"limit": "tag = GER", "effect": "add_stability = 0.1"}
    focus.effects = [{"type": "if", "fields": fields}]
    app.focuses[909] = focus
    assert app._select(focus)
    app._focus_editor.open(tab="Effects")
    app.update()

    hints = [
        w
        for w in _descendants(app._eff_box)
        if isinstance(w, tk.Label) and w.cget("text") == "?"
    ]
    assert [hint.winfo_ismapped() for hint in hints] == [1, 1]
    app._focus_editor.close()


def test_only_an_unlisted_effect_can_get_another_field(app):
    focus = Focus(id=908)
    focus.effects = [
        {"type": "_raw_block", "fields": {"raw": "add_stability = 0.1"}},
        {"type": "add_stability", "fields": {"value": "0.1"}},
        {"type": "from_an_older_version", "fields": {"value": "0.1"}},
    ]
    app.focuses[908] = focus
    assert app._select(focus)

    add = tr("focus.effects.add_field", "+ add field")
    cards = app._eff_box.winfo_children()
    offered = [add in [b.cget("text") for b in _buttons(card)] for card in cards]
    assert offered == [False, False, True]


def test_the_sidebar_shows_no_empty_line_at_the_end_of_a_block(app):
    """An imported block keeps the space before its closing brace."""
    focus = Focus(id=906)
    script = "a = yes\nb = yes"
    padded = f"{script}\n\t\t"
    focus.available_cond = focus.bypass_cond = focus.cancel_cond = padded
    focus.offsets = [{"x": 1, "y": 1, "trigger": padded}]
    focus.effects = [{"type": "_raw_block", "fields": {"raw": padded}}]
    app.focuses[906] = focus
    assert app._select(focus)

    shown = [app._fv_avail, app._fv_bypass, app._fv_cancel2]
    for box in (app._offset_box, app._eff_box):
        shown += [w for w in _descendants(box) if isinstance(w, tk.Text)]

    assert [text.get("1.0", "end-1c") for text in shown] == [script] * 5


def test_raw_list_and_dict_values_are_read_only(app):
    """Dict/list raw values cannot be typed into a flat string on a raw row."""
    focus = Focus(id=902)
    focus.effects = [
        {
            "type": "custom_imported",
            "fields": {
                "add_ideas": ["idea_a", "idea_b"],
                "block": {"x": "1"},
                "scalar": "text",
            },
        }
    ]
    app.focuses[902] = focus
    app.selected = focus
    app._refresh_effects(force=True)

    rows = _raw_row_entries(app)

    assert len(rows) == 3
    assert [(k.cget("state"), v.cget("state")) for k, v in rows] == [
        ("normal", "readonly"),
        ("normal", "readonly"),
        ("normal", "normal"),
    ]

    scalar_key, scalar_value = rows[2]
    app.setvar(scalar_value.cget("textvariable"), "rewritten")

    assert _effect_fields(focus)["scalar"] == "rewritten"

    app.selected = None
    app._refresh_effects()


def test_thumbnail_grid_keeps_tcl_commands_bounded(app, tmp_path):
    root = tk.Toplevel(app)
    root.geometry("640x420")
    selected: list[str] = []
    activated: list[str] = []
    grid = VirtualThumbnailGrid(
        root,
        on_select=lambda item: selected.append(item.key),
        on_activate=lambda item: activated.append(item.key),
    )
    grid.pack(fill="both", expand=True)

    def items(prefix: str) -> list[ThumbnailItem]:
        return [
            ThumbnailItem(f"{prefix}{n}", str(tmp_path / f"{prefix}{n}.png"))
            for n in range(300)
        ]

    def commands() -> int:
        return len(getattr(grid.canvas, "_tclCommands", None) or ())

    def deliver_images() -> None:
        for index in tuple(grid._live):
            grid._show_image(index, grid._generation, photo)

    try:
        photo = tk.PhotoImage(master=root, width=8, height=8)
        grid.set_items(items("a"))
        root.update()
        assert grid.live_count
        deliver_images()
        baseline = commands()

        for _round in range(3):
            for fraction in (0.2, 0.5, 0.9, 0.0):
                grid.canvas.yview_moveto(fraction)
                grid.refresh()
                deliver_images()
            grid.set_items(items("b" if _round % 2 == 0 else "a"))
            root.update()
            deliver_images()

        assert commands() == baseline

        x0, y0, x1, y1 = grid.canvas.bbox("thumbnail-1")
        x, y = (x0 + x1) // 2, (y0 + y1) // 2
        grid.canvas.event_generate("<Motion>", x=x, y=y)
        grid.canvas.event_generate("<ButtonPress-1>", x=x, y=y, time=1000)
        grid.canvas.event_generate("<ButtonRelease-1>", x=x, y=y, time=1010)
        root.update()
        assert selected == ["b1"]
        assert activated == []

        grid.canvas.event_generate("<ButtonPress-1>", x=x, y=y, time=1100)
        grid.canvas.event_generate("<ButtonRelease-1>", x=x, y=y, time=1110)
        root.update()
        assert activated == ["b1"]
        assert selected == ["b1", "b1"]
    finally:
        root.destroy()
        app.update()


def test_header_theme_picker_switches_and_follows_the_theme(app):
    picker = app._menubar.nametowidget(
        next(
            str(child)
            for child in app._menubar.winfo_children()
            if child.winfo_class() == "TCombobox"
        )
    )
    ids = list(theme.THEMES)
    original = theme.current_theme_id()
    try:
        picker.current(ids.index("nord"))
        picker.event_generate("<<ComboboxSelected>>")
        app.update()
        assert theme.current_theme_id() == "nord"

        app._set_theme(theme.DEFAULT_THEME)
        app.update()
        assert picker.get() == theme.THEMES[theme.DEFAULT_THEME].name
    finally:
        app._set_theme(original)


def test_import_menu_holds_the_importers_and_file_holds_the_tools(app):
    menus = app._menu_controller
    rows = menus.show_preview("import", ("import_txt", "import_drawio"))
    assert len(rows) == 2
    menus.close()
    rows = menus.show_preview("file", ("decision_maker", "validate_tree", "settings"))
    assert len(rows) == 3
    menus.close()
    assert menus.menu_keys == ("file", "import", "edit", "help")


def _menu_labels(panel):
    return [item.label for item in panel.items]


def _park_pointer(app):
    """Move the real pointer away from where the menus open.

    Windows reports a pointer at rest under a new window up to 250 ms late, as if
    it had just moved onto that row.
    """
    corner = {"x": app.winfo_width() - 1, "y": app.winfo_height() - 1}
    app.event_generate("<Motion>", warp=True, **corner)
    app.update()


def test_hovering_another_menu_button_switches_to_it(app):
    menus = app._menu_controller
    menus.buttons["import"].event_generate("<Enter>")
    app.update()
    assert not menus.is_open, "hover alone opens nothing"

    menus.buttons["file"].invoke()
    app.update()
    menus.buttons["edit"].event_generate("<Enter>")
    app.update()
    assert menus._open_key == "edit"
    lit = [
        key
        for key, button in menus.buttons.items()
        if str(button.cget("bg")) == theme.BG_HOVER
    ]
    assert lit == ["edit"]
    menus.close()


def _move_onto_row(panel, index: int) -> None:
    """Enter a row like a moving pointer.

    The real pointer may rest on another row. Its events can arrive late and must
    not count as moves.
    """
    panel._resting = None
    panel.rows[index].frame.event_generate("<Enter>")
    panel._resting = panel.window.winfo_pointerxy()


def test_resting_on_a_submenu_row_opens_it_and_leaving_closes_it(app):
    _park_pointer(app)
    menus = app._menu_controller
    menus.buttons["file"].invoke()
    app.update()
    panel = menus._panel
    _move_onto_row(panel, _menu_labels(panel).index(tr("menu.tools", "Tools")))
    _pump(app, 2, until=lambda: panel.child is not None)
    assert tr("menu.event_maker", "Event Maker") in _menu_labels(panel.child)

    _move_onto_row(panel, 0)
    _pump(app, 2, until=lambda: panel.child is None)
    assert panel.child is None and menus.is_open
    menus.close()


def test_a_pointer_at_rest_leaves_the_menu_to_the_keys(app):
    menus = app._menu_controller
    menus.open("file")
    app.update()
    panel = menus._panel
    menus._move(1)
    panel.rows[2].frame.event_generate("<Enter>")
    assert panel.active == 0

    panel._resting = (-1, -1)  # the pointer was elsewhere, so it moved
    panel.rows[2].frame.event_generate("<Motion>")
    assert panel.active == 2
    menus.close()


def test_arrow_keys_move_through_the_menus(app):
    menus = app._menu_controller
    menus.buttons["file"].invoke()
    app.update()
    menus._move(1)
    menus._move(1)
    panel = menus._panel
    assert panel.active == 1

    panel.set_active(_menu_labels(panel).index(tr("menu.view", "View")))
    menus._key_right()
    assert panel.child is not None and panel.child.active == 0
    menus._key_left()
    assert panel.child is None and menus.is_open
    menus._key_left()
    assert menus._open_key == "help"
    menus._key_right()
    assert menus._open_key == "file"
    menus._key_escape()
    assert not menus.is_open


def test_radio_and_check_indicators_are_theme_images_without_a_pale_ring(app):
    frame = tk.Frame(app, bg=theme.BG_PANEL)
    frame.pack()
    var = tk.StringVar(master=frame, value="a")
    radio = tk.Radiobutton(frame, text="A", value="a", variable=var, bg=theme.BG_PANEL)
    check = tk.Checkbutton(frame, text="B", bg=theme.BG_PANEL)
    button = tk.Button(frame, text="C", bg=theme.BG_CARD)
    for widget in (radio, check, button):
        widget.pack()
    app.update()
    try:
        for widget in (radio, check):
            assert not int(widget.cget("indicatoron"))
            assert widget.cget("image") and widget.cget("selectimage")
            assert widget.cget("selectcolor") == theme.BG_PANEL
        for widget in (radio, check, button):
            assert widget.cget("highlightbackground") == theme.BG_PANEL
            assert widget.cget("highlightcolor") == theme.BLUE
    finally:
        frame.destroy()


def test_header_sidebar_toggle_hides_and_restores_the_sidebar(app):
    collapse, expand = app._sidebar_icons
    assert app._left_panel_visible
    try:
        app._sidebar_toggle_btn.invoke()
        app.update()
        assert not app._left_panel_visible
        assert app._sidebar_toggle_btn.cget("image") == str(expand)
    finally:
        if not app._left_panel_visible:
            app._sidebar_toggle_btn.invoke()
            app.update()
    assert app._sidebar_toggle_btn.cget("image") == str(collapse)


def test_status_bar_holds_the_hint_cursor_and_mod_summary(app):
    for name in ("_hint_lbl", "_coord_lbl", "_mod_lbl"):
        assert getattr(app, name).master is app._statusbar


def test_escape_closes_menu_cancels_mutex_and_clears_selection(app):
    app._new_focus_at(190, 60)
    first = app.selected
    app._new_focus_at(194, 60)
    app.update()
    assert app._focus_actions._escape() is None, "an idle bar swallows Escape"

    button = next(iter(app._menu_controller.buttons.values()))
    button.invoke()
    app.update()
    assert app._menu_controller.is_open
    assert app._escape() == "break"
    assert not app._menu_controller.is_open

    app._toggle_mutex()
    assert app.mutex_mode
    assert app._escape() == "break"
    assert not app.mutex_mode

    app._select_all_focuses()
    assert len(app._multi_sel) > 1
    app._update_statusbar()
    assert f"{len(app._multi_sel)} focuses" in app._sb_sel_lbl.cget("text")
    assert app._escape() == "break"
    assert not app._multisel_mode and not app._multi_sel

    app._multi_sel = {first.id}
    assert app._escape() == "break"
    assert not app._multi_sel
    assert app._escape() is None


def test_narrow_window_hides_the_sidebar_until_it_widens(app):
    sidebar = app._project_sidebar
    assert app._left_panel_visible

    def resize(width):
        sidebar._fit_width(SimpleNamespace(widget=app, width=width))

    try:
        # Tk's first event can be a tiny placeholder before the real size (seen on
        # macOS CI at 1024x768): it must not hide the sidebar.
        sidebar._narrow = None
        resize(200)
        resize(1024)
        assert app._left_panel_visible
        # The real window may already be narrow (Windows CI), so start wide.
        resize(1200)
        assert app._left_panel_visible
        resize(800)
        assert not app._left_panel_visible
        resize(1040)  # inside the margin: stays hidden
        assert not app._left_panel_visible
        resize(1200)
        assert app._left_panel_visible

        resize(800)
        sidebar.toggle()  # the user brings it back while narrow
        resize(780)
        assert app._left_panel_visible
        resize(1200)
        resize(800)
        assert not app._left_panel_visible
    finally:
        if not app._left_panel_visible:
            sidebar.toggle()
        sidebar._narrow = False


def _explorer_group_labels(tree):
    return [
        tree.item(key, "text").strip()
        for top in tree.get_children("")
        for key in tree.get_children(top)
    ]


def test_explorer_relabels_on_language_switch(app):
    tree = app._project_sidebar.tree
    try:
        app._set_language("fr")
        app.update()
        labels = [
            tree.item(key, "text").strip() for key in tree.get_children("project")
        ]
        assert "Arbres de focus" in labels
    finally:
        app._set_language("en")
        app.update()
    labels = _explorer_group_labels(tree)
    assert "Focus Trees" in labels


def test_edit_focus_header_keeps_its_button_whole(app):
    editor = app._focus_editor
    editor.heading.config(text="Edit Focus: " + "VERY_LONG_FOCUS_ID_" * 6)
    editor.window.deiconify()
    try:
        editor.window.update()
        button = next(
            w
            for w in editor.heading.master.winfo_children()
            if isinstance(w, tk.Button)
        )
        assert button.winfo_width() >= button.winfo_reqwidth()
    finally:
        editor.window.withdraw()


def test_wizard_record_list_gets_half_the_column_and_keeps_its_sash(app):
    from hoi4cm.wizards import _layout

    title = "Record list test"
    _layout._RECORD_SHARE.pop(title, None)

    def open_layout():
        win = tk.Toplevel(app)
        layout = _layout.WizardLayout(win, title, properties="PROPERTIES")
        win.update()
        panes = layout.records.master
        return win, panes

    win, panes = open_layout()
    try:
        total = panes.winfo_height()
        assert total > 300
        # Two-row lists were a fixed 230 px; now the list starts near half.
        assert panes.sash_coord(0)[1] > total * 0.4
        panes.sash_place(0, 0, int(total * 0.7))
        win.update()
        _layout._remember_share(panes, title)
    finally:
        win.destroy()

    win, panes = open_layout()
    try:
        assert panes.sash_coord(0)[1] > panes.winfo_height() * 0.6
        # macOS lays a new window out in several steps, small ones first.
        for size in ("900x460", "900x680"):
            win.geometry(size)
            win.update()
        share = panes.sash_coord(0)[1] / panes.winfo_height()
        assert abs(share - 0.7) < 0.02
    finally:
        win.destroy()
        _layout._RECORD_SHARE.pop(title, None)


def _run_loop_until(app: tk.Tk, done, seconds: float = 5) -> None:
    """Run Tk's main loop, which background work posts through, until ``done``."""
    timeout = app.after(int(seconds * 1000), app.quit)

    def check():
        if done():
            app.quit()
        else:
            app.after(20, check)

    app.after(0, check)
    app.mainloop()
    app.after_cancel(timeout)
    assert done()


@pytest.fixture
def mod_focus(app, monkeypatch, tmp_path):
    """TAG_old, selected. Another focus and an event file of the mod name it."""
    event = tmp_path / "events" / "TAG.txt"
    event.parent.mkdir()
    event.write_text("e = { has_completed_focus = TAG_old }\n", encoding="utf-8")
    old = Focus(id=app.focuses.allocate_id(), x=0, y=0)
    old.name = "TAG_old"
    app.focuses.add(old)
    child = Focus(id=app.focuses.allocate_id(), x=0, y=1)
    child.name = "TAG_child"
    child.available_cond = "has_completed_focus = TAG_old"
    app.focuses.add(child)
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(app.index, "focus_ids", ["TAG_old"])
    main_tree = app.workspace.main_tree.copy()
    main_tree.tree_extras = {"initial_show_position": {"focus": "TAG_old"}}
    monkeypatch.setattr(app.workspace, "main_tree", main_tree)
    assert app._select(old), "an earlier test left a draft that blocks selection"
    yield SimpleNamespace(event=event, old=old, child=child)
    assert app._focus_editor.close()
    app._deselect()
    app.focuses.delete_many({old.id, child.id})
    app.focuses.names_in_mod.clear()


def _rename_window(app, opened) -> tuple[tk.Toplevel, dict[str, tk.Button]]:
    (win,) = opened()
    return win, {button.cget("text"): button for button in _buttons(win)}


def _rename_in_files(app, win: tk.Toplevel, buttons: dict[str, tk.Button]) -> None:
    """Wait for the search, and write what it found."""
    _run_loop_until(app, lambda: buttons["Rename"].cget("state") == "normal")
    buttons["Rename"].invoke()
    _run_loop_until(app, lambda: not win.winfo_exists())


@pytest.fixture
def rename_dialog(app, opened, mod_focus):
    """The rename dialog for TAG_old, once Find Uses has listed the event file."""
    app._rename_focus_everywhere()
    win, buttons = _rename_window(app, opened)
    (entry,) = [w for w in win.winfo_children() if isinstance(w, tk.Entry)]
    entry.delete(0, "end")
    entry.insert(0, "TAG_new")
    buttons["Find Uses"].invoke()
    _run_loop_until(app, lambda: buttons["Rename"].cget("state") == "normal")
    return SimpleNamespace(win=win, buttons=buttons, **vars(mod_focus))


def test_rename_everywhere_renames_the_tree_and_mod_files_and_undoes(
    app, rename_dialog
):
    dialog = rename_dialog

    dialog.buttons["Rename"].invoke()
    _run_loop_until(app, lambda: not dialog.win.winfo_exists())

    assert "= TAG_new }" in dialog.event.read_text(encoding="utf-8")
    assert dialog.old.name == "TAG_new"
    assert dialog.child.available_cond == "has_completed_focus = TAG_new"
    assert app.workspace.main_tree.tree_extras == {
        "initial_show_position": {"focus": "TAG_new"}
    }
    app._undo()
    assert app.focuses[dialog.old.id].name == "TAG_old"
    assert "TAG_old" in app.focuses[dialog.child.id].available_cond
    assert app.workspace.main_tree.tree_extras == {
        "initial_show_position": {"focus": "TAG_old"}
    }


def test_rename_everywhere_does_not_overwrite_a_file_edited_since_the_search(
    app, rename_dialog
):
    dialog = rename_dialog
    edited = "# note\ne = { has_completed_focus = TAG_old }\n"
    dialog.event.write_text(edited, encoding="utf-8")

    dialog.buttons["Rename"].invoke()
    _run_loop_until(app, lambda: dialog.buttons["Rename"].cget("state") == "normal")

    assert dialog.event.read_text(encoding="utf-8") == edited
    assert dialog.old.name == "TAG_old"
    dialog.buttons["Rename"].invoke()
    _run_loop_until(app, lambda: not dialog.win.winfo_exists())
    renamed = edited.replace("TAG_old", "TAG_new")
    assert dialog.event.read_text(encoding="utf-8") == renamed


def test_rename_everywhere_changes_nothing_when_a_file_cannot_be_written(
    app, rename_dialog, monkeypatch
):
    from hoi4cm.ui import rename_everywhere

    dialog, reported = rename_dialog, []

    def refuse(_files, _entries):
        raise PermissionError("read-only")

    monkeypatch.setattr(rename_everywhere.WorkspaceFiles, "write_texts", refuse)
    monkeypatch.setattr(
        rename_everywhere, "report_write_failure", lambda *args: reported.append(args)
    )

    dialog.buttons["Rename"].invoke()
    _run_loop_until(app, lambda: reported)

    assert dialog.old.name == "TAG_old"
    assert dialog.buttons["Cancel"].cget("state") == "normal"


def test_bulk_rename_goes_on_with_the_other_files_of_the_mod(app, opened, mod_focus):
    _bulk_rename(app, opened, "TAG_", "NEW_")

    assert mod_focus.child.available_cond == "has_completed_focus = NEW_old"
    win, buttons = _rename_window(app, opened)
    assert {*buttons} == {"Rename", "Close"}
    _rename_in_files(app, win, buttons)

    assert "= NEW_old }" in mod_focus.event.read_text(encoding="utf-8")
    assert mod_focus.old.name == "NEW_old"


def _note_about_old_id(app) -> str:
    """What the window of the form says about the other files of the mod."""
    editor = app._focus_editor
    app._editor_chrome.refresh()  # happens a few times each second
    app.update()
    return editor._old_id_text["text"] if editor._old_id_note.winfo_manager() else ""


def test_a_new_id_in_the_form_offers_to_rename_in_the_other_files(
    app, opened, mod_focus
):
    editor = app._focus_editor
    editor.open()
    assert _note_about_old_id(app) == ""
    app._fv_name.set("TAG_new")
    assert "TAG_old" in _note_about_old_id(app)
    editor.open_tree_settings()
    assert not editor._old_id_note.winfo_manager()
    assert _note_about_old_id(app) == ""
    editor.open()
    assert editor._old_id_note.winfo_manager()

    _wizard_button(editor._old_id_note, "Rename Focus Everywhere").invoke()
    win, buttons = _rename_window(app, opened)
    assert mod_focus.old.name == "TAG_new"
    _rename_in_files(app, win, buttons)

    assert "= TAG_new }" in mod_focus.event.read_text(encoding="utf-8")
    assert _note_about_old_id(app) == ""
    app._undo()
    assert app.selected.name == "TAG_old"
    assert "TAG_new" in _note_about_old_id(app)


def test_the_note_about_the_old_id_goes_when_no_file_has_it(app, opened, mod_focus):
    mod_focus.event.write_text("# nothing\n", encoding="utf-8")
    app._focus_editor.open()
    app._fv_name.set("TAG_new")
    assert "TAG_old" in _note_about_old_id(app)

    app._rename_focus_everywhere()
    win, buttons = _rename_window(app, opened)
    _run_loop_until(app, lambda: _labels_reading(win, "No other file has an old ID."))

    assert buttons["Rename"].cget("state") == "disabled"
    buttons["Cancel"].invoke()
    assert _note_about_old_id(app) == ""


def test_a_new_id_in_the_form_is_in_its_script_fields_at_once(app, mod_focus):
    mod_focus.old.available_cond = "NOT = { has_completed_focus = TAG_old }"
    app._populate(mod_focus.old)
    app._focus_editor.open()

    app._fv_name.set("TAG_new")
    assert app._focus_editor.flush()

    script = app._fv_avail.get("1.0", "end").strip()
    assert script == "NOT = { has_completed_focus = TAG_new }"
    assert not pending_editor_changes(app)
    assert mod_focus.child.available_cond == "has_completed_focus = TAG_new"
    app._undo()
    assert app.selected.available_cond == "NOT = { has_completed_focus = TAG_old }"
    child = app.focuses[mod_focus.child.id]
    assert child.available_cond == "has_completed_focus = TAG_old"


def test_decision_category_form_shows_and_keeps_its_scripted_gui(
    app, opened, monkeypatch, tmp_path
):
    monkeypatch.setattr(
        decision_window, "autosave_path", lambda name: str(tmp_path / name)
    )
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **kw: True)
    saved = _saved_decisions(1)
    category = saved["cats"][0]
    category.update(cat_id="TAG_category", scripted_gui="my_gui", priority="5")
    (tmp_path / "decision.json").write_text(json.dumps(saved), encoding="utf-8")
    app._decision_wizard()
    (win,) = opened()

    def entry(value):
        return next(
            (
                w
                for w in _descendants(win)
                if isinstance(w, tk.Entry) and w.get() == value
            ),
            None,
        )

    def row():
        return next(
            (
                w
                for w in _descendants(win)
                if isinstance(w, tk.Label)
                and w.bind("<Button-1>")
                and w.cget("text") == "TAG_category"
            ),
            None,
        )

    deadline = time.monotonic() + 10
    while entry("my_gui") is None:
        assert time.monotonic() < deadline, "the form never showed the scripted GUI"
        if (label := row()) is not None:
            label.event_generate("<Button-1>")
        app.update()

    priority = entry("5")
    assert priority is not None
    priority.delete(0, "end")
    priority.insert(0, "7")
    app.update()
    assert entry("my_gui") is not None


def _open_saved_events(app, opened, monkeypatch, tmp_path, *events):
    """Open the Event Maker on these saved events."""
    (tmp_path / "event.json").write_text(json.dumps(events), encoding="utf-8")
    monkeypatch.setattr(
        event_window, "autosave_path", lambda name: str(tmp_path / name)
    )
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **kw: True)
    app._event_wizard()
    (win,) = opened()
    return win


def _event_form(win) -> tuple[list[tk.Entry], list[tk.Text]]:
    """The short and the long fields of the event form, from top to bottom."""
    left, _right = _wizard_panes(win)
    form = max(
        (w for w in _descendants(left) if isinstance(w, tk.Canvas)),
        key=lambda w: w.winfo_rooty(),
    )
    fields = _descendants(form)
    return (
        [w for w in fields if isinstance(w, tk.Entry)],
        [w for w in fields if isinstance(w, tk.Text)],
    )


def _event_option(name: str) -> dict[str, str]:
    return {"name": name, "text": "", "effects": "", "ai_chance": "1"}


def _select_event(app, win, eid: str) -> None:
    _until(app, lambda: _labels_reading(win, eid))
    _labels_reading(win, eid)[0].event_generate("<Button-1>")
    app.update()


def test_option_names_follow_their_event_to_a_new_id(
    app, opened, monkeypatch, tmp_path
):
    options = [_event_option(name) for name in ("tst.1.a", "custom", "tst.1.b")]
    win = _open_saved_events(
        app, opened, monkeypatch, tmp_path, {"eid": "tst.1", "options": options}
    )
    event_id, *_rest = entries = _event_form(win)[0]
    names = entries[5::3]
    _set_entry(event_id, "new.7")
    assert [name.get() for name in names] == ["new.7.a", "custom", "new.7.b"]
    # A name that is typed in stays what it is.
    _set_entry(names[0], "mine")
    _set_entry(event_id, "new.8")
    assert [name.get() for name in names] == ["mine", "custom", "new.8.b"]


def test_deleting_events_goes_on_to_the_next_until_the_form_is_empty(
    app, opened, monkeypatch, tmp_path
):
    events = [{"eid": f"tst.{number}"} for number in (1, 2, 3)]
    win = _open_saved_events(app, opened, monkeypatch, tmp_path, *events)
    _select_event(app, win, "tst.2")
    delete = _wizard_button(win, tr("common.delete", "Delete"))
    shown = []
    for _ in events:
        shown.append(_event_form(win)[0][0].get())
        delete.invoke()
    assert shown == ["tst.2", "tst.3", "tst.1"]
    assert _event_form(win) == ([], [])
    delete.invoke()  # does nothing without an event
    _wizard_button(win, tr("event.new", "+ New")).invoke()
    assert _event_form(win)[0][0].get() == "my_namespace.1"


def test_the_event_list_shows_the_open_event(app, opened, monkeypatch, tmp_path):
    events = [{"eid": f"tst.{number}"} for number in range(1, 61)]
    win = _open_saved_events(app, opened, monkeypatch, tmp_path, *events)
    records, search = _record_list(win), _record_search(win)
    records._scroll("moveto", "1.0")
    search.insert(0, "tst")
    app.update()
    assert _in_view(records, "tst.1")
    search.insert("end", ".55")
    _select_event(app, win, "tst.55")
    search.delete(0, "end")
    app.update()
    assert _in_view(records, "tst.55")

    form = _event_form(win)
    _select_event(app, win, "tst.55")
    assert _event_form(win) == form

    new_event = _wizard_button(win, tr("event.new", "+ New"))
    new_event.invoke()
    app.update()
    assert _record_id(win) == "tst.61" and _in_view(records, "tst.61")
    # The search leaves the next one out, so it ends.
    search.insert(0, "tst.1")
    app.update()
    new_event.invoke()
    app.update()
    assert _record_id(win) == "tst.62" and _in_view(records, "tst.62")
    assert search.get() == ""


def test_a_deleted_event_makes_way_for_the_next_match_of_a_search(
    app, opened, monkeypatch, tmp_path
):
    # An event that is imported twice is in the list twice.
    events = [{"eid": eid} for eid in ("tst.1", "tst.2", "tst.1", "tst.10", "tst.3")]
    win = _open_saved_events(app, opened, monkeypatch, tmp_path, *events)
    records, search = _record_list(win), _record_search(win)
    search.insert(0, "tst.1")
    app.update()
    _labels_reading(records, "tst.1")[1].event_generate("<Button-1>")
    app.update()
    opened_ids = []
    for left in (2, 1, 0):
        opened_ids.append(_record_id(win))
        _wizard_button(win, tr("common.delete", "Delete")).invoke()
        app.update()
        assert records.block_count == left
    assert opened_ids == ["tst.1", "tst.10", "tst.1"]
    assert _record_id(win) == "" and search.get() == "tst.1"

    # An event that the search leaves out makes way for the first match.
    _set_entry(search, "tst")
    _select_event(app, win, "tst.3")
    _set_entry(search, "tst.2")
    _wizard_button(win, tr("common.delete", "Delete")).invoke()
    app.update()
    assert _record_id(win) == "tst.2" and records.block_count == 1


def test_an_undo_in_an_event_form_keeps_the_text_it_opened_with(
    app, opened, monkeypatch, tmp_path
):
    saved = {"eid": "tst.1", "desc_text": "Text"}
    win = _open_saved_events(app, opened, monkeypatch, tmp_path, saved)
    description = _event_form(win)[1][0]
    description.insert("end", " typed")
    for _ in range(3):
        description.event_generate("<<Undo>>")
    assert description.get("1.0", "end-1c") == "Text"


def test_opening_an_event_changes_nothing_in_it(app, opened, monkeypatch, tmp_path):
    text = "First line  \n\n  second line\n"
    saved = [
        {
            "eid": "tst.1",
            "desc_text": text,
            "trigger_code": "has_war = yes\n",
            "options": [
                {
                    **_event_option("tst.1.a"),
                    "ai_key": "factor",
                    "ai_modifiers": "# never\nmodifier = { factor = 0 }\n",
                }
            ],
        },
        {"eid": "tst.2", "etype": "news_event", "source": {"text": "x"}},
    ]
    win = _open_saved_events(app, opened, monkeypatch, tmp_path, *saved)
    _select_event(app, win, "tst.2")
    _select_event(app, win, "tst.1")
    assert _event_form(win)[1][0].get("1.0", "end-1c") == text
    # A session is only written when something in it changed.
    _wizard_button(win, tr("event.new", "+ New")).invoke()
    _wizard_button(win, tr("common.close", "Close")).invoke()
    *after, _new = json.loads((tmp_path / "event.json").read_text(encoding="utf-8"))
    for old, new in zip(saved, after, strict=True):
        assert {key: new[key] for key in old} == old


def test_an_option_shows_its_ai_modifiers(app, opened, monkeypatch, tmp_path):
    modifiers = "modifier = {\n\tfactor = 0\n\thas_war = yes\n}"
    options = [
        {**_event_option("tst.1.a"), "ai_modifiers": modifiers},
        _event_option("tst.1.b"),  # from an autosave of an older version
    ]
    win = _open_saved_events(
        app, opened, monkeypatch, tmp_path, {"eid": "tst.1", "options": options}
    )
    _effects, first, _other_effects, second = _event_form(win)[1][-4:]
    assert first.get("1.0", "end-1c") == modifiers
    assert second.get("1.0", "end-1c") == ""
    second.insert("1.0", "modifier = { factor = 2 }")
    _wizard_button(win, tr("common.close", "Close")).invoke()
    (after,) = json.loads((tmp_path / "event.json").read_text(encoding="utf-8"))
    assert [option["ai_modifiers"] for option in after["options"]] == [
        modifiers,
        "modifier = { factor = 2 }",
    ]


def test_the_gfx_picker_follows_the_event(app, opened, monkeypatch, tmp_path):
    Image = pytest.importorskip("PIL.Image")
    folder = tmp_path / "gfx" / "event_pictures"
    folder.mkdir(parents=True)
    oil, summit = "GFX_report_event_oil", "GFX_report_event_summit"
    for sprite, name, size in ((oil, "oil", (210, 176)), (summit, "summit", (30, 20))):
        path = folder / f"{name}.png"
        Image.new("RGB", size).save(path)
        monkeypatch.setitem(app.index.decision_sprites, sprite, str(path))
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    win = _open_saved_events(
        app,
        opened,
        monkeypatch,
        tmp_path,
        {"eid": "tst.1", "picture": oil},
        {"eid": "tst.2", "picture": summit},
    )
    _wizard_button(win, tr("event.tab.gfx_picker", "  GFX PICKER  ")).invoke()
    fits = "  ok  210x176 matches vanilla country_event"
    too_small = "  warn  30x20 expected 210x176 (vanilla)"
    (grid,) = [w for w in _descendants(win) if isinstance(w, VirtualThumbnailGrid)]

    def marked() -> str:
        return grid._items[grid._selected_index].key

    assert _labels_reading(win, fits) and marked() == oil
    _select_event(app, win, "tst.2")
    assert _labels_reading(win, too_small) and marked() == summit
    # A click on a picture gives it to the event.
    grid.select([item.key for item in grid._items].index(oil))
    _until(app, lambda: _labels_reading(win, fits))
    assert _event_form(win)[0][2].get() == oil
    _wizard_button(win, tr("common.select_arrow", "Select ->")).invoke()
    assert not grid.winfo_ismapped()


def test_browse_mod_asks_before_it_imports_an_event_twice(
    app, opened, monkeypatch, tmp_path
):
    folder = tmp_path / "events"
    folder.mkdir()
    for name, script in (
        ("a", "country_event = { id = tst.1 title = first }"),
        ("b", "news_event = { id = tst.2 immediate = { country_event = tst.1 } }"),
    ):
        (folder / f"{name}.txt").write_text(script, encoding="utf-8")
    asked: list[str] = []
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(
        event_files,
        "run_bg",
        lambda _widget, work, on_done, _on_error: on_done(work()),
    )
    win = _open_saved_events(app, opened, monkeypatch, tmp_path)
    monkeypatch.setattr(
        "tkinter.messagebox.askyesno", lambda _title, text, **_kw: asked.append(text)
    )

    def pick(row: int) -> None:
        _wizard_button(win, tr("common.browse_mod", "Browse Mod")).invoke()
        (dialog,) = [w for w in _descendants(win) if isinstance(w, tk.Toplevel)]
        (files,) = [w for w in _descendants(dialog) if isinstance(w, tk.Listbox)]
        assert files.get(0, "end") == ("  a.txt", "  b.txt")
        files.selection_set(row)
        _wizard_button(dialog, tr("common.import_file", "Import File")).invoke()
        app.update()

    pick(0)
    assert not _labels_reading(win, "my_namespace.1")  # the untouched example
    pick(1)  # calls tst.1, but does not have it
    assert asked == []
    assert _event_form(win)[0][0].get() == "tst.2"
    pick(0)
    assert len(asked) == 1 and "tst.1" in asked[0] and "tst.2" not in asked[0]
    assert len(_labels_reading(win, "tst.1")) == 1


def test_an_import_keeps_what_was_typed_while_it_was_read(
    app, opened, monkeypatch, tmp_path
):
    source = tmp_path / "events.txt"
    source.write_text("country_event = { id = new.1 }", encoding="utf-8")
    pending, reported = [], []
    monkeypatch.setattr(
        event_files, "run_bg", lambda _widget, *jobs: pending.append(jobs)
    )
    monkeypatch.setattr(
        event_files, "report_error", lambda text, *_a, **_kw: reported.append(text)
    )
    monkeypatch.setattr("tkinter.filedialog.askopenfilename", lambda **_kw: str(source))
    win = _open_saved_events(app, opened, monkeypatch, tmp_path)
    _wizard_button(win, tr("common.import_txt", "Import .txt")).invoke()
    work, adopt, failed = pending.pop()
    assert _labels_reading(
        win, tr("common.status.reading_localisation", "  Reading localisation…")
    )
    _event_form(win)[1][0].insert("1.0", "Typed. ")
    adopt(work())
    assert _event_form(win)[0][0].get() == "new.1"
    # The import replaces the example event only while nobody changed it.
    _select_event(app, win, "my_namespace.1")
    assert _event_form(win)[1][0].get("1.0", "1.7") == "Typed. "
    failed(OSError("no such file"))
    assert reported == ["no such file"]


def test_an_export_keeps_what_changed_in_the_tree_file_meanwhile(
    app, monkeypatch, tmp_path
):
    script = tmp_path / "common" / "national_focus" / "05_TST.txt"
    script.parent.mkdir(parents=True)
    source = "focus_tree = {\n\tid = TST_tree\n\n\tfocus = { id = TST_a cost = 5 }\n"
    source += (
        "\tfocus = {\n\t\tid = TST_b\n\t\tx = 1\n\t\ty = 0\n\t\tcost = 6\n\t}\n}\n"
    )
    script.write_text(source, encoding="utf-8")
    monkeypatch.setattr(app.index, "loaded", True)
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr(app, "_confirm_discard", lambda **_kw: True)
    shown = []
    monkeypatch.setattr(
        "tkinter.messagebox.showinfo", lambda _title, text, **_kw: shown.append(text)
    )

    def export() -> str:
        app._export()
        _run_loop_until(app, lambda: shown)
        return shown.pop()

    before = [focus.name for focus in app.focuses.values()]
    app._import_txt(path=str(script))
    _run_loop_until(app, lambda: app.workspace.main_tree.file_path == str(script))
    script.write_text(source.replace("cost = 5", "cost = 8"), encoding="utf-8")
    focus = app.focuses.find_by_name("TST_b")
    app._push_undo("edit", touched_ids={focus.id})
    focus.cost = 7
    app.focuses.mark_content_changed()
    assert "changed since you opened them" in export()
    theirs = source.replace("cost = 5", "cost = 8")
    assert script.read_text(encoding="utf-8") == theirs.replace("cost = 6", "cost = 7")

    app._undo()
    assert "05_TST.txt" in export()
    assert script.read_text(encoding="utf-8") == theirs
    app._undo()
    assert [focus.name for focus in app.focuses.values()] == before


@pytest.mark.parametrize("way", ["main", "shared", "all"])
def test_an_import_names_the_line_with_an_unmatched_brace(
    app, opened, monkeypatch, tmp_path, way
):
    script = tmp_path / "broken.txt"
    source = "shared_focus = { id = TST_first x = 1 y = 1\n"
    source += "shared_focus = { id = TST_second x = 2 y = 1 }\n"
    script.write_text(source, encoding="utf-8")
    shown = []
    for kind in ("showinfo", "showwarning"):
        monkeypatch.setattr(
            f"tkinter.messagebox.{kind}", lambda _title, text, **_kw: shown.append(text)
        )
    monkeypatch.setattr(app, "_confirm_discard", lambda **_kw: True)
    monkeypatch.setattr("tkinter.filedialog.askopenfilename", lambda **_kw: str(script))
    monkeypatch.setattr("tkinter.filedialog.askdirectory", lambda **_kw: str(tmp_path))

    def names() -> list[str]:
        return [focus.name for focus in app.focuses.values()]

    before = names()
    if way == "main":
        app._import_txt()
    elif way == "shared":
        app._load_extra_tree("shared")
    else:
        app._load_all_trees()
        (win,) = opened()
        for key, text in (
            ("load_all.select_all_extra", "All Shared+Joint"),
            ("load_all.load_selected", "Load Selected"),
        ):
            _wizard_button(win, tr(key, text)).invoke()
    _run_loop_until(app, lambda: shown)

    assert names()[-2:] == ["TST_first", "TST_second"]
    assert "  broken.txt: shared_focus = { id = TST_first x = 1 y = 1\n" in shown.pop()
    app._undo()
    assert names() == before and not shown


@pytest.mark.parametrize("load_all", [False, True], ids=["one", "all"])
def test_the_form_follows_a_focus_that_a_loaded_tree_moves(
    app, opened, monkeypatch, tmp_path, load_all
):
    waiting = "shared_focus = { id = TST_waits relative_position_id = TST_anchor "
    waiting += "x = 2 y = 1 }\nshared_focus = { id = TST_other x = 9 y = 9 }\n"
    anchor = "shared_focus = { id = TST_anchor x = 5 y = 3 }\n"
    (tmp_path / "waiting.txt").write_text(waiting, encoding="utf-8")
    (tmp_path / "anchor.txt").write_text(anchor, encoding="utf-8")
    before = [focus.name for focus in app.focuses.values()]
    trees = list(app.workspace.extra_trees)

    def load(name: str) -> None:
        loaded = len(app.workspace.extra_trees)
        monkeypatch.setattr(
            "tkinter.filedialog.askopenfilename", lambda **_kw: str(tmp_path / name)
        )
        app._load_extra_tree("shared")
        _run_loop_until(app, lambda: len(app.workspace.extra_trees) > loaded)

    load("waiting.txt")
    app._select(app.focuses.find_by_name("TST_waits"))
    app._fv_loc_name.set("Typed")
    if load_all:
        monkeypatch.setattr(
            "tkinter.filedialog.askdirectory", lambda **_kw: str(tmp_path)
        )
        app._load_all_trees()
        (win,) = opened()
        _wizard_button(
            win, tr("load_all.select_all_extra", "All Shared+Joint")
        ).invoke()
        _wizard_button(win, tr("load_all.load_selected", "Load Selected")).invoke()
        _run_loop_until(app, lambda: len(app.workspace.extra_trees) > 1)
    else:
        load("anchor.txt")

    def shown() -> tuple[object, ...]:
        focus = app.focuses.find_by_name("TST_waits")
        return focus.loc_name, focus.x, focus.y

    assert (app._fv_x.get(), app._fv_y.get()) == ("7", "4")
    assert app._select(app.focuses.find_by_name("TST_other"))
    assert shown() == ("Typed", 7, 4)

    app._deselect()
    for _ in range(3):
        app._undo()
    assert [focus.name for focus in app.focuses.values()] == before
    assert app.workspace.extra_trees == trees


def test_the_focuses_of_a_loaded_tree_are_counted_exported_and_unloaded(
    app, monkeypatch, tmp_path
):
    path = tmp_path / "common" / "national_focus" / "shared.txt"
    path.parent.mkdir(parents=True)
    script = "shared_focus = {\n\tid = TST_shared\n\tx = 60\n\ty = 60\n\tcost = 5\n}\n"
    path.write_text(script, encoding="utf-8")
    monkeypatch.setattr(app.index, "root", str(tmp_path))
    monkeypatch.setattr("tkinter.filedialog.askopenfilename", lambda **_kw: str(path))
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *_a, **_kw: True)
    before = [focus.name for focus in app.focuses.values()]
    number = len(app.workspace.extra_trees) + 1
    app._load_extra_tree("shared")
    _run_loop_until(app, lambda: len(app.workspace.extra_trees) == number)

    def listed() -> str:
        return app._loaded_trees_inner._items[number - 1].summary.split()[-2]

    assert listed() == "1"
    app._select(app.focuses.find_by_name("TST_shared"))
    app._duplicate_focus()
    assert listed() == "2"
    app._focus_actions.show(app.selected.id)
    app._focus_actions.invoke("add_child")
    assert listed() == "3"
    app._delete_focus()
    assert listed() == "2"
    app._undo()
    assert listed() == "3"
    app._undo()
    assert listed() == "2"

    app._export_extra_tree(number)
    _run_loop_until(app, lambda: path.read_text(encoding="utf-8") != script)
    assert path.read_text(encoding="utf-8").count("shared_focus = {") == 2
    app._unload_extra_tree(number)
    assert [focus.name for focus in app.focuses.values()] == before
    assert len(app.workspace.extra_trees) == number - 1
    app._undo()
    assert listed() == "2"
    app._undo()
    app._undo()
    assert [focus.name for focus in app.focuses.values()] == before
