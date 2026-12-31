"""An export keeps what someone else changed in the mod after the tree was opened."""

from __future__ import annotations

import base64
import copy
import json
import zlib
from collections.abc import Sequence
from pathlib import Path

import pytest

from hoi4cm.core.paths import read_file
from hoi4cm.focus_tree import (
    build_focuses,
    build_tree_document,
    execute_export_plans,
    focus_texts,
    kept_changes_note,
    make_extra_export_plan,
    make_main_export_plan,
    parse_focus_tree,
)
from hoi4cm.focus_tree.export_plan import ExportResult
from hoi4cm.focus_tree.parse import NO_REWARD_KEY
from hoi4cm.mod import hydrate_focuses_from_mod
from hoi4cm.mod.workspace_files import WorkspaceFiles
from hoi4cm.models import Baseline, Focus, FocusDocument, KnownFile, TreeDocument

TREE = """focus_tree = {
    id = TST_focus_tree

    country = { factor = 0 }

    # Opening branch
    focus = { id = TST_a  icon = GFX_a  x = 0 y = 0  cost = 5 }


    focus = {
        id = TST_b
        icon = GFX_b
        prerequisite = { focus = TST_a }
        x = 0 y = 1
        cost = 5 # quick

        available = { has_war = no }
        completion_reward = {
            # Paid once
            add_political_power = 50
        }
    }

    focus = {
        id = TST_c
        icon = GFX_c
        x = 2
        y = 0
        cost = 10
    }
}
"""
LOC = """l_english:
 TST_a: "Alpha"
 TST_a_desc: "About alpha"
 TST_b: "Beta"
 TST_b_desc: "About beta"
 TST_c: "Gamma"
 TST_c_desc: "About gamma"
"""
TST_C = TREE[TREE.index("\n    focus = {\n        id = TST_c") : -2]
TST_NEW = TST_C.replace("TST_c", "TST_new").replace("x = 2", "x = 4")


class _OpenTree:
    """A mod with one focus tree, and that tree as the app has it."""

    def __init__(self, root: Path, tree_type: str = "main", script: str = TREE) -> None:
        self.root = root
        self.script = root / "common" / "national_focus" / "05_TST.txt"
        self.loc = root / "localisation" / "english" / "TST_focus_l_english.yml"
        for path, text in ((self.script, script), (self.loc, LOC)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="")
        self.tree = TreeDocument()
        self.focuses: list[Focus] = []
        self.open(tree_type)

    def open(self, tree_type: str, others: Sequence[Focus] = ()) -> None:
        self.others = others
        path = str(self.script)
        raw = read_file(path) or ""
        parsed = parse_focus_tree(raw, path)
        self.focuses = build_focuses(
            parsed, tree_idx=int(tree_type != "main"), existing_focuses=others
        )
        hydrate_focuses_from_mod(str(self.root), self.focuses)
        baseline = Baseline.of(path, raw, {"english": focus_texts(self.focuses)})
        self.tree = build_tree_document(parsed, tree_type, path, baseline)

    def focus(self, name: str) -> Focus:
        return next(focus for focus in self.focuses if focus.name == name)

    def add(self, name: str) -> Focus:
        focus = copy.deepcopy(self.focus("TST_c"))
        focus.id = max(other.id for other in self.focuses) + 1
        focus.name = name
        self.focuses.append(focus)
        return focus

    def change(self, old: str, new: str, path: Path | None = None) -> None:
        """What someone else does to a file."""
        path = path or self.script
        text = path.read_text(encoding="utf-8")
        assert text.count(old) == 1
        path.write_text(text.replace(old, new), encoding="utf-8", newline="")

    def export(self, language: str = "english") -> ExportResult:
        tree_info = {**self.tree.script_info(), "country_tag": "TST"}
        loaded = [*self.others, *self.focuses]
        by_id = {focus.id: focus for focus in loaded}
        by_name = {focus.name: focus for focus in loaded}
        if self.tree.tree_type == "main":
            plan = make_main_export_plan(
                label="Main",
                focus_path=str(self.script),
                loc_path=str(self.loc),
                focuses=self.focuses,
                tree_info=tree_info,
                mod_root=str(self.root),
                loc_language=language,
                baseline=self.tree.baseline,
                focus_lookup=by_id,
                focus_name_lookup=by_name,
            )
        else:
            plan = make_extra_export_plan(
                label="Extra",
                focus_path=str(self.script),
                focuses=self.focuses,
                tree_info=tree_info,
                extra_tree_idx=1,
                baseline=self.tree.baseline,
                focus_lookup=by_id,
                focus_name_lookup=by_name,
            )
        [result] = execute_export_plans([plan], WorkspaceFiles().write_texts)
        if result.ok:
            self.tree.baseline.update(result.baseline)
        return result

    def written(self) -> str:
        """The focus file after an export that has to work."""
        result = self.export()
        assert result.error is None
        return self.script.read_text(encoding="utf-8")


