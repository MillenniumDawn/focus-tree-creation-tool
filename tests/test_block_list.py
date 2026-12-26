import pytest

from hoi4cm.ui.block_list import scroll_to_show, visible_block_range

TOPS = [0, 50, 60, 200]
BOTTOMS = [40, 60, 190, 230]


@pytest.mark.parametrize(
    ("top", "height", "overscan", "expected"),
    [
        (0, 55, 0, [0, 1]),
        (0, 230, 0, [0, 1, 2, 3]),
        (40, 10, 0, []),  # the gap between two blocks
        (100, 20, 0, [2]),  # inside one tall block
        (100, 20, 45, [1, 2]),
        (195, 100, 0, [3]),
        (500, 100, 0, []),
    ],
)
def test_visible_blocks_touch_the_viewport(top, height, overscan, expected):
    visible = visible_block_range(TOPS, BOTTOMS, top, height, overscan=overscan)
    assert list(visible) == expected


def test_no_blocks_means_nothing_is_visible():
    assert list(visible_block_range([], [], 0, 500, overscan=80)) == []


@pytest.mark.parametrize(
    ("top", "bottom", "start"),
    [
        (100, 130, None),  # just inside, at the top
        (270, 300, None),  # and at the bottom
        (99, 130, 80),
        (0, 30, 0),
        (271, 301, 120),
        (500, 540, 340),
        (90, 400, 80),  # higher than the view, so it starts at its top
        (250, 700, 240),
    ],
)
def test_the_view_moves_only_as_far_as_a_block_needs(top, bottom, start):
    assert scroll_to_show(top, bottom, view_top=100, view_height=200, step=20) == start
