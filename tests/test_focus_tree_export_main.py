"""Tests for export_main_tree (tree_idx == 0)."""

import os

import pytest
from focus_tree_helpers import focus_summary, raw_block_renderer

from hoi4cm.core import read_file
from hoi4cm.focus_tree.build import build_focuses
from hoi4cm.focus_tree.export import export_focus_tree, export_main_tree
from hoi4cm.focus_tree.loc import build_loc_yml
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.models import Focus

FIX_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "focus_trees")


def _info(**overrides):
    info = {
        "tree_id": "TST_main_tree",
        "country_tag": "TST",
        "cfp_x": 20,
        "cfp_y": 300,
        "country_raw": "",
        "shared_focuses": [],
        "joint_focuses": [],
    }
    info.update(overrides)
    return info


def test_full_focus_body_matches_hand_derived_text():
    root = Focus(id=1, x=0, y=0)
    root.name = "TST_root"

    child = Focus(id=2, x=2, y=3)
    child.name = "TST_child"
    child.gfx = "GFX_goal_political_effort"
    child.text = "custom_loc_key"
    child.relative_position_id = "TST_root"
    child.offsets = [{"x": 5, "y": -2, "trigger": "original_tag = TST"}]
    child.cost = 8
    child.prereqs = [[root.id, 9999]]  # 9999 is an invalid id, must be filtered
    child.mutex = [root.id, 9999]
    child.search_filters = "FOCUS_FILTER_POLITICAL FOCUS_FILTER_MILITARY"
    child.allow_branch = "always = yes"
    child.available_cond = "has_flag = only_child"
    child.bypass_cond = "OR = {\n\thas_flag = a\n\thas_flag = b\n}"
    child.will_lead_to_war_with = "ENG"
    child.complete_tooltip = 'log = "test"'
    child.cancel_if_invalid = False
    child.continue_if_invalid = True
    child.available_if_capitulated = True
    child.effects = [
        {"type": "_raw_block", "fields": {"raw": "add_political_power = 50"}}
    ]
    child.bypass_effect = "some_effect = yes"
    child.ai_will_do_raw = "base = 10\nmodifier = {\n\tfactor = 2\n}"

    focuses = [root, child]
    lookup = {f.id: f for f in focuses}
    info = _info(shared_focuses=["OTHER_shared"], joint_focuses=["OTHER_joint"])

    text = export_main_tree(
        focuses, info, focus_lookup=lookup, effect_renderer=raw_block_renderer
    )

    expected = "\n".join(
        [
            "focus_tree = {",
            "\tid = TST_main_tree",
            "",
            "\tcountry = {",
            "\t\tbase = 0",
            "\t\tmodifier = {",
            "\t\t\tadd = 100",
            "\t\t\toriginal_tag = TST",
            "\t\t}",
            "\t}",
            "",
            "\tshared_focus = OTHER_shared",
            "\tjoint_focus = OTHER_joint",
            "",
            "\tcontinuous_focus_position = { x = 20 y = 300 }",
            "",
            "\tfocus = {",
            "\t\tid = TST_root",
            "\t\ticon = GFX_goal_generic_political_pressure",
            "\t\tx = 0",
            "\t\ty = 0",
            "\t\tcost = 10",
            "\t\tsearch_filters = { FOCUS_FILTER_POLITICAL }",
            "",
            "\t\tcompletion_reward = {",
            '\t\t\tlog = "[GetDateText]: [Root.GetName]: Focus TST_root"',
            "\t\t\t# TODO: add effects",
            "\t\t}",
            "",
            "\t\tai_will_do = {",
            "\t\t\tbase = 1",
            "\t\t}",
            "\t}",
            "",
            "\tfocus = {",
            "\t\tid = TST_child",
            "\t\ticon = GFX_goal_political_effort",
            "\t\ttext = custom_loc_key",
            "\t\tx = 2",
            "\t\ty = 3",
            "\t\trelative_position_id = TST_root",
            "\t\toffset = {",
            "\t\t\tx = 5",
            "\t\t\ty = -2",
            "\t\t\ttrigger = {",
            "\t\t\t\toriginal_tag = TST",
            "\t\t\t}",
            "\t\t}",
            "\t\tcost = 8",
            "\t\tprerequisite = { focus = TST_root }",
            "\t\tmutually_exclusive = { focus = TST_root }",
            "\t\tsearch_filters = { FOCUS_FILTER_POLITICAL FOCUS_FILTER_MILITARY }",
            "\t\tallow_branch = {",
            "\t\t\talways = yes",
            "\t\t}",
            "\t\tavailable = {",
            "\t\t\thas_flag = only_child",
            "\t\t}",
            "\t\tbypass = {",
            "\t\t\tOR = {",
            "\t\t\t\thas_flag = a",
            "\t\t\t\thas_flag = b",
            "\t\t\t}",
            "\t\t}",
            "\t\twill_lead_to_war_with = ENG",
            "\t\tcomplete_tooltip = {",
            '\t\t\tlog = "test"',
            "\t\t}",
            "\t\tcancel_if_invalid = no",
            "\t\tcontinue_if_invalid = yes",
            "\t\tavailable_if_capitulated = yes",
            "",
            "\t\tcompletion_reward = {",
            "\t\t\tadd_political_power = 50",
            "\t\t}",
            "\t\tbypass_effect = {",
            "\t\t\tsome_effect = yes",
            "\t\t}",
            "",
            "\t\tai_will_do = {",
            "\t\t\tbase = 10",
            "\t\t\tmodifier = {",
            "\t\t\t\tfactor = 2",
            "\t\t\t}",
            "\t\t}",
            "\t}",
            "",
            "}",
        ]
    )
    assert text == expected


