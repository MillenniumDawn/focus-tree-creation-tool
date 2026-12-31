"""Saving edits to events that the mod already has, and to their texts."""

import copy
import json
from types import SimpleNamespace

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.focus_tree.loc import parse_loc_values
from hoi4cm.mod import localisation
from hoi4cm.mod.index import ModIndex
from hoi4cm.wizards import _saves as saves
from hoi4cm.wizards._generators import (
    generate_event_loc_yml,
    render_event_fields,
    render_event_txt,
)
from hoi4cm.wizards.event.records import (
    EventRecord,
    import_events,
    new_option,
    read_events,
    restore_events,
    sample_event,
    tie_event,
)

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
    events = import_events(str(path), str(tmp_path), "english")
    return SimpleNamespace(root=tmp_path, path=path, texts=texts, events=events)


def _save(mod, events=None, errors=()):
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
        on_saved=tie_event,
    )
    assert errs == [*errors]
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


@pytest.mark.parametrize("theirs", ["", "\thidden = yes\n"])
def test_an_event_defined_twice_stays_tied_to_the_definition_it_came_from(mod, theirs):
    twice = EVENTS + EVENTS[EVENTS.index("country_event") :].replace("GFX_", "GFX_b_")
    event = read_events(twice, parse_loc_values(TEXTS))[2]
    tie_event(event, str(mod.path), event.source["text"])
    option = "\toption = {\n\t\tname = ukr.1.a\n"
    twice = f"{theirs}{option}".join(twice.rsplit(option, 1))
    mod.path.write_text(twice, "utf-8")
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


def _older_autosave(events, unknown):
    """An autosave of a version that didn't know the ``unknown`` keys of an option."""
    saved = json.loads(json.dumps([vars(event) for event in events]))
    for event in saved:
        for option in event["options"]:
            for key in unknown:
                option.pop(key, None)
        event["source"]["rendered"] = render_event_fields(SimpleNamespace(**event))
    return saved


# The second modifier isn't indented the way the wizard does it.
TWO_MODIFIERS = """modifier = { factor = 0 has_war = yes }
			modifier = {
			factor = 3
			}
		}
"""


@pytest.mark.parametrize("unknown", [["ai_modifiers"], ["ai_modifiers", "ai_key"], []])
def test_an_autosave_of_any_version_has_the_whole_ai_chance(mod, unknown):
    script = EVENTS.replace(
        "modifier = { factor = 0 has_war = yes } }\n", TWO_MODIFIERS
    )
    assert script != EVENTS
    mod.path.write_text(script, "utf-8")
    events = import_events(str(mod.path), str(mod.root), "english")
    mod.events[:] = restore_events(_older_autosave(events, unknown))
    _save(mod)
    assert _script(mod) == script

    saved = _older_autosave(events, unknown)
    saved[0]["options"][0]["ai_chance"] = "7"
    mod.events[:] = restore_events(saved)
    _save(mod)
    assert _script(mod) == script.replace("factor = 1 ", "factor = 7 ")
    assert mod.events[0].options[0]["ai_modifiers"] == (
        "modifier = { factor = 0 has_war = yes }\nmodifier = {\nfactor = 3\n}"
    )


def test_a_renamed_option_of_an_older_autosave_keeps_its_ai_modifiers(mod):
    saved = _older_autosave(mod.events, ["ai_modifiers"])
    saved[0]["options"][0]["name"] = "ukr.1.z"
    mod.events[:] = restore_events(saved)
    _save(mod)
    assert _script(mod) == EVENTS.replace("name = ukr.1.a", "name = ukr.1.z")


TWO_OPTIONS = """	option = {
		name = ukr.1.a
		add_stability = 0.1
		ai_chance = { factor = 1 modifier = { factor = 2 } }
	}
	option = {
		name = ukr.1.a
		add_war_support = 0.1
		ai_chance = { factor = 1 modifier = { factor = 3 } }
	}
"""


@pytest.mark.parametrize("unknown", [["ai_modifiers"], ["ai_modifiers", "ai_key"]])
@pytest.mark.parametrize("removed", [None, 0, 1])
def test_options_of_an_older_autosave_with_one_name_keep_their_own(
    mod, unknown, removed
):
    start, end = EVENTS.index("\toption = {"), EVENTS.index("}\n\ncountry_event")
    mod.path.write_text(EVENTS[:start] + TWO_OPTIONS + EVENTS[end:], "utf-8")
    events = import_events(str(mod.path), str(mod.root), "english")
    saved = _older_autosave(events, unknown)
    kept = ["2", "3"]
    if removed is not None:
        del saved[0]["options"][removed], kept[removed]
    mod.events[:] = restore_events(saved)
    options = mod.events[0].options
    assert [(option["ai_key"], option["ai_modifiers"]) for option in options] == [
        ("factor", f"modifier = {{ factor = {factor} }}") for factor in kept
    ]

    options[0]["ai_chance"] = "7"
    _save(mod)
    script = _script(mod)
    assert f"factor = 7 modifier = {{ factor = {kept[0]} }}" in script
    assert script.count("name = ukr.1.a") == len(kept)
    assert "base" not in script


