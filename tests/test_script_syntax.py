import pytest

from hoi4cm.focus_tree.parse import block_to_str
from hoi4cm.mod.index import ModIndex
from hoi4cm.script import dict_to_raw
from hoi4cm.script.syntax import (
    comment_spans,
    extract_block,
    extract_named_block,
    find_blocks,
    mask_comments,
    mask_spans,
    mask_strings,
    match_brace,
    parse_block,
    parse_script,
    serialize_block,
    strip_comments,
    tokenize,
    unmatched_brace,
)


def test_mask_comments_blanks_comments_and_preserves_every_offset():
    """Issue #372 support: the mask keeps every index of the normalized
    source valid while making comment text unmatchable, so raw-block
    extraction can scan the mask and slice the comment-bearing source."""
    source = 'a = 1 # keep me }\nb # x\nc = "quoted # stays"\n'

    masked = mask_comments(source)

    # Same normalization base as strip_comments: splitlines drops the trailing
    # newline, so the mask aligns with that joined text, byte for byte.
    assert len(masked) == len("\n".join(source.splitlines()))
    assert masked == "a = 1 " + " " * 11 + "\nb " + " " * 3 + '\nc = "quoted # stays"'
    assert masked.index("c =") == source.index("c =")
    # Keys hidden inside comments cannot match on the mask.
    assert "completion_reward" not in mask_comments("# completion_reward = {\na = 1\n")


def test_comment_spans_leave_out_strings():
    source = 'a = "# b" # c "\n#\nd = "open # e\nf = 1 # g'

    comments = [source[start:end] for start, end in comment_spans(source)]

    assert comments == ['# c "', "#", "# g"]


def test_mask_spans_fills_or_removes_parts_of_a_window():
    source = "0123456789"
    spans = [(2, 4), (4, 5), (7, 8)]

    assert mask_spans(source, spans) == "01   56 89"
    assert mask_spans(source, spans, "#", 2, 9) == "###56#8"
    assert mask_spans(source, spans, "", 1, 9) == "1568"
    assert mask_spans(source, [], "#", 3, 6) == "345"


def test_mask_strings_leaves_only_the_braces_of_blocks():
    source = 'a = { "x } y" "" b = "open { z\n }'

    masked = mask_strings(source)

    assert masked == "a = { !!!!!!! !! b = !!!!!!!!!!!!"
    assert len(masked) == len(source)


def test_tokenize_ignores_comments_only_outside_quotes():
    source = 'name = "value # { quoted } text" # } ignored\nnext = yes'

    assert tokenize(source) == [
        "name",
        "=",
        "value # { quoted } text",
        "next",
        "=",
        "yes",
    ]
    assert strip_comments(source) == 'name = "value # { quoted } text" \nnext = yes'


def test_trailing_backslash_quote_does_not_swallow_closing_quote():
    source = 'focus = { icon = "gfx\\interface\\" cost = 5 }\nnext = yes'

    assert tokenize(source) == [
        "focus",
        "=",
        "{",
        "icon",
        "=",
        "gfx\\interface\\",
        "cost",
        "=",
        "5",
        "}",
        "next",
        "=",
        "yes",
    ]
    assert strip_comments(source) == source

    open_index = source.index("{")
    close_index = match_brace(source, open_index)
    assert source[close_index:] == "}\nnext = yes"

    blocks = find_blocks(source)
    assert [name for name, _, _ in blocks] == ["focus"]
    assert blocks[0][2] == 'focus = { icon = "gfx\\interface\\" cost = 5 }'


def test_unterminated_quote_runs_to_the_end_of_its_own_line():
    """A missing closing quote must not leak into the following line.

    ``strip_comments`` works a line at a time, so an unterminated string
    protects the rest of *its* line from comment stripping and nothing more.
    """
    source = 'a = "open # not a comment\nb = yes # a comment\nc = "x"'

    assert strip_comments(source) == 'a = "open # not a comment\nb = yes \nc = "x"'
    # tokenize has no line concept, so there the string runs to the next quote
    # and the last quote opens an unterminated (empty) one.
    assert tokenize(source) == [
        "a",
        "=",
        "open # not a comment\nb = yes # a comment\nc = ",
        "x",
        "",
    ]


def test_comment_only_line_survives_as_an_empty_line():
    """Raw-block dedenting counts lines, so a stripped comment leaves one."""
    source = "focus = {\n\t# note\n\tid = a\n}"

    assert strip_comments(source) == "focus = {\n\t\n\tid = a\n}"


def test_strip_comments_normalizes_every_line_break_form():
    # CRLF and a lone CR both collapse to "\n", and a trailing line break is
    # dropped — long-standing splitlines()/join() behavior the raw-block
    # dedenting downstream is written against.
    assert strip_comments("a # x\r\nb # y\rc # z\n") == "a \nb \nc "
    assert strip_comments("a # x\n") == "a "
    assert strip_comments("a # x") == "a "


def test_tokenize_handles_empty_and_unterminated_quoted_values():
    assert tokenize('a = "" b = "') == ["a", "=", "", "b", "=", ""]
    assert tokenize("# only a comment") == []
    assert tokenize("") == []


def test_nested_braces_inside_strings_do_not_shift_brace_matching():
    source = 'outer = { inner = "{{{" deeper = { x = "}}}" } }'

    open_index = source.index("{")
    assert match_brace(source, open_index) == len(source) - 1
    blocks = find_blocks(source)
    assert [name for name, _, _ in blocks] == ["outer"]
    assert extract_named_block(source, "deeper") == ' x = "}}}" '


