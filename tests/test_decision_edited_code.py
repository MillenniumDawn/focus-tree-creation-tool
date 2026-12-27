"""Edits to the decisions file in the Code tab, and the records they become."""

import pytest

from hoi4cm.wizards._generators import (
    _DECISION_CATEGORY_MODELED_KEYS,
    capture_decision_extras,
    generate_decision_block,
    generate_decision_categories_file,
    generate_decisions_file,
)
from hoi4cm.wizards.decision.edited_code import apply_decisions_code
from hoi4cm.wizards.decision.records import (
    Record,
    import_decision_file_blocks,
    import_decision_record,
    new_category_record,
)

_MISSION = """
	is_mission = yes
	days_mission_timeout = 60
	selectable_mission = yes
	state_target = yes
	target_trigger = { FROM = { is_owned_by = ROOT } }
	custom_cost_trigger = { has_army_experience > 10 }
	custom_cost_text = TAG_cost_text
	ai_hint_pp_cost = 25
	activation = { always = yes }
	timeout_effect = { add_political_power = 10 }
	unmodeled_assignment = yes
"""

_CATEGORY = """
	icon = GFX_decision_category_tag
	picture = GFX_decision_cat_picture_tag
	priority = 50
	allowed = { original_tag = TAG }
	category_extra_key = { keep = yes }
"""


def _wizard_state():
    cat = new_category_record()
    cat.update(
        cat_id="TAG_category",
        loc_name="Category",
        icon="GFX_decision_category_tag",
        picture="GFX_decision_cat_picture_tag",
        priority="50",
        allowed="original_tag = TAG",
        _extras=capture_decision_extras(_CATEGORY, _DECISION_CATEGORY_MODELED_KEYS),
    )
    loc = {"TAG_mission": "Mission", "TAG_plain": "Plain", "TAG_plain_desc": "Desc"}
    mission = import_decision_record("TAG_mission", _MISSION, cat["uid"], loc)
    plain = import_decision_record("TAG_plain", "cost = 50", cat["uid"], loc)
    return [cat], [mission, plain]


def test_applying_unchanged_decisions_code_keeps_every_export():
    """Issue #426: Apply Code on generated text must not reset behavior."""
    cats, decs = _wizard_state()
    code = generate_decisions_file(cats, decs)

    new_cats, new_decs = apply_decisions_code(code, cats, decs)

    assert generate_decisions_file(new_cats, new_decs) == code
    assert generate_decision_categories_file(
        new_cats, new_decs
    ) == generate_decision_categories_file(cats, decs)
    mission = new_decs[0]
    assert mission["cost_type"] == "custom"
    assert mission["targeted"] == "state"
    assert mission["is_mission"] is True
    assert "unmodeled_assignment = yes" in code
    assert [d["loc_name"] for d in new_decs] == ["Mission", "Plain"]
    assert new_decs[1]["loc_desc"] == "Desc"
    assert new_cats[0]["uid"] == cats[0]["uid"]
    assert new_cats[0] is not cats[0]


def test_decisions_with_the_same_id_keep_their_own_uid_and_chain():
    cats, decs = _wizard_state()
    decs[1].update(dec_id=decs[0]["dec_id"], chain="second")
    code = generate_decisions_file(cats, decs)

    _cats, applied = apply_decisions_code(code, cats, decs)
    assert [(dec["uid"], dec["chain"]) for dec in applied] == [
        (dec["uid"], dec["chain"]) for dec in decs
    ]

    _cats, applied = apply_decisions_code(code, cats, decs[:1])
    assert applied[0]["uid"] == decs[0]["uid"]
    assert applied[1]["uid"] not in {dec["uid"] for dec in decs}


def test_one_edit_in_decisions_code_changes_only_that_decision():
    cats, decs = _wizard_state()
    code = generate_decisions_file(cats, decs)
    assert code.count("cost = 50") == 1

    new_cats, new_decs = apply_decisions_code(
        code.replace("cost = 50", "cost = 75"), cats, decs
    )

    assert new_decs[1]["cost"] == "75"
    assert generate_decision_block(new_decs[0]) == generate_decision_block(decs[0])
    assert generate_decision_categories_file(
        new_cats, new_decs
    ) == generate_decision_categories_file(cats, decs)


def test_applying_decisions_code_keeps_empty_categories():
    """Empty categories are not in the code tab, so Apply must not drop them."""
    cats, decs = _wizard_state()
    empty = new_category_record()
    empty.update(cat_id="TAG_empty", loc_name="Empty", visible_when_empty=True)
    cats = [empty, *cats]
    code = generate_decisions_file(cats, decs)
    assert "TAG_empty" not in code

    new_cats, new_decs = apply_decisions_code(code, cats, decs)

    assert [c["cat_id"] for c in new_cats] == ["TAG_empty", "TAG_category"]
    assert generate_decision_categories_file(
        new_cats, new_decs
    ) == generate_decision_categories_file(cats, decs)


@pytest.mark.parametrize("code", ["", "TAG_category = {", "add_namespace = tag"])
def test_unusable_decisions_code_is_rejected(code):
    with pytest.raises(ValueError):
        apply_decisions_code(code, [], [])