def test_cfp_none_derives_from_focus_bounds():
    a = Focus(id=3, x=1, y=2)
    a.name = "TST_a"
    b = Focus(id=4, x=3, y=5)
    b.name = "TST_b"
    focuses = [a, b]
    lookup = {f.id: f for f in focuses}
    info = _info(cfp_x=None, cfp_y=None)
    text = export_main_tree(
        focuses, info, focus_lookup=lookup, effect_renderer=raw_block_renderer
    )
    # min(x)*100 = 100, max(y)*100 = 500
    assert "continuous_focus_position = { x = 100 y = 500 }" in text


@pytest.mark.parametrize(
    ("x", "y", "expected"),
    [(None, 1700, "x = 100 y = 1700"), (50, None, "x = 50 y = 0")],
)
def test_only_the_missing_part_of_the_continuous_position_is_computed(x, y, expected):
    focus = Focus(id=1, x=1)
    text = export_main_tree([focus], _info(cfp_x=x, cfp_y=y), focus_lookup={1: focus})
    assert f"continuous_focus_position = {{ {expected} }}" in text


def test_the_computed_continuous_position_has_no_decimals():
    focuses = [Focus(id=1, x=1.1, y=5.25), Focus(id=2, x=3, y=1)]
    info = _info(cfp_x=None, cfp_y=None)
    text = export_main_tree(focuses, info, focus_lookup={f.id: f for f in focuses})
    assert "continuous_focus_position = { x = 110 y = 525 }" in text


def test_cfp_none_and_no_focuses_defaults_to_zero():
    info = _info(cfp_x=None, cfp_y=None)
    text = export_main_tree(
        [], info, focus_lookup={}, effect_renderer=raw_block_renderer
    )
    assert "continuous_focus_position = { x = 0 y = 0 }" in text


def test_default_effect_renderer_removes_ui_callback_requirement():
    focus = Focus(id=5, x=0, y=0)
    focus.name = "TST_effect"
    focus.effects = [{"type": "add_political_power", "fields": {"amount": "25"}}]

    text = export_main_tree([focus], _info(), focus_lookup={focus.id: focus})

    assert "\t\t\tadd_political_power = 25" in text


def test_relative_position_first_match_wins_on_duplicate_names():
    first = Focus(id=6, x=1, y=1)
    first.name = "DUP"
    second = Focus(id=7, x=9, y=9)
    second.name = "DUP"
    child = Focus(id=8, x=2, y=2)
    child.name = "TST_child"
    child.relative_position_id = "DUP"

    # dict preserves insertion order; "first" must win, matching next()'s
    # first-match semantics over self.focuses.values().
    lookup = {first.id: first, second.id: second, child.id: child}
    text = export_main_tree(
        [child], _info(), focus_lookup=lookup, effect_renderer=raw_block_renderer
    )
    assert "x = 1" in text
    assert "y = 1" in text


def test_focus_id_with_quote_and_newline_is_rejected_without_renaming():
    focus = Focus(id=9, x=0, y=0)
    focus.name = 'a"\n b: c'
    with pytest.raises(ValueError, match="cannot be exported safely"):
        export_main_tree([focus], _info(), focus_lookup={focus.id: focus})
    with pytest.raises(ValueError, match="cannot be exported safely"):
        build_loc_yml(None, [focus], "TST")
    assert focus.name == 'a"\n b: c'


