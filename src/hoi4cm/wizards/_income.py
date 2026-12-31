"""The checks of Add Income, and where an income goes in the mod's money files."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping

from hoi4cm.core import tr
from hoi4cm.script.syntax import match_brace, parse_script

# An idea or a localisation key.
_ID = re.compile(r"\w[\w.-]*")
_NAME = re.compile(r"[^\W\d]\w*")
# Also one of another scope or in an array, such as ``FROM.debt`` or ``debt^0``.
_VARIABLE = re.compile(r"[^\W\d][\w.:@^]*")
_NUMBER = re.compile(r"-?\d+\.?\d*")
_AMOUNT = re.compile(rf"{_NUMBER.pattern}|@?[^\W\d][\w.:@^?]*")
_TAG = re.compile(r"[A-Z][A-Z0-9]{2}")

_EFFECT = re.compile(r"^[ \t]*calculate_additional_income_rate\s*=\s*\{", re.MULTILINE)
# Where the next entry of the tooltip starts on a line of its own.
_LINE_END = re.compile(r"(?:^|\\n|\[\w+\])$")
# Older versions wrote a line break before an entry, and none at the end of its text.
_OLD_ENTRIES = re.compile(
    r"(?:(?<=\])|(?<=\\n))(?:\\n\[additional_income_summary_[^\]]*\])+$"
)


def income_labels() -> dict[str, str]:
    """The labels of the fields that an income needs, by their key in the state."""
    return {
        "idea_id": tr("income.field.idea_spirit_id", "Idea / Spirit ID"),
        "country_tag": tr("income.field.country_tag", "Country Tag"),
        "variable_name": tr("income.field.variable_name", "Variable Name"),
        "amount": tr("income.field.amount_multiplier", "Amount / Multiplier"),
        "tooltip_key": tr("income.field.tooltip_key", "Tooltip Key"),
    }


def _needed(state: Mapping[str, str]) -> dict[str, str]:
    labels = income_labels()
    if state["mode"] != "also_spirit":
        del labels["country_tag"]  # only the code of the spirit has it
    return labels


def with_placeholders(state: Mapping[str, str]) -> dict[str, str]:
    """``state`` for the preview, with ``<Label>`` in needed fields that are empty."""
    empty = {key: label for key, label in _needed(state).items() if not state[key]}
    return {**state, **{key: f"<{label}>" for key, label in empty.items()}}


def income_problems(state: Mapping[str, str]) -> list[str]:
    """Why the income in ``state`` can't be written, for the user."""
    names = tr(
        "income.problem.name",
        "Use letters, digits and underscores, starting with a letter.",
    )
    checks = {
        "idea_id": (_ID, names),
        "country_tag": (
            _TAG,
            tr("income.problem.tag", "A tag has three characters, for example HKG."),
        ),
        "variable_name": (_VARIABLE, names),
        "amount": (
            _AMOUNT,
            tr(
                "income.problem.amount",
                "Enter a number like 0.05, or the name of a variable.",
            ),
        ),
        "tooltip_key": (_ID, names),
    }
    missing, wrong = [], []
    for key, label in _needed(state).items():
        form, advice = checks[key]
        if not state[key]:
            missing.append(label)
        elif not form.fullmatch(state[key]):
            wrong.append(f"{label}: {state[key]}\n{advice}")
    if missing:
        fields = ", ".join(missing)
        wrong.insert(
            0, tr("income.problem.missing", "Please fill in: {fields}", fields=fields)
        )
    return wrong


def income_doubts(
    state: Mapping[str, str], idea_ids: Collection[str], variables: Collection[str]
) -> list[str]:
    """What looks like a slip in an income without problems, to ask the user about.

    ``variables`` are the known ones of the mod. The game has some of its own.
    """
    doubts = []
    if state["mode"] != "also_spirit" and state["idea_id"] not in idea_ids:
        doubts.append(
            tr(
                "income.doubt.no_spirit",
                "Your mod has no idea or spirit '{id}'.",
                id=state["idea_id"],
            )
        )
    if _NAME.fullmatch(state["amount"]) and state["amount"] not in variables:
        doubts.append(
            tr(
                "income.doubt.unknown_variable",
                "The amount '{amount}' isn't a number. Neither the money file nor a"
                " focus tree has a variable with this name.",
                amount=state["amount"],
            )
        )
    return doubts


def income_effect(script: str) -> tuple[int, int] | None:
    """Where the effect that adds up the incomes starts and ends, without its braces.

    None when ``script`` doesn't have it, or not all of it.
    """
    head = _EFFECT.search(script)
    if head is None:
        return None
    end = match_brace(script, head.end() - 1)
    return (head.end(), end) if end < len(script) else None


def _each(value: object) -> list[object]:
    """The values of a key that a block can have more than once."""
    return value if isinstance(value, list) else [value]


def _blocks(block: Mapping[str, object]) -> Iterator[Mapping[str, object]]:
    """``block`` and every block in it."""
    yield block
    for value in block.values():
        for item in _each(value):
            if isinstance(item, dict):
                yield from _blocks(item)


def _asks_for(limit: object, idea_id: str) -> bool:
    """Whether ``limit`` has the idea as a condition, other than in a ``NOT``."""
    return isinstance(limit, dict) and any(
        item == idea_id if key == "has_idea" else _asks_for(item, idea_id)
        for key, value in limit.items()
        if key != "NOT"
        for item in _each(value)
    )


def has_income(effect: str, idea_id: str, variable_name: str) -> bool:
    """Whether ``effect`` already has an income of this idea with this variable."""
    return any(
        _asks_for(block.get("limit"), idea_id)
        and any(
            variable_name in inner or variable_name in _each(value)
            for inner in _blocks(block)
            for value in inner.values()
        )
        for block in _blocks(parse_script(effect))
    )


def tooltip_with(text: str, entry: str) -> str:
    """The ``text`` of the tooltip, as its file has it, with one more ``entry``.

    The text of an entry ends with a line break, so there is none between them.
    """
    old = _OLD_ENTRIES.search(text)
    end = old.start() if old else len(text)
    before = text[:end]
    gap = "" if _LINE_END.search(before) else "\\n"
    return before + gap + entry + text[end:]
