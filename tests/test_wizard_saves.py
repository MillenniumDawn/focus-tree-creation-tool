"""Wizard writes to mod files: existing content, encoding and newlines survive."""

import json
import os
from functools import partial
from types import SimpleNamespace

import pytest

import hoi4cm.core.logger as logmod
import hoi4cm.wizards._loaded as loaded
import hoi4cm.wizards._saves as saves
from hoi4cm.core import paths as paths_module
from hoi4cm.core.app_config import AppConfig
from hoi4cm.mod import localisation
from hoi4cm.mod.index import ModIndex, ScanSettings
from hoi4cm.script.ideas import iter_idea_blocks
from hoi4cm.script.syntax import parse_script
from hoi4cm.wizards._generators import name_and_desc, render_event_txt
from hoi4cm.wizards._loaded import make_source
from hoi4cm.wizards._texts import TextChanges
from hoi4cm.wizards.event.records import EventRecord, tie_event

BOM = bytes((0xEF, 0xBB, 0xBF))
SID = "TAG_my_spirit"
SPIRIT_BLOCK = (
    f"ideas = {{\n\tcountry = {{\n\t\t{SID} = {{\n\t\t\tname = {SID}\n\t\t}}\n\t}}\n}}"
)
MID = "TAG_my_dynamic_modifier"
MOD_ENTRIES = [
    ("stability_factor", "TAG_stability_var", "stability_factor_tt"),
    ("political_power_gain", "TAG_power_var", ""),
]


@pytest.fixture
def mod():
    return SimpleNamespace(
        index=ModIndex(),
        config=AppConfig(),
        edit_ideas_file="",
        edit_events_file="",
        edit_loc_file="",
        edit_scripted_loc_file="",
    )


@pytest.fixture
def error_buffer(monkeypatch):
    monkeypatch.setattr(logmod, "_error_callback", None)
    logmod.clear_errors()
    yield logmod.get_error_entries()
    logmod.clear_errors()


def _spirit_files(tmp_path, mod, ideas: bytes, loc: bytes):
    root = tmp_path / "mod"
    ideas_path = root / "common" / "ideas" / "existing.txt"
    loc_path = root / "localisation" / "english" / "existing_l_english.yml"
    ideas_path.parent.mkdir(parents=True)
    loc_path.parent.mkdir(parents=True)
    ideas_path.write_bytes(ideas)
    loc_path.write_bytes(loc)
    mod.edit_ideas_file = str(ideas_path)
    mod.edit_loc_file = str(loc_path)
    return root, ideas_path, loc_path


def _save_spirit(
    mod, root, ideas_path, name="My National Spirit", desc="A desc.", **options
):
    return saves.save_spirit(
        mod.index,
        mod.config,
        mod,
        str(root),
        str(ideas_path),
        sid=SID,
        slot="country",
        rendered=SPIRIT_BLOCK,
        loc_name=name,
        loc_desc=desc,
        **options,
    )


# ── national spirit ──────────────────────────────────────────────────


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_spirit_save_preserves_existing_blocks_and_localisation(tmp_path, mod, newline):
    ideas_before = (
        (
            "# Keep this header\n"
            "ideas = {\n\tcountry = {\n\t\tOTHER_spirit = {\n"
            '\t\t\tcustom_field = "keep } # literal"\n'
            "\t\t\tmodifier = { stability_factor = 0.2 }\n\t\t}\n"
            "\t}\n\thidden = {\n\t\tOTHER_hidden = { cost = 10 }\n\t}\n}\n"
            "# Keep this footer\n"
        )
        .replace("\n", newline)
        .encode("utf-8-sig")
    )
    loc_before = (
        (
            "l_english:\n # Keep this comment\n"
            ' OTHER_spirit:0 "Existing spirit"\n'
            ' OTHER_spirit_desc:0 "Existing description"\n'
        )
        .replace("\n", newline)
        .encode("utf-8-sig")
    )
    root, ideas_path, loc_path = _spirit_files(tmp_path, mod, ideas_before, loc_before)

    saved, warnings, errs = _save_spirit(
        mod, root, ideas_path, name='New "quoted" spirit'
    )

    ideas_after = ideas_path.read_bytes()
    loc_after = loc_path.read_bytes()
    slot_close = ("\t}" + newline + "\thidden").encode("utf-8")
    prefix, tail = ideas_before.split(slot_close, 1)
    assert ideas_after.startswith(prefix)
    assert ideas_after.endswith(slot_close + tail)
    assert ideas_after.count(f"{SID} = {{".encode()) == 1
    assert ideas_after.count(BOM) == 1
    expected_loc = (
        (f' {SID}: "New \\"quoted\\" spirit"\n {SID}_desc: "A desc."\n')
        .replace("\n", newline)
        .encode("utf-8")
    )
    assert loc_after == loc_before + expected_loc
    assert len(saved) == 2
    assert not warnings
    assert not errs

    saved, warnings, errs = _save_spirit(
        mod, root, ideas_path, name='New "quoted" spirit'
    )

    assert ideas_path.read_bytes() == ideas_after
    assert loc_path.read_bytes() == loc_after
    assert not saved
    assert not warnings
    assert len(errs) == 1
    assert "Browse Existing" in errs[0]


def test_spirit_new_files_are_created_under_the_mod_root(tmp_path, mod):
    root = tmp_path / "mod"
    ideas_path = root / "common" / "ideas" / f"{SID}.txt"

    saved, warnings, errs = _save_spirit(mod, root, ideas_path)

    assert ideas_path.read_text(encoding="utf-8") == f"{SPIRIT_BLOCK}\n"
    loc_path = root / "localisation" / "english" / mod.config.loc_target.filename(SID)
    assert loc_path.read_bytes().startswith(BOM)
    assert f' {SID}: "My National Spirit"' in loc_path.read_text(encoding="utf-8-sig")
    assert len(saved) == 2
    assert not warnings
    assert not errs