def _raw_effect(script):
    return [{"type": "_raw_block", "fields": {"raw": script}}]


@pytest.mark.parametrize("export", [export_main_tree, export_focus_tree])
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("allow_branch", "NOT = { has_war = yes"),
        ("available_cond", "NOT = { has_war = yes"),
        ("bypass_cond", "has_war = yes }"),
        ("cancel_cond", 'has_country_flag = "at_war'),
        ("complete_tooltip", "NOT = { has_war = yes } }"),
        ("select_effect", "NOT = { has_war = yes"),
        ("bypass_effect", "has_war = yes }"),
        ("ai_will_do_raw", "base = 1 }"),
        ("will_lead_to_war_with", "NOT = { has_war = yes"),
        ("search_filters", "FOCUS_FILTER_POLITICAL }"),
        ("effects", _raw_effect("if = { add_stability = 0.1")),
        ("offsets", [{"x": 1, "y": 1, "trigger": "has_war = yes }"}]),
    ],
)
def test_a_focus_with_an_unmatched_brace_is_not_exported(export, field, value):
    root, broken = Focus(id=1), Focus(id=2, x=1)
    broken.name = "TST_broken"
    setattr(broken, field, value)
    typed = value
    if field == "effects":
        typed = value[0]["fields"]["raw"]
    elif field == "offsets":
        typed = value[0]["trigger"]

    with pytest.raises(ValueError, match="TST_broken has an unmatched") as error:
        export([root, broken], _info(), focus_lookup={1: root, 2: broken})

    assert typed in str(error.value).splitlines()[-1]


def test_braces_in_texts_and_comments_are_exported():
    focus = Focus(id=1)
    focus.available_cond = "always = yes # } {{"
    focus.effects = [{"type": "log", "fields": {"text": "a { in a text"}}]

    text = export_main_tree([focus], _info(), focus_lookup={1: focus})

    assert "always = yes # } {{" in text
    assert 'log = "a { in a text"' in text


def test_country_raw_written_verbatim_with_nested_indent_preserved():
    root = Focus(id=10, x=0, y=0)
    root.name = "TST_root"
    country_raw = (
        "factor    =   0\nmodifier = {\n\tadd = 20\n\toriginal_tag=TST\n}\n\n\t"
    )
    info = _info(country_raw=country_raw)
    text = export_main_tree(
        [root], info, focus_lookup={root.id: root}, effect_renderer=raw_block_renderer
    )
    expected_country_block = "\n".join(
        [
            "\tcountry = {",
            "\t\tfactor    =   0",
            "\t\tmodifier = {",
            "\t\t\tadd = 20",
            "\t\t\toriginal_tag=TST",
            "\t\t}",
            "\t}",
        ]
    )
    assert expected_country_block in text
    # The default block must not appear alongside the verbatim one.
    assert "base = 0" not in text


def test_country_raw_unmatched_closer_stays_inside_country_block():
    root = Focus(id=11, x=0, y=0)
    root.name = "TST_root"
    info = _info(country_raw="factor = 0\n}\ninjected = {\n\tvalue = yes\n}\n")

    text = export_main_tree(
        [root], info, focus_lookup={root.id: root}, effect_renderer=raw_block_renderer
    )

    assert "\t\t#}" in text
    parsed = parse_focus_tree(text, "/tmp/x.txt")
    assert len(parsed.focuses_data) == 1


def test_tree_extras_written_after_continuous_focus_position():
    """Wrapper-level keys with no named field (default, reset_on_civilwar,
    initial_show_position, ...) must survive via tree_extras (#39)."""
    root = Focus(id=12, x=0, y=0)
    root.name = "TST_root"
    info = _info(tree_extras={"default": "yes", "initial_show_position": "yes"})
    text = export_main_tree(
        [root], info, focus_lookup={root.id: root}, effect_renderer=raw_block_renderer
    )
    assert "\tdefault = yes" in text
    assert "\tinitial_show_position = yes" in text


def test_tree_extras_omitted_when_empty():
    root = Focus(id=13, x=0, y=0)
    root.name = "TST_root"
    text = export_main_tree(
        [root],
        _info(),
        focus_lookup={root.id: root},
        effect_renderer=raw_block_renderer,
    )
    assert "default" not in text


