"""An edit changes only the statements it touches."""

from __future__ import annotations

import re

import pytest

from hoi4cm.script.merge import (
    is_mergeable,
    merge_block,
    merge_statements,
    merge_versions,
    renamed_blocks,
)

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


def test_an_added_value_is_not_commented_out():
    merged = merge_block("a = { b = 1 # one\n}", "a = { b = 1 }", "a = { b = 1 c = 2 }")
    assert merged == "a = { b = 1 # one\nc = 2\n}"


@pytest.mark.parametrize(
    "new",
    [
        "{d = 4 a = 1 b = 2 c = 3}",
        "{b = 2 c = 3 a = 1}",
        "{c = 3 a = 1 b = 2}",
        "{d = 4}",
    ],
)
def test_a_block_may_have_no_space_after_its_brace(new):
    written = "x = {a = 1 b = 2 c = 3}"
    merged = merge_block(written, written, f"x = {new}")
    assert merged == f"x = {new}".replace("{", "{ ")


@pytest.mark.parametrize(
    ("written", "new", "expected"),
    [
        (
            "# Mine\n\nz = { a = 1 }\n",
            "\n\nb = { }",
            "# Mine\n\nz = { a = 1 }\nb = { }\n",
        ),
        ("z = { a = 1 }\n# end\n", "\nb = { }", "z = { a = 1 }\n# end\nb = { }\n"),
        ("z = { a = 1 }", "b = { }", "z = { a = 1 }\n\nb = { }"),
        ("", "b = { }", "b = { }"),
    ],
)
def test_a_block_with_none_before_it_goes_to_the_end_of_the_file(
    written, new, expected
):
    assert merge_statements(written, "", new) == expected


def test_a_removed_statement_leaves_its_comments():
    written = "a = {\n\t# above\n\tb = 1 # same line\n\tc = 2\n}"
    merged = merge_block(written, "a = { b = 1 c = 2 }", "a = { c = 2 }")
    assert merged == "a = {\n\t# above\n\t# same line\n\tc = 2\n}"


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("a = {\n\t# note\n\tb = 1 c = 2\n}", "a = {\n\t# note\n\tc = 2\n}"),
        ("a = {\n\tc = 2\n\t# note\n\tb = 1 }", "a = {\n\tc = 2\n\t# note\n\t}"),
    ],
)
def test_what_follows_a_removed_statement_does_not_become_a_comment(written, expected):
    old, new = "a = { b = 1 c = 2 }", "a = { c = 2 }"
    assert merge_block(written, old, new) == expected


def test_a_file_does_not_start_with_the_space_after_a_removed_block():
    written = "a = { }\n\nb = { }\n"
    assert merge_statements(written, written, "b = { }\n") == "b = { }\n"
    assert merge_statements(written, written, "\n\nc = 1\n") == "c = 1\n"
    assert merge_statements("\n" + written, written, "b = { }\n") == "\n\nb = { }\n"


@pytest.mark.parametrize("above", ["", "# first\n"])
def test_a_first_block_that_moves_down_starts_a_new_line(above):
    first, others = "a = { x = 1 }", "b = { y = 2 }\n\nc = { z = 3 }"
    written, moved = f"{first}\n\n{others}", f"{others}\n\n{first}"
    merged = merge_versions(above + written, written, moved)
    assert merged == f"{others}\n\n{above}{first}"


def test_repeated_keys_change_one_at_a_time():
    written = "option = { a = 1 x = y }\noption = { a = 2 }\noption = { a = 3 }"
    old = "option = { a = 1 }\noption = { a = 2 }\noption = { a = 3 }"
    new = "option = { a = 5 }\noption = { a = 3 }\noption = { a = 4 }"
    merged = merge_statements(written, old, new, nested=("option",))
    assert merged is not None
    assert "x = y" in merged
    assert merged.count("option") == 3
    assert "a = 2" not in merged