@pytest.mark.parametrize(
    ("title", "description"),
    [
        ("Raw title", "Raw description"),
        ('A "quoted" name', 'A "quoted" description\\path\n§YColored§!'),
    ],
)
def test_spirit_localisation_values_round_trip(tmp_path, mod, title, description):
    loc_before = 'l_english:\n OTHER_spirit:0 "Existing spirit"\n'
    root, ideas_path, loc_path = _spirit_files(
        tmp_path,
        mod,
        b"ideas = {\n\tcountry = {\n\t}\n}\n",
        loc_before.encode("utf-8-sig"),
    )

    _save_spirit(mod, root, ideas_path, name=title, desc=description)

    localisation = loc_path.read_text(encoding="utf-8-sig")
    assert localisation.startswith(loc_before)
    values = {
        key: json.loads(value)
        for line in localisation.splitlines()[2:]
        for key, value in [line.strip().split(": ", 1)]
    }
    assert values == {SID: title, f"{SID}_desc": description}


def test_existing_spirit_id_is_skipped_without_changing_files(tmp_path, mod):
    ideas = (
        f"ideas = {{\n\tcountry = {{\n\t\t{SID} = {{\n"
        f"\t\t\tname = {SID}\n\t\t}}\n\t}}\n}}\n"
    ).encode()
    loc = (
        f'l_english:\n {SID}: "Existing spirit"\n {SID}_desc: "Existing description"\n'
    ).encode()
    root, ideas_path, loc_path = _spirit_files(tmp_path, mod, ideas, loc)

    saved, warnings, errs = _save_spirit(mod, root, ideas_path)

    assert ideas_path.read_bytes() == ideas
    assert loc_path.read_bytes() == loc
    assert not saved
    assert not warnings
    assert errs == [
        f"Ideas: common/ideas/existing.txt already has {SID}, so yours was not saved. "
        "Open it with Browse Existing to change it, or give yours another ID."
    ]


@pytest.mark.parametrize("folder", ["common/ideas", "localisation/english"])
def test_spirit_save_reports_a_folder_it_cannot_make(tmp_path, mod, folder):
    in_the_way = tmp_path / folder
    in_the_way.parent.mkdir()
    in_the_way.write_text("a file", encoding="utf-8")
    ideas_path = tmp_path / "common" / "ideas" / f"{SID}.txt"

    saved, _warnings, errs = _save_spirit(mod, tmp_path, ideas_path)

    assert len(saved) == len(errs) == 1
    assert str(in_the_way) in errs[0]
    assert in_the_way.read_text(encoding="utf-8") == "a file"


def test_spirit_save_reports_a_selected_file_that_is_gone(tmp_path, mod):
    root = tmp_path / "mod"
    mod.edit_ideas_file = str(root / "common" / "ideas" / "gone.txt")
    mod.edit_loc_file = str(root / "localisation" / "english" / "gone_l_english.yml")

    saved, _warnings, errs = _save_spirit(mod, root, mod.edit_ideas_file)

    assert not saved
    assert errs == [
        "Ideas: selected ideas file no longer exists",
        "Localisation: selected localisation file no longer exists",
    ]
    assert not os.path.exists(mod.edit_ideas_file)
    assert not os.path.exists(mod.edit_loc_file)


def test_spirit_appends_the_whole_block_when_the_slot_is_missing(tmp_path, mod):
    ideas_before = b"ideas = {\n\thidden = {\n\t}\n}\n"
    root, ideas_path, _loc_path = _spirit_files(
        tmp_path, mod, ideas_before, b"l_english:\n"
    )

    _saved, _warnings, errs = _save_spirit(mod, root, ideas_path)

    assert not errs
    assert ideas_path.read_bytes() == (
        ideas_before + b"\n\n" + SPIRIT_BLOCK.encode() + b"\n"
    )


def test_spirit_in_a_missing_slot_stays_listed_after_notification_and_rescan(
    tmp_path, mod
):
    root, ideas_path, _loc_path = _spirit_files(
        tmp_path,
        mod,
        b"ideas = {\n\tcountry = {\n\t\tOTHER_spirit = { cost = 10 }\n\t}\n}\n",
        b"l_english:\n",
    )
    scan = ScanSettings(use_cache=False)
    mod.index.scan(str(root), scan)
    assert mod.index.idea_ids == ["OTHER_spirit"]
    hidden_block = SPIRIT_BLOCK.replace("country", "hidden")

    _saved, _warnings, errs = saves.save_spirit(
        mod.index,
        mod.config,
        mod,
        str(root),
        str(ideas_path),
        sid=SID,
        slot="hidden",
        rendered=hidden_block,
        loc_name="Hidden",
        loc_desc="A desc.",
    )

    assert not errs
    parsed = parse_script(ideas_path.read_text(encoding="utf-8"))
    assert isinstance(parsed["ideas"], list)
    assert mod.index.idea_ids == ["OTHER_spirit", SID]
    # The browser lists what this call gives.
    assert list(iter_idea_blocks(parsed)) == [
        ("country", "OTHER_spirit", {"cost": "10"}),
        ("hidden", SID, {"name": SID}),
    ]
    mod.index.scan(str(root), scan)
    fresh = ModIndex()
    fresh.scan(str(root), scan)
    assert mod.index.idea_ids == fresh.idea_ids == ["OTHER_spirit", SID]


def test_spirit_save_reports_unreadable_files_and_leaves_them(
    tmp_path, mod, monkeypatch
):
    ideas_before = b"\xff\xfeideas bytes\n"
    loc_before = b"\xff\xfeloc bytes\n"
    root, ideas_path, loc_path = _spirit_files(tmp_path, mod, ideas_before, loc_before)
    _unreadable(monkeypatch, ideas_path, loc_path)

    saved, _warnings, errs = _save_spirit(mod, root, ideas_path)

    assert not saved
    assert errs == [
        "Ideas: ideas file could not be read",
        "Localisation: localisation file could not be read",
    ]
    assert ideas_path.read_bytes() == ideas_before
    assert loc_path.read_bytes() == loc_before


