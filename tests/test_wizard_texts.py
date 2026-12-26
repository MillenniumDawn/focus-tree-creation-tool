"""Saving names and descriptions next to what others wrote in the mod."""

from types import SimpleNamespace

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.mod import WorkspaceFiles
from hoi4cm.wizards import _texts
from hoi4cm.wizards._texts import TextChanges, save_texts, saved_texts

KNOWN = [("a", "Old"), ("a_desc", "Text")]
MOD = 'l_english:\n a:0 "Old" # note\n a_desc: "Text"\n'


@pytest.mark.parametrize(
    ("texts", "known", "expected"),
    [
        pytest.param(KNOWN, KNOWN, {}, id="unedited"),
        pytest.param([("a", "New")], KNOWN, {"edited": {"a": "New"}}, id="edited"),
        pytest.param([("a", "")], KNOWN, {"edited": {"a": ""}}, id="cleared"),
        pytest.param([("a", "a")], KNOWN, {"edited": {"a": "a"}}, id="its-own-key"),
        pytest.param([("b", "New")], KNOWN, {"new": {"b": "New"}}, id="new-key"),
        pytest.param([("b", " "), ("c", "c")], KNOWN, {}, id="new-key-without-a-text"),
        pytest.param(KNOWN, [], {"new": dict(KNOWN)}, id="new-record"),
        pytest.param(KNOWN, None, {"unsure": dict(KNOWN)}, id="nothing-known"),
        # A session keeps the pairs as lists.
        pytest.param(KNOWN, [["a", "Old"], ["a_desc", "Text"]], {}, id="restored"),
        pytest.param(
            [("a", "Old"), ("a", "New")], KNOWN, {"edited": {"a": "New"}}, id="twice"
        ),
    ],
)
def test_a_text_counts_as_changed_when_the_mod_had_another(texts, known, expected):
    changes = TextChanges()
    changes.add(texts, known)
    assert changes == TextChanges(**expected)


def test_the_first_change_of_a_shared_text_counts():
    changes = TextChanges()
    for text in ("Old", "First", "Second"):
        changes.add([("a", text)], KNOWN)
        changes.add([("b", text)], ())
    assert changes == TextChanges(edited={"a": "First"}, new={"b": "Old"})


def test_a_record_has_its_saved_texts_afterwards():
    now = [("a", "New"), ("b", "Kept by the mod"), ("c", "Added")]
    assert saved_texts(now, KNOWN, ["b"]) == [
        ("a", "New"),
        ("c", "Added"),
        ("a_desc", "Text"),
    ]
    assert saved_texts(now, None, []) == now


@pytest.fixture
def mod(tmp_path):
    """A mod with one localisation file, and the settings for a save to it."""
    path = tmp_path / "localisation" / "english" / "mod_l_english.yml"
    path.parent.mkdir(parents=True)
    path.write_text(MOD, "utf-8-sig")
    new_file = path.with_name("new_l_english.yml")
    return SimpleNamespace(root=tmp_path, path=path, new_file=new_file)


@pytest.fixture
def override(mod):
    """Another text for the first key, in the folder that the game reads first."""
    path = mod.root / "localisation" / "replace" / "mod_l_english.yml"
    path.parent.mkdir()
    path.write_text('l_english:\n a: "Shown"\n', "utf-8-sig")
    return path


def _save(mod, selected="", heading="", **changes):
    """Save changes. Returns the lines for the summary and the keys left alone."""
    saved = []
    kept = save_texts(
        WorkspaceFiles(),
        AppConfig(),
        str(mod.root),
        "new",
        TextChanges(**changes),
        saved,
        selected=str(selected),
        heading=heading,
    )
    return [line.replace("\\", "/") for line in saved], kept


def test_an_edited_text_replaces_the_one_in_the_mod(mod):
    assert _save(mod, edited={"a": 'A "new" one', "a_desc": ""}) == (
        ["localisation/english/mod_l_english.yml  (2 texts updated)"],
        [],
    )
    assert mod.path.read_text("utf-8-sig") == (
        'l_english:\n a:0 "A \\"new\\" one" # note\n a_desc: ""\n'
    )
    assert not mod.new_file.exists()


@pytest.mark.parametrize("encoding", ["utf-8-sig", "latin-1"])
def test_an_edit_keeps_the_encoding_of_the_file(mod, encoding):
    text = 'l_english:\n a: "Café"\n a_desc: "Old"\n'
    mod.path.write_bytes(text.encode(encoding))
    _save(mod, edited={"a_desc": "Café"})
    assert mod.path.read_bytes() == text.replace("Old", "Café").encode(encoding)


