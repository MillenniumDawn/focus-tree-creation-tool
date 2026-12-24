"""Each focus goes back to the kind of block it was read from."""

from __future__ import annotations

import re

import pytest

from hoi4cm.focus_tree.build import build_focuses, build_tree_document
from hoi4cm.focus_tree.codec import apply_focus_code, render_focus_block
from hoi4cm.focus_tree.export import export_focus_tree, export_main_tree
from hoi4cm.focus_tree.export_plan import (
    make_extra_export_plan,
    make_main_export_plan,
    render_export_plan,
)
from hoi4cm.focus_tree.parse import parse_focus_tree


def _block(keyword, name, indent="", comment=""):
    return (
        f"{comment}{indent}{keyword} = {{\n{indent}\tid = {name}\n"
        f"{indent}\tx = 1\n{indent}\ty = 1\n{indent}\tcost = 5\n{indent}}}\n"
    )


JOINT = _block("joint_focus", "TST_a") + _block("joint_focus", "TST_b")
MIXED = _block("joint_focus", "TST_a") + _block("shared_focus", "TST_b")
COUNTRY = (
    _block("shared_focus", "TST_above")
    + "focus_tree = {\n\tid = TST_tree\n\tcountry = {\n\t\tfactor = 0\n\t}\n"
    + _block("focus", "TST_in", "\t")
    + "}\n"
    + _block("joint_focus", "TST_below", comment="# below\n")
)


def _load(source):
    parsed = parse_focus_tree(source, "/tmp/tst.txt")
    return parsed, build_focuses(parsed, tree_idx=1)


def _outline(text):
    """``(depth, keyword, id)`` of every focus block."""
    found = re.findall(
        r"^(\t*)(focus|shared_focus|joint_focus) = \{\n\t*id = (\w+)", text, re.M
    )
    return [(len(tabs), keyword, name) for tabs, keyword, name in found]


def _export(parsed, focuses, tree_type, export=export_focus_tree):
    info = build_tree_document(parsed, tree_type, "/tmp/tst.txt").script_info()
    return export(focuses, info, focus_lookup={f.id: f for f in focuses})


@pytest.mark.parametrize("export", [export_focus_tree, export_main_tree])
@pytest.mark.parametrize("source", [JOINT, MIXED, COUNTRY])
def test_export_keeps_every_block_keyword(source, export):
    parsed, focuses = _load(source)
    text = _export(parsed, focuses, "shared", export)
    assert _outline(text) == _outline(source)
    assert ("focus_tree = {" in text) is ("focus_tree" in source)
    assert text.count("#block") == 0


def test_a_comment_stays_with_its_block_below_the_tree():
    parsed, focuses = _load(COUNTRY)
    text = _export(parsed, focuses, "shared", export_main_tree)
    assert "}\n\n# below\njoint_focus = {" in text


@pytest.mark.parametrize(
    ("source", "picked", "expected"),
    [
        (JOINT, "shared", "joint"),
        (JOINT.replace("joint", "shared"), "joint", "shared"),
        (MIXED, "joint", "joint"),
        (COUNTRY, "shared", "shared"),
    ],
)
def test_the_file_decides_the_tree_type(source, picked, expected):
    parsed, _focuses = _load(source)
    assert build_tree_document(parsed, picked, "/tmp/t.txt").tree_type == expected


def test_a_new_focus_follows_the_block_before_it():
    parsed, focuses = _load(JOINT)
    focuses[1]._script_extras = {}
    text = _export(parsed, focuses, "shared", export_main_tree)
    assert _outline(text) == _outline(JOINT)


@pytest.mark.parametrize("extra", ["", "\t\tcustom_key = yes\n"])
@pytest.mark.parametrize("source", [JOINT, MIXED, COUNTRY])
def test_a_code_tab_edit_keeps_the_block_keyword(source, extra):
    parsed, focuses = _load(source)
    lookup = {focus.id: focus for focus in focuses}
    names = {focus.name: focus for focus in focuses}
    for focus in focuses:
        code = render_focus_block(focus, focus_lookup=lookup, focus_name_lookup=names)
        code = code.replace("\t\tcost = 5\n", f"\t\tcost = 7\n{extra}")
        apply_focus_code(focus, code, focus_lookup=lookup)
    text = _export(parsed, focuses, "shared", export_main_tree)
    assert _outline(text) == _outline(source)
    assert text.count("cost = 7") == len(focuses)
    assert text.count("custom_key = yes") == (len(focuses) if extra else 0)


@pytest.mark.parametrize("main", [True, False])
@pytest.mark.parametrize("source", [JOINT, MIXED, COUNTRY])
def test_editing_one_focus_changes_only_its_block(tmp_path, source, main):
    path = tmp_path / "tree.txt"
    path.write_text(source, encoding="utf-8")
    parsed, focuses = _load(source)
    focuses[-1].cost = 9
    common = {
        "label": "tree",
        "focus_path": str(path),
        "focuses": focuses,
        "tree_info": build_tree_document(parsed, "shared", str(path)).script_info(),
        "focus_lookup": {focus.id: focus for focus in focuses},
        "focus_name_lookup": {focus.name: focus for focus in focuses},
    }
    if main:
        plan = make_main_export_plan(loc_path=None, **common)
    else:
        plan = make_extra_export_plan(extra_tree_idx=1, **common)
    writes, _added = render_export_plan(plan)
    text = next(text for written, text, _ in writes if written == str(path))
    assert _outline(text) == _outline(source)
    head = source.rindex("\n", 0, source.index(focuses[-1].name)) + 1
    assert text.startswith(source[:head])
    assert "cost = 9" in text[head:]
