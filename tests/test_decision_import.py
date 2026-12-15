"""Decision import regressions through the dialog's record parser."""

from types import SimpleNamespace

import pytest

import hoi4cm.wizards._saves as saves
from hoi4cm.core.app_config import AppConfig
from hoi4cm.mod.index import ModIndex
from hoi4cm.script.syntax import find_blocks, parse_script
from hoi4cm.wizards._generators import (
    generate_decision_block,
    generate_decision_categories_file,
    generate_decisions_file,
)
from hoi4cm.wizards.decision import (
    import_decision_record,
    new_category_record,
    new_decision_record,
)


def _import(body):
    return import_decision_record("TAG_example", body, "category", {})


def _round_trip(record):
    block = generate_decision_block(record)
    name, inner, _ = find_blocks(block)[0]
    return import_decision_record(name, inner, "category", {}), block


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("fire_only_once = yes", True),
        ("fire_only_once = no", False),
        ("", False),
        ("# fire_only_once = yes", False),
        ("available = { fire_only_once = yes }", False),
        ("fire_only_once = no # fire_only_once = yes", False),
    ],
)
def test_fire_only_once_import_and_export(source, expected):
    imported = _import(source)
    restored, output = _round_trip(imported)
    assert imported["fire_only_once"] is expected
    assert restored["fire_only_once"] is expected
    assert ("fire_only_once" in parse_script(find_blocks(output)[0][1])) is expected


def test_generated_mission_round_trip():
    original = new_decision_record("category")
    original.update(
        dec_id="TAG_example",
        is_mission=True,
        mission_timeout="30",
        selectable_mission=False,
        is_good=True,
        activation="always = yes",
        timeout_effect="add_political_power = -10",
    )
    imported, _ = _round_trip(original)
    restored, output = _round_trip(imported)
    assert imported["is_mission"] is True
    assert restored["mission_timeout"] == "30"
    assert restored["activation"] == "always = yes"
    assert restored["timeout_effect"] == "add_political_power = -10"
    assert restored["selectable_mission"] is False
    assert restored["is_good"] is True
    assert "days_mission_timeout = 30" in output


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("days_mission_timeout = 10", False),
        ("days_mission_timeout = 10\nselectable_mission = yes", True),
        ("days_mission_timeout = 10\nselectable_mission = no", False),
    ],
)
def test_imported_mission_selectability_round_trip(source, expected):
    assert new_decision_record("category")["selectable_mission"] is True
    imported = _import(source)
    restored, output = _round_trip(imported)
    assert imported["is_mission"] is True
    assert imported["selectable_mission"] is expected
    assert restored["selectable_mission"] is expected
    assert f"selectable_mission = {'yes' if expected else 'no'}" in output


def test_imported_ordinary_decision_keeps_conversion_default():
    imported = _import("cost = 10")
    assert imported["is_mission"] is False
    assert imported["selectable_mission"] is True


@pytest.mark.parametrize(
    "field",
    [
        "days_mission_timeout = 10",
        "selectable_mission = no",
        "is_good = no",
        "activation = { always = yes }",
        "timeout_effect = { add_stability = 0.1 }",
    ],
)
def test_each_top_level_mission_field_indicates_a_mission(field):
    assert _import(field)["is_mission"] is True


def test_nested_and_commented_mission_fields_do_not_indicate_mission():
    imported = _import(
        "# days_mission_timeout = 20\navailable = { activation = { always = yes } }"
    )
    assert imported["is_mission"] is False


def test_explicit_mission_values_are_preserved():
    imported = _import(
        "is_mission = yes\ndays_mission_timeout = 45\n"
        "selectable_mission = no\nis_good = no\n"
        "activation = { always = yes }\ntimeout_effect = { add_stability = 0.1 }"
    )
    assert imported["mission_timeout"] == "45"
    assert imported["selectable_mission"] is False
    assert imported["is_good"] is False
    assert imported["activation"] == "always = yes"
    assert imported["timeout_effect"] == "add_stability = 0.1"


def _save_imported_decision(tmp_path, body):
    """Import one decision body, edit it, and write it through Save to Mod."""
    category = new_category_record()
    category["cat_id"] = "TAG_category"
    decision = import_decision_record("TAG_decision", body, category["uid"], {})
    decision["priority"] = "3"  # unrelated form edit made after the import
    app = SimpleNamespace(
        index=ModIndex(),
        config=AppConfig(),
        edit_decisions_file="",
        edit_decisions_cat_file="",
        edit_loc_file="",
        edit_scripted_loc_file="",
    )
    root = tmp_path / "mod"
    decisions_path = root / "common" / "decisions" / "TAG_decisions.txt"
    categories_path = (
        root / "common" / "decisions" / "categories" / "TAG_categories.txt"
    )
    saved, errs = saves.save_decisions(
        app.index,
        app.config,
        app,
        str(root),
        ns="TAG",
        dec_path=str(decisions_path),
        cat_path=str(categories_path),
        render_decisions=lambda: generate_decisions_file([category], [decision]),
        render_categories=lambda: generate_decision_categories_file([category], []),
        render_yml=lambda: "l_english:\n",
        sloc_blocks=[],
    )
    assert not errs
    assert len(saved) == 3
    return decisions_path.read_text(encoding="utf-8")


