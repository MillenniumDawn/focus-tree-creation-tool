"""Saving edits to events and texts the mod already has."""

import copy
from types import SimpleNamespace

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.focus_tree.loc import parse_loc_values
from hoi4cm.mod.index import ModIndex
from hoi4cm.wizards import _saves as saves
from hoi4cm.wizards._generators import generate_event_loc_yml, render_event_txt
from hoi4cm.wizards.event import build_event_import, tie_events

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


def _record():
    return SimpleNamespace(
        eid="",
        etype="country_event",
        title_text="",
        desc_text="",
        title_key="",
        desc_key="",
        picture="",
        is_triggered_only=True,
        hidden=False,
        major=False,
        fire_only_once=False,
        fire_for_sender=False,
        mtth="",
        trigger_code="",
        immediate="",
        options=[],
        source=None,
    )


@pytest.fixture
def mod(tmp_path):
    """A mod with one events file and its texts, imported into the wizard."""
    path = tmp_path / "events" / "Ukraine.txt"
    texts = tmp_path / "localisation" / "english" / "ukr_l_english.yml"
    for folder in (path.parent, texts.parent):
        folder.mkdir(parents=True)
    path.write_bytes(EVENTS.replace("\n", "\r\n").encode())
    texts.write_text(TEXTS, "utf-8-sig")
    events = build_event_import(EVENTS, _record, loc=parse_loc_values(TEXTS))
    tie_events(events, str(path))
    return SimpleNamespace(root=tmp_path, path=path, texts=texts, events=events)


def _save(mod, events=None):
    events = mod.events if events is None else events
    written = []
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
        on_saved=lambda ev, path: written.append((ev, path)),
    )
    assert not errs
    for ev, path in written:
        tie_events([ev], path)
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


def test_an_event_without_options_gets_no_option_text(mod):
    hidden = "country_event = {\n\tid = ukr.5\n\thidden = yes\n}\n"
    (event,) = build_event_import(hidden, _record)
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
    mod.events[0].title_text = "Mine"
    _save(mod)
    assert '"Mine"' in override.read_text("utf-8-sig")
    assert mod.texts.read_text("utf-8-sig") == TEXTS


def test_a_new_event_does_not_overwrite_text_the_mod_has(mod):
    new = copy.deepcopy(mod.events[0])
    new.eid, new.source, new.title_text = "ukr.9", None, "Default"
    _save(mod, [new])
    assert '"Old title" # note' in mod.texts.read_text("utf-8-sig")


def test_a_loaded_spirit_saves_its_edited_name(tmp_path):
    texts = tmp_path / "localisation" / "english" / "ideas_l_english.yml"
    texts.parent.mkdir(parents=True)
    texts.write_text('l_english:\n UKR_s: "Old"\n UKR_s_desc: "Text"\n', "utf-8-sig")
    changed = saves._save_edited_texts(
        saves.notifying_workspace_files(ModIndex(), str(tmp_path), None),
        str(tmp_path),
        AppConfig(),
        [' UKR_s: "New"', ' UKR_s_desc: "Text"', ' UKR_other: "Other"'],
        {"UKR_s", "UKR_s_desc"},
    )
    assert changed == ([' UKR_other: "Other"'], [(str(texts), 1)])
    assert texts.read_text("utf-8-sig").splitlines()[1:] == [
        ' UKR_s: "New"',
        ' UKR_s_desc: "Text"',
    ]
