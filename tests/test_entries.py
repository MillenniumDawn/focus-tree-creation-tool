"""Search in the lists of effects, triggers and modifiers."""

import pytest

from hoi4cm.data import (
    EFFECT_CATS,
    EFFECT_DEFS,
    MODIFIER_DEFS,
    matching_entries,
    modifier_entries,
    unknown_fields,
)

ENTRIES = {
    "set_country_flag": {"label": "Set Country Flag", "cat": "Flags"},
    "has_war": {"label": "Is At War", "cat": "War"},
    "add_ideas": {"label": "Add National Spirit", "cat": "Politics"},
    "country_event": {"label": "Fire Event", "cat": "Events"},
}


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("", list(ENTRIES)),
        ("spirit", ["add_ideas"]),
        ("NATIONAL add", ["add_ideas"]),
        ("events", ["country_event"]),
        ("has at", ["has_war"]),
        ("add event", []),
        ("country", ["country_event", "set_country_flag"]),
        ("country e", ["country_event", "set_country_flag"]),
    ],
)
def test_a_search_needs_every_word_and_starts_with_the_best_names(query, found):
    cats = [entry["cat"] for entry in ENTRIES.values()]
    assert matching_entries(ENTRIES, query, cats) == found


def test_a_search_stays_in_the_categories():
    assert matching_entries(ENTRIES, "", ["War", "Politics"]) == [
        "has_war",
        "add_ideas",
    ]
    assert matching_entries(ENTRIES, "flag", ["War", "Politics"]) == []
    for category in EFFECT_CATS:
        found = matching_entries(EFFECT_DEFS, "", [category])
        assert found
        assert {EFFECT_DEFS[name]["cat"] for name in found} == {category}


def test_fields_of_an_older_version_are_found():
    saved = {"state": "1", "tag": "GER", "empty": " ", "_id": 4}
    assert unknown_fields({"fields": [("state", "entry", "1", "")]}, saved) == [
        "tag = GER"
    ]
    assert unknown_fields({}, {"value": "yes"}) == ["value = yes"]


def test_a_modifier_starts_with_the_example_of_its_hint():
    entries = modifier_entries()

    assert list(entries) == list(MODIFIER_DEFS)
    # The factor is a percentage, so 1 would double the political power.
    for name, value in (("political_power_factor", "0.05"), ("army_org", "5")):
        (field,) = entries[name]["fields"]
        assert field == ("value", "entry", value, f"float (e.g. {value})")
    (field,) = entries["disable_strategic_redeployment"]["fields"]
    assert field[1:3] == ("dropdown:yes,no", "yes")


def test_every_modifier_has_a_value_to_start_with():
    for name, entry in modifier_entries().items():
        _name, widget, value, _hint = entry["fields"][0]
        assert widget.startswith("dropdown:") or float(value) != 0, name