def test_scripted_localisation_names_are_appended_once(tmp_path, mod):
    root, ideas_path, _loc_path = _spirit_files(
        tmp_path, mod, b"ideas = {\n\tcountry = {\n\t}\n}\n", b"l_english:\n"
    )
    sloc_path = root / "common" / "scripted_localisation" / "names.txt"
    sloc_path.parent.mkdir(parents=True)
    sloc_before = "defined_text = {\n\tname = GET_other\n}\n"
    sloc_path.write_text(sloc_before, encoding="utf-8")
    mod.edit_scripted_loc_file = str(sloc_path)

    _saved, _warnings, errs = _save_spirit(mod, root, ideas_path)

    after = sloc_path.read_text(encoding="utf-8")
    assert not errs
    assert after.startswith(sloc_before)
    assert after.count(f"name = GET_{SID}_name") == 1
    assert after.count(f"name = GET_{SID}_desc") == 1

    _save_spirit(mod, root, ideas_path)

    assert sloc_path.read_text(encoding="utf-8") == after


def test_a_spirit_saves_its_texts_under_its_name_key(tmp_path, mod):
    root, ideas_path, loc_path = _spirit_files(
        tmp_path, mod, b"ideas = {\n\tcountry = {\n\t}\n}\n", b"l_english:\n"
    )
    sloc_path = root / "common" / "scripted_localisation" / "names.txt"
    sloc_path.parent.mkdir(parents=True)
    sloc_path.write_bytes(b"")
    mod.edit_scripted_loc_file = str(sloc_path)
    sources: list[str] = []

    _saved, warnings, errs = _save_spirit(
        mod, root, ideas_path, name_key="TAG_shared", on_saved=sources.append
    )

    assert not warnings and not errs
    assert loc_path.read_text("utf-8") == (
        'l_english:\n TAG_shared: "My National Spirit"\n TAG_shared_desc: "A desc."\n'
    )
    scripted = sloc_path.read_text("utf-8")
    assert f"name = GET_{SID}_name" in scripted
    assert "localization_key = TAG_shared\n" in scripted
    assert "localization_key = TAG_shared_desc\n" in scripted

    # Without a description there is no text for it to show.
    sloc_path.write_bytes(b"")
    _save_spirit(mod, root, ideas_path, desc="", name_key="TAG_shared")
    assert f"GET_{SID}_desc" not in sloc_path.read_text("utf-8")

    # The next save knows these texts, so an edit replaces the line.
    _save_spirit(
        mod, root, ideas_path, "New name", name_key="TAG_shared", source=sources[-1]
    )
    assert loc_path.read_text("utf-8") == (
        'l_english:\n TAG_shared: "New name"\n TAG_shared_desc: "A desc."\n'
    )


def test_a_spirit_from_the_mod_keeps_the_texts_of_its_other_keys(tmp_path, mod):
    ideas = f"ideas = {{\n\tcountry = {{\n\t\t{SID} = {{\n\t\t}}\n\t}}\n}}\n"
    texts = 'l_english:\n TAG_shared: "Reform"\n TAG_shared_desc: "Text"\n'
    root, ideas_path, loc_path = _spirit_files(
        tmp_path, mod, ideas.encode(), texts.encode()
    )

    def save(name, desc, name_key, known_key, known_name="", known_desc=""):
        known = name_and_desc(known_key, known_name, known_desc)
        source = make_source(str(ideas_path), ideas, SID, SPIRIT_BLOCK, known)
        return _save_spirit(
            mod, root, ideas_path, name, desc, name_key=name_key, source=source
        )

    # An autosave of an older version knows the texts of the ID, which has none.
    save("", "", "TAG_shared", SID)
    assert loc_path.read_text("utf-8") == texts

    # Text that was typed there is no edit of the other key. The save says so.
    _saved, warnings, _errs = save("Typed", "", "TAG_shared", SID)
    assert loc_path.read_text("utf-8") == texts
    assert "TAG_shared" in " ".join(warnings)

    # A new key gets the texts, and the ones of the old key stay.
    save("Reform", "Text", "TAG_own", "TAG_shared", "Reform", "Text")
    texts += ' TAG_own: "Reform"\n TAG_own_desc: "Text"\n'
    assert loc_path.read_text("utf-8") == texts

    # Without a selected file they go to the one that is named after the spirit.
    mod.edit_loc_file = ""
    save("Reform", "Text", "TAG_new", "TAG_shared", "Reform", "Text")
    assert loc_path.read_text("utf-8") == texts
    own = root / "localisation" / "english" / f"{SID}_l_english.yml"
    assert ' TAG_new: "Reform"\n TAG_new_desc: "Text"\n' in own.read_text("utf-8-sig")


# ── events ───────────────────────────────────────────────────────────


def _event_files(tmp_path, mod, events: bytes, loc: bytes):
    root = tmp_path / "mod"
    event_path = root / "events" / "my_namespace.txt"
    loc_path = root / "localisation" / "english" / "my_namespace_l_english.yml"
    event_path.parent.mkdir(parents=True)
    loc_path.parent.mkdir(parents=True)
    event_path.write_bytes(events)
    loc_path.write_bytes(loc)
    mod.edit_events_file = str(event_path)
    mod.edit_loc_file = str(loc_path)
    return root, event_path, loc_path


def _save_event(mod, root, event_path, eid="my_namespace.1"):
    event = EventRecord(
        eid,
        title_text="Title",
        desc_text="Description",
        options=[{"name": f"{eid}.a", "text": "OK"}],
    )
    return saves.save_events(
        mod.index,
        mod.config,
        mod,
        str(root),
        str(event_path),
        ns="my_namespace",
        events=[event],
        render_event=lambda ev: f"country_event = {{\n\tid = {ev.eid}\n}}",
    )


