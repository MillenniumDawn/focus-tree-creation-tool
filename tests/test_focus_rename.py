"""Renaming focus ids in the loaded trees and in mod files."""

import re

import pytest
from builders import rename_prefix

from hoi4cm.focus_tree.build import build_focuses
from hoi4cm.focus_tree.export import export_main_tree
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.focus_tree.rename import (
    LoadedRename,
    Renames,
    defined_focuses,
    focus_changes,
    left_in_mod,
    rename_in_script,
    rename_problem,
    tree_changes,
)
from hoi4cm.mod.focus_references import (
    plan_focus_rename,
    reference_files,
    rename_in_loc,
)
from hoi4cm.models import EditorWorkspace, Focus, FocusDocument, TreeDocument

ONE = Renames({"TAG_old": "TAG_new"})
# Two focuses swap their ids, and a third one has an id that starts like another.
SEVERAL = Renames({"TAG_a": "TAG_b", "TAG_b": "TAG_a", "TAG_a_c": "TAG_x"})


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


def _plan(root, renames=ONE, skip=(), exported=()):
    files = reference_files(str(root), skip=[str(path) for path in skip])
    return plan_focus_rename(files, renames, exported=exported)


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

    assert rename_in_script(script, ONE) == (renamed, set())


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
    found = {"TAG_old"} if shared else set()
    assert rename_in_script(script, ONE) == (script, found)


def test_several_ids_are_renamed_at_once():
    script = """a = { has_completed_focus = TAG_a add_ideas = TAG_b }
b = { has_completed_focus = TAG_b } # TAG_a, TAG_a_c
c = { log = "Focus TAG_a_c" has_completed_focus = TAG_a_d }
"""

    assert rename_in_script(script, SEVERAL) == (
        """a = { has_completed_focus = TAG_b add_ideas = TAG_b }
b = { has_completed_focus = TAG_a } # TAG_b, TAG_x
c = { log = "Focus TAG_x" has_completed_focus = TAG_a_d }
""",
        {"TAG_b"},
    )


def test_defined_focuses_leave_out_references_and_events():
    script = """focus = { icon = X id = TAG_a prerequisite = { focus = TAG_b } }
shared_focus = { id = "TAG_c" completion_reward = { country_event = { id = TAG_d } } }
"""

    assert list(defined_focuses(script)) == ["TAG_a", "TAG_c"]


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

    changes = focus_changes([target, other, untouched], ONE)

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
    kept = focus_changes([other], ONE, keep_text={"TAG_old"})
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

    info |= tree_changes(info, ONE)
    for focus in focuses:
        for field, value in focus_changes([focus], ONE).get(focus.id, {}).items():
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


def _loc(text, renames=ONE, **options):
    """The renamed text, once its list of changes was compared with it."""
    renamed, changes = rename_in_loc(text, renames, **options)
    lines = renamed.split("\n")
    for change in changes:
        if change.text.startswith("- "):
            assert change.text[2:] in map(str.strip, text.split("\n"))
        else:
            assert lines[change.line - 1].strip() == change.text
    return renamed


def test_localisation_moves_the_focus_lines_and_references():
    assert _loc(LOC) == (
        "l_english:\n"
        ' TAG_new: "Old"\n'
        'TAG_new_desc:0 "Mentions TAG_old"\n'
        ' TAG_old_tt: "Do $TAG_new$ or $TAG_new|Y$, not $TAG_old_tt$"\n'
    )


def test_localisation_of_several_ids():
    text = ' TAG_a: "A"\n TAG_b: "After $TAG_a$"\n TAG_a_c_desc: "$TAG_a_c$"\n'

    assert _loc(text, SEVERAL) == (
        ' TAG_b: "A"\n TAG_a: "After $TAG_b$"\n TAG_x_desc: "$TAG_x$"\n'
    )
    assert _loc(text, SEVERAL, shared={"TAG_a"}) == (
        ' TAG_a: "A"\n TAG_b: "A"\n TAG_a: "After $TAG_a$"\n TAG_x_desc: "$TAG_x$"\n'
    )


