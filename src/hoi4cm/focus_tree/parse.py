"""Focus-tree script parsing — text in, structured data out.

Pure functions: no tkinter, no globals, no file I/O. The caller reads the file
and hands the raw text to :func:`parse_focus_tree`, which returns a
:class:`ParsedFocusTree`. Building :class:`~hoi4cm.models.Focus` objects from
that data lives in :mod:`hoi4cm.focus_tree.build`.
"""

from __future__ import annotations

import os
import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from hoi4cm.script.syntax import (
    comment_spans,
    mask_spans,
    mask_strings,
    parse_block,
    serialize_block,
    tokenize,
)

from .constants import FILE_CONSTANTS_KEY, file_constants

# Conditional/effect/AI blocks preserved verbatim from a focus block.
_COND_KEYS = (
    "available",
    "bypass",
    "cancel",
    "will_lead_to_war_with",
    "complete_tooltip",
    "select_effect",
    "bypass_effect",
    "allow_branch",
    "ai_will_do",
)
_RAW_KEYS = frozenset({"completion_reward", *_COND_KEYS, "joint_trigger"})
# What counts once in a focus. The other fields that the app knows can be there several
# times, such as its prerequisites, its offsets and its search filters.
_SINGLE_FIELDS = (_RAW_KEYS - {"will_lead_to_war_with"}) | {
    "id",
    "text",
    "x",
    "y",
    "relative_position_id",
    "cost",
    "cancel_if_invalid",
    "continue_if_invalid",
    "available_if_capitulated",
}

# focus_tree = { ... } wrapper keys already captured by named ParsedFocusTree
# fields. Anything else (default, reset_on_civilwar, initial_show_position,
# ...) is preserved verbatim in tree_extras so it survives a round-trip.
_KNOWN_TREE_FIELDS = frozenset(
    {
        "id",
        "continuous_focus_position",
        "country",
        "focus",
        "shared_focus",
        "joint_focus",
    }
)


# tree_extras (and a focus's _script_extras) key holding the comments written
# outside focus blocks (inside one, for a focus). ``#`` cannot start a script
# key, so it never collides with a real key.
TREE_COMMENTS_KEY = "#comments"
# tree_extras key set when the source focus_tree had no continuous_focus_position,
# so export leaves it out instead of inventing one (#569).
NO_CONTINUOUS_POSITION_KEY = "#no_continuous_focus_position"
# Key of a focus written as a shared_focus or joint_focus block outside the
# focus_tree wrapper; the value is that keyword, so export writes it back.
FOCUS_BLOCK_KEY = "#block"
# Key of a focus that has no completion_reward, so export leaves it out until the
# focus gets an effect.
NO_REWARD_KEY = "#no_completion_reward"
# Key of a focus that has single fields more than once; the value is the list of these
# fields. Only the first one of each is read.
REPEATED_KEY = "#repeated"


class EmptyFocusTreeError(ValueError):
    """Raised when a focus-tree file holds no recognizable focus data.

    Subclasses ``ValueError`` so existing ``except ValueError`` / ``except
    Exception`` callers keep working. The message carries the detailed
    "blocks found" diagnostic.
    """


class FocusTreeParseCancelled(Exception):
    """Raised when parsing is cancelled before a complete model is built."""


@dataclass
class ParsedFocusTree:
    """Structured result of parsing one focus-tree file."""

    tree_id: str
    cfp_x: int | None
    cfp_y: int | None
    country_tag: str
    shared_refs: list
    joint_refs: list
    had_wrapper: bool
    focuses_data: list
    raw_rewards: dict
    country_raw: str = ""
    tree_extras: dict = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Script:
    """The text of a file, and two copies of it with parts blanked out.

    Both copies are as long as the text, so a position fits all three.
    """

    raw: str
    code: str  # without comments
    structure: str  # without comments and strings: every brace is a real one
    comments: list[tuple[int, int]]  # where each one starts and ends

    @classmethod
    def read(cls, text: str) -> _Script:
        raw = "\n".join(text.removeprefix("\ufeff").splitlines())
        comments = comment_spans(raw)
        code = mask_spans(raw, comments)
        return cls(raw, code, mask_strings(code), comments)

    def comments_in(self, start: int, end: int) -> list[tuple[int, int]]:
        """Return the comments that start in this part of the file."""
        first = bisect_left(self.comments, (start,))
        return self.comments[first : bisect_left(self.comments, (end,), first)]


