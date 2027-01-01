"""Reading a spirit or dynamic modifier back into the form of its wizard."""

from __future__ import annotations

import pytest

from hoi4cm.wizards._generators import (
    build_dyn_mod_output,
    build_national_spirit_output,
)
from hoi4cm.wizards._loaded import definition, make_source
from hoi4cm.wizards._readers import (
    keep_tooltips,
    read_edit,
    read_modifier,
    read_spirit,
    record_script,
    typed_record,
)

SPIRIT = """UKR_spirit = {
	name = UKR_name # shown
	picture = "GFX_idea_ukr"
	cost = 150
	removal_cost = -1
	allowed = {
		original_tag = UKR
		# not in exile
		NOT = { is_in_exile = yes }
	}
	available = { has_war = no }
	on_add = { add_stability = 0.1 }
	on_remove = { clr_country_flag = UKR_spirit }
	modifier = {
		stability_factor = 0.05 # small
		hidden_modifier = {
			custom_modifier_tooltip = UKR_tt # why
		}
		stability_factor = 0.1
	}
	research_bonus = { infantry = 0.1 }
	ai_will_do = {
		base = 2
		modifier = { factor = 0 has_war = yes }
	}
}"""

MODIFIER = """UKR_modifier = {
	enable = { has_war = yes }
	icon = "GFX_idea_ukr"
	remove_trigger = { has_war = no }
	stability_factor = UKR_stability # daily
	political_power_gain = 0.10
	custom_modifier_tooltip = UKR_tt
	industrial_capacity_factory = UKR_factories
	can_not_declare_war = yes
}"""


def test_a_spirit_fills_the_fields_of_its_form():
    assert read_spirit(SPIRIT) == {
        "mod_id": "UKR_spirit",
        "name_key": "UKR_name",
        "picture": "GFX_idea_ukr",
        "id_lines": "name picture",
        "cost": "150",
        "removal": "-1",
        "ai": "2",
        "ai_key": "base",
        "allowed": "original_tag = UKR\n# not in exile\nNOT = { is_in_exile = yes }",
        "available": "has_war = no",
        "cancel": "",
        "visible": "",
        "on_add": "add_stability = 0.1",
        "on_remove": "clr_country_flag = UKR_spirit",
        "rule": "",
        "modifiers": [
            {"key": "stability_factor", "value": "0.05"},
            {"key": "hidden_modifier", "value": "{ custom_modifier_tooltip = UKR_tt }"},
            {"key": "stability_factor", "value": "0.1"},
        ],
    }


def test_a_spirit_without_a_name_and_picture_has_the_ones_of_the_game():
    values = read_spirit("UKR_spirit = {\n}")
    assert (values["name_key"], values["picture"], values["id_lines"]) == (
        "UKR_spirit",
        "GFX_idea_UKR_spirit",
        "none",
    )
    assert (values["ai"], values["ai_key"], values["modifiers"]) == ("", "factor", [])


def test_a_field_for_code_does_not_take_a_value():
    values = read_spirit("UKR_spirit = {\n\tavailable = yes\n\tai_will_do = 1\n}")
    assert (values["available"], values["ai"]) == ("", "")


def test_a_dynamic_modifier_fills_the_fields_of_its_form():
    assert read_modifier(MODIFIER) == {
        "mod_id": "UKR_modifier",
        "scope": "country",
        "icon": "GFX_idea_ukr",
        "enable": "has_war = yes",
        "mods": "stability_factor = UKR_stability\n"
        "industrial_capacity_factory = UKR_factories",
        "const": "political_power_gain = 0.10\ncustom_modifier_tooltip = UKR_tt\n"
        "can_not_declare_war = yes",
    }


@pytest.mark.parametrize(
    ("name", "statement"),
    [
        ("picture", "picture = { }"),
        ("name", "name = one\n\tname = two"),
        ("factor", "ai_will_do = { factor = { } }"),
    ],
)
def test_a_field_with_one_value_refuses_anything_else(name, statement):
    with pytest.raises(ValueError, match=f"'{name}' can be here only once"):
        read_spirit(f"UKR_spirit = {{\n\t{statement}\n}}")


def test_what_the_national_spirit_form_writes_fills_it_again():
    form = {
        "mod_id": "UKR_spirit",
        "name_key": "UKR_name",
        "picture": "ukr",
        "id_lines": "name picture",
        "cost": "150",
        "ai_key": "base",
        "allowed": "original_tag = UKR",
        "available": "NOT = {\n\thas_war = yes\n}",
        "cancel": "has_war = yes",
        "visible": "is_ai = no",
        "on_add": "add_stability = 0.1\nadd_war_support = 0.1",
        "on_remove": "add_stability = -0.1",
        "rule": "can_access_market = no",
        "modifiers": [{"key": "stability_factor", "value": "0.05"}],
    }
    output = build_national_spirit_output(ai_factor="0", removal_cost="-1", **form)
    values = read_spirit(definition(output, "UKR_spirit"))
    assert values == {**form, "ai": "0", "removal": "-1"}


