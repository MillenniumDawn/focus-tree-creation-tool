"""The names and descriptions of trees: of shared ones, and in other languages."""

from __future__ import annotations

from pathlib import Path

import pytest

from hoi4cm.focus_tree import (
    ExportPlan,
    ExportResult,
    batch_load_trees,
    build_tree_document,
    execute_export_plans,
    loc_file_language,
    localisation_note,
    make_extra_export_plan,
    make_main_export_plan,
)
from hoi4cm.focus_tree.loc import LocTarget
from hoi4cm.mod.localisation import LocFinder
from hoi4cm.mod.workspace_files import WorkspaceFiles
from hoi4cm.models import Baseline, Focus, TreeDocument
from hoi4cm.ui.export_targets import is_loc_file_for, new_loc_file

ENGLISH = """l_english:
 TST_a: "Alpha"
 TST_a_desc: "About alpha"
 TST_b: "Beta"
 TST_b_desc: "About beta"
"""
GERMAN = """l_german:
 TST_a: "Das Alpha"
 TST_a_desc: "Über Alpha"
"""
# The base game has the description.
OTHER = 'l_english:\n TST_c: "Gamma"\n'


class _Mod:
    """A mod with a shared tree, whose names are in two localisation files."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.script = root / "common" / "national_focus" / "union.txt"
        loc = root / "localisation"
        self.english = loc / "english" / "MD_focus_union_l_english.yml"
        self.german = loc / "german" / "MD_focus_union_l_german.yml"
        self.other = loc / "english" / "other_l_english.yml"
        focuses = "".join(
            f"shared_focus = {{\n\tid = TST_{name}\n\tx = {x} y = 0\n\tcost = 5\n}}\n"
            for x, name in enumerate("abc")
        )
        for path, text in (
            (self.script, focuses),
            (self.english, ENGLISH),
            (self.german, GERMAN),
            (self.other, OTHER),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="")

    def load(self, *paths: Path) -> list[tuple[TreeDocument, list[Focus]]]:
        """The trees as "Load All Trees" loads them."""
        results, _stopped = batch_load_trees(
            [(str(path), "shared") for path in paths or (self.script,)],
            [],
            0,
            "TST",
            lambda *_progress: None,
            mod_root=str(self.root),
            loc_language="english",
        )
        return [
            (
                build_tree_document(
                    result["parsed"], "shared", result["path"], result["baseline"]
                ),
                result["new_focuses"],
            )
            for result in results
        ]

    def plan(
        self, tree: TreeDocument, focuses: list[Focus], language: str = "english"
    ) -> ExportPlan:
        target = LocTarget(language)
        folder = self.root / "localisation" / target.dirname()
        return make_extra_export_plan(
            label=tree.metadata.tree_id,
            focus_path=tree.file_path,
            focuses=focuses,
            tree_info=tree.script_info(),
            focus_lookup={focus.id: focus for focus in focuses},
            focus_name_lookup={focus.name: focus for focus in focuses},
            extra_tree_idx=1,
            loc_path=str(folder / target.filename("union")),
            loc_language=language,
            mod_root=str(self.root),
            baseline=tree.baseline,
        )


def _write(*plans: ExportPlan) -> list[ExportResult]:
    results = execute_export_plans(plans, WorkspaceFiles().write_texts)
    assert [result.error for result in results] == [None] * len(plans)
    return results


def _export(tree: TreeDocument, plan: ExportPlan) -> ExportResult:
    [result] = _write(plan)
    tree.baseline.update(result.baseline)
    return result


def _new_focus(focuses: list[Focus], name: str) -> Focus:
    focus = Focus(id=max(other.id for other in focuses) + 1, x=5, y=0)
    focus.name = name
    focus.tree_idx = 1
    focuses.append(focus)
    return focus


@pytest.fixture
def mod(tmp_path):
    return _Mod(tmp_path)


def test_a_loaded_shared_tree_has_its_names(mod):
    replace = mod.english.parent / "replace" / "names_l_english.yml"
    replace.parent.mkdir()
    replace.write_text('l_english:\n TST_b: "The game shows this"\n', "utf-8")
    [(tree, focuses)] = mod.load()
    assert [(focus.loc_name, focus.desc) for focus in focuses] == [
        ("Alpha", "About alpha"),
        ("The game shows this", "About beta"),
        ("Gamma", ""),
    ]
    [(language, texts)] = tree.baseline.read_texts().items()
    assert language == "english" and texts["TST_a_desc"] == "About alpha"
    assert tree.baseline.script(str(mod.script)) == mod.script.read_text("utf-8")


def test_a_tree_from_outside_a_mod_has_no_names(mod):
    results, _stopped = batch_load_trees(
        [(str(mod.script), "shared")], [], 0, "TST", lambda *_progress: None
    )
    assert [focus.loc_name for focus in results[0]["new_focuses"]] == [""] * 3


def test_an_edited_text_changes_where_the_mod_has_it(mod):
    [(tree, focuses)] = mod.load()
    focuses[0].loc_name = "My alpha"
    focuses[2].loc_name = "My gamma"
    result = _export(tree, mod.plan(tree, focuses))
    assert mod.english.read_text("utf-8-sig") == ENGLISH.replace('"Alpha', '"My alpha')
    assert mod.other.read_text("utf-8-sig") == OTHER.replace("Gamma", "My gamma")
    assert sorted(result.written_paths) == [str(mod.english), str(mod.other)]
    assert result.localisation_added == 2
    assert result.loc_path == str(mod.english)
    assert "MD_focus_union_l_english.yml" in localisation_note(result)
    again = _export(tree, mod.plan(tree, focuses))
    assert again.written_paths == () and localisation_note(again) == ""


def test_an_older_project_writes_the_names_typed_into_it(mod):
    [(tree, focuses)] = mod.load()
    # Shared trees were loaded and exported without names then.
    for focus in focuses:
        focus.loc_name = focus.desc = ""
    script = mod.script.read_text("utf-8")
    for baseline in (
        Baseline(),
        Baseline.of(str(mod.script), script),
        Baseline.of(str(mod.script), script, {"english": {}}),
    ):
        tree.baseline = baseline
        focuses[1].loc_name += "My beta "
        _export(tree, mod.plan(tree, focuses))
        assert mod.english.read_text("utf-8-sig") == ENGLISH.replace(
            "Beta", focuses[1].loc_name.strip()
        )
        assert mod.other.read_text("utf-8-sig") == OTHER
        assert len(list(mod.english.parent.iterdir())) == 2
        assert list(tree.baseline.texts(str(mod.root))) == ["english"]


def test_a_new_focus_gets_its_texts_next_to_the_others(mod):
    [(tree, focuses)] = mod.load()
    _new_focus(focuses, "TST_new_one").desc = "About the new one"
    result = _export(tree, mod.plan(tree, focuses))
    text = mod.english.read_text("utf-8-sig")
    assert text.startswith(ENGLISH) and "Focuses - union#" in text
    assert ' TST_new_one: "Tst New One"\n' in text
    assert ' TST_new_one_desc: "About the new one"\n' in text
    # TST_c came without a description.
    assert "TST_c" not in text and result.localisation_added == 2


def test_a_new_tree_does_not_follow_a_focus_of_another(mod):
    [(tree, focuses)] = mod.load()
    tree.file_path = str(mod.script.with_name("league.txt"))
    for name in ("TST_new", "TST_newer"):
        _new_focus(focuses, name)
    result = _export(tree, mod.plan(tree, focuses))
    # The mod has texts of the copied focuses, but the tree is not in it yet.
    assert result.loc_path == str(mod.english.with_name("union_l_english.yml"))
    assert mod.english.read_text("utf-8-sig") == ENGLISH
    text = Path(result.loc_path).read_text("utf-8-sig")
    assert "TST_newer_desc" in text and "TST_a" not in text


def test_a_text_that_someone_else_changed_stays(mod):
    [(tree, focuses)] = mod.load()
    mod.english.write_text(ENGLISH.replace("Beta", "Theirs"), encoding="utf-8")
    focuses[0].desc = "Mine"
    result = _export(tree, mod.plan(tree, focuses))
    assert result.changed_elsewhere == (str(mod.english),)
    text = mod.english.read_text("utf-8-sig")
    assert "Theirs" in text and "Mine" in text


def test_an_undone_deletion_of_a_text_is_no_edit(mod):
    [(tree, focuses)] = mod.load()
    focuses[1].desc = ""
    _export(tree, mod.plan(tree, focuses))
    mod.english.write_text(ENGLISH.replace("About beta", "Theirs"), encoding="utf-8")
    focuses[1].desc = "About beta"
    assert _export(tree, mod.plan(tree, focuses)).written_paths == ()


def test_a_tree_without_a_text_gets_a_file_with_its_name(mod):
    for path in (mod.english, mod.other):
        path.unlink()
    [(tree, focuses)] = mod.load()
    assert _export(tree, mod.plan(tree, focuses)).written_paths == ()
    focuses[0].loc_name = "Mine"
    result = _export(tree, mod.plan(tree, focuses))
    path = mod.english.with_name("union_l_english.yml")
    assert result.loc_path == str(path)
    lines = path.read_text("utf-8-sig").splitlines()
    assert lines[0] == "l_english:"
    assert [line for line in lines if "TST_" in line] == [' TST_a: "Mine"']


def test_several_trees_look_through_the_localisation_once(mod, monkeypatch):
    second = mod.script.with_name("league.txt")
    second.write_text("shared_focus = { id = TST_d x = 0 y = 0 }", "utf-8")
    searches: list[set[str]] = []
    find = LocFinder.find

    def counted(self, mod_root, keys, **options):
        searches.append(set(keys))
        return find(self, mod_root, keys, **options)

    monkeypatch.setattr(LocFinder, "find", counted)
    trees = mod.load(mod.script, second)
    assert len(searches) == 1
    trees[0][1][2].loc_name = "My gamma"
    _write(*(mod.plan(tree, focuses) for tree, focuses in trees))
    assert len(searches) == 2 and {"TST_a", "TST_d_desc"} < searches[1]
    assert "My gamma" in mod.other.read_text("utf-8-sig")


def test_trees_of_two_mods_stay_apart(tmp_path):
    mods = [_Mod(tmp_path / name) for name in ("one", "two")]
    plans = []
    for mod in mods:
        [(tree, focuses)] = mod.load()
        focuses[0].loc_name = f"Alpha of {mod.root.name}"
        plans.append(mod.plan(tree, focuses))
    _write(*plans)
    for mod in mods:
        text = mod.english.read_text("utf-8-sig")
        assert text == ENGLISH.replace("Alpha", f"Alpha of {mod.root.name}")


@pytest.mark.parametrize("tree_type", ["main", "shared"])
def test_an_export_in_another_language_leaves_translations_alone(mod, tree_type):
    [(tree, focuses)] = mod.load()
    focuses[1].desc = "My beta text"

    def plan(language: str) -> ExportPlan:
        if tree_type == "shared":
            return mod.plan(tree, focuses, language)
        shared = mod.plan(tree, focuses, language)
        assert shared.loc_path is not None
        return make_main_export_plan(
            label="Main",
            focus_path=str(mod.script),
            loc_path=shared.loc_path,
            finds_loc_file=True,
            focuses=focuses,
            tree_info={**tree.script_info(), "country_tag": "TST"},
            focus_lookup=shared.focus_lookup,
            focus_name_lookup=shared.focus_name_lookup,
            loc_language=language,
            mod_root=str(mod.root),
            baseline=tree.baseline,
        )

    result = _export(tree, plan("german"))
    text = mod.german.read_text("utf-8-sig")
    assert text.startswith(GERMAN)
    assert f"Focuses - {'TST' if tree_type == 'main' else 'union'}#" in text
    # The ones that German doesn't have, and the edit.
    assert ' TST_b: "Beta"\n' in text and ' TST_c: "Gamma"\n' in text
    assert ' TST_b_desc: "My beta text"\n' in text
    assert result.loc_path == str(mod.german)
    assert result.changed_elsewhere == ()
    assert mod.english.read_text("utf-8-sig") == ENGLISH

    # The translations are still no edits, and the edit is still one for English.
    assert _export(tree, plan("german")).written_paths == ()
    _export(tree, plan("english"))
    assert "My beta text" in mod.english.read_text("utf-8-sig")
    assert mod.german.read_text("utf-8-sig") == text


def test_a_translator_can_change_what_the_app_wrote(mod):
    [(tree, focuses)] = mod.load()
    focuses[0].loc_name = "Mein Alpha"
    _export(tree, mod.plan(tree, focuses, "german"))
    text = mod.german.read_text("utf-8-sig").replace("Mein Alpha", "Unser Alpha")
    mod.german.write_text(text, encoding="utf-8")
    result = _export(tree, mod.plan(tree, focuses, "german"))
    assert result.written_paths == ()
    assert result.changed_elsewhere == (str(mod.german),)

    focuses[0].loc_name = "Mein neues Alpha"
    _export(tree, mod.plan(tree, focuses, "german"))
    assert mod.german.read_text("utf-8-sig") == text.replace(
        "Unser Alpha", "Mein neues Alpha"
    )


@pytest.mark.parametrize("known", ["the first file", "only the texts"])
def test_an_export_to_a_new_file_leaves_translations_alone(mod, known):
    [(tree, focuses)] = mod.load()
    if known == "only the texts":  # as in a project of a tree outside the mod
        tree.baseline = Baseline(known_texts=tree.baseline.known_texts)
    tree.file_path = str(mod.script.with_name("copy.txt"))
    focuses[1].desc = "Meins"
    result = _export(tree, mod.plan(tree, focuses, "german"))
    assert mod.german.read_text("utf-8-sig") == GERMAN
    assert result.loc_path == str(mod.german.with_name("union_l_german.yml"))
    text = Path(result.loc_path).read_text("utf-8-sig")
    assert ' TST_b_desc: "Meins"\n' in text and "TST_a" not in text
    # The base game has the description of TST_c.
    assert ("TST_c_desc" in text) is (known == "only the texts")


def test_a_text_can_go_back_to_what_it_was_before_an_export_to_a_copy(mod):
    [(tree, focuses)] = mod.load()
    for name, file in (("Mine", "copy.txt"), ("Alpha", mod.script.name)):
        focuses[0].loc_name = name
        tree.file_path = str(mod.script.with_name(file))
        _export(tree, mod.plan(tree, focuses))
        text = ENGLISH.replace('"Alpha"', f'"{name}"')
        assert mod.english.read_text("utf-8-sig") == text


@pytest.mark.parametrize("file", ["union.txt", "new.txt"])
@pytest.mark.parametrize("order", ["original first", "copy first"])
def test_a_copy_for_another_mod_has_its_own_texts(tmp_path, order, file):
    mod, other = _Mod(tmp_path / "one"), _Mod(tmp_path / "two")
    [(tree, focuses)] = mod.load()
    paths = {mod: mod.script, other: other.script.with_name(file)}
    for text in ("Mine", "Newer", "Alpha"):
        focuses[0].loc_name = text
        for target in (mod, other) if order == "original first" else (other, mod):
            tree.file_path = str(paths[target])
            result = _export(tree, target.plan(tree, focuses))
            expected = ENGLISH.replace('"Alpha"', f'"{text}"')
            assert target.english.read_text("utf-8-sig") == expected
            assert result.changed_elsewhere == ()

    # What someone changes in one of them stays there.
    theirs = ENGLISH.replace("Beta", "Theirs")
    mod.english.write_text(theirs, encoding="utf-8")
    focuses[0].loc_name = "Last"
    for target in (other, mod):
        tree.file_path = str(paths[target])
        _export(tree, target.plan(tree, focuses))
    last = theirs.replace('"Alpha"', '"Last"')
    assert mod.english.read_text("utf-8-sig") == last
    assert "Theirs" not in other.english.read_text("utf-8-sig")


def test_an_edit_that_is_exported_is_no_edit_for_a_translation(mod):
    [(tree, focuses)] = mod.load()
    focuses[0].loc_name = "Mine"
    _export(tree, mod.plan(tree, focuses))
    assert _export(tree, mod.plan(tree, focuses, "german")).changed_elsewhere == ()
    assert ' TST_a: "Das Alpha"\n' in mod.german.read_text("utf-8-sig")


def test_an_edit_goes_to_the_text_that_the_game_shows(mod):
    replace = mod.english.parent / "replace" / "names_l_english.yml"
    replace.parent.mkdir()
    replace.write_text('l_english:\n TST_b: "Shown"\n', "utf-8")
    [(tree, focuses)] = mod.load()
    result = _export(tree, mod.plan(tree, focuses))
    assert result.written_paths == () and result.changed_elsewhere == ()

    focuses[0].loc_name = "My alpha"
    focuses[1].loc_name = "My beta"
    _export(tree, mod.plan(tree, focuses))
    assert replace.read_text("utf-8-sig") == 'l_english:\n TST_b: "My beta"\n'
    # The tree's own file has the text as well, but the game doesn't show it.
    assert mod.english.read_text("utf-8-sig") == ENGLISH.replace('"Alpha', '"My alpha')
    assert mod.load()[0][1][1].loc_name == "My beta"


def test_the_name_or_the_header_of_a_file_says_its_language():
    assert loc_file_language("mod/localisation/german/Names_l_German.yml") == "german"
    assert loc_file_language("mod/names_l_braz_por.yml") == "braz_por"
    assert loc_file_language("mod/names_l_braz_por.yml", GERMAN) == "braz_por"
    assert loc_file_language("mod/localisation/german/names.yml") == ""
    assert loc_file_language("names.yml", f"\ufeff# Names\n{GERMAN}") == "german"
    assert loc_file_language("names.yml", ' TST_a: "l_german: no"\n') == ""


def test_a_file_takes_only_texts_in_its_own_language(mod):
    # The files of Millennium Dawn have a few names like this one.
    misnamed = mod.english.with_name("MD_focus_MON_I_english.yml")
    mod.english.rename(misnamed)
    empty = mod.english.with_name("names.yml")
    empty.write_text("", encoding="utf-8")
    assert is_loc_file_for(str(misnamed), "english")
    assert not is_loc_file_for(str(misnamed), "german")
    assert is_loc_file_for(str(empty), "german")
    assert not is_loc_file_for(str(mod.english), "english")  # it is gone


def test_new_texts_go_into_the_mod_of_the_focus_file(mod, monkeypatch):
    german = LocTarget("german")
    expected = mod.german.with_name("union_l_german.yml")
    loaded = mod.root / "submod"
    asked: list[str] = []

    def ask(**options) -> str:
        asked.append(options["initialfile"])
        return "/chosen.yml" if len(asked) == 1 else ""

    monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", ask)
    for mod_root in (str(mod.root), str(loaded), None):
        assert new_loc_file(str(mod.script), "union", mod_root, german) == (
            str(mod.root),
            str(expected),
        )
    # The loaded mod has no localisation yet, and is in the folder of another one.
    script = loaded / "common" / "national_focus" / "union.txt"
    in_loaded = loaded / "localisation" / "german" / "union_l_german.yml"
    assert new_loc_file(str(script), "union", str(loaded), german) == (
        str(loaded),
        str(in_loaded),
    )
    outside = mod.root / "elsewhere" / "common" / "national_focus" / "union.txt"
    (mod.root / "common").rename(mod.root / "elsewhere")
    outside.parent.mkdir(parents=True)  # a mod also has a folder for localisation
    assert new_loc_file(str(outside), "union", str(loaded), german) == (
        str(loaded),
        str(in_loaded),
    )
    assert not asked
    assert new_loc_file(str(outside), "union", None, german) == (None, "/chosen.yml")
    assert asked == ["union_l_german.yml"]
    # Without an answer, it goes next to the focus file.
    assert new_loc_file(str(outside), "union", None, german) == (
        None,
        str(outside.with_name("union_l_german.yml")),
    )
