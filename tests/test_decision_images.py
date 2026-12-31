"""Decisions and categories that show another icon or picture under a condition."""

import pytest

from hoi4cm.wizards._generators import (
    decision_scripts,
    generate_category_block,
    generate_decision_block,
    generate_decisions_script,
    shown_image,
)
from hoi4cm.wizards._saves import check_records
from hoi4cm.wizards.decision.edited_code import apply_decisions_code
from hoi4cm.wizards.decision.records import (
    import_category_record,
    import_decision_file_blocks,
    new_category_record,
    new_decision_record,
)

HIGH = "icon = {\n\tkey = GFX_decision_high\n\ttrigger = { has_war = yes } # red\n}"
LOW = "icon = {\n\tkey = GFX_decision_low\n\ttrigger = {\n\t\thas_war = no\n\t}\n}"
# Written with a layout and comments of its own.
FILE = """TST_crime = {

	TST_cartel = {
		allowed = { tag = TST }
		# How strong it is
		icon = {
			key = GFX_decision_high
			trigger = { has_war = yes } # red
		}
		icon = { key = GFX_decision_low  trigger = { has_war = no } }
		cost = 100 # each time
	}
}
"""
ONE_LINE = "icon = { key = GFX_decision_low  trigger = { has_war = no } }"


def _import(text, is_category=False):
    """The only record of a file."""
    cats, decs = [], []
    import_decision_file_blocks(text, is_category, {}, cats, decs)
    (record,) = cats if is_category else decs
    return record


def _decision(script):
    return _import(f"TST_crime = {{\n\tTST_cartel = {{\n{script}\n\t}}\n}}\n")


def _written(decision):
    """The file after a save with this decision."""
    return f"TST_crime = {{\n\n{generate_decision_block(decision)}\n}}\n"


def test_icons_with_conditions_are_read_as_script():
    decision = _import(FILE)
    assert decision["icon"] == ""
    assert decision["icon_script"] == f"{HIGH}\n{ONE_LINE}"
    assert _written(decision) == FILE


@pytest.mark.parametrize(
    "script",
    [
        "icon = GFX_one",
        'icon = "GFX_one"',
        "# icon = { key = GFX_two }\nicon = GFX_one # { or two",
        "icon = GFX_one\ncomplete_effect = { icon = { key = GFX_two } }",
        # Of several keys, the field has the first.
        "icon = GFX_one\nicon = GFX_two",
    ],
)
def test_an_icon_without_a_condition_stays_a_key(script):
    decision = _decision(script)
    assert (decision["icon"], decision["icon_script"]) == ("GFX_one", "")
    assert shown_image(decision, "icon") == "GFX_one"


@pytest.mark.parametrize(
    ("script", "shown"),
    [
        (HIGH, "GFX_decision_high"),
        (f"{LOW}\n{HIGH}", "GFX_decision_low"),
        (f"{HIGH}\nicon = GFX_default\n{LOW}", "GFX_default"),
        ('icon={key="GFX_one" trigger={ has_war=yes }}', "GFX_one"),
        ("icon = { trigger = { has_war = yes } key = army }", "army"),
        ("icon = { # key = GFX_two }\n\tkey = GFX_one\n}", "GFX_one"),
        # None of these has a key that could be shown.
        ("icon = { }", ""),
        ("icon = { trigger = { has_war = yes } }", ""),
        ("icon = { key = { has_war = yes } }", ""),
        ("icon = { key = GFX_one key = GFX_two }", ""),
        ("icon = { GFX_one GFX_two }", ""),
    ],
)
def test_the_list_and_the_preview_show_one_of_the_icons(script, shown):
    decision = _decision(script)
    assert decision["icon"] == ""
    assert decision["icon_script"] == script
    assert shown_image(decision, "icon") == shown


@pytest.mark.parametrize(
    ("change", "old", "new"),
    [
        ({"cost": "50"}, "cost = 100", "cost = 50"),
        (
            {"icon_script": f"{HIGH}\n{ONE_LINE}".replace("_low", "_none")},
            "_low",
            "_none",
        ),
        (
            {"icon_script": f"{HIGH}\n{ONE_LINE}\nicon = GFX_default"},
            f"{ONE_LINE}\n",
            f"{ONE_LINE}\n\t\ticon = GFX_default\n",
        ),
        ({"icon_script": HIGH}, f"\t\t{ONE_LINE}\n", ""),
    ],
    ids=["another field", "one of them", "one more", "one less"],
)
def test_an_edit_changes_only_its_own_icon(change, old, new):
    decision = _import(FILE)
    decision.update(change)
    assert _written(decision) == FILE.replace(old, new)


