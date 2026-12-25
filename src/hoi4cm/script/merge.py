"""Apply an edit to a script block without rewriting the rest of it.

A wizard models only part of what a block can hold, so rendering an imported
block from its fields loses whatever the wizard does not know. Instead,
:func:`merge_block` takes the block as it was written, what the wizard renders
for it unedited, and what it renders now. Only statements that differ between
the two renderings change in the written block.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import cached_property
from typing import NamedTuple

_STRING = r'"(?:[^"\\]|\\.)*"'
_GAP = re.compile(r"(?:\s+|#[^\n]*)*")
_WORD = re.compile(_STRING + r'|[^\s{}="#<>]+')
_OPERATOR = re.compile(r"[<>!]=|[=<>]")
_BRACE = re.compile(_STRING + r"|#[^\n]*|[{}]")


@dataclass
class _Statement:
    """``key = value`` or a bare value, with the space and comments before it."""

    key: str
    gap: str
    text: str
    # Where the block's contents start and end in ``text``; None for a scalar.
    body: tuple[int, int] | None = None

    @cached_property
    def same_as(self) -> str:
        """The text without its layout, to compare two renderings."""
        return " ".join(self.text.split())


class _Block(NamedTuple):
    """``name = { ... }`` in its parts, up to the closing brace."""

    name: str
    opening: str
    statements: list[_Statement]


def _close(text: str, start: int) -> int:
    """The index just past the brace closing the one at ``start``, or -1."""
    depth = 0
    for match in _BRACE.finditer(text, start):
        if match.group() == "{":
            depth += 1
        elif match.group() == "}":
            depth -= 1
            if depth == 0:
                return match.end()
    return -1


def _gap_end(text: str, position: int) -> int:
    match = _GAP.match(text, position)
    return match.end() if match else position


def _statements(text: str) -> list[_Statement] | None:
    """The top-level statements of ``text``.

    The last one is empty and only holds the space and comments at the end.
    None for text this can't split, such as one with unbalanced braces.
    """
    found = []
    position = 0
    while True:
        start = _gap_end(text, position)
        if start >= len(text):
            found.append(_Statement("", text[position:], ""))
            return found
        gap = text[position:start]
        word = _WORD.match(text, start)
        if word is None:
            return None
        end = word.end()
        body = None
        operator = _OPERATOR.match(text, _gap_end(text, end))
        if operator:
            value = _gap_end(text, operator.end())
            if text.startswith("{", value):
                end = _close(text, value)
                if end < 0:
                    return None
                body = (value + 1 - start, end - 1 - start)
            else:
                scalar = _WORD.match(text, value)
                if scalar is None:
                    return None
                end = scalar.end()
        found.append(_Statement(word.group(), gap, text[start:end], body))
        position = end


def _block(text: str) -> _Block | None:
    """The parts of ``text``, or None if it isn't one block this can split."""
    parts = _statements(text)
    if parts is None or len(parts) != 2 or parts[0].body is None:
        return None
    name, script = parts[0].key, parts[0].text
    start, end = parts[0].body
    inside = _statements(script[start:end])
    if inside is None:
        return None
    return _Block(name, script[len(name) : start], inside)


def _grouped(statements: Sequence[_Statement]) -> dict[str, list[_Statement]]:
    groups: dict[str, list[_Statement]] = {}
    for statement in statements:
        groups.setdefault(statement.key, []).append(statement)
    return groups


def _swap_value(written: _Statement, old: _Statement, new: _Statement) -> bool:
    """Change a value shown as ``key = value`` inside the block it came from.

    ``title = { text = my.t trigger = { ... } }`` shows as ``title = my.t``.
    """
    if old.body or new.body:
        return False
    before = _OPERATOR.split(old.same_as, maxsplit=1)[-1].strip()
    after = _OPERATOR.split(new.same_as, maxsplit=1)[-1].strip()
    pattern = rf"(?<![^\s={{}}]){re.escape(before)}(?![^\s={{}}#])"
    text, count = re.subn(pattern, lambda _match: after, written.text)
    written.text = text
    return count > 0


def _breaks_line(written: str, merged: str) -> bool:
    """True when a block written on one line no longer fits on it."""
    return "\n" not in written and "\n" in merged


def _shown_in_full(written: _Statement, old: _Statement) -> bool:
    """Whether the wizard rendered every statement of a written block."""
    if not written.body or not old.body:
        return False
    held = _statements(written.text[slice(*written.body)]) or []
    shown = _statements(old.text[slice(*old.body)]) or []
    return {part.same_as for part in held} <= {part.same_as for part in shown}