EFFECTS = """option = { # note
	# above
	index = 1 # first
	change = yes
	index = 2
	change = yes
	hidden = yes
	add = 0.1 # last
}"""
# What the wizard shows of it.
SHOWN = EFFECTS.replace("\thidden = yes\n", "").replace(" # note", "")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # The first of two lines that are the same.
        ("\tchange = yes\n\tindex = 2", "\tindex = 2"),
        ("\tchange = yes\n\tindex = 2", "\tchange = no\n\tindex = 2"),
        ("\tindex = 2", "\tindex = 3\n\tchange = yes\n\tindex = 2"),
        # A line in another place.
        ("\tchange = yes\n\tindex = 2\n", "\tindex = 2\n\tchange = yes\n"),
        (
            "\t# above\n\tindex = 1 # first\n\tchange = yes\n",
            "\tchange = yes\n\t# above\n\tindex = 1 # first\n",
        ),
        # Comments.
        ("\tindex = 2", "\t# new\n\t# newer\n\tindex = 2"),
        ("index = 2", "index = 2 # second"),
        ("\tindex = 2", "\t# index = 2"),
        ("\t# above\n", ""),
        (" # first", ""),
        (" # first", " # one"),
        ("\tindex = 1 # first\n", ""),
        ("\tindex = 2", "\tadd = 5 # five\n\t# two\n\tindex = 2"),
        ("# last\n", "# last\n\t# end\n"),
    ],
)
def test_an_edit_arrives_as_the_wizard_shows_it(old, new):
    assert old in SHOWN
    merged = merge_block(EFFECTS, SHOWN, SHOWN.replace(old, new, 1))
    assert merged == EFFECTS.replace(old, new, 1)


def test_a_comment_shown_in_another_place_is_not_added_again():
    old = EFFECTS.replace("{ # note", "{\n\t# note")
    merged = merge_block(EFFECTS, old, old.replace("# note", "# note\n\tnew = 1"))
    assert merged == EFFECTS.replace("# note", "# note\n\tnew = 1")


@pytest.mark.parametrize(
    "shown",
    [
        "x = {\n\t# A here\n\t# and there\n\n\t# More\n\ta = 1 # for A\n\t# A ends\n}",
        # The wizard has them all at the end.
        "x = {\n\ta = 1 # for A\n\t# A here\n\t# and there\n\t# More\n\t# A ends\n}",
    ],
)
def test_an_edited_comment_stays_in_its_place(shown):
    written = (
        "x = {\n\t# A here\n\t# and there\n\n\t# More\n\ta = 1 # for A\n\t# A ends\n}"
    )
    merged = merge_block(written, shown, shown.replace("A", "B"))
    assert merged == written.replace("A", "B")


@pytest.mark.parametrize(
    "new",
    [
        "# New\n# Top\na = 1\n# Same\n# Below\nb = 1\n",
        "# Same\n# Top\na = 1\n# New\n# Below\nb = 1\n",
        "# Top\n# Same\na = 1\n# Below\n# Same\nb = 1\n",
    ],
)
def test_the_right_one_of_two_equal_comments_is_edited(new):
    written = "# Same\n# Top\na = 1\n# Same\n# Below\nb = 1\n"
    assert merge_statements(written, written, new) == new


def test_an_edited_comment_goes_to_its_statement_when_it_is_written_more_often():
    written = "# Same\nhidden = 1\n# Same\nb = 1\n"
    merged = merge_statements(written, "# Same\nb = 1\n", "# New\nb = 1\n")
    assert merged == "hidden = 1\n# Same\n# New\nb = 1\n"


def test_a_comment_added_a_second_time_is_there_twice():
    merged = merge_block(EFFECTS, SHOWN, SHOWN.replace("\tadd", "\t# above\n\tadd"))
    assert merged is not None
    assert merged.count("# above") == 2


