"""Splitting events script into tokens."""

import pytest

from hoi4cm.script.events import event_tokens


def test_comments_are_left_out_and_strings_stay_whole():
    source = 'a = { # b = {\n\tc = "d # } e"\n}\n# last'
    assert event_tokens(source) == ["a", "=", "{", "c", "=", '"d # } e"', "}"]


@pytest.mark.parametrize("source", ['a = "', 'a = "b', 'a = { b = "c }'])
def test_a_string_without_its_closing_quote_is_refused(source):
    with pytest.raises(ValueError, match="unterminated quoted string"):
        event_tokens(source)


@pytest.mark.parametrize("source", ["a = {", "a = { } }", 'a = } b = "c'])
def test_unbalanced_braces_are_refused(source):
    with pytest.raises(ValueError, match="unbalanced braces"):
        event_tokens(source)


def test_an_empty_string_is_complete():
    assert event_tokens('a = ""') == ["a", "=", '""']
