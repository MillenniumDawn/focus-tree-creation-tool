"""Smoke tests for the extracted effects/modifier data tables."""

from hoi4cm.data import (
    EFFECT_CATS,
    EFFECT_DEFS,
    MODIFIER_CATS,
    MODIFIER_DEFS,
)


def test_effect_defs_not_empty():
    assert len(EFFECT_DEFS) > 100
    assert all("label" in v and "cat" in v for v in EFFECT_DEFS.values())


def test_effect_cats_covers_political():
    assert "Political" in EFFECT_CATS


def test_modifier_defs_not_empty():
    assert len(MODIFIER_DEFS) > 100
    assert all("cat" in v and "desc" in v for v in MODIFIER_DEFS.values())


def test_modifier_cats_covers_ai():
    assert "AI" in MODIFIER_CATS
