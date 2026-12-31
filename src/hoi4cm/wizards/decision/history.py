"""Undo and Redo of the Decision Maker."""

from __future__ import annotations

import copy
from collections import deque
from dataclasses import dataclass, replace

from hoi4cm.wizards.decision.records import DecisionFiles, Record, Records, Selection

_MOST_STEPS = 60


@dataclass(frozen=True)
class State:
    """All records and their files at one time, and the record that was open then."""

    cats: Records
    decs: Records
    files: DecisionFiles
    selected: Selection
    # What an edit in the form changed there. Empty for the other changes.
    fields: tuple[str, ...] = ()


class DecisionHistory:
    """The states that Undo and Redo lead to.

    A state holds every record, so each change can be taken back the same way. Those
    that are still the same are shared by the states, which keeps them small.
    """

    def __init__(self) -> None:
        self._undo: deque[State] = deque(maxlen=_MOST_STEPS)
        self._redo: deque[State] = deque(maxlen=_MOST_STEPS)
        self._copies: dict[str, Record] = {}
        self._last_edit: tuple[Selection, tuple[str, ...]] | None = None

    def add(self, now: State) -> None:
        """Add a step, before a change to ``now``.

        Edits of one field in a row are one step, because each letter is an edit.
        """
        edit = (now.selected, now.fields) if now.fields else None
        if edit is None or edit != self._last_edit:
            self._undo.append(self._copy(now))
            self._redo.clear()
        self._last_edit = edit

    def end_edit(self) -> None:
        """Make the next edit a step of its own, also in the same field."""
        self._last_edit = None

    def undo(self, now: State, *, edits_only: bool = False) -> State | None:
        """The state before the last step, or None when there is none.

        With ``edits_only`` that step has to be an edit in the form.
        """
        return self._go(self._undo, self._redo, now, edits_only)

    def redo(self, now: State, *, edits_only: bool = False) -> State | None:
        """The state that the last ``undo`` left, or None."""
        return self._go(self._redo, self._undo, now, edits_only)

    def _go(
        self, source: deque[State], target: deque[State], now: State, edits_only: bool
    ) -> State | None:
        self.end_edit()
        while source and (source[-1].fields or not edits_only):
            state = source.pop()
            # A step without an effect, such as a letter typed and deleted, is skipped.
            if (state.cats, state.decs) != (now.cats, now.decs):
                if state.fields:
                    # The way back leads to the same field.
                    now = replace(now, selected=state.selected, fields=state.fields)
                target.append(self._copy(now))
                return state
        return None

    def _copy(self, now: State) -> State:
        """``now`` with records that later edits don't change."""

        def copied(records: Records) -> Records:
            known = (self._copies.get(record["uid"]) for record in records)
            return [
                old if old == record else copy.deepcopy(record)
                for old, record in zip(known, records, strict=True)
            ]

        state = replace(now, cats=copied(now.cats), decs=copied(now.decs))
        self._copies = {record["uid"]: record for record in (*state.cats, *state.decs)}
        return state