_CODE = """TAG_trade = {
	TAG_sell_oil = { cost = 5 days_remove = 9 icon = oil }
	TAG_sell_gas = { cost = 5 days_remove = 9 icon = gas }
	TAG_twice = { cost = 5 days_remove = 9 icon = flag }
}
TAG_army = {
	TAG_draft = { icon = TAG_men }
	TAG_twice = { icon = flag }
}
SOV_trade = {
	SOV_sell_oil = { cost = 9 }
	SOV_sell_gas = { cost = 9 }
	SOV_twice = { cost = 9 }
}
"""
_TRADE, _SELL_OIL, _SELL_GAS, _TWICE, _END, _ARMY, _DRAFT, *_ = _CODE.splitlines(True)


@pytest.fixture
def records():
    """The records of ``_CODE``. Not all of them have a name."""
    loc = {
        "TAG_trade": "Trade",
        "TAG_sell_oil": "Sell oil",
        "TAG_sell_gas": "Sell gas",
        "TAG_sell_gas_desc": "From the north",
        "TAG_twice": "Twice",
    }
    cats: list[Record] = []
    decs: list[Record] = []
    import_decision_file_blocks(_CODE, False, loc, cats, decs)
    for cat in cats:
        cat["icon"] = f"GFX_{cat['cat_id']}"
    for number, dec in enumerate(decs):
        dec["chain"] = f"chain {number}"
    return cats, decs


def _edit(records, *changes):
    """Apply ``_CODE`` with these changes. Returns the categories and decisions."""
    code = _CODE
    for old, new in changes:
        assert old in code
        code = code.replace(old, new)
    return apply_decisions_code(code, *records)


def _unseen(record):
    """What the code does not have of a record. An ID is not a name."""
    id_key, extra = ("dec_id", "chain") if "dec_id" in record else ("cat_id", "icon")
    name = None if record["loc_name"] == record[id_key] else record["loc_name"]
    return name, record["loc_desc"], record[extra]


def _places(records, before):
    """The number of each record in ``before``, and a dash for a new one."""
    numbers = {record["uid"]: number for number, record in enumerate(before)}
    for record in records:
        known = record["uid"] in numbers
        old = before[numbers[record["uid"]]] if known else None
        assert _unseen(record) == (_unseen(old) if old else (None, "", ""))
    return "".join(str(numbers.get(record["uid"], "-")) for record in records)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ([("TAG_sell_oil", "TAG_export")], "01234567"),
        ([("TAG_draft", "TAG_levy")], "01234567"),
        # In all of the text, which changes everything that the draft has.
        ([("TAG_", "NEW_")], "01234567"),
        ([("TAG_", "TAG_my_")], "01234567"),
        ([(_SELL_OIL, ""), ("TAG_", "NEW_")], "1234567"),
        ([(_TRADE, _TRADE + "\tTAG_ore = { }\n"), ("TAG_", "NEW_")], "-01234567"),
        # Other decisions instead of one, and a copy.
        ([(_DRAFT, "\tTAG_spy = { cost = 50 }\n")], "012-4567"),
        ([(_DRAFT, "\tNEW_draft = { cost = 50 }\n")], "012-4567"),
        (
            [
                (_SELL_OIL, "\tTAG_tax_oil = { }\n"),
                (_SELL_GAS, "\tTAG_tax_gas = { }\n"),
            ],
            "--234567",
        ),
        ([(_SELL_GAS, _SELL_GAS + _SELL_GAS.replace("gas", "ore"))], "01-234567"),
        # Moved to the other category, with a copy in its old place.
        (
            [
                (_SELL_OIL, _SELL_OIL.replace("oil", "ore")),
                (_DRAFT, _DRAFT + _SELL_OIL),
            ],
            "-12304567",
        ),
        # Both categories have one with this ID.
        ([(_TWICE, "")], "0134567"),
    ],
)
def test_a_decision_keeps_its_record_under_a_new_id_or_in_a_new_place(
    records, changes, expected
):
    _cats, decs = _edit(records, *changes)
    assert _places(decs, records[1]) == expected


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ([(_ARMY, "TAG_forces = {\n")], "012"),
        ([("TAG_", "NEW_")], "012"),
        # The new one gets most of the decisions, but the old one is still there.
        ([(_SELL_GAS, "}\nTAG_gas = {\n" + _SELL_GAS)], "0-12"),
        (
            [(_TRADE, "TAG_oil = {\n"), (_SELL_GAS, "}\nTAG_gas = {\n" + _SELL_GAS)],
            "-012",
        ),
        # Two new ones get half of them each.
        (
            [(_ARMY, "TAG_men = {\n"), (_DRAFT, _DRAFT + "}\nTAG_flags = {\n")],
            "0--2",
        ),
        # Twice in the file, and there is only one record.
        ([(_SELL_GAS, "}\nTAG_trade = {\n" + _SELL_GAS)], "0012"),
    ],
)
def test_a_category_keeps_its_record_under_a_new_id(records, changes, expected):
    cats, decs = _edit(records, *changes)
    assert _places(cats, records[0]) == expected
    assert _places(decs, records[1]) == "01234567"


def test_each_block_of_a_category_in_several_files_has_its_own_record():
    cats = [{**new_category_record(), "cat_id": "TAG_army"} for _file in range(2)]
    decs = [
        import_decision_record(dec_id, "cost = 5", cat["uid"], {})
        for dec_id, cat in zip(("TAG_draft", "TAG_levy"), cats, strict=True)
    ]
    code = "TAG_army = { TAG_spy = { } }\nTAG_army = { TAG_scout = { } }\n"
    new_cats, _decs = apply_decisions_code(code, cats, decs)
    assert [cat["uid"] for cat in new_cats] == [cat["uid"] for cat in cats]
