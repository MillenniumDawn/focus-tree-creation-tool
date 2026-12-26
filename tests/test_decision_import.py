"""Decision import regressions through the dialog's record parser."""

from types import SimpleNamespace

import pytest

import hoi4cm.wizards._saves as saves
from hoi4cm.core.app_config import AppConfig
from hoi4cm.mod.index import ModIndex
from hoi4cm.script.syntax import find_blocks, parse_script
from hoi4cm.wizards._generators import (
    decision_scripts,
    generate_decision_block,
    generate_decision_categories_file,
    generate_decisions_file,
)
from hoi4cm.wizards._texts import TextChanges
from hoi4cm.wizards.decision.records import (
    DecisionFiles,
    adopt_decision_imports,
    apply_decisions_code,
    apply_record_texts,
    import_category_record,
    import_decision_file_blocks,
    import_decision_record,
    is_category_path,
    new_category_record,
    new_decision_record,
    push_decision_undo,
    read_decision_imports,
    repeated_category_ids,
    scripted_loc_blocks,
    scripted_loc_keys,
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
        edit_loc_file="",
        edit_scripted_loc_file="",
    )
    root = tmp_path / "mod"
    decisions_path = root / "common" / "decisions" / "TAG_decisions.txt"
    categories_path = (
        root / "common" / "decisions" / "categories" / "TAG_categories.txt"
    )
    saved, _warnings, errs = saves.save_decisions(
        app.index,
        app.config,
        app,
        str(root),
        ns="TAG",
        records=decision_scripts([category], [decision]),
        scripts={
            str(decisions_path): lambda: generate_decisions_file(
                [category], [decision]
            ),
            str(categories_path): lambda: generate_decision_categories_file(
                [category], []
            ),
        },
        texts=TextChanges(),
        sloc_blocks=[],
    )
    assert not errs
    assert not any("localisation" in line for line in saved)  # no text to add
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
    from hoi4cm.wizards import _generators

    cat = new_category_record()
    cat.update(
        cat_id="TAG_category",
        loc_name="Category",
        icon="GFX_decision_category_tag",
        picture="GFX_decision_cat_picture_tag",
        priority="50",
        allowed="original_tag = TAG",
        _extras=_generators.capture_decision_extras(
            _CATEGORY, _generators._DECISION_CATEGORY_MODELED_KEYS
        ),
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


def test_imported_decisions_file_adds_categories_with_their_decisions():
    raw = "TAG_cat = {\n\tTAG_first = { cost = 5 }\n\tTAG_second = { }\n}\n"
    categories, decisions = [], []
    loc = {"TAG_cat": "Category", "TAG_first": "First"}

    count = import_decision_file_blocks(raw, False, loc, categories, decisions)

    assert count == 2
    assert [c["loc_name"] for c in categories] == ["Category"]
    assert [d["loc_name"] for d in decisions] == ["First", "TAG_second"]
    assert {d["cat_uid"] for d in decisions} == {categories[0]["uid"]}


def test_category_takes_only_its_own_fields_not_its_decisions():
    """#581: a decisions-file category does not inherit a decision's fields."""
    body = (
        "\n\tTAG_first = {\n\t\ticon = generic_decision\n\t\tpriority = 5\n"
        "\t\tvisible = { has_war = yes }\n\t\tallowed = { tag = TAG }\n\t}\n"
    )
    category = import_category_record("TAG_cat", body, {})

    defaults = new_category_record()
    for key in ("icon", "priority", "visible", "allowed"):
        assert category[key] == defaults[key], key


def test_category_fields_next_to_decisions_are_still_read():
    body = (
        "\n\ticon = GFX_cat\n\tpriority = 3\n\tallowed = { tag = TAG }\n"
        "\tTAG_first = { icon = generic_decision priority = 9 }\n"
    )
    category = import_category_record("TAG_cat", body, {})

    assert category["icon"] == "GFX_cat"
    assert category["priority"] == "3"
    assert category["allowed"] == "tag = TAG"


def test_imported_categories_file_updates_a_category_in_place():
    existing = new_category_record()
    existing.update(cat_id="TAG_cat", icon="old")
    uid = existing["uid"]
    categories, decisions = [existing], []
    raw = (
        "TAG_cat = {\n\ticon = new\n\tpriority = 5\n\tvisible_when_empty = yes\n"
        "\ton_map_area = { state = 64 name = TAG_area }\n\tcustom_key = 1\n}\n"
    )

    count = import_decision_file_blocks(raw, True, {}, categories, decisions)

    assert (count, decisions) == (0, [])
    assert categories == [existing]
    assert existing["uid"] == uid
    assert (existing["icon"], existing["priority"]) == ("new", "5")
    assert existing["visible_when_empty"] is True
    assert (existing["map_state"], existing["map_name"], existing["map_zoom"]) == (
        "64",
        "TAG_area",
        "850",
    )
    assert "custom_key" in str(existing["_extras"])


def test_decision_imports_are_read_into_new_records_in_order(tmp_path):
    """#564: files are read and parsed into new lists, ready for the Tk thread."""
    decisions_file = tmp_path / "TAG.txt"
    decisions_file.write_text(
        "TAG_cat = {\n\tTAG_one = { cost = 5 }\n\tTAG_two = { }\n}\n",
        encoding="utf-8",
    )
    category_file = tmp_path / "TAG_categories.txt"
    category_file.write_text("TAG_cat = { icon = GFX_x }\n", encoding="utf-8")
    missing = tmp_path / "missing.txt"
    paths = [str(decisions_file), str(missing), str(category_file)]

    results = read_decision_imports(
        paths, lambda path: path.endswith("_categories.txt"), {"TAG_one": "One"}
    )

    assert [(r[0], r[1], r[4]) for r in results] == [
        (str(decisions_file), False, 2),
        (str(missing), False, 0),
        (str(category_file), True, 0),
    ]
    _, _, cats, decs, _, error = results[0]
    assert error is None
    assert [c["cat_id"] for c in cats] == ["TAG_cat"]
    assert {d["cat_uid"] for d in decs} == {cats[0]["uid"]}
    assert decs[0]["loc_name"] == "One"
    assert isinstance(results[1][5], OSError)
    assert [c["cat_id"] for c in results[2][2]] == ["TAG_cat"]


def test_a_file_that_cannot_be_parsed_does_not_stop_the_others(tmp_path, monkeypatch):
    parse = import_decision_file_blocks

    def parse_or_fail(raw, *args):
        if "TAG_bad" in raw:
            raise RecursionError("nested too deep")
        return parse(raw, *args)

    monkeypatch.setattr(
        "hoi4cm.wizards.decision.records.import_decision_file_blocks", parse_or_fail
    )
    bad, good = tmp_path / "bad.txt", tmp_path / "good.txt"
    bad.write_text("TAG_bad = { TAG_a = { } }", encoding="utf-8")
    good.write_text("TAG_cat = { TAG_b = { } }", encoding="utf-8")
    categories, decisions = [], []

    results = read_decision_imports([str(bad), str(good)], lambda _path: False, {})
    count, errors = adopt_decision_imports(results, categories, decisions)

    assert count == 1
    assert [d["dec_id"] for d in decisions] == ["TAG_b"]
    assert [type(error) for error in errors] == [RecursionError]


def test_adopted_imports_merge_category_files_into_existing_categories():
    existing = new_category_record()
    existing["cat_id"] = "TAG_cat"
    categories, decisions = [existing], []
    merged = new_category_record()
    merged["cat_id"] = "TAG_cat"
    merged["icon"] = "GFX_new"
    added = new_category_record()
    added["cat_id"] = "TAG_other"
    decision = new_decision_record(added["uid"])
    error = OSError("unreadable")
    results = [
        ("a.txt", False, [added], [decision], 1, None),
        ("b.txt", False, [], [], 0, error),
        ("categories/a.txt", True, [merged], [], 0, None),
    ]

    assert adopt_decision_imports(results, categories, decisions) == (1, [error])
    assert categories == [existing, added]
    assert existing["icon"] == "GFX_new"
    assert decisions == [decision]


FULL_DECISIONS = """# header
TST_first = {
\tallowed = { tag = TST }

\t# sells the ship
\tTST_sell = {
\t\ticon = GFX_sell
\t\tcost = 5 # cheap
\t\tis_good = no
\t\tdays_mission_timeout = 30
\t\twar_with_on_remove = AAA
\t\twar_with_on_remove = BBB
\t\thighlight_states = { highlight_states_targets = { state = 5 } }
\t\tai_will_do = { base = 1 modifier = { factor = 0 is_in_faction = yes } }
\t}
\tTST_other = { cost = 1 }
}

# footer
"""


def _write_mod(tmp_path):
    folder = tmp_path / "common" / "decisions"
    (folder / "categories").mkdir(parents=True)
    path = folder / "Test.txt"
    path.write_text(FULL_DECISIONS, encoding="utf-8")
    categories = folder / "categories" / "all.txt"
    categories.write_text(
        "OTHER = { icon = a }\nTST_first = { icon = b picture = GFX_p } # mine\n",
        encoding="utf-8",
    )
    cats: list = []
    decs: list = []
    results = read_decision_imports([str(path)], lambda _path: False, {})
    adopt_decision_imports(results, cats, decs)
    files = DecisionFiles()
    files.note_imports(results)
    return str(path), str(categories), cats, decs, files


def test_imported_blocks_start_at_the_left_margin():
    inside = "OR = {\n\ttag = TST\n}"
    block = "{" + f"\n{inside}".replace("\n", "\n\t\t\t") + "\n\t\t}"
    cats: list = []
    decs: list = []
    for is_category, text in (
        (False, f"TST_cat = {{\n\tTST_dec = {{\n\t\tavailable = {block}\n\t}}\n}}\n"),
        (True, f"TST_cat = {{\n\t\tallowed = {block}\n}}\n"),
    ):
        import_decision_file_blocks(text, is_category, {}, cats, decs)
    assert decs[0]["available"] == cats[0]["allowed"] == inside


def test_nested_modifiers_are_not_the_decisions_own(tmp_path):
    _path, _cat_path, _cats, decs, _files = _write_mod(tmp_path)
    sell = next(dec for dec in decs if dec["dec_id"] == "TST_sell")
    assert sell["modifier"] == ""
    assert "is_in_faction" in sell["ai_will_do"]


def test_unedited_decisions_keep_the_file(tmp_path):
    path, _cat_path, cats, decs, files = _write_mod(tmp_path)
    assert files.render_decisions(path, cats, decs) == FULL_DECISIONS


@pytest.mark.parametrize("is_category", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "# unclosed\nB = {\n\tB_one = {\n",
        "# stray\nB = { B_one = { cost = 1 } }\n}\n",
        "# no categories\n} {\n",
    ],
)
def test_an_unedited_file_with_unpaired_braces_is_kept(tmp_path, text, is_category):
    path = tmp_path / "Broken.txt"
    path.write_text(text, encoding="utf-8")
    results = read_decision_imports([str(path)], lambda _path: is_category, {})
    cats: list = []
    decs: list = []
    adopt_decision_imports(results, cats, decs)
    files = DecisionFiles()
    files.note_imports(results)

    if is_category:
        assert files.render_categories(str(path), cats) == text
    else:
        assert files.render_decisions(str(path), cats, decs) == text


