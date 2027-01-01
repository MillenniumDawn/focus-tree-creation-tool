"""Apply an edit to a script block without rewriting the rest of it.

A wizard models only part of what a block can hold, so rendering an imported
block from its fields loses whatever the wizard does not know. Instead,
:func:`merge_block` takes the block as it was written, what the wizard renders
for it unedited, and what it renders now. Only statements that differ between
the two renderings change in the written block.

:func:`merge_versions` puts an edit into a script that someone else may have changed
since the wizard read it.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from functools import cached_property
from math import inf
from operator import itemgetter
from typing import NamedTuple

from hoi4cm.core.paths import convert_newlines

_STRING = r'"(?:[^"\\]|\\.)*"'
_GAP = re.compile(r"(?:\s+|#[^\n]*)*")
_TAIL = re.compile(r"[ \t]*#[^\n]*")
_WORD = re.compile(_STRING + r'|[^\s{}="#<>]+')
_OPERATOR = re.compile(r"[<>!]=|[=<>]")
_BRACE = re.compile(_STRING + r"|#[^\n]*|[{}]")
_BLANK_LINE = re.compile(r"\n[ \t]*\n")
# What a record often has more than one of.
_LISTS = frozenset(
    "shared_focus joint_focus prerequisite mutually_exclusive offset option "
    "modifier targeted_modifier".split()
)
# The blocks that hold effects or triggers. Any of these can be there several times.
_SCRIPTS = frozenset(
    "activation ai_chance ai_will_do allow_branch allowed allowed_civil_war available "
    "bypass bypass_effect cancel cancel_effect cancel_trigger complete_effect "
    "complete_tooltip completion_reward country custom_cost_trigger enable immediate "
    "mean_time_to_happen on_add on_remove option remove_effect remove_trigger "
    "select_effect target_root_trigger target_trigger timeout_effect trigger "
    "visible".split()
)
# What such a block, or one in it, has only once.
_SCRIPT_FIELDS = frozenset(
    "ai_chance base days factor limit months name trigger".split()
)
# What most options of an event have, so it can't tell them apart.
_IN_ALL_OPTIONS = frozenset(("ai_chance", "log", "name"))


@dataclass(eq=False)
class _Statement:
    """``key = value`` or a bare value, with the space and comments around it."""

    key: str
    # The space and comments before it.
    gap: str
    text: str
    # Where the block's contents start and end in ``text``; None for a scalar.
    body: tuple[int, int] | None = None
    # The comment after it on the same line.
    tail: str = ""

    @cached_property
    def same_as(self) -> str:
        """The text without its layout, to compare two renderings."""
        return " ".join(self.text.split())

    @cached_property
    def contents(self) -> list[_Statement]:
        """What a block holds. Nothing for a value, or a block this can't split."""
        inside = self.body and _statements(self.text[slice(*self.body)])
        return inside[:-1] if inside else []

    @cached_property
    def parts(self) -> frozenset[str]:
        """What a block holds, to compare it with another one."""
        return frozenset(part.same_as for part in self.contents)

    @cached_property
    def names(self) -> frozenset[str]:
        """What a block has as its ``name``, such as an option of an event."""
        return frozenset(part.same_as for part in self.contents if part.key == "name")


# For statements of one text, those of another that they are.
_Pairs = dict[_Statement, _Statement]


class _Block(NamedTuple):
    """``name = { ... }`` in its parts. Both braces count as statements."""

    name: str
    operator: str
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


def _tail(text: str, position: int) -> str:
    """The comment that follows on the same line, if there is one."""
    match = _TAIL.match(text, position)
    return match.group() if match else ""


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
        tail = _tail(text, end)
        found.append(_Statement(word.group(), gap, text[start:end], body, tail))
        position = end + len(tail)


def _joined(statements: Iterable[_Statement]) -> str:
    """The text of ``statements``. One that follows a comment gets a new line."""
    parts = []
    tail = ""
    for item in statements:
        gap = item.gap
        if tail and not gap.lstrip(" \t").startswith("\n"):
            gap = "\n" + gap.lstrip(" \t")
        parts += [gap, item.text, item.tail]
        tail = item.tail
    return "".join(parts)