class _FocusBlock(NamedTuple):
    """Where a focus stands in the file.

    A focus without its ``}`` has ``closing`` and ``end`` where the next one starts.
    """

    keyword: str
    start: int  # of the keyword
    opening: int  # its two braces
    closing: int
    end: int  # the position behind it


def _declaration_re(key: str, value: str = "") -> re.Pattern[str]:
    """Match ``key = value``, but not a longer key that ends like this one.

    The key comes first because ``re`` skips to a literal many times faster than
    it tries a condition at every character.
    """
    return re.compile(rf"{key}(?<!\w{key})\s*=\s*{value}")


# Group 1 matches if the block has an ``id``, ahead of any block in it.
_BLOCK_RES = {
    keyword: _declaration_re(keyword, r"\{((?=[^{}]*?(?<!\w)id\s*=))?")
    for keyword in ("focus_tree", "focus", "shared_focus", "joint_focus")
}
_OPENS_BLOCK_RE = re.compile(r"=\s*\{")


def _block_end(structure: str, opening: int, limit: int) -> int:
    """Return the index of the ``}`` for the ``{`` at ``opening``.

    A block that is still open at ``limit`` ends there.
    """
    depth = 1
    position = opening + 1
    while (closing := structure.find("}", position, limit)) >= 0:
        depth += structure.count("{", position, closing) - 1
        if depth == 0:
            return closing
        position = closing + 1
    return limit


def _focus_blocks(structure: str) -> list[_FocusBlock]:
    """Find every focus in the file, in order.

    A ``focus`` block inside another one is a list in an effect. Only when a
    brace is missing are the next focuses in there too, so a block ends at the
    latest where the next one with an ID starts.
    """
    found = sorted(
        (match.start(), match.end() - 1, keyword, match.group(1) is not None)
        for keyword, pattern in _BLOCK_RES.items()
        for match in pattern.finditer(structure)
    )
    limits = [
        start
        for start, _opening, keyword, has_id in found
        if has_id or keyword == "focus_tree"
    ]
    limits.append(len(structure))
    blocks: list[_FocusBlock] = []
    for start, opening, keyword, _has_id in found:
        if keyword == "focus_tree" or (blocks and start < blocks[-1].end):
            continue
        limit = limits[bisect_right(limits, start)]
        closing = _block_end(structure, opening, limit)
        end = min(closing + 1, limit)
        blocks.append(_FocusBlock(keyword, start, opening, closing, end))
    return blocks


def _child_blocks(
    structure: str, start: int, end: int
) -> Iterator[tuple[str, int, int]]:
    """Yield the key and the two braces of each block directly in this part.

    A block without its ``}`` ends the search, because it holds all the rest.
    """
    while match := _OPENS_BLOCK_RE.search(structure, start, end):
        opening = match.end() - 1
        closing = _block_end(structure, opening, end)
        if closing == end:
            return
        words = structure[start : match.start()].split()
        yield words[-1] if words else "", opening, closing
        start = closing + 1


# The tabs in front of each line that is not blank.
_LINE_INDENT_RE = re.compile(r"\n(\t*+)(?=[^\S\n]*+\S)")


def _dedented_block(script: _Script, opening: int, closing: int) -> str:
    """Return the contents of a block without their common tab indent."""
    text = "\n" + script.raw[opening + 1 : closing]
    code = "\n" + script.code[opening + 1 : closing]
    indents = _LINE_INDENT_RE.findall(code)
    indents = indents or _LINE_INDENT_RE.findall(text)  # nothing but comments
    tabs = min(indents, default="")
    if tabs:
        if "#" in text:  # a comment may stand further left than the script
            shallow = rf"\n\t{{0,{len(tabs) - 1}}}+(?!\t)(?=[\t ]*#)"
            text = re.sub(shallow, "\n", text)
        text = text.replace("\n" + tabs, "\n")
    return text.strip("\n")


def _dedented_child(
    script: _Script, structure: str, key: str, start: int, end: int
) -> str:
    """Return the contents of the first block called ``key`` in this part."""
    for name, opening, closing in _child_blocks(structure, start, end):
        if name == key:
            return _dedented_block(script, opening, closing)
    return ""


