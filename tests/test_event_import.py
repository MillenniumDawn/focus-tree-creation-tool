from types import SimpleNamespace

import pytest

from hoi4cm.mod import read_localisation
from hoi4cm.script.syntax import find_blocks, tokenize
from hoi4cm.wizards._generators import (
    generate_event_loc_yml,
    generate_events_txt,
    render_event_txt,
)
from hoi4cm.wizards.event import (
    EVENT_AUTOSAVE_FIELDS,
    build_event_import,
    drop_sample_event,
)


def _event_record():
    return SimpleNamespace(
        etype="country_event",
        eid="",
        title_text="",
        desc_text="",
        title_key="",
        desc_key="",
        picture="GFX_report_event_generic_handshake",
        major=False,
        fire_once=False,
        triggered=False,
        hidden=False,
        mtth_days="",
        mtth_months="",
        trigger_code="",
        immediate="",
        options=[],
    )


def test_event_import_keeps_code_with_its_event_and_option():
    source = """country_event = # first event opener
{
    id = test.1
    title = "An event title."
    trigger = # trigger opener
    {
        OR = { tag = AAA tag = BBB }
        # trigger comment
        has_country_flag = ready
    }
    trigger = { has_idea = repeated_trigger }
    immediate = { add_stability = 0.1 }
    immediate = { add_command_power = 2 }
    option = # first option opener
    {
        # comment before option metadata and compact effect
        name = test.1.a add_political_power = 12
        ai_chance = { base = 3 }
        log = "quoted # text {x}"
        add_to_variable = { name = test.1.a value = 2 }
        add_political_power = 2
        add_treasury = 4
    }
    option = {
        name = test.1.b
        add_political_power = 8
        ai_chance = { base = 7 }
    }
}

news_event = {
    id = test.2
    trigger = { has_global_flag = next }
    immediate = { add_war_support = 0.2 }
    option = {
        name = test.2.a
        add_treasury = 99
        ai_chance = { base = 11 }
    }
}
"""

    events = build_event_import(source, _event_record)

    assert len(events) == 2
    first = events[0]
    second = events[1]
    assert first.eid == "test.1"
    # No localisation was given: the source key stays, no text is invented.
    assert first.title_key == "An event title."
    assert first.title_text == ""
    assert "OR = { tag = AAA tag = BBB }" in first.trigger_code
    assert "# trigger comment" in first.trigger_code
    assert "has_idea = repeated_trigger" in first.trigger_code
    assert first.immediate == "add_stability = 0.1\nadd_command_power = 2"
    assert [option["name"] for option in first.options] == ["test.1.a", "test.1.b"]
    assert [option["text"] for option in first.options] == ["", ""]
    assert [option["ai_chance"] for option in first.options] == ["3", "7"]
    first_effects = first.options[0]["effects"]
    assert [line.strip() for line in first_effects.splitlines() if line.strip()] == [
        "# comment before option metadata and compact effect",
        "add_political_power = 12",
        'log = "quoted # text {x}"',
        "add_to_variable = { name = test.1.a value = 2 }",
        "add_political_power = 2",
        "add_treasury = 4",
    ]
    assert first.options[1]["effects"] == "add_political_power = 8"
    assert second.eid == "test.2"
    assert second.trigger_code == "has_global_flag = next"
    assert second.immediate == "add_war_support = 0.2"
    assert "ai_chance" not in first.options[0]["effects"]
    assert second.options[0]["effects"] == "add_treasury = 99"
    assert second.options[0]["ai_chance"] == "11"

    first.picture = "GFX_event_picture_from_unrelated_edit"
    first.source = second.source = None  # render every field anew
    generated = generate_events_txt(events)
    assert "picture = GFX_event_picture_from_unrelated_edit" in generated
    assert '\ttitle = "An event title."\n' in generated
    assert generated.count("id = test.1") == 1
    assert generated.count("id = test.2") == 1
    assert generated.count("name = test.1.a\n") == 1
    assert generated.count("name = test.1.b\n") == 1
    assert generated.count("ai_chance = { base = 3 }") == 1
    assert generated.count("ai_chance = { base = 7 }") == 1
    assert generated.count("ai_chance = { base = 11 }") == 1
    country, news = find_blocks(generated)
    assert country[0] == "country_event"
    assert news[0] == "news_event"
    trigger, immediate, option_a, option_b = find_blocks(country[1])
    assert [trigger[0], immediate[0], option_a[0], option_b[0]] == [
        "trigger",
        "immediate",
        "option",
        "option",
    ]
    assert tokenize(trigger[1]) == tokenize(first.trigger_code)
    assert tokenize(immediate[1]) == tokenize(first.immediate)
    assert tokenize(option_a[1]) == tokenize(
        "name = test.1.a\n" + first_effects + "\nai_chance = { base = 3 }"
    )
    assert "add_political_power = 8" in option_b[1]
    assert "add_treasury = 99" not in country[1]
    assert "add_treasury = 4" not in news[1]
    assert "add_war_support = 0.2" in news[1]
    assert "add_treasury = 99" in news[1]