def _block(text: str) -> _Block | None:
    """The parts of ``text``, or None if it isn't one block this can split."""
    parts = _statements(text)
    if parts is None or len(parts) != 2 or parts[0].body is None:
        return None
    name, script = parts[0].key, parts[0].text
    start, end = parts[0].body
    brace = _Statement("{", "", "{", tail=_tail(script[:end], start))
    inside = _statements(script[start + len(brace.tail) : end])
    if inside is None:
        return None
    inside[-1] = _Statement("}", inside[-1].gap, "}")
    return _Block(name, script[len(name) : start - 1], [brace, *inside])


def _empty_block(key: str) -> _Statement:
    return _Statement(key, "", f"{key} = {{}}", (0, 0))


def _grouped(statements: Iterable[_Statement]) -> dict[str, list[_Statement]]:
    groups: dict[str, list[_Statement]] = {}
    for statement in statements:
        groups.setdefault(statement.key, []).append(statement)
    return groups


def _likeness(one: _Statement, other: _Statement) -> tuple[bool, bool, int]:
    """Whether two statements share the key and a ``name``, and how alike they are.

    Two that differ in one of these, such as two options of an event, score below 0
    unless more than half of their contents is the same.
    """
    same = len(one.parts & other.parts)
    same_key, same_name = one.key == other.key, not one.names.isdisjoint(other.names)
    if not same_key or (one.names and other.names and not same_name):
        more_than_half = 2 * same - max(len(one.parts), len(other.parts))
        return same_key, same_name, more_than_half or -1
    if not (one.parts and other.parts):
        return same_key, same_name, int(one.same_as == other.same_as)
    keys = {part.key for part in one.contents} & {part.key for part in other.contents}
    return same_key, same_name, 2 * same + len(keys)


def _is_same_one(one: _Statement, other: _Statement) -> bool:
    """Whether two items of a list are one, by its name or more than half of it.

    Both sides can number a new option of an event the same way, so for these it takes
    more than half of what sets an option apart.
    """
    if one.same_as == other.same_as:
        return True
    here, there = one.parts, other.parts
    if one.key == "option":
        here, there = (
            frozenset(
                part.same_as
                for part in item.contents
                if part.key not in _IN_ALL_OPTIONS
            )
            for item in (one, other)
        )
    elif _likeness(one, other)[1]:
        return True
    return here == there or 2 * len(here & there) > max(len(here), len(there))


def _most_alike(
    one: Sequence[_Statement], other: Sequence[_Statement], least: float
) -> _Pairs:
    """Pair statements, those first that are the most alike.

    Two that score below ``least`` are no pair. Equally good ones keep their order.
    """
    candidates = [
        (likeness, first, second)
        for first in one
        for second in other
        if (likeness := _likeness(first, second))[-1] >= least
    ]
    pairs: _Pairs = {}
    paired = set()
    for _score, first, second in sorted(candidates, key=itemgetter(0), reverse=True):
        if first not in pairs and second not in paired:
            pairs[first] = second
            paired.add(second)
    return pairs


def _pairs(one: Sequence[_Statement], other: Sequence[_Statement]) -> _Pairs:
    """Which statement of ``other`` each one of ``one`` is, in two versions of a script.

    What is the same in both comes first, in its order, because a line can be there more
    than once. Then come those that only moved. Before that, another one with the same
    key can't be told from an edited one.
    """
    matcher = SequenceMatcher(
        None,
        [statement.same_as for statement in one],
        [statement.same_as for statement in other],
        autojunk=False,
    )
    pairs: _Pairs = {}
    changed = []
    for tag, start, end, other_start, other_end in matcher.get_opcodes():
        here, there = one[start:end], other[other_start:other_end]
        if tag == "equal":
            pairs.update(zip(here, there, strict=True))
        else:
            changed.append((here, there))
    moved: dict[str, list[_Statement]] = {}
    for statement in _without(other, pairs.values()):
        moved.setdefault(statement.same_as, []).append(statement)
    for statement in _without(one, pairs):
        if same := moved.get(statement.same_as):
            pairs[statement] = same.pop(0)
    for here, there in changed:
        groups = _grouped(_without(there, pairs.values()))
        for key, group in _grouped(_without(here, pairs)).items():
            pairs |= _most_alike(group, groups.get(key, []), -inf)
    # What is left has another place and another text, or another name.
    left, left_there = (
        [statement for statement in statements if statement.contents]
        for statements in (_without(one, pairs), _without(other, pairs.values()))
    )
    return pairs | _most_alike(left, left_there, 1)


