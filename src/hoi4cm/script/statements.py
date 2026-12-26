"""Write an entry of the effect or trigger list as script.

An entry can have a ``script``: the statement as the game reads it, with ``<name>`` for
the value of the field ``name``. ``_default_script`` makes one for all others.

A part of the statement whose fields are all empty is left out, so that a field can be
optional. The statement itself always stays, as script that is balanced.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from .syntax import emit_scalar

__all__ = ["write_statement"]

# The parts of a ``script``. A text in it can have quotes of its own, as ``\"``.
_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|[^\s"]+')
_FIELD = re.compile(r"<(\w+)>")
# What makes a value more than a word or a text without its quotes.
_SCRIPT = re.compile(r'[{}"=<>#]')

# A block of a ``script``: words, and statements with their value or block.
type _Block = list[str | tuple[str, str | _Block]]


def write_statement(
    key: str, definition: Mapping[str, Any], values: Mapping[str, object]
) -> str:
    """The entry ``key`` as script, with ``values`` in its fields.

    A field without a value is empty, not its default: an effect from an older project
    can lack a field, and its author never chose the example there.
    """
    fields = definition.get("fields", ())
    choices = definition.get("values", {})
    filled = {}
    for name, *_ in fields:
        lines = str(values.get(name, "")).splitlines()
        value = textwrap.dedent("\n".join(lines)).strip()
        filled[name] = choices.get(value, value)
    script = definition.get("script") or _default_script(key, fields)
    block = _parse(iter(_TOKEN.findall(script)))
    return _write(block, filled, whole=len(block) == 1)


def _default_script(key: str, fields: Sequence[Sequence[str]]) -> str:
    """The ``script`` of an entry that has none.

    A single value follows the ``=``. Several are statements in the entry's block, named
    like the fields. Script typed in a multi-line field goes into that block as it is,
    and a ``limit`` gets a block of its own.
    """
    if not fields:
        return f"{key} = yes"
    parts = []
    for name, widget, *_ in fields:
        if widget == "multiline":
            parts.append(f"limit = {{ <{name}> }}" if name == "limit" else f"<{name}>")
        elif len(fields) == 1:
            return f"{key} = <{name}>"
        else:
            parts.append(f"{name} = <{name}>")
    return f"{key} = {{ {' '.join(parts)} }}"


def _parse(tokens: Iterator[str]) -> _Block:
    """The words and statements up to the end of a block."""
    block: _Block = []
    for token in tokens:
        if token == "}":
            break
        if token == "=":
            key, value = str(block.pop()), next(tokens)
            block.append((key, _parse(tokens) if value == "{" else value))
        else:
            block.append(token)
    return block


def _write(block: _Block, values: Mapping[str, str], *, whole: bool = False) -> str:
    """``block`` as script. Only the ``whole`` one keeps statements without a value."""
    parts = []
    for item in block:
        if isinstance(item, str):
            parts.append(_script(_fill(item, values)))
            continue
        name, value = _fill(item[0], values), item[1]
        if isinstance(value, str):
            filled = _fill(value, values)
            text = _scalar(filled)
        else:
            filled = _write(value, values)
            text = _braces(filled)
        if name and (filled or whole):
            # A comparison such as ``> 5`` has its own operator.
            parts.append(f"{name} {'' if text[0] in '<>=' else '= '}{text}")
    return "\n".join(filter(None, parts))


def _fill(token: str, values: Mapping[str, str]) -> str:
    """``token`` with the values of its fields, or "" if all of them are empty."""
    names = _FIELD.findall(token)
    if names and not any(values[name] for name in names):
        return ""
    quotes = '"' if token[0] == '"' else None
    return _FIELD.sub(lambda match: values[match[1]].strip(quotes), token)


def _scalar(value: str) -> str:
    """``value``, in quotes if it is a text of several words."""
    return value if _SCRIPT.search(value) else emit_scalar(value)


def _braces(inner: str) -> str:
    """The block with ``inner``, on one line if that is a single simple statement."""
    if re.search(r"[\n{#]", inner):
        return f"{{\n{textwrap.indent(inner, '\t')}\n}}"
    return f"{{ {inner} }}" if inner else "{ }"


def _script(source: str) -> str:
    """Typed script without the braces around all of it."""
    return textwrap.dedent(_unwrap(_normalize_quotes(source))).strip()


def _unwrap(source: str) -> str:
    """Remove one wrapper only when it encloses the entire balanced body."""
    pairs = {"{": "}", "[": "]"}
    if source[:1] not in ("{", "["):
        return source
    stack: list[str] = []
    for match in re.finditer(r'"[^"]*"?|#[^\r\n]*|[{}\[\]]', source):
        token = match.group()
        if token in pairs:
            stack.append(pairs[token])
        elif token in pairs.values():
            if not stack or stack.pop() != token:
                return source
            if not stack:
                return source[1:-1] if match.start() == len(source) - 1 else source
    return source


def _normalize_quotes(source: str) -> str:
    return re.sub(
        r"\"[^\"]*\"?|#[^\r\n]*|'[^'\n]*'",
        lambda match: (
            '"' + match.group()[1:-1] + '"'
            if match.group().startswith("'")
            else match.group()
        ),
        source,
    )