def test_an_older_autosave_leaves_an_option_that_others_added(mod):
    # Such an autosave has their option in the text of the event, but not in the form.
    theirs = "\toption = { name = ukr.1.b ai_chance = { modifier = { factor = 2 } } }\n"
    picture = "\tpicture = GFX_first\n"
    saved = _older_autosave(mod.events, ["ai_modifiers"])
    source = saved[0]["source"]
    source["text"] = source["text"].replace(picture, picture + theirs)
    mod.path.write_text(EVENTS.replace(picture, picture + theirs), "utf-8")
    mod.events[:] = restore_events(saved)
    _save(mod)
    assert _script(mod) == EVENTS.replace(picture, picture + theirs)


def test_an_option_added_to_the_file_since_the_import_is_kept(mod):
    option = "\toption = { name = ukr.1.b }\n\toption = {\n\t\tname = ukr.1.a\n"
    changed = EVENTS.replace("\toption = {\n\t\tname = ukr.1.a\n", option)
    mod.path.write_text(changed, "utf-8")
    mod.events[0].options[0]["ai_chance"] = "7"
    _save(mod)
    assert _script(mod) == changed.replace("{ factor = 1 ", "{ factor = 7 ")


@pytest.mark.parametrize("effects", ["", "add_stability = 0.1"])
def test_later_saves_keep_what_others_added_to_an_event(mod, effects):
    """The form doesn't show it, whether or not the first save has an edit."""
    end = "\t}\n}\n\ncountry_event"
    theirs = "\t}\n\toption = { name = ukr.1.b }\n}\n\ncountry_event"
    mod.path.write_text(EVENTS.replace(end, theirs), "utf-8")
    option = mod.events[0].options[0]
    option["effects"] = effects
    _save(mod)
    assert "name = ukr.1.b" in _script(mod)

    option["effects"] = "add_stability = 0.2"
    _save(mod)

    mine = "\t\tadd_stability = 0.2\n\t\tai_chance = { factor = 1"
    assert mine in _script(mod)
    assert "add_stability = 0.1" not in _script(mod)
    assert theirs in _script(mod)


def test_a_new_event_is_updated_once_it_was_saved(mod):
    new = sample_event("ukr.3")
    target = mod.root / "events" / "new.txt"
    _save(mod, [*mod.events, new])
    assert _script(mod) == EVENTS
    assert target.read_text("utf-8").count("id = ukr.3") == 1

    new.picture = "GFX_third"
    new.title_text = "Third title"
    _save(mod, [*mod.events, new])
    assert target.read_text("utf-8").count("id = ukr.3") == 1
    assert "picture = GFX_third" in target.read_text("utf-8")
    texts = mod.texts.read_text("utf-8-sig")
    assert ' ukr.3.t: "Third title"\n' in texts
    assert "My Event Title" not in texts


def test_an_event_that_is_added_again_brings_its_texts(mod):
    mod.path.write_text("add_namespace = ukr\n", encoding="utf-8")
    mod.texts.write_text('l_english:\n ukr.1.t: "Their title"\n', "utf-8-sig")
    _save(mod)
    assert mod.texts.read_text("utf-8-sig").splitlines()[-1] == ' ukr.1.d: "Old text"'
    assert mod.texts.read_text("utf-8-sig").count("ukr.1.t:") == 1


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


def test_a_text_others_changed_since_the_import_is_kept(mod):
    mod.texts.write_text(TEXTS.replace("Old", "Their"), "utf-8-sig")
    mod.events[0].desc_text = "My text"
    _save(mod)
    expected = TEXTS.replace("Old title", "Their title").replace("Old text", "My text")
    assert mod.texts.read_text("utf-8-sig") == expected

    # The second save compares with what the first one wrote.
    changed = expected.replace("My text", "Their text")
    mod.texts.write_text(changed, "utf-8-sig")
    _save(mod)
    assert mod.texts.read_text("utf-8-sig") == changed


def test_a_text_is_edited_when_the_events_file_has_another_name(mod):
    mod.path.rename(mod.path.with_name("renamed.txt"))
    mod.events[0].title_text = "New title"
    _saved, warnings = _save(mod)
    assert not any("ukr.1.t" in warning for warning in warnings)
    assert mod.texts.read_text("utf-8-sig") == TEXTS.replace("Old title", "New title")
    assert [path.name for path in mod.path.parent.iterdir()] == ["renamed.txt"]


def test_a_text_can_be_edited_in_any_event_that_uses_it(mod):
    mod.path.write_text(EVENTS.replace("ukr.2.a", "ukr.1.a"), "utf-8")
    mod.texts.write_text(TEXTS + ' ukr.1.a: "OK"\n', "utf-8-sig")
    mod.events = import_events(str(mod.path), str(mod.root), "english")
    mod.events[1].options[0]["text"] = "Fine"
    for _ in range(2):  # the first event still shows the old text
        _save(mod)
        assert mod.texts.read_text("utf-8-sig") == TEXTS + ' ukr.1.a: "Fine"\n'