def _check_cancelled(cancelled):
    if cancelled is None:
        return
    requested = cancelled() if callable(cancelled) else cancelled.is_set()
    if requested:
        raise FocusTreeParseCancelled


def block_to_str(block, depth=1):
    """Convert a parsed block dict back to HOI4 script text.

    Handles nested dicts, repeated keys (lists), and bools (True->yes).
    """
    if not block:
        return ""
    return serialize_block(block, indent="\t" * depth, strip_strings=True)


def _parse_block(text: str, path: str) -> dict[str, Any]:
    """Parse a block that starts at its opening brace."""
    try:
        return parse_block(tokenize(text), 0)[0]
    except RecursionError as exc:
        raise EmptyFocusTreeError(
            f"Focus tree nesting too deep in {os.path.basename(path)}"
        ) from exc


def _text(value: object) -> str:
    """Return the value of a key, the first one if the key is repeated."""
    if isinstance(value, list):
        value = value[0]
    return value if isinstance(value, str) else ""


def _read_focus(
    script: _Script, block: _FocusBlock, path: str
) -> tuple[dict[str, Any], dict[str, object]]:
    """Return the fields of a focus, and the parts that are kept as written.

    Those parts have their comments, and are empty in the fields: only the weight
    of ``ai_will_do`` is read from there as well.
    """
    kept: dict[str, object] = {}
    offsets = []
    contents = []
    children = _child_blocks(script.structure, block.opening + 1, block.closing)
    for key, opening, closing in children:
        if key == "offset":
            offsets.append(_read_offset(script, opening, closing))
        elif key in _RAW_KEYS and key not in kept:  # the first one counts
            kept[key] = _dedented_block(script, opening, closing)
        else:
            continue
        if key != "ai_will_do":
            contents.append((opening + 1, closing))
    joint_trigger = kept.pop("joint_trigger", None)
    if joint_trigger:
        kept["_joint_extra"] = f"joint_trigger = {{\n{joint_trigger}\n}}"
    kept["_offsets"] = offsets
    kept["_comments"] = _focus_comments(script, block)

    code = mask_spans(script.code, contents, "", block.opening, block.end)
    fields = _parse_block(code, path)
    if "completion_reward" not in fields:
        fields[NO_REWARD_KEY] = True
    repeated = [
        key
        for key, value in fields.items()
        if isinstance(value, list) and key in _SINGLE_FIELDS
    ]
    for key in repeated:
        fields[key] = fields[key][0]
    if repeated:
        fields[REPEATED_KEY] = repeated
    for key in ("id", "relative_position_id"):  # each is the name of one focus
        if key in fields:
            fields[key] = _text(fields[key])
    return fields, kept


_OFFSET_X_RE = re.compile(r"\bx\s*=\s*(-?\d+)")
_OFFSET_Y_RE = re.compile(r"\by\s*=\s*(-?\d+)")


def _read_offset(script: _Script, opening: int, closing: int) -> dict[str, object]:
    """Return an ``offset`` block as its position and the script of its trigger."""
    structure = script.structure
    x = _OFFSET_X_RE.search(structure, opening + 1, closing)
    y = _OFFSET_Y_RE.search(structure, opening + 1, closing)
    return {
        "x": int(x.group(1)) if x else 0,
        "y": int(y.group(1)) if y else 0,
        "trigger": _dedented_child(script, structure, "trigger", opening + 1, closing),
    }


# A value that is not a block: a string or a bare word.
_SCALAR_RE = re.compile(r'"[^"]*"?|[^\s{}="#]+')


def _scalar_focus_refs(script: _Script, keyword: str) -> list[str]:
    """Return the names in ``keyword = name``, in script order."""
    names = []
    for match in _declaration_re(keyword).finditer(script.structure):
        value = _SCALAR_RE.match(script.code, match.end())
        name = value.group().strip('"') if value else ""
        if name:
            names.append(name)
    return names


_TOKEN_RE = re.compile(r"[{}]|[^\s{}=#]+")
_ELEMENT_RE = re.compile(r"[^\s#]")