def test_an_edit_changes_only_its_own_line(tmp_path):
    path, _cat_path, cats, decs, files = _write_mod(tmp_path)
    next(dec for dec in decs if dec["dec_id"] == "TST_sell")["cost"] = "9"
    assert files.render_decisions(path, cats, decs) == FULL_DECISIONS.replace(
        "cost = 5 #", "cost = 9 #"
    )


def test_a_decision_is_edited_again_after_a_save(tmp_path):
    path, _cat_path, cats, decs, files = _write_mod(tmp_path)
    sell = next(dec for dec in decs if dec["dec_id"] == "TST_sell")
    for cost in ("9", "10"):
        sell["cost"] = cost
        text = files.render_decisions(path, cats, decs)
        assert text == FULL_DECISIONS.replace("cost = 5 #", f"cost = {cost} #")
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)


def test_deleted_and_new_decisions(tmp_path):
    path, _cat_path, cats, decs, files = _write_mod(tmp_path)
    decs[:] = [dec for dec in decs if dec["dec_id"] != "TST_other"]
    new = new_decision_record(decs[0]["cat_uid"])
    new["dec_id"] = "TST_new"
    decs.append(new)
    text = files.render_decisions(path, cats, decs)
    assert "TST_other" not in text
    assert "\n\n\tTST_new = {\n" in text
    before, _, after = FULL_DECISIONS.partition("\tTST_other = { cost = 1 }\n")
    assert text.startswith(before)
    assert text.endswith(after)