def test_a_renamed_option_leaves_the_text_of_its_new_key_alone(mod):
    mod.events[1].options[0].update(name="ukr.1.t", text="Mine")
    for _ in range(2):
        _saved, warnings = _save(mod)
        assert warnings == [
            "The mod has other texts for these keys, so yours were not saved: ukr.1.t"
        ]
        assert mod.texts.read_text("utf-8-sig") == TEXTS


def test_a_new_event_does_not_overwrite_text_the_mod_has(mod):
    new = copy.deepcopy(mod.events[0])
    new.eid, new.source, new.title_text = "ukr.9", None, "Default"
    new.title_key = "ukr.1.t"
    _saved, warnings = _save(mod, [new])
    assert warnings[0].endswith("not saved: ukr.1.t")
    assert '"Old title" # note' in mod.texts.read_text("utf-8-sig")


def test_the_texts_are_saved_when_the_script_can_not_be(mod):
    mod.path.write_text(EVENTS + "country_event = {\n", encoding="utf-8")
    new = EventRecord("ukr.9", title_text="Default", title_key="ukr.1.d")
    mod.events[0].title_text = "New title"
    error = "Events file: this line has an unmatched brace or quote:\ncountry_event = {"
    _saved, warnings = _save(mod, [*mod.events, new], [error])
    expected = TEXTS.replace("Old title", "New title")
    assert mod.texts.read_text("utf-8-sig") == expected
    assert warnings[0].endswith("not saved: ukr.1.d")


def test_only_the_first_keys_that_were_left_alone_are_listed(mod):
    keys = [f"ukr.9.{number}" for number in range(12)]
    mod.texts.write_text(
        "l_english:\n" + "".join(f' {key}: "Theirs"\n' for key in keys), "utf-8-sig"
    )
    new = EventRecord("ukr.9", options=[{"name": key, "text": "Mine"} for key in keys])
    _saved, warnings = _save(mod, [new])
    assert warnings[0].endswith("ukr.9.8, ukr.9.9 and 2 more")


def test_a_new_option_stays_apart_from_one_that_others_named_the_same(mod):
    picture = "\tpicture = GFX_first\n"
    theirs = "\toption = { name = ukr.1.b gold = 1 }\n"
    mod.path.write_text(EVENTS.replace(picture, picture + theirs), "utf-8")
    mod.events[0].options.append(new_option(mod.events[0]))
    mod.events[0].options[1]["effects"] = "army = 1"
    _save(mod)
    event = read_events(_script(mod), {})[0]
    assert [option["name"][-1] for option in event.options] == ["b", "a", "b"]
    assert event.options[0]["effects"] == "gold = 1"
    assert event.options[2]["effects"].endswith('executed"\narmy = 1')


def test_an_option_added_again_gets_a_new_text(mod):
    event = mod.events[0]
    for text in ("First", "Second"):
        event.options.append({**new_option(event), "text": text})
        _saved, warnings = _save(mod)
        assert not warnings
        assert mod.texts.read_text("utf-8-sig").endswith(f' ukr.1.b: "{text}"\n')
        event.options.pop()
        _save(mod)


def test_a_text_that_could_not_be_written_is_saved_the_next_time(mod, monkeypatch):
    def fail(*_args, **_kwargs):
        raise OSError("disk full")

    new = EventRecord("ukr.9", title_text="Default", title_key="ukr.1.d")
    events = [*mod.events, new]
    mod.events[0].title_text = "New title"
    with monkeypatch.context() as patch:
        patch.setattr(saves, "save_texts", fail)
        _save(mod, events, errors=["Localisation: disk full"])
    assert mod.texts.read_text("utf-8-sig") == TEXTS

    _saved, warnings = _save(mod, events)

    expected = TEXTS.replace("Old title", "New title")
    assert mod.texts.read_text("utf-8-sig") == expected
    assert warnings[0].endswith("not saved: ukr.1.d")


@pytest.mark.parametrize("is_older", [False, True])
def test_a_restored_event_saves_its_edited_texts(mod, is_older):
    mod.events[0].title_text = "New title"
    autosave = json.loads(json.dumps([vars(event) for event in mod.events]))
    if is_older:
        for event in autosave:
            del event["known_texts"]
    changed = TEXTS.replace("Old text", "Their text")
    mod.texts.write_text(changed, "utf-8-sig")

    _save(mod, restore_events(autosave))

    # An older version of the app did not keep which texts were edited.
    expected = TEXTS if is_older else changed
    assert mod.texts.read_text("utf-8-sig") == expected.replace(
        "Old title", "New title"
    )


def test_events_bring_their_texts_to_another_mod(mod):
    other = mod.root.with_name("other")
    _save(SimpleNamespace(**{**vars(mod), "root": other}))
    texts = other / "localisation" / "english" / "ukr_l_english.yml"
    assert texts.read_text("utf-8-sig") == (
        "l_english:\n\n ##########Events - ukr##########\n"
        ' ukr.1.t: "Old title"\n ukr.1.d: "Old text"\n'
    )
    assert mod.texts.read_text("utf-8-sig") == TEXTS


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
