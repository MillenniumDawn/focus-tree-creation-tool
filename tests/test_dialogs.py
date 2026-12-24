"""Where dialogs open, and what a file list's search box matches."""

import pytest

from hoi4cm.ui.dialogs import centered_position
from hoi4cm.wizards._search_list import matching_rows


@pytest.mark.parametrize(
    ("over", "expected"),
    [
        ((0, 0, 1400, 800), (500, 300)),
        # Near the edge it stays on the screen.
        ((1600, 900, 300, 100), (1520, 850)),
        ((-300, -200, 400, 200), (0, 0)),
    ],
)
def test_a_dialog_is_centered_and_stays_on_screen(over, expected):
    assert centered_position((400, 200), over, (0, 0, 1920, 1050)) == expected


def test_a_dialog_stays_on_a_monitor_left_of_the_main_one():
    over = (-1900, 100, 1000, 800)

    assert centered_position((400, 200), over, (-1920, 0, 3840, 1080)) == (-1600, 400)


def test_a_dialog_too_big_for_the_screen_keeps_its_top_left_corner():
    assert centered_position((900, 900), (0, 0, 800, 600), (0, 0, 800, 600)) == (0, 0)


def test_every_word_has_to_match_in_any_order():
    rows = [("05_France.txt", 1), ("France_news.txt", 2), ("05_russia.txt", 3)]

    assert [value for _text, value in matching_rows(rows, "05 fra")] == [1]
    assert [value for _text, value in matching_rows(rows, "NEWS france")] == [2]
    assert matching_rows(rows, "  ") == rows