def _comment_targets(
    script: _Script, text: str, comments: list[tuple[int, int]], start: int, end: int
) -> Iterator[tuple[tuple[int, int], int, int]]:
    """Yield each comment with its depth and the position of what it belongs to.

    That is the key that starts its line when it follows code, otherwise the
    next element. ``text`` is the structure of the script, maybe with a ``#``
    for what does not count, and ``start`` and ``end`` limit the part to look at.

    Brace depth is counted with ``str.count`` between comments rather than
    token by token, because a large tree has hundreds of thousands of tokens
    and only a few hundred comments.
    """
    depth = 0
    counted = start
    following = start
    for comment in comments:
        depth += text.count("{", counted, comment[0])
        depth -= text.count("}", counted, comment[0])
        counted = comment[0]
        line_start = max(script.raw.rfind("\n", start, counted) + 1, start)
        before = text[line_start:counted]
        key = _TOKEN_RE.search(before)
        if key and before.count("{") == before.count("}") and key.group() != "}":
            yield comment, depth, line_start + key.start()
            continue
        if following < comment[1]:
            element = _ELEMENT_RE.search(text, comment[1], end)
            following = element.start() if element else end
        yield comment, depth, following


def _focus_comments(script: _Script, block: _FocusBlock) -> dict[str, list[str]]:
    """Return the comments directly inside one focus, keyed by where they belong.

    That is a key (``key:<name>``), or ``end`` when no key follows. Comments in
    nested blocks are left to whoever keeps that block (issue #546).
    """
    first = block.opening + 1
    spans = script.comments_in(first, block.closing)
    comments: dict[str, list[str]] = {}
    for (start, end), depth, position in _comment_targets(
        script, script.structure, spans, first, block.closing
    ):
        if depth == 0:
            name = _TOKEN_RE.match(script.structure, position, block.closing)
            anchor = f"key:{name.group()}" if name else "end"
            comments.setdefault(anchor, []).append(script.raw[start:end].rstrip())
    return comments


def _outer_comments(
    script: _Script, outside: str, wrapper: tuple[int, int], focus_ids: dict[int, str]
) -> dict[str, list[str]]:
    """Return the comments outside focus blocks, keyed by where they belong.

    Only comments at file level or directly inside ``focus_tree`` count. They
    belong to ``focus:<id>`` for a focus block, ``key:<name>`` for another
    wrapper key, ``head`` for the ``focus_tree`` line, ``end`` for its closing
    brace and ``tail`` for the end of the file. Export writes each group in
    front of that element (issue #534).

    ``outside`` is the structure of the file with a ``#`` for all that is in a
    focus block, and ``focus_ids`` tells which focus starts at a position.
    """
    comments: dict[str, list[str]] = {}
    spans = [span for span in script.comments if outside[span[0]] != "#"]
    for (start, end), depth, position in _comment_targets(
        script, outside, spans, 0, len(outside)
    ):
        if depth == 0 or (depth == 1 and wrapper[0] < start < wrapper[1]):
            anchor = _anchor_at(outside, focus_ids, position, depth)
            comments.setdefault(anchor, []).append(script.raw[start:end].rstrip())
    return comments


def _anchor_at(
    outside: str, focus_ids: dict[int, str], position: int, depth: int
) -> str:
    """Name the element that starts at ``position`` for :func:`_outer_comments`."""
    if outside.startswith("=", position):
        # A comment can split a declaration between its name and the equals sign.
        while position and outside[position - 1].isspace():
            position -= 1
        while (
            position
            and outside[position - 1] not in "{}="
            and not outside[position - 1].isspace()
        ):
            position -= 1
    if position in focus_ids:
        return f"focus:{focus_ids[position]}"
    token = _TOKEN_RE.match(outside, position)
    if token is None or token.group() == "}":
        return "end" if depth else "tail"
    name = token.group()
    return "head" if name == "focus_tree" else f"key:{name}"


def _country_tag(tree: dict[str, Any]) -> str:
    """Return the tag that the ``country`` block of a tree asks for."""
    country = tree.get("country")
    modifier = country.get("modifier") if isinstance(country, dict) else None
    if not isinstance(modifier, dict):
        return "TAG"
    tag = _text(modifier.get("original_tag")) or _text(modifier.get("tag"))
    tag = tag.upper().strip()
    return tag if len(tag) >= 2 else "TAG"


