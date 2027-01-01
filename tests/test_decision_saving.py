"""Save to Mod of the Decision Maker, when its files change while it is open."""

import json
import os
from tkinter import messagebox
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.mod.index import ModIndex
from hoi4cm.mod.workspace_files import WorkspaceFiles
from hoi4cm.wizards import _saves
from hoi4cm.wizards._generators import generate_decisions_file
from hoi4cm.wizards._session import Autosave
from hoi4cm.wizards.decision import files as decision_files
from hoi4cm.wizards.decision import window as decision_window
from hoi4cm.wizards.decision.edited_code import apply_decisions_code
from hoi4cm.wizards.decision.history import DecisionHistory
from hoi4cm.wizards.decision.records import (
    DecisionFiles,
    dedup_decision_state,
    new_category_record,
    new_decision_record,
)

DECISIONS = """# Economy
TST_economy = {
	# about one
	TST_one = {
		cost = 10 # price
		complete_effect = { add_stability = 0.1 }
	}

	TST_two = {
		cost = 20
	}
}
"""
CATEGORIES = """# Defined here
TST_economy = {
	icon = economy # small
}

TST_other = { icon = other }
"""
# The same files after someone else has worked on them.
CHANGED_DECISIONS = (
    DECISIONS.replace("cost = 20", "cost = 25")
    .replace("\t\tcomplete_effect", "\t\tfire_only_once = yes\n\t\tcomplete_effect")
    .replace("\tTST_two", "\tTST_three = {\n\t\tcost = 3\n\t}\n\n\tTST_two")
    + "\nTST_army = {\n\tTST_four = {\n\t\tcost = 4\n\t}\n}\n"
)
CHANGED_CATEGORIES = CATEGORIES.replace(
    "economy # small", "economy # small\n\tpriority = 5"
).replace("icon = other", "icon = changed")
TEXTS = """l_english:
 TST_economy: "Old economy"
 TST_economy_desc: "Old text"
 TST_other: "Old other"
 TST_one:0 "Old one" # note
"""
# Another decisions file, for the second category.
MORE_DECISIONS = "TST_other = {\n\tTST_five = {\n\t\tcost = 5\n\t}\n}\n"


class _Session:
    """A Decision Maker window without its widgets, and the files of its mod."""

    def __init__(self, root, monkeypatch):
        self.root = root
        self.decisions = root / "common" / "decisions" / "TST.txt"
        self.categories = root / "common" / "decisions" / "categories" / "TST.txt"
        self.asked: list[str] = []
        self.answers: list[bool] = []
        self.summaries: list[str] = []
        monkeypatch.setattr(messagebox, "askyesno", self._answer)
        for name in ("showinfo", "showerror"):
            monkeypatch.setattr(messagebox, name, self._show)
        monkeypatch.setattr(
            decision_files, "run_bg", lambda _win, work, done, _failed: done(work())
        )
        self.window = self.open()

    def _show(self, _title, text, **_kw):
        self.summaries.append(text)

    def _answer(self, title, *_args, **_kw):
        """Answer a question with the next of the answers, or with yes."""
        self.asked.append(title)
        return self.answers.pop(0) if self.answers else True

    def open(self, mod=None):
        """Another window, on the same mod or another one."""
        index = ModIndex()
        index.root = str(mod or self.root)
        window = decision_window.DecisionWizard.__new__(decision_window.DecisionWizard)
        vars(window).update(
            app=SimpleNamespace(
                index=index,
                app_config=AppConfig(),
                note_mod_file_written=lambda _path: None,
                edit_loc_file="",
                edit_scripted_loc_file="",
            ),
            win=None,
            form=SimpleNamespace(
                save=lambda: None,
                show_selected=lambda: None,
                show_field=lambda _keys: None,
            ),
            code=SimpleNamespace(apply=lambda: True),
            files=DecisionFiles(),
            cats=[],
            decs=[],
            selected=(None, None),
            history=DecisionHistory(),
            autosave_path=str(self.root / "autosave.json"),
            show_status=lambda _text: None,
            refresh=lambda: None,
            open_new=lambda _kind, _uid: None,
        )
        window.file_actions = decision_files.DecisionFileActions(window)
        window._autosave = Autosave(Mock(), window.autosave_path, window._session)
        return window

    def write(self, decisions=DECISIONS, categories=CATEGORIES):
        for path, text in ((self.decisions, decisions), (self.categories, categories)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="")

    def load(self, *paths):
        """Import files together, or else the decisions file."""
        picked = [str(path) for path in paths or [self.decisions]]
        self.window.file_actions._import(picked)

    def write_more(self):
        """Add a second pair of files, for the category TST_other."""
        more = [
            path.with_name("more.txt") for path in (self.decisions, self.categories)
        ]
        economy, other = CATEGORIES.split("\n\nTST_other")
        for path, text in zip(
            [*more, self.categories],
            [MORE_DECISIONS, "TST_other" + other, economy + "\n"],
            strict=True,
        ):
            path.write_text(text, encoding="utf-8")
        return more

    def restore(self, mod=None, is_older=False):
        """Close the window and open one that restores its autosave.

        An older version of the app left the files out of the autosave.
        """
        self.window.autosave()
        path = self.window.autosave_path
        self.window = self.open(mod)
        if is_older:
            with open(path, encoding="utf-8") as file:
                saved = json.load(file)
            del saved["files"]
            with open(path, "w", encoding="utf-8") as file:
                json.dump(saved, file)
        self.window._offer_autosave(self.window._read_autosave())
        self.asked.clear()

    def add(self):
        """Add a category with one decision, as the buttons do."""
        category = {**new_category_record(), "cat_id": "TST_new"}
        decision = {**new_decision_record(category["uid"]), "dec_id": "TST_first"}
        self.window.cats.append(category)
        self.window.decs.append(decision)
        return category, decision

    def delete(self, *categories):
        """Delete categories and their decisions, as the button does."""
        gone = [cat["uid"] for cat in categories]
        self.window.set_records(
            [cat for cat in self.window.cats if cat["uid"] not in gone],
            [dec for dec in self.window.decs if dec["cat_uid"] not in gone],
        )

    def files(self):
        """The contents of every file of the mod."""
        paths = [path for path in self.root.rglob("*") if path.is_file()]
        return {path: path.read_bytes() for path in paths}

    def decision(self, dec_id):
        return next(dec for dec in self.window.decs if dec["dec_id"] == dec_id)

    def save(self):
        """Save to the mod; returns the texts of both files."""
        self.window.file_actions.save_to_mod()
        return self.read(self.decisions), self.read(self.categories)

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8", newline="") as file:
            return file.read()