@pytest.fixture
def opened(tmp_path):
    return _OpenTree(tmp_path)


def test_the_edits_of_both_sides_are_in_the_file(opened):
    opened.change("cost = 5 }", "cost = 6 }")
    opened.focus("TST_c").cost = 11
    result = opened.export()
    assert opened.script.read_text(encoding="utf-8") == TREE.replace(
        "cost = 5 }", "cost = 6 }"
    ).replace("cost = 10", "cost = 11")
    assert result.changed_elsewhere == (str(opened.script),)


@pytest.mark.parametrize(
    "old, new",
    [
        ("cost = 5 # quick", "cost = 5 # slow"),
        ("has_war = no", "has_war = yes"),
        ("            # Paid once\n", ""),
        ("add_political_power = 50\n", "add_political_power = 50\n            x = 1\n"),
        ("        icon = GFX_b\n", "        icon = GFX_b\n        cancelable = no\n"),
    ],
)
def test_a_focus_can_change_on_both_sides(opened, old, new):
    opened.change(old, new)
    opened.focus("TST_b").y = 3
    assert opened.written() == TREE.replace(old, new).replace(
        "x = 0 y = 1", "x = 0 y = 3"
    )


@pytest.mark.parametrize("folder", ["common/national_focus", "history/other"])
def test_a_project_opened_before_its_mod_knows_its_file(opened, folder):
    opened.tree.baseline.known[0].path = f"{folder}/05_TST.txt"
    opened.change("cost = 5 }", "cost = 6 }")
    opened.focus("TST_c").cost = 11
    is_known = folder.startswith("common")
    assert ("cost = 6 }" in opened.written()) is is_known


def test_an_edited_focus_that_moved_out_of_the_tree_is_not_there_twice(opened):
    outside = TST_C.replace("focus =", "shared_focus =")
    text = TREE.replace(TST_C, "") + outside
    opened.script.write_text(text, encoding="utf-8")
    opened.focus("TST_c").cost = 11
    assert "can't be combined" in str(opened.export().error)
    assert opened.script.read_text(encoding="utf-8") == text


def test_a_focus_block_keeps_the_kind_that_others_gave_it(tmp_path):
    script = "shared_focus = {\n\tid = TST_c\n\tx = 1\n\ty = 1\n\tcost = 5\n}\n"
    opened = _OpenTree(tmp_path, "shared", script)
    opened.change("shared_focus", "joint_focus")
    opened.focus("TST_c").cost = 7
    expected = script.replace("shared_focus", "joint_focus").replace("= 5", "= 7")
    assert opened.written() == expected


@pytest.mark.parametrize("is_edited", [False, True])
def test_a_reference_to_another_tree_is_no_edit(tmp_path, is_edited):
    opened = _OpenTree(tmp_path)
    other = Focus(id=99, x=7, y=3)
    other.name = "TST_far"
    here = "        x = 0 y = 1\n"
    placed = here + "        relative_position_id = TST_far\n"
    script = TREE.replace(here, placed).replace("focus = TST_a", "focus = TST_far")
    opened.script.write_text(script, encoding="utf-8")
    opened.open("main", others=[other])
    assert (opened.focus("TST_b").x, opened.focus("TST_b").y) == (7, 4)

    opened.change("x = 0 y = 1", "x = 5 y = 1")
    if is_edited:
        opened.focus("TST_b").cost = 9
    text = opened.script.read_text(encoding="utf-8")
    assert opened.written() == text.replace(
        "cost = 5 #", f"cost = {9 if is_edited else 5} #"
    )


def test_the_value_from_here_counts_when_both_changed_it(opened):
    opened.change("cost = 10", "cost = 20")
    opened.focus("TST_c").cost = 30
    assert opened.written() == TREE.replace("cost = 10", "cost = 30")
    assert opened.export().changed_elsewhere == ()