def _event_source(title, desc, option, eid="ns.1"):
    return (
        f"country_event = {{\n\tid = {eid}\n\ttitle = {title}\n\tdesc = {desc}\n"
        f"\toption = {{ name = {option} }}\n}}\n"
    )


def _import_one(source, loc=None):
    events = build_event_import(source, _event_record, loc=loc)
    assert len(events) == 1
    return events[0]


def _read_loc(tmp_path, entries, language="english"):
    folder = tmp_path / "localisation" / language
    folder.mkdir(parents=True, exist_ok=True)
    body = "".join(f" {key}: {text}\n" for key, text in entries.items())
    (folder / f"events_l_{language}.yml").write_text(
        f"l_{language}:\n{body}", encoding="utf-8-sig"
    )
    return read_localisation(str(tmp_path), language=language)


@pytest.mark.parametrize("translated", [True, False], ids=["translated", "missing"])
@pytest.mark.parametrize(
    "keys",
    [("ns.1.t", "ns.1.d", "ns.1.a"), ("custom_title", "custom_desc", "custom_opt")],
    ids=["standard", "custom"],
)
def test_event_import_round_trips_keys_and_text(tmp_path, keys, translated):
    title, desc, option = keys
    entries = {title: '"The Title"', desc: '"The description."', option: '"Choice A"'}
    loc = _read_loc(tmp_path, entries if translated else {"unrelated": '"x"'})

    event = _import_one(_event_source(*keys), loc)

    standard = title == "ns.1.t"
    assert event.title_key == ("" if standard else title)
    assert event.desc_key == ("" if standard else desc)
    assert event.options[0]["name"] == option
    texts = ["The Title", "The description.", "Choice A"] if translated else [""] * 3
    assert [event.title_text, event.desc_text, event.options[0]["text"]] == texts

    script = generate_events_txt([event])
    assert f"\ttitle = {title}\n" in script
    assert f"\tdesc = {desc}\n" in script
    assert f"option = {{ name = {option} }}\n" in script

    written = [
        line
        for line in generate_event_loc_yml([event]).splitlines()
        if line.strip() and line != "l_english:"
    ]
    assert written == (
        [f' {key}: "{text}"' for key, text in zip(keys, texts, strict=True)]
        if translated
        else []
    )


def test_event_import_writes_only_the_text_it_resolved(tmp_path):
    loc = _read_loc(tmp_path, {"ns.1.t": '"The Title"', "ns.1.a": '"Choice A"'})

    event = _import_one(_event_source("ns.1.t", "ns.1.d", "ns.1.a"), loc)

    assert generate_event_loc_yml([event]).splitlines()[2:4] == [
        ' ns.1.t: "The Title"',
        ' ns.1.a: "Choice A"',
    ]


def test_event_import_text_survives_the_loc_escape_round_trip(tmp_path):
    line = r'"Say \"hi\"\nNext §Y$VAR$§!"'
    loc = _read_loc(tmp_path, {"ns.1.t": line})

    event = _import_one(_event_source("ns.1.t", "ns.1.d", "ns.1.a"), loc)

    assert event.title_text == 'Say "hi"\nNext §Y$VAR$§!'
    assert f" ns.1.t: {line}" in generate_event_loc_yml([event]).splitlines()


def test_event_import_reads_the_configured_language(tmp_path):
    _read_loc(tmp_path, {"ns.1.t": '"English"'}, language="english")
    loc = _read_loc(tmp_path, {"ns.1.t": '"Francais"'}, language="french")

    event = _import_one(_event_source("ns.1.t", "ns.1.d", "ns.1.a"), loc)

    assert event.title_text == "Francais"