@pytest.fixture
def session(tmp_path, monkeypatch):
    """The Decision Maker with the files of a mod imported."""
    session = _Session(tmp_path / "mod10", monkeypatch)
    session.write()
    session.load()
    return session


def test_a_save_keeps_what_others_changed_in_the_files(session):
    session.write(CHANGED_DECISIONS, CHANGED_CATEGORIES)
    session.decision("TST_one")["cost"] = "99"
    session.window.cats[0]["picture"] = "GFX_new"

    assert session.save() == (
        CHANGED_DECISIONS.replace("cost = 10 #", "cost = 99 #"),
        CHANGED_CATEGORIES.replace("# small", "# small\n\tpicture = GFX_new"),
    )
    assert not session.asked


def test_an_unedited_save_changes_nothing(session):
    session.write(CHANGED_DECISIONS, CHANGED_CATEGORIES)
    assert session.save() == (CHANGED_DECISIONS, CHANGED_CATEGORIES)
    assert "TST.txt" not in session.summaries[0]


def test_an_edit_replaces_a_change_to_the_same_value(session):
    session.write(CHANGED_DECISIONS)
    session.decision("TST_two")["cost"] = "99"
    decisions, _categories = session.save()
    assert decisions == CHANGED_DECISIONS.replace("cost = 25", "cost = 99")


def test_an_edit_someone_else_has_made_too_counts_as_saved(session):
    session.decision("TST_two")["cost"] = "25"
    session.write(CHANGED_DECISIONS, CHANGED_CATEGORIES)
    assert session.save() == (CHANGED_DECISIONS, CHANGED_CATEGORIES)
    later = CHANGED_DECISIONS.replace("cost = 25", "cost = 30")
    session.write(later, CHANGED_CATEGORIES)
    assert session.save() == (later, CHANGED_CATEGORIES)


def test_a_file_can_change_again_between_two_saves(session):
    session.decision("TST_one")["cost"] = "11"
    session.save()
    session.write(
        CHANGED_DECISIONS.replace("cost = 10 #", "cost = 11 #"), CHANGED_CATEGORIES
    )
    session.decision("TST_one")["cost"] = "12"
    assert session.save() == (
        CHANGED_DECISIONS.replace("cost = 10 #", "cost = 12 #"),
        CHANGED_CATEGORIES,
    )


def test_a_deleted_decision_leaves_the_ones_others_added(session):
    session.write(CHANGED_DECISIONS)
    session.window.decs.remove(session.decision("TST_two"))
    decisions, _categories = session.save()
    assert decisions == CHANGED_DECISIONS.replace(
        "\n\n\tTST_two = {\n\t\tcost = 25\n\t}", ""
    )


@pytest.mark.parametrize("deleted", ["the decisions", "the category"])
def test_a_category_without_decisions_leaves_the_ones_others_added(session, deleted):
    session.write(CHANGED_DECISIONS)
    cats = session.window.cats
    if deleted == "the category":
        cats = [{**new_category_record(), "cat_id": "TST_new"}]
    session.window.set_records(cats, [])
    decisions, _categories = session.save()
    assert "TST_three = {\n\t\tcost = 3\n\t}" in decisions
    assert "TST_four" in decisions
    assert "TST_one" not in decisions
    assert "TST_two" not in decisions


def test_an_emptied_category_is_removed_when_nobody_added_to_it(session):
    session.window.set_records(session.window.cats, [])
    decisions, _categories = session.save()
    assert "TST_economy" not in decisions


def test_an_edited_decision_keeps_the_id_that_others_gave_it(session):
    session.write(DECISIONS.replace("TST_one", "TST_uno"))
    session.decision("TST_one")["cost"] = "99"
    decisions, _categories = session.save()
    assert decisions == DECISIONS.replace("TST_one", "TST_uno").replace("= 10", "= 99")


def test_a_renamed_category_keeps_its_comments_and_what_others_added(session):
    session.write(CHANGED_DECISIONS, CHANGED_CATEGORIES)
    session.window.cats[0]["cat_id"] = "TST_money"
    assert session.save() == (
        CHANGED_DECISIONS.replace("TST_economy", "TST_money"),
        CHANGED_CATEGORIES.replace("TST_economy", "TST_money"),
    )