def test_a_focus_added_elsewhere_stays(opened):
    opened.change(TST_C, TST_C + TST_NEW)
    opened.focus("TST_c").cost = 11
    assert opened.written() == TREE.replace(TST_C, TST_C + TST_NEW).replace(
        "x = 2\n        y = 0\n        cost = 10",
        "x = 2\n        y = 0\n        cost = 11",
    )


def test_a_focus_added_here_goes_into_the_changed_file(opened):
    opened.change("cost = 10", "cost = 20")
    opened.add("TST_new")
    text = opened.written()
    assert text.startswith(TREE.replace("cost = 10", "cost = 20")[:-3])
    assert text.count("id = TST_new") == 1


def test_each_side_can_add_a_focus(opened):
    opened.change(TST_C, TST_C + TST_NEW)
    opened.add("TST_mine")
    text = opened.written()
    assert TST_C in text and TST_NEW in text
    assert text.count("id = TST_mine") == text.count("id = TST_new") == 1


@pytest.mark.parametrize("place", ["    # Opening branch\n", TST_C])
def test_a_focus_added_on_both_sides_is_there_once(opened, place):
    theirs = TST_NEW.replace("cost = 10", "cost = 10 # theirs")
    opened.change(place, place + theirs)
    opened.add("TST_new").x = 6
    text = opened.written()
    assert text.count("id = TST_new") == 1
    assert "x = 6" in text and "x = 4" not in text
    assert "cost = 10 # theirs" in text


def test_a_focus_deleted_elsewhere_stays_deleted_unless_it_was_edited(opened):
    opened.change(TST_C, "")
    opened.focus("TST_a").cost = 6
    assert opened.written() == TREE.replace(TST_C, "").replace(
        "cost = 5 }", "cost = 6 }"
    )
    opened.focus("TST_c").cost = 11
    text = opened.written()
    assert text.count("id = TST_c") == 1 and "cost = 11" in text


def test_each_side_can_delete_one_of_two_similar_focuses(tmp_path):
    opened = _OpenTree(tmp_path, script=TREE.replace(TST_C, TST_C + TST_NEW))
    opened.change(TST_NEW, "")
    opened.focuses.remove(opened.focus("TST_c"))
    assert opened.written() == TREE.replace(TST_C, "")


def test_a_focus_deleted_here_is_deleted_with_what_changed_in_it(opened):
    opened.change("cost = 10", "cost = 20")
    opened.focuses.remove(opened.focus("TST_c"))
    assert opened.written() == TREE.replace(TST_C, "")


def test_a_focus_renamed_here_keeps_what_changed_in_it(opened):
    opened.change("cost = 5 # quick", "cost = 6 # slow")
    opened.focus("TST_b").name = "TST_mine"
    assert opened.written() == TREE.replace(
        "cost = 5 # quick", "cost = 6 # slow"
    ).replace("TST_b", "TST_mine")


def test_a_focus_renamed_elsewhere_gets_the_edits(opened):
    opened.change("id = TST_b", "id = TST_theirs")
    opened.focus("TST_b").cost = 6
    result = opened.export()
    assert opened.script.read_text(encoding="utf-8") == TREE.replace(
        "TST_b", "TST_theirs"
    ).replace("cost = 5 #", "cost = 6 #")
    assert result.changed_elsewhere == (str(opened.script),)


def test_a_focus_renamed_on_both_sides_has_the_name_from_here(opened):
    opened.change("id = TST_b", "id = TST_theirs")
    opened.focus("TST_b").name = "TST_mine"
    assert opened.written() == TREE.replace("TST_b", "TST_mine")


def test_a_focus_renamed_alike_on_both_sides_is_there_once(opened):
    opened.change("id = TST_b", "id = TST_both")
    opened.focus("TST_b").name = "TST_both"
    result = opened.export()
    assert opened.script.read_text(encoding="utf-8") == TREE.replace(
        "TST_b", "TST_both"
    )
    assert result.changed_elsewhere == ()


@pytest.mark.parametrize(
    "typed", ["FILTER_A  FILTER_B", "FILTER_A,FILTER_B", "{ FILTER_A FILTER_B }"]
)
def test_search_filters_change_one_line_however_they_are_typed(tmp_path, typed):
    old, new = "search_filters = { FILTER_A }", "search_filters = { FILTER_A FILTER_B }"
    script = TREE.replace("cost = 10\n", f"cost = 10\n        {old}\n")
    opened = _OpenTree(tmp_path, script=script)
    opened.focus("TST_c").search_filters = typed
    assert opened.written() == script.replace(old, new)
    # The next export has nothing to do.
    opened.focus("TST_c").search_filters = "FILTER_A FILTER_B"
    assert opened.written() == script.replace(old, new)


