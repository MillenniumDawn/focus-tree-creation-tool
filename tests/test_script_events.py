"""Splitting events script into tokens, and finding the events in it."""

import pytest

from hoi4cm.script.events import EventIndex, event_tokens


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


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_of_several_definitions_the_most_similar_one_is_found(newline):
    short = "country_event = {\n\tid = a.1\n}"
    long = "country_event = {\n\tid = a.1\n\thidden = yes\n}"
    source = f"{long}\n{short}\n".replace("\n", newline)
    index = EventIndex(source)
    for text in (long, short):
        span = index.find("a.1", text)
        assert span and source[slice(*span)] == text.replace("\n", newline)
    assert index.find("a.2", long) is None


def test_lines_that_others_added_do_not_lead_to_another_definition():
    mine = "country_event = {\n\tid = a.1\n\ttitle = a.1.t\n\tmajor = yes\n}"
    other = "country_event = {\n\tid = a.1\n\ttitle = a.9.t\n}"
    added = "".join(f"\toption = {{ name = a.1.{end} }}\n" for end in "abcdef")
    grown = f"{mine[:-1]}{added}}}"
    span = EventIndex(f"{other}\n{grown}\n").find("a.1", mine)
    assert span == (len(other) + 1, len(other) + 1 + len(grown))