def test_standard_keys_follow_a_renamed_id_but_custom_keys_do_not():
    standard = _import_one(_event_source("ns.1.t", "ns.1.d", "ns.1.a"))
    custom = _import_one(_event_source("custom_title", "ns.1.d", "ns.1.a"))

    standard.eid = custom.eid = "ns.9"

    assert "\ttitle = ns.9.t\n\tdesc = ns.9.d\n" in generate_events_txt([standard])
    assert "\ttitle = custom_title\n\tdesc = ns.9.d\n" in generate_events_txt([custom])


def test_shared_custom_keys_are_localised_once(tmp_path):
    loc = _read_loc(tmp_path, {"shared": '"Shared"', "pick": '"Pick"'})
    source = _event_source("shared", "shared", "pick") + _event_source(
        "shared", "shared", "pick", eid="ns.2"
    )

    events = build_event_import(source, _event_record, loc=loc)

    written = generate_event_loc_yml(events).splitlines()
    assert written.count(' shared: "Shared"') == 1
    assert written.count(' pick: "Pick"') == 1


FULL_EVENT = """country_event = {
\tid = tst.1
\ttitle = tst.1.t
\tdesc = { text = tst.1.d trigger = { tag = AAA } } # shown to AAA
\tdesc = { text = tst.1.d2 }
\tminor_flavor = yes

\tmean_time_to_happen = { days = 5 modifier = { factor = 2 } }
\toption = {
\t\tname = tst.1.a
\t\tai_chance = { factor = 5 modifier = { factor = 0 tag = AAA } }
\t}
\toption = { name = tst.1.b add_stability = 0.1 }
}"""


def test_an_unedited_event_is_written_as_it_was_read():
    assert render_event_txt(_import_one(FULL_EVENT, {})) == FULL_EVENT


def test_an_edited_option_leaves_the_rest_of_the_event():
    event = _import_one(FULL_EVENT, {})
    event.options[0]["effects"] = "add_political_power = 5"
    event.major = True
    script = render_event_txt(event)
    assert "\t\tadd_political_power = 5\n" in script
    assert "ai_chance = { factor = 5 modifier = { factor = 0 tag = AAA } }" in script
    assert "\tmajor = yes\n" in script
    assert "\toption = { name = tst.1.b add_stability = 0.1 }\n}" in script
    for line in FULL_EVENT.splitlines()[1:8]:
        assert line in script


@pytest.mark.parametrize("key", ["base", "factor"])
def test_a_new_ai_chance_keeps_the_ai_modifiers(key):
    source = FULL_EVENT.replace("factor = 5", f"{key} = 5")
    event = _import_one(source, {})
    event.options[0]["ai_chance"] = "9"
    assert render_event_txt(event) == source.replace(f"{key} = 5", f"{key} = 9")


def test_a_new_mean_time_to_happen_keeps_its_modifiers():
    event = _import_one(FULL_EVENT, {})
    event.mtth_days = "7"
    assert render_event_txt(event) == FULL_EVENT.replace("days = 5", "days = 7")
    event.mtth_months = "2"
    assert "modifier = { factor = 2 }" in render_event_txt(event)

    source = FULL_EVENT.replace("days = 5 modifier", "modifier")
    event = _import_one(source, {})
    event.mtth_days = "7"
    script = render_event_txt(event)
    assert "days = 7" in script
    assert "modifier = { factor = 2 }" in script


def test_a_new_event_id_keeps_conditional_text():
    event = _import_one(FULL_EVENT, {})
    event.eid = "new.7"
    script = render_event_txt(event)
    assert "\tid = new.7\n\ttitle = new.7.t\n" in script
    assert "desc = { text = new.7.d trigger = { tag = AAA } } # shown to AAA" in script
    assert "desc = { text = tst.1.d2 }" in script


def test_the_sample_event_goes_away_only_while_untouched():
    def make_record():
        make_record.count += 1
        eid = f"my_namespace.{make_record.count}"
        fields = dict.fromkeys(EVENT_AUTOSAVE_FIELDS, "")
        return SimpleNamespace(
            **{**fields, "eid": eid, "options": [{"name": f"{eid}.a"}]}
        )

    make_record.count = 0
    events = [make_record()]
    drop_sample_event(events, make_record)
    assert events == []
    events = [make_record()]
    events[0].picture = "GFX_mine"
    drop_sample_event(events, make_record)
    assert len(events) == 1