def test_an_edited_text_replaces_the_definition_the_game_uses(mod, override):
    # Only a folder called replace counts, not a file with the word in its name.
    lookalike = mod.root / "localisation" / "a_replaced_l_english.yml"
    lookalike.write_text('l_english:\n a: "Plain"\n', "utf-8-sig")

    assert _save(mod, edited={"a": "New"})[0] == [
        "localisation/replace/mod_l_english.yml  (1 text updated)"
    ]

    assert override.read_text("utf-8-sig") == 'l_english:\n a: "New"\n'
    assert mod.path.read_text("utf-8-sig") == MOD
    assert "Plain" in lookalike.read_text("utf-8-sig")


def test_a_text_the_mod_already_has_is_not_written(mod):
    before = mod.path.stat().st_mtime_ns
    assert _save(mod, edited={"a": "Old"}, new={"a_desc": "Text"}) == ([], [])
    assert mod.path.stat().st_mtime_ns == before
    assert not mod.new_file.exists()


def test_a_new_text_does_not_replace_another_one(mod):
    assert _save(mod, new={"a": "Mine", "b": "Added"}) == (
        ["localisation/english/new_l_english.yml  (+1 keys)"],
        ["a"],
    )
    assert mod.path.read_text("utf-8-sig") == MOD
    assert mod.new_file.read_bytes().decode("utf-8-sig") == (
        'l_english:\n b: "Added"\n'
    )


def test_an_edit_goes_before_a_new_text_and_that_before_a_default(mod):
    _saved, kept = _save(
        mod,
        new=dict.fromkeys("abc", "New"),
        edited=dict.fromkeys("ab", "Edited"),
        defaults=dict.fromkeys("bcd", "Default"),
    )
    assert not kept
    assert '"Edited" # note' in mod.path.read_text("utf-8-sig")
    assert mod.new_file.read_text("utf-8-sig") == (
        'l_english:\n b: "Edited"\n c: "New"\n d: "Default"\n'
    )


@pytest.mark.parametrize(
    ("written", "shown", "expected"),
    [
        pytest.param("Old", "New", "New", id="edited"),
        pytest.param(r"Balanced\n", "Balanced", r"Balanced\n", id="line-break-at-end"),
        pytest.param(r"50\% off", r"50\% off", r"50\% off", id="unknown-escape"),
    ],
)
def test_an_edit_is_found_by_comparing_when_nothing_is_known(
    mod, written, shown, expected
):
    mod.path.write_text(f'l_english:\n a: "{written}"\n', "utf-8-sig")
    assert _save(mod, unsure={"a": shown})[1] == []
    assert mod.path.read_text("utf-8-sig") == f'l_english:\n a: "{expected}"\n'


def test_a_text_from_a_file_the_game_does_not_use_is_no_edit(mod, override):
    # An import shows the first text it finds.
    assert _save(mod, unsure={"a": "Old"}) == ([], [])
    assert '"Shown"' in override.read_text("utf-8-sig")


def test_a_default_fills_a_key_the_mod_lacks(mod):
    assert _save(mod, defaults={"a": "Default", "b": ""}, heading="# Mine") == (
        ["localisation/english/new_l_english.yml  (+1 keys)"],
        [],
    )
    text = mod.new_file.read_text("utf-8-sig")
    assert text == 'l_english:\n\n # Mine\n b: ""\n'

    _save(mod, new={"c": "Later"}, heading="# Mine")
    assert mod.new_file.read_text("utf-8-sig") == text + ' c: "Later"\n'


def test_new_texts_go_to_the_selected_file(mod):
    selected = mod.root / "elsewhere.yml"
    selected.write_text('l_english:\n b: "Mine"\n', "utf-8-sig")
    # The mod doesn't read this file, but a key in it isn't added again.
    assert _save(mod, selected, new={"b": "Other", "c": "Added"}) == (
        ["elsewhere.yml  (+1 keys)"],
        ["b"],
    )
    assert selected.read_text("utf-8-sig") == ('l_english:\n b: "Mine"\n c: "Added"\n')


def test_an_edit_goes_to_the_mod_before_the_selected_file(mod):
    selected = mod.root / "elsewhere.yml"
    selected.write_text(MOD, "utf-8-sig")
    _save(mod, selected, edited={"a": "New"})
    assert mod.path.read_text("utf-8-sig") == MOD.replace("Old", "New")
    assert selected.read_text("utf-8-sig") == MOD


def test_a_selected_file_that_is_gone_matters_only_for_new_texts(mod):
    gone = mod.root / "gone.yml"
    assert _save(mod, gone, edited={"a": "New"})[1] == []
    with pytest.raises(OSError, match="selected localisation file no longer exists"):
        _save(mod, gone, new={"b": "Added"})
    assert not gone.exists()


def test_a_save_without_changes_does_not_read_the_mod(mod, monkeypatch):
    monkeypatch.setattr(_texts, "find_loc_definitions", None)
    assert _save(mod) == ([], [])
