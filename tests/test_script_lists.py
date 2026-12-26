"""Every entry of the effect, trigger and modifier lists is good script."""

import re
from itertools import pairwise
from pathlib import Path

import pytest
from builders import written_entry

from hoi4cm.data import (
    EFFECT_CATS,
    EFFECT_DEFS,
    MODIFIER_CATS,
    MODIFIER_DEFS,
    TRIGGER_CATS,
    TRIGGER_DEFS,
    modifier_entries,
)
from hoi4cm.script.syntax import mask_strings, tokenize, unmatched_brace

# Every effect and trigger that the game's own documentation has (HOI4 1.20).
_NAMES_FILE = Path(__file__).parent / "fixtures" / "game_names.txt"

ENTRIES = {
    "effects": EFFECT_DEFS,
    "triggers": TRIGGER_DEFS,
    "modifiers": modifier_entries(),
}
# The app takes the categories of Millennium Dawn out of the list for other mods.
CATEGORIES = {
    "effects": tuple(EFFECT_CATS),
    "triggers": tuple(TRIGGER_CATS),
    "modifiers": tuple(MODIFIER_CATS),
}


def _choices(widget):
    return widget.split(":", 1)[1].split(",") if widget.startswith("dropdown:") else []


def _statement_names(script):
    """What the statements that aren't in a block start with."""
    depth = 0
    for token, following in pairwise(tokenize(script)):
        if depth == 0 and following in ("=", "<", ">"):
            yield token
        depth += (token == "{") - (token == "}")


def _mistakes(entry, categories):
    """What doesn't fit together in an entry."""
    if entry["cat"] not in categories:
        yield f"no category {entry['cat']}"
    names = [name for name, *_ in entry["fields"]]
    if len(set(names)) < len(names):
        yield "two fields with one name"
    script = entry.get("script", "")
    if script and set(re.findall(r"<(\w+)>", script)) != set(names):
        yield "the script has other fields"
    if unmatched_brace(script):
        yield "the script has an unmatched brace"
    offered = set()
    for name, widget, default, _hint in entry["fields"]:
        choices = _choices(widget)
        if not choices and widget not in ("entry", "multiline"):
            yield f"{name}: no widget {widget}"
        if choices and default not in choices:
            yield f"{name}: the default is no choice"
        if len(set(choices)) < len(choices):
            yield f"{name}: a choice is there twice"
        offered.update(choices)
    for typed, text in entry.get("values", {}).items():
        # A value that isn't offered can only be left out, as 0 days from old projects.
        if text and typed not in offered:
            yield f"nobody can choose {typed}"


@pytest.mark.parametrize("kind", ENTRIES)
def test_the_fields_and_the_script_of_an_entry_fit_together(kind):
    found = {
        key: list(_mistakes(entry, CATEGORIES[kind]))
        for key, entry in ENTRIES[kind].items()
    }
    assert {key: mistakes for key, mistakes in found.items() if mistakes} == {}


@pytest.mark.parametrize("kind", ENTRIES)
def test_the_defaults_make_complete_script(kind):
    written = {key: written_entry(key, entry) for key, entry in ENTRIES[kind].items()}
    unfinished = {
        key: script
        for key, script in written.items()
        if unmatched_brace(script)
        or re.search(r"=\s*(=|\}|$)", mask_strings(script), re.M)
    }
    assert unfinished == {}


@pytest.mark.parametrize("kind", ENTRIES)
def test_whatever_is_typed_or_chosen_reaches_the_script(kind):
    lost = []
    for key, entry in ENTRIES[kind].items():
        for name, widget, _default, _hint in entry["fields"]:
            choices = _choices(widget)
            scripts = {
                written_entry(key, entry, {name: value})
                for value in choices or ["typed_here"]
            }
            if len(scripts) < len(choices) or (
                not choices and "typed_here" not in scripts.pop()
            ):
                lost.append((key, name))
    assert lost == []


@pytest.mark.parametrize("kind", ["effects", "triggers"])
def test_the_game_knows_every_statement(kind):
    text = _NAMES_FILE.read_text(encoding="utf-8")
    documented = set(text.partition(f"{kind}:\n")[2].partition("\n\n")[0].split())
    unknown = {}
    for key, entry in ENTRIES[kind].items():
        if entry["cat"].startswith("MD"):
            continue  # in the scripts of Millennium Dawn
        # The documentation has ``democratic > 0.5`` as ``ideology_support_trigger``.
        filled_in = {default for _name, _widget, default, _hint in entry["fields"]}
        names = {
            key if name in filled_in else name.lower()
            for name in _statement_names(written_entry(key, entry))
        }
        # Millennium Dawn counts its parties again when their popularity changes.
        if not names or names - documented - {"recalculate_party"}:
            unknown[key] = names
    assert unknown == {}


def test_no_modifier_name_misses_a_part():
    # ``production_speed__factor`` needs the name of a building in it.
    whole = re.compile(r"[a-z0-9]+(_[a-z0-9]+)*")
    assert [key for key in MODIFIER_DEFS if not whole.fullmatch(key)] == []
    assert {entry["cat"] for entry in MODIFIER_DEFS.values()} == set(MODIFIER_CATS)