def _coordinate(position: Any, axis: str) -> int | None:
    """Return one coordinate of a ``continuous_focus_position`` block."""
    try:
        return int(position[axis])
    except KeyError, ValueError, TypeError:
        return None


def _read_focuses(
    script: _Script, path: str, cancelled
) -> tuple[dict[_FocusBlock, dict[str, Any]], dict[str | tuple[str, str], object]]:
    """Return the fields of each focus that has an ID, and the parts kept as written.

    The completion reward is under the focus ID, any other part under
    ``(focus ID, name)``.
    """
    focuses = {}
    raw_rewards: dict[str | tuple[str, str], object] = {}
    for block in _focus_blocks(script.structure):
        _check_cancelled(cancelled)
        fields, kept = _read_focus(script, block, path)
        focus_id = fields.get("id")
        if not focus_id:
            continue
        focuses[block] = fields
        for key, part in kept.items():
            if part:
                name = focus_id if key == "completion_reward" else (focus_id, key)
                raw_rewards[name] = part
    return focuses, raw_rewards


def _no_focus_error(script: _Script, path: str) -> EmptyFocusTreeError:
    found = [
        keyword
        for keyword, pattern in _BLOCK_RES.items()
        if pattern.search(script.structure)
    ]
    detail = (
        f"Blocks found: {', '.join(found)} — none had valid focus IDs."
        if found
        else "No recognized block types found."
    )
    return EmptyFocusTreeError(
        f"No focus data found in {os.path.basename(path)}\n\n{detail}"
    )


def parse_focus_tree(raw, path, cancelled=None):
    """Parse focus-tree script text into a :class:`ParsedFocusTree`.

    ``path`` is used only to derive the default tree name and for diagnostics.
    Raises :class:`EmptyFocusTreeError` when no focus blocks are found.
    """
    _check_cancelled(cancelled)
    script = _Script.read(raw)
    focuses, raw_rewards = _read_focuses(script, path, cancelled)
    if not focuses:
        raise _no_focus_error(script, path)

    # The structure has no comments left, so a "#" in it can stand for a focus.
    spans = [(block.opening, block.end) for block in focuses]
    outside = mask_spans(script.structure, spans, "#")
    wrapper = _BLOCK_RES["focus_tree"].search(outside)
    opening = wrapper.end() - 1 if wrapper else -1
    closing = _block_end(outside, opening, len(outside)) if wrapper else -1
    tree: dict[str, Any] = {}
    if wrapper:
        spans = [
            (block.start, block.end)
            for block in focuses
            if opening < block.start < closing
        ]
        code = mask_spans(script.code, spans, "", opening, closing + 1)
        tree = _parse_block(code, path)
    for block, fields in focuses.items():
        if block.keyword != "focus" and not opening < block.start < closing:
            fields[FOCUS_BLOCK_KEY] = block.keyword

    position = tree.get("continuous_focus_position")
    tree_extras = {
        key: value for key, value in tree.items() if key not in _KNOWN_TREE_FIELDS
    }
    if wrapper and position is None:
        tree_extras[NO_CONTINUOUS_POSITION_KEY] = True
    constants = file_constants(script.code, script.structure)
    if constants:
        tree_extras[FILE_CONSTANTS_KEY] = constants
    focus_ids = {block.start: fields["id"] for block, fields in focuses.items()}
    comments = _outer_comments(script, outside, (opening, closing), focus_ids)
    if comments:
        tree_extras[TREE_COMMENTS_KEY] = comments

    default_id = os.path.splitext(os.path.basename(path))[0]
    return ParsedFocusTree(
        tree_id=_text(tree.get("id")) or default_id,
        cfp_x=_coordinate(position, "x"),
        cfp_y=_coordinate(position, "y"),
        country_tag=_country_tag(tree),
        shared_refs=_scalar_focus_refs(script, "shared_focus"),
        joint_refs=_scalar_focus_refs(script, "joint_focus"),
        had_wrapper=wrapper is not None,
        focuses_data=list(focuses.values()),
        raw_rewards=raw_rewards,
        country_raw=_dedented_child(script, outside, "country", opening + 1, closing),
        tree_extras=tree_extras,
    )
