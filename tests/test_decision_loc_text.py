"""How the Decision Maker shows the codes of localisation texts."""

import pytest

from hoi4cm.wizards.decision.loc_text import (
    TEXT_ICON,
    loc_runs,
    strip_loc_codes,
    strip_text_icons,
)


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        ("Broadcast TV Ads £generic_hardline_shiite_small", "Broadcast TV Ads"),
        ("Costs £pol_power 50", "Costs 50"),
        ("£treasury|2 Budget", " Budget"),
        ("£map|$FRAME$ Wing", " Wing"),
        ("Hacking £crypto£ 5", "Hacking 5"),
        ("£mission_icons|1£Intel", "Intel"),
        ("No icons here", "No icons here"),
        ("Price: 5£", "Price: 5£"),
    ],
)
def test_text_icons_are_dropped_for_plain_display(text, plain):
    assert strip_text_icons(text) == plain


@pytest.mark.parametrize(
    "code", ["£pol_power", "£treasury|2", "£map|$FRAME$", "£crypto£", "£icons|1£"]
)
def test_the_preview_replaces_the_whole_code(code):
    assert TEXT_ICON.sub("◆", f"Cost {code} 5") == "Cost ◆ 5"


def test_a_lone_pound_sign_is_text():
    assert TEXT_ICON.search("Price: 5£ each") is None


def test_the_record_list_shows_a_text_on_one_line_without_codes():
    text = r"§YBuy§! [GER]tanks\nfrom [ENG:GetName] [Root.GetName]$2THE_KEY$ £oil"
    assert strip_loc_codes(text) == "Buy tanks from ENG THE_KEY"


def test_the_preview_shows_colors_and_tokens():
    text = (
        "§YGold §Rred§! gold§! [GER]Army [GER.GetName] [ENG:GetName] "
        "[Root.GetFlag] $2KEY$ £oil §2end§!"
    )
    names = {"GER": "Germany"}
    assert list(loc_runs(text, "YR", names)) == [
        ("Gold ", "clr_Y"),
        ("red", "clr_R"),
        (" gold", "clr_Y"),
        (" ", "base"),
        ("🏳 Germany", "scrloc"),
        (" ", "base"),
        ("Germany", "scrloc"),
        (" ", "base"),
        ("ENG", "scrloc"),
        (" ", "base"),
        ("Root.GetFlag", "scrloc"),
        (" ", "base"),
        ("KEY", "var"),
        (" ◆ ", "base"),
        ("end", "base"),
    ]