def _without(
    statements: Iterable[_Statement], others: Iterable[_Statement]
) -> list[_Statement]:
    known = set(others)
    return [statement for statement in statements if statement not in known]


def _moved(
    old: Sequence[_Statement], new: Sequence[_Statement], origins: _Pairs
) -> set[_Statement]:
    """The statements of ``new`` that the edit put into another place."""
    positions = {statement: index for index, statement in enumerate(old)}
    known = [statement for statement in new if statement in origins]
    order = [positions[origins[statement]] for statement in known]
    matcher = SequenceMatcher(None, sorted(order), order, autojunk=False)
    moved = set(known)
    for block in matcher.get_matching_blocks():
        moved -= set(known[block.b : block.b + block.size])
    return moved


def _swap_value(
    written: _Statement, old: _Statement, new: _Statement, *, once: bool = False
) -> bool:
    """Change a value shown as ``key = value`` inside the block it came from.

    ``title = { text = my.t trigger = { ... } }`` shows as ``title = my.t``. With
    ``once``, a value that is there several times stays, because any of them can be
    another one.
    """
    if old.body or new.body:
        return False
    before = _OPERATOR.split(old.same_as, maxsplit=1)[-1].strip()
    after = _OPERATOR.split(new.same_as, maxsplit=1)[-1].strip()
    pattern = rf"(?<![^\s={{}}]){re.escape(before)}(?![^\s={{}}#])"
    text, count = re.subn(pattern, lambda _match: after, written.text)
    if once and count > 1:
        return False
    written.text = text
    return count > 0


def _comments_at(statement: _Statement) -> list[str]:
    """Each comment above ``statement``, and the one behind it or ``""``."""
    above = [line.strip() for line in statement.gap.split("\n") if line.strip()]
    return [*above, statement.tail.strip()]


def _comments(statements: Iterable[_Statement]) -> Counter[str]:
    """How often each comment is between ``statements``."""
    return Counter(
        line for statement in statements for line in _comments_at(statement) if line
    )


def _edited_comments(
    old: Iterable[_Statement], origins: _Pairs
) -> dict[str, list[str]]:
    """What each comment in ``old`` has become, once for every time that it is there.

    It is an edited one when there are still as many at its statement. Any other one
    stands for itself.
    """
    now = {before: statement for statement, before in origins.items()}
    edited: dict[str, list[str]] = {}
    for statement in old:
        lines = _comments_at(statement)
        new_lines = _comments_at(now.get(statement, statement))
        if len(new_lines) != len(lines):
            new_lines = lines
        for line, new_line in zip(lines, new_lines, strict=True):
            edited.setdefault(line, []).append(new_line or line)
    return edited


def _swap_comments(
    written: Sequence[_Statement], edited: Mapping[str, list[str]]
) -> Counter[str]:
    """Change the ``edited`` comments where they are written, and count the old ones.

    If one is written more or less often than it is in ``edited``, there is no telling
    which of them it was.
    """
    known = _comments(written)
    waiting = {
        line: list(lines) for line, lines in edited.items() if len(lines) == known[line]
    }
    swapped: Counter[str] = Counter()
    for item in written:
        lines = [*item.gap.split("\n"), item.tail]
        for index, line in enumerate(lines):
            comment = line.strip()
            if comment in waiting and (new := waiting[comment].pop(0)) != comment:
                lines[index] = line.replace(comment, new)
                swapped[comment] += 1
        item.gap, item.tail = "\n".join(lines[:-1]), lines[-1]
    return swapped


def _breaks_line(written: str, merged: str) -> bool:
    """True when a block written on one line no longer fits on it."""
    return "\n" not in written and "\n" in merged


def _shown_in_full(written: _Statement, old: _Statement) -> bool:
    """Whether the wizard rendered every statement of a written block."""
    return written.parts <= old.parts