def test_a_renamed_category_stays_in_its_place(session):
    categories = CATEGORIES + "\nTST_last = { icon = last }\n"
    session.write(categories=categories)
    session.window = session.open()
    session.load(session.decisions, session.categories)
    session.window.cats[0]["cat_id"] = "TST_money"
    assert session.save()[1] == categories.replace("TST_economy", "TST_money")


@pytest.mark.parametrize("first_is_deleted", [False, True])
def test_applied_code_leaves_the_decisions_of_a_shared_category_in_their_files(
    session, first_is_deleted
):
    other = session.decisions.with_name("other.txt")
    script = "TST_economy = {\n\tTST_nine = {\n\t\tcost = 9\n\t}\n}\n"
    other.write_text(script, encoding="utf-8")
    session.window = session.open()
    session.load(session.decisions, other, session.categories)
    window = session.window
    decs = window.decs[-1:] if first_is_deleted else window.decs
    code = generate_decisions_file(window.cats, decs)

    window.set_records(
        *dedup_decision_state(*apply_decisions_code(code, window.cats, window.decs))
    )

    decisions, categories = session.save()
    assert ("TST_one" in decisions) is not first_is_deleted
    assert first_is_deleted or decisions == DECISIONS
    assert categories == CATEGORIES
    assert session.read(other) == script


def test_an_import_error_is_shown_once_the_records_are_in(session, monkeypatch):
    shown = []
    monkeypatch.setattr(
        decision_files,
        "report_error",
        lambda *_args, **_kw: shown.append(
            session.window.files.holds_categories(str(session.categories), [])
        ),
    )
    session.window = session.open()
    session.load(session.categories, session.decisions.with_name("missing.txt"))
    assert shown == [True]


def test_an_undone_edit_is_taken_back_by_the_next_save(session):
    session.write(CHANGED_DECISIONS, CHANGED_CATEGORIES)
    session.window.snapshot()
    session.decision("TST_one")["cost"] = "99"
    session.window.cats[0]["picture"] = "GFX_new"
    session.add()
    decisions, categories = session.save()
    assert "TST_first = {" in decisions
    assert "TST_new = {" in categories

    session.window._undo()

    assert session.save() == (CHANGED_DECISIONS, CHANGED_CATEGORIES)


def test_undo_and_redo_go_over_a_save(session):
    window = session.window
    window.before_edit(("cost",))
    session.decision("TST_one")["cost"] = "99"
    edited = DECISIONS.replace("cost = 10", "cost = 99")
    assert session.save() == (edited, CATEGORIES)
    window.snapshot()
    window.set_records(
        window.cats, [dec for dec in window.decs if dec["dec_id"] != "TST_two"]
    )
    deleted = edited.replace("\n\tTST_two = {\n\t\tcost = 20\n\t}\n", "")
    assert session.save() == (deleted, CATEGORIES)

    for go, expected in (
        (window._undo, edited),
        (window._undo, DECISIONS),
        (window._redo, edited),
        (window._redo, deleted),
    ):
        go()
        assert session.save() == (expected, CATEGORIES)
    assert not session.asked


def test_an_edit_after_a_save_is_undone_to_what_was_saved(session):
    for cost in ("98", "99"):
        session.window.before_edit(("cost",))
        session.decision("TST_one")["cost"] = cost
        decisions, _categories = session.save()
    session.window._undo()
    assert session.decision("TST_one")["cost"] == "98"
    assert session.save()[0] == decisions.replace("cost = 99", "cost = 98")


def test_an_undo_to_before_the_first_save_keeps_what_others_added(session):
    session.decisions.unlink()
    session.categories.unlink()
    session.window = session.open()
    session.window.snapshot()
    session.add()
    session.decisions = session.decisions.with_name("TST_decisions.txt")
    session.categories = session.categories.with_name("TST_categories.txt")
    session.save()
    by_hand = "# by hand\nTST_new = {\n\tTST_second = { cost = 2 }\n"
    text = session.read(session.decisions).replace("TST_new = {\n", by_hand)
    session.write(text, session.read(session.categories))
    session.asked.clear()

    session.window._undo()
    session.window.cats.append({**new_category_record(), "cat_id": "TST_other"})
    decisions, _categories = session.save()

    assert not session.asked
    assert by_hand in decisions
    assert "TST_first" not in decisions


def test_an_undone_deletion_is_written_back_by_the_next_save(session):
    window = session.window
    window.snapshot()
    window.set_records([{**new_category_record(), "cat_id": "TST_new"}], [])
    decisions, categories = session.save()
    assert "TST_one" not in decisions
    assert "TST_economy" not in categories
    assert "\n\nTST_new = {\n}" in categories

    window._undo()
    decisions, categories = session.save()

    assert "TST_one" in decisions
    assert "TST_two" in decisions
    assert "TST_economy = {\n\ticon = economy # small\n}" in categories


