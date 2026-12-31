"""Put the edits of a focus tree into its file and leave the rest as it is.

An export writes the whole tree in the tool's layout. For an imported file that
rewrites every block, so a one-focus edit shows up as thousands of changed
lines. :func:`merge_focus_file` instead takes the file as it is written and changes
only what differs between two exports. :func:`merge_focus_file_versions` does the same
for a file that someone else has changed since the tree was loaded.

Both work on an outline of the file, in which one statement stands for each focus, and
then on the text of each focus that changed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from typing import NamedTuple

from hoi4cm.core.paths import convert_newlines, newline_style
from hoi4cm.focus_tree.rename import Renames, rename_in_script
from hoi4cm.script.merge import merge_block, merge_versions, renamed_blocks

_BLOCK_KEYS = ("focus", "shared_focus", "joint_focus")
_TOKEN = re.compile(
    r'"(?:[^"\\]|\\.)*"'
    r"|#[^\n]*"
    r"|[{}]"
    r"|(?<![A-Za-z0-9_.])(?P<key>" + "|".join(_BLOCK_KEYS) + r"|id)\s*=\s*"
)
_BLOCK_NAME = re.compile(r"([^\s{}=\"#]+)\s*=\s*\{")
_VALUE = re.compile(r'"([^"]*)"|([^\s{}#"]+)')
# The statement that stands for a focus. No script has a NUL character.
_STAND_IN = re.compile(r"\0(\d+)(?: = edited)?")

Span = tuple[str, int, int]


def focus_blocks(text: str) -> list[Span] | None:
    """``(id, start, end)`` of each focus block, or None when it can't tell.

    Blocks are ``focus`` at the first level of ``focus_tree`` and bare
    ``shared_focus`` or ``joint_focus`` blocks at the top of the file. Text with
    unbalanced braces, a block with no id or a repeated id gives None.
    """
    spans = _spans(text)
    if spans is None or len({focus_id for focus_id, _, _ in spans}) != len(spans):
        return None
    return spans


def repeated_id(text: str) -> str:
    """An ID that two different focuses of ``text`` have, or "".

    An import puts the script of such focuses together. A copy with the same script
    does no harm.
    """
    seen: dict[str, str] = {}
    for focus_id, start, end in _spans(text) or ():
        script = " ".join(text[start:end].split())
        if seen.setdefault(focus_id, script) != script:
            return focus_id
    return ""


def _spans(text: str) -> list[Span] | None:
    """:func:`focus_blocks`, also when an ID is repeated."""
    spans: list[Span] = []
    depth = 0
    block_depth = -1  # the depth a block opened at, or -1 outside one
    block_start = 0
    block_id: str | None = None
    key_start = key_end = -1  # the last block key, if a "{" may follow it
    for match in _TOKEN.finditer(text):
        token = match.group(0)
        key = match.group("key")
        if key == "id":
            if block_depth >= 0 and depth == block_depth + 1 and block_id is None:
                value = _VALUE.match(text, match.end())
                if value:
                    block_id = value.group(1) or value.group(2)
        elif key is not None:
            if block_depth < 0 and depth <= 1:
                key_start, key_end = match.start(), match.end()
        elif token == "{":
            if key_end == match.start():
                block_start = key_start
                block_depth = depth
                block_id = None
            key_end = -1
            depth += 1
        elif token == "}":
            key_end = -1
            depth -= 1
            if depth < 0:
                return None
            if depth == block_depth:
                if block_id is None:
                    return None
                spans.append((block_id, block_start, match.end()))
                block_depth = -1
    if depth != 0 or block_depth >= 0:
        return None
    return spans


class _Version(NamedTuple):
    """A focus file, with the place and the text of each focus."""

    text: str
    spans: list[Span]
    focuses: dict[str, str]


def _version(text: str) -> _Version | None:
    """The parts of ``text``, or None when its focuses can't be told apart."""
    spans = focus_blocks(text)
    if spans is None:
        return None
    focuses = {focus_id: text[start:end] for focus_id, start, end in spans}
    return _Version(text, spans, focuses)


def _without_ids(focuses: dict[str, str]) -> dict[str, str]:
    """``focuses`` with the same ID in place of each of theirs, except for its own.

    A rename changes an ID in every line that has it, such as a log line or the
    prerequisite of another focus. That doesn't make it a different focus.
    """
    same = Renames(dict.fromkeys(focuses, "_"))
    return {
        # Without the word before it, the block is no focus, so its ``id`` stays.
        focus_id: "focus = " + rename_in_script(text[text.index("{") :], same)[0]
        for focus_id, text in focuses.items()
    }