def test_match_brace_honors_exclusive_end_bound():
    source = "{ nested = { value = yes } }"
    nested_open = source.index("{", 1)
    nested_close = source.index("}", nested_open)
    outer_close = source.rindex("}")

    assert match_brace(source, nested_open, nested_close + 1) == nested_close
    assert match_brace(source, 0, nested_close + 1) == nested_close + 1
    assert match_brace(source, 0) == outer_close


def test_match_and_extract_block_ignore_braces_in_strings_and_comments():
    source = '{ text = "}" # }\n nested = { value = "{" } } trailing'

    close_index = match_brace(source, 0)

    assert source[close_index:] == "} trailing"
    assert extract_block(source) == (source[1:close_index], close_index)


def test_extract_unbalanced_block_preserves_tolerant_remainder():
    assert extract_block("{ value = yes") == (" value = yes", 12)
    assert match_brace("{ value = yes", 0) == 13


REWARD = """\
	completion_reward = {
		if = {
			limit = { has_war = no }
			add_political_power = 100
		}
		log = "done"
	}

	ai_will_do = { base = 1
		modifier = { factor = 0 } }
"""


@pytest.mark.parametrize(
    "source",
    [
        "",
        "always = yes",
        REWARD,
        REWARD.replace("done", "a } or a { in a text"),
        REWARD.replace("= 100", '= 100 # one } too many, and a quote"'),
        "always = yes # no line follows this }",
        'text = "over two\nlines }"',
    ],
)
def test_matched_braces_are_not_reported(source):
    assert unmatched_brace(source) == ""


@pytest.mark.parametrize(
    ("written", "typed", "line"),
    [
        # a brace is missing
        ("has_war = no }", "has_war = no", "limit = { has_war = no"),
        ("limit = {", "limit =", "limit = has_war = no }"),
        ("if = {", "if =", "if ="),
        ("\t\t}\n", "", "if = {"),
        ('"done"\n\t}\n', '"done"\n', "completion_reward = {"),
        ("factor = 0 } }", "factor = 0 }", "ai_will_do = { base = 1"),
        # one is too many
        ("has_war = no }", "has_war = no } }", "limit = { has_war = no } }"),
        ("limit = {", "limit = { {", "limit = { { has_war = no }"),
        ("= 100", "= 100 }", "add_political_power = 100 }"),
        ("= 100", "= 100 {", "add_political_power = 100 {"),
        ("\t\t}\n", "\t\t}\n\t\t}\n", "add_political_power = 100 } }"),
        ("factor = 0 } }", "factor = 0 } } }", "modifier = { factor = 0 } } }"),
        # a quote is missing
        ('"done"', '"done', 'log = "done'),
        ('"done"', 'done"', 'log = done"'),
    ],
)
def test_the_line_of_an_unmatched_brace_or_quote_is_found(written, typed, line):
    assert REWARD.count(written) == 1

    assert unmatched_brace(REWARD.replace(written, typed)) == line


@pytest.mark.parametrize(
    ("source", "line"),
    [
        ("{", "{"),
        ("}", "}"),
        ('"', '"'),
        ("a = { b = c\nd = {\ne = f\n}", "a = { b = c"),
        ("a = b } c = {", "a = b } c = {"),
        ("\n\n\ta = {\n\n\t\tb = {\n\n\t}\n", "b = {"),
        ("a = b\n\t}", "a = b }"),
        ("a = {\n\tb = {", "b = {"),
        ("a =\n\n\tb = c\n}", "a ="),
        ("a =\n\tb = c\n# not this }\n}", "a ="),
    ],
)
def test_an_unmatched_brace_is_found_without_a_tidy_layout(source, line):
    assert unmatched_brace(source) == line


def test_parse_script_preserves_duplicate_keys_and_bare_values():
    parsed = parse_script(
        'item = first item = { nested = yes } values = { one "two words" }'
    )

    assert parsed == {
        "item": ["first", {"nested": "yes"}],
        "values": {"_values": ["one", "two words"]},
    }


def test_parse_block_tolerates_missing_value():
    assert parse_block(["{", "good", "=", "yes", "broken", "="], 0) == (
        {"good": "yes"},
        7,
    )


def test_find_blocks_preserves_raw_source_and_skips_false_blocks():
    source = (
        "# fake = { nope = yes }\n"
        'first = { text = "} # not a comment" nested = { x = 1 } }\n\n'
        "second = { y = 2 }"
    )

    blocks = find_blocks(source)

    assert [name for name, _, _ in blocks] == ["first", "second"]
    assert blocks[0][2] == (
        '\nfirst = { text = "} # not a comment" nested = { x = 1 } }'
    )
    assert blocks[1][2] == "\n\nsecond = { y = 2 }"
    assert extract_named_block(source, "nested") == " x = 1 "
    assert extract_named_block("notnested = { x = 1 }", "nested") is None


def test_recursive_serializer_supports_bare_values_and_duplicate_keys():
    parsed = {
        "item": ["first", {"enabled": True}],
        "values": {"_values": ["one", "two words"]},
    }

    assert serialize_block(parsed, indent="", include_bare_values=True) == (
        "item = first\n"
        "item = {\n\tenabled = yes\n}\n"
        'values = {\n\tone\n\t"two words"\n}'
    )


def test_compatibility_consumers_share_parser_and_serializer_semantics():
    source = 'root = { value = one value = two text = "# { }" }'

    assert ModIndex._parse_text(source) == parse_script(source)

    value = {"enabled": True, "nested": {"item": ["a", "b"]}}
    assert dict_to_raw(value) == serialize_block(value)
    assert block_to_str(value) == serialize_block(
        value, indent="\t", strip_strings=True
    )
