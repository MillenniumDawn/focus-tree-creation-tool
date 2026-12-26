"""Which rows the Decision Maker lists, and how tall its preview text is."""

from hoi4cm.wizards.decision.loc_text import loc_text_height
from hoi4cm.wizards.decision.records import filter_record_list


def _named(id_key, record_id, name="", **extra):
    return {id_key: record_id, "uid": record_id, "loc_name": name, **extra}


def test_record_list_search_keeps_matching_categories_and_decisions():
    cats = [_named("cat_id", "UKR_army", "Army"), _named("cat_id", "UKR_trade")]
    decs = {
        "UKR_army": [_named("dec_id", "buy_tanks", "Buy tanks")],
        "UKR_trade": [_named("dec_id", "sell_grain", "Grain"), _named("dec_id", "gas")],
    }

    def listed(query):
        return [
            (cat["cat_id"], [dec["dec_id"] for dec in shown])
            for cat, shown in filter_record_list(cats, decs.__getitem__, query)
        ]

    everything = [("UKR_army", ["buy_tanks"]), ("UKR_trade", ["sell_grain", "gas"])]
    assert listed("") == listed(" ") == everything
    assert listed("ARMY") == [("UKR_army", ["buy_tanks"])]
    assert listed("grain") == [("UKR_trade", ["sell_grain"])]
    assert listed("trade") == [("UKR_trade", ["sell_grain", "gas"])]
    assert listed("navy") == []


def test_preview_text_height_is_bounded():
    assert loc_text_height("Short", 240) == 2
    assert loc_text_height(r"one\ntwo\nthree\nfour", 240) == 3
    assert loc_text_height("word " * 2000, 240) == 12