def test_new_records_are_saved_again_without_a_question(session):
    session.decisions.unlink()
    session.categories.unlink()
    session.window = session.open()
    category, decision = session.add()
    session.decisions = session.decisions.with_name("TST_decisions.txt")
    session.categories = session.categories.with_name("TST_categories.txt")
    before, _categories = session.save()
    by_hand = "\n# by hand\nTST_other = {\n\tTST_second = { cost = 2 }\n}\n"
    with open(session.decisions, "a", encoding="utf-8", newline="") as file:
        file.write(by_hand)

    decision["cost"] = "26"
    category["icon"] = "money"
    decisions, categories = session.save()

    assert decisions == before.replace("cost = 25", "cost = 26") + by_hand
    assert "TST_new = {\n\ticon = money\n}" in categories

    # New files are named after the first category, but these exist by now.
    category["cat_id"] = "ABC_new"
    decisions, categories = session.save()
    assert "ABC_new = {" in decisions
    assert "ABC_new = {" in categories
    assert not list((session.root / "common").rglob("ABC*"))
    assert not session.asked


def test_a_file_that_is_gone_is_written_again(session):
    session.decisions.unlink()
    session.categories.unlink()
    session.decision("TST_one")["cost"] = "99"
    decisions, categories = session.save()
    assert "TST_one = {\n\t\tcost = 99 # price" in decisions
    assert "TST_two = {" in decisions
    assert "TST_economy = {" in categories


def test_new_records_replace_an_unknown_file_only_after_a_question(session):
    session.window = session.open()
    session.add()
    session.decisions = session.decisions.with_name("TST_decisions.txt")
    session.categories = session.categories.with_name("TST_categories.txt")
    session.write()
    questions = [
        "Overwrite Existing Decisions",
        "Overwrite Existing Decision Categories",
    ]

    for answers in ([False], [True, False]):
        session.asked.clear()
        session.answers = answers.copy()
        assert session.save() == (DECISIONS, CATEGORIES)
        assert session.asked == questions[: len(answers)]

    session.asked.clear()
    decisions, categories = session.save()
    assert session.asked == questions
    assert "TST_first = {" in decisions
    assert "TST_new = {" in categories
    assert "TST_economy" not in decisions + categories


@pytest.mark.parametrize("deleted", ["first", "second"])
def test_a_file_imported_twice_is_not_saved_until_one_copy_is_gone(session, deleted):
    session.load()
    assert session.asked == ["Duplicate Decisions"]
    window = session.window
    assert [dec["dec_id"] for dec in window.decs] == ["TST_one", "TST_two"] * 2
    window.decs[0]["cost"] = "98"
    window.decs[2]["cost"] = "99"
    window.cats[0]["picture"] = window.cats[1]["picture"] = "GFX_new"
    before = session.files()

    assert session.save() == (DECISIONS, CATEGORIES)
    assert session.files() == before
    assert "decisions/TST.txt: TST_one, TST_two" in session.summaries[0]

    session.delete(window.cats[0 if deleted == "first" else 1])
    cost = "99" if deleted == "first" else "98"
    assert session.save() == (
        DECISIONS.replace("cost = 10", f"cost = {cost}"),
        CATEGORIES.replace("# small", "# small\n\tpicture = GFX_new"),
    )
    assert "TST_one" not in session.summaries[1]


def test_no_to_a_repeated_import_leaves_the_list_as_it_was(session):
    more = session.write_more()
    session.decision("TST_one")["cost"] = "99"
    session.answers = [False]
    session.load(more[0], session.decisions)
    assert session.asked == ["Duplicate Decisions"]
    assert [dec["dec_id"] for dec in session.window.decs] == ["TST_one", "TST_two"]
    assert session.save()[0] == DECISIONS.replace("cost = 10", "cost = 99")
    assert session.read(more[0]) == MORE_DECISIONS
    session.window._undo()  # there is only the first import to undo
    assert not session.window.decs


def test_an_import_is_compared_with_what_is_typed_in_the_form(session):
    """The form puts it into the record a moment later."""
    session.write_more()
    one = session.decision("TST_one")
    session.window.form.save = lambda: one.update(dec_id="TST_five")
    session.load(session.decisions.with_name("more.txt"))
    assert session.asked == ["Duplicate Decisions"]


@pytest.mark.parametrize("is_new", [True, False])
def test_a_decision_is_not_saved_when_another_file_has_its_id(session, is_new):
    session.write_more()
    _category, decision = session.add()
    if not is_new:
        decision = session.decision("TST_two")
    decision["dec_id"] = "TST_five"
    before = session.files()

    session.save()

    assert session.files() == before
    assert "decisions/more.txt: TST_five" in session.summaries[0]
    decision["dec_id"] = "TST_six"
    assert "\tTST_six = {" in session.save()[0]


def test_two_new_decisions_with_one_id_are_not_saved(session):
    category, first = session.add()
    second = {**new_decision_record(category["uid"]), "dec_id": "TST_first"}
    session.window.decs.append(second)
    before = session.files()
    session.save()
    assert session.files() == before
    assert "decisions/TST.txt: TST_first" in session.summaries[0]


def test_decisions_can_swap_their_ids_and_take_a_free_one(session):
    one, two = session.window.decs
    one["dec_id"], two["dec_id"] = "TST_two", "TST_one"
    decisions, _categories = session.save()
    assert decisions.count("TST_one = {") == decisions.count("TST_two = {") == 1
    one["dec_id"] = "TST_three"
    _category, new = session.add()
    new["dec_id"] = "TST_two"
    decisions, _categories = session.save()
    assert decisions.count("TST_two = {") == decisions.count("TST_three = {") == 1