def _reimport_saved(text):
    category_inner = find_blocks(text)[0][1]
    name, inner, _ = find_blocks(category_inner)[0]
    return import_decision_record(name, inner, "category", {})


def test_new_decision_keeps_authoring_defaults():
    record = new_decision_record("category")
    block = generate_decision_block(record)
    assert record["cost"] == "25"
    assert record["ai_will_do"] == "base = 0"
    assert "cost = 25" in block
    assert "ai_will_do = {" in block


def test_import_without_cost_or_ai_does_not_inject_defaults(tmp_path):
    imported = _import("icon = GFX_x")
    assert imported["cost"] == ""
    assert imported["ai_will_do"] == ""
    text = _save_imported_decision(tmp_path, "icon = GFX_x")
    assert "cost" not in text
    assert "ai_will_do" not in text


@pytest.mark.parametrize("cost", ["0", "10"])
def test_explicit_cost_survives_an_unrelated_edit_and_save(tmp_path, cost):
    text = _save_imported_decision(tmp_path, f"cost = {cost}")
    assert text.count(f"cost = {cost}") == 1
    assert _reimport_saved(text)["cost"] == cost


@pytest.mark.parametrize("ai", ["base = 0", "base = 5"])
def test_explicit_ai_will_do_survives_an_unrelated_edit_and_save(tmp_path, ai):
    text = _save_imported_decision(tmp_path, f"ai_will_do = {{ {ai} }}")
    assert _reimport_saved(text)["ai_will_do"] == ai
    assert text.count("ai_will_do = {") == 1


def test_imported_mission_without_timeout_does_not_inject_one(tmp_path):
    # An ordinary decision keeps the default for a later mission toggle.
    assert _import("icon = GFX_x")["mission_timeout"] == "100"
    assert _import("timeout_effect = { }")["mission_timeout"] == ""
    text = _save_imported_decision(tmp_path, "is_mission = yes")
    assert "days_mission_timeout" not in text
    text = _save_imported_decision(tmp_path, "days_mission_timeout = 0")
    assert "days_mission_timeout = 0" in text


def test_country_target_list_survives_an_unrelated_edit_and_save_to_mod(tmp_path):
    text = _save_imported_decision(
        tmp_path,
        "cost = 10\ntargets = { TAG GER ITA }",
    )

    assert text.count("targets = { TAG GER ITA }") == 1
    assert text.count("priority = 3") == 1
    restored = _reimport_saved(text)
    assert restored["targeted"] == "country"
    assert restored["targets"] == "TAG GER ITA"


def test_state_target_list_survives_an_unrelated_edit_and_save_to_mod(tmp_path):
    text = _save_imported_decision(
        tmp_path,
        "cost = 10\nstate_target = yes\non_map_mode = map_only\ntargets = { 123 456 }",
    )

    assert text.count("state_target = yes") == 1
    assert text.count("on_map_mode = map_only") == 1
    assert text.count("targets = { 123 456 }") == 1
    restored = _reimport_saved(text)
    assert restored["targeted"] == "state"
    assert restored["targets"] == "123 456"
    assert restored["on_map_mode"] == "map_only"


def test_scalar_target_value_survives_an_unrelated_edit_and_save_to_mod(tmp_path):
    text = _save_imported_decision(tmp_path, "cost = 10\ntargets = TAG")

    assert text.count("targets = { TAG }") == 1
    restored = _reimport_saved(text)
    assert restored["targeted"] == "country"
    assert restored["targets"] == "TAG"


def test_commented_and_nested_targeting_keys_do_not_set_the_mode():
    imported = _import(
        "cost = 10\n"
        "# targets = { TAG }\n"
        "# state_target = yes\n"
        "available = { targets = { SOV } state_target = yes target_array = TAG_x }"
    )

    assert imported["targeted"] == "none"
    assert imported["targets"] == ""
    assert imported["on_map_mode"] == "map_and_decisions_view"
    assert imported["target_array"] == ""


def test_quoted_target_tokens_keep_their_quotes():
    imported = _import('targets = { "TAG GER" ITA }')

    assert imported["targets"] == '"TAG GER" ITA'
    block = generate_decision_block(imported, targeted="country")
    assert 'targets = { "TAG GER" ITA }' in block
