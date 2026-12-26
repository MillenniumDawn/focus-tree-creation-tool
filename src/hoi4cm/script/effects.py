"""Pure rendering for structured focus effects."""

from __future__ import annotations

import textwrap
from collections.abc import Mapping

from hoi4cm.data import EFFECT_DEFS

from .statements import write_statement
from .syntax import serialize_block

__all__ = ["render_effect", "upgrade_effect"]

# The indentation of a statement in a focus's ``completion_reward``.
_INDENT = "\t\t\t"
# An unlisted effect with only one of these fields has it as its value.
_VALUE_FIELDS = frozenset(
    {"amount", "value", "flag", "tooltip", "category", "decision"}
)


def render_effect(eff: Mapping[str, object]) -> str:
    """Render a single effect as HOI4 code (3-tab indent, in completion_reward)."""
    kind = str(eff.get("type", ""))
    fields = eff.get("fields")
    if not isinstance(fields, Mapping):
        fields = {}
    if kind == "_raw_block":
        raw = str(fields.get("raw", "")).strip()
        return "\n".join(f"{_INDENT}{line}" for line in raw.splitlines())
    if kind in EFFECT_DEFS:
        script = write_statement(kind, EFFECT_DEFS[kind], fields)
    else:
        script = _unlisted_effect(kind, fields)
    return textwrap.indent(script, _INDENT)


def upgrade_effect(effect: dict[str, object]) -> dict[str, object]:
    """An effect of a saved project in the form that the list has now.

    These three had the country in a field ``tag``, where the game takes it from the
    scope. The province would go to the focus's own country without it. A state has its
    own effects with a tag, which the game only takes inside a state.
    """
    kind, fields = effect.get("type"), effect.get("fields")
    if not isinstance(fields, Mapping) or not (tag := str(fields.get("tag", ""))):
        return effect
    if kind in ("set_state_owner", "set_state_controller") and not fields.get("state"):
        return {"type": f"{kind}_to", "fields": {"tag": tag}}
    if kind == "set_province_controller":
        raw = f"{tag} = {{\n\t{kind} = {fields.get('province', '')}\n}}"
        return {"type": "_raw_block", "fields": {"raw": raw}}
    return effect


def _unlisted_effect(kind: str, fields: Mapping[str, object]) -> str:
    """The script of an effect that an earlier version had in its list."""
    if raw := str(fields.get("raw", "")).strip():
        return f"{kind} = {raw}"
    names = [name for name in fields if name[:1] != "_" and name != "raw"]
    if not names:
        return f"{kind} = yes"
    if len(names) == 1 and names[0] in _VALUE_FIELDS:
        return f"{kind} = {fields[names[0]]}"
    lines = []
    for name in names:
        value = fields[name]
        if not isinstance(value, str):
            lines.append(serialize_block({name: value}, indent=""))
        elif name == "effect":
            lines.append(value.strip())
        elif value.strip():
            lines.append(
                f"{name} = " + (f"{{ {value} }}" if name == "limit" else value)
            )
    return f"{kind} = {{\n{textwrap.indent('\n'.join(lines), '\t')}\n}}"
