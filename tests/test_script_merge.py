"""An edit changes only the statements it touches."""

from __future__ import annotations

import pytest

from hoi4cm.script.merge import is_mergeable, merge_block, merge_statements

WRITTEN = """dec = {
	# why it costs this
	cost = 50 # cheap
	is_good = no
	war_with_on_remove = AAA
	war_with_on_remove = BBB
	ai_will_do = { base = 1 }

	# footer
}"""
OLD = """dec = {
	cost = 50
	war_with_on_remove = AAA
	ai_will_do = {
		base = 1
	}
	log = x
}"""


@pytest.mark.parametrize(
    ("old", "new", "written", "expected"),
    [
        ("cost = 50", "cost = 75", "cost = 50 # cheap", "cost = 75 # cheap"),
        ("log = x", "log = y", "\n\t# footer", "\n\tlog = y\n\t# footer"),
        ("	cost = 50\n", "", "	cost = 50 # cheap\n", " # cheap\n"),
        (
            "	log = x\n",
            "	log = x\n	fire = yes\n",
            "	cost = 50 # cheap\n",
            "	cost = 50 # cheap\n",
        ),
    ],
)
def test_one_change_leaves_the_rest(old, new, written, expected):
    merged = merge_block(WRITTEN, OLD, OLD.replace(old, new))
    assert merged is not None
    if "fire" in new:
        assert "\tfire = yes" in merged
        merged = merged.replace("\tfire = yes\n", "")
        assert merged == WRITTEN
    elif new.startswith("log"):
        assert "\tlog = y" in merged
        assert "is_good = no" in merged
        assert "# footer" in merged
    elif new:
        assert merged == WRITTEN.replace(written, expected)
    else:
        assert "cost = 50" not in merged
        assert "# why it costs this" in merged
        assert "# cheap" in merged


def test_no_change_gives_the_text_back():
    assert merge_block(WRITTEN, OLD, OLD.replace("\t", "    ")) == WRITTEN


def test_a_new_name_renames_the_block():
    merged = merge_block(WRITTEN, OLD, OLD.replace("dec =", "other ="))
    assert merged == WRITTEN.replace("dec =", "other =")


def test_the_space_before_a_block_stays_as_written():
    written = "dec=\n\t# why\n{ cost = 50 }"
    old = "dec = { cost = 50 }"
    merged = merge_block(written, old, old.replace("50", "75"))
    assert merged == written.replace("50", "75")


def test_a_replaced_block_takes_the_new_text():
    merged = merge_block(WRITTEN, OLD, OLD.replace("base = 1", "base = 9"))
    assert merged is not None
    assert "ai_will_do = {\n\t\tbase = 9\n\t}\n\n\t# footer" in merged


def test_an_added_statement_goes_below_a_comment_on_the_same_line():
    merged = merge_statements(
        "a = 1 # one\nc = 3", "a = 1\nc = 3", "a = 1\nb = 2\nc = 3"
    )
    assert merged == "a = 1 # one\nb = 2\nc = 3"


def test_repeated_keys_change_one_at_a_time():
    written = "option = { a = 1 x = y }\noption = { a = 2 }\noption = { a = 3 }"
    old = "option = { a = 1 }\noption = { a = 2 }\noption = { a = 3 }"
    new = "option = { a = 5 }\noption = { a = 3 }\noption = { a = 4 }"
    merged = merge_statements(written, old, new, nested=("option",))
    assert merged is not None
    assert "x = y" in merged
    assert merged.count("option") == 3
    assert "a = 2" not in merged


OPTION = "option = { name = a ai_chance = { base = 1 modifier = { factor = 0 } } }"


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        # Everything in the option is rendered, so it can move to several lines.
        ("option = { name = a }", "option = {\n\tname = a\n\tgold = 5\n}"),
        # It holds AI modifiers that aren't rendered, so it is only added to.
        (OPTION, OPTION.replace("name = a", "name = a\n\tgold = 5")),
    ],
)
def test_a_one_line_block_is_laid_out_anew_only_when_nothing_gets_lost(
    written, expected
):
    old = "option = {\n\tname = a\n}"
    if "ai_chance" in written:
        old = "option = {\n\tname = a\n\tai_chance = { base = 1 }\n}"
    new = old.replace("name = a", "name = a\n\tgold = 5")
    nested = ("option", "ai_chance")
    assert merge_statements(written, old, new, nested=nested) == expected


def test_a_block_that_is_not_rendered_keeps_its_contents_when_it_gets_a_value():
    written = "time = {\n\tmodifier = { factor = 2 }\n}"
    merged = merge_statements(written, "", "time = {\n\tdays = 5\n}", nested=["time"])
    assert merged == "time = {\n\tdays = 5\n\tmodifier = { factor = 2 }\n}"


@pytest.mark.parametrize(
    "written",
    [
        "title = { text = my.t trigger = { tag = AAA } }",
        "title = { text = my.t trigger = { tag = AAA } }\ntitle = { text = my.other }",
        "title = my.t\ntitle = { text = my.other }",
    ],
)
def test_a_value_shown_without_its_block_changes_inside_it(written):
    merged = merge_statements(written, "title = my.t", "title = new.t")
    assert merged == written.replace("my.t ", "new.t ").replace("= my.t\n", "= new.t\n")


def test_braces_and_quotes_in_comments_and_strings_are_not_structure():
    written = 'a = "x } y" # it\'s { "odd\nb = { c = d }'
    assert merge_statements(written, "b = 1", "b = 1") == written


@pytest.mark.parametrize("text", ["a = {", "a = }", "a =", "= 1"])
def test_text_that_does_not_parse_is_refused(text):
    assert merge_statements(text, "a = 1", "a = 2") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (WRITTEN, True),
        ("a = { }", True),
        ("a = 1", False),
        ("a = { b = 1", False),
        ("a = { b = 1 } c = 2", False),
        ("a = { = 1 }", False),
        ("", False),
    ],
)
def test_only_one_whole_block_is_mergeable(text, expected):
    assert is_mergeable(text) is expected
    assert (merge_block(text, OLD, OLD) is not None) is expected