def test_categories_are_read_from_and_saved_to_the_file_that_defines_them(tmp_path):
    path, cat_path, cats, _decs, files = _write_mod(tmp_path)
    source = (tmp_path / "common/decisions/categories/all.txt").read_text()
    assert [cat["cat_id"] for cat in cats] == ["TST_first", "TST_first"][: len(cats)]
    assert cats[0]["picture"] == "GFX_p"
    root = str(tmp_path)
    groups = files.category_files(cats, root, "new.txt")
    assert list(groups) == [cat_path]
    assert files.render_categories(cat_path, groups[cat_path]) == source
    cats[0]["picture"] = "GFX_q"
    assert files.render_categories(cat_path, groups[cat_path]) == source.replace(
        "GFX_p", "GFX_q"
    )
    added = {**new_category_record(), "cat_id": "TST_new"}
    assert files.category_files([*cats, added], root, "new.txt") == {
        cat_path: [cats[0], added]
    }
    assert files.decision_files(cats, root, "new.txt") == {path: cats}


def test_deleting_every_category_of_a_file_empties_that_file(tmp_path):
    path, _cat_path, cats, decs, files = _write_mod(tmp_path)
    second = tmp_path / "common" / "decisions" / "Second.txt"
    second.write_text("# kept\nB = { B_one = { cost = 1 } }\n", encoding="utf-8")
    files.note_imports(read_decision_imports([str(second)], lambda _path: False, {}))

    groups = files.decision_files(cats, str(tmp_path), "new.txt")

    assert groups == {path: cats, str(second): []}
    assert files.render_decisions(path, cats, decs) == FULL_DECISIONS
    assert files.render_decisions(str(second), [], decs).strip() == "# kept"


