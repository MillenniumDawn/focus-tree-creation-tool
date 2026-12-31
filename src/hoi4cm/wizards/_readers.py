"""Read script into the values of a wizard's form: the reverse of ``_generators.py``.

``read_spirit`` and ``read_modifier`` use the keys of their window's session. They read
a block of the mod as well as one that the user typed into the preview. What a form
doesn't show stays in the source of the record, see ``_loaded.py``.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Callable, Iterable

from hoi4cm.core import tr
from hoi4cm.script.events import raw_assignments
from hoi4cm.script.merge import is_mergeable, merge_versions
from hoi4cm.script.syntax import match_brace, strip_comments
from hoi4cm.wizards._generators import file_script, parse_dyn_mod_lines
from hoi4cm.wizards._loaded import apply_source, find_definition
from hoi4cm.wizards._saves import check_records
from hoi4cm.wizards._session import Session

# A statement in a block: its key and the script of its value.
type Statement = tuple[str, str]

_ENTRY = re.compile(r'([^\s{}="#<>]+)\s*=\s*\{')
_SPIRIT_CODE = (
    "allowed",
    "available",
    "cancel",
    "visible",
    "on_add",
    "on_remove",
    "rule",
)
# Lines that a spirit can leave out when they give its own ID.
_ID_LINES = ("name", "picture")


def block_contents(block: str) -> str:
    """The script inside a block, or nothing when its closing brace is missing."""
    return block[1:-1] if block.startswith("{") and block.endswith("}") else ""


def read_statements(block: str) -> list[Statement]:
    """The ``key = value`` statements in a block."""
    contents = raw_assignments(block_contents(block))
    return [(key, value) for key, value, _start, _end in contents]


def read_code(name: str, statements: Iterable[Statement]) -> str:
    """The script of all blocks with this name, without their indentation."""
    return "\n".join(
        textwrap.dedent(block_contents(value)).strip()
        for key, value in statements
        if key == name
    )


def _read_value(name: str, statements: Iterable[Statement], default: str = "") -> str:
    """The value with this name, without its quotes."""
    values = [value for key, value in statements if key == name]
    if len(values) > 1 or any(value.startswith("{") for value in values):
        raise ValueError(
            tr(
                "wizard.error.not_one_value",
                "'{name}' can be here only once, with a value and not a block.",
                name=name,
            )
        )
    return values[0].strip('"') if values else default


def _record_id(script: str) -> str:
    return script.partition("=")[0].strip()


def _record(script: str) -> tuple[str, list[Statement]]:
    """The ID and the statements of ``ID = { ... }``."""
    return _record_id(script), read_statements(script.partition("=")[2].strip())


def read_spirit(script: str) -> Session:
    """The values of a national spirit, but not its slot, name and description."""
    spirit_id, statements = _record(script)
    ai = [
        statement
        for key, value in statements
        if key == "ai_will_do"
        for statement in read_statements(value)
    ]
    ai_key = "base" if any(key == "base" for key, _value in ai) else "factor"
    return {
        "mod_id": spirit_id,
        "name_key": _read_value("name", statements, spirit_id),
        "picture": _read_value("picture", statements, f"GFX_idea_{spirit_id}"),
        "id_lines": " ".join(key for key, _value in statements if key in _ID_LINES)
        or "none",
        "cost": _read_value("cost", statements),
        "removal": _read_value("removal_cost", statements),
        "ai": _read_value(ai_key, ai),
        "ai_key": ai_key,
        **{name: read_code(name, statements) for name in _SPIRIT_CODE},
        "modifiers": [
            {"key": key, "value": _on_one_line(value)}
            for name, block in statements
            if name == "modifier"
            for key, value in read_statements(block)
        ],
    }


def _on_one_line(value: str) -> str:
    """The value of a modifier. Its field has one line, also for a block."""
    if not value.startswith("{"):
        return value
    return " ".join(strip_comments(value).split())


def read_modifier(script: str) -> Session:
    """The values of a dynamic modifier, but not its name and description."""
    modifier_id, statements = _record(script)
    entries = [
        (key, value)
        for key, value in statements
        if key not in ("scope", "icon") and not value.startswith("{")
    ]
    return {
        "mod_id": modifier_id,
        "scope": _read_value("scope", statements, "country"),
        "icon": _read_value("icon", statements),
        "enable": read_code("enable", statements),
        "mods": _modifier_lines(e for e in entries if not _is_constant(*e)),
        "const": _modifier_lines(e for e in entries if _is_constant(*e)),
    }


def _modifier_lines(entries: Iterable[Statement]) -> str:
    return "\n".join(f"{key} = {value}" for key, value in entries)


def _is_constant(key: str, value: str) -> bool:
    """Whether a line of a dynamic modifier has no variable that a focus can change."""
    if key == "custom_modifier_tooltip" or value in ("yes", "no"):
        return True
    try:
        float(value)
    except ValueError:
        return False
    return True


def keep_tooltips(mods: str, before: str) -> str:
    """``mods`` with the tooltips of ``before``, since a script doesn't have them.

    Both have a variable modifier on each line, as in the form.
    """
    tooltips = {
        modifier: tooltip
        for modifier, _variable, tooltip in parse_dyn_mod_lines(before)
        if tooltip
    }
    lines = []
    for line in mods.splitlines():
        tooltip = tooltips.get(line.partition(" = ")[0])
        lines.append(f"{line} = {tooltip}" if tooltip else line)
    return "\n".join(lines)


def record_script(source: str, output: str, record_id: str) -> str:
    """The script of a record in its form's ``output``, written over its ``source``.

    It starts with its indentation. ValueError when a field would break the mod's file.
    """
    check_records([(record_id, file_script(output))])
    output = apply_source(source, output, record_id)
    start, end = find_definition(output, record_id) or (0, 0)
    return output[output.rfind("\n", 0, start) + 1 : end]


def typed_record(text: str) -> str:
    """The one ``ID = { ... }`` in what the user typed.

    ValueError for anything else, or for a script that would break the mod's file.
    """
    script = text.strip()
    start = _ENTRY.match(script)
    if start:
        check_records([(start[1], script)])
        end = match_brace(script, start.end() - 1)
        if end == len(script) - 1 and is_mergeable(script):
            return script
    raise ValueError(
        tr(
            "wizard.error.not_one_entry",
            "Write one entry here, in the form ID = { ... }, with nothing above or"
            " below it. The ID can't have spaces, and every = needs a value.",
        )
    )


def read_edit(
    read: Callable[[str], Session], shown: str, typed: str, current: str
) -> tuple[str, Session]:
    """The script of a record that the user edited in the preview, and its new values.

    ``shown`` is the script before the edit. The form can have changed in the meantime,
    and ``current`` is the script it gives now. Where both have changed, ``typed`` wins.
    """
    script = typed_record(typed)
    shown, current = shown.strip(), current.strip()
    if current != shown:
        script = _with_form_edits(script, shown, current)
    before = read(current)
    values = read(script).items()
    return script, {key: value for key, value in values if value != before[key]}


def _with_form_edits(script: str, shown: str, current: str) -> str:
    """``script`` with what the form has changed from ``shown`` to ``current``."""
    form_id = _record_id(current)
    old, new = (_with_id(form_id, text) for text in (shown, script))
    merged = merge_versions(current, old, new) or new
    if _record_id(script) == _record_id(shown):
        return merged
    return _with_id(_record_id(script), merged)


def _with_id(record_id: str, script: str) -> str:
    return script.replace(_record_id(script), record_id, 1)


__all__ = [
    "Statement",
    "block_contents",
    "keep_tooltips",
    "read_code",
    "read_edit",
    "read_modifier",
    "read_spirit",
    "read_statements",
    "record_script",
    "typed_record",
]
