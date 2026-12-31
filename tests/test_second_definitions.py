"""No wizard writes a record whose ID the mod already has. #659"""

from types import SimpleNamespace

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.focus_tree.loc import parse_loc_values
from hoi4cm.mod import ModIndex
from hoi4cm.wizards import _generators, _loaded, _saves
from hoi4cm.wizards.event.records import EventRecord, import_events, tie_event


class _Edits:
    edit_ideas_file = ""
    edit_events_file = ""
    edit_loc_file = ""
    edit_scripted_loc_file = ""


def _save_spirit(root, spirit_id, value, source, selected=None):
    """Save a spirit as its window does. Returns the errors and the new source."""
    rendered = _generators.build_national_spirit_output(
        mod_id=spirit_id, modifiers=[{"key": "stability_factor", "value": value}]
    )
    path = _loaded.source_file("spirit", source, spirit_id, str(root)) or selected
    sources = [source]
    _saved, _warnings, errors = _saves.save_spirit(
        ModIndex(),
        AppConfig(),
        _Edits(),
        str(root),
        path or str(root / "common" / "ideas" / f"{spirit_id}.txt"),
        sid=spirit_id,
        slot="country",
        rendered=_generators.file_script(rendered),
        loc_name="Name",
        loc_desc="Text",
        source=source,
        on_saved=sources.append,
    )
    return errors, sources[-1]


def _save_modifier(root, modifier_id, value, source):
    sources = [source]
    _results, errors = _saves.save_dyn_mod(
        ModIndex(),
        AppConfig(),
        _Edits(),
        str(root),
        mid=modifier_id,
        icon="GFX_idea_new",
        name="Name",
        desc="Text",
        scope="country",
        enable="",
        mod_entries=[],
        const_lines=[f"stability_factor = {value}"],
        source=source,
        on_saved=sources.append,
    )
    return errors, sources[-1]


def _save_event(root, event_id, value, source):
    event = EventRecord(event_id, title_text="Name", mtth_days=value)
    event.source = source or None
    _saved, _warnings, errors = _saves.save_events(
        ModIndex(),
        AppConfig(),
        _Edits(),
        str(root),
        str(root / "events" / "tag.txt"),
        ns="tag",
        events=[event],
        render_event=_generators.render_event_txt,
        on_saved=tie_event,
    )
    return errors, event.source or source


# For each wizard: how to save a record, where they are, and the ones in the mod.
WIZARDS = {
    "spirit": (_save_spirit, "common/ideas", ("TAG_new", "TAG_one", "TAG_two")),
    "modifier": (
        _save_modifier,
        "common/dynamic_modifiers",
        ("TAG_new", "TAG_one", "TAG_two"),
    ),
    "event": (_save_event, "events", ("tag.9", "tag.1", "tag.2")),
}


@pytest.fixture(params=WIZARDS)
def wizard(request, tmp_path):
    """A wizard, and a mod in which it has saved two records.

    A file of the mod has them both. Its name isn't the one a new record gets.
    """
    save, folder, ids = WIZARDS[request.param]
    path = tmp_path / folder / "zz_all.txt"
    sources = {}
    for record_id in ids[1:]:
        errors, sources[record_id] = save(tmp_path, record_id, "0.1", "")
        assert not errors
    texts = [file.read_text("utf-8") for file in sorted(path.parent.iterdir())]
    for file in path.parent.iterdir():
        file.unlink()
    path.write_text("\n".join(texts), encoding="utf-8")
    # The windows were opened on the file as it is now.
    if request.param == "event":
        loaded = import_events(str(path), str(tmp_path), "english")
        sources = {event.eid: event.source for event in loaded}
    else:
        sources = {
            record_id: source.replace(f"{record_id}.txt", path.name)
            for record_id, source in sources.items()
        }
    return SimpleNamespace(
        kind=request.param,
        save=lambda *args: save(tmp_path, *args),
        root=tmp_path,
        path=path,
        ids=ids,
        sources=sources,
        files=lambda: {
            str(file.relative_to(tmp_path)): file.read_bytes()
            for file in tmp_path.rglob("*")
            if file.is_file()
        },
    )


def test_a_new_record_is_not_saved_when_the_mod_has_its_id(wizard):
    new, taken, _other = wizard.ids
    before = wizard.files()

    errors, source = wizard.save(taken, "0.5", "")

    assert wizard.files() == before
    assert not source
    assert len(errors) == 1
    assert f"{wizard.path.parent.name}/zz_all.txt" in errors[0]
    assert taken in errors[0]

    errors, _source = wizard.save(new, "0.5", "")
    assert not errors
    assert wizard.path.read_bytes() == before[str(wizard.path.relative_to(wizard.root))]
    assert len(list(wizard.path.parent.iterdir())) == 2


def test_a_renamed_record_is_not_saved_when_the_mod_has_its_new_id(wizard):
    new, first, second = wizard.ids
    before = wizard.files()

    errors, source = wizard.save(second, "0.5", wizard.sources[first])

    assert wizard.files() == before
    assert source == wizard.sources[first]
    assert len(errors) == 1
    assert second in errors[0]
    assert not wizard.save(new, "0.5", source)[0]