def test_event_save_uses_custom_scripted_loc_keys(tmp_path, mod):
    root, event_path, loc_path = _event_files(
        tmp_path, mod, b"add_namespace = my_namespace\n", b"l_english:\n"
    )
    sloc_path = root / "common" / "scripted_localisation" / "events.txt"
    sloc_path.parent.mkdir(parents=True)
    sloc_path.write_text("", encoding="utf-8")
    mod.edit_scripted_loc_file = str(sloc_path)
    events = [
        EventRecord(
            f"my_namespace.{i}",
            title_key=title_key,
            desc_key=desc_key,
            title_text="Event title",
            desc_text="Event description",
        )
        for i, title_key, desc_key in ((1, "custom_title", "custom desc"), (2, "", ""))
    ]

    def save():
        _saved, _warnings, errors = saves.save_events(
            mod.index,
            mod.config,
            mod,
            str(root),
            str(event_path),
            ns="my_namespace",
            events=events,
            render_event=render_event_txt,
            on_saved=tie_event,
        )
        assert not errors

    save()
    script = event_path.read_text(encoding="utf-8")
    loc = loc_path.read_text(encoding="utf-8-sig")
    sloc = sloc_path.read_text(encoding="utf-8")
    assert "title = custom_title" in script
    assert 'desc = "custom desc"' in script
    assert "title = my_namespace.2.t" in script
    assert "desc = my_namespace.2.d" in script
    for key in ("custom_title", "custom desc", "my_namespace.2.t", "my_namespace.2.d"):
        assert f" {key}:" in loc
    assert 'localization_key = "custom desc"' in sloc
    for key in ("custom_title", "my_namespace.2.t", "my_namespace.2.d"):
        assert f"localization_key = {key}" in sloc
    assert "localization_key = my_namespace.1." not in sloc

    save()
    assert event_path.read_text(encoding="utf-8") == script
    assert loc_path.read_text(encoding="utf-8-sig") == loc
    assert sloc_path.read_text(encoding="utf-8") == sloc


def test_existing_event_id_is_skipped_without_changing_files(tmp_path, mod):
    events = (
        b"add_namespace = my_namespace\n\ncountry_event = {\n\tid = my_namespace.1\n}\n"
    )
    loc = (
        b"l_english:\n"
        b' my_namespace.1.t: "Existing title"\n'
        b' my_namespace.1.d: "Existing description"\n'
        b' my_namespace.1.a: "Existing option"\n'
    )
    root, event_path, loc_path = _event_files(tmp_path, mod, events, loc)

    saved, warnings, errs = _save_event(mod, root, event_path)

    assert event_path.read_bytes() == events
    assert loc_path.read_bytes() == loc
    assert not saved
    assert not warnings
    assert errs == [
        "Events: the mod already has these IDs, so yours were not saved. Import the "
        "file to change an event there, or give yours another ID.\n"
        "events/my_namespace.txt: my_namespace.1"
    ]


def test_event_append_keeps_existing_bytes_and_one_bom(tmp_path, mod):
    events = (
        "add_namespace = my_namespace\n\ncountry_event = {\n\tid = my_namespace.99\n}\n"
    ).encode("utf-8-sig")
    loc = b"l_english:\n"
    root, event_path, loc_path = _event_files(tmp_path, mod, events, loc)

    saved, _warnings, errs = _save_event(mod, root, event_path)

    after = event_path.read_bytes()
    assert after.startswith(events)
    assert after.count(BOM) == 1
    assert "id = my_namespace.1\n" in after.decode("utf-8-sig")
    loc_after = loc_path.read_bytes()
    assert loc_after.startswith(loc)
    assert b' my_namespace.1.t: "Title"' in loc_after
    assert len(saved) == 2
    assert not errs


def test_new_event_file_starts_with_its_namespace(tmp_path, mod):
    root = tmp_path / "mod"
    event_path = root / "events" / "my_namespace.txt"

    saved, warnings, errs = _save_event(mod, root, event_path)

    assert not warnings
    assert not errs
    assert len(saved) == 2
    assert event_path.read_text(encoding="utf-8").startswith(
        "add_namespace = my_namespace\n\n\ncountry_event = {\n\tid = my_namespace.1\n"
    )
    loc_path = (
        root
        / "localisation"
        / mod.config.loc_target.dirname()
        / mod.config.loc_target.filename("my_namespace")
    )
    loc = loc_path.read_bytes()
    assert loc.startswith(BOM)
    assert b"##########Events - my_namespace##########" in loc


def test_event_save_reports_a_selected_file_that_is_gone(tmp_path, mod):
    root = tmp_path / "mod"
    mod.edit_events_file = str(root / "events" / "gone.txt")
    mod.edit_loc_file = str(root / "localisation" / "english" / "gone_l_english.yml")

    saved, _warnings, errs = _save_event(mod, root, mod.edit_events_file)

    assert not saved
    assert errs == [
        "Events file: selected events file no longer exists",
        "Localisation: selected localisation file no longer exists",
    ]
    assert not os.path.exists(mod.edit_events_file)
    assert not os.path.exists(mod.edit_loc_file)


def test_event_render_failure_is_reported_and_leaves_the_files(tmp_path, mod):
    events, texts = b"add_namespace = my_namespace\n", b"l_english:\n"
    root, event_path, loc_path = _event_files(tmp_path, mod, events, texts)

    def broken(_event):
        raise ValueError("cannot render")

    _saved, _warnings, errs = saves.save_events(
        mod.index,
        mod.config,
        mod,
        str(root),
        str(event_path),
        ns="my_namespace",
        events=[EventRecord("my_namespace.1", title_text="Title")],
        render_event=broken,
    )

    assert (event_path.read_bytes(), loc_path.read_bytes()) == (events, texts)
    assert errs == ["Events: cannot render"]


def _save_batch(mod, root, event_path, eids):
    return saves.save_events(
        mod.index,
        mod.config,
        mod,
        str(root),
        str(event_path),
        ns="alpha",
        events=[EventRecord(eid) for eid in eids],
        render_event=lambda ev: f"country_event = {{\n\tid = {ev.eid}\n}}",
    )


def _namespace_lines(text):
    return [ln for ln in text.splitlines() if ln.startswith("add_namespace")]


