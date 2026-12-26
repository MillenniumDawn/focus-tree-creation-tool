"""Localisation keys are read with or without indentation (#583)."""

import pytest

from hoi4cm.script.loc_lines import first_words, loc_key, loc_keys


@pytest.mark.parametrize("indent", ["", " ", "\t", "    "])
@pytest.mark.parametrize("version", [":", ":0", ":12", ""])
def test_a_key_is_read_with_any_indentation_and_version(indent, version):
    assert loc_key(f'{indent}TAG_tt{version} "v"') == "TAG_tt"


def test_an_event_key_can_hold_spaces():
    assert loc_key('my event.1.t:0 "Title"') == "my event.1.t"


@pytest.mark.parametrize(
    "line",
    ["", "l_english:", " # A comment", '#TAG_old:0 "Commented out"', ' # "quoted"'],
)
def test_a_line_without_a_definition_has_no_key(line):
    assert loc_key(line) is None


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_keys_are_collected_line_by_line(newline):
    text = newline.join(
        [
            "l_english:",
            'TST_a:0 "First"',
            "",
            ' TST_b: "Says \\"hi\\"" # not "a key"',
            "##########Focuses - TST##########",
            '#TST_old: "Old"',
            '\tTST_c:1 "Third"',
        ]
    )
    assert loc_keys(text) == {"TST_a", "TST_b", "TST_c"}


@pytest.mark.parametrize(
    "line",
    [
        'TST_a: "Text"',
        '\tTST_a:0 "Text"',
        '  TST_a "Text"',
        'TST_a:"Text"',
        'TST_a"Text"',
        'my event.1.t:0 "Text"',
        'odd:key:1 "Text"',
        ':odd: "Text"',
        'TST#1: "Text"',
    ],
)
def test_a_line_starts_with_the_first_word_of_its_key(line):
    (word,) = first_words(line)
    assert first_words(loc_key(line) or "") == [word]


def test_first_words_leave_out_comments_and_blank_lines():
    text = 'l_english:\r\n # TST_a: "No"\r\n\r\n \r\n TST_b: "Two words"\r\n'
    assert first_words(text) == ["l_english", "TST_b"]
