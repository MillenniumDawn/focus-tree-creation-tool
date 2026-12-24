"""Keep a focus file's own layout for the focuses an export did not change.

An export writes the whole tree in the tool's layout. For an imported file that
rewrites every block, so a one-focus edit shows up as thousands of changed
lines. :func:`splice_changed_focuses` instead takes the file as it is on disk
and edits only the focus blocks whose export changed, removes the deleted ones
and adds the new ones after their neighbour.
"""

from __future__ import annotations

import re

from hoi4cm.core.paths import convert_newlines, newline_style
from hoi4cm.script.merge import merge_block

_BLOCK_KEYS = ("focus", "shared_focus", "joint_focus")
_TOKEN = re.compile(
    r'"(?:[^"\\]|\\.)*"'
    r"|#[^\n]*"
    r"|[{}]"
    r"|(?<![A-Za-z0-9_.])(?P<key>" + "|".join(_BLOCK_KEYS) + r"|id)\s*=\s*"
)
_BLOCK_NAME = re.compile(r"([^\s{}=\"#]+)\s*=\s*\{")
_VALUE = re.compile(r'"([^"]*)"|([^\s{}#"]+)')

Span = tuple[str, int, int]


def focus_blocks(text: str) -> list[Span] | None:
    """``(id, start, end)`` of each focus block, or None when it can't tell.

    A block starts at its line's indentation and ends after its closing brace.
    Blocks are ``focus`` at the first level of ``focus_tree`` and bare
    ``shared_focus`` or ``joint_focus`` blocks at the top of the file. Text with
    unbalanced braces, a block with no id or a repeated id gives None.
    """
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
                line_start = text.rfind("\n", 0, block_start) + 1
                if not text[line_start:block_start].strip():
                    block_start = line_start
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
    if len({focus_id for focus_id, _, _ in spans}) != len(spans):
        return None
    return spans


def _texts(text: str, spans: list[Span]) -> dict[str, str]:
    return {focus_id: text[start:end] for focus_id, start, end in spans}


def _merged_focus(written: str, old: str, new: str, newline: str) -> str | None:
    """``written`` with only the statements that differ from ``old`` to ``new``."""
    text = convert_newlines(written, "\n")
    merged = merge_block(text, old, new, nested=set(_BLOCK_NAME.findall(new)))
    if merged is None or ("\n" in merged and "\n" not in text):
        return None
    indent = text[: len(text) - len(text.lstrip())]
    return convert_newlines(indent + merged, newline)


def splice_changed_focuses(
    source: str, old: str, new: str, *, merge: bool = True
) -> str | None:
    """``source`` with ``new``'s changed, new and removed focus blocks applied.

    ``old`` is the tool's export of ``source`` as it is on disk and ``new`` the
    export being written. A block whose text is the same in both keeps the text
    it has in ``source``. With ``merge``, a changed block keeps the text of every
    statement that is the same in both; otherwise it is rewritten. Returns None
    when the three don't line up, such as a changed tree header, so the caller can
    write ``new`` as it is.
    """
    source_spans = focus_blocks(source)
    old_spans = focus_blocks(old)
    new_spans = focus_blocks(new)
    if not source_spans or not old_spans or new_spans is None:
        return None
    if _header(old, old_spans) != _header(new, new_spans):
        return None
    # Comments whose focus was removed move to the end of the tree.
    moved: list[str] | None = []
    if new_spans and old[old_spans[-1][2] :] != new[new_spans[-1][2] :]:
        moved = _added_lines(old[old_spans[-1][2] :], new[new_spans[-1][2] :])
        if moved is None:
            return None
    if [span[0] for span in source_spans] != [span[0] for span in old_spans]:
        return None
    old_text = _texts(old, old_spans)
    new_text = _texts(new, new_spans)
    newline = newline_style(source)

    def block(focus_id: str) -> str:
        return convert_newlines(new_text[focus_id], newline)

    added_after: dict[str | None, list[str]] = {}
    previous: str | None = None
    for focus_id, _start, _end in new_spans:
        if focus_id in old_text:
            previous = focus_id
        else:
            added_after.setdefault(previous, []).append(focus_id)

    pieces = []
    position = 0
    for index, (focus_id, start, end) in enumerate(source_spans):
        if index == 0 and None in added_after:
            position = _comments_above(source, start)
            pieces.append(source[:position])
            for added in added_after[None]:
                pieces.append(block(added) + newline + newline)
        if focus_id not in new_text:
            pieces.append(source[position : _comments_above(source, start)])
            position = _after_blank_line(source, end)
            continue
        pieces.append(source[position:start])
        if new_text[focus_id] == old_text[focus_id]:
            pieces.append(source[start:end])
        else:
            merged = None
            if merge:
                merged = _merged_focus(
                    source[start:end],
                    old_text[focus_id],
                    new_text[focus_id],
                    newline,
                )
            pieces.append(block(focus_id) if merged is None else merged)
        for added in added_after.get(focus_id, ()):
            pieces.append(newline + newline + block(added))
        position = end
    rest = source[position:]
    if moved:
        close = rest.rfind("}")
        if close < 0:
            return None
        line_start = rest.rfind("\n", 0, close) + 1
        insert = "".join(line + newline for line in moved)
        rest = rest[:line_start] + insert + rest[line_start:]
    pieces.append(rest)
    return "".join(pieces)


def _header(text: str, spans: list[Span]) -> str:
    """The text above the first block, without the comments that belong to it."""
    return text[: _comments_above(text, spans[0][1])] if spans else text


def _added_lines(old_tail: str, new_tail: str) -> list[str] | None:
    """The comment lines ``new_tail`` adds to ``old_tail``, or None for more."""
    old_lines = [line for line in old_tail.split("\n") if line.strip()]
    added = []
    for line in (line for line in new_tail.split("\n") if line.strip()):
        if old_lines and line == old_lines[0]:
            old_lines.pop(0)
        elif line.strip().startswith("#"):
            added.append(line)
        else:
            return None
    return added if not old_lines else None


def _comments_above(source: str, start: int) -> int:
    """Where the comment lines right above a block at ``start`` begin."""
    while start > 0:
        line_start = source.rfind("\n", 0, start - 1) + 1
        if not source[line_start : start - 1].strip().startswith("#"):
            return start
        start = line_start
    return start


def _after_blank_line(source: str, end: int) -> int:
    """Where to resume after a removed block: past its line and one blank line."""
    for _ in range(2):
        line_end = source.find("\n", end)
        if line_end < 0 or source[end:line_end].strip():
            return end
        end = line_end + 1
    return end


__all__ = ["focus_blocks", "splice_changed_focuses"]