def test_a_comment_goes_to_the_next_line_when_its_own_is_not_written():
    old = SHOWN.replace("\tindex = 2", "\tlog = x\n\tindex = 2")
    merged = merge_block(EFFECTS, old, old.replace("\tlog", "\t# new\n\tlog"))
    assert merged == EFFECTS.replace("\tindex = 2", "\t# new\n\tindex = 2")


@pytest.mark.parametrize(
    ("new", "expected"),
    [
        ("a = { b = 1 # one\n c = 2 }", "a = { b = 1 # one\nc = 2 }"),
        ("a = { b = 1\n# one\nc = 2 }", "a = { b = 1\n# one\n c = 2 }"),
        ("a = { b = 1 c = 2 # two\n}", "a = { b = 1 c = 2 # two\n}"),
        ("a = { b = 1 c = 2 d = 3 # three\n}", "a = { b = 1 c = 2 d = 3 # three\n}"),
    ],
)
def test_a_new_comment_in_a_one_line_block_ends_its_line(new, expected):
    written = "a = { b = 1 c = 2 }"
    assert merge_block(written, written, new) == expected


@pytest.mark.parametrize(
    ("written", "old", "new", "expected"),
    [
        (
            "b = 1 b = 2 c = 1",
            "b = 1 c = 1",
            "b = 1 x = 5 c = 1",
            "b = 1 x = 5 b = 2 c = 1",
        ),
        ("b = 1 b = 2 b = 3 c = 1", "b = 1 b = 2", "b = 5", "b = 5 c = 1"),
        ("b = 1 c = 1", "b = 1 b = 2", "b = 1 b = 2 b = 3", "b = 1 b = 2 b = 3 c = 1"),
    ],
)
def test_lines_shown_more_or_less_often_than_written(written, old, new, expected):
    assert merge_statements(written, old, new) == expected


def test_options_with_new_names_keep_what_is_not_shown():
    written = "".join(
        f"option = {{ name = {name} ai = {{ base = 1 only = {name} }} }}\n"
        for name in "abc"
    )
    old = "".join(
        f"option = {{ name = {name} ai = {{ base = 1 }} }}\n" for name in "abc"
    )
    new = old.replace("name = ", "name = new_").replace("base = 1", "base = 5")
    merged = merge_statements(written, old, new, nested=("option", "ai"))
    expected = written.replace("name = ", "name = new_").replace("base = 1", "base = 5")
    assert merged == expected


def test_a_new_option_does_not_get_what_a_deleted_one_had():
    written = "".join(
        f"option = {{ name = {name} x = {name} ai = {{ base = 1 only = {name} }} }}\n"
        for name in "ab"
    )
    old = re.sub(" only = .", "", written)
    first, second = old.splitlines(keepends=True)
    third = "option = { name = c ai = { base = 1 } }\n"
    merged = merge_statements(written, old, second + third, nested=("option", "ai"))
    assert merged == written.splitlines(keepends=True)[1] + third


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
        "title = { text = my.t other = my.t2 }",
    ],
)
def test_a_value_shown_without_its_block_changes_inside_it(written):
    merged = merge_statements(written, "title = my.t", "title = new.t")
    assert merged == written.replace("my.t ", "new.t ").replace("= my.t\n", "= new.t\n")


def test_a_backslash_in_a_new_value_stays():
    merged = merge_statements('a = { b = "c" }', 'a = "c"', r'a = "\1"')
    assert merged == r'a = { b = "\1" }'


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


LOADED = """event = {
	id = 1
	option = {
		name = a
		gold = 1
	}
	option = {
		name = b
		gold = 2
	}
}

other = { x = 1 }
"""


def _merged(theirs, ours, loaded=LOADED):
    """``loaded`` with both changes, each a list of ``(old, new)`` to replace."""
    current, edited = loaded, loaded
    for old, new in theirs:
        assert old in current
        current = current.replace(old, new)
    for old, new in ours:
        assert old in edited
        edited = edited.replace(old, new)
    return merge_versions(current, loaded, edited)