@pytest.mark.parametrize(
    ("existing", "expected_added"),
    [
        (None, ["alpha", "beta"]),
        (b"add_namespace = alpha\r\n", ["beta"]),
        (b'add_namespace = alpha\r\nadd_namespace = "beta"\r\n', []),
    ],
)
def test_event_save_declares_every_namespace_once(
    tmp_path, mod, existing, expected_added
):
    root = tmp_path / "mod"
    event_path = root / "events" / "alpha.txt"
    if existing is not None:
        event_path.parent.mkdir(parents=True)
        event_path.write_bytes(existing)
    eids = ["alpha.1", "beta.1", "alpha.2"]

    _saved, _warnings, errs = _save_batch(mod, root, event_path, eids)

    assert not errs
    after = event_path.read_bytes()
    if existing is not None:
        assert after.startswith(existing)
        assert b"\n" not in after.replace(b"\r\n", b"")
    added = after[len(existing or b"") :].decode("utf-8")
    assert _namespace_lines(added) == [f"add_namespace = {n}" for n in expected_added]
    first_event = added.find("country_event")
    assert all(added.find(f"= {n}") < first_event for n in expected_added)
    declared = saves._declared_namespaces(after.decode("utf-8"))
    assert declared == {"alpha", "beta"}


@pytest.mark.parametrize("existing_target", [False, True])
def test_duplicate_ids_in_one_batch_write_nothing(tmp_path, mod, existing_target):
    root = tmp_path / "mod"
    event_path = root / "events" / "my_namespace.txt"
    loc_path = root / "localisation" / "english" / "my_namespace_l_english.yml"
    sloc_path = root / "common" / "scripted_localisation" / "events.txt"
    sloc_path.parent.mkdir(parents=True)
    sloc_path.write_bytes(b"defined_text = {\n\tname = GET_other\n}\n")
    mod.edit_scripted_loc_file = str(sloc_path)
    if existing_target:
        _event_files(
            tmp_path,
            mod,
            b"add_namespace = my_namespace\n\n"
            b"country_event = {\n\tid = my_namespace.9\n}\n",
            b"l_english:\n",
        )
    before = {
        path: path.read_bytes() if path.exists() else None
        for path in (event_path, loc_path, sloc_path)
    }

    saved, _warnings, errs = saves.save_events(
        mod.index,
        mod.config,
        mod,
        str(root),
        str(event_path),
        ns="my_namespace",
        events=[
            EventRecord(eid, title_text="Title")
            for eid in ("my_namespace.1", "my_namespace.2", "my_namespace.1")
        ],
        render_event=lambda ev: f"country_event = {{\n\tid = {ev.eid}\n}}",
    )

    assert not saved
    assert errs == ["Events: duplicate IDs in this batch: my_namespace.1"]
    for path, content in before.items():
        assert (path.read_bytes() if path.exists() else None) == content


# ── dynamic modifiers ────────────────────────────────────────────────


def _save_dyn_mod(mod, root, icon="", mod_entries=MOD_ENTRIES, source=""):
    return saves.save_dyn_mod(
        mod.index,
        mod.config,
        mod,
        str(root),
        mid=MID,
        icon=icon,
        name="My Dynamic Modifier",
        desc="Scaling bonuses.",
        scope="country",
        enable="",
        mod_entries=mod_entries,
        const_lines=[],
        source=source,
    )


def _dm_path(root):
    return root / "common" / "dynamic_modifiers" / f"{MID}.txt"


def _dm_loc_rel(mod):
    target = mod.config.loc_target
    return os.path.join("localisation", target.dirname(), target.filename(MID))


def _unreadable(monkeypatch, *paths):
    unread = {os.path.abspath(str(path)) for path in paths}
    original = saves.read_file_with_encoding

    def stub(path, *args, **kwargs):
        if os.path.abspath(str(path)) in unread:
            return None, None
        return original(path, *args, **kwargs)

    for module in (saves, paths_module, localisation):
        monkeypatch.setattr(module, "read_file_with_encoding", stub)


def test_dyn_mod_save_creates_every_file(tmp_path, mod):
    results, errors = _save_dyn_mod(mod, tmp_path, icon="my_icon")

    assert not errors
    assert f"{MID} = {{" in _dm_path(tmp_path).read_text(encoding="utf-8")
    loc = (tmp_path / _dm_loc_rel(mod)).read_bytes()
    assert loc.startswith(BOM)
    assert f' {MID}: "My Dynamic Modifier"'.encode() in loc
    assert b' stability_factor_tt: "Stability Factor"' in loc
    (gfx,) = (tmp_path / "interface").iterdir()
    assert gfx.name == f"{tmp_path.name}_idea_icons.gfx"
    assert "GFX_idea_my_icon" in gfx.read_text(encoding="utf-8")
    assert [action for _rel, action, _note in results] == [
        "created",
        "texts",
        "created",
        "created",
    ]
    assert results[1][0] == f"{_dm_loc_rel(mod)}  (+4 keys)"


def test_dyn_mod_save_writes_each_tooltip_once(tmp_path, mod):
    general = "modifies_dynamic_modifier_tt"
    entries = [
        ("stability_factor", "TAG_a", "shared_tt"),
        ("war_support_factor", "TAG_b", "shared_tt"),
        ("political_power_gain", "TAG_c", general),
    ]
    _save_dyn_mod(mod, tmp_path, mod_entries=entries)
    loc = (tmp_path / _dm_loc_rel(mod)).read_text(encoding="utf-8-sig")
    assert loc.count("shared_tt:") == loc.count(f"{general}:") == 1
    assert ' shared_tt: "Stability Factor"\n' in loc
    assert f' {general}: "Modifies $MODIFIER$"\n' in loc