def test_ids_that_others_have_doubled_do_not_stop_a_save(session):
    doubled = session.decisions.with_name("others.txt")
    doubled.write_text(DECISIONS, encoding="utf-8")
    changed = CATEGORIES + "\nTST_economy = { icon = other }\n"
    session.write(categories=changed)
    session.decision("TST_one")["cost"] = "99"
    session.window.cats[0]["priority"] = "7"
    decisions, categories = session.save()
    assert decisions == DECISIONS.replace("cost = 10", "cost = 99")
    assert "priority = 7" in categories
    assert session.read(doubled) == DECISIONS


def test_a_new_category_that_the_mod_has_is_left_out(session):
    """A second definition of a category takes the place of the first one."""
    more = session.write_more()
    before = [session.read(path) for path in more]
    category, _decision = session.add()
    category.update(cat_id="TST_other", icon="new")
    economy = session.read(session.categories)

    for _ in range(2):
        decisions, categories = session.save()
        assert "TST_other = {\n\n\tTST_first = {\n" in decisions
        assert categories == economy
        assert [session.read(path) for path in more] == before
        assert "categories/more.txt: TST_other" in session.summaries.pop()


def test_a_category_of_another_mod_is_left_out_when_this_one_has_it(session):
    other = session.root / "mod2" / "common" / "decisions" / "categories" / "b.txt"
    other.parent.mkdir(parents=True)
    other.write_text("TST_economy = { icon = other }\n", encoding="utf-8")
    session.window.app.index.root = str(session.root / "mod2")
    session.window.cats[0]["priority"] = "7"
    before = session.files()

    session.window.file_actions.save_to_mod()

    after = session.files()
    assert before.items() <= after.items()
    (decisions,) = after.keys() - before.keys()
    assert b"TST_two = {" in after[decisions]
    assert "categories/b.txt: TST_economy" in session.summaries[0]


def test_a_category_is_not_renamed_to_one_that_the_mod_has(session):
    session.write_more()
    session.window.cats[0]["cat_id"] = "TST_other"
    session.decision("TST_one")["cost"] = "99"
    before = session.files()
    session.save()
    assert session.files() == before
    assert "categories/more.txt: TST_other" in session.summaries[0]


@pytest.mark.parametrize(
    "imports", [["more", "TST"], ["TST more"], ["TST", "more", "TST"]]
)
def test_new_records_go_to_the_file_read_last(session, imports):
    """Of several files picked together, that is the first."""
    more = session.write_more()
    session.window = session.open()
    for names in imports:
        paths = [session.decisions.with_name(f"{name}.txt") for name in names.split()]
        # A file that is read again takes the place of what it has brought before.
        session.delete(
            *(
                cat
                for cat in session.window.cats
                if cat["_decisions_file"] in map(str, paths)
            )
        )
        session.load(*paths)
    session.add()

    decisions, categories = session.save()

    assert "\nTST_new = {\n\n\tTST_first = {\n" in decisions
    assert categories.endswith("\nTST_new = {\n}\n")
    assert [session.read(path) for path in more] == [
        MORE_DECISIONS,
        "TST_other = { icon = other }\n",
    ]
    assert not session.asked


def test_new_records_stay_in_the_file_they_were_saved_to(session):
    more = session.write_more()
    session.window = session.open()
    session.load()
    category, decision = session.add()
    session.save()
    session.load(more[0])
    before = [session.read(path) for path in more]

    decision["cost"] = "99"
    category["picture"] = "GFX_new"
    decisions, categories = session.save()

    assert "cost = 99\n" in decisions
    assert "TST_new = {\n\tpicture = GFX_new\n}" in categories
    assert [session.read(path) for path in more] == before


def test_a_file_is_not_saved_to_before_its_records_are_in(session, monkeypatch):
    """#512: Save to Mod works while an import reads its files."""
    pending: list = []
    reported: list = []
    monkeypatch.setattr(
        decision_files,
        "run_bg",
        lambda _win, work, on_done, _on_error: pending.append((work, on_done)),
    )
    monkeypatch.setattr(
        decision_files, "report_error", lambda *args, **_kw: reported.append(args)
    )
    more = session.decisions.with_name("more.txt")

    def finish_import():
        work, on_done = pending.pop()
        on_done(work())

    session.window.file_actions._import([str(more)])
    finish_import()
    assert len(reported) == 1
    session.add()
    decisions, _categories = session.save()
    assert "TST_first = {" in decisions
    assert not more.exists()

    more.write_text(MORE_DECISIONS, encoding="utf-8")
    session.window.file_actions._import([str(more)])
    session.window.cats[-1].pop("_decisions_file")
    session.save()
    assert session.read(more) == MORE_DECISIONS
    finish_import()
    assert session.decision("TST_five")["cost"] == "5"
    assert len(reported) == 1


def test_an_undone_import_is_not_saved_to(session):
    session.window = session.open()
    session.add()
    session.load()
    session.window._undo()

    assert session.save() == (DECISIONS, CATEGORIES)
    folder = session.decisions.parent
    assert "TST_first = {" in session.read(folder / "TST_decisions.txt")
    assert "TST_new = {" in session.read(folder / "categories" / "TST_categories.txt")
    assert not session.asked


def test_an_import_that_is_redone_is_saved_to_again(session):
    session.window = session.open()
    session.load()
    session.window._undo()
    assert not session.window.decs
    session.window._redo()
    session.decision("TST_one")["cost"] = "99"
    assert session.save() == (DECISIONS.replace("cost = 10", "cost = 99"), CATEGORIES)
    assert not session.asked


