"""Renaming one focus id in the loaded trees and in mod files."""

import pytest

from hoi4cm.focus_tree.build import build_focuses
from hoi4cm.focus_tree.export import export_main_tree
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.focus_tree.rename import (
    defines_focus,
    focus_changes,
    rename_in_script,
    rename_problem,
    tree_changes,
)
from hoi4cm.mod.focus_references import (
    plan_focus_rename,
    reference_files,
    rename_in_loc,
)
from hoi4cm.models import Focus


def _focus(focus_id, name, **fields):
    focus = Focus(id=focus_id)
    focus.name = name
    for field, value in fields.items():
        setattr(focus, field, value)
    return focus


def _write(root, relative, text, encoding="utf-8"):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode(encoding))
    return path


def _plan(root, skip=()):
    files = reference_files(str(root), skip=[str(path) for path in skip])
    return plan_focus_rename(files, "TAG_old", "TAG_new")


@pytest.mark.parametrize(
    "script",
    [
        "has_completed_focus = TAG_old",
        'has_completed_focus = "TAG_old"',
        "prerequisite = { focus = TAG_x focus = TAG_old }",
        "some_scripted_effect = { FOCUS = TAG_old }",
        "relative_position_id = TAG_old",
        "shared_focus = { id = TAG_old }",
        "ai_national_focuses = { TAG_x TAG_old }",
        "focus_factors = { TAG_old = 3 }",
        "shortcut = { name = TAG_old target = TAG_old }",
        "custom_effect_tooltip = TAG_old",
        'log = "[GetDateText]: Focus TAG_old"',
        "# after TAG_old",
    ],
)
def test_script_that_names_the_focus_is_renamed(script):
    renamed = script.replace("TAG_old", "TAG_new")

    assert rename_in_script(script, "TAG_old", "TAG_new") == (renamed, False)


@pytest.mark.parametrize(
    ("script", "shared"),
    [
        ("add_ideas = TAG_old", True),
        ("add_ideas = { TAG_old }", True),
        ("country = { TAG_old = { picture = generic } }", True),
        ("set_country_flag = TAG_old", True),
        ("add_namespace = TAG_old", True),
        ("has_focus_tree = TAG_old", True),
        ("icon = TAG_old", False),
        ("country_event = { id = TAG_old.1 }", False),
        ("has_completed_focus = TAG_old_branch", False),
        ("has_completed_focus = TAG_old-este", False),
        ("set_variable = { var:TAG_old = 1 }", False),
        ('log = "TAG_old.1 fired"', False),
    ],
)
def test_script_that_names_something_else_is_left_alone(script, shared):
    assert rename_in_script(script, "TAG_old", "TAG_new") == (script, shared)


def test_defines_focus_ignores_references_and_events():
    assert defines_focus("focus = { icon = X id = TAG_a }", "TAG_a")
    assert not defines_focus("prerequisite = { focus = TAG_a }", "TAG_a")
    assert not defines_focus("country_event = { id = TAG_a }", "TAG_a")


def test_focus_changes_reach_every_field_that_names_the_focus():
    target = _focus(1, "TAG_old", gfx="TAG_old")
    other = _focus(
        2,
        "TAG_other",
        available_cond="has_completed_focus = TAG_old",
        relative_position_id="TAG_old",
        text="TAG_old",
        desc="After $TAG_old$.",
        effects=[
            {"type": "complete_national_focus", "fields": {"focus_id": "TAG_old"}},
            {"type": "add_ideas", "fields": {"idea": "TAG_old"}},
        ],
        offsets=[{"x": 1, "y": 0, "trigger": "has_completed_focus = TAG_old"}],
        _unresolved_prereqs=[["TAG_old", "TAG_x"]],
    )
    untouched = _focus(3, "TAG_old_branch", bypass_cond="has_idea = TAG_old")

    changes = focus_changes([target, other, untouched], "TAG_old", "TAG_new")

    assert changes == {
        1: {"name": "TAG_new"},
        2: {
            "available_cond": "has_completed_focus = TAG_new",
            "relative_position_id": "TAG_new",
            "text": "TAG_new",
            "desc": "After $TAG_new$.",
            "effects": [
                {"type": "complete_national_focus", "fields": {"focus_id": "TAG_new"}},
                {"type": "add_ideas", "fields": {"idea": "TAG_old"}},
            ],
            "offsets": [{"x": 1, "y": 0, "trigger": "has_completed_focus = TAG_new"}],
            "_unresolved_prereqs": [["TAG_new", "TAG_x"]],
        },
    }
    kept = focus_changes([other], "TAG_old", "TAG_new", keep_text=True)
    assert "desc" not in kept[2]


def test_renamed_tree_exports_without_the_old_id():
    source = """focus_tree = {
	id = TAG_focus_tree
	country = { factor = 0 }
	shared_focus = TAG_old
	initial_show_position = { focus = TAG_old }
	shortcut = { name = TAG_x target = TAG_old scroll_wheel_factor = 0.8 }
	shortcut = { name = TAG_old target = TAG_x scroll_wheel_factor = 0.8 }
	focus = { id = TAG_x icon = GFX_x x = 0 y = 0 cost = 5 }

	# Opening branch
	focus = {
		id = TAG_old
		icon = GFX_old
		prerequisite = { focus = TAG_x }
		x = 0
		y = 1
		cost = 5
		completion_reward = { log = "Focus TAG_old" }
	}
}
"""
    parsed = parse_focus_tree(source, "TAG.txt")
    focuses = build_focuses(parsed, tree_idx=0)
    info = {
        "tree_id": parsed.tree_id,
        "country_raw": parsed.country_raw,
        "tree_extras": parsed.tree_extras,
        "shared_focuses": parsed.shared_refs,
        "joint_focuses": parsed.joint_refs,
    }

    info |= tree_changes(info, "TAG_old", "TAG_new")
    for focus in focuses:
        for field, value in (
            focus_changes([focus], "TAG_old", "TAG_new").get(focus.id, {}).items()
        ):
            setattr(focus, field, value)
    text = export_main_tree(focuses, info, focus_lookup={f.id: f for f in focuses})

    assert "TAG_old" not in text
    assert text.count("TAG_new") == 6
    assert "\t# Opening branch\n\tfocus = {\n\t\tid = TAG_new" in text


