"""How far a wheel and a touchpad go, and that no list has its own answer to them."""

import re
from pathlib import Path

import pytest

from hoi4cm.ui.canvas_scroll import _notches, _pixels

SRC = Path(__file__).resolve().parents[1] / "src" / "hoi4cm"


@pytest.mark.parametrize(
    ("delta", "notches"), [(120, 1), (-120, -1), (360, 3), (1, 1), (-3, -1)]
)
def test_a_wheel_goes_by_notches(delta, notches):
    assert _notches(delta) == notches


@pytest.mark.parametrize("up", [0, 1, -1, 120, -2000])
@pytest.mark.parametrize("left", [0, 5, -5])
def test_a_touchpad_goes_by_the_lower_half_of_its_number(up, left):
    assert _pixels((left << 16) | (up & 0xFFFF)) == up


def test_what_scrolls_is_a_scrolled_canvas():
    """A binding for the wheel alone does nothing on a touchpad with Tk 9."""
    with_binding, plain = set(), []
    for path in SRC.rglob("*.py"):
        name, text = path.relative_to(SRC).as_posix(), path.read_text(encoding="utf-8")
        if "<MouseWheel>" in text:
            with_binding.add(name)
        for canvas in re.findall(r"(\S+) = tk\.Canvas\(", text):
            if f"{canvas}.yview" in text:
                plain.append(f"{name}: {canvas}")
    # A dropdown shows a Tk list, which follows a touchpad by itself.
    assert with_binding == {"ui/canvas_scroll.py", "ui/widgets.py"}
    assert not plain
