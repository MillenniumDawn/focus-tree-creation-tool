"""Wizard session sidecars: snapshot, validation, restore and decline."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from hoi4cm.wizards._session import (
    Autosave,
    SessionSchema,
    apply_session,
    choose_restore,
    load_session,
    read_session,
    snapshot_session,
    validate_session,
)
from hoi4cm.wizards.dyn_mod import DYN_MOD_SESSION_SCHEMA
from hoi4cm.wizards.national_spirit import SPIRIT_SESSION_SCHEMA


class _Var:
    def __init__(self, value: str) -> None:
        self.value = value

    def get(self) -> str:
        return self.value

    def set(self, value: str) -> None:
        self.value = value


class _Text:
    """Mimics tk.Text: ``get("1.0", "end")`` carries a trailing newline."""

    def __init__(self, value: str) -> None:
        self.value = value

    def get(self, index1: str, index2: str) -> str:
        return self.value + ("\n" if index2 == "end" else "")

    def delete(self, index1: str, index2: str) -> None:
        self.value = ""

    def insert(self, index: str, chars: str) -> None:
        self.value += chars

    def edit_reset(self) -> None: ...


class _Window:
    """A window whose timer the test runs out itself."""

    def __init__(self) -> None:
        self.is_open = True
        self._job: Callable[[], None] | None = None

    def bind(self, _event: str, _handler: object, add: str) -> None: ...

    def after(self, _delay_ms: int, job: Callable[[], None]) -> str:
        assert self._job is None, "one timer is enough"
        self._job = job
        return "job"

    def minute(self) -> None:
        job, self._job = self._job, None
        assert job is not None, "the autosave has stopped"
        job()

    def destroy(self) -> None:
        self.is_open = False


def _autosave(path: Path, session: Callable[[], object]) -> tuple[_Window, Autosave]:
    window = _Window()
    return window, Autosave(cast(Any, window), str(path), session)


def _save(path: Path, session: dict[str, Any]) -> None:
    """Save the session of a window in which the user has typed all of it."""
    form: dict[str, Any] = {}
    _window, autosave = _autosave(path, lambda: form)
    form.update(session)
    autosave.save()


def _spirit_form(**over: str) -> tuple[dict[str, _Var], dict[str, _Text]]:
    scalars = {
        "mod_id": "GER_iron_will",
        "name_key": "GER_iron_will_name",
        "picture": "GFX_idea_iron",
        "id_lines": "name",
        "slot": "army_chief",
        "cost": "150",
        "removal": "75",
        "loc_name": "Eiserner Wille",
        "loc_desc": "Gründung",
        "ai": "3",
        "ai_key": "base",
        "source": "{}",
    }
    scalars.update({k: v for k, v in over.items() if k in scalars})
    texts = {
        key: f"{key} = yes\n  nested = {{ x = 1 }}"
        for key in SPIRIT_SESSION_SCHEMA.text_keys
    }
    return (
        {k: _Var(v) for k, v in scalars.items()},
        {k: _Text(v) for k, v in texts.items()},
    )


def _blank_spirit_form() -> tuple[dict[str, _Var], dict[str, _Text]]:
    return (
        {k: _Var("") for k in SPIRIT_SESSION_SCHEMA.scalar_keys},
        {k: _Text("") for k in SPIRIT_SESSION_SCHEMA.text_keys},
    )


def _spirit_session(modifiers: list[dict[str, str]]) -> dict[str, Any]:
    svars, texts = _spirit_form()
    return {**snapshot_session(svars, texts), "modifiers": modifiers}


MODS = [
    {"key": "stability_factor", "value": "0.05"},
    {"key": "political_power_gain", "value": "0.1"},
]


def test_spirit_snapshot_holds_scalars_text_and_modifiers() -> None:
    session = _spirit_session(MODS)
    assert session["cost"] == "150"
    assert session["rule"] == "rule = yes\n  nested = { x = 1 }"
    assert session["modifiers"] == MODS
    assert validate_session(session, SPIRIT_SESSION_SCHEMA) == session


def test_spirit_round_trip_through_tmp_sidecar(tmp_path: Path) -> None:
    path = tmp_path / "national_spirit.json"
    _save(path, _spirit_session(MODS))

    loaded = load_session(str(path), SPIRIT_SESSION_SCHEMA)
    assert loaded is not None

    svars, texts = _blank_spirit_form()
    modifiers: list[dict[str, str]] = []
    apply_session(loaded, svars, texts, modifiers)

    assert svars["slot"].get() == "army_chief"
    assert svars["loc_desc"].get() == "Gründung"
    assert texts["allowed"].value == "allowed = yes\n  nested = { x = 1 }"
    assert modifiers == MODS


def test_dyn_mod_round_trip_through_tmp_sidecar(tmp_path: Path) -> None:
    svars = {
        "mod_id": _Var("GER_boom"),
        "scope": _Var("state"),
        "icon": _Var("GFX_idea_boom"),
        "loc_name": _Var("Boom"),
        "loc_desc": _Var("Wachstum"),
    }
    texts = {
        "enable": _Text("has_country_flag = GER_boom"),
        "mods": _Text("a = b = c\nd = e"),
        "const": _Text("political_power_gain = 0.1"),
    }
    path = tmp_path / "dyn_mod.json"
    _save(path, snapshot_session(svars, texts))

    loaded = load_session(str(path), DYN_MOD_SESSION_SCHEMA)
    assert loaded is not None
    fresh_vars = {k: _Var("") for k in svars}
    fresh_texts = {k: _Text("") for k in texts}
    apply_session(loaded, fresh_vars, fresh_texts)

    assert {k: v.get() for k, v in fresh_vars.items()} == {
        k: v.get() for k, v in svars.items()
    }
    assert fresh_texts["mods"].value == "a = b = c\nd = e"


def test_missing_file_gives_none(tmp_path: Path) -> None:
    assert load_session(str(tmp_path / "nope.json"), SPIRIT_SESSION_SCHEMA) is None


@pytest.mark.parametrize("content", ["", "{not json", "[]", "null", '"text"'])
def test_malformed_json_gives_none(tmp_path: Path, content: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(content, encoding="utf-8")
    assert load_session(str(path), DYN_MOD_SESSION_SCHEMA) is None


def test_legacy_empty_sidecars_are_not_restorable(tmp_path: Path) -> None:
    path = tmp_path / "dyn_mod.json"
    path.write_text("{}", encoding="utf-8")
    assert load_session(str(path), DYN_MOD_SESSION_SCHEMA) is None
    path.write_text(json.dumps({"modifiers": []}), encoding="utf-8")
    assert load_session(str(path), SPIRIT_SESSION_SCHEMA) is None


def _mutations() -> list[Any]:
    def drop_key(s: dict[str, Any]) -> None:
        del s["cost"]

    def extra_key(s: dict[str, Any]) -> None:
        s["surprise"] = "x"

    def wrong_scalar_type(s: dict[str, Any]) -> None:
        s["cost"] = 150

    def wrong_text_type(s: dict[str, Any]) -> None:
        s["allowed"] = ["a"]

    def modifiers_not_list(s: dict[str, Any]) -> None:
        s["modifiers"] = {"key": "a", "value": "1"}

    def modifier_not_dict(s: dict[str, Any]) -> None:
        s["modifiers"] = ["a"]

    def modifier_wrong_keys(s: dict[str, Any]) -> None:
        s["modifiers"] = [{"key": "a"}]

    def modifier_wrong_types(s: dict[str, Any]) -> None:
        s["modifiers"] = [{"key": "a", "value": 1}]

    def modifier_empty_key(s: dict[str, Any]) -> None:
        s["modifiers"] = [{"key": "", "value": "1"}]

    def late_bad_modifier(s: dict[str, Any]) -> None:
        s["modifiers"] = [*MODS, {"key": 5, "value": "1"}]

    return [
        drop_key,
        extra_key,
        wrong_scalar_type,
        wrong_text_type,
        modifiers_not_list,
        modifier_not_dict,
        modifier_wrong_keys,
        modifier_wrong_types,
        modifier_empty_key,
        late_bad_modifier,
    ]


@pytest.mark.parametrize("mutate", _mutations())
def test_invalid_spirit_session_is_rejected_whole(mutate: Any) -> None:
    session = _spirit_session(MODS)
    mutate(session)
    assert validate_session(session, SPIRIT_SESSION_SCHEMA) is None


def test_a_spirit_of_a_slot_that_the_menu_does_not_have_restores() -> None:
    # Browse loads a spirit of any slot, such as a law of the mod.
    session = {**_spirit_session(MODS), "slot": "religion"}
    assert validate_session(session, SPIRIT_SESSION_SCHEMA) == session


def test_rejected_session_leaves_form_untouched(tmp_path: Path) -> None:
    session = _spirit_session(MODS)
    session["modifiers"] = [*MODS, {"key": 5, "value": "1"}]
    path = tmp_path / "national_spirit.json"
    path.write_text(json.dumps(session), encoding="utf-8")

    svars, texts = _spirit_form(mod_id="LIVE")
    modifiers = [{"key": "live", "value": "1"}]
    before = (
        snapshot_session(svars, texts),
        copy.deepcopy(modifiers),
    )
    saved = load_session(str(path), SPIRIT_SESSION_SCHEMA)
    if saved is not None:  # pragma: no cover - would be the bug
        apply_session(saved, svars, texts, modifiers)

    assert saved is None
    assert (snapshot_session(svars, texts), modifiers) == before


def test_validated_session_is_detached_from_input() -> None:
    session = _spirit_session(MODS)
    valid = validate_session(session, SPIRIT_SESSION_SCHEMA)
    assert valid is not None
    session["modifiers"][0]["value"] = "changed"
    assert valid["modifiers"][0]["value"] == "0.05"


def test_choose_restore_accepts_and_declines() -> None:
    saved = _spirit_session(MODS)
    current = {**saved, "cost": "0"}
    asked: list[bool] = []

    def yes() -> bool:
        asked.append(True)
        return True

    def no() -> bool:
        asked.append(False)
        return False

    assert choose_restore(saved, current, yes) == saved
    assert choose_restore(saved, current, no) is None
    assert asked == [True, False]


def test_choose_restore_does_not_ask_without_a_usable_difference() -> None:
    def never() -> bool:
        raise AssertionError("must not prompt")

    saved = _spirit_session(MODS)
    assert choose_restore(None, saved, never) is None
    assert choose_restore(saved, copy.deepcopy(saved), never) is None


def test_an_autosave_writes_what_changed_every_minute(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    form = {"title": "sample"}
    window, _ = _autosave(path, lambda: form)
    for title in ("one", "two"):
        form["title"] = title
        assert read_session(str(path)) != form
        window.minute()
        assert read_session(str(path)) == form
    assert [p.name for p in tmp_path.iterdir()] == ["s.json"]


def test_a_window_without_changes_leaves_the_file_alone(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    path.write_text("last time", encoding="utf-8")
    form = {"title": "sample"}
    window, autosave = _autosave(path, lambda: form)
    window.minute()
    assert path.read_text(encoding="utf-8") == "last time"

    form["title"] = "mine"
    window.minute()
    path.write_text("another window", encoding="utf-8")
    window.minute()
    autosave.close()
    assert path.read_text(encoding="utf-8") == "another window"


def test_an_autosave_that_failed_is_tried_again(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    path.write_text("last time", encoding="utf-8")
    in_the_way = tmp_path / "s.json.tmp"
    in_the_way.mkdir()
    form = {"title": "sample"}
    window, _ = _autosave(path, lambda: form)
    form["title"] = "mine"
    window.minute()
    assert path.read_text(encoding="utf-8") == "last time"

    in_the_way.rmdir()
    window.minute()
    assert read_session(str(path)) == form


def test_closing_saves_the_session(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    form = {"title": "sample"}
    window, autosave = _autosave(path, lambda: form)
    form["title"] = "Gründung 🎖 \udc80"
    autosave.close()
    assert read_session(str(path)) == form
    assert not window.is_open


def test_the_user_decides_when_the_session_cannot_be_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "s.json.tmp").mkdir()  # in the way
    form = {"title": "sample"}
    window, autosave = _autosave(tmp_path / "s.json", lambda: form)
    questions: list[str] = []
    answers = iter([False, True])

    def ask(_title: str, body: str, **_options: object) -> bool:
        questions.append(body)
        return next(answers)

    monkeypatch.setattr("tkinter.messagebox.askyesno", ask)
    form["title"] = "mine"
    autosave.close()
    assert window.is_open
    autosave.close()
    assert not window.is_open
    assert len(questions) == 2 and "s.json.tmp" in questions[0]


def test_a_window_closes_even_when_its_session_cannot_be_read(tmp_path: Path) -> None:
    form: dict[str, Any] = {}
    window, autosave = _autosave(tmp_path / "s.json", lambda: form)
    form["title"] = object()
    with pytest.raises(TypeError):
        autosave.close()
    assert not window.is_open


def test_schema_without_modifiers_rejects_modifier_key() -> None:
    schema = SessionSchema(scalar_keys=("a",))
    assert validate_session({"a": "1"}, schema) == {"a": "1"}
    assert validate_session({"a": "1", "modifiers": []}, schema) is None


def test_a_sidecar_from_before_sources_still_restores() -> None:
    session = _spirit_session(MODS)
    added = {"source": "", "ai_key": "", "id_lines": ""}
    for key in added:
        del session[key]
    assert validate_session(session, SPIRIT_SESSION_SCHEMA) == {**session, **added}