@pytest.mark.parametrize(
    ("new", "problem"),
    [
        ("", "empty"),
        ("TAG_old", "unchanged"),
        ("1st_focus", "invalid"),
        ("TAG with space", "invalid"),
        ("TAG_taken", "duplicate"),
        ("TAG_fresh", ""),
    ],
)
def test_rename_problem(new, problem):
    assert rename_problem(["TAG_old", "TAG_taken"], "TAG_old", new) == problem


LOC = (
    "l_english:\n"
    ' TAG_old: "Old"\n'
    'TAG_old_desc:0 "Mentions TAG_old"\n'
    ' TAG_old_tt: "Do $TAG_old$ or $TAG_old|Y$, not $TAG_old_tt$"\n'
)


def test_localisation_moves_the_focus_lines_and_references():
    assert rename_in_loc(LOC, "TAG_old", "TAG_new") == (
        "l_english:\n"
        ' TAG_new: "Old"\n'
        'TAG_new_desc:0 "Mentions TAG_old"\n'
        ' TAG_old_tt: "Do $TAG_new$ or $TAG_new|Y$, not $TAG_old_tt$"\n'
    )


def test_localisation_is_copied_when_something_else_uses_it():
    assert rename_in_loc(LOC, "TAG_old", "TAG_new", copy=True) == (
        "l_english:\n"
        ' TAG_old: "Old"\n'
        ' TAG_new: "Old"\n'
        'TAG_old_desc:0 "Mentions TAG_old"\n'
        'TAG_new_desc:0 "Mentions TAG_old"\n'
        ' TAG_old_tt: "Do $TAG_old$ or $TAG_old|Y$, not $TAG_old_tt$"\n'
    )
    last_line = ' TAG_old: "Old"'
    assert rename_in_loc(last_line, "TAG_old", "TAG_new", copy=True) == (
        ' TAG_old: "Old"\n TAG_new: "Old"'
    )


def test_plan_lists_changed_mod_files_and_keeps_their_encoding(tmp_path):
    event = _write(
        tmp_path, "events/TAG.txt", "a = {\n\thas_completed_focus = TAG_old\n}\n"
    )
    legacy = _write(
        tmp_path,
        "common/decisions/TAG.txt",
        "# café\r\nhas_completed_focus = TAG_old\r\n",
        "latin-1",
    )
    loc = _write(
        tmp_path,
        "localisation/english/TAG_l_english.yml",
        '\ufeffl_english:\n TAG_old: "Old"\n',
    )
    tree = _write(
        tmp_path, "common/national_focus/TAG.txt", "focus = { id = TAG_old }\n"
    )
    _write(tmp_path, "history/countries/TAG.txt", "capital = 1\n")
    _write(tmp_path, "gfx/TAG.txt", "has_completed_focus = TAG_old\n")

    plan = _plan(tmp_path, skip=[tree])

    by_path = {rename.path: rename for rename in plan.files}
    assert set(by_path) == {str(event), str(legacy), str(loc)}
    assert not plan.shared
    change = by_path[str(event)].changes[0]
    assert (change.line, change.text) == (2, "has_completed_focus = TAG_new")
    assert by_path[str(legacy)].encoding == "latin-1"
    assert by_path[str(legacy)].text == "# café\r\nhas_completed_focus = TAG_new\r\n"
    assert by_path[str(loc)].encoding == "utf-8-sig"
    assert by_path[str(loc)].text == 'l_english:\n TAG_new: "Old"\n'


def test_plan_leaves_an_idea_with_the_same_id_its_text(tmp_path):
    _write(tmp_path, "common/ideas/TAG.txt", "ideas = { country = { TAG_old = {} } }")
    loc = _write(tmp_path, "localisation/TAG_l_english.yml", ' TAG_old: "Old"\n')

    plan = _plan(tmp_path)

    assert plan.shared
    assert [file.path for file in plan.files] == [str(loc)]
    assert plan.files[0].text == ' TAG_old: "Old"\n TAG_new: "Old"\n'
    assert [(c.line, c.text) for c in plan.files[0].changes] == [(2, 'TAG_new: "Old"')]


@pytest.mark.parametrize(
    ("relative", "text"),
    [
        ("common/national_focus/other.txt", "focus = { id = TAG_new }"),
        ("localisation/other_l_english.yml", ' TAG_new: "Taken"\n'),
    ],
)
def test_plan_refuses_an_id_the_mod_already_uses(tmp_path, relative, text):
    _write(tmp_path, "events/TAG.txt", "has_completed_focus = TAG_old\n")
    _write(tmp_path, "localisation/TAG_l_english.yml", ' TAG_old: "Old"\n')
    taken = _write(tmp_path, relative, text)

    plan = _plan(tmp_path)

    assert (plan.taken_in, plan.files) == (str(taken), ())


def test_plan_stops_at_a_file_it_cannot_read(tmp_path):
    path = _write(tmp_path, "events/TAG.txt", "has_completed_focus = TAG_old\n")

    with pytest.raises(OSError, match="TAG.txt"):
        plan_focus_rename(
            [str(path)], "TAG_old", "TAG_new", read=lambda _path: (None, None)
        )
