"""Menu row stepping and popup placement, without a display."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from hoi4cm.ui.dropdown import MenuItem, next_enabled
from hoi4cm.ui.widgets import fit_on_screen

SCREEN = SimpleNamespace(winfo_screenwidth=lambda: 1000, winfo_screenheight=lambda: 800)


def _items(*enabled: bool) -> list[MenuItem]:
    return [MenuItem("row", command=(lambda: None) if on else None) for on in enabled]


@pytest.mark.parametrize(
    ("active", "step", "expected"),
    [(None, 1, 0), (None, -1, 3), (0, 1, 2), (2, -1, 0), (3, 1, 0), (0, -1, 3)],
)
def test_next_enabled_skips_dead_rows_and_wraps(active, step, expected):
    assert next_enabled(_items(True, False, True, True), active, step) == expected


def test_next_enabled_without_a_usable_row():
    assert next_enabled(_items(False, False), None, 1) == -1
    assert next_enabled([], None, 1) == -1


def test_a_submenu_makes_its_row_usable():
    assert MenuItem("Tools", submenu=(MenuItem("x"),)).enabled


@pytest.mark.parametrize(
    ("x", "y", "flip_x", "expected"),
    [
        (100, 100, None, (100, 100)),
        (900, 100, None, (800, 100)),
        (900, 100, 700, (500, 100)),
        (100, 780, None, (100, 700)),
        (1500, 100, None, (1500, 100)),
    ],
)
def test_fit_on_screen(x, y, flip_x, expected):
    assert fit_on_screen(SCREEN, x, y, 200, 100, flip_x=flip_x) == expected
