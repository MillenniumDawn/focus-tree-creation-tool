"""Splitting events script into tokens."""

import pytest

from hoi4cm.script.events import event_tokens


def test_comments_are_left_out_and_strings_stay_whole():
    source = 'a = { # b = {\n\tc = "d # } e"\n}\n# last'
    assert event_tokens(source) == ["a", "=", "{", "c", "=", '"d # } e"', "}"]


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize(
    "line",
    [
        'a = "',
        'a = "b',
        'a = { b = "c }',
        "a = {",
        "a = { } }",
        'a = } b = "c',
        "} a = {",
    ],
)
def test_the_line_with_an_unmatched_brace_or_quote_is_named(line, newline):
    with pytest.raises(ValueError) as error:
        event_tokens(f"# }} first{newline}{line}{newline}")
    assert str(error.value) == f"this line has an unmatched brace or quote:\n{line}"


def test_an_empty_string_is_complete():
    assert event_tokens('a = ""') == ["a", "=", '""']
