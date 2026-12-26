"""The wizards refuse to write script that would break its file for the game."""

from functools import partial
from tkinter import filedialog, messagebox
from types import SimpleNamespace

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.mod import ModIndex
from hoi4cm.wizards import _loaded, _saves
from hoi4cm.wizards._generators import (
    build_national_spirit_output,
    generate_decision_categories_file,
    generate_decisions_file,
    render_dyn_mod_block,
    render_event_txt,
)
from hoi4cm.wizards._shared import show_save_summary
from hoi4cm.wizards.decision import files as decision_files
from hoi4cm.wizards.decision.records import new_category_record, new_decision_record
from hoi4cm.wizards.event import files as event_files
from hoi4cm.wizards.event.records import import_events, sample_event

EVENTS = """add_namespace = ukr

country_event = {
	id = ukr.1
	title = ukr.1.t # note
	desc = ukr.1.d

	option = {
		name = ukr.1.a
		ai_chance = { base = 1 modifier = { factor = 0 has_war = yes } }
	}
}
"""
IDEAS = """ideas = {
	country = {
		UKR_spirit = {
			picture = ukr
			allowed_civil_war = { always = yes }
			available = { has_war = no }
			research_bonus = { infantry = 0.1 }
			modifier = {
				stability_factor = 0.05 # small
			}
		}
	}
}
"""
MODIFIERS = """UKR_modifier = {
	enable = { has_war = no }

	remove_trigger = { has_war = yes } # gone in war
	stability_factor = 0.1
}
"""
TEXTS = 'l_english:\n ukr.1.t: "Old title"\n'

NAME = 'The 5" gun'

# What a user types into a field, and the line the error names.
BROKEN = pytest.mark.parametrize(
    ("code", "line"),
    [
        ("has_war = yes }", "has_war = yes }"),
        (
            "OR = {\n\tNOT = { has_war = yes\n\tis_free = yes\n}",
            "NOT = { has_war = yes",
        ),
        ('has_country_flag = "one', 'has_country_flag = "one'),
    ],
)


@pytest.fixture
def root(tmp_path):
    """A mod with one record of each kind."""
    for path, text in (
        ("events/ukr.txt", EVENTS),
        ("common/ideas/ukr.txt", IDEAS),
        ("common/dynamic_modifiers/ukr.txt", MODIFIERS),
        ("localisation/english/ukr_l_english.yml", TEXTS),
    ):
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8-sig" if path.endswith("yml") else "utf-8")
    return tmp_path


def _files(root):
    return {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}


def _targets(root):
    edits = SimpleNamespace(
        edit_ideas_file="",
        edit_events_file="",
        edit_loc_file="",
        edit_scripted_loc_file="",
    )
    return ModIndex(), AppConfig(), edits, str(root)


def _save_events(root, events):
    path = str(root / "events" / "ukr.txt")
    return _saves.save_events(
        *_targets(root), path, ns="ukr", events=events, render_event=render_event_txt
    )


def _save_spirit(root, sid, available, source=""):
    path = str(root / "common" / "ideas" / "ukr.txt")
    fields = {
        "mod_id": sid,
        "picture": "ukr",
        "loc_name": NAME,
        "modifiers": [{"key": "stability_factor", "value": "0.05"}],
    }
    if source:
        loaded = build_national_spirit_output(**fields, available="has_war = no")
        source = _loaded.make_source(path, IDEAS, sid, loaded, [])
        assert source
    output = build_national_spirit_output(**fields, available=available)
    shown = _loaded.apply_source(source, output, sid)
    return _saves.save_spirit(
        *_targets(root),
        path,
        sid=sid,
        slot="country",
        ideas_block=shown.split("# LOCALISATION")[0].strip(),
        loc_name=NAME,
        loc_desc="",
        source=source,
        rendered=output,
    )


def _save_modifier(root, mid, enable, source=""):
    path = str(root / "common" / "dynamic_modifiers" / "ukr.txt")
    fields = {
        "scope": "country",
        "icon": "",
        "mod_entries": [],
        "const_lines": ["stability_factor = 0.1"],
    }
    if source:
        block = render_dyn_mod_block(mid=mid, enable="has_war = no", **fields)
        source = _loaded.make_source(path, MODIFIERS, mid, block, [])
        assert source
    return _saves.save_dyn_mod(
        *_targets(root),
        mid=mid,
        name="Name",
        desc="",
        enable=enable,
        source=source,
        **fields,
    )


@BROKEN
@pytest.mark.parametrize("is_loaded", [True, False])
def test_an_event_with_an_unmatched_brace_is_not_saved(root, is_loaded, code, line):
    path = str(root / "events" / "ukr.txt")
    event = (
        import_events(path, str(root), "english")[0]
        if is_loaded
        else sample_event("ukr.9")
    )
    event.trigger_code = code
    event.title_text = "New title"
    before = _files(root)
    assert _save_events(root, [event]) == (
        [],
        [],
        [f"Events: {event.eid}: this line has an unmatched brace or quote:\n{line}"],
    )
    assert _files(root) == before


