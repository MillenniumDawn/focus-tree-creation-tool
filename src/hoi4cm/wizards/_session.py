"""Save, validate and restore wizard session sidecars.

``Autosave`` keeps the sidecar of a wizard up to date. That of National Spirit or
Dynamic Modifier is a flat JSON object: one string per scalar field, one string per
editable text box, and optionally a list of ``{key, value}`` modifier dicts.
Validation is all or nothing, so a damaged file never half-fills a form.
"""

from __future__ import annotations

import copy
import json
import os
import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from tkinter import messagebox
from typing import Any, Protocol

from hoi4cm.core import get_logger, tr
from hoi4cm.ui.widgets import Debouncer

_log = get_logger("wizard_session")

_AUTOSAVE_MS = 60_000

Session = dict[str, Any]


class _Var(Protocol):
    def get(self) -> str: ...

    def set(self, value: str) -> None: ...


class _TextBox(Protocol):
    def get(self, index1: str, index2: str) -> str: ...

    def delete(self, index1: str, index2: str) -> None: ...

    def insert(self, index: str, chars: str) -> None: ...

    def edit_reset(self) -> None: ...


@dataclass(frozen=True)
class SessionSchema:
    """The exact keys a sidecar must hold."""

    scalar_keys: Sequence[str]
    text_keys: Sequence[str] = ()
    with_modifiers: bool = False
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
        box.edit_reset()  # an undo must not bring back what was open before
    if modifiers is not None:
        modifiers[:] = copy.deepcopy(session["modifiers"])


class Autosave:
    """Saves the session of a window every minute and when the window closes.

    ``session`` returns what to save. What it returns first counts as saved, so a
    window in which nothing changed leaves the session of last time in the file.
    """

    def __init__(
        self, win: tk.Toplevel, path: str, session: Callable[[], object]
    ) -> None:
        self._win = win
        self._path = path
        self._session = session
        # A hash, because the session of a big import takes megabytes.
        self._saved = hash(json.dumps(session()))
        self._schedule = Debouncer(win, _AUTOSAVE_MS, self._tick)
        self._schedule()

    def _tick(self) -> None:
        self._schedule()
        self.save()

    def save(self) -> OSError | None:
        """Write the session if it changed. Returns why that failed."""
        text = json.dumps(self._session())
        if hash(text) == self._saved:
            return None
        temporary = f"{self._path}.tmp"
        try:
            with open(temporary, "w", encoding="utf-8") as file:
                file.write(text)
            os.replace(temporary, self._path)
        except OSError as exc:
            _log.warning("session save failed: %s", exc)
            return exc
        self._saved = hash(text)
        return None

    def close(self) -> None:
        """Save the session and close the window. If that fails, the user decides."""
        stays = False
        try:
            error = self.save()
            stays = error is not None and not self._closes_without(error)
        finally:
            if not stays:
                self._win.destroy()

    def _closes_without(self, error: OSError) -> bool:
        return messagebox.askyesno(
            tr("wizard.session_not_saved.title", "Session not saved"),
            tr(
                "wizard.session_not_saved.body",
                "What is open in this window could not be saved:\n{error}\n\n"
                "Close it anyway?",
                error=error,
            ),
            icon="warning",
            parent=self._win,
        )


def read_session(path: str) -> Any:
    """What a sidecar holds, or None when it is missing or damaged."""
    try:
        with open(path, encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        _log.warning("session load failed: %s", exc)
        return None


def load_session(path: str, schema: SessionSchema) -> Session | None:
    """Read and validate a sidecar. Missing or malformed files give None."""
    return validate_session(read_session(path), schema)


def choose_restore(
    session: Session | None, current: Session, ask: Callable[[], bool]
) -> Session | None:
    """Return the session to apply, asking once. Skips an unchanged form."""
    if session is None or session == current:
        return None
    return session if ask() else None