def test_what_the_dynamic_modifier_form_writes_fills_it_again():
    form = {
        "mod_id": "UKR_modifier",
        "scope": "state",
        "icon": "GFX_idea_ukr",
        "enable": "has_war = yes",
        "const": "political_power_gain = 0.1",
    }
    mods = "stability_factor = UKR_stability"
    output = build_dyn_mod_output(mods_raw=mods, **form)
    assert read_modifier(definition(output, "UKR_modifier")) == {**form, "mods": mods}


def test_an_edit_keeps_the_tooltips_that_a_script_does_not_have():
    before = "a_factor = var_a = a_tt\nb_factor = var_b"
    typed = "b_factor = var_b\na_factor = var_new\nc_factor = var_c"
    assert keep_tooltips(typed, before) == (
        "b_factor = var_b\na_factor = var_new = a_tt\nc_factor = var_c"
    )


def test_the_script_to_edit_is_the_one_that_a_file_has():
    output = build_national_spirit_output(
        mod_id="UKR_spirit", slot="hidden_ideas", loc_name='The 5" gun'
    )
    script = "\t\tUKR_spirit = {\n\t\t\tpicture = UKR_spirit\n\t\t}"
    assert record_script("", output, "UKR_spirit") == script
    mine = script.replace("picture", "# mine\n\t\t\tpicture")
    source = make_source("", mine, "UKR_spirit", output, [])
    assert record_script(source, output, "UKR_spirit") == mine


@pytest.mark.parametrize("line", ["has_war = no }", "NOT = { has_war = no"])
def test_a_record_with_a_broken_field_has_no_script_to_edit(line):
    output = build_national_spirit_output(mod_id="UKR_spirit", available=line)
    with pytest.raises(ValueError, match="unmatched brace") as error:
        record_script("", output, "UKR_spirit")
    assert line in str(error.value)


def test_a_typed_entry_is_taken_without_the_space_around_it():
    assert typed_record(f"\n\t{SPIRIT}\n\n") == SPIRIT


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "UKR_spirit",
        "UKR_spirit = yes",
        "UKR spirit = { }",
        "# mine\nUKR_spirit = { }",
        "UKR_spirit = { } # mine",
        "UKR_spirit = { }\nUKR_other = { }",
        "UKR_spirit = { cost = }",
    ],
)
def test_anything_but_one_entry_is_refused(typed):
    with pytest.raises(ValueError, match="Write one entry here"):
        typed_record(typed)


@pytest.mark.parametrize(
    "broken", [SPIRIT[:-2], SPIRIT.replace("0.1 }", "0.1"), f"{SPIRIT}\n}}"]
)
def test_an_entry_with_an_unmatched_brace_is_refused(broken):
    with pytest.raises(ValueError, match="unmatched brace"):
        typed_record(broken)


def test_an_edit_gives_the_typed_script_and_only_the_values_it_changes():
    typed = SPIRIT.replace("cost = 150", "cost = 75 # half")
    typed = typed.replace("infantry = 0.1", "infantry = 0.2")
    assert read_edit(read_spirit, SPIRIT, typed, SPIRIT) == (typed, {"cost": "75"})


def test_an_edit_of_the_layout_alone_is_kept():
    typed = SPIRIT.replace("{ has_war = no }", "{\n\t\thas_war = no\n\t}")
    shown, edited = f"\t\t{SPIRIT}", f"\t\t{typed}\n"
    assert read_edit(read_spirit, shown, edited, shown) == (typed, {})


def test_what_the_form_changed_during_an_edit_stays():
    typed = SPIRIT.replace("cost = 150", "cost = 75 # half")
    form = SPIRIT.replace("GFX_idea_ukr", "GFX_idea_new").replace(
        "base = 2", "base = 3"
    )
    shown, edited, current = (f"\t\t{script}" for script in (SPIRIT, typed, form))
    script, values = read_edit(read_spirit, shown, edited, current)
    assert script == form.replace("cost = 150", "cost = 75 # half")
    assert values == {"cost": "75"}


def test_a_typed_value_wins_over_the_one_of_the_form():
    typed = SPIRIT.replace("cost = 150", "cost = 75")
    form = SPIRIT.replace("cost = 150", "cost = 100")
    assert read_edit(read_spirit, SPIRIT, typed, form) == (typed, {"cost": "75"})


@pytest.mark.parametrize(
    ("typed_id", "form_id", "expected"),
    [
        ("UKR_spirit", "UKR_form", "UKR_form"),
        ("UKR_typed", "UKR_spirit", "UKR_typed"),
        ("UKR_typed", "UKR_form", "UKR_typed"),
    ],
)
def test_an_id_that_changed_during_an_edit(typed_id, form_id, expected):
    typed = SPIRIT.replace("cost = 150", "cost = 75")
    form = SPIRIT.replace("base = 2", "base = 3")
    script, values = read_edit(
        read_spirit,
        SPIRIT,
        typed.replace("UKR_spirit", typed_id, 1),
        form.replace("UKR_spirit", form_id, 1),
    )
    both = typed.replace("base = 2", "base = 3")
    assert script == both.replace("UKR_spirit", expected, 1)
    assert values.get("mod_id", form_id) == expected