def test_a_focus_with_two_lines_of_search_filters_can_be_edited(tmp_path):
    lines = "        search_filters = { A }\n        search_filters = { B }\n"
    script = TREE.replace("cost = 10\n", f"cost = 10\n{lines}")
    opened = _OpenTree(tmp_path, script=script)
    opened.focus("TST_c").x = 5
    assert opened.written() == script.replace("x = 2", "x = 5")
    opened.focus("TST_c").search_filters += " C"
    assert opened.written() == script.replace("x = 2", "x = 5").replace(
        lines, "        search_filters = { A B C }\n"
    )


def test_a_focus_with_a_repeated_field_can_be_edited(tmp_path):
    script = TREE.replace("cost = 10\n", "cost = 10\n        cost = 7\n")
    opened = _OpenTree(tmp_path, script=script)
    assert opened.focus("TST_c").cost == 10
    opened.focus("TST_c").cost = 12
    assert opened.written() == script.replace("cost = 10", "cost = 12")


def test_a_copy_with_the_new_name_of_a_focus_does_not_replace_it(opened):
    # They renamed TST_c, and a copy of it has that name here.
    opened.change("id = TST_c", "id = TST_new")
    opened.add("TST_new")
    opened.focus("TST_c").cost = 11
    text = opened.written()
    assert text.count("id = TST_new") == text.count("id = TST_c") == 1


def test_a_changed_file_keeps_the_way_it_writes_a_focus(tmp_path):
    # An export has a block for each.
    both = "        mutually_exclusive = { focus = TST_a focus = TST_b }\n"
    opened = _OpenTree(
        tmp_path, script=TREE.replace("cost = 10\n", f"cost = 10\n{both}")
    )
    opened.change("cost = 10", "cost = 20")
    opened.focus("TST_b").name = "TST_renamed"
    text = opened.written()
    assert "cost = 20" in text
    assert "TST_b" not in text and text.count("focus = TST_renamed") == 1


def test_the_settings_of_a_tree_can_change_on_both_sides(opened):
    opened.change(
        "id = TST_focus_tree\n", "id = TST_focus_tree\n    shared_focus = X\n"
    )
    opened.tree.metadata.tree_id = "TST_renamed"
    assert opened.written() == TREE.replace(
        "id = TST_focus_tree\n", "id = TST_renamed\n    shared_focus = X\n"
    )


def test_an_export_without_edits_leaves_a_changed_file_alone(opened):
    opened.change("cost = 10", "cost = 20 }")  # even with a brace too much
    result = opened.export()
    assert result.ok and result.written_paths == ()
    assert result.changed_elsewhere == (str(opened.script),)


def test_edits_that_are_in_the_file_already_are_no_change_elsewhere(opened):
    opened.change("cost = 10", "cost = 11")
    opened.focus("TST_c").cost = 11
    result = opened.export()
    assert (result.written_paths, result.changed_elsewhere) == ((), ())


def test_later_exports_keep_the_changes_too(opened):
    opened.change("cost = 5 }", "cost = 6 }")
    opened.focus("TST_c").cost = 11
    opened.export()
    opened.change("has_war = no", "has_war = yes")
    opened.focus("TST_c").cost = 12
    assert opened.written() == (
        TREE.replace("cost = 5 }", "cost = 6 }")
        .replace("has_war = no", "has_war = yes")
        .replace("cost = 10", "cost = 12")
    )


def test_an_undone_edit_goes_back_after_an_export(opened):
    opened.change("cost = 5 }", "cost = 6 }")
    opened.focus("TST_c").cost = 11
    before = opened.tree.copy()  # as the undo stack keeps it
    opened.export()
    opened.tree = before
    opened.focus("TST_c").cost = 10
    assert opened.written() == TREE.replace("cost = 5 }", "cost = 6 }")


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("opened_with", ["\n", "\r\n"])
def test_the_file_keeps_its_line_ends(tmp_path, opened_with, newline):
    opened = _OpenTree(tmp_path, script=TREE.replace("\n", opened_with))
    changed = TREE.replace("cost = 5 }", "cost = 6 }")
    opened.script.write_text(changed, encoding="utf-8", newline=newline)
    opened.focus("TST_c").cost = 11
    opened.focus("TST_b").available_cond = "has_war = yes\nhas_stability > 0.5"
    opened.add("TST_new")
    opened.export()
    data = opened.script.read_bytes()
    assert data.count(b"\r\n") == (data.count(b"\n") if newline == "\r\n" else 0)
    text = data.decode().replace("\r\n", "\n")
    assert "cost = 6 }" in text and "cost = 11" in text
    assert "    }\n\n\tfocus = {\n\t\tid = TST_new\n" in text