class _Merge:
    """The statements of one written block while an edit is applied to them.

    Without ``nested``, the edit is to another version of the same script. ``scripts``
    has the keys of the blocks with effects or triggers, or is None inside one.
    """

    def __init__(
        self,
        written: list[_Statement],
        nested: Collection[str] | None,
        scripts: Collection[str] | None = (),
    ) -> None:
        self.written = written
        self._nested = nested
        self._scripts = scripts
        # The written statement that each one of the edited script has become.
        self._placed: _Pairs = {}
        # Those that aren't written yet.
        self._pending: _Pairs = {}

    def apply(self, old: list[_Statement], new: list[_Statement]) -> None:
        """Change what differs between ``old`` and ``new``."""
        origins = _pairs(new, old)
        shown, edited = _comments(old), _comments(new)
        swapped = _swap_comments(self.written, _edited_comments(old, origins))
        # The other version may have some of the new comments already.
        added = edited - shown - (_comments(self.written) - shown)
        _remove_comments(self.written, shown - edited - swapped)
        if self._nested is None:
            counterparts = _pairs(old, self.written)
        else:
            counterparts = self._by_count(old, new)
        self._change(old, new, origins, counterparts)
        if self._nested is None:
            self._join(_without(self.written, counterparts.values()))
        for index, statement in enumerate(new):
            if statement in self._pending:
                self._insert(self._pending[statement], new[:index])
                self._placed[statement] = self._pending[statement]
        self._add_comments(new, added)

    def _change(
        self,
        old: Sequence[_Statement],
        new: Sequence[_Statement],
        origins: _Pairs,
        counterparts: _Pairs,
    ) -> None:
        """Change, move and remove statements, and note those to add.

        ``origins`` gives the ``old`` statement for each ``new`` one, and
        ``counterparts`` the written one for each ``old`` one.
        """
        moved = _moved(old, new, origins)
        for statement in new:
            if statement in self._placed or statement in self._pending:
                continue
            before = origins.get(statement)
            if before is None:
                self._add(statement)
                continue
            current = counterparts.get(before)
            changed = before.same_as != statement.same_as
            if current is None:
                # It is gone from the other version. An edited one comes back.
                if changed:
                    self._add(statement)
                continue
            if changed:
                self._replace(current, before, statement)
            if statement in moved:
                if current is self.written[0]:
                    # The first one in a file can have no line break before it.
                    current.gap = "\n\n" + current.gap
                self.written.remove(current)
                self._pending[statement] = current
            else:
                self._placed[statement] = current
        for before in _without(old, origins.values()):
            if before in counterparts:
                self._drop(counterparts[before])

    def _by_count(self, old: Sequence[_Statement], new: Sequence[_Statement]) -> _Pairs:
        """The written statement for each ``old`` one, which the wizard rendered.

        Those with one key are rendered in the order in which they are written. When
        there are more or fewer of them, the wizard shows them differently from how they
        are written, and there is no telling which one an edit belongs to.
        """
        counterparts: _Pairs = {}
        written_by_key = _grouped(self.written)
        old_by_key, new_by_key = _grouped(old), _grouped(new)
        for key in {**old_by_key, **new_by_key}:
            written = written_by_key.get(key, [])
            before, after = old_by_key.get(key, []), new_by_key.get(key, [])
            if len(written) == len(before):
                counterparts.update(zip(before, written, strict=True))
            elif [part.same_as for part in before] == [part.same_as for part in after]:
                self._placed.update(zip(after, written, strict=False))
            else:
                self._overwrite(written, before, after)
        return counterparts

    def _overwrite(
        self,
        written: Sequence[_Statement],
        old: Sequence[_Statement],
        new: Sequence[_Statement],
    ) -> None:
        """Put ``new``, all with one key, in the place of the ``written`` ones."""
        if len(new) == len(written) == 1 and not old:
            # The wizard showed nothing of it, so all that a block holds stays.
            self._replace(written[0], _empty_block(new[0].key), new[0])
            self._placed[new[0]] = written[0]
            return
        if len(old) == len(new) == 1 and len(written) > 1:
            swapped = [_swap_value(item, old[0], new[0]) for item in written]
            if any(swapped):
                self._placed[new[0]] = written[swapped.index(True)]
                return
        for statement in written[len(new) :]:
            self._drop(statement)
        for kept, statement in zip(written, new, strict=False):
            kept.text = statement.text
            self._placed[statement] = kept
        for statement in new[len(written) :]:
            self._add(statement)

    def _join(self, written: Iterable[_Statement]) -> None:
        """Put what the edit adds into what the other version adds likewise."""
        pending, everything = _grouped(self._pending), _grouped(self.written)
        for key, alike in _grouped(written).items():
            added = pending.get(key, [])
            # The only one on each side is the same thing, even with another value. In
            # a list, and among effects or triggers, it can be one from each side.
            if self._scripts is None:
                is_list = key not in _SCRIPT_FIELDS
            else:
                is_list = key in _LISTS
            is_list = is_list or not len(added) == len(everything[key]) == 1
            pairs = _most_alike(added, alike, 1 if is_list else 0)
            for statement, current in pairs.items():
                if is_list and not _is_same_one(statement, current):
                    continue
                if current.same_as != statement.same_as:
                    self._replace(current, _empty_block(key), statement)
                self._placed[statement] = current
                del self._pending[statement]

    def _replace(self, written: _Statement, old: _Statement, new: _Statement) -> None:
        if written.text == old.text:
            written.text = new.text
            return
        nested = self._nested is None or written.key in self._nested
        if nested and written.body and old.body and new.body:
            in_script = self._scripts is None or written.key in self._scripts
            merged = merge_block(
                written.text,
                old.text,
                new.text,
                nested=self._nested,
                scripts=None if in_script else self._scripts,
            )
            if merged is None or (
                self._nested is not None
                and _breaks_line(written.text, merged)
                and _shown_in_full(written, old)
            ):
                merged = new.text
            written.text = merged
            return
        once = self._nested is None
        if not (written.body and _swap_value(written, old, new, once=once)):
            written.text = new.text

    def _drop(self, written: _Statement) -> None:
        """Remove a statement. The comments around it stay."""
        index = self.written.index(written)
        above, newline, indent = written.gap.rpartition("\n")
        above, tail = above.rstrip(), written.tail
        if above and tail:
            tail = newline + indent + tail.strip()
        following = self.written[index + 1]
        if above and "\n" not in following.gap:
            # It was on the same line, and must not become part of the comment.
            following.gap = newline + indent + following.gap.lstrip()
        following.gap = above + tail + following.gap
        del self.written[index]

    def _add(self, new: _Statement) -> None:
        """Have ``new`` inserted once everything else is in its place."""
        _above, newline, indent = new.gap.rpartition("\n")
        gap = newline + indent
        if self._nested is None and _BLANK_LINE.search(new.gap):
            # Not how the wizard renders it, but how it is written.
            gap = "\n" + gap
        self._pending[new] = replace(new, gap=gap, tail="")

    def _insert(self, item: _Statement, before: Sequence[_Statement]) -> None:
        """Put ``item`` after the nearest statement rendered before it.

        If there is none, it goes to the end of the file.
        """
        for earlier in reversed(before):
            if earlier in self._placed:
                index = self.written.index(self._placed[earlier]) + 1
                self.written.insert(index, item)
                # The first one in a block can follow the brace without a space.
                for statement in self.written[index:-1][:2]:
                    statement.gap = statement.gap or " "
                return
        end = self.written[-1]
        gap = item.gap if "\n" in item.gap else "\n\n"
        item.gap = end.gap.rstrip() + gap
        end.gap = "\n" if end.gap.endswith("\n") else ""
        self.written.insert(-1, item)

    def _add_comments(self, new: Iterable[_Statement], added: Counter[str]) -> None:
        """Put the ``added`` comments next to the statements that they are at."""
        above: list[str] = []
        for statement in new:
            lines = statement.gap.split("\n")
            above += [line for line in lines if _take(added, line)]
            tail = statement.tail if _take(added, statement.tail) else ""
            current = self._placed.get(statement)
            if current is None:
                continue
            if above:
                gap, _newline, indent = current.gap.rpartition("\n")
                current.gap = "\n".join([gap, *above, indent])
                above = []
            current.tail += tail