def _main_info(parsed):
    return {
        "tree_id": parsed.tree_id,
        "country_tag": parsed.country_tag,
        "cfp_x": parsed.cfp_x,
        "cfp_y": parsed.cfp_y,
        "country_raw": parsed.country_raw,
        "shared_focuses": parsed.shared_refs,
        "joint_focuses": parsed.joint_refs,
        "tree_extras": parsed.tree_extras,
    }


def _load_and_export_main(src, path="/tmp/x.txt"):
    parsed = parse_focus_tree(src, path)
    focuses = build_focuses(parsed, 0)
    lookup = {f.id: f for f in focuses}
    text = export_main_tree(
        focuses,
        _main_info(parsed),
        focus_lookup=lookup,
        effect_renderer=raw_block_renderer,
    )
    return focuses, text


def test_fixture_structural_fields_survive_round_trip():
    path = os.path.join(FIX_DIR, "wrapper_basic.txt")
    raw = read_file(path)
    f1, t1 = _load_and_export_main(raw, path)
    f2, t2 = _load_and_export_main(t1)
    assert focus_summary(f1) == focus_summary(f2)
    assert t1 == t2


def test_fixture_country_raw_present_verbatim_on_first_export():
    path = os.path.join(FIX_DIR, "wrapper_basic.txt")
    raw = read_file(path)
    _f, text = _load_and_export_main(raw, path)
    assert "factor    =   0" in text
    assert "original_tag=TST" in text  # no space around '=', preserved verbatim


def test_main_tree_joint_trigger_survives_round_trip():
    src = "\n".join(
        [
            "focus_tree = {",
            "\tid = TST_main_tree",
            "\tcountry = { factor = 0 modifier = { original_tag = TST } }",
            "\tcontinuous_focus_position = { x = 20 y = 300 }",
            "\tfocus = {",
            "\t\tid = TST_joint_trigger",
            "\t\tx = 0",
            "\t\ty = 0",
            "\t\tcost = 10",
            "\t\tjoint_trigger = {",
            "\t\t\thas_government = democratic",
            "\t\t\tOR = {",
            "\t\t\t\thas_war = yes",
            "\t\t\t\thas_stability = 50",
            "\t\t\t}",
            "\t\t}",
            "\t\tcompletion_reward = {",
            "\t\t\tadd_political_power = 5",
            "\t\t}",
            "\t}",
            "}",
        ]
    )

    f1, t1 = _load_and_export_main(src)
    f2, t2 = _load_and_export_main(t1)

    assert "joint_trigger = {" in t1
    assert "has_government = democratic" in t1
    assert "has_war = yes" in t1
    assert "has_stability = 50" in t1
    assert f1[0]._joint_extra == f2[0]._joint_extra
    assert t1 == t2


def test_main_tree_roundtrip_preserves_unknown_focus_keys_and_is_idempotent():
    src = "\n".join(
        [
            "focus_tree = {",
            "\tid = TST_main_tree",
            "\tcountry = {",
            "\t\tfactor = 0",
            "\t\tmodifier = { add = 10 original_tag = TST }",
            "\t}",
            "\tcontinuous_focus_position = { x = 20 y = 300 }",
            "\tfocus = {",
            "\t\tid = TST_root",
            "\t\tx = 0",
            "\t\ty = 0",
            "\t\tcost = 10",
            "\t\tsome_unknown_field = mystery",
            "\t\tanother_unknown = { nested = yes }",
            "\t\tcompletion_reward = {",
            "\t\t\tadd_political_power = 50",
            "\t\t}",
            "\t}",
            "}",
        ]
    )

    f1, t1 = _load_and_export_main(src)
    f2, t2 = _load_and_export_main(t1)

    assert t1 == t2
    assert focus_summary(f1) == focus_summary(f2)
    assert "original_tag" in t1  # country_raw survived
    assert "some_unknown_field = mystery" in t1
    assert "another_unknown = {" in t1


def test_fixture_content_present():
    path = os.path.join(FIX_DIR, "wrapper_basic.txt")
    raw = read_file(path)
    _f, text = _load_and_export_main(raw, path)
    for needle in (
        "focus_tree = {",
        "id = TST_main_tree",
        "id = TST_root",
        "id = TST_child_a",
        "relative_position_id = TST_root",
        "prerequisite = { focus = TST_root",
        "mutually_exclusive = { focus = TST_child_b }",
        "add_political_power = 50",
    ):
        assert needle in text, needle