def test_other_line_ends_alone_are_no_change(opened):
    opened.script.write_text(TREE, encoding="utf-8", newline="\r\n")
    result = opened.export()
    assert (result.written_paths, result.changed_elsewhere) == ((), ())


@pytest.mark.parametrize(
    "old, new",
    [
        ("id = TST_c", "id = TST_a"),
        ("        id = TST_c\n", ""),
    ],
)
def test_a_file_that_cannot_be_combined_is_left_alone(opened, old, new):
    opened.change(old, new)
    broken = opened.script.read_text(encoding="utf-8")
    opened.focus("TST_a").cost = 6
    result = opened.export()
    assert "has changed since you opened the tree" in str(result.error)
    assert opened.script.read_text(encoding="utf-8") == broken


@pytest.mark.parametrize("before_import", [True, False])
@pytest.mark.parametrize(
    "old, new, line",
    [
        ("= 50\n        }", "= 50\n", "completion_reward = {"),
        ("= 50\n", "= 50 }\n", "add_political_power = 50 }"),
        ("{ has_war = no }", "{ has_war = no", "available = { has_war = no"),
        ("{ has_war = no }", "has_war = no }", "available = has_war = no }"),
        ("{ has_war = no }", '{ tag = "GER }', 'available = { tag = "GER }'),
        ("cost = 5 # quick", "cost = 5 } # quick", "cost = 5 } # quick"),
        (
            "country = { factor = 0 }",
            "country = { factor = 0",
            "country = { factor = 0",
        ),
        ("cost = 10\n    }\n}\n", "cost = 10\n    }\n", "focus_tree = {"),
        ("cost = 10\n    }\n}\n", "cost = 10\n    }\n}\n}\n", "cost = 10 } } }"),
    ],
)
def test_nothing_is_written_to_a_file_with_an_unmatched_brace(
    tmp_path, old, new, line, before_import
):
    broken = TREE.replace(old, new)
    opened = _OpenTree(tmp_path, script=broken if before_import else TREE)
    opened.script.write_text(broken, encoding="utf-8", newline="")
    unedited = opened.export()
    assert unedited.ok and unedited.written_paths == ()
    opened.focus("TST_a").cost = 6

    def refused() -> str:
        error = str(opened.export().error)
        assert opened.script.read_bytes() == broken.encode("utf-8")
        return error

    assert "unmatched brace or quote" in refused()
    assert f"\n{line}\n" in refused()
    # The edit goes into the file as soon as the brace is right.
    opened.script.write_text(TREE, encoding="utf-8", newline="")
    assert opened.written() == TREE.replace("cost = 5 }", "cost = 6 }")


def test_a_project_without_a_baseline_leaves_a_broken_file_alone(tmp_path):
    opened = _OpenTree(tmp_path, script=TREE.replace("= 50\n", "= 50 }\n"))
    opened.tree.baseline.known.clear()  # As in one from an older version.
    unedited = opened.export()
    assert unedited.ok and unedited.written_paths == ()
    opened.focus("TST_a").cost = 6
    assert "\nadd_political_power = 50 }\n" in str(opened.export().error)
    opened.script.unlink()
    assert "cost = 6" in opened.written()


@pytest.mark.parametrize("text", [None, "", "\n"])
def test_a_deleted_or_emptied_file_gets_the_whole_tree(opened, text):
    opened.script.unlink()
    if text is not None:
        opened.script.write_text(text, encoding="utf-8")
    written = opened.written()
    assert all(f"id = {name}" in written for name in ("TST_a", "TST_b", "TST_c"))


def test_a_tree_from_an_older_project_is_compared_with_the_file(opened):
    opened.tree.baseline.known.clear()
    opened.change("cost = 10", "cost = 20")
    assert opened.written() == TREE
    opened.change("cost = 10", "cost = 20")
    assert opened.export().written_paths == ()