def _take(comments: Counter[str], line: str) -> bool:
    """Count a comment down. False when there is none left of it."""
    comment = line.strip()
    found = comments[comment] > 0
    comments[comment] -= found
    return found


def _remove_comments(statements: Iterable[_Statement], removed: Counter[str]) -> None:
    for item in statements:
        lines = item.gap.split("\n")
        item.gap = "\n".join(line for line in lines if not _take(removed, line))
        if _take(removed, item.tail):
            item.tail = ""


def merge_statements(
    written: str,
    old: str,
    new: str,
    *,
    nested: Collection[str] | None = (),
    scripts: Collection[str] | None = (),
) -> str | None:
    """``written`` with the statements that differ from ``old`` to ``new`` changed.

    Blocks whose key is in ``nested`` are merged statement by statement, too;
    any other changed block takes its text from ``new``. ``nested`` is None when
    :func:`merge_versions` asks, which also gives ``scripts``. None when one of the
    texts can't be split into statements.
    """
    parts = _statements(written), _statements(old), _statements(new)
    if parts[0] is None or parts[1] is None or parts[2] is None:
        return None
    merge = _Merge(parts[0], nested, scripts)
    merge.apply(parts[1], parts[2])
    merged = _joined(merge.written)
    # What was between the first statements isn't left at the top without them.
    return merged if written.startswith("\n") else merged.lstrip("\n")