class _Merge:
    """The statements of one written block while an edit is applied to them."""

    def __init__(self, written: list[_Statement], nested: Collection[str]) -> None:
        self.written = written
        self._nested = nested
        # For each rendered statement, by identity, the written one it became.
        self._placed: dict[int, _Statement] = {}

    def _replace(self, written: _Statement, old: _Statement, new: _Statement) -> None:
        if written.key in self._nested and written.body and old.body and new.body:
            merged = merge_block(written.text, old.text, new.text, nested=self._nested)
            if merged is None or (
                _breaks_line(written.text, merged) and _shown_in_full(written, old)
            ):
                merged = new.text
            written.text = merged
            return
        if not (written.body and _swap_value(written, old, new)):
            written.text = new.text

    def _drop(self, written: _Statement) -> None:
        index = next(i for i, item in enumerate(self.written) if item is written)
        if "#" in written.gap:
            # Comments above a removed statement stay in the block.
            following = self.written[index + 1]
            following.gap = written.gap.rstrip(" \t\n") + following.gap
        del self.written[index]

    def _insert(self, new: _Statement, before: Sequence[_Statement]) -> None:
        """Put ``new`` after the nearest statement rendered before it."""
        index = 0
        for earlier in reversed(before):
            anchor = self._placed.get(id(earlier))
            if anchor is not None:
                index = 1 + next(
                    i for i, item in enumerate(self.written) if item is anchor
                )
                break
        gap = "\n" + new.gap.rpartition("\n")[2] if "\n" in new.gap else " "
        # A comment on the same line belongs to the statement before it.
        following = self.written[index]
        same_line, newline, rest = following.gap.partition("\n")
        if "#" in same_line:
            gap, following.gap = same_line + gap, newline + rest
        added = _Statement(new.key, gap, new.text, new.body)
        self.written.insert(index, added)
        self._placed[id(new)] = added

    def apply(self, old: list[_Statement], new: list[_Statement]) -> None:
        written_by_key = _grouped(self.written)
        old_by_key, new_by_key = _grouped(old), _grouped(new)
        pending: set[int] = set()
        for key in dict.fromkeys([*old_by_key, *new_by_key]):
            pending |= self._apply_key(
                written_by_key.get(key, []),
                old_by_key.get(key, []),
                new_by_key.get(key, []),
            )
        for index, statement in enumerate(new):
            if id(statement) in pending:
                self._insert(statement, new[:index])

    def _apply_key(
        self,
        written: list[_Statement],
        old: list[_Statement],
        new: list[_Statement],
    ) -> set[int]:
        """Apply one key's changes; returns the statements still to be added."""
        if not old and len(written) == len(new) == 1 and written[0].body:
            # The wizard showed nothing of this block, so all it holds stays.
            old = (_statements(f"{new[0].key} = {{}}") or [])[:1]
        old_texts = [statement.same_as for statement in old]
        new_texts = [statement.same_as for statement in new]
        if old_texts == new_texts:
            for statement, kept in zip(new, written, strict=False):
                self._placed[id(statement)] = kept
            return set()
        if len(written) != len(old):
            if len(old) == len(new) == 1 and len(written) > 1:
                swapped = [_swap_value(item, old[0], new[0]) for item in written]
                if any(swapped):
                    self._placed[id(new[0])] = written[swapped.index(True)]
                    return set()
            # The wizard shows these differently from how they are written, so
            # there is no telling which one an edit belongs to.
            for statement in written[len(new) :]:
                self._drop(statement)
            for kept, statement in zip(written, new, strict=False):
                kept.text = statement.text
                self._placed[id(statement)] = kept
            return {id(statement) for statement in new[len(written) :]}
        pending: set[int] = set()
        matcher = SequenceMatcher(None, old_texts, new_texts, autojunk=False)
        for _tag, a1, a2, b1, b2 in matcher.get_opcodes():
            shared = min(a2 - a1, b2 - b1)
            for offset in range(shared):
                kept, statement = written[a1 + offset], new[b1 + offset]
                before = old[a1 + offset]
                if before.same_as != statement.same_as:
                    self._replace(kept, before, statement)
                self._placed[id(statement)] = kept
            for statement in written[a1 + shared : a2]:
                self._drop(statement)
            pending |= {id(statement) for statement in new[b1 + shared : b2]}
        return pending


def merge_statements(
    written: str, old: str, new: str, *, nested: Collection[str] = ()
) -> str | None:
    """``written`` with the statements that differ from ``old`` to ``new`` changed.

    Blocks whose key is in ``nested`` are merged statement by statement, too;
    any other changed block takes its text from ``new``. None when one of the
    texts can't be split into statements.
    """
    parts = _statements(written), _statements(old), _statements(new)
    if parts[0] is None or parts[1] is None or parts[2] is None:
        return None
    return _merged(parts[0], parts[1], parts[2], nested)


def merge_block(
    written: str, old: str, new: str, *, nested: Collection[str] = ()
) -> str | None:
    """:func:`merge_statements` for the contents of one ``name = { ... }`` block.

    The name comes from ``new``. None when the texts aren't one block each.
    """
    block, before, after = _block(written), _block(old), _block(new)
    if block is None or before is None or after is None:
        return None
    body = _merged(block.statements, before.statements, after.statements, nested)
    return f"{after.name}{block.opening}{body}}}"


def _merged(
    written: list[_Statement],
    old: list[_Statement],
    new: list[_Statement],
    nested: Collection[str],
) -> str:
    merge = _Merge(written, nested)
    merge.apply(old, new)
    return "".join(item.gap + item.text for item in merge.written)


def is_mergeable(text: str) -> bool:
    """Whether :func:`merge_block` can change the block ``text``."""
    return _block(text) is not None


__all__ = ["is_mergeable", "merge_block", "merge_statements"]