@pytest.mark.parametrize("selected", [False, True])
def test_dyn_mod_save_adds_no_key_that_is_defined_already(tmp_path, mod, selected):
    # A file selected by hand can be outside the folders the mod reads.
    folder = tmp_path if selected else tmp_path / "localisation" / "english"
    folder.mkdir(parents=True, exist_ok=True)
    defined = folder / "texts_l_english.yml"
    defined.write_text(
        f'l_english:\n {MID}: "Mine"\n stability_factor_tt: "Stable"\n', "utf-8-sig"
    )
    target = defined if selected else tmp_path / _dm_loc_rel(mod)
    if selected:
        mod.edit_loc_file = str(defined)

    _save_dyn_mod(mod, tmp_path)

    loc = target.read_text("utf-8-sig")
    assert "Scaling bonuses." in loc
    assert "My Dynamic Modifier" not in loc
    assert "Stability Factor" not in loc


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_dyn_mod_save_replaces_only_its_own_block(tmp_path, mod, newline):
    _save_dyn_mod(mod, tmp_path)
    target = _dm_path(tmp_path)
    block = target.read_text(encoding="utf-8")
    before = (
        "# header\nOTHER_modifier = {\n\ticon = GFX_other\n}\n" + block + "# footer\n"
    ).replace("\n", newline)
    target.write_bytes(before.encode("utf-8-sig"))
    source = loaded.make_source(str(target), block, MID, block, [])

    results, errors = _save_dyn_mod(mod, tmp_path, icon="GFX_new", source=source)

    after = target.read_bytes()
    assert not errors
    assert results[0][1] == "updated"
    assert after.count(BOM) == 1
    text = after.decode("utf-8-sig")
    head = f"# header{newline}OTHER_modifier = {{{newline}\ticon = GFX_other{newline}}}"
    assert text.startswith(head)
    assert text.endswith(f"}}{newline}# footer{newline}")
    assert text.count("icon = GFX_new") == text.count(f"{MID} = {{") == 1
    assert "\n" not in text.replace(newline, "")


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_dyn_mod_save_adds_a_new_one_to_the_file_with_its_name(tmp_path, mod, newline):
    target = _dm_path(tmp_path)
    target.parent.mkdir(parents=True)
    before = f"# {MID} = {{ }}\nOTHER_modifier = {{\n}}\n".replace("\n", newline)
    target.write_bytes(before.encode("utf-8-sig"))

    results, errors = _save_dyn_mod(mod, tmp_path)

    assert not errors
    assert results[0][1] == "appended"
    text = target.read_bytes().decode("utf-8-sig")
    assert text.startswith(f"{before}{newline}{newline}{MID} = {{{newline}")
    assert "\n" not in text.replace(newline, "")


def test_dyn_mod_save_skips_an_unreadable_modifier_file(
    tmp_path, mod, monkeypatch, error_buffer
):
    target = _dm_path(tmp_path)
    target.parent.mkdir(parents=True)
    original = b"\xff\xfeexisting modifier bytes\n"
    target.write_bytes(original)
    _unreadable(monkeypatch, target)

    results, errors = _save_dyn_mod(mod, tmp_path)

    rel = str(target.relative_to(tmp_path))
    assert target.read_bytes() == original
    assert errors == [f"Could not read existing file: {rel}"]
    assert any(rel in message for _, message in error_buffer)
    assert rel not in [result[0] for result in results]


@pytest.mark.parametrize("texts_exist_elsewhere", [False, True])
def test_dyn_mod_save_skips_an_unreadable_localisation_file(
    tmp_path, mod, monkeypatch, texts_exist_elsewhere
):
    target = tmp_path / _dm_loc_rel(mod)
    target.parent.mkdir(parents=True)
    original = b"l_english:\n existing loc bytes\n"
    target.write_bytes(original)
    _unreadable(monkeypatch, target)
    if texts_exist_elsewhere:
        (target.parent / "existing_keys_l_english.yml").write_text(
            "l_english:\n"
            f' {MID}: "My Dynamic Modifier"\n'
            f' {MID}_desc: "Scaling bonuses."\n'
            ' modifies_dynamic_modifier_tt: "Modifies $MODIFIER$"\n'
            ' stability_factor_tt: "Stability Factor"\n',
            encoding="utf-8-sig",
        )

    results, errors = _save_dyn_mod(mod, tmp_path)

    assert target.read_bytes() == original
    failed = ["Localisation: localisation file could not be read"]
    assert errors == ([] if texts_exist_elsewhere else failed)
    assert "texts" not in [action for _rel, action, _note in results]
    assert _dm_path(tmp_path).exists()


def test_dyn_mod_save_skips_an_unreadable_icon_file(
    tmp_path, mod, monkeypatch, error_buffer
):
    gfx_rel = os.path.join("interface", f"{tmp_path.name}_idea_icons.gfx")
    target = tmp_path / gfx_rel
    target.parent.mkdir(parents=True)
    original = b"spriteTypes = {\n existing gfx bytes\n}\n"
    target.write_bytes(original)
    _unreadable(monkeypatch, target)

    results, errors = _save_dyn_mod(mod, tmp_path, icon="my_icon")

    assert target.read_bytes() == original
    assert errors == [f"Could not read existing file: {gfx_rel}"]
    assert gfx_rel not in [result[0] for result in results]


def test_dyn_mod_save_appends_only_missing_localisation_keys(tmp_path, mod):
    loc_rel = _dm_loc_rel(mod)
    target = tmp_path / loc_rel
    target.parent.mkdir(parents=True)
    before = f'l_english:\n {MID}: "Kept name"\n'.encode("utf-8-sig")
    target.write_bytes(before)

    results, errors = _save_dyn_mod(mod, tmp_path)

    after = target.read_bytes()
    assert errors == [
        f"The mod has other texts for these keys, so yours were not saved: {MID}"
    ]
    assert after.startswith(before)
    assert after.count(BOM) == 1
    assert after.count(f" {MID}:".encode()) == 1
    assert f' {MID}_desc: "Scaling bonuses."'.encode() in after
    assert (f"{loc_rel}  (+3 keys)", "texts", "") in results

    results, _errors = _save_dyn_mod(mod, tmp_path)

    assert target.read_bytes() == after
    assert "texts" not in [action for _rel, action, _note in results]


# ── decisions ────────────────────────────────────────────────────────


