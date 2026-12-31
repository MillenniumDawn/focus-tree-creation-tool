"""Unsaved-change guard for the character wizard's New, Open and Close."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from hoi4cm.mod.index import ModIndex
from hoi4cm.wizards import character as character_mod

ORIGINAL = 'characters = { OLD = { name = "Old" } }\n'
EDITED = 'characters = { OLD = { name = "Edited" } }\n'


class _Editor:
    def __init__(self, text: str) -> None:
        self.text = text

    def get(self, *_args: str) -> str:
        return self.text

    def delete(self, *_args: str) -> None:
        self.text = ""

    def insert(self, _index: str, text: str) -> None:
        self.text = text

    def edit_reset(self) -> None:
        pass

    def mark_set(self, *_args: str) -> None:
        pass

    def see(self, _index: str) -> None:
        pass


class _Var:
    def __init__(self, value: str = "") -> None:
        self.value = value

    def get(self) -> str:
        return self.value

    def set(self, value: str) -> None:
        self.value = value


class _Win:
    def __init__(self) -> None:
        self.destroyed = False

    def destroy(self) -> None:
        self.destroyed = True


@pytest.fixture
def wizard(tmp_path, monkeypatch):
    characters_dir = tmp_path / "common" / "characters"
    characters_dir.mkdir(parents=True)
    path = characters_dir / "OLD.txt"
    path.write_text(ORIGINAL, encoding="latin-1")
    app = SimpleNamespace(index=ModIndex(), note_mod_file_written=lambda _: None)
    wiz = character_mod.CharacterWizard(app)
    wiz.editor = _Editor(ORIGINAL)
    wiz.saved_text = ORIGINAL
    wiz.current_path = str(path)
    wiz.current_encoding = "latin-1"
    wiz.mod_root = str(tmp_path)
    wiz.win = _Win()
    wiz.tag_var = _Var("NEW")
    wiz.id_var = _Var("NEW_char")
    other = characters_dir / "OTHER.txt"
    other.write_text('characters = { OTHER = { name = "Other" } }\n', encoding="utf-8")
    monkeypatch.setattr(
        character_mod.filedialog, "askopenfilename", lambda **_kw: str(other)
    )
    monkeypatch.setattr(character_mod.messagebox, "showinfo", lambda *_a, **_kw: None)
    return wiz


def _answer(monkeypatch, answer):
    asked = []

    def fake(*_a, **_kw):
        asked.append(True)
        return answer

    monkeypatch.setattr(character_mod.messagebox, "askyesnocancel", fake)
    return asked


def _save_result(monkeypatch, wiz, ok):
    def fake_save():
        if ok:
            wiz.saved_text = wiz.editor.text
        return ok

    monkeypatch.setattr(wiz, "_save", fake_save)


def _new(wiz):
    wiz._new_file()


def _open(wiz):
    wiz._open_file()


def _close(wiz):
    wiz._close()


def _completed(wiz, transition):
    if transition is _close:
        return wiz.win.destroyed
    if transition is _new:
        return wiz.editor.text.startswith("characters") and wiz.current_path is None
    return wiz.current_path == str(Path(wiz.mod_root) / "common/characters/OTHER.txt")


TRANSITIONS = pytest.mark.parametrize(
    "transition", [_new, _open, _close], ids=["new", "open", "close"]
)


@pytest.mark.parametrize(
    ("modified", "choice", "save_ok", "expected", "asks"),
    [
        (False, True, True, True, False),
        (True, True, True, True, True),
        (True, True, False, False, True),
        (True, False, False, True, True),
        (True, None, True, False, True),
    ],
    ids=["unchanged", "save-ok", "save-fails", "discard", "cancel"],
)
def test_may_leave_buffer(modified, choice, save_ok, expected, asks):
    asked = []

    def ask():
        asked.append(True)
        return choice

    assert character_mod.may_leave_buffer(modified, ask, lambda: save_ok) is expected
    assert bool(asked) is asks


@pytest.mark.parametrize("opened", [True, False], ids=["open-file", "edited-template"])
def test_live_preview_never_replaces_an_open_or_edited_script(wizard, opened):
    if not opened:
        wizard.current_path = None
        wizard.editor.text = EDITED
    wizard.id_var.set("TAG_another")
    wizard._preview_new()
    assert wizard.editor.text == (ORIGINAL if opened else EDITED)
    assert wizard.saved_text == ORIGINAL


@TRANSITIONS
def test_unchanged_buffer_never_prompts(wizard, monkeypatch, transition):
    asked = _answer(monkeypatch, None)

    transition(wizard)

    assert not asked
    assert _completed(wizard, transition)


@TRANSITIONS
def test_save_success_proceeds(wizard, monkeypatch, transition):
    wizard.editor.text = EDITED
    asked = _answer(monkeypatch, True)
    _save_result(monkeypatch, wizard, True)

    transition(wizard)

    assert asked
    assert _completed(wizard, transition)


@TRANSITIONS
def test_discard_proceeds_without_saving(wizard, monkeypatch, transition):
    wizard.editor.text = EDITED
    _answer(monkeypatch, False)
    monkeypatch.setattr(wizard, "_save", lambda: pytest.fail("saved"))

    transition(wizard)

    assert _completed(wizard, transition)


@TRANSITIONS
@pytest.mark.parametrize("choice", ["cancel", "save-fails"])
def test_aborted_transition_keeps_text_path_and_encoding(
    wizard, monkeypatch, transition, choice
):
    wizard.editor.text = EDITED
    path = wizard.current_path
    _answer(monkeypatch, None if choice == "cancel" else True)
    _save_result(monkeypatch, wizard, False)

    transition(wizard)

    assert not _completed(wizard, transition)
    assert wizard.editor.text == EDITED
    assert wizard.current_path == path
    assert wizard.current_encoding == "latin-1"
    assert wizard.saved_text == ORIGINAL
