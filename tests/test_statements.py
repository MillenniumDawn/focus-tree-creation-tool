"""Writing an entry of the effect and trigger lists as script."""

import pytest
from builders import written_entry

from hoi4cm.data import TRIGGER_DEFS
from hoi4cm.script.statements import _unwrap, write_statement


def _entry(*fields, **extra):
    """An entry with the ``fields``, each given as ``name:default:widget``."""
    parts = [(*field.split(":"), "", "")[:3] for field in fields]
    return extra | {
        "fields": [
            (name, widget or "entry", default, "") for name, default, widget in parts
        ]
    }


@pytest.mark.parametrize(
    ("fields", "values", "script"),
    [
        ([], {}, "do_it = yes"),
        (["amount:5"], {}, "do_it = 5"),
        (["amount:5"], {"amount": " 7 "}, "do_it = 7"),
        (["amount"], {"amount": "> 0.5"}, "do_it > 0.5"),
        (["name"], {"name": "Two Words"}, 'do_it = "Two Words"'),
        (["name"], {"name": '"Quoted already"'}, 'do_it = "Quoted already"'),
        (["name"], {"name": '"Quoted"'}, 'do_it = "Quoted"'),
        (["target"], {"target": "{ FROM }"}, "do_it = { FROM }"),
        (["a:1", "b:2"], {"b": "< 3"}, "do_it = {\n\ta = 1\n\tb < 3\n}"),
        (["a:1", "b:2"], {"a": ""}, "do_it = { b = 2 }"),
        (["a:1", "b:2"], {"a": "", "b": ""}, "do_it = { }"),
        (
            ["body::multiline"],
            {"body": "x = 1\ny = 2"},
            "do_it = {\n\tx = 1\n\ty = 2\n}",
        ),
        (
            ["limit::multiline"],
            {"limit": "tag = GER"},
            "do_it = {\n\tlimit = { tag = GER }\n}",
        ),
    ],
)
def test_an_entry_without_a_script_follows_its_fields(fields, values, script):
    assert written_entry("do_it", _entry(*fields), values) == script


@pytest.mark.parametrize(
    ("script", "values", "expected"),
    [
        ("set = { <a> = <b> }", {}, "set = { 1 = 2 }"),
        ('set = { x_<a>_y = "<b>" }', {}, 'set = { x_1_y = "2" }'),
        ('set = { x_<a>_y = "<b>" }', {"b": '"text"'}, 'set = { x_1_y = "text" }'),
        (
            "set = { on = yes in = { id = <a> } to = <b> }",
            {"a": ""},
            "set = {\n\ton = yes\n\tto = 2\n}",
        ),
        (
            "set = { on = yes in = { id = <a> } to = <b> }",
            {"a": "", "b": ""},
            "set = { on = yes }",
        ),
        ("one = <a> two = { id = <b> }", {}, "one = 1\ntwo = { id = 2 }"),
        ("one = <a> two = { id = <b> }", {"a": ""}, "two = { id = 2 }"),
        (
            "one = { <a> two = <b> }",
            {"a": "x = 1\ny = 2"},
            "one = {\n\tx = 1\n\ty = 2\n\ttwo = 2\n}",
        ),
        ("one = { <a> <b> }", {"a": "", "b": ""}, "one = { }"),
        ("<a> = { id = <b> }", {"a": ""}, ""),
        ("one = <a>.<b>", {"a": ""}, "one = .2"),
    ],
)
def test_a_script_shows_where_the_values_go(script, values, expected):
    entry = _entry("a:1", "b:2", script=script)
    assert written_entry("anything", entry, values) == expected


def test_a_choice_can_stand_for_script():
    entry = _entry(
        "who:Everyone:dropdown:Everyone,Nobody",
        script="limit = { <who> }",
        values={"Everyone": "always = yes", "Nobody": "always = no"},
    )
    assert (
        write_statement("x", entry, {"who": "Everyone"}) == "limit = { always = yes }"
    )
    assert write_statement("x", entry, {"who": "Nobody"}) == "limit = { always = no }"
    # A value from an older project that is no choice any more
    assert write_statement("x", entry, {"who": "tag = GER"}) == "limit = { tag = GER }"


def test_typed_script_keeps_its_comments_quotes_and_inner_indentation():
    typed = """
        # what the player sees
        text = "it's { open"
        if = {
            limit = { tag = GER }
        }
    """
    assert write_statement("x", _entry("body::multiline"), {"body": typed}) == (
        "x = {\n"
        "\t# what the player sees\n"
        '\ttext = "it\'s { open"\n'
        "\tif = {\n"
        "\t    limit = { tag = GER }\n"
        "\t}\n"
        "}"
    )


@pytest.mark.parametrize(
    ("typed", "inside"),
    [
        ("{ x = 1 }", "x = 1"),
        ("{\n\tx = 1\n\ty = { z = 2 }\n}", "x = 1\ny = { z = 2 }"),
        ("x = 'text'", 'x = "text"'),
        ("x = 1 # 'text' isn't text", "x = 1 # 'text' isn't text"),
    ],
)
def test_typed_script_can_have_braces_around_it_and_single_quotes(typed, inside):
    entry = _entry("a::multiline", "b", script="block = { <a> end = <b> }")
    written = write_statement("x", entry, {"a": typed, "b": "yes"})
    lines = [*inside.split("\n"), "end = yes"]
    assert written == "\n".join(["block = {", *(f"\t{line}" for line in lines), "}"])


def test_a_comment_after_typed_script_does_not_swallow_the_brace():
    entry = _entry("limit::multiline")
    written = write_statement("x", entry, {"limit": "tag = GER # only Germany"})
    assert written == "x = {\n\tlimit = {\n\t\ttag = GER # only Germany\n\t}\n}"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            '{ text = "} [ #" # ] }\n nested = { value = yes } }',
            ' text = "} [ #" # ] }\n nested = { value = yes } ',
        ),
        ("[ nested = { value = yes } ]", " nested = { value = yes } "),
        ("{ # comment\r foo = yes\r }", " # comment\r foo = yes\r "),
        ("{ a = yes } { b = yes }", "{ a = yes } { b = yes }"),
        ("{ a = [ b = yes } ]", "{ a = [ b = yes } ]"),
        ("{ a = yes", "{ a = yes"),
        ("{ a = yes } # trailing comment", "{ a = yes } # trailing comment"),
    ],
)
def test_only_a_complete_matching_wrapper_is_removed(body, expected):
    assert _unwrap(body) == expected


@pytest.mark.parametrize(
    ("key", "values", "script"),
    [
        ("always", {}, "always = yes"),
        ("has_country_flag", {"flag": "my_flag"}, "has_country_flag = my_flag"),
        ("has_war_support", {"amount": "> 0.5"}, "has_war_support > 0.5"),
        ("AND", {"conditions": "always = yes"}, "AND = { always = yes }"),
    ],
)
def test_triggers_are_written_the_same_way(key, values, script):
    assert written_entry(key, TRIGGER_DEFS[key], values) == script
