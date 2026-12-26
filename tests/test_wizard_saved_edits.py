"""Saving edits to events and texts the mod already has."""

import copy
from types import SimpleNamespace

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.focus_tree.loc import parse_loc_values
from hoi4cm.mod import localisation
from hoi4cm.mod.index import ModIndex
from hoi4cm.wizards import _saves as saves
from hoi4cm.wizards._generators import generate_event_loc_yml, render_event_txt
from hoi4cm.wizards.event.records import read_events, tie_event

EVENTS = """add_namespace = ukr

# Opening
country_event = {
	id = ukr.1
	title = ukr.1.t # headline
	desc = ukr.1.d
	picture = GFX_first
	is_triggered_only = yes
	option = {
		name = ukr.1.a
		ai_chance = { factor = 1 modifier = { factor = 0 has_war = yes } }
	}
}

country_event = {
	id = ukr.2
	title = ukr.2.t
	desc = ukr.2.d
	picture = GFX_second
	is_triggered_only = yes
	option = { name = ukr.2.a }
}
"""

TEXTS = 'l_english:\n ukr.1.t:0 "Old title" # note\n ukr.1.d: "Old text"\n'


@pytest.fixture
def mod(tmp_path):
    """A mod with one events file and its texts, imported into the wizard."""
    path = tmp_path / "events" / "Ukraine.txt"
    texts = tmp_path / "localisation" / "english" / "ukr_l_english.yml"
    for folder in (path.parent, texts.parent):
        folder.mkdir(parents=True)
    path.write_bytes(EVENTS.replace("\n", "\r\n").encode())
    texts.write_text(TEXTS, "utf-8-sig")
    events = read_events(EVENTS, parse_loc_values(TEXTS))
    for event in events:
        tie_event(event, str(path), event.source["text"])
    return SimpleNamespace(root=tmp_path, path=path, texts=texts, events=events)


def _save(mod, events=None):
    events = mod.events if events is None else events
    saved, warnings, errs = saves.save_events(
        ModIndex(),
        AppConfig(),
        SimpleNamespace(
            edit_events_file="", edit_loc_file="", edit_scripted_loc_file=""
        ),
        str(mod.root),
        str(mod.root / "events" / "new.txt"),
        ns="ukr",
        events=events,
        render_event=render_event_txt,
        render_yml=lambda: generate_event_loc_yml(events),
        on_saved=tie_event,
    )
    assert not errs
    return saved, warnings


def _script(mod):
    return mod.path.read_bytes().decode().replace("\r\n", "\n")


def test_unedited_events_change_nothing(mod):
    saved, warnings = _save(mod)
    assert not saved
    assert not any("skipped" in warning for warning in warnings)
    assert _script(mod) == EVENTS
    assert not (mod.root / "events" / "new.txt").exists()


def test_an_edited_event_is_updated_in_its_own_file_again_and_again(mod):
    for picture in ("GFX_new", "GFX_newer"):
        mod.events[1].picture = picture
        saved, _warnings = _save(mod)
        assert any("1 event updated" in entry for entry in saved)
        assert _script(mod) == EVENTS.replace("GFX_second", picture)
    assert b"\r\n" in mod.path.read_bytes()


def test_an_event_defined_twice_stays_tied_to_the_definition_it_came_from(mod):
    twice = EVENTS + EVENTS[EVENTS.index("country_event") :].replace("GFX_", "GFX_b_")
    mod.path.write_text(twice, "utf-8")
    event = read_events(twice, parse_loc_values(TEXTS))[2]
    tie_event(event, str(mod.path), event.source["text"])
    for picture in ("GFX_new", "GFX_newer"):
        event.picture = picture
        _save(mod, [event])
        assert _script(mod) == twice.replace("GFX_b_first", picture)


def test_an_event_without_options_gets_no_option_text(mod):
    hidden = "country_event = {\n\tid = ukr.5\n\thidden = yes\n}\n"
    (event,) = read_events(hidden, {})
    assert "ukr.5.a" not in generate_event_loc_yml([event])


def test_two_edits_in_one_file_leave_the_rest_alone(mod):
    mod.events[0].picture = "GFX_a_much_longer_name"
    mod.events[1].picture = "GFX_b"
    _save(mod)
    expected = EVENTS.replace("GFX_first", "GFX_a_much_longer_name")
    assert _script(mod) == expected.replace("GFX_second", "GFX_b")


def test_a_change_made_to_the_file_since_the_import_is_kept(mod):
    changed = EVENTS.replace("has_war = yes", "has_war = no")
    mod.path.write_text(changed, "utf-8")
    mod.events[0].picture = "GFX_new"
    _save(mod)
    assert _script(mod) == changed.replace("GFX_first", "GFX_new")


def test_an_ai_chance_and_ai_modifiers_edited_in_two_places_are_both_kept(mod):
    changed = EVENTS.replace("has_war = yes", "has_war = no")
    mod.path.write_text(changed, "utf-8")
    mod.events[0].options[0]["ai_chance"] = "7"
    _save(mod)
    assert _script(mod) == changed.replace("{ factor = 1 ", "{ factor = 7 ")