@pytest.mark.parametrize(
    "theirs",
    [
        [("id = 1", "id = 1 # first\n\tpicture = p")],
        [("gold = 1", "gold = 1\n\t\tarmy = 5")],
        [("name = a", "name = a_new")],
        [("other = { x = 1 }", "# note\nother = { x = 2 y = 3 }\nthird = { z = 1 }")],
        [("other = { x = 1 }\n", "")],
        # An option before, between or after the edited one.
        [("id = 1", "id = 1\n\toption = { name = c gold = 2 }")],
        [
            (
                "\toption = {\n\t\tname = b",
                "\toption = { name = c }\n\toption = {\n\t\tname = b",
            )
        ],
        [("gold = 2\n\t}", "gold = 2\n\t}\n\toption = { name = c gold = 2 }")],
        # The other option is gone.
        [("\toption = {\n\t\tname = a\n\t\tgold = 1\n\t}\n", "")],
        # A second block with the same name.
        [("other =", "event = { hidden = yes }\n\nother =")],
        [("event = {\n\tid", "event = { hidden = yes }\n\nevent = {\n\tid")],
    ],
)
def test_an_edit_goes_into_a_version_someone_else_has_changed(theirs):
    merged = _merged(theirs, [("gold = 2", "gold = 9")])
    current = _merged(theirs, [])
    assert current != LOADED
    before, _, after = current.rpartition("name = b\n\t\tgold = 2")
    assert merged == f"{before}name = b\n\t\tgold = 9{after}"


def test_an_edit_gets_the_layout_it_has_in_the_wizard():
    layout = "# much\n\n\t\tgold = 2\n\n\t\tarmy = 1\n\n"
    theirs = [("id = 1", "id = 2"), ("{ x = 1 }", "{ x = 3 }")]
    merged = _merged(theirs, [("gold = 2\n", layout)])
    assert merged == _merged(theirs, []).replace("gold = 2\n", layout)


def test_a_one_line_block_does_not_get_back_what_others_removed():
    loaded = "a = { x = 1 y = 2 z = 3 }"
    edited = "a = {\n\tx = 1\n\ty = 2\n\tz = 3\n\tw = 4\n}"
    merged = merge_versions(loaded.replace(" z = 3", ""), loaded, edited)
    assert merged == "a = { x = 1 y = 2\n\tw = 4 }"


def test_an_edit_wins_where_both_changed_one_value():
    assert _merged([("gold = 2", "gold = 5")], [("gold = 2", "gold = 9")]) == (
        LOADED.replace("gold = 2", "gold = 9")
    )


def test_a_value_that_others_made_a_block_of_changes_only_where_it_is_clear():
    clear = "rank = { base = 1 factor = 2 }"
    assert merge_versions(clear, "rank = 1", "rank = 5") == clear.replace("1", "5")
    unclear = "rank = { base = 1 modifier = { factor = 1 } }"
    assert merge_versions(unclear, "rank = 1", "rank = 5") == "rank = 5"


def test_a_block_keeps_the_name_that_others_gave_it():
    merged = _merged([("event =", "news =")], [("gold = 2", "gold = 9")])
    assert merged == LOADED.replace("event =", "news =").replace("gold = 2", "gold = 9")


def test_an_edit_puts_back_a_block_that_is_gone():
    option = "\toption = {\n\t\tname = b\n\t\tgold = 2\n\t}\n"
    merged = _merged([(option, "")], [("gold = 2", "gold = 9")])
    assert merged == LOADED.replace("gold = 2", "gold = 9")