def test_localisation_that_an_export_wrote_under_the_new_id_stays():
    exported = {"TAG_new": "Old", "TAG_new_desc": "Another text"}

    renamed, changes = rename_in_loc(LOC, ONE, exported=exported)

    assert renamed == (
        "l_english:\n"
        'TAG_old_desc:0 "Mentions TAG_old"\n'
        ' TAG_old_tt: "Do $TAG_new$ or $TAG_new|Y$, not $TAG_old_tt$"\n'
    )
    assert [change.text for change in changes] == [
        '- TAG_old: "Old"',
        'TAG_old_tt: "Do $TAG_new$ or $TAG_new|Y$, not $TAG_old_tt$"',
    ]
    assert _loc(LOC, exported=exported, shared={"TAG_old"}) == LOC


def test_localisation_is_copied_when_something_else_uses_it():
    assert _loc(LOC, shared={"TAG_old"}) == (
        "l_english:\n"
        ' TAG_old: "Old"\n'
        ' TAG_new: "Old"\n'
        'TAG_old_desc:0 "Mentions TAG_old"\n'
        'TAG_new_desc:0 "Mentions TAG_old"\n'
        ' TAG_old_tt: "Do $TAG_old$ or $TAG_old|Y$, not $TAG_old_tt$"\n'
    )
    last_line = ' TAG_old: "Old"'
    assert _loc(last_line, shared={"TAG_old"}) == (' TAG_old: "Old"\n TAG_new: "Old"')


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
    assert plan.shared == set()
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

    assert plan.shared == {"TAG_old"}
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

    assert (plan.taken, plan.taken_in, plan.files) == ("TAG_new", str(taken), ())


def test_plan_takes_the_texts_of_an_exported_id_for_those_of_the_focus(tmp_path):
    loc = _write(
        tmp_path, "localisation/TAG_l_english.yml", ' TAG_old: "Old"\n TAG_new: "Old"\n'
    )
    german = _write(tmp_path, "localisation/TAG_l_german.yml", ' TAG_old: "Alt"\n')

    plan = _plan(tmp_path, exported={"TAG_new"})

    assert {file.path: file.text for file in plan.files} == {
        str(loc): ' TAG_new: "Old"\n',
        str(german): ' TAG_new: "Alt"\n',
    }


def test_shared_text_follows_another_focus_that_moves(tmp_path):
    _write(tmp_path, "events/TAG.txt", "add_ideas = OLD_a")
    _write(
        tmp_path,
        "localisation/TAG_l_english.yml",
        ' OLD_a: "After $OLD_b$"\n OLD_b: "B"\n',
    )
    renames = Renames.of_prefix(["OLD_a", "OLD_b"], "OLD_", "NEW_")

    (file,) = _plan(tmp_path, renames).files

    assert file.text == (
        ' OLD_a: "After $NEW_b$"\n NEW_a: "After $NEW_b$"\n NEW_b: "B"\n'
    )
    assert [change.line for change in file.changes] == [1, 2, 3]


def test_bulk_rename_stops_before_reusing_a_shared_key(tmp_path):
    _write(tmp_path, "events/TAG.txt", "add_ideas = TAG_new_a")
    loc = _write(
        tmp_path,
        "localisation/TAG_l_english.yml",
        ' TAG_a: "A"\n TAG_new_a: "Shared"\n',
    )
    renames = Renames.of_prefix(["TAG_a", "TAG_new_a"], "TAG_", "TAG_new_")

    plan = _plan(tmp_path, renames)

    assert (plan.taken, plan.taken_in, plan.files) == ("TAG_new_a", str(loc), ())


def test_plan_swaps_two_ids_that_the_mod_has(tmp_path):
    texts = {
        "common/national_focus/x.txt": "focus = { id = TAG_a }\nfocus = { id = TAG_b }",
        "localisation/TAG_l_english.yml": ' TAG_a: "a"\n TAG_b: "b"\n',
    }
    paths = {str(_write(tmp_path, name, text)): text for name, text in texts.items()}
    swap = Renames({"TAG_a": "TAG_b", "TAG_b": "TAG_a"})

    plan = _plan(tmp_path, swap)

    assert {file.path: file.text for file in plan.files} == {
        path: re.sub("TAG_[ab]", lambda name: swap[name[0]], text)
        for path, text in paths.items()
    }


def test_plan_stops_at_a_file_it_cannot_read(tmp_path):
    path = _write(tmp_path, "events/TAG.txt", "has_completed_focus = TAG_old\n")

    with pytest.raises(OSError, match="TAG.txt"):
        plan_focus_rename([str(path)], ONE, read=lambda _path: (None, None))