def test_an_older_project_adds_no_reward_to_a_focus_without_one(opened):
    for focus in opened.focuses:  # Older versions didn't tell them apart.
        getattr(focus, "_script_extras", {}).pop(NO_REWARD_KEY, None)
    assert opened.export().written_paths == ()
    opened.focus("TST_c").cost = 11
    expected = TREE.replace("cost = 10", "cost = 11")
    assert opened.written() == expected

    effect = {"type": "add_political_power", "fields": {"amount": "25"}}
    opened.focus("TST_c").effects = [effect]
    before, reward = opened.written().split("cost = 11\n")
    assert expected.startswith(before)
    assert (
        reward.split()
        == (
            'completion_reward = { log = "[GetDateText]: [Root.GetName]: Focus TST_c" '
            "add_political_power = 25 } } }"
        ).split()
    )


# Positions as the biggest trees of Millennium Dawn have them.
BETWEEN_CELLS = """focus_tree = {
	id = TST_focus_tree
	focus = {
		id = TST_a
		x = 5
		y = 1
	}
	focus = {
		id = TST_b
		relative_position_id = TST_a
		x = 3
		y = 1.5
		cost = 5
	}
	focus = {
		id = TST_c
		relative_position_id = TST_b
		x = -4.5
		y = 1
		cost = 10
	}
}
"""


def _move(opened: _OpenTree, name: str, x: float, y: float) -> None:
    document = FocusDocument(opened.focuses)
    assert document.move(opened.focus(name).id, x, y, allow_occupied=True)


@pytest.fixture(params=["main", "shared"])
def between_cells(request, tmp_path):
    """A function that opens the tree above from ``script``."""

    def open_tree(script: str = BETWEEN_CELLS) -> _OpenTree:
        if request.param == "shared":
            _wrapper, script = script[:-2].split("tree\n")
            script = script.replace("\tfocus =", "shared_focus =")
        return _OpenTree(tmp_path, request.param, script)

    return open_tree


def test_a_focus_between_two_cells_moves_by_whole_cells(between_cells):
    opened = between_cells()
    script = opened.script.read_text(encoding="utf-8")
    assert opened.export().written_paths == ()
    assert (opened.focus("TST_c").x, opened.focus("TST_c").y) == (3.5, 3.5)

    for place, x, y in (((8, 2.5), 0, 0), ((4.5, 5.5), -3.5, 3), ((8, 4.5), 0, 2)):
        _move(opened, "TST_c", *place)
        assert opened.written() == script.replace(
            "x = -4.5\n\t\ty = 1", f"x = {x}\n\t\ty = {y}"
        )


@pytest.fixture(params=["released", "pre-release"])
def older_project(request, between_cells):
    """The tree above in a project of an older version of the app.

    That took 0 for both x and y when one of them has a decimal. Only a pre-release
    knows what the file held.
    """
    script = between_cells().script.read_text(encoding="utf-8")
    opened = between_cells(
        BETWEEN_CELLS.replace("x = 3\n\t\ty = 1.5", "x = 0\n\t\ty = 0").replace(
            "x = -4.5\n\t\ty = 1", "x = 0\n\t\ty = 0"
        )
    )
    opened.script.write_text(script, encoding="utf-8", newline="")
    opened.tree.decimals_lost = True
    opened.tree.baseline = Baseline.of(str(opened.script), script)
    if request.param == "released":
        opened.tree.baseline.known.clear()
    return opened


def test_an_older_project_leaves_positions_with_decimals_alone(older_project):
    script = older_project.script.read_text(encoding="utf-8")
    assert older_project.export().written_paths == ()
    older_project.focus("TST_c").cost = 11
    script = script.replace("cost = 10", "cost = 11")
    assert older_project.written() == script
    older_project.focus("TST_c").name = "TST_new"
    assert older_project.written() == script.replace("TST_c", "TST_new")


@pytest.mark.parametrize(("dx", "dy"), [(2, 0), (0, 3), (-1, 1)])
def test_a_focus_moved_in_an_older_project_is_where_the_canvas_has_it(
    older_project, dx, dy
):
    script = older_project.script.read_text(encoding="utf-8")
    assert older_project.focus("TST_b").x == older_project.focus("TST_c").x == 5
    _move(older_project, "TST_c", 5 + dx, 1 + dy)
    assert older_project.written() == script.replace(
        "x = -4.5\n\t\ty = 1", f"x = {dx}\n\t\ty = {dy}"
    )


def test_a_focus_moved_to_0_0_in_an_older_project_had_no_decimal(older_project):
    _move(older_project, "TST_a", 0, 0)
    top, rest = older_project.written().split("TST_b", 1)
    assert "x = 0\n\t\ty = 0" in top and "x = -4.5\n\t\ty = 1" in rest