@pytest.mark.parametrize(
    ("theirs", "ours", "expected"),
    [
        # Both added a value, or the same block with a value each.
        ("cost = 5", "cost = 7", "cost = 7"),
        ("new = { a = 1 }", "new = { b = 2 }", "new = { b = 2 a = 1 }"),
        ("new = {\n\ta = 1\n}", "new = { a = 1 }", "new = {\n\ta = 1\n}"),
        # Two blocks that have only the key in common.
        (
            "option = { name = c x = 1 }",
            "option = { name = d x = 1 }",
            "option = { name = d x = 1 }\noption = { name = c x = 1 }",
        ),
        (
            "option = { name = c x = 1 }\noption = { name = d x = 1 }",
            "option = { name = d x = 1 }",
            "option = { name = c x = 1 }\noption = { name = d x = 1 }",
        ),
        # Several lines with one key are not the same line with another value.
        ("add = 1\nadd = 2", "add = 3", "add = 3\nadd = 1\nadd = 2"),
        ("add = 1", "add = 3\nadd = 4", "add = 3\nadd = 4\nadd = 1"),
        ("add = 1\nadd = 2", "add = 2\nadd = 3", "add = 1\nadd = 2\nadd = 3"),
    ],
)
def test_what_both_added_is_there_once(theirs, ours, expected):
    merged = merge_versions(f"id = 1\n{theirs}\n", "id = 1\n", f"id = 1\n{ours}\n")
    assert merged == f"id = 1\n{expected}\n"


@pytest.mark.parametrize(
    ("theirs", "ours", "is_same"),
    [
        ("add = 1", "add = 2", False),
        ("add = 1", "add = 1", True),
        ("mod = { x = 1 a = 1 }", "mod = { x = 1 b = 2 }", False),
        ("mod = { x = 1 y = 2 a = 1 }", "mod = { x = 1 y = 2 a = 3 }", True),
        ("mod = { name = m a = 1 }", "mod = { name = m b = 1 c = 1 d = 1 }", True),
        ("mod = { x = 1 }", "mod = { x = 1 y = 2 z = 3 }", False),
    ],
)
def test_a_list_gets_what_both_added(theirs, ours, is_same):
    loaded = "add = 0\nmod = { x = 0 }\n"
    merged = merge_versions(f"{loaded}{theirs}\n", loaded, f"{loaded}{ours}\n")
    assert merged is not None
    if is_same:
        assert merged.count("\n") == 3
    else:
        assert merged == f"{loaded}{ours}\n{theirs}\n"


OPTION_B = """	option = {{
		name = ukr.1.b
		log = "[GetDateText]: [This.GetName]: ukr.1.b executed"
{}		ai_chance = {{ base = {} }}
	}}
"""


@pytest.mark.parametrize(
    ("theirs", "ours", "is_same"),
    [
        ("add_stability = 0.1", "add_war_support = 0.1", False),
        ("add_stability = 0.1", "", False),
        ("", "", True),
        ("a = 1 b = 1 c = 1", "a = 1 b = 1 d = 1", True),
        ("a = 1 b = 1 c = 1", "a = 1 e = 1 d = 1", False),
    ],
)
def test_two_new_options_with_one_name_both_stay(theirs, ours, is_same):
    event = "country_event = {{\n\tid = ukr.1\n{}}}\n"
    theirs, ours = (
        OPTION_B.format(f"\t\t{effects}\n" if effects else "", chance)
        for effects, chance in ((theirs, 1), (ours, 5 if is_same else 1))
    )
    merged = merge_versions(event.format(theirs), event.format(""), event.format(ours))
    assert merged is not None
    if is_same:
        assert merged.count("option = {") == 1
        assert "ai_chance = { base = 5 }" in merged
    else:
        assert merged == event.format(ours + theirs)


def test_the_first_ones_of_a_list_are_kept_from_both_sides():
    theirs, ours = (f"prerequisite = {{ focus = {name} }}\n" for name in "AB")
    loaded = "id = 1\n"
    merged = merge_versions(loaded + theirs, loaded, loaded + ours)
    assert merged == loaded + ours + theirs


EFFECT = "dec = {{\n\tcomplete_effect = {{\n\t\tlog = x\n{}\t}}\n}}\n"