def _numbers(written: _Version, old: _Version, new: _Version) -> dict[str, str]:
    """A number for each focus ID. One that has another ID now keeps its number."""
    numbers = {focus_id: str(number) for number, focus_id in enumerate(old.focuses)}
    for one, other in ((written, new), (new, written)):
        gone = {key: old.focuses[key] for key in old.focuses if key not in one.focuses}
        added = {
            key: text
            for key, text in one.focuses.items()
            if key not in old.focuses and key not in other.focuses
        }
        renamed = renamed_blocks(_without_ids(gone), _without_ids(added))
        for focus_id, old_id in renamed.items():
            numbers[focus_id] = numbers[old_id]
    for focus_id in (*written.focuses, *new.focuses):
        numbers.setdefault(focus_id, str(len(numbers)))
    return numbers


def _outline(
    version: _Version, numbers: dict[str, str], edited: Collection[str] = ()
) -> str:
    """The text of ``version`` with a statement in the place of each focus.

    It has the number of the focus, and says when that is one of the ``edited`` ones.
    """
    parts = []
    position = 0
    for focus_id, start, end in version.spans:
        number = numbers[focus_id]
        parts += [version.text[position:start], f"\0{number}"]
        if number in edited:
            parts.append(" = edited")
        position = end
    return convert_newlines("".join([*parts, version.text[position:]]), "\n")


def _merge(
    written: str,
    old: str,
    new: str,
    merge_focus: Callable[[str, str | None, str], str],
) -> str | None:
    """``written`` with the changes from ``old`` to ``new``, or None.

    ``merge_focus`` gets the text of a focus that changed in the same order.
    """
    current, loaded, edited = _version(written), _version(old), _version(new)
    if current is None or loaded is None or edited is None:
        return None
    numbers = _numbers(current, loaded, edited)
    focuses, before, after = (
        {numbers[focus_id]: text for focus_id, text in version.focuses.items()}
        for version in (current, loaded, edited)
    )
    changed = {number for number, text in after.items() if text != before.get(number)}
    outline = merge_versions(
        _outline(current, numbers),
        _outline(loaded, numbers),
        _outline(edited, numbers, changed),
    )
    if outline is None:
        return None
    newline = newline_style(written)
    outline = convert_newlines(outline, newline)
    parts = []
    position = 0
    for match in _STAND_IN.finditer(outline):
        number = match[1]
        focus = focuses.get(number)
        if number in changed:
            text = after[number]
            if focus is not None:
                text = merge_focus(focus, before.get(number), text)
            focus = convert_newlines(text, newline)
        if focus is None:
            return None
        parts += [outline[position : match.start()], focus]
        position = match.end()
    merged = "".join([*parts, outline[position:]])
    # A focus that others have moved into or out of the tree can be there twice.
    return None if focus_blocks(merged) is None else merged


def merge_focus_file(
    written: str, old: str, new: str, *, whole: bool = False
) -> str | None:
    """The file ``written`` with the changes made from ``old`` to ``new``.

    ``old`` is the tool's export of ``written`` and ``new`` the one to write. What is
    the same in both keeps the text it has in the file, down to single statements of a
    focus. With ``whole``, a focus that changed takes all of its text from ``new``. None
    when the focuses of a text can't be told apart.
    """

    def merge_focus(written: str, old: str | None, new: str) -> str:
        if whole or old is None:
            return new
        text = convert_newlines(written, "\n")
        merged = merge_block(text, old, new, nested=set(_BLOCK_NAME.findall(new)))
        if merged is None or ("\n" in merged and "\n" not in text):
            return new
        return merged

    return _merge(written, old, new, merge_focus)


def merge_focus_file_versions(current: str, loaded: str, edited: str) -> str | None:
    """The file ``current`` with the changes made from ``loaded`` to ``edited``.

    All three are versions of one file, which someone else may have changed since it was
    loaded. The result has both sets of changes, as in
    :func:`~hoi4cm.script.merge.merge_versions`.
    """

    def merge_focus(current: str, loaded: str | None, edited: str) -> str:
        return merge_versions(current, loaded or "", edited) or edited

    return _merge(current, loaded, edited, merge_focus)


__all__ = [
    "focus_blocks",
    "merge_focus_file",
    "merge_focus_file_versions",
    "repeated_id",
]