def test_the_canvas_of_an_older_project_tells_only_a_move_in_the_main_tree(
    older_project,
):
    """In another tree, an offset for the country puts a focus there."""
    script = older_project.script.read_text(encoding="utf-8")
    older_project.focus("TST_c").x += 3
    if older_project.tree.tree_type == "main":
        script = script.replace("x = -4.5\n\t\ty = 1", "x = 3\n\t\ty = 0")
    assert older_project.written() == script


def test_a_shared_tree_keeps_changes_too(tmp_path):
    script = "shared_focus = {\n\tid = TST_c\n\tcost = 10\n\tx = 1 y = 1\n}\n"
    other = "shared_focus = {\n\tid = TST_d\n\tcost = 5\n}\n"
    opened = _OpenTree(tmp_path, "shared", script + other)
    opened.change("cost = 5", "cost = 6")
    opened.focus("TST_c").cost = 11
    assert opened.written() == (script + other).replace("= 10", "= 11").replace(
        "cost = 5", "cost = 6"
    )


def _texts(opened) -> str:
    return opened.loc.read_text(encoding="utf-8-sig")


def test_a_text_changed_elsewhere_stays(opened):
    opened.change("About alpha", "Their text", opened.loc)
    opened.focus("TST_b").desc = "My text"
    result = opened.export()
    assert result.localisation_added == 1
    assert result.changed_elsewhere == (str(opened.loc),)
    assert _texts(opened) == LOC.replace("About alpha", "Their text").replace(
        "About beta", "My text"
    )
    assert opened.export().written_paths == ()


def test_a_text_changed_after_an_export_stays(opened):
    opened.focus("TST_a").desc = "My text"
    opened.export()
    opened.change("My text", "Their text", opened.loc)
    assert opened.export().written_paths == ()


def test_spaces_around_a_name_are_no_edit(opened):
    opened.change('"Alpha"', '" Alpha "', opened.loc)
    opened.open("main")
    opened.focus("TST_a").loc_name = "Alpha"  # The form of a focus takes them off.
    opened.change('" Alpha "', '"Theirs"', opened.loc)
    assert opened.export().written_paths == ()


def test_a_focus_without_a_name_gets_one_as_before(opened):
    opened.change(' TST_a: "Alpha"\n', "", opened.loc)
    opened.open("main")
    opened.export()
    assert " TST_a: " in _texts(opened)


def test_a_text_that_both_changed_is_the_one_from_here(opened):
    opened.change('"Alpha"', '"Theirs"', opened.loc)
    opened.focus("TST_a").loc_name = "Mine"
    result = opened.export()
    assert ' TST_a: "Mine"\n' in _texts(opened)
    assert result.changed_elsewhere == ()


def test_a_text_removed_elsewhere_is_not_added_again_unless_it_was_edited(opened):
    opened.change(' TST_a: "Alpha"\n TST_a_desc: "About alpha"\n', "", opened.loc)
    opened.export()
    assert "TST_a" not in _texts(opened)
    opened.focus("TST_a").desc = "New text"
    opened.export()
    assert ' TST_a_desc: "New text"\n' in _texts(opened)
    assert "Alpha" not in _texts(opened)


@pytest.fixture
def other_loc(opened):
    """Another localisation file, which has a text of the tree."""
    line = ' TST_c_desc: "About gamma"\n'
    opened.change(line, "", opened.loc)
    path = opened.root / "localisation" / "english" / "other_l_english.yml"
    path.write_text("l_english:\n" + line, encoding="utf-8")
    opened.open("main")
    return path


def test_a_text_in_another_file_stays_as_someone_else_left_it(opened, other_loc):
    opened.change("About gamma", "Their text", other_loc)
    result = opened.export()
    assert result.written_paths == ()
    assert result.changed_elsewhere == (str(other_loc),)
    opened.focus("TST_c").desc = "My text"
    assert opened.export().written_paths == (str(other_loc),)
    assert "My text" in other_loc.read_text(encoding="utf-8-sig")


def test_a_deleted_localisation_file_is_written_again(opened, other_loc):
    opened.loc.unlink()
    opened.change("About gamma", "Their text", other_loc)
    result = opened.export()
    assert result.written_paths == (str(opened.loc),)
    lines = _texts(opened).splitlines()
    assert [line for line in lines if line.startswith(" TST")] == [
        ' TST_a: "Alpha"',
        ' TST_a_desc: "About alpha"',
        ' TST_b: "Beta"',
        ' TST_b_desc: "About beta"',
        ' TST_c: "Gamma"',
    ]


