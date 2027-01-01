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
    bind_shortcuts,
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
        ("F1", "darwin", ["<F1>"]),
    ],
)
def test_sequences(key, platform, expected):
    assert sequences(key, platform) == expected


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
