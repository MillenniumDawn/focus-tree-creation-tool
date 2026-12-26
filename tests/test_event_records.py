"""The Event Maker's records: IDs, defaults, search, autosave and preview size."""

import json

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.wizards.event.preview import fit_event_frame
from hoi4cm.wizards.event.records import (
    EventRecord,
    matching_events,
    new_option,
    next_event_id,
    only_sample,
    picture_size,
    read_events,
    restore_events,
    sample_event,
    tie_event,
)


@pytest.mark.parametrize(
    ("used", "beside", "expected"),
    [
        ([], "", "my_namespace.1"),
        (["my_namespace.2"], "", "my_namespace.3"),
        (["ukr.3", "ukr.10", "rus.20", "ukr.x", "ukr", "ukr.4.a"], "ukr.3", "ukr.11"),
        (["rus.4"], "ukr", "ukr.1"),
    ],
)
def test_a_new_event_gets_the_next_id_of_its_namespace(used, beside, expected):
    assert next_event_id(used, beside) == expected


def test_a_new_option_gets_the_first_free_name():
    event = sample_event("ns.1")
    for _ in range(2):
        event.options.append(new_option(event))
    del event.options[1]
    event.options.append(new_option(event))
    assert [option["name"] for option in event.options] == [
        "ns.1.a",
        "ns.1.c",
        "ns.1.b",
    ]


def test_a_new_option_leaves_the_key_of_the_description_alone():
    options = [{"name": f"ns.1.{letter}", "text": ""} for letter in "abc"]
    event = EventRecord("ns.1", options=options)
    assert new_option(event)["name"] == "ns.1.e"
    event.desc_key = "ns_description"
    assert new_option(event)["name"] == "ns.1.d"


def test_option_names_go_on_after_z():
    event = EventRecord("ns.1")
    for _ in range(28):
        event.options.append(new_option(event))
    assert [option["name"] for option in event.options[25:]] == [
        "ns.1.ab",
        "ns.1.ac",
        "ns.1.ad",
    ]


def test_only_an_untouched_example_gives_way_to_an_import():
    event = sample_event("my_namespace.4")
    assert only_sample([event])
    assert not only_sample([])
    assert not only_sample([event, sample_event("my_namespace.5")])
    assert not only_sample([sample_event("ukr.1")])
    event.options[0]["text"] = "Mine"
    assert not only_sample([event])


def test_the_search_looks_at_ids_and_titles():
    oil = EventRecord("ukr.1", title_text="Oil found")
    talks = EventRecord("rus.1", title_text="Talks with Ukraine")
    assert matching_events([oil, talks], "") == [oil, talks]
    assert matching_events([oil, talks], " UKR ") == [oil, talks]
    assert matching_events([oil, talks], "rus.") == [talks]
    assert matching_events([oil, talks], "oil") == [oil]
    assert matching_events([oil, talks], "gas") == []


def test_a_saved_event_remembers_its_script_and_what_the_form_shows():
    script = "country_event = {\n\tid = ns.1\n\tpicture = GFX_a\n}"
    (event,) = read_events(script, {})
    tie_event(event, "ns.txt", script + " # by hand")
    assert event.source is not None
    assert event.source["text"] == script + " # by hand"
    event.picture = "GFX_b"
    tie_event(event, "ns.txt", event.source["text"])
    assert "GFX_b" in event.source["rendered"]


def test_a_block_without_its_closing_brace_is_not_shown():
    (event,) = read_events("country_event = { id = ns.1 immediate = { x = 15", {})
    assert (event.eid, event.immediate) == ("ns.1", "")


def test_an_autosave_keeps_every_field():
    event = sample_event("ns.1")
    event.title_key, event.desc_key = "custom_title", "custom_desc"
    event.source = {"text": "a", "rendered": "b", "file": "c", "id": "ns.1"}
    (restored,) = restore_events(json.loads(json.dumps([vars(event)])))
    assert vars(restored) == vars(event)


def test_an_older_autosave_gets_defaults_for_the_fields_it_lacks():
    (event,) = restore_events([{"eid": "old.1", "uid": "1", "legacy": 7}])
    assert vars(event) == vars(EventRecord("old.1"))


@pytest.mark.parametrize(
    "saved",
    [None, [], {}, {"a": 1}, [1], [{"title_text": "x"}], [{"eid": "a.1"}, None]],
)
def test_a_damaged_autosave_restores_nothing(saved):
    assert restore_events(saved) == []


def test_the_size_of_a_picture_comes_from_the_active_profile():
    config = AppConfig()
    country, news = EventRecord("a.1"), EventRecord("a.2", "news_event")
    assert picture_size(config, country) == (210, 176)
    assert picture_size(config, news) == (397, 165)
    config.event_dim_profiles["wide"] = {"country": [400, 200]}
    config.event_dim_active_profile = "wide"
    assert picture_size(config, country) == (400, 200)
    assert picture_size(config, news) == (397, 165)


@pytest.mark.parametrize("is_news", [False, True])
@pytest.mark.parametrize("canvas", [(1, 1), (300, 900), (1600, 300), (2400, 1400)])
def test_the_previewed_event_fits_its_canvas(canvas, is_news):
    frame = fit_event_frame(*canvas, is_news=is_news)
    assert 0 < frame.left < frame.right < max(canvas[0], 280)
    assert 0 < frame.top < frame.divider < frame.bottom < max(canvas[1], 240)
    assert frame.scale <= 1.2
