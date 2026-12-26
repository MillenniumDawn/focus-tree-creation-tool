"""Low-level parsing and serialization for Paradox script syntax."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence

__all__ = [
    "comment_spans",
    "emit_scalar",
    "extract_block",
    "extract_named_block",
    "find_blocks",
    "mask_comments",
    "mask_spans",
    "mask_strings",
    "match_brace",
    "parse_block",
    "parse_script",
    "serialize_block",
    "strip_comments",
    "tokenize",
    "unmatched_brace",
]


# Clausewitz/Paradox script has no string escapes, so a backslash is a literal
# character and a string closes at the very next quote. Treating ``\"`` as an
# escape swallows the closing quote of values that end in a backslash (e.g.
# ``icon = "gfx\interface\"``) and derails the rest of the parse. Every quoted
# alternative below is therefore ``"[^"]*"?`` — greedy to the next quote, with
# the closer optional so an unterminated string runs to the end of its scope
# instead of failing the match.
_QUOTED = r'"[^"]*"?'

# The scanners are compiled alternations rather than per-character Python
# loops: at the reference mod's scale (1.05M lines, 23.5k focus blocks) the
# per-character form dominated cold-load CPU, and the GIL rules out
# parallelising it away. Every alternative consumes its whole construct, so
# ``finditer`` skips strings and comments for us instead of us repositioning
# an index by hand.
# Comments are the one alternative left outside the capture group, so
# ``findall`` reports them as "" and every real token comes back non-empty —
# which lets the whole scan run as one C-level ``findall`` instead of a Python
# loop over match objects.
_TOKEN_RE = re.compile(rf'#[^\n]*|({_QUOTED}|[{{}}=]|[^ \t\n\r{{}}="#]+)')

_BRACE_RE = re.compile(rf"{_QUOTED}|#[^\n]*|[{{}}]")

# ``(?<!\w)`` replaces the old "is the previous character part of an
# identifier?" guard, so ``nested = {`` inside ``notnested = {`` still isn't a
# block start. A block-start match stops at its ``{`` and never swallows the
# body, so a nested block is found by the very next search.
_BLOCK_SCAN_RE = re.compile(
    rf"{_QUOTED}|#[^\n]*|(?<!\w)(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*\{{"
)


def comment_spans(source: str) -> list[tuple[int, int]]:
    """Return where each comment outside quoted strings starts and ends.

    ``source`` must break its lines with ``\\n`` only. A comment ends with its
    line, and so does a string that is never closed: it must not swallow the
    comment on the next line.
    """
    spans = []
    start = source.find("#")
    while start >= 0:
        line_start = source.rfind("\n", 0, start) + 1
        if source.count('"', line_start, start) % 2:  # inside a string
            start = source.find("#", start + 1)
            continue
        end = source.find("\n", start)
        if end < 0:
            end = len(source)
        spans.append((start, end))
        start = source.find("#", end)
    return spans


def mask_spans(
    source: str,
    spans: Iterable[tuple[int, int]],
    fill: str = " ",
    start: int = 0,
    end: int | None = None,
) -> str:
    """Return ``source`` with ``fill`` for every character in ``spans``.

    ``start`` and ``end`` select the part to return, and the spans lie in it.
    """
    kept: list[str] = []
    for first, last in spans:
        kept += (source[start:first], fill * (last - first))
        start = last
    return "".join((*kept, source[start:end]))


def strip_comments(source: str) -> str:
    """Remove comments outside quoted strings while retaining line structure.

    Line endings are normalized to ``\\n`` (``str.splitlines`` also breaks on
    ``\\v``, ``\\f`` and friends). A line that was nothing but a comment stays as
    an empty line.
    """
    source = "\n".join(source.splitlines())
    return mask_spans(source, comment_spans(source), "")


def mask_comments(source: str) -> str:
    """Blank comments outside quoted strings, preserving every offset.

    Like :func:`strip_comments`, but each comment is replaced by spaces, so the
    result has exactly the length of the source with normalized line endings.
    Scanning this mask cannot match keys inside comments, while every index
    remains valid for slicing the comment-bearing source.
    """
    source = "\n".join(source.splitlines())
    return mask_spans(source, comment_spans(source))


def mask_strings(source: str) -> str:
    """Blank quoted strings and their quotes, preserving every offset.

    ``source`` must have no comments, as :func:`mask_comments` returns it. Every
    brace left opens or closes a block, and no key is part of a text.
    """
    parts = source.split('"')
    parts[1::2] = ["!" * len(part) for part in parts[1::2]]
    return "!".join(parts)


def _unquote(token: str) -> str:
    """Return a captured ``"..."`` token without its quotes.

    The closing quote is optional in the pattern, so an unterminated string
    yields everything after the opening quote.
    """
    return token[1:-1] if len(token) > 1 and token[-1] == '"' else token[1:]


def tokenize(source: str) -> list[str]:
    """Split Paradox script into braces, equals signs, and value tokens."""
    parts = _TOKEN_RE.findall(source)
    if '"' not in source:
        # Nothing to unquote; only comments (captured as "") need dropping.
        return [text for text in parts if text] if "#" in source else parts
    return [_unquote(text) if text[0] == '"' else text for text in parts if text]


def parse_block(tokens: Sequence[str], position: int) -> tuple[dict[str, object], int]:
    """Parse a brace block, collecting duplicate keys into ordered lists."""
    result: dict[str, object] = {}
    value: object
    position += 1
    while position < len(tokens) and tokens[position] != "}":
        key = tokens[position]
        position += 1
        if position >= len(tokens):
            break
        if tokens[position] == "=":
            position += 1
            if position >= len(tokens):
                break
            if tokens[position] == "{":
                value, position = parse_block(tokens, position)
            else:
                value = tokens[position]
                position += 1
            if key in result:
                existing = result[key]
                if isinstance(existing, list):
                    existing.append(value)
                else:
                    result[key] = [existing, value]
            else:
                result[key] = value
        elif key not in ("", "=", "{", "}"):
            values = result.setdefault("_values", [])
            if isinstance(values, list):
                values.append(key)
    return result, position + 1


def parse_script(source: str) -> dict[str, object]:
    """Parse a complete script as an implicit outer brace block."""
    tokens = ["{", *tokenize(source), "}"]
    result, _ = parse_block(tokens, 0)
    return result


def match_brace(source: str, open_index: int, end_index: int | None = None) -> int:
    """Return a matching close-brace index, or the scan end if missing.

    ``end_index`` is an exclusive bound for the scan when provided. Without
    it, the scan end is ``len(source)``.
    """
    depth = 0
    if end_index is None:
        matches = _BRACE_RE.finditer(source, open_index)
    else:
        matches = _BRACE_RE.finditer(source, open_index, end_index)
    for match in matches:
        char = match.group()
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return match.start()
    return len(source) if end_index is None else end_index


def _unmatched_line(lines: Sequence[str]) -> int:
    """The number of the line with an unmatched brace or quote.

    A block closes below the start of the line that opens it, so the indentation tells
    which brace is missing or too many. ``lines`` must have no blank ones and none with
    only a comment.
    """
    opened: list[tuple[int, int]] = []  # each block's indentation and first line
    last_at: dict[int, int] = {}  # the last line with each indentation
    # The last line that closes a block from further up behind other script. If the next
    # ``}`` then finds its own block closed already, that one was too many.
    early = -1
    for number, line in enumerate(lines):
        indent = len(line) - len(line.lstrip())
        for match in _BRACE_RE.finditer(line):
            token = match.group()
            if token == "{":
                opened.append((indent, number))
            elif token == "}":
                block, first = opened.pop() if opened else (-1, -1)
                if match.start() > indent:
                    if first < 0:
                        return number
                    if first < number:
                        early = number
                elif block > indent:
                    return first
                elif block < indent:
                    if early >= 0:
                        return early
                    # The line above has lost its ``{``, unless that is a ``}`` too.
                    above = last_at.get(indent, number)
                    return number if lines[above].lstrip()[0] == "}" else above
            elif token[0] == '"' and token.count('"') == 1:
                return number
        last_at[indent] = number
    return opened[-1][1]


def unmatched_brace(source: str) -> str:
    """The line of ``source`` with an unmatched brace or quote, or "" if there is none.

    A line of nothing but braces comes with the ones above it, to be found by.
    """
    block = f"{{{source}\n}}"
    if match_brace(block, 0) == len(block) - 1:
        return ""
    lines = [line for line in source.split("\n") if line.strip()[:1] not in ("", "#")]
    first = last = _unmatched_line(lines)
    while first and not lines[first].strip(" \t{}"):
        first -= 1
    return " ".join(line.strip() for line in lines[first : last + 1])


def extract_block(source: str, open_index: int = 0) -> tuple[str, int]:
    """Return text inside a brace block and its close-brace index.

    An unbalanced block returns the remaining source and ``len(source) - 1``.
    """
    close_index = match_brace(source, open_index)
    if close_index >= len(source):
        return source[open_index + 1 :], max(len(source) - 1, open_index)
    return source[open_index + 1 : close_index], close_index


def _raw_start(source: str, position: int, name_start: int) -> int:
    """Return where a block's raw text begins: its leading whitespace run.

    ``_BLOCK_SCAN_RE`` anchors on the block name, but callers slice raw text
    from the earliest index the previous scan left off at, so back up over
    whitespace the way the old ``\\s*``-prefixed per-position match did.
    """
    start = name_start
    while start > position and source[start - 1].isspace():
        start -= 1
    return start


def find_blocks(source: str) -> list[tuple[str, str, str]]:
    """Return top-level ``(name, inner, raw)`` brace blocks in source order."""
    blocks: list[tuple[str, str, str]] = []
    position = 0
    while position < len(source):
        match = _BLOCK_SCAN_RE.search(source, position)
        if match is None:
            break
        name = match.group("name")
        if name is None:  # a quoted string or a comment — skip past it
            position = match.end()
            continue
        start = _raw_start(source, position, match.start("name"))
        inner, close_index = extract_block(source, match.end() - 1)
        blocks.append((name, inner, source[start : close_index + 1]))
        position = close_index + 1
    return blocks


def extract_named_block(source: str, name: str) -> str | None:
    """Return the untrimmed inner source of the first named brace block."""
    position = 0
    while position < len(source):
        match = _BLOCK_SCAN_RE.search(source, position)
        if match is None:
            break
        if match.group("name") == name:
            inner, _ = extract_block(source, match.end() - 1)
            return inner
        position = match.end()
    return None


def emit_scalar(value: str) -> str:
    """Wrap a string in double quotes if it contains bare-token-breaking chars.

    Paradox script bare tokens cannot contain whitespace, ``{``, ``}``, ``=`` or
    ``#``. Values containing any of these characters are quoted so that they
    survive a parse -> export -> parse round-trip intact. Values containing a
    double quote raise ``ValueError`` because Clausewitz has no string escape
    mechanism, so emitting one would corrupt the script.
    """
    if '"' in value:
        raise ValueError(f"Cannot emit scalar containing a double quote: {value!r}")
    if not value:
        return '""'
    if any(c in value for c in " \t\n\r{}=#"):
        return f'"{value}"'
    return value


def _scalar_to_str(value: object, *, strip_strings: bool) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str):
        value = value.strip() if strip_strings else value
        return emit_scalar(value)
    return str(value)


def serialize_block(
    value: object,
    *,
    indent: str = "\t",
    include_bare_values: bool = False,
    strip_strings: bool = False,
) -> str:
    """Recursively serialize a parsed block without surrounding braces."""
    if not isinstance(value, Mapping):
        return _scalar_to_str(value, strip_strings=strip_strings)

    lines: list[str] = []
    for key, item in value.items():
        if str(key) == "_values" and include_bare_values:
            bare_values = item if isinstance(item, list) else [item]
            lines.extend(
                f"{indent}{_scalar_to_str(bare, strip_strings=strip_strings)}"
                for bare in bare_values
            )
            continue
        if str(key).startswith("_"):
            continue
        items = item if isinstance(item, list) else [item]
        for list_item in items:
            if isinstance(list_item, Mapping):
                inner = serialize_block(
                    list_item,
                    indent=indent + "\t",
                    include_bare_values=include_bare_values,
                    strip_strings=strip_strings,
                )
                lines.append(f"{indent}{key} = {{\n{inner}\n{indent}}}")
            else:
                rendered = _scalar_to_str(list_item, strip_strings=strip_strings)
                lines.append(f"{indent}{key} = {rendered}")
    return "\n".join(lines)
