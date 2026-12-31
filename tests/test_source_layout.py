"""Exports keep a focus file's own layout for unchanged focuses (#587)."""

import copy
import re

import pytest

from hoi4cm.core.paths import read_file
from hoi4cm.focus_tree import export_plan
from hoi4cm.focus_tree.build import build_focuses
from hoi4cm.focus_tree.export_plan import make_main_export_plan, render_export_plan
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.focus_tree.source_layout import focus_blocks, merge_focus_file

SOURCE = """focus_tree = {
    id = TST_focus_tree

    country = { factor = 0 }

    # Opening branch
    focus = { id = TST_a  icon = GFX_a  x = 0 y = 0  cost = 5 }


    focus = {
        id = TST_b
        icon = GFX_b
        prerequisite = { focus = TST_a }
        x = 0 y = 1
        cost = 5
        completion_reward = { add_political_power = 50 }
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


def _plan(path, focuses, parsed):
    return make_main_export_plan(
        label="Main",
        focus_path=str(path),
        loc_path=None,
        focuses=focuses,
        tree_info={
            "tree_id": parsed.tree_id,
            "country_tag": "TST",
            "cfp_x": parsed.cfp_x,
            "cfp_y": parsed.cfp_y,
            "country_raw": parsed.country_raw,
            "tree_extras": parsed.tree_extras,
            "shared_focuses": parsed.shared_refs,
            "joint_focuses": parsed.joint_refs,
            "had_wrapper": parsed.had_wrapper,
        },
        focus_lookup={focus.id: focus for focus in focuses},
        focus_name_lookup={focus.name: focus for focus in focuses},
    )


@pytest.fixture
def tree(tmp_path):
    path = tmp_path / "05_TST.txt"
    path.write_text(SOURCE, encoding="utf-8")
    parsed = parse_focus_tree(SOURCE, str(path))
    return path, parsed, build_focuses(parsed, tree_idx=0)


def _written(path, focuses, parsed):
    writes = render_export_plan(_plan(path, focuses, parsed)).writes
    assert [str(written) for written, _text, _encoding in writes] == [str(path)]
    return writes[0][1]


def _by_name(focuses, name):
    return next(focus for focus in focuses if focus.name == name)


def test_an_edited_focus_is_the_only_block_rewritten(tree):
    path, parsed, focuses = tree
    _by_name(focuses, "TST_c").cost = 7

    text = _written(path, focuses, parsed)

    before = SOURCE.split("    focus = {\n        id = TST_c", maxsplit=1)[0]
    assert text.startswith(before)
    assert "cost = 7" in text
    assert "cost = 10" not in text
    assert text.endswith("}\n")


LAID_OUT = """focus_tree = {
    id = TST_focus_tree
    country = { factor = 0 }

    focus = {
        id = TST_a
        icon = GFX_a

        # Keep it next to the capital
        x = 0
        y = 0

        cost = 5 # quick

        available = { has_war = no }

        completion_reward = {
            # Paid once
            add_political_power = 50

            add_stability = 0.05
        }
    }
}
"""


def _edited(tmp_path, edit, newline="\n"):
    path = tmp_path / "05_TST.txt"
    path.write_text(LAID_OUT, encoding="utf-8", newline=newline)
    parsed = parse_focus_tree(read_file(str(path)), str(path))
    focuses = build_focuses(parsed, tree_idx=0)
    edit(focuses[0])
    return _written(path, focuses, parsed)


def test_an_edited_focus_keeps_its_blank_lines_and_comments(tmp_path):
    text = _edited(tmp_path, lambda focus: setattr(focus, "cost", 7))

    assert text == LAID_OUT.replace("cost = 5", "cost = 7")


def test_a_renamed_focus_keeps_its_blank_lines_and_comments(tmp_path):
    text = _edited(tmp_path, lambda focus: setattr(focus, "name", "TST_x"))

    assert text == LAID_OUT.replace("id = TST_a", "id = TST_x")


def test_focuses_renamed_together_keep_their_blank_lines_and_comments(tmp_path):
    """More than half of the second one names itself or the first."""
    source = """focus_tree = {
    id = TST_focus_tree

    # TST_a is the first one.
    # The others need it.

    # Opening branch
    focus = { id = TST_a x = 0 y = 0 cost = 5 }

    focus = {

        id = TST_b
        icon = GFX_b

        x = 0 y = 1 relative_position_id = TST_a

        prerequisite = { focus = TST_a }
        available = { has_completed_focus = TST_a }
        bypass = { has_completed_focus = TST_a }
        completion_reward = {
            # TST_b has none.
            # Not yet.
            log = "[GetDateText]: Focus TST_b"
        }
    }
}
"""
    path = tmp_path / "tree.txt"
    path.write_text(source, encoding="utf-8")
    renamed = re.sub(r"TST_(?=[ab]\b)", "NEW_", source)
    parsed = parse_focus_tree(renamed, str(path))

    assert _written(path, build_focuses(parsed, tree_idx=0), parsed) == renamed


def test_a_renamed_focus_without_a_reward_does_not_get_one(tree):
    path, parsed, focuses = tree
    focus = _by_name(focuses, "TST_c")
    focus.name = "TST_x"
    renamed = SOURCE.replace("TST_c", "TST_x")
    assert _written(path, focuses, parsed) == renamed

    focus.effects = [{"type": "add_political_power", "fields": {"amount": "25"}}]
    before, after = _written(path, focuses, parsed).split("completion_reward = {\n")[
        -2:
    ]
    assert before.count("completion_reward") == 1
    assert "add_political_power = 25\n" in after


def test_a_cleared_condition_takes_only_its_own_line_out(tmp_path):
    text = _edited(tmp_path, lambda focus: setattr(focus, "available_cond", ""))

    assert text == LAID_OUT.replace("\n\n        available = { has_war = no }", "")


def test_a_one_line_block_that_grows_is_spread_over_lines(tmp_path):
    text = _edited(
        tmp_path,
        lambda focus: setattr(
            focus, "available_cond", "has_war = no\nhas_stability > 0.5"
        ),
    )

    before, after = LAID_OUT.split("available = { has_war = no }")
    assert text.startswith(before)
    assert text.endswith(after)
    assert "has_war = no\n" in text
    assert "{ has_war" not in text


def test_a_crlf_file_gets_the_same_edits(tmp_path):
    def edit(focus):
        focus.cost = 7
        focus.available_cond = ""

    text = _edited(tmp_path, edit)
    assert _edited(tmp_path, edit, "\r\n") == text.replace("\n", "\r\n")


def _with_the_first_focus_last(text):
    line = "    focus = { id = TST_a  icon = GFX_a  x = 0 y = 0  cost = 5 }\n"
    assert line in text
    return text.replace(line, "").removesuffix("}\n") + line + "}\n"


@pytest.mark.parametrize(
    "spoil",
    [
        lambda text: text.replace("cost = 7", "cost = 8"),
        lambda text: text.replace("    # Opening branch\n", ""),
        _with_the_first_focus_last,
    ],
)
@pytest.mark.parametrize("both", [False, True])
def test_a_merge_that_is_not_the_tree_is_not_written(tree, monkeypatch, spoil, both):
    path, parsed, focuses = tree
    _by_name(focuses, "TST_c").cost = 7
    merge = export_plan.merge_focus_file

    def spoiled_merge(written, old, new, *, whole=False):
        text = merge(written, old, new, whole=whole)
        return spoil(text) if both or not whole else text

    monkeypatch.setattr(export_plan, "merge_focus_file", spoiled_merge)
    text = _written(path, focuses, parsed)

    assert "\t\tid = TST_c\n" in text and "cost = 7" in text  # as an export has it
    assert ("    # Opening branch\n    focus = { id = TST_a" in text) is not both


def test_a_removed_focus_takes_its_block_and_blank_line_with_it(tree):
    path, parsed, focuses = tree
    focuses.remove(_by_name(focuses, "TST_c"))

    text = _written(path, focuses, parsed)

    assert "TST_c" not in text
    assert text.startswith(
        SOURCE.split("\n\n    focus = {\n        id = TST_c", maxsplit=1)[0]
    )


def test_removing_the_first_focus_keeps_the_layout_of_the_rest(tree):
    path, parsed, focuses = tree
    focuses.remove(_by_name(focuses, "TST_a"))
    _by_name(focuses, "TST_b").prereqs = []

    text = _written(path, focuses, parsed)

    removed = (
        "    focus = { id = TST_a  icon = GFX_a  x = 0 y = 0  cost = 5 }\n",
        "        prerequisite = { focus = TST_a }\n",
    )
    expected = SOURCE
    for line in removed:
        assert line in expected
        expected = expected.replace(line, "")
    # The comment above the focus stays.
    assert text == expected


def test_a_new_focus_does_not_get_the_text_of_a_deleted_one(tree):
    path, parsed, focuses = tree
    commented = SOURCE.replace("cost = 10\n", "cost = 10 # Costly\n")
    path.write_text(commented, encoding="utf-8")
    added = copy.deepcopy(_by_name(focuses, "TST_a"))
    added.id = max(focus.id for focus in focuses) + 1
    added.name = "TST_new"
    focuses[2] = added

    text = _written(path, focuses, parsed)

    assert "id = TST_new" in text
    assert "TST_c" not in text and "# Costly" not in text


def test_a_new_focus_does_not_get_the_comment_above_a_deleted_one(tmp_path):
    path = tmp_path / "tree.txt"
    before, last, after = SOURCE.rpartition("    focus = {\n")
    path.write_text(f"{before}    # Above c\n{last}{after}", encoding="utf-8")
    parsed = parse_focus_tree(read_file(str(path)), str(path))
    focuses = build_focuses(parsed, tree_idx=0)
    added = copy.deepcopy(_by_name(focuses, "TST_a"))
    added.id = max(focus.id for focus in focuses) + 1
    added.name = "TST_new"
    focuses[2] = added

    text = _written(path, focuses, parsed)

    assert text.index("id = TST_new") < text.index("# Above c")


def test_a_new_focus_goes_after_the_focus_before_it(tree):
    path, parsed, focuses = tree
    added = copy.deepcopy(_by_name(focuses, "TST_a"))
    added.id = max(focus.id for focus in focuses) + 1
    added.name = "TST_new"
    added.x = 4
    focuses.insert(1, added)

    text = _written(path, focuses, parsed)

    before, added_text = text.split("\n\n\tfocus = {\n\t\tid = TST_new\n")
    assert before == SOURCE[: SOURCE.index("\n\n\n")]
    assert added_text.endswith(SOURCE[SOURCE.index("\n\n\n") :])


def test_a_changed_tree_header_keeps_the_layout_of_the_file(tree):
    path, parsed, focuses = tree
    plan = _plan(path, focuses, parsed)
    info = dict(plan.tree_info, tree_id="TST_renamed_tree")
    plan = make_main_export_plan(
        label="Main",
        focus_path=str(path),
        loc_path=None,
        focuses=focuses,
        tree_info=info,
        focus_lookup=plan.focus_lookup,
        focus_name_lookup=plan.focus_name_lookup,
    )

    [(_path, text, _encoding)] = render_export_plan(plan).writes

    assert text == SOURCE.replace("id = TST_focus_tree", "id = TST_renamed_tree")


def test_crlf_sources_keep_crlf_in_rewritten_blocks():
    source = (
        "focus_tree = {\r\n\tfocus = { id = A x = 0 }\r\n\tfocus = { id = B }\r\n}\r\n"
    )
    old = (
        "focus_tree = {\n\tfocus = {\n\t\tid = A\n\t}\n\n"
        "\tfocus = {\n\t\tid = B\n\t}\n}"
    )
    new = old.replace("id = B\n", "id = B\n\t\tcost = 3\n")

    merged = merge_focus_file(source, old, new)

    assert merged == (
        "focus_tree = {\r\n\tfocus = { id = A x = 0 }\r\n"
        "\tfocus = {\r\n\t\tid = B\r\n\t\tcost = 3\r\n\t}\r\n}\r\n"
    )


def test_a_whole_focus_can_come_from_the_new_export():
    first = "focus_tree = {\n\tfocus = { id = A x = 0 }\n"
    source = first + "\tfocus = { id = B # Two\n\t\tx = 1 }\n}\n"
    old = (
        "focus_tree = {\n\tfocus = {\n\t\tid = A\n\t\tx = 0\n\t}\n\n"
        "\tfocus = {\n\t\tid = B\n\t\tx = 1\n\t}\n}"
    )
    new = old.replace("x = 1", "x = 3")

    assert merge_focus_file(source, old, new) == source.replace("x = 1", "x = 3")
    assert merge_focus_file(source, old, new, whole=True) == (
        first + "\tfocus = {\n\t\tid = B\n\t\tx = 3\n\t}\n}\n"
    )


@pytest.mark.parametrize(
    "text",
    [
        "focus_tree = { focus = { id = A } focus = { id = A } }",
        "focus_tree = { focus = { x = 1 } }",
        "focus_tree = { focus = { id = A }",
    ],
)
def test_unclear_files_have_no_focus_blocks(text):
    assert focus_blocks(text) is None


def test_focus_blocks_skip_references_strings_and_comments():
    text = (
        "focus_tree = {\n\tshared_focus = X\n\t# focus = { id = C }\n"
        '\tfocus = {\n\t\tid = A\n\t\ttext = "focus = { id = D }"\n'
        "\t\tprerequisite = { focus = B }\n\t}\n}\n"
        "shared_focus = { id = S }\n"
    )

    assert [span[0] for span in focus_blocks(text)] == ["A", "S"]
