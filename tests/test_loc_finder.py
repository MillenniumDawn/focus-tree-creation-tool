"""Focus text that lives outside the tree's own localisation file."""

from __future__ import annotations

import pytest

from hoi4cm.focus_tree import export_plan
from hoi4cm.focus_tree.export_plan import make_main_export_plan, render_export_plan
from hoi4cm.mod import LocFinder, hydrate_focuses_from_mod
from hoi4cm.models import Focus

HEADER = "l_english:\n"


@pytest.fixture
def mod(tmp_path):
    english = tmp_path / "localisation" / "english"
    (english / "replace").mkdir(parents=True)
    (english / "MD_focus_TST_l_english.yml").write_text(
        HEADER + ' TST_own: "Own"\n TST_own_desc: "Own text"\n', encoding="utf-8-sig"
    )
    (english / "a_other_l_english.yml").write_text(
        HEADER + ' TST_moved: "Plain"\n', encoding="utf-8-sig"
    )
    (english / "replace" / "vanilla_l_english.yml").write_text(
        HEADER
        + ' TST_moved:0 "The \\"Third\\" Rome"\n TST_moved_desc:0 "Moved text"\n',
        encoding="utf-8-sig",
    )
    return tmp_path


def _own(mod):
    return str(mod / "localisation/english/MD_focus_TST_l_english.yml")


def _focus(number, name):
    focus = Focus(id=number)
    focus.name = name
    return focus


def _loc_writes(mod, focuses):
    plan = make_main_export_plan(
        label="tree",
        focus_path=str(mod / "tree.txt"),
        loc_path=_own(mod),
        focuses=focuses,
        tree_info={"tree_id": "TST_tree", "country_tag": "TST"},
        focus_lookup={focus.id: focus for focus in focuses},
        focus_name_lookup={focus.name: focus for focus in focuses},
        mod_root=str(mod),
    )
    writes, count, *_ = render_export_plan(plan)
    return {path: text for path, text, _ in writes if path.endswith(".yml")}, count


def test_the_replace_folder_wins_and_the_own_file_is_left_out(mod):
    found = LocFinder().find(
        str(mod), {"TST_moved", "TST_own", "TST_none"}, exclude=_own(mod)
    )
    assert set(found) == {"TST_moved"}
    assert found["TST_moved"].value == 'The "Third" Rome'
    assert "replace" in found["TST_moved"].path


def test_answers_are_remembered_until_a_file_changes(mod, monkeypatch):
    finder = LocFinder()
    assert finder.find(str(mod), {"TST_new"}) == {}
    reads = []
    real = export_plan.LocFinder.find.__globals__["read_file_with_encoding"]
    monkeypatch.setitem(
        export_plan.LocFinder.find.__globals__,
        "read_file_with_encoding",
        lambda path: reads.append(path) or real(path),
    )
    assert finder.find(str(mod), {"TST_new"}) == {}
    assert reads == []
    (mod / "localisation/english/new_l_english.yml").write_text(
        HEADER + ' TST_new: "New"\n', encoding="utf-8-sig"
    )
    assert finder.find(str(mod), {"TST_new"})["TST_new"].value == "New"


def test_known_keys_cover_other_files_but_need_a_readable_own_file(mod):
    finder = LocFinder()
    keys = {"TST_own", "TST_moved", "TST_none"}
    known = finder.known_keys(str(mod), _own(mod), keys)
    assert known is not None
    assert keys & known == {"TST_own", "TST_moved"}
    assert finder.known_keys(str(mod), str(mod / "none.yml"), keys) is None


def test_import_fills_only_blank_text(mod):
    moved, named = _focus(1, "TST_moved"), _focus(2, "TST_moved")
    named.loc_name = "Mine"
    hydrate_focuses_from_mod(str(mod), [moved, named], exclude=_own(mod))
    assert (moved.loc_name, moved.desc) == ('The "Third" Rome', "Moved text")
    assert (named.loc_name, named.desc) == ("Mine", "Moved text")


def test_export_does_not_repeat_text_another_file_holds(mod):
    focuses = [_focus(1, "TST_own"), _focus(2, "TST_moved")]
    assert _loc_writes(mod, focuses) == ({}, 0)
    hydrate_focuses_from_mod(str(mod), focuses)
    assert _loc_writes(mod, focuses) == ({}, 0)


def test_export_updates_edited_text_in_the_file_that_holds_it(mod):
    moved, new = _focus(1, "TST_moved"), _focus(2, "TST_new")
    hydrate_focuses_from_mod(str(mod), [moved])
    moved.loc_name = "Fourth Rome"
    writes, count = _loc_writes(mod, [moved, new])
    replace = str(mod / "localisation/english/replace/vanilla_l_english.yml")
    assert set(writes) == {_own(mod), replace}
    assert ' TST_moved:0 "Fourth Rome"\n TST_moved_desc:0 "Moved' in writes[replace]
    assert "TST_moved" not in writes[_own(mod)]
    assert "TST_new: " in writes[_own(mod)]
    assert count == 3


def test_comments_and_longer_keys_do_not_define_a_key(tmp_path):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    (folder / "a_l_english.yml").write_text(
        HEADER + ' #KEY: "no"\n KEY_LONG: "no"\n KEY: "yes"\n KEY: "later"\n',
        encoding="utf-8-sig",
    )
    found = LocFinder().find(str(tmp_path), {"KEY", "OTHER"})
    assert {key: text.value for key, text in found.items()} == {"KEY": "yes"}
