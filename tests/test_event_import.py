from types import SimpleNamespace

from hoi4cm.script.syntax import find_blocks, tokenize
from hoi4cm.wizards._generators import generate_events_txt
from hoi4cm.wizards.event import build_event_import


def _event_record():
    return SimpleNamespace(
        etype="country_event",
        eid="",
        title_text="",
        desc_text="",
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
    assert first.title_text == "An event title "
    assert "OR = { tag = AAA tag = BBB }" in first.trigger_code
    assert "# trigger comment" in first.trigger_code
    assert "has_idea = repeated_trigger" in first.trigger_code
    assert first.immediate == "add_stability = 0.1\nadd_command_power = 2"
    assert [option["name"] for option in first.options] == ["test.1.a", "test.1.b"]
    assert [option["text"] for option in first.options] == ["test 1 a", "test 1 b"]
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
    generated = generate_events_txt(events)
    assert "picture = GFX_event_picture_from_unrelated_edit" in generated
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