def test_each_file_gets_the_edits_to_what_came_from_it(session):
    more, more_categories = session.write_more()
    economy = session.read(session.categories)
    session.window = session.open()
    session.load()
    session.load(more)
    for name in ("TST_one", "TST_five"):
        session.decision(name)["cost"] = "99"
    for category in session.window.cats:
        category["picture"] = "GFX_new"

    assert session.save() == (
        DECISIONS.replace("cost = 10 #", "cost = 99 #"),
        economy.replace("# small", "# small\n\tpicture = GFX_new"),
    )
    assert session.read(more) == MORE_DECISIONS.replace("cost = 5", "cost = 99")
    assert "picture = GFX_new" in session.read(more_categories)

    session.window.set_records(session.window.cats[:1], session.window.decs[:2])
    decisions, categories = session.save()
    assert "TST_two = {" in decisions
    assert "TST_economy = {" in categories
    assert (session.read(more), session.read(more_categories)) == ("", "")


def test_imports_can_share_a_categories_file(session):
    more = session.decisions.with_name("more.txt")
    more.write_text(MORE_DECISIONS, encoding="utf-8")
    window = session.window
    session.load(more)
    # The other category came with the import, so it isn't a deleted one after this.
    window._undo()
    assert session.save() == (DECISIONS, CATEGORIES)

    session.load(more)
    economy, other = window.cats
    economy["picture"] = "GFX_new"
    _decisions, categories = session.save()
    assert "picture = GFX_new" in categories
    window._undo()
    assert session.save() == (DECISIONS, CATEGORIES)

    session.load(more)
    economy, other = window.cats
    window.set_records([other], [session.decision("TST_five")])
    _decisions, categories = session.save()
    assert economy["cat_id"] not in categories
    assert "TST_other = { icon = other }" in categories
    window._undo()
    decisions, categories = session.save()
    assert "TST_two = {" in decisions
    assert "TST_economy = {" in categories


def test_a_file_can_be_imported_again_after_it_changed(session):
    session.write(CHANGED_DECISIONS, CHANGED_CATEGORIES)
    session.load(session.categories)
    assert session.window.cats[0]["priority"] == "5"
    later = CHANGED_CATEGORIES.replace("priority = 5", "priority = 6")
    session.write(CHANGED_DECISIONS, later)
    assert session.save() == (CHANGED_DECISIONS, later)


def test_an_unedited_save_keeps_the_order_of_a_file(session):
    decisions = f"{DECISIONS}\nTST_army = {{\n\tTST_six = {{ }}\n}}\n{MORE_DECISIONS}"
    categories = f"{CATEGORIES}\nTST_army = {{\n\ticon = army\n}}\n"
    session.write(decisions, categories)
    session.window = session.open()
    session.load()
    assert [cat["cat_id"] for cat in session.window.cats] == [
        "TST_economy",
        "TST_army",
        "TST_other",
    ]
    assert session.save() == (decisions, categories)


def test_a_restored_session_keeps_what_changed_since(session):
    session.decision("TST_one")["cost"] = "99"
    session.window.decs.remove(session.decision("TST_two"))
    session.restore()
    session.write(CHANGED_DECISIONS, CHANGED_CATEGORIES)

    decisions, categories = session.save()

    assert decisions == CHANGED_DECISIONS.replace("cost = 10 #", "cost = 99 #").replace(
        "\n\n\tTST_two = {\n\t\tcost = 25\n\t}", ""
    )
    assert categories == CHANGED_CATEGORIES


def test_a_session_from_an_older_version_deletes_nothing(session):
    session.decision("TST_one")["cost"] = "99"
    session.window.decs.remove(session.decision("TST_two"))
    session.restore(is_older=True)
    session.write(CHANGED_DECISIONS, CHANGED_CATEGORIES)
    assert session.save() == (
        CHANGED_DECISIONS.replace("cost = 10 #", "cost = 99 #"),
        CHANGED_CATEGORIES,
    )

    session.restore(is_older=True)
    session.add()
    decisions, categories = session.save()
    assert "TST_first = {" in decisions
    assert "TST_new = {\n}" in categories
    assert not session.asked


@pytest.mark.parametrize("session_is", ["open", "restored", "older"])
def test_records_of_another_mod_are_saved_to_new_files(session, session_is):
    session.decision("TST_one")["cost"] = "99"
    # The name of the other mod's folder starts with this one.
    mod = session.root.with_name("mod1")
    mod.mkdir()
    if session_is == "open":
        session.window.app.index.root = str(mod)
    else:
        session.restore(mod, is_older=session_is == "older")
    assert session.save() == (DECISIONS, CATEGORIES)
    folder = mod / "common" / "decisions"
    decisions = session.read(folder / "TST_decisions.txt")
    assert "cost = 99 # price" in decisions
    assert "TST_two" in decisions
    categories = session.read(folder / "categories" / "TST_categories.txt")
    assert "TST_economy = {\n\ticon = economy" in categories

    session.decision("TST_one")["cost"] = "98"
    session.save()
    assert "cost = 98 # price" in session.read(folder / "TST_decisions.txt")
    assert not session.asked

    session.window.app.index.root = str(session.root)
    assert session.save() == (DECISIONS.replace("cost = 10", "cost = 98"), CATEGORIES)


