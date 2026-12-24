"""Save, validate and restore wizard session sidecars.

A sidecar is a flat JSON object: one string per scalar field, one string per
editable text box, and optionally a list of ``{key, value}`` modifier dicts.
Validation is all or nothing, so a damaged file never half-fills a form.
"""

from __future__ import annotations

import copy
import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from hoi4cm.core import get_logger

_log = get_logger("wizard_session")

Session = dict[str, Any]


class _Var(Protocol):
    def get(self) -> str: ...

    def set(self, value: str) -> None: ...


class _TextBox(Protocol):
    def get(self, index1: str, index2: str) -> str: ...

    def delete(self, index1: str, index2: str) -> None: ...

    def insert(self, index: str, chars: str) -> None: ...


@dataclass(frozen=True)
class SessionSchema:
    """The exact keys a sidecar must hold, and any closed value sets."""

    scalar_keys: Sequence[str]
    text_keys: Sequence[str] = ()
    with_modifiers: bool = False
    choices: Mapping[str, Sequence[str]] = field(default_factory=dict)
    # Scalar keys an older sidecar may lack; they restore as "".
    optional_keys: Sequence[str] = ()


def snapshot_session(
    svars: Mapping[str, _Var], texts: Mapping[str, _TextBox]
) -> Session:
    """Return the live scalar and text values, exactly as typed."""
    data: Session = {key: str(var.get()) for key, var in svars.items()}
    data.update({key: box.get("1.0", "end-1c") for key, box in texts.items()})
    return data


def validate_session(data: object, schema: SessionSchema) -> Session | None:
    """Return a detached, complete session, or None if anything is off."""
    if not isinstance(data, dict):
        return None
    data = {**dict.fromkeys(schema.optional_keys, ""), **data}
    string_keys = (*schema.scalar_keys, *schema.optional_keys, *schema.text_keys)
    expected = {*string_keys, *(("modifiers",) if schema.with_modifiers else ())}
    if set(data) != expected:
        return None
    session: Session = {}
    for key in string_keys:
        value = data[key]
        if not isinstance(value, str):
            return None
        allowed = schema.choices.get(key)
        if allowed is not None and value not in allowed:
            return None
        session[key] = value
    if schema.with_modifiers:
        modifiers = _valid_modifiers(data["modifiers"])
        if modifiers is None:
            return None
        session["modifiers"] = modifiers
    return session


def _valid_modifiers(raw: object) -> list[dict[str, str]] | None:
    if not isinstance(raw, list):
        return None
    modifiers: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"key", "value"}:
            return None
        key, value = item["key"], item["value"]
        if not isinstance(key, str) or not key or not isinstance(value, str):
            return None
        modifiers.append({"key": key, "value": value})
    return modifiers


def apply_session(
    session: Session,
    svars: Mapping[str, _Var],
    texts: Mapping[str, _TextBox],
    modifiers: list[dict[str, str]] | None = None,
) -> None:
    """Write a validated session into the form."""
    for key, var in svars.items():
        var.set(session[key])
    for key, box in texts.items():
        box.delete("1.0", "end")
        box.insert("1.0", session[key])
    if modifiers is not None:
        modifiers[:] = copy.deepcopy(session["modifiers"])


def save_session(path: str, data: Session) -> None:
    """Write the sidecar atomically; a failed write is logged, not raised."""
    tmp = f"{path}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except (OSError, ValueError, TypeError) as exc:
        _log.debug("session save failed: %s", exc, exc_info=True)


def load_session(path: str, schema: SessionSchema) -> Session | None:
    """Read and validate a sidecar. Missing or malformed files give None."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        _log.debug("session load failed: %s", exc)
        return None
    return validate_session(data, schema)


def choose_restore(
    session: Session | None, current: Session, ask: Callable[[], bool]
) -> Session | None:
    """Return the session to apply, asking once. Skips an unchanged form."""
    if session is None or session == current:
        return None
    return session if ask() else None
