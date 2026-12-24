"""Tests for hoi4cm.core.ascii_fold."""

import pytest

from hoi4cm.core.ascii_fold import fold_accents


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Élysée", "Elysee"),
        ("Łódź", "Lodz"),
        ("Straße", "Strasse"),
        ("Œuvre", "Oeuvre"),
        ("Київ", "Київ"),
        ("plain_ID 7", "plain_ID 7"),
    ],
)
def test_fold_accents(text, expected):
    assert fold_accents(text) == expected