def test_a_save_to_another_mod_leaves_the_records_in_their_files(session):
    paths = [session.decisions, session.categories, *session.write_more()]
    before = [session.read(path) for path in paths]
    session.window = session.open()
    session.load(paths[2])
    session.load()
    for name in ("other", session.root.name):
        session.window.app.index.root = str(session.root.with_name(name))
        os.makedirs(session.window.app.index.root, exist_ok=True)
        session.save()
    assert [session.read(path) for path in paths] == before


@pytest.mark.parametrize("files", [None, 5, {}, {"decisions": {}, "categories": 5}])
def test_a_damaged_autosave_has_no_files(session, files):
    restored = DecisionFiles.from_autosave(files, [])
    assert not restored.holds_decisions(str(session.decisions), [])
    assert not restored.holds_categories(str(session.categories), [])


@pytest.mark.parametrize("in_file", [True, False])
def test_unmatched_braces_stop_a_save_until_they_are_corrected(session, in_file):
    broken = DECISIONS.replace("\n\n\tTST_two", "\n\t}\n\n\tTST_two")
    decision = session.decision("TST_one")
    decision["cost"] = "99"
    if in_file:
        session.write(broken)
    else:
        decision["available"] = "has_war = yes }"
    decisions, _categories = session.save()
    assert decisions == (broken if in_file else DECISIONS)
    error = (
        "TST.txt was not saved. Correct its script first. This line has an unmatched "
        "brace or quote:\ncomplete_effect = { add_stability = 0.1 } } }"
        if in_file
        else "Decisions: TST_one: this line has an unmatched brace or quote:\n"
        "has_war = yes }"
    )
    assert session.summaries[0].endswith(f"Errors:\n{error}")

    session.write()
    decision["available"] = ""
    decisions, _categories = session.save()
    assert decisions == DECISIONS.replace("cost = 10 #", "cost = 99 #")


def test_an_edit_that_could_not_be_written_is_saved_the_next_time(session, monkeypatch):
    session.decision("TST_one")["cost"] = "99"
    session.window.cats[0]["picture"] = "GFX_new"
    with monkeypatch.context() as patch:

        def fail(*_args, **_kwargs):
            raise OSError("disk full")

        patch.setattr(WorkspaceFiles, "write_text", fail)
        assert session.save() == (DECISIONS, CATEGORIES)
    assert session.save() == (
        DECISIONS.replace("cost = 10 #", "cost = 99 #"),
        CATEGORIES.replace("# small", "# small\n\tpicture = GFX_new"),
    )


def test_a_file_with_windows_line_ends_keeps_them(session):
    condition = "available = {\n\t\t\thas_war = no\n\n\t\t\tis_ai = yes\n\t\t}"
    decisions, categories = (
        text.replace("\n", "\r\n")
        for text in (
            DECISIONS.replace("cost = 20", f"cost = 20\n\t\t{condition}"),
            CATEGORIES,
        )
    )
    session.write(decisions, categories)
    session.window = session.open()
    session.load()
    assert "\\r" not in json.dumps([session.window.cats, session.window.decs])

    session.decision("TST_one")["cost"] = "99"
    available = session.decision("TST_two")["available"]
    session.decision("TST_two")["available"] = available.replace("no\n\n", "yes\n")
    session.window.cats[0]["picture"] = "GFX_new"

    assert session.save() == (
        decisions.replace("cost = 10 #", "cost = 99 #").replace(
            "no\r\n\r\n", "yes\r\n"
        ),
        categories.replace("# small", "# small\r\n\tpicture = GFX_new"),
    )


@pytest.fixture
def texts(session):
    """The localisation file of the mod, whose decisions were imported after it."""
    path = session.root / "localisation" / "english" / "TST_l_english.yml"
    path.parent.mkdir(parents=True)
    path.write_text(TEXTS, "utf-8-sig")
    session.window = session.open()
    session.load(session.decisions, session.categories)
    return path


def test_a_save_changes_only_the_texts_that_were_edited(session, texts):
    texts.write_text(TEXTS.replace("Old", "Their"), "utf-8-sig")
    session.decision("TST_one")["loc_name"] = "Mine"
    session.window.cats[0]["loc_desc"] = ""
    session.save()
    expected = (
        TEXTS.replace("Old", "Their")
        .replace('"Their one"', '"Mine"')
        .replace('"Their text"', '""')
    )
    assert texts.read_text("utf-8-sig") == expected
    assert "TST_l_english.yml  (2 texts updated)" in session.summaries[0]

    # The second save compares with what the first one wrote.
    changed = expected.replace("Mine", "Their one")
    texts.write_text(changed, "utf-8-sig")
    session.save()
    assert texts.read_text("utf-8-sig") == changed
    assert not list(texts.parent.glob("TST_decisions*"))


def test_an_undone_text_is_taken_back_by_the_next_save(session, texts):
    session.window.snapshot()
    session.decision("TST_one")["loc_name"] = "Mine"
    session.save()
    session.window._undo()
    session.save()
    assert texts.read_text("utf-8-sig") == TEXTS


def test_the_texts_of_new_records_can_be_edited_after_a_save(session, texts):
    category, decision = session.add()
    path = texts.with_name("TST_decisions_l_english.yml")
    for name in ("First", "Second"):
        category["loc_name"] = decision["loc_name"] = name
        decision["loc_desc"] = f"{name} text"
        session.save()
        assert path.read_text("utf-8-sig") == (
            f'l_english:\n TST_new: "{name}"\n TST_first: "{name}"\n'
            f' TST_first_desc: "{name} text"\n'
        )
    assert texts.read_text("utf-8-sig") == TEXTS