@BROKEN
@pytest.mark.parametrize("is_loaded", [True, False])
def test_a_spirit_with_an_unmatched_brace_is_not_saved(root, is_loaded, code, line):
    sid = "UKR_spirit" if is_loaded else "UKR_new"
    before = _files(root)
    assert _save_spirit(root, sid, code, source=is_loaded) == (
        [],
        [],
        [f"Ideas: {sid}: this line has an unmatched brace or quote:\n{line}"],
    )
    assert _files(root) == before


@pytest.mark.parametrize("sid", ["UKR_spirit", "UKR_new"])
def test_a_quote_in_the_name_of_a_spirit_stops_no_save(root, sid):
    saved, warnings, errors = _save_spirit(
        root, sid, "has_war = yes", source=sid == "UKR_spirit"
    )
    assert len(saved) == 2
    assert not [*warnings, *errors]


@BROKEN
@pytest.mark.parametrize("is_loaded", [True, False])
def test_a_modifier_with_an_unmatched_brace_is_not_saved(root, is_loaded, code, line):
    mid = "UKR_modifier" if is_loaded else "UKR_new"
    before = _files(root)
    assert _save_modifier(root, mid, code, source=is_loaded) == (
        [],
        [f"{mid}: this line has an unmatched brace or quote:\n{line}"],
    )
    assert _files(root) == before


def test_every_record_with_a_problem_is_named(root):
    events = [sample_event(eid) for eid in ("ukr.7", "", "ukr 8", "ukr.9", "")]
    events[0].immediate = "add_stability = 0.1 }"
    events[3].options[0]["effects"] = "if = {"
    _saved, _warnings, errors = _save_events(root, events)
    assert errors == [
        "Events: ukr.7: this line has an unmatched brace or quote:\n"
        "add_stability = 0.1 }\n"
        "An entry has no ID. Give it one, or delete it.\n"
        'ukr 8: an ID cannot have a space or any of {}="#<>.\n'
        "ukr.9: this line has an unmatched brace or quote:\nif = {"
    ]


@pytest.mark.parametrize("character", ' {}="#<>\t')
def test_an_id_the_game_can_not_read_is_refused(character):
    with pytest.raises(ValueError, match="an ID cannot have a space"):
        _saves.check_records([(f"UKR{character}one", "")])


def test_ids_can_have_other_characters_and_spaces_around_them():
    _saves.check_records([(eid, "a = { }") for eid in ("ukr.1", "UKR_a-1", " Ünï'x ")])


def test_an_id_a_file_name_can_not_have_stays_in_the_script(root):
    results, errors = _save_modifier(root, "UKR_été", "has_war = yes")
    assert not errors
    script = root / "common" / "dynamic_modifiers" / "UKR__t_.txt"
    assert script.read_text("utf-8").startswith("UKR_été = {")
    texts = root / "localisation" / "english" / "UKR__t__l_english.yml"
    assert ' UKR_été: "Name"\n' in texts.read_text("utf-8-sig")
    assert "UKR__t__focus_snippet.txt" in str(results)


@pytest.mark.parametrize("is_broken", [True, False])
def test_broken_script_is_not_exported(tmp_path, monkeypatch, is_broken):
    target = tmp_path / "export.txt"
    errors = []
    for module in (event_files, decision_files):
        monkeypatch.setattr(
            module, "report_error", lambda text, *_args, **_kw: errors.append(text)
        )
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(target))
    code = "has_war = yes" + " }" * is_broken

    event = sample_event("ukr.1")
    category = new_category_record()
    decision = new_decision_record(category["uid"])
    records = [category], [decision]

    def read_form():
        event.trigger_code = category["visible"] = decision["available"] = code

    wizard = SimpleNamespace(
        app=None,
        win=None,
        form=SimpleNamespace(save=read_form),
        show_status=lambda _text: None,
        events=[event],
        cats=[category],
        decs=[decision],
        code=SimpleNamespace(
            gen_decisions_file=partial(generate_decisions_file, *records),
            gen_categories_file=partial(generate_decision_categories_file, *records),
        ),
    )
    for actions in (
        event_files.EventFileActions(wizard),
        decision_files.DecisionFileActions(wizard),
    ):
        event.trigger_code = category["visible"] = decision["available"] = ""
        actions._export_txt()
        assert target.is_file() != is_broken
        target.unlink(missing_ok=True)
    line = "this line has an unmatched brace or quote:\nhas_war = yes }"
    expected = [
        f"ukr.1: {line}",
        f"TAG_my_category: {line}\nTAG_my_decision: {line}",
    ]
    assert errors == expected * is_broken


@pytest.mark.parametrize(
    ("saved", "errors", "expected"),
    [
        (["a.txt"], [], ("info", "Saved to Mod", "Saved:\na.txt")),
        (["a"], ["b"], ("info", "Saved to Mod", "Saved:\na\n\nErrors:\nb")),
        ([], ["b"], ("error", "Save Error", "Errors:\nb")),
        ([], [], ("info", "Saved to Mod", "Nothing to save.")),
    ],
)
def test_a_save_that_wrote_nothing_is_shown_as_an_error(
    monkeypatch, saved, errors, expected
):
    shown = []
    for kind in ("info", "error"):
        monkeypatch.setattr(
            messagebox,
            f"show{kind}",
            lambda title, text, kind=kind, **_kw: shown.append((kind, title, text)),
        )
    show_save_summary(None, saved, [], errors)
    assert shown == [expected]
