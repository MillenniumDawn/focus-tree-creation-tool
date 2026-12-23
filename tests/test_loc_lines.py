"""Localisation keys are read with or without indentation (#583)."""

import pytest

from hoi4cm.script.loc_lines import loc_key, loc_keys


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