@pytest.mark.parametrize("made_by", ["button", "button of older app", "copy", "code"])
def test_a_new_record_does_not_change_a_text_the_mod_has(session, texts, made_by):
    window = session.window
    if made_by.startswith("button"):
        session.add()
        if "older" in made_by:
            session.restore(is_older=True)
        decision = session.decision("TST_first")
    elif made_by == "copy":
        decision = window._add_copy(window.decs, session.decision("TST_one"), "dec_id")
    else:
        code = DECISIONS.replace("TST_two", "TST_three")
        window.set_records(*apply_decisions_code(code, window.cats, window.decs))
        decision = session.decision("TST_three")
    decision.update(dec_id="TST_other", loc_name="Mine")
    session.save()
    assert texts.read_text("utf-8-sig") == TEXTS
    assert "so yours were not saved: TST_other" in session.summaries[0]


def test_texts_that_could_not_be_written_are_saved_the_next_time(
    session, texts, monkeypatch
):
    def fail(*_args, **_kwargs):
        raise OSError("disk full")

    session.decision("TST_one")["loc_name"] = "Mine"
    with monkeypatch.context() as patch:
        patch.setattr(_saves, "save_texts", fail)
        session.save()
    assert "Localisation: disk full" in session.summaries[0]
    assert texts.read_text("utf-8-sig") == TEXTS
    session.save()
    assert texts.read_text("utf-8-sig") == TEXTS.replace("Old one", "Mine")


@pytest.mark.parametrize("is_older", [False, True])
def test_a_restored_session_saves_its_edited_texts(session, texts, is_older):
    session.decision("TST_one")["loc_name"] = "Mine"
    session.restore(is_older=is_older)
    session.window.snapshot()
    session.window._undo()
    changed = TEXTS.replace("Old text", "Their text")
    texts.write_text(changed, "utf-8-sig")
    session.save()
    # An older version of the app did not keep which texts were edited.
    expected = TEXTS if is_older else changed
    assert texts.read_text("utf-8-sig") == expected.replace("Old one", "Mine")


def test_an_autosave_has_only_the_texts_of_its_records(session, texts):
    window = session.window
    (kept,) = [cat for cat in window.cats if cat["cat_id"] == "TST_other"]
    window.set_records([kept], [])
    session.restore()
    saved = session.window.files.to_autosave([kept["uid"], "unknown"])
    (known,) = saved["texts"].values()
    assert known == {kept["uid"]: [["TST_other", "Old other"], ["TST_other_desc", ""]]}


def test_texts_that_are_read_again_count_as_unedited(session, texts):
    texts.write_text(TEXTS.replace("Old", "Their"), "utf-8-sig")
    session.load(session.categories)
    changed = TEXTS.replace("Old", "Newer")
    texts.write_text(changed, "utf-8-sig")
    session.save()
    assert texts.read_text("utf-8-sig") == changed


def test_texts_go_to_another_mod_and_back(session, texts):
    session.decision("TST_one")["loc_name"] = "Mine"
    other = session.root.with_name("other")
    other.mkdir()
    session.window.app.index.root = str(other)
    session.save()
    path = other / texts.relative_to(session.root)
    path = path.with_name("TST_decisions_l_english.yml")
    assert '"Mine"' in path.read_text("utf-8-sig")
    assert '"Old text"' in path.read_text("utf-8-sig")
    assert texts.read_text("utf-8-sig") == TEXTS

    session.window.app.index.root = str(session.root)
    session.save()
    assert texts.read_text("utf-8-sig") == TEXTS.replace("Old one", "Mine")


@pytest.mark.parametrize("restored", [False, True])
def test_texts_picked_with_an_import_are_saved_to_the_mod(session, texts, restored):
    picked = session.root.with_name("picked.yml")
    picked.write_text(TEXTS.replace("Old one", "Picked"), "utf-8-sig")
    session.window = session.open()
    session.load(session.decisions, picked)
    if restored:
        session.restore()
    session.save()
    expected = TEXTS.replace("Old one", "Picked")
    assert texts.read_text("utf-8-sig") == expected

    # From here on, the texts others write are kept.
    texts.write_text(expected.replace("Picked", "Theirs"), "utf-8-sig")
    session.save()
    assert '"Theirs"' in texts.read_text("utf-8-sig")


def test_applied_code_keeps_what_the_mod_has(session, texts):
    window = session.window
    chains = [dec["chain"] for dec in window.decs]
    window.decs[1]["chain"] = "arms"
    uids = [dec["uid"] for dec in window.decs]
    code = DECISIONS.replace("cost = 10", "cost = 99")
    window.set_records(*apply_decisions_code(code, window.cats, window.decs))
    assert [dec["uid"] for dec in window.decs] == uids
    assert [dec["chain"] for dec in window.decs] == [chains[0], "arms"]

    texts.write_text(TEXTS.replace("Old", "Their"), "utf-8-sig")
    session.decision("TST_one")["loc_name"] = "Mine"
    session.save()
    assert texts.read_text("utf-8-sig") == TEXTS.replace("Old one", "Mine").replace(
        "Old", "Their"
    )
