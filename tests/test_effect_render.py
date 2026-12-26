import pytest

from hoi4cm.data import EFFECT_DEFS
from hoi4cm.script.effects import render_effect, upgrade_effect
from hoi4cm.script.syntax import match_brace, parse_script


@pytest.mark.parametrize(
    ("effect_type", "expected"),
    [
        (
            "every_state",
            {"type": "infrastructure", "level": "1", "instant_build": "yes"},
        ),
        (
            "random_list",
            {"10": {"add_political_power": "100"}, "25": {"add_stability": "0.05"}},
        ),
        ("while_loop_effect", {"var": "my_var", "value": "1"}),
    ],
)
def test_scope_defaults_preserve_nested_content(effect_type, expected):
    fields = {field[0]: field[2] for field in EFFECT_DEFS[effect_type]["fields"]}
    rendered = render_effect({"type": effect_type, "fields": fields})
    assert match_brace(rendered, rendered.index("{")) == len(rendered) - 1
    body = parse_script(rendered)[effect_type]
    if effect_type == "every_state":
        assert body["limit"] == {"is_controlled_by": "ROOT"}
        assert body["add_building_construction"] == expected
    elif effect_type == "random_list":
        assert body == expected
    else:
        assert body["limit"]["check_variable"]["var"] == "my_var"
        assert body["add_to_variable"] == expected


def test_if_limit_preserves_nested_blocks():
    rendered = render_effect(
        {
            "type": "if",
            "fields": {"limit": "NOT = { tag = GER }", "effect": "foo = yes"},
        }
    )
    assert match_brace(rendered, rendered.index("{")) == len(rendered) - 1
    assert parse_script(rendered)["if"] == {
        "limit": {"NOT": {"tag": "GER"}},
        "foo": "yes",
    }


def test_scope_quotes_preserve_apostrophes_and_normalize_legacy_strings():
    rendered = render_effect(
        {
            "type": "if",
            "fields": {"effect": "{ a = '}'\n b = \"owner's {\" # don't }\n }"},
        }
    )
    assert 'a = "}"' in rendered
    assert "b = \"owner's {\" # don't }" in rendered
    assert match_brace(rendered, rendered.index("{")) == len(rendered) - 1
    assert parse_script(rendered)["if"] == {"a": "}", "b": "owner's {"}


def test_scope_wrapper_with_carriage_return_comments():
    rendered = render_effect(
        {"type": "if", "fields": {"effect": "{ # comment\r foo = yes\r }"}}
    )
    assert parse_script(rendered)["if"] == {"foo": "yes"}


def test_scope_preserves_multiline_double_quoted_content():
    rendered = render_effect(
        {"type": "if", "fields": {"effect": "{ text = \"first\n' } '\nlast\" }"}}
    )
    assert 'text = "first\n' in rendered
    assert "' } '" in rendered
    assert 'last"' in rendered
    assert match_brace(rendered, rendered.index("{")) == len(rendered) - 1


def test_an_older_project_gets_no_example_for_a_field_it_does_not_have():
    # It had a country in ``tag``, and must not give away the state of the example.
    rendered = render_effect({"type": "set_state_owner", "fields": {"tag": "GER"}})
    assert rendered == '\t\t\tset_state_owner = ""'
    rendered = render_effect(
        {"type": "add_resource", "fields": {"type": "oil", "amount": "8"}}
    )
    assert parse_script(rendered) == {"add_resource": {"type": "oil", "amount": "8"}}


@pytest.mark.parametrize(
    ("kind", "fields", "script"),
    [
        ("set_state_owner", {"tag": "GER"}, "set_state_owner_to = GER"),
        ("set_state_controller", {"tag": "GER"}, "set_state_controller_to = GER"),
        (
            "set_province_controller",
            {"province": "42", "tag": "GER"},
            "GER = { set_province_controller = 42 }",
        ),
        # The other forms are the ones of today.
        ("set_state_owner", {"state": "1", "tag": "GER"}, "set_state_owner = 1"),
        ("set_state_owner_to", {"tag": "GER"}, "set_state_owner_to = GER"),
        ("set_province_controller", {"province": "42"}, "set_province_controller = 42"),
    ],
)
def test_an_upgraded_effect_keeps_the_country(kind, fields, script):
    effect = upgrade_effect({"type": kind, "fields": fields})
    assert render_effect(effect).split() == script.split()


def test_raw_effect_preserves_lines_with_completion_reward_indent():
    effect = {
        "type": "_raw_block",
        "fields": {"raw": "if = {\n\tlimit = { always = yes }\n\teffect = yes\n}"},
    }

    assert render_effect(effect) == (
        "\t\t\tif = {\n"
        "\t\t\t\tlimit = { always = yes }\n"
        "\t\t\t\teffect = yes\n"
        "\t\t\t}"
    )


@pytest.mark.parametrize(
    ("fields", "script"),
    [
        ({}, "custom_unknown = yes"),
        ({"value": "5", "_note": "unused"}, "custom_unknown = 5"),
        ({"raw": "{ a = 5 }"}, "custom_unknown = { a = 5 }"),
    ],
)
def test_unknown_effect_with_one_value_or_none(fields, script):
    effect = {"type": "custom_unknown", "fields": fields}
    assert render_effect(effect) == f"\t\t\t{script}"


def test_unknown_effect_uses_generic_fallback():
    effect = {"type": "custom_unknown", "fields": {"target": "ENG", "value": 2}}

    assert render_effect(effect) == (
        "\t\t\tcustom_unknown = {\n"
        "\t\t\t\ttarget = ENG\n"
        "\t\t\t\tvalue = 2\n"
        "\t\t\t}"
    )
