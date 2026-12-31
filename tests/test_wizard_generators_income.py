"""Headless tests for the additional-income wizard's spirit snippet."""

import pytest

from hoi4cm.wizards._generators import (
    build_income_output,
    build_income_spirit_snippet,
    income_tooltip,
)


def test_income_preview_shows_money_inserts_and_only_the_requested_spirit():
    state = dict(
        idea_id="TAG_trade",
        country_tag="TAG",
        variable_name="trade_rate",
        amount="0.05",
        tooltip_key="trade_tt",
        tooltip_text='Trade "bonus"',
        formula_type="gdp_pct",
        mode="wire_only",
    )
    assert build_income_output(state) == (
        "# 00_money_system.txt: calculate_additional_income_rate\n"
        "\tif = {\n"
        "\t\tlimit = { has_idea = TAG_trade }\n"
        "\t\tset_variable = { trade_rate = gdp_total }\n"
        "\t\tmultiply_variable = { trade_rate = 0.05 }\n"
        "\t\tadd_to_variable = { additional_income_rate = trade_rate }\n"
        "\t}\n\n"
        "# money_scripted_localization.txt\n"
        "defined_text = {\n"
        "\tname = additional_income_summary_TAG_trade\n"
        "\ttext = {\n"
        "\t\ttrigger = { has_idea = TAG_trade }\n"
        '\t\tlocalization_key = "trade_tt"\n'
        "\t}\n}\n\n"
        "# ADDITIONAL_INCOME_REVENUES_TOOLTIP\n"
        "[additional_income_summary_TAG_trade]\n"
        ' trade_tt: "Trade \\"bonus\\"\\n"\n'
    )
    state.update(
        formula_type="fixed",
        mode="also_spirit",
        tooltip_text="",
        spirit_name="Trade",
        spirit_desc="Bonus",
    )
    output = build_income_output(state)
    assert "set_variable = { trade_rate = 0.05 }" in output
    assert "multiply_variable" not in output
    assert ' trade_tt: "$$[?trade_rate|+3] from §Y$TAG_trade$§!\\n"\n' in output
    assert "# common/ideas\n\tTAG_trade = {" in output
    assert '# TAG_trade_desc: "Bonus"' in output


@pytest.mark.parametrize(
    ("typed", "text"),
    [
        ("", "$$[?trade_rate|+3] from §Y$TAG_trade$§!\n"),
        ("Free trade", "Free trade\n"),
        # as the localisation files have it
        ("Free trade\\n", "Free trade\n"),
        ("Free\\ntrade \\n", "Free\ntrade\n"),
    ],
)
def test_the_text_of_an_income_ends_with_a_line_break(typed, text):
    state = {"idea_id": "TAG_trade", "variable_name": "trade_rate"}
    assert income_tooltip(state | {"tooltip_text": typed}) == text


def test_build_income_spirit_snippet_minimal():
    out = build_income_spirit_snippet(
        idea_id="TAG_idea",
        country_tag="TAG",
        tooltip_key="tag_money_tt",
    )
    assert "TAG_idea = {" in out
    assert "name = TAG_idea" in out
    assert "allowed_civil_war = { always = yes }" in out
    assert "picture = TAG_idea" in out
    assert "NOT = { original_tag = TAG }" in out
    assert "custom_modifier_tooltip = tag_money_tt" in out


def test_build_income_spirit_snippet_emits_loc_hints():
    out = build_income_spirit_snippet(
        idea_id="TAG_idea",
        country_tag="TAG",
        tooltip_key="tag_money_tt",
        spirit_name="My Spirit",
        spirit_desc="My description.",
    )
    assert '# TAG_idea: "My Spirit"' in out
    assert '# TAG_idea_desc: "My description."' in out
    # Save writes the text of the income.
    assert "# tag_money_tt" not in out


def test_build_income_spirit_snippet_escapes_quotes_in_loc_hints():
    out = build_income_spirit_snippet(
        idea_id="TAG_idea",
        country_tag="TAG",
        tooltip_key="tag_money_tt",
        spirit_name='My "Spirit"',
        spirit_desc='Say "hi".',
    )
    assert '# TAG_idea: "My \\"Spirit\\""' in out
    assert '# TAG_idea_desc: "Say \\"hi\\"."' in out