def _workspace(*focuses):
    return EditorWorkspace(focuses=FocusDocument(focuses))


def test_loaded_rename_tells_what_changes_before_it_does():
    workspace = _workspace(
        _focus(1, "TAG_old"),
        _focus(2, "TAG_other", available_cond="has_completed_focus = TAG_old"),
        _focus(3, "TAG_third"),
    )
    extra = TreeDocument()
    extra.metadata.country_raw = "has_completed_focus = TAG_old"
    workspace.extra_trees.append(extra)
    workspace.main_tree.tree_extras = {"shortcut": {"target": "TAG_old"}}

    rename = LoadedRename(workspace, ONE)

    assert (rename.touched, rename.in_trees) == ({1, 2}, True)
    assert workspace.focuses[1].name == "TAG_old"
    rename.apply()
    assert workspace.focuses[1].name == "TAG_new"
    assert workspace.focuses[2].available_cond == "has_completed_focus = TAG_new"
    assert extra.metadata.country_raw == "has_completed_focus = TAG_new"
    assert workspace.main_tree.tree_extras == {"shortcut": {"target": "TAG_new"}}


def test_an_edit_of_a_focus_goes_in_before_its_new_id():
    edited = _focus(1, "TAG_old", effects=["log = TAG_old"])
    other = _focus(2, "TAG_other", bypass_cond="has_completed_focus = TAG_old")
    workspace = _workspace(edited, other)

    rename = LoadedRename(workspace, ONE, edited=edited)
    edited.name = "TAG_new"
    edited.available_cond = "NOT = { has_completed_focus = TAG_old }"
    rename.apply()

    assert (rename.touched, rename.in_trees) == ({1, 2}, False)
    assert edited.available_cond == "NOT = { has_completed_focus = TAG_new }"
    assert other.bypass_cond == "has_completed_focus = TAG_new"


def test_an_edit_leaves_script_alone_that_can_mean_another_focus():
    edited = _focus(1, "TAG_old", cancel_cond="has_completed_focus = TAG_old")
    same_id = _focus(2, "TAG_old")
    other = _focus(3, "TAG_other", bypass_cond="has_completed_focus = TAG_old")

    rename = LoadedRename(_workspace(edited, same_id, other), ONE, edited=edited)
    edited.name = "TAG_new"
    rename.apply()

    assert rename.touched == {1}
    assert edited.cancel_cond == "has_completed_focus = TAG_new"
    assert same_id.name == "TAG_old"
    assert other.bypass_cond == "has_completed_focus = TAG_old"


def test_an_edit_that_keeps_the_id_touches_only_its_focus():
    edited = _focus(1, "TAG_old")
    other = _focus(2, "TAG_other", bypass_cond="has_completed_focus = TAG_old")
    renames = Renames.of_one("TAG_old", "TAG_old")

    rename = LoadedRename(_workspace(edited, other), renames, edited=edited)

    assert (rename.touched, rename.in_trees) == ({1}, False)


def test_the_document_knows_which_ids_the_files_of_the_mod_still_have():
    document = FocusDocument((_focus(1, "TAG_old"), _focus(2, "TAG_unwritten")))
    workspace = EditorWorkspace(focuses=document)
    mod_ids = ["TAG_old", "TAG_new", "TAG_elsewhere"]

    both = Renames({"TAG_old": "TAG_new", "TAG_unwritten": "TAG_y"})
    LoadedRename(workspace, both).apply(mod_ids)
    document.touch()
    assert left_in_mod(document) == ONE

    LoadedRename(workspace, Renames({"TAG_new": "TAG_newer"})).apply(mod_ids)
    document.touch()
    assert left_in_mod(document) == {"TAG_old": "TAG_newer"}

    LoadedRename(workspace, Renames({"TAG_newer": "TAG_old"})).apply(mod_ids)
    document.touch()
    assert left_in_mod(document) == {}

    document.load([_focus(1, "TAG_next")])
    assert document.names_in_mod == {}


def test_a_new_prefix_leaves_ids_alone_that_only_contain_it():
    document = FocusDocument(
        (_focus(1, "OLD_a"), _focus(2, "OLD_OLD_b"), _focus(3, "X_OLD_c"))
    )

    rename_prefix(document, "OLD_", "NEW_")

    assert list(document.names) == ["NEW_a", "NEW_OLD_b", "X_OLD_c"]
