"""Wizard write targets must not outlive the mod they were picked in."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, cast

import pytest
from ui_fakes import AppFake

from hoi4cm.mod.index import ModIndex
from hoi4cm.ui import mod_loading, tasks
from hoi4cm.ui.lifecycle import ApplicationLifecycle
from hoi4cm.ui.mod_loading import EDIT_TARGET_PATH_ATTRS, retain_edit_targets
from hoi4cm.wizards import _saves as saves
from hoi4cm.wizards.event.records import EventRecord

TARGET_FILES = {
    "edit_ideas_file": "common/ideas/a.txt",
    "edit_events_file": "events/a.txt",
    "edit_loc_file": "localisation/english/a_l_english.yml",
    "edit_scripted_loc_file": "common/scripted_localisation/a.txt",
}


def _make_mod(root: Path) -> dict[str, str]:
    targets = {}
    for attr, rel in TARGET_FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {rel}\n", encoding="utf-8")
        targets[attr] = str(path)
    return targets


def _snapshot(root: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_every_wizard_target_is_covered():
    assert set(TARGET_FILES) == set(EDIT_TARGET_PATH_ATTRS)


def test_different_root_drops_old_paths(tmp_path):
    mod_a, mod_b = tmp_path / "a", tmp_path / "b"
    targets = _make_mod(mod_a)
    mod_b.mkdir()

    kept = retain_edit_targets(targets, str(mod_a), str(mod_b))

    assert kept == {attr: "" for attr in targets}


def test_paths_inside_new_root_are_kept(tmp_path):
    mod_a, mod_b = tmp_path / "a", tmp_path / "b"
    mod_a.mkdir()
    targets = _make_mod(mod_b)
    outside = _make_mod(tmp_path / "other")

    kept = retain_edit_targets(
        {**targets, "edit_loc_file": outside["edit_loc_file"]}, str(mod_a), str(mod_b)
    )

    assert kept["edit_loc_file"] == ""
    assert kept["edit_ideas_file"] == targets["edit_ideas_file"]


def test_sibling_with_shared_prefix_is_outside_the_root(tmp_path):
    mod_b, sibling = tmp_path / "mod", tmp_path / "mod-old"
    mod_b.mkdir()
    old = _make_mod(sibling)

    kept = retain_edit_targets(old, str(sibling), str(mod_b))

    assert all(not kept[attr] for attr in EDIT_TARGET_PATH_ATTRS)


def test_reloading_the_same_root_keeps_everything(tmp_path):
    mod_a = tmp_path / "a"
    targets = _make_mod(mod_a)

    assert retain_edit_targets(targets, str(mod_a), str(mod_a)) == targets
    assert retain_edit_targets(targets, str(mod_a), str(mod_a) + "/.") == targets


def test_first_load_drops_paths_outside_the_new_root(tmp_path):
    mod_b = tmp_path / "b"
    mod_b.mkdir()
    imported = {"edit_ideas_file": str(tmp_path / "elsewhere" / "ideas.txt")}

    assert retain_edit_targets(imported, None, str(mod_b)) == {
        "edit_ideas_file": "",
    }


class _FakeProgress:
    def __init__(self) -> None:
        self.cancelled = threading.Event()

    def set_text(self, _value: str) -> None:
        pass

    def set_fraction(self, _value: float) -> None:
        pass

    def close(self) -> None:
        pass


def _load(monkeypatch, tmp_path, app, root, *, cancel=False):
    """Run the real _load_mod flow against ``root`` and let it finish."""
    progress = _FakeProgress()
    if cancel:
        progress.cancelled.set()
    monkeypatch.setattr(mod_loading, "default_hoi4_mod_dir", lambda: str(tmp_path))
    monkeypatch.setattr(mod_loading.filedialog, "askdirectory", lambda **_kw: root)
    monkeypatch.setattr(mod_loading, "progress_modal", lambda *_a, **_kw: progress)
    monkeypatch.setattr(
        mod_loading, "make_progress", lambda *_args, **_kwargs: lambda *_a: None
    )
    futures = []
    original_run_bg = tasks.run_bg

    def capture_run_bg(*args, **kwargs):
        futures.append(original_run_bg(*args, **kwargs))
        return futures[-1]

    monkeypatch.setattr(mod_loading, "run_bg", capture_run_bg)
    monkeypatch.setattr(ModIndex, "scan", lambda *_a, **_kw: True)
    monkeypatch.setattr(
        ModIndex, "adopt_scan", lambda index, candidate: _adopt(index, root)
    )
    with ThreadPoolExecutor(max_workers=1) as executor:
        app._lifecycle = ApplicationLifecycle(
            cast(Any, app), executor_factory=lambda: executor
        )
        try:
            app._load_mod()
            futures[0].result(timeout=5)
            app.flush()
        finally:
            app._lifecycle.close()


def _adopt(index: ModIndex, root: str) -> None:
    index.root = root


def _app_in_mod_a(mod_a: Path) -> AppFake:
    app = AppFake()
    app.index.root = str(mod_a)
    for attr, value in _make_mod(mod_a).items():
        setattr(app, attr, value)
    tree = mod_a / "common" / "national_focus" / "a.txt"
    app.workspace.main_tree.file_path = str(tree)
    return app


def _targets(app: AppFake) -> dict[str, str]:
    targets = {attr: getattr(app, attr) for attr in TARGET_FILES}
    return {**targets, "focus_file": app.workspace.main_tree.file_path}


def test_loading_another_mod_clears_targets_so_skip_leaves_them_cleared(
    monkeypatch, tmp_path
):
    mod_a, mod_b = tmp_path / "a", tmp_path / "b"
    mod_b.mkdir()
    app = _app_in_mod_a(mod_a)

    _load(monkeypatch, tmp_path, app, str(mod_b))

    # The post-load dialog reads these attributes; Skip changes nothing.
    assert app.loaded_roots == [str(mod_b)]
    assert all(value == "" for value in _targets(app).values())


@pytest.mark.parametrize("has_changes", [False, True])
def test_a_project_opened_before_its_mod_gets_its_file(
    monkeypatch, tmp_path, has_changes
):
    mod, other = tmp_path / "a", tmp_path / "b"
    other.mkdir()
    tree = mod / "common" / "national_focus" / "a.txt"
    tree.parent.mkdir(parents=True)
    tree.write_text("", encoding="utf-8")
    app = AppFake()
    stored = tree.relative_to(mod).as_posix()
    app.workspace.main_tree.file_path = app._navigation_source = stored
    app._is_dirty.return_value = has_changes

    _load(monkeypatch, tmp_path, app, str(other))
    assert app.workspace.main_tree.file_path == app._navigation_source == stored
    _load(monkeypatch, tmp_path, app, str(mod))

    assert app.workspace.main_tree.export_path == str(tree.resolve())
    assert app._navigation_source == app.workspace.main_tree.file_path
    # Loading its mod isn't a change to the project.
    assert app._mark_clean.called is not has_changes


def test_confirm_after_switching_stores_only_the_new_selection(monkeypatch, tmp_path):
    mod_a, mod_b = tmp_path / "a", tmp_path / "b"
    app = _app_in_mod_a(mod_a)
    chosen = _make_mod(mod_b)

    _load(monkeypatch, tmp_path, app, str(mod_b))
    app.edit_ideas_file = chosen["edit_ideas_file"]  # what Confirm assigns

    targets = _targets(app)
    assert targets.pop("edit_ideas_file") == chosen["edit_ideas_file"]
    assert all(value == "" for value in targets.values())


def test_cancelled_load_keeps_targets(monkeypatch, tmp_path):
    mod_a, mod_b = tmp_path / "a", tmp_path / "b"
    mod_b.mkdir()
    app = _app_in_mod_a(mod_a)
    before = _targets(app)

    _load(monkeypatch, tmp_path, app, str(mod_b), cancel=True)

    assert app.loaded_roots == []
    assert _targets(app) == before


def test_reloading_the_same_mod_keeps_targets(monkeypatch, tmp_path):
    mod_a = tmp_path / "a"
    app = _app_in_mod_a(mod_a)
    before = _targets(app)

    _load(monkeypatch, tmp_path, app, str(mod_a))

    assert app.loaded_roots == [str(mod_a)]
    assert _targets(app) == before


def test_save_to_mod_after_switching_leaves_the_old_mod_untouched(
    monkeypatch, tmp_path
):
    mod_a, mod_b = tmp_path / "a", tmp_path / "b"
    mod_b.mkdir()
    app = _app_in_mod_a(mod_a)
    before = _snapshot(mod_a)

    _load(monkeypatch, tmp_path, app, str(mod_b))
    # Skip: the event wizard now sees no target and falls back to the new root.
    assert not app.edit_events_file
    saved, _warnings, errs = saves.save_events(
        app.index,
        app.app_config,
        cast(Any, app),
        str(mod_b),
        str(mod_b / "events" / "ns.txt"),
        ns="ns",
        events=[EventRecord("ns.1", title_text="T")],
        render_event=lambda ev: f"country_event = {{ id = {ev.eid} }}",
    )

    assert errs == []
    assert saved
    assert _snapshot(mod_a) == before
    assert (mod_b / "events" / "ns.txt").is_file()


@pytest.mark.parametrize("attr", EDIT_TARGET_PATH_ATTRS)
def test_target_attrs_exist_on_the_host(attr):
    assert getattr(AppFake(), attr) == ""
