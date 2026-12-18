import pytest

from hoi4cm.focus_tree.operations import prefix_rename_problem

NAMES = ["USA_a", "USA_b", "TAG_b", "other"]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("", "TAG_", (0, "empty_from")),
        ("USA_", "", (0, "empty_to")),
        ("USA_", "USA_", (0, "unchanged")),
        ("GER_", "TAG_", (0, "no_match")),
        ("USA_", "TAG_", (2, "duplicate")),
        ("USA_", "AMR_", (2, "")),
    ],
)
def test_prefix_rename_problem(old, new, expected):
    assert prefix_rename_problem(NAMES, old, new) == expected
