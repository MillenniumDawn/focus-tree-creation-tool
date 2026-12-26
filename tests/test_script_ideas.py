"""Ideas files list the same spirits whether blocks repeat or not."""

import pytest

from hoi4cm.mod.index import ModIndex
from hoi4cm.script.ideas import iter_idea_blocks
from hoi4cm.script.syntax import parse_script

SINGLE = "ideas = { country = { A = { cost = 1 } B = { cost = 2 } } }"
REPEATED_IDEAS = (
    "ideas = { country = { A = { cost = 1 } } }\n"
    "ideas = { country = { B = { cost = 2 } } }"
)
REPEATED_SLOT = (
    "ideas = { country = { A = { cost = 1 } } country = { B = { cost = 2 } } }"
)


@pytest.mark.parametrize("source", [SINGLE, REPEATED_IDEAS, REPEATED_SLOT])
def test_repeated_ideas_and_slot_blocks_match_a_single_block(source):
    parsed = parse_script(source)

    assert list(iter_idea_blocks(parsed)) == [
        ("country", "A", {"cost": "1"}),
        ("country", "B", {"cost": "2"}),
    ]
    assert ModIndex._extract_ideas(source) == ["A", "B"]


def test_different_slots_in_repeated_ideas_blocks_keep_their_slot():
    parsed = parse_script(
        "ideas = { country = { A = {} } }\nideas = { hidden = { B = {} } }"
    )

    assert list(iter_idea_blocks(parsed)) == [("country", "A", {}), ("hidden", "B", {})]


@pytest.mark.parametrize(
    "source",
    [
        "",
        "ideas = yes",
        "ideas = { country = yes }",
        "ideas = { country = { law = yes use_list_view = yes } }",
        "other = { country = { A = {} } }",
    ],
)
def test_sources_without_idea_blocks_list_nothing(source):
    parsed = parse_script(source)

    assert list(iter_idea_blocks(parsed)) == []
    assert ModIndex._extract_ideas(source) == []