def test_an_option_added_to_the_file_since_the_import_is_kept(mod):
    option = "\toption = { name = ukr.1.b }\n\toption = {\n\t\tname = ukr.1.a\n"
    changed = EVENTS.replace("\toption = {\n\t\tname = ukr.1.a\n", option)
    mod.path.write_text(changed, "utf-8")
    mod.events[0].options[0]["ai_chance"] = "7"
    _save(mod)
    assert _script(mod) == changed.replace("{ factor = 1 ", "{ factor = 7 ")


def test_a_new_event_is_updated_once_it_was_saved(mod):
    new = copy.deepcopy(mod.events[1])
    new.eid, new.source = "ukr.3", None
    target = mod.root / "events" / "new.txt"
    _save(mod, [*mod.events, new])
    assert _script(mod) == EVENTS
    assert target.read_text("utf-8").count("id = ukr.3") == 1

    new.picture = "GFX_third"
    _save(mod, [*mod.events, new])
    assert target.read_text("utf-8").count("id = ukr.3") == 1
    assert "picture = GFX_third" in target.read_text("utf-8")


def test_an_event_removed_from_its_file_is_added_as_new(mod):
    mod.path.write_text("add_namespace = ukr\n", "utf-8")
    _save(mod)
    assert "id = ukr.1" in (mod.root / "events" / "new.txt").read_text("utf-8")


def test_edited_text_replaces_the_text_of_the_mod(mod):
    mod.events[0].title_text = 'A "new" title'
    _save(mod)
    expected = TEXTS.replace("Old title", r"A \"new\" title")
    assert mod.texts.read_text("utf-8-sig") == expected
    assert _script(mod) == EVENTS


def test_edited_text_goes_to_the_replace_folder_when_it_is_there(mod):
    folder = mod.root / "localisation" / "replace"
    folder.mkdir()
    override = folder / "z_l_english.yml"
    override.write_text('l_english:\n ukr.1.t: "Shown title"\n', "utf-8-sig")
    # Only a folder called replace counts, not a file with the word in its name.
    lookalike = mod.root / "localisation" / "a_replaced_l_english.yml"
    lookalike.write_text('l_english:\n ukr.1.t: "Plain"\n', "utf-8-sig")
    # The event was loaded with one of the other texts, so it is unedited.
    _save(mod)
    assert '"Shown title"' in override.read_text("utf-8-sig")
    mod.events[0].title_text = "Mine"
    _save(mod)
    assert '"Mine"' in override.read_text("utf-8-sig")
    assert mod.texts.read_text("utf-8-sig") == TEXTS


def test_a_new_event_does_not_overwrite_text_the_mod_has(mod):
    new = copy.deepcopy(mod.events[0])
    new.eid, new.source, new.title_text = "ukr.9", None, "Default"
    _save(mod, [new])
    assert '"Old title" # note' in mod.texts.read_text("utf-8-sig")


def _save_texts(root, texts, shown):
    """Save the texts ``shown`` for loaded records of a mod that has ``texts``.

    Returns the lines still to add, how many texts changed, and the file.
    """
    path = root / "localisation" / "english" / "ideas_l_english.yml"
    path.parent.mkdir(parents=True)
    path.write_text(texts, "utf-8-sig")
    lines = saves._loc_entries(shown, loaded=False)
    left, changed = saves._save_edited_texts(
        saves.notifying_workspace_files(ModIndex(), str(root), None),
        lines,
        shown,
        saves._texts_in_mod(lines, str(root), AppConfig()),
    )
    return left, dict(changed).get(str(path), 0), path.read_text("utf-8-sig")


def test_a_loaded_spirit_saves_its_edited_name(tmp_path):
    texts = 'l_english:\n UKR_s: "Old"\n UKR_s_desc: "Text"\n'
    shown = {"UKR_s": "New", "UKR_s_desc": "Text", "UKR_other": "Other"}
    assert _save_texts(tmp_path, texts, shown) == (
        [' UKR_other: "Other"'],
        1,
        texts.replace("Old", "New"),
    )


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        pytest.param(r"Balanced\n", "Balanced", id="line-break-at-the-end"),
        pytest.param(r"50\% off", r"50\% off", id="unknown-escape"),
        pytest.param("Name", "UKR_s", id="shown-as-its-key"),
        pytest.param("Name", "", id="shown-as-blank"),
    ],
)
def test_an_unedited_text_stays_as_written(tmp_path, written, shown):
    texts = f'l_english:\n UKR_s: "{written}"\n'
    _left, changed, after = _save_texts(tmp_path, texts, {"UKR_s": shown})
    assert (changed, after) == (0, texts)


def test_a_save_reads_the_localisation_of_the_mod_once(mod, monkeypatch):
    other = mod.texts.with_name("other_l_english.yml")
    other.write_text('l_english:\n other: "Other"\n', "utf-8-sig")
    reads = []
    read = localisation.read_file_with_encoding
    monkeypatch.setattr(
        localisation,
        "read_file_with_encoding",
        lambda path: reads.append(path) or read(path),
    )
    mod.events[0].title_text = "New title"
    _save(mod)
    assert sorted(reads) == [str(other), str(mod.texts)]