def test_an_edit_goes_to_the_file_that_has_the_record_now(wizard):
    _new, first, _second = wizard.ids
    moved = wizard.path.rename(wizard.path.with_name("aa_renamed.txt"))
    before = moved.read_text("utf-8")

    errors, source = wizard.save(first, "0.5", wizard.sources[first])

    assert not errors
    assert [file.name for file in moved.parent.iterdir()] == [moved.name]
    after = moved.read_text("utf-8")
    assert after != before
    assert after == before.replace("0.1", "0.5", 1)

    assert not wizard.save(first, "0.7", source)[0]
    assert moved.read_text("utf-8") == before.replace("0.1", "0.7", 1)


def test_an_edit_stays_in_its_file_when_another_has_the_id_too(wizard):
    _new, first, _second = wizard.ids
    before = wizard.path.read_text("utf-8")
    other = wizard.path.with_name("aa_copy.txt")
    other.write_text(before, encoding="utf-8")
    assert not wizard.save(first, "0.5", wizard.sources[first])[0]
    assert other.read_text("utf-8") == before
    assert wizard.path.read_text("utf-8") == before.replace("0.1", "0.5", 1)


def test_a_record_that_others_have_removed_is_added_again(wizard):
    _new, first, _second = wizard.ids
    wizard.path.write_text("", encoding="utf-8")

    errors, _source = wizard.save(first, "0.5", wizard.sources[first])

    assert not errors
    script = wizard.path.read_text("utf-8")
    if wizard.kind == "event":  # these go to the file for new events
        assert not script
        script = (wizard.path.parent / "tag.txt").read_text("utf-8")
    assert script.count(f"{first} = {{") + script.count(f"id = {first}\n") == 1


@pytest.mark.parametrize("wizard", ["spirit", "modifier"], indirect=True)
def test_an_edit_that_has_no_place_in_the_file_is_not_dropped_silently(wizard):
    _new, first, _second = wizard.ids
    in_one_line = " ".join(wizard.path.read_text("utf-8").split())
    if wizard.kind == "modifier":
        in_one_line = f"other = {{ }} {in_one_line}"
    wizard.path.write_text(in_one_line, encoding="utf-8")
    errors, source = wizard.save(first, "0.5", wizard.sources[first])
    assert len(errors) == 1
    assert f"{first} has to start on a line of its own" in errors[0]
    assert source == wizard.sources[first]
    assert wizard.path.read_text("utf-8") == in_one_line


def test_a_record_that_others_added_in_the_meantime_stays(wizard):
    new = wizard.ids[0]
    errors, source = wizard.save(new, "0.5", "")
    assert not errors
    saved = wizard.files()
    assert not wizard.save(new, "0.5", source)[0]
    assert wizard.files() == saved

    # Another window has the same ID, and has never seen the saved one.
    errors, _source = wizard.save(new, "0.9", "")
    assert len(errors) == 1
    assert wizard.files() == saved


def test_the_file_selected_for_new_spirits_can_be_anywhere(tmp_path):
    selected = tmp_path / "elsewhere.txt"
    selected.write_text("ideas = { country = { TAG_one = { } } }", encoding="utf-8")
    root = tmp_path / "mod"
    errors, _source = _save_spirit(root, "TAG_one", "0.1", "", str(selected))
    assert len(errors) == 1
    assert "elsewhere.txt already has TAG_one" in errors[0]
    assert not root.exists()
    assert not _save_spirit(root, "TAG_two", "0.1", "", str(selected))[0]
    assert "TAG_two = {" in selected.read_text("utf-8")


def test_events_are_saved_without_those_the_mod_has(tmp_path):
    folder = tmp_path / "events"
    folder.mkdir()
    for name, first in (("a.txt", 1), ("b.txt", 21)):
        script = "".join(
            f"country_event = {{ id = tag.{n} }}\n" for n in range(first, first + 12)
        )
        (folder / name).write_text(script, encoding="utf-8")
    before = [file.read_text("utf-8") for file in sorted(folder.iterdir())]
    # A session from an older version doesn't know which events came from the mod.
    events = [EventRecord(f"tag.{n}", title_text=f"Title {n}") for n in range(1, 34)]
    written = []

    saved, warnings, errors = _saves.save_events(
        ModIndex(),
        AppConfig(),
        _Edits(),
        str(tmp_path),
        str(folder / "new.txt"),
        ns="tag",
        events=events,
        render_event=_generators.render_event_txt,
        on_saved=lambda event, _path, _script: written.append(event.eid),
    )

    new = [f"tag.{n}" for n in [*range(13, 21), 33]]
    assert written == new
    assert saved[0].endswith("new.txt  (+9 events)")
    assert not warnings
    assert errors == [
        "Events: the mod already has these IDs, so yours were not saved. Import the "
        "file to change an event there, or give yours another ID.\n"
        "events/a.txt: tag.1, tag.2, tag.3, tag.4, tag.5, tag.6, tag.7, tag.8, tag.9, "
        "tag.10 and 2 more\n"
        "events/b.txt: tag.21, tag.22, tag.23, tag.24, tag.25, tag.26, tag.27, tag.28, "
        "tag.29, tag.30 and 2 more"
    ]
    assert [(folder / name).read_text("utf-8") for name in ("a.txt", "b.txt")] == before
    (texts,) = (tmp_path / "localisation").rglob("*.yml")
    assert set(parse_loc_values(texts.read_text("utf-8-sig"))) == {
        f"{event_id}.t" for event_id in new
    }
