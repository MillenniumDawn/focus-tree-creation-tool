"""The shortcut table: key sequences, bindings, menu hints and the user guide."""

from __future__ import annotations

import re
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import pytest

from hoi4cm.ui import shortcuts
from hoi4cm.ui.shortcuts import (
    SHORTCUTS,
    bind_in_editor,
    bind_shortcuts,
    bind_text_keys,
    ctrl_held,
    display,
    hint,
    sequences,
)

ROOT = Path(__file__).resolve().parent.parent
MENUBAR = ROOT / "src" / "hoi4cm" / "ui" / "menubar.py"
GUIDE = (
    ROOT / "site" / "src" / "content" / "docs" / "reference" / "keyboard-shortcuts.md"
)


class _Root:
    def __init__(self) -> None:
        self.bindings: dict[str, object] = {}

    def event_add(self, *_args) -> None: ...

    def event_delete(self, *_args) -> None: ...

    def bind(self, sequence, handler):
        self.bindings[sequence] = handler


def _actions(calls):
    return {
        shortcut.id: (lambda i=shortcut.id: calls.append(i))
        for shortcut in SHORTCUTS
        if shortcut.bound
    }


@pytest.mark.parametrize(
    ("key", "platform", "expected"),
    [
        ("Ctrl+S", "linux", ["<Control-s>", "<Control-S>"]),
        ("Ctrl+Shift+S", "win32", ["<Control-Shift-s>", "<Control-Shift-S>"]),
        (
            "Ctrl+S",
            "darwin",
            ["<Control-s>", "<Control-S>", "<Command-s>", "<Command-S>"],
        ),
        ("Ctrl+,", "linux", ["<Control-comma>"]),
        ("Ctrl+/", "linux", ["<Control-slash>"]),
        ("G", "linux", ["<KeyPress-g>", "<KeyPress-G>"]),
        ("0", "linux", ["<KeyPress-0>"]),
        ("Del", "linux", ["<Delete>"]),
        ("Del", "darwin", ["<Delete>", "<BackSpace>"]),
        ("F1", "darwin", ["<F1>"]),
    ],
)
def test_sequences(key, platform, expected):
    assert sequences(key, platform) == expected


def test_only_a_mac_has_a_command_key():
    control, bit_of_command, shift = 0x4, 0x8, 0x1
    for platform in ("linux", "win32", "darwin"):
        assert ctrl_held(control | shift, platform)
        assert not ctrl_held(shift, platform)
    # Alt on Linux and Num Lock on Windows.
    held = {p: ctrl_held(bit_of_command, p) for p in ("linux", "win32", "darwin")}
    assert held == {"linux": False, "win32": False, "darwin": True}


def test_every_bound_shortcut_binds_both_cases_and_runs_its_action():
    root = _Root()
    calls: list[str] = []
    bound = bind_shortcuts(root, _actions(calls), platform="linux")
    assert set(bound) == set(root.bindings)
    # Caps Lock turns Ctrl+S into Control-S; it must still save.
    for sequence in ("<Control-s>", "<Control-S>", "<Control-Shift-V>"):
        root.bindings[sequence](SimpleNamespace(widget=None))  # type: ignore[operator]
    assert calls == ["save", "save", "validate"]
    assert len(bound) == len(set(bound)), "two shortcuts share a key"


def test_actions_must_match_the_table():
    calls: list[str] = []
    actions = _actions(calls)
    del actions["save"]
    with pytest.raises(ValueError, match="missing \\['save'\\]"):
        bind_shortcuts(_Root(), actions)
    actions = _actions(calls) | {"nonsense": lambda: None}
    with pytest.raises(ValueError, match="unknown \\['nonsense'\\]"):
        bind_shortcuts(_Root(), actions)


def test_tree_keys_wait_while_blocked_and_bare_keys_while_typing():
    root = _Root()
    calls: list[str] = []
    blocked = [True]
    bind_shortcuts(root, _actions(calls), blocked=lambda: blocked[0])
    root.bindings["<Control-z>"](SimpleNamespace(widget=None))  # type: ignore[operator]
    root.bindings["<Control-s>"](SimpleNamespace(widget=None))  # type: ignore[operator]
    assert calls == ["save"]

    blocked[0] = False
    typing = object.__new__(tk.Spinbox)
    root.bindings["<KeyPress-g>"](SimpleNamespace(widget=typing))  # type: ignore[operator]
    root.bindings["<KeyPress-g>"](SimpleNamespace(widget=None))  # type: ignore[operator]
    assert calls == ["save", "toggle_grid"]


