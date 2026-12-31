"""The checks of Add Income, and the places in the money files that it looks for."""

from __future__ import annotations

import pytest

from hoi4cm.wizards._income import (
    has_income,
    income_doubts,
    income_effect,
    income_problems,
    tooltip_with,
    with_placeholders,
)

STATE = {
    "idea_id": "UKR_grain_deal",
    "country_tag": "UKR",
    "variable_name": "UKR_other_income",
    "amount": "0.05",
    "tooltip_key": "UKR_grain_deal_TT",
    "mode": "wire_only",
}


def test_every_empty_field_is_named_at_once():
    empty = dict.fromkeys(STATE, "")
    fields = "Idea / Spirit ID, Variable Name, Amount / Multiplier, Tooltip Key"
    assert income_problems(empty | {"mode": "wire_only"}) == [
        f"Please fill in: {fields}"
    ]
    # Only the code of the spirit has the tag.
    assert income_problems(STATE | {"country_tag": "", "mode": "also_spirit"}) == [
        "Please fill in: Country Tag"
    ]
    assert income_problems(STATE | {"country_tag": ""}) == []


@pytest.mark.parametrize(
    ("field", "values"),
    [
        ("idea_id", ["UKR grain deal", "UKR_grain{", 'UKR"', "UKR:0", "#UKR", "a=b"]),
        ("tooltip_key", ["UKR grain TT", "UKR_TT:0", '"UKR_TT"']),
        ("variable_name", ["UKR other income", "3rd_income", "0.05", "UKR=1", "$x"]),
        (
            "amount",
            ["abc def", "0,05", "5%", "$5", ".5", "1.2.3", "-", "{ value = 1 }"],
        ),
    ],
)
def test_a_value_that_breaks_the_script_is_refused(field, values):
    for value in values:
        (problem,) = income_problems(STATE | {field: value})
        assert f": {value}\n" in problem


@pytest.mark.parametrize("tag", ["UK", "UKRA", "3KR", "U R"])
def test_the_code_of_a_spirit_needs_a_country_tag(tag):
    state = STATE | {"country_tag": tag}
    assert income_problems(state) == []
    (problem,) = income_problems(state | {"mode": "also_spirit"})
    assert problem.startswith(f"Country Tag: {tag}\n")


@pytest.mark.parametrize(
    "amount",
    ["0.05", "-0.3", "2", "1.", "gdp_total", "@base_income_rate", "FROM.debt"]
    + ["global.price", "modifier@tax_gain_multiplier", "debt^0", "debt?0"],
)
def test_numbers_and_variables_are_amounts(amount):
    assert income_problems(STATE | {"amount": amount}) == []


def test_a_spirit_or_a_variable_that_the_mod_does_not_have_is_doubted():
    known = {"idea_ids": ["UKR_grain_deal"], "variables": {"UKR_farm_income"}}
    assert income_doubts(STATE, **known) == []

    (doubt,) = income_doubts(STATE | {"idea_id": "UKR_grain"}, **known)
    assert "'UKR_grain'" in doubt
    # The user is about to add that spirit.
    new = STATE | {"idea_id": "UKR_grain", "mode": "also_spirit"}
    assert income_doubts(new, **known) == []

    (doubt,) = income_doubts(STATE | {"amount": "abc"}, **known)
    assert "'abc'" in doubt
    # Nobody types one of these by mistake.
    for amount in ("UKR_farm_income", "FROM.debt", "@rate", "debt^0", "-0.05"):
        assert income_doubts(STATE | {"amount": amount}, **known) == []


def test_the_preview_names_the_fields_that_are_empty():
    state = STATE | {"idea_id": "", "country_tag": "", "amount": ""}
    assert with_placeholders(state) == STATE | {
        "idea_id": "<Idea / Spirit ID>",
        "country_tag": "",
        "amount": "<Amount / Multiplier>",
    }
    shown = with_placeholders(state | {"mode": "also_spirit"})
    assert shown["country_tag"] == "<Country Tag>"


def test_the_effect_ends_at_its_own_brace():
    script = (
        "# calculate_additional_income_rate = { adds up the incomes }\n"
        "weekly = {\n\tcalculate_additional_income_rate = yes\n}\n"
        "calculate_additional_income_rate = {\n"
        "\t# not here: }\n"
        '\tlog = "} nor here"\n'
        "\tif = { limit = { has_idea = A } }\n"
        "}\n"
        "after = { }\n"
    )
    span = income_effect(script)
    assert span is not None
    assert script[slice(*span)].startswith("\n\t# not here")
    assert script[span[1] :] == "}\nafter = { }\n"

    assert income_effect("calculate_additional_income_rate = yes\n") is None
    assert income_effect("calculate_additional_income_rate = {\n\tif = {\n}\n") is None


def _income(limit: str, rest: str = "") -> str:
    return (
        f"if = {{\n\tlimit = {{ {limit} }}\n"
        "\tadd_to_variable = { additional_income_rate = gain }\n"
        f"{rest}}}\n"
    )


def test_an_income_is_found_by_the_whole_names():
    effect = _income("has_idea = UKR_grain_deal_2")
    assert has_income(effect, "UKR_grain_deal_2", "gain")
    assert not has_income(effect, "UKR_grain_deal", "gain")
    assert not has_income(effect, "UKR_grain_deal_2", "gai")


@pytest.mark.parametrize(
    ("effect", "found"),
    [
        (_income("has_idea = other has_idea = A"), True),
        (_income("OR = { has_idea = other has_idea = A }"), True),
        (f"else_if = {{ limit = {{ tag = UKR }} {_income('has_idea = A')} }}", True),
        (f"if = {{ limit = {{ has_idea = A }} {_income('tag = UKR')} }}", True),
        ("if = { limit = { has_idea = A } set_variable = { gain = 0.1 } }", True),
        # The income is of the countries without the idea.
        (_income("NOT = { has_idea = A }"), False),
        (_income("OR = { tag = UKR NOT = { has_idea = A } }"), False),
        (_income("tag = UKR", "\tif = { limit = { has_idea = A } }\n"), False),
        # The idea has another income, and another idea has this one.
        (
            _income("has_idea = other")
            + "if = { limit = { has_idea = A } set_variable = { b = 1 } }\n",
            False,
        ),
        (f"# {_income('has_idea = A')}".replace("\n", "\n# "), False),
        ("", False),
    ],
)
def test_an_income_belongs_to_the_idea_in_its_own_limit(effect, found):
    assert has_income(effect, "A", "gain") is found


NEW = "[additional_income_summary_NEW]"
OLD = "\\n[additional_income_summary_OLD]"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("", NEW),
        ("Income:\\n[a_line][b_line]", f"Income:\\n[a_line][b_line]{NEW}"),
        ("Income:\\n", f"Income:\\n{NEW}"),
        ("Income:", f"Income:\\n{NEW}"),
        # A number, not an entry with a line break at its end.
        ("[a_line]Sum: [?sum|+3]", f"[a_line]Sum: [?sum|+3]\\n{NEW}"),
        # The texts of incomes from older versions have no line break at their end.
        (f"[a_line]{OLD}", f"[a_line]{NEW}{OLD}"),
        (f"[a_line]{OLD}{OLD}", f"[a_line]{NEW}{OLD}{OLD}"),
        (f"[a_line]\\n{OLD}", f"[a_line]\\n{NEW}{OLD}"),
        (f"Income:{OLD}", f"Income:{OLD}{NEW}"),
    ],
)
def test_a_new_entry_adds_no_empty_line_to_the_tooltip(before, after):
    assert tooltip_with(before, NEW) == after