def merge_block(
    written: str,
    old: str,
    new: str,
    *,
    nested: Collection[str] | None = (),
    scripts: Collection[str] | None = (),
) -> str | None:
    """:func:`merge_statements` for the contents of one ``name = { ... }`` block.

    A name that differs from ``old`` to ``new`` changes, too. None when the texts aren't
    one block each.
    """
    block, before, after = _block(written), _block(old), _block(new)
    if block is None or before is None or after is None:
        return None
    merge = _Merge(block.statements, nested, scripts)
    merge.apply(before.statements, after.statements)
    name = block.name if after.name == before.name else after.name
    return name + block.operator + _joined(merge.written)


def merge_versions(current: str, loaded: str, edited: str) -> str | None:
    """``current`` with the changes made from ``loaded`` to ``edited``.

    All three are versions of one script, which someone else may have changed since it
    was loaded. The result has both sets of changes. Where both change one value, it
    is the one in ``edited``, and when both add something, it has both. None when one
    can't be split into statements. ``current`` can have any line ends, and the result
    has ``\\n``.

    When ``loaded`` is empty, nobody knows what has changed. An effect in ``edited``
    then replaces the one with its key in ``current``, because it can be an edit of it.
    """
    current = convert_newlines(current, "\n")
    scripts = _SCRIPTS if loaded.strip() else ()
    return merge_statements(current, loaded, edited, nested=None, scripts=scripts)


def emptied_blocks(current: str, loaded: str, edited: str) -> list[str]:
    """The names of the blocks to keep in ``current`` for what others added to them.

    These are the top-level blocks of ``loaded`` that ``edited`` doesn't have any more,
    under any name, while ``current`` has something new in them.
    """
    versions = []
    for text in (convert_newlines(current, "\n"), loaded, edited):
        found = _statements(text) or []
        versions.append({item.key: item for item in found if item.body})
    theirs, before, after = versions
    gone = {key: item.text for key, item in before.items() if key not in after}
    added = {key: item.text for key, item in after.items() if key not in before}
    renamed = renamed_blocks(gone, added).values()
    return [
        key
        for key in gone
        if key in theirs
        and key not in renamed
        and {part.key for part in theirs[key].contents}
        - {part.key for part in before[key].contents}
    ]


def renamed_blocks(old: Mapping[str, str], new: Mapping[str, str]) -> dict[str, str]:
    """The name in ``old`` of the blocks in ``new`` that are there under another one.

    Both have the text of blocks by their names. A block is the same one when more than
    half of what it holds is.
    """
    before, after = (
        [
            replace(statements[0], key=name)
            for name, text in blocks.items()
            if (statements := _statements(text))
        ]
        for blocks in (old, new)
    )
    return {now.key: was.key for was, now in _most_alike(before, after, 1).items()}


def is_mergeable(text: str) -> bool:
    """Whether :func:`merge_block` can change the block ``text``."""
    return _block(text) is not None


__all__ = [
    "emptied_blocks",
    "is_mergeable",
    "merge_block",
    "merge_statements",
    "merge_versions",
    "renamed_blocks",
]