@pytest.mark.parametrize(
    ("theirs", "ours"),
    [
        ("set_country_flag = THEIRS", "set_country_flag = OURS"),
        ("country_event = { id = theirs.1 }", "country_event = { id = ours.1 }"),
        (
            "if = { limit = { tag = GER } add_stability = 1 }",
            "if = { limit = { tag = SOV } add_war_support = 1 }",
        ),
    ],
)
def test_effects_that_both_added_are_all_there(theirs, ours):
    current, edited = (EFFECT.format(f"\t\t{line}\n") for line in (theirs, ours))
    both = EFFECT.format(f"\t\t{ours}\n\t\t{theirs}\n")
    assert merge_versions(current, EFFECT.format(""), edited) == both
    # Without a loaded version, one can be an edit of the other.
    merged = merge_versions(current, "", edited)
    assert merged is not None
    assert merged.count(ours.split(" =", maxsplit=1)[0]) == 1


def test_an_edited_comment_that_others_removed_comes_back():
    loaded = "# Top\n# Old\na = 1\nb = 1\n"
    edited = loaded.replace("Old", "New")
    current = "# Top\na = 2\nb = 1\n"
    assert merge_versions(current, loaded, edited) == edited.replace("a = 1", "a = 2")
    # They have made the same edit.
    assert merge_versions(edited, loaded, edited) == edited


def test_a_condition_that_both_added_is_there_once():
    script = "if = {{ limit = {{ tag = GER {} }} add_stability = 1 }}\n"
    current, edited = (EFFECT.format(script.format(x)) for x in ("a = 1", "b = 1"))
    merged = merge_versions(current, EFFECT.format(script.format("")), edited)
    assert merged is not None
    assert "limit = { tag = GER b = 1 a = 1 }" in merged


def test_comments_from_both_are_kept():
    merged = _merged(
        [
            ("id = 1", "id = 1 # first"),
            ("\toption = {\n\t\tname = b", "\t# B\n\toption = {\n\t\tname = b"),
            ("name = a", "name = a # both"),
        ],
        [
            ("gold = 1", "# gold = 1\n\t\tarmy = 1"),
            ("gold = 2", "gold = 2 # two"),
            ("name = a", "name = a # both"),
        ],
    )
    expected = LOADED.replace("id = 1", "id = 1 # first")
    expected = expected.replace("name = a", "name = a # both")
    expected = expected.replace("gold = 1", "# gold = 1\n\t\tarmy = 1")
    expected = expected.replace("gold = 2", "gold = 2 # two")
    assert merged == expected.replace(
        "\toption = {\n\t\tname = b", "\t# B\n\toption = {\n\t\tname = b"
    )


def test_the_right_one_of_several_similar_blocks_changes():
    block = "modifier = {{ add = 1 value < {} }}\n"
    loaded = "".join(block.format(value) for value in (30, 0, -10, -20))
    current = loaded.replace("add = 1 value < -10", "value < -10")
    edited = loaded.replace("add = 1 value < 30", "value < 30").replace(
        "< 0", "< 0 x = 1"
    )
    assert merge_versions(current, loaded, edited) == (
        current.replace("add = 1 value < 30", "value < 30").replace("< 0", "< 0 x = 1")
    )


def test_an_edit_finds_its_block_after_others_have_reordered_them():
    block = "if = {{ limit = {{ tag = {} }} add = {} }}\n"
    ger, sov, fra = (block.format(tag, 1) for tag in ("GER", "SOV", "FRA"))
    edited = "log = x\n" + block.format("GER", 9) + sov
    merged = merge_versions(f"{ger}log = x\n{fra}", f"log = x\n{ger}{sov}", edited)
    assert merged == block.format("GER", 9) + f"log = x\n{fra}"


def test_a_deleted_line_is_not_taken_for_one_that_others_added():
    loaded = "power = 50\nidea = a\n"
    current = "idea = a\npower = 50\nidea = b\n"
    assert merge_versions(current, loaded, "power = 75\n") == "power = 75\nidea = b\n"