def test_the_texts_of_one_language_are_all_new_in_another(opened):
    folder = opened.root / "localisation" / "french"
    folder.mkdir()
    opened.loc = folder / "TST_focus_l_french.yml"
    opened.loc.write_text("l_french:\n", encoding="utf-8-sig")
    opened.export(language="french")
    assert ' TST_a: "Alpha"\n' in _texts(opened)
    assert ' TST_b_desc: "About beta"\n' in _texts(opened)


def test_an_export_to_a_copy_does_not_forget_the_file(opened):
    original, copied = opened.script, opened.script.with_name("copy.txt")
    opened.script = copied
    opened.export()
    opened.focus("TST_b").available_cond = "has_war = yes"
    for opened.script in (original, copied):
        text = opened.script.read_text(encoding="utf-8")
        opened.change("cost = 10", "cost = 12")
        assert opened.written() == text.replace("cost = 10", "cost = 12").replace(
            "has_war = no", "has_war = yes"
        )


def test_the_file_a_tree_was_read_from_is_never_forgotten():
    baseline = Baseline.of("tree.txt", "as read")
    numbers = (1, 1, 0, 2, 3, 4, 5, 3, 6)
    for count, number in enumerate(numbers):
        name = f"copy{number}.txt" if number else "tree.txt"
        baseline.update(Baseline.of(name, f"export {count}"))
        assert baseline.script(name) == f"export {count}"
    assert [file.path for file in baseline.known] == [
        "tree.txt",
        "copy5.txt",
        "copy3.txt",
        "copy6.txt",
    ]


def test_a_script_belongs_to_one_file_and_texts_to_one_mod(tmp_path):
    read = {"english": {"TST_a": "Älpha"}}
    baseline = Baseline.of(str(tmp_path / "a.txt"), "focus_tree = {}", read)
    same = str(tmp_path / "folder" / ".." / "a.txt")
    assert baseline.script(same) == "focus_tree = {}"
    assert baseline.script(str(tmp_path / "b.txt")) is None
    assert baseline.texts(str(tmp_path)) == {}

    written = {"english": {"TST_a": "Mine"}, "german": {"TST_a": "Meins"}}
    copy = Baseline.of(str(tmp_path / "b.txt"), "copy", written, place=str(tmp_path))
    baseline.update(copy)
    assert baseline.script(same) == "focus_tree = {}"
    assert baseline.read_texts() == read
    assert baseline.texts(str(tmp_path / "folder" / "..")) == written
    assert baseline.texts_in("english") == [{"TST_a": "Älpha"}, {"TST_a": "Mine"}]
    assert baseline.texts_in("german") == [{"TST_a": "Meins"}]
    assert Baseline().script("") is None and Baseline().read_texts() == {}


def test_a_baseline_of_a_pre_release_has_the_texts_beside_the_script():
    data = json.dumps(["focus_tree = {}", {"TST_a": "Älpha"}, "english"])
    packed = base64.b64encode(zlib.compress(data.encode())).decode()
    baseline = Baseline([KnownFile("a.txt", packed)])
    texts = {"english": {"TST_a": "Älpha"}}
    assert baseline.script("a.txt") == "focus_tree = {}"
    assert baseline.read_texts() == texts
    written = {"english": {"TST_a": "Mine"}}
    baseline.update(Baseline.of("a.txt", "new", written, place="mod"))
    assert (baseline.script("a.txt"), baseline.read_texts()) == ("new", texts)
    assert baseline.texts_in("english") == [*texts.values(), *written.values()]


@pytest.mark.parametrize("packed", ["no base64", "bm8gemxpYg==", "eJyLBgAAXgBe"])
def test_a_broken_baseline_counts_as_none(packed):
    baseline = Baseline([KnownFile("a.txt", packed)], [KnownFile("", packed)])
    assert baseline.script("a.txt") is None
    assert baseline.read_texts() == baseline.texts("") == {}


def test_the_note_names_each_changed_file_once(opened):
    assert kept_changes_note([opened.export()]) == ""
    opened.change("cost = 10", "cost = 20")
    result = opened.export()
    note = kept_changes_note([result, result])
    assert note.count("05_TST.txt") == 1
    assert note.startswith("\n\nThese files have changed")