def test_an_undone_import_no_longer_holds_its_files(tmp_path):
    path, cat_path, _cats, _decs, _files = _write_mod(tmp_path)
    files = DecisionFiles()
    stack: list = []
    push_decision_undo(stack, [], [], files)
    files.note_imports(read_decision_imports([path], lambda _path: False, {}))
    assert files.holds_decisions(path, [])
    assert files.holds_categories(cat_path, [])

    _cats, _decs, files, _selected = stack.pop()

    assert not files.holds_decisions(path, [])
    assert not files.holds_categories(cat_path, [])
    assert files.category_files([], str(tmp_path), "new.txt") == {}


def test_a_file_that_failed_to_import_is_not_written(tmp_path):
    files = DecisionFiles()
    error = OSError("unreadable")
    files.note_imports(
        [
            (str(tmp_path / "a.txt"), False, [], [], 0, error),
            (str(tmp_path / "c.txt"), True, [], [], 0, error),
        ]
    )
    assert files.category_files([], str(tmp_path), "new.txt") == {}
    assert files.decision_files([], str(tmp_path), "new.txt") == {}


def test_decisions_from_two_files_go_back_to_their_own(tmp_path):
    path, _cat_path, cats, _decs, files = _write_mod(tmp_path)
    other = str(tmp_path / "b.txt")
    second = {**new_category_record(), "cat_id": "B", "_decisions_file": other}
    new = {**new_category_record(), "cat_id": "C"}
    assert files.decision_files([*cats, second, new], str(tmp_path), "new.txt") == {
        path: [*cats, new],
        other: [second],
    }


@pytest.mark.parametrize(
    ("path", "holds_categories"),
    [
        ("common/decisions/TAG.txt", False),
        ("common/decisions/TAG_categories.txt", True),
        ("common/decisions/Categories/TAG.txt", True),
        ("categories/decisions/TAG.txt", False),
    ],
)
def test_a_categories_file_is_known_by_its_folder_or_name(path, holds_categories):
    assert is_category_path(path) is holds_categories


def _records(*decision_ids):
    category = new_category_record()
    category.update(cat_id="TAG_cat", loc_name="Old", loc_desc="Old text")
    decisions = [new_decision_record(category["uid"]) for _ in decision_ids]
    for decision, decision_id in zip(decisions, decision_ids, strict=True):
        decision.update(dec_id=decision_id, loc_name="Old", loc_desc="Old text")
    return category, decisions


def test_browse_mod_reports_the_loaded_categories_a_file_repeats(tmp_path):
    category, _ = _records()
    repeats = tmp_path / "repeats.txt"
    repeats.write_text("TAG_cat = { TAG_one = { } }", encoding="utf-8")
    other = tmp_path / "other.txt"
    other.write_text("TAG_other = { TAG_two = { } }", encoding="utf-8")

    paths = [str(tmp_path / "missing.txt"), str(other)]
    assert repeated_category_ids(paths, [category]) == []
    assert repeated_category_ids([*paths, str(repeats)], [category]) == ["TAG_cat"]


def test_imported_texts_replace_only_what_they_name():
    category, (one, two) = _records("TAG_one", "TAG_two")
    texts = {"TAG_cat": "Category", "TAG_one": "", "TAG_one_desc": "One text"}

    matched = apply_record_texts([category], [one, two], texts, "{id}", "{id}_desc")

    assert matched == 2
    assert (category["loc_name"], category["loc_desc"]) == ("Category", "Old text")
    assert (one["loc_name"], one["loc_desc"]) == ("", "One text")
    assert (two["loc_name"], two["loc_desc"]) == ("Old", "Old text")


def test_scripted_localisation_names_a_text_for_every_record():
    category, (one, blank) = _records("TAG_one", " ")
    written = scripted_loc_blocks([category], lambda _uid: [one, blank])
    assert [(b["name"], b["default"]) for b in written] == [
        ("GET_TAG_cat_name", "TAG_cat"),
        ("GET_TAG_one_name", "TAG_one"),
    ]

    source = """
    defined_text = {
        name = GET_TAG_one_name
        text = { localization_key = TAG_one_loc }
    }
    defined_text = { name = GET_other text = { localization_key = other } }
    """
    keys = scripted_loc_keys(source)
    assert keys == {"GET_TAG_one_name": "TAG_one_loc", "GET_other": "other"}
    matched = apply_record_texts(
        [category], [one], keys, "GET_{id}_name", "GET_{id}_desc"
    )
    assert (matched, category["loc_name"], one["loc_name"]) == (1, "Old", "TAG_one_loc")