def test_keys_that_edit_text_leave_the_tree_alone_in_a_field():
    root = _Root()
    calls: list[str] = []
    bind_shortcuts(root, _actions(calls), platform="linux")
    keys = ("<Control-a>", "<Control-d>", "<Delete>", "<Control-o>", "<Control-z>")
    for widget in (object.__new__(tk.Text), object.__new__(tk.Entry), None):
        for key in keys:
            root.bindings[key](SimpleNamespace(widget=widget))  # type: ignore[operator]
        calls.append("next")
    in_a_field = ["load", "undo", "next"]
    assert calls[:6] == in_a_field * 2
    assert calls[6:] == ["select_all", "duplicate", "delete", "load", "undo", "next"]


class _AskedRoot(_Root):
    """Also says what a key does, like ``bind`` without a handler."""

    def bind(self, sequence, handler=None):
        if handler is None:
            return self.bindings[sequence]
        return super().bind(sequence, handler)


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_the_window_of_a_focus_gets_every_key_that_belongs_there(monkeypatch, platform):
    monkeypatch.setattr("sys.platform", platform)
    root, window = _AskedRoot(), _Root()
    bound = bind_shortcuts(root, _actions([]))
    bind_in_editor(window, root)
    # It does these by itself. The others are single letters, for typing.
    own = {
        sequence
        for shortcut in SHORTCUTS
        if shortcut.id in ("save", "undo", "redo") or shortcut.group == "view"
        for key in shortcut.keys
        for sequence in sequences(key)
    }
    assert window.bindings == {s: root.bindings[s] for s in bound if s not in own}
    assert "<Control-Shift-E>" in window.bindings
    assert ("<Command-d>" in window.bindings) == (platform == "darwin")


@pytest.mark.parametrize("platform", ["linux", "win32", "darwin"])
def test_a_text_box_gets_the_redo_keys_that_tk_lacks(platform):
    added: dict[str, set[str]] = {}
    root = SimpleNamespace(
        event_add=lambda name, *keys: added.setdefault(name, set()).update(keys),
        event_delete=lambda *_: None,
        unbind_class=lambda *_: None,
    )
    bind_text_keys(root, platform)  # type: ignore[arg-type]
    assert "<Control-Shift-Z>" in added["<<Redo>>"]
    on_a_mac = {"<Command-Shift-Z>", "<Command-y>"}
    assert added["<<Redo>>"] & on_a_mac == (on_a_mac if platform == "darwin" else set())


def test_hints_follow_the_platform():
    assert hint("save", "linux") == "Ctrl+S"
    assert hint("save", "darwin") == "Cmd+S"
    assert hint("toggle_grid", "darwin") == "G"
    assert display("Arrows") == "Arrow keys"


def test_menus_take_their_key_hints_from_the_table():
    source = MENUBAR.read_text(encoding="utf-8")
    literals = re.findall(r'"(?:Ctrl|Shift)\+[^"]*"|"(?:Del|F\d+)"', source)
    assert literals == []
    used = set(re.findall(r'hint\("([a-z_]+)"\)', source))
    assert used == {shortcut.id for shortcut in SHORTCUTS if shortcut.bound}


def test_the_user_guide_lists_every_shortcut():
    guide = GUIDE.read_text(encoding="utf-8")
    for shortcut in SHORTCUTS:
        for key in shortcut.keys:
            if key == "Arrows":
                assert "Arrow keys" in guide
            else:
                assert f"`{key}`" in guide, key


def test_every_shortcut_belongs_to_a_listed_group():
    groups = {group for group, _ in shortcuts.GROUPS}
    assert {shortcut.group for shortcut in SHORTCUTS} <= groups
    assert len({shortcut.id for shortcut in SHORTCUTS}) == len(SHORTCUTS)