def _save_decisions(mod, root, dec_path, cat_path, records=()):
    return saves.save_decisions(
        mod.index,
        mod.config,
        mod,
        str(root),
        ns="TAG",
        records=records,
        decisions={
            str(dec_path): lambda: "TAG_category = {\n\tTAG_decision = {\n\t}\n}\n"
        },
        categories={str(cat_path): lambda: "TAG_category = {\n}\n"},
        in_mod={},
        texts=TextChanges(new={"TAG_decision": "Decision"}),
        sloc_blocks=[],
    )


def test_decision_save_keeps_a_selected_files_encoding_and_newlines(tmp_path, mod):
    root = tmp_path / "mod"
    dec_path = root / "common" / "decisions" / "imported.txt"
    cat_path = root / "common" / "decisions" / "categories" / "imported.txt"
    loc_path = root / "localisation" / "english" / "imported_l_english.yml"
    for path in (dec_path, cat_path, loc_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    dec_path.write_bytes("OLD_category = {\r\n}\r\n".encode("utf-8-sig"))
    cat_path.write_bytes(b"OLD_category = {\r\n}\r\n")
    loc_before = 'l_english:\n TAG_other: "Other"\n'.encode("utf-8-sig")
    loc_path.write_bytes(loc_before)
    mod.edit_loc_file = str(loc_path)

    saved, _warnings, errs = _save_decisions(mod, root, dec_path, cat_path)

    assert not errs
    assert len(saved) == 3
    decisions = dec_path.read_bytes()
    assert decisions.count(BOM) == 1
    assert decisions.decode("utf-8-sig") == (
        "TAG_category = {\r\n\tTAG_decision = {\r\n\t}\r\n}\r\n"
    )
    assert cat_path.read_bytes() == b"TAG_category = {\r\n}\r\n"
    loc_after = loc_path.read_bytes()
    assert loc_after.startswith(loc_before)
    assert loc_after.count(BOM) == 1
    assert b' TAG_decision: "Decision"' in loc_after

    saved, warnings, errs = _save_decisions(mod, root, dec_path, cat_path)

    assert not [*saved, *warnings, *errs]
    assert loc_path.read_bytes() == loc_after


def test_decision_save_creates_new_files(tmp_path, mod):
    root = tmp_path / "mod"
    dec_path = root / "common" / "decisions" / "TAG_decisions.txt"
    cat_path = root / "common" / "decisions" / "categories" / "TAG_categories.txt"

    saved, _warnings, errs = _save_decisions(mod, root, dec_path, cat_path)

    assert not errs
    assert len(saved) == 3
    assert dec_path.read_bytes().startswith(b"TAG_category = {")
    assert cat_path.is_file()
    loc_path = (
        root
        / "localisation"
        / mod.config.loc_target.dirname()
        / mod.config.loc_target.filename("TAG_decisions")
    )
    assert loc_path.read_bytes().startswith(BOM)


def test_decision_save_reports_an_unreadable_selected_file(tmp_path, mod, monkeypatch):
    root = tmp_path / "mod"
    dec_path = root / "common" / "decisions" / "imported.txt"
    cat_path = root / "common" / "decisions" / "categories" / "TAG_categories.txt"
    dec_path.parent.mkdir(parents=True)
    original = b"\xff\xfeunreadable decisions\n"
    dec_path.write_bytes(original)
    _unreadable(monkeypatch, dec_path)

    saved, _warnings, errs = _save_decisions(mod, root, dec_path, cat_path)

    assert dec_path.read_bytes() == original
    assert "imported.txt could not be read" in errs
    assert cat_path.is_file()
    assert len(saved) == 2


@pytest.mark.parametrize("kind", ["spirit", "decision", "event"])
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("terminated", [False, True])
@pytest.mark.parametrize("encoding", ["utf-8-sig", "latin-1"])
def test_localisation_append_separates_lines_and_preserves_format(
    tmp_path, mod, kind, newline, terminated, encoding
):
    from hoi4cm.focus_tree.loc import parse_loc_values

    header = " ##########Events - my_namespace##########\n" if kind == "event" else ""
    original_text = "l_english:\n" + header + ' OLD:0 "Café"'
    original_text = original_text.replace("\n", newline)
    if terminated:
        original_text += newline
    original = original_text.encode(encoding)
    if kind == "spirit":
        root, path, loc_path = _spirit_files(
            tmp_path, mod, b"ideas = { country = { } }\n", original
        )
        _saved, _warnings, errors = _save_spirit(mod, root, path, name="Café")
        expected = {SID: "Café", f"{SID}_desc": "A desc."}
    elif kind == "decision":
        root = tmp_path / "mod"
        path = root / "common" / "decisions" / "new.txt"
        cat_path = root / "common" / "decisions" / "categories" / "new.txt"
        loc_path = root / "localisation" / "english" / "old.yml"
        loc_path.parent.mkdir(parents=True)
        loc_path.write_bytes(original)
        mod.edit_loc_file = str(loc_path)
        _saved, _warnings, errors = _save_decisions(mod, root, path, cat_path)
        expected = {"TAG_decision": "Decision"}
    else:
        root, path, loc_path = _event_files(
            tmp_path, mod, b"add_namespace = my_namespace\n", original
        )
        _saved, _warnings, errors = _save_event(mod, root, path)
        assert not errors
        _saved, _warnings, errors = _save_event(mod, root, path, "my_namespace.2")
        expected = {
            "my_namespace.1.t": "Title",
            "my_namespace.1.d": "Description",
            "my_namespace.1.a": "OK",
            "my_namespace.2.t": "Title",
            "my_namespace.2.d": "Description",
            "my_namespace.2.a": "OK",
        }
    assert not errors
    after = loc_path.read_bytes()
    assert after.startswith(original)
    assert after.count(BOM) == (1 if encoding == "utf-8-sig" else 0)
    text = after.decode(encoding)
    assert text.startswith(original_text + ("" if terminated else newline))
    assert (
        "\n" not in text.replace("\r\n", "") if newline == "\r\n" else "\r" not in text
    )
    assert parse_loc_values(text).items() >= expected.items()


@pytest.mark.parametrize("kind", ["spirit", "decision", "event", "dyn_mod"])
def test_saving_again_does_not_duplicate_unindented_keys(tmp_path, mod, kind):
    """#583: HOI4 reads a key at the start of a line, so a save must see it too."""
    root = tmp_path / "mod"
    loc_path = root / "localisation" / "english" / "existing_l_english.yml"
    if kind == "spirit":
        root, path, loc_path = _spirit_files(tmp_path, mod, b"", b"l_english:\n")
        save = partial(_save_spirit, mod, root, path)
    elif kind == "event":
        root, path, loc_path = _event_files(tmp_path, mod, b"", b"l_english:\n")
        save = partial(_save_event, mod, root, path)
    elif kind == "decision":
        path = root / "common" / "decisions" / "new.txt"
        save = partial(_save_decisions, mod, root, path, path.with_name("cats.txt"))
        loc_path = root / _dm_loc_rel(mod).replace(MID, "TAG_decisions")
    else:
        save = partial(_save_dyn_mod, mod, root)
        loc_path = root / _dm_loc_rel(mod)
    save()
    unindented = loc_path.read_bytes().replace(b"\n ", b"\n")
    assert b"\nTAG_" in unindented or b"\nmy_namespace" in unindented
    loc_path.write_bytes(unindented)

    save()

    assert loc_path.read_bytes() == unindented


@pytest.mark.parametrize("loc", [b"", BOM, b'l_english:\n OLD: "Previous"'])
def test_event_append_with_new_header_and_empty_localisation(tmp_path, mod, loc):
    from hoi4cm.focus_tree.loc import parse_loc_values

    root, event_path, loc_path = _event_files(
        tmp_path, mod, b"add_namespace = my_namespace\n", loc
    )
    _saved, _warnings, errors = _save_event(mod, root, event_path)
    assert not errors
    after = loc_path.read_bytes()
    assert after.startswith(loc)
    assert after.count(BOM) == (1 if loc == BOM else 0)
    values = parse_loc_values(after.decode("utf-8-sig"))
    assert values["my_namespace.1.t"] == "Title"
    assert after.count(b"##########Events - my_namespace##########") == 1


@pytest.mark.parametrize(
    "body",
    [
        "country_event = { id = my_namespace.99 immediate = { "
        "country_event = { id = my_namespace.1 days = 1 } } }\n",
        "# country_event = { id = my_namespace.1 }\n",
        'country_event = { id = my_namespace.99 desc = "id = my_namespace.1" }\n',
    ],
)
def test_event_save_ignores_references_comments_and_strings(tmp_path, mod, body):
    original = ("# café\n" + body).encode("utf-8-sig")
    root, event_path, _ = _event_files(tmp_path, mod, original, b"l_english:\n")

    saved, warnings, errs = _save_event(mod, root, event_path)

    assert event_path.read_bytes().startswith(original)
    assert b"id = my_namespace.1\n" in event_path.read_bytes()[len(original) :]
    assert len(saved) == 2
    assert not warnings
    assert not errs


@pytest.mark.parametrize(
    "event_type",
    [
        "country_event",
        "news_event",
        "state_event",
        "unit_leader_event",
        "character_event",
        "operative_leader_event",
    ],
)
@pytest.mark.parametrize("value", ["my_namespace.1", '"my_namespace.1"'])
def test_event_save_skips_definition_ids(tmp_path, mod, event_type, value):
    original = f"{event_type} = {{ id = {value} }}\n".encode()
    root, event_path, _ = _event_files(tmp_path, mod, original, b"l_english:\n")

    _saved, warnings, errs = _save_event(mod, root, event_path)

    assert event_path.read_bytes() == original
    assert not warnings
    assert any("my_namespace.1" in error for error in errs)


def test_event_save_recognizes_id_after_quoted_braces(tmp_path, mod):
    original = b'country_event = { desc = "{\ncontinued }" id = "my_namespace.1" }\n'
    root, event_path, _ = _event_files(tmp_path, mod, original, b"l_english:\n")
    _saved, warnings, errs = _save_event(mod, root, event_path)
    assert event_path.read_bytes() == original
    assert not warnings
    assert any("my_namespace.1" in error for error in errs)


def test_event_save_recognizes_definition_after_cr_comment(tmp_path, mod):
    original = b"# comment\rcountry_event = { id = my_namespace.1 }\r"
    root, event_path, _ = _event_files(tmp_path, mod, original, b"l_english:\n")
    _saved, warnings, errs = _save_event(mod, root, event_path)
    assert event_path.read_bytes() == original
    assert not warnings
    assert any("my_namespace.1" in error for error in errs)


def test_event_save_preserves_legacy_encoding_on_duplicate(tmp_path, mod):
    original = '# café\ncountry_event = { id = "my_namespace.1" }\n'.encode("cp1252")
    root, event_path, _ = _event_files(tmp_path, mod, original, b"l_english:\n")
    _saved, warnings, errs = _save_event(mod, root, event_path)
    assert event_path.read_bytes() == original
    assert not warnings
    assert any("my_namespace.1" in error for error in errs)


@pytest.mark.parametrize(
    "original",
    [b"country_event = { id = other.1\n", b'country_event = { desc = "unfinished\n'],
)
def test_event_save_rejects_unbalanced_script(tmp_path, mod, original):
    root, event_path, _ = _event_files(tmp_path, mod, original, b"l_english:\n")
    _saved, _warnings, errs = _save_event(mod, root, event_path)
    assert event_path.read_bytes() == original
    assert any(error.startswith("Events file:") for error in errs)


def test_event_append_after_legacy_encoded_forward_reference(tmp_path, mod):
    original = (
        "# café\ncountry_event = { id = my_namespace.99 "
        "immediate = { country_event = { id = my_namespace.1 days = 1 } } }\n"
    ).encode("latin-1")
    root, event_path, _ = _event_files(tmp_path, mod, original, b"l_english:\n")
    _saved, warnings, errs = _save_event(mod, root, event_path)
    after = event_path.read_bytes()
    assert after.startswith(original)
    assert b"id = my_namespace.1\n" in after[len(original) :]
    assert not warnings
    assert not errs
