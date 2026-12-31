"""Undo and Redo of the Decision Maker, without its window."""

from __future__ import annotations

from typing import Any

from hoi4cm.wizards.decision.history import _MOST_STEPS, DecisionHistory, State
from hoi4cm.wizards.decision.records import (
    DecisionFiles,
    new_category_record,
    new_decision_record,
    restore_decision_state,
)


class _Window:
    """Three decisions, and what a user does with them."""

    def __init__(self) -> None:
        category = new_category_record()
        self.cats = [category]
        self.decs = [
            {**new_decision_record(category["uid"]), "uid": uid, "cost": "0"}
            for uid in ("a", "b", "c")
        ]
        self.open = "a"
        self.history = DecisionHistory()

    def state(self, *fields: str) -> State:
        files = DecisionFiles()
        return State(self.cats, self.decs, files, ("dec", self.open), fields)

    def decision(self, uid: str) -> dict[str, Any]:
        return next(dec for dec in self.decs if dec["uid"] == uid)

    def enter(self, uid: str, field: str, *values: object) -> None:
        """Change a field in the form, once for each value, as typing does."""
        self.open = uid
        for value in values:
            self.history.add(self.state(field))
            self.decision(uid)[field] = value

    def delete(self, uid: str) -> None:
        """What a button does that isn't in the form."""
        self.history.add(self.state())
        self.decs[:] = [dec for dec in self.decs if dec["uid"] != uid]

    def go(self, way: str, **options: bool) -> tuple[str | None, tuple[str, ...]]:
        """Undo or redo, and return the record and the fields it leads to."""
        state = getattr(self.history, way)(self.state(), **options)
        if state is None:
            return None, ()
        restore_decision_state(self.cats, self.decs, (state.cats, state.decs))
        _kind, self.open = state.selected
        return self.open, state.fields

    def costs(self) -> str:
        return " ".join(f"{dec['uid']}{dec['cost']}" for dec in self.decs)


def test_undo_takes_back_the_last_edit_first_and_redo_brings_it_back():
    window = _Window()
    window.enter("a", "cost", "1", "10")
    window.enter("a", "fire_only_once", True)
    window.enter("b", "cost", "2", "20")
    window.open = "c"

    assert window.costs() == "a10 b20 c0"
    assert window.go("undo") == ("b", ("cost",))
    assert window.costs() == "a10 b0 c0"
    assert window.go("undo") == ("a", ("fire_only_once",))
    assert not window.decision("a")["fire_only_once"]
    assert window.go("undo") == ("a", ("cost",))
    assert window.costs() == "a0 b0 c0"
    assert window.go("undo") == (None, ())

    window.open = "c"
    assert window.go("redo") == ("a", ("cost",))
    assert window.costs() == "a10 b0 c0"
    assert window.go("redo") == ("a", ("fire_only_once",))
    window.open = "c"
    assert window.go("redo") == ("b", ("cost",))
    assert window.costs() == "a10 b20 c0"
    assert window.decision("a")["fire_only_once"]
    assert window.go("redo") == (None, ())


def test_an_edit_goes_on_until_something_else_changes():
    window = _Window()
    window.enter("a", "cost", "1")
    window.enter("b", "cost", "2")
    window.enter("a", "cost", "3")
    window.delete("c")
    window.enter("a", "cost", "4")
    window.history.end_edit()
    window.enter("a", "cost", "5", "6")

    seen = [window.costs()]
    while window.go("undo")[0]:
        seen.append(window.costs())
    assert seen == [
        "a6 b2",
        "a4 b2",
        "a3 b2",
        "a3 b2 c0",
        "a1 b2 c0",
        "a1 b0 c0",
        "a0 b0 c0",
    ]


def test_an_edit_after_an_undo_is_a_step_of_its_own_and_ends_the_way_back():
    window = _Window()
    window.enter("a", "cost", "1")
    window.go("undo")
    window.enter("a", "cost", "2")
    assert window.go("redo") == (None, ())
    assert window.costs() == "a2 b0 c0"
    window.go("undo")
    window.go("redo")
    window.enter("a", "cost", "3")
    window.go("undo")
    assert window.costs() == "a2 b0 c0"


def test_a_step_without_an_effect_is_skipped():
    window = _Window()
    window.enter("a", "cost", "1")
    window.enter("b", "cost", "2", "0")
    window.history.add(window.state())
    window.go("undo")
    assert window.costs() == "a0 b0 c0"
    window.go("redo")
    assert window.costs() == "a1 b0 c0"
    assert window.go("redo") == (None, ())


def test_a_field_takes_back_edits_only():
    window = _Window()
    window.delete("c")
    window.enter("a", "cost", "1")
    window.enter("a", "chain", "x", "")
    assert window.go("undo", edits_only=True) == ("a", ("cost",))
    assert window.go("undo", edits_only=True) == (None, ())
    assert window.costs() == "a0 b0"
    window.go("undo")
    assert window.costs() == "a0 b0 c0"

    assert window.go("redo", edits_only=True) == (None, ())
    window.go("redo")
    assert window.costs() == "a0 b0"
    assert window.go("redo", edits_only=True) == ("a", ("cost",))
    assert window.costs() == "a1 b0"


def test_a_button_leads_back_to_what_was_open():
    window = _Window()
    window.open = "c"
    window.delete("c")
    window.open = "b"
    assert window.go("undo") == ("c", ())
    window.open = "a"
    assert window.go("redo") == ("b", ())
    assert window.go("undo") == ("a", ())


def test_only_the_latest_steps_are_kept():
    window = _Window()
    for number in range(_MOST_STEPS + 5):
        window.enter("ab"[number % 2], "cost", str(number))
    steps = 0
    while window.go("undo")[0]:
        steps += 1
    assert steps == _MOST_STEPS
    assert window.costs() == "a4 b3 c0"


def test_a_step_keeps_its_own_records_and_shares_the_others():
    window = _Window()
    window.decision("a")["_extras"] = [["kept"]]
    before = window.history._copy(window.state())
    window.decision("a")["_extras"][0].append("live")
    window.decision("b")["cost"] = "1"
    after = window.history._copy(window.state())

    assert before.decs[0]["_extras"] == [["kept"]]
    assert [dec["cost"] for dec in before.decs] == ["0", "0", "0"]
    assert after.decs == window.decs
    assert after.decs[0] is not window.decs[0]
    # So a step in a file with hundreds of decisions stays small.
    assert after.cats[0] is before.cats[0]
    assert after.decs[2] is before.decs[2]