def test_options_that_swap_their_effects_keep_what_others_added():
    first, second = (" ".join(f"{key}{n} = 1" for n in range(9)) for key in "xy")
    loaded = f"option = {{ name = a {first} }}\noption = {{ name = b {second} }}\n"
    current = loaded.replace("name = a", "name = a cost = 5")
    edited = f"option = {{ name = a {second} }}\noption = {{ name = b {first} }}\n"
    merged = merge_versions(current, loaded, edited)
    assert merged == edited.replace(second, f"{second} cost = 5")


def test_a_copied_block_does_not_get_what_others_added():
    loaded = "option = { name = a gold = 1 army = 1 }\n"
    copy = loaded.replace("army = 1", "army = 3")
    edited = loaded.replace("gold = 1", "gold = 2")
    current = loaded.replace("army = 1", "army = 1 cost = 5")
    merged = merge_versions(current, loaded, edited + copy)
    assert merged == edited.replace("army = 1", "army = 1 cost = 5") + copy


def test_a_renamed_block_keeps_what_others_changed_in_it():
    merged = _merged(
        [("id = 1", "id = 1 # first"), ("gold = 1", "gold = 5")],
        [("event =", "news ="), ("gold = 2", "gold = 9")],
    )
    assert merged == LOADED.replace("event =", "news =").replace(
        "id = 1", "id = 1 # first"
    ).replace("gold = 1", "gold = 5").replace("gold = 2", "gold = 9")


@pytest.mark.parametrize(
    ("new", "expected"),
    [
        ("a = 1 b = 1 c = 1 d = 2", "a = 1 note = 5 b = 1 c = 1 d = 2"),
        # Only half of it is the same, or of the longer one.
        ("a = 1 b = 1 c = 2 d = 2", "a = 1 b = 1 c = 2 d = 2"),
        ("a = 1 b = 1 c = 1 x = 1 y = 1 z = 1", "a = 1 b = 1 c = 1 x = 1 y = 1 z = 1"),
    ],
)
def test_another_block_in_the_place_of_one_is_not_a_new_name(new, expected):
    loaded = "old = { a = 1 b = 1 c = 1 d = 1 }\n"
    current = loaded.replace("a = 1", "a = 1 note = 5")
    merged = merge_versions(current, loaded, f"new = {{ {new} }}\n")
    assert merged == f"new = {{ {expected} }}\n"


def test_a_block_that_moved_and_changed_keeps_what_others_added():
    loaded = "first = 1\nold = { a = 1 b = 1 }\nmiddle = 1\n"
    current = loaded.replace("a = 1", "a = 1 note = 5")
    moved = "first = 1\nmiddle = 1\nold = { a = 2 b = 2 }\n"
    expected = moved.replace("a = 2", "a = 2 note = 5")
    assert merge_versions(current, loaded, moved) == expected
    # A copy is another block, even when it's the one that is the most alike.
    copy = "first = 1\ncopy = { a = 1 b = 1 }\n"
    merged = merge_versions(current, loaded, moved.replace("first = 1\n", copy))
    assert merged == expected.replace("first = 1\n", copy)


def test_a_renamed_block_is_the_one_with_the_most_in_common():
    old = {
        "A": "focus = { id = A x = 1 y = 1 cost = 5 }",
        "B": "focus = { id = B x = 2 y = 1 cost = 5 }",
    }
    new = {
        "C": "focus = { id = C x = 2 y = 1 cost = 5 }",
        "D": "focus = { id = D x = 1 y = 2 cost = 5 }",  # only half of A
        "E": "focus = { id = E x = 1 y = 1 cost = 5",
    }
    assert renamed_blocks(old, new) == {"C": "B"}


@pytest.mark.parametrize("version", range(3))
def test_a_version_that_does_not_parse_is_refused(version):
    versions = [LOADED, LOADED, LOADED.replace("gold = 2", "gold = 9")]
    versions[version] += "}"
    assert merge_versions(*versions) is None