def test_one_icon_or_none_replaces_those_with_conditions():
    decision = _import(FILE)
    icons = FILE[FILE.index("\t\ticon") : FILE.index("\t\tcost")]
    decision.update(icon_script="", icon="GFX_decision_high")
    one = "\t\ticon = GFX_decision_high\n"
    assert _written(decision) == FILE.replace(icons, one)
    decision["icon"] = ""
    assert _written(decision) == FILE.replace(icons, "")


def test_icons_of_a_new_decision_are_written_in_the_place_of_one():
    decision = new_decision_record()
    decision.update(dec_id="TST_new", allowed="tag = TST", icon_script=f"{HIGH}\n{LOW}")
    script = generate_decision_block(decision)
    lines = "\n".join("\t\t" + line for line in f"{HIGH}\n{LOW}".split("\n"))
    assert f"\t\t}}\n{lines}\n" in script
    decision.update(icon="GFX_decision_one", icon_script="")
    one = generate_decision_block(decision)
    assert script == one.replace("\t\ticon = GFX_decision_one", lines)


def test_icons_typed_as_code_are_kept_and_shown():
    category, decision = new_category_record(), new_decision_record()
    category["cat_id"] = "TST_crime"
    decision.update(dec_id="TST_new", cat_uid=category["uid"], icon="GFX_one")
    code = generate_decisions_script([category], [decision])
    code = code.replace("\t\ticon = GFX_one", f"\t\t{ONE_LINE}\n\t\ticon = GFX_one")
    cats, (typed,) = apply_decisions_code(code, [category], [decision])
    assert (typed["uid"], typed["icon"]) == (decision["uid"], "")
    assert typed["icon_script"] == f"{ONE_LINE}\nicon = GFX_one"
    assert generate_decisions_script(cats, [typed]) == code

    code = code.replace(f"\t\t{ONE_LINE}\n", "")
    _cats, (typed,) = apply_decisions_code(code, cats, [typed])
    assert (typed["icon"], typed["icon_script"]) == ("GFX_one", "")


def test_a_missing_brace_in_an_icon_is_named_before_a_save():
    decision = _import(FILE)
    decision["icon_script"] = HIGH[:-1]
    category = {**new_category_record(), "uid": decision["cat_uid"]}
    with pytest.raises(ValueError, match="TST_cartel: this line has an unmatched"):
        check_records(decision_scripts([category], [decision]))


CATEGORY = """TST_crime = {
	icon = { key = GFX_calm trigger = { has_war = no } }
	icon = GFX_angry
	picture = {
		GFX_street = { has_war = no }
		GFX_ruins = { has_war = yes }
	}
	priority = 5
}"""


def test_a_category_keeps_icons_and_pictures_with_conditions():
    category = _import(CATEGORY, is_category=True)
    assert (category["icon"], category["picture"]) == ("", "")
    assert shown_image(category, "icon") == "GFX_angry"
    assert shown_image(category, "picture") == "GFX_street"
    category["priority"] = "7"
    edited = CATEGORY.replace("priority = 5", "priority = 7")
    assert generate_category_block(category) == edited

    category.update(picture=shown_image(category, "picture"), picture_script="")
    start, end = edited.index("picture"), edited.index("\n\tpriority")
    edited = edited.replace(edited[start:end], "picture = GFX_street")
    assert generate_category_block(category) == edited


def test_a_picture_or_icon_of_a_category_can_be_a_key_next_to_the_other():
    inner = "picture = GFX_street\nicon = { key = GFX_calm trigger = { has_war = no } }"
    category = import_category_record("TST_crime", inner, {})
    assert (category["picture"], category["picture_script"]) == ("GFX_street", "")
    assert category["icon_script"] == inner.split("\n")[1]
    icon, picture = generate_category_block(category).split("\n")[1:3]
    assert [icon, picture] == ["\t" + line for line in reversed(inner.split("\n"))]
