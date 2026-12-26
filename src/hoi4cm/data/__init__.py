"""Static data tables used across the app."""

from .effects import EFFECT_CATS, EFFECT_DEFS, MODIFIER_CATS, MODIFIER_DEFS
from .entries import matching_entries, modifier_entries, unknown_fields
from .triggers import TRIGGER_CATS, TRIGGER_DEFS

__all__ = [
    "EFFECT_CATS",
    "EFFECT_DEFS",
    "MODIFIER_CATS",
    "MODIFIER_DEFS",
    "TRIGGER_CATS",
    "TRIGGER_DEFS",
    "matching_entries",
    "modifier_entries",
    "unknown_fields",
]
