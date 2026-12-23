"""HOI4 text icons (£name, £name|N) in decision names (#578)."""

import pytest

from hoi4cm.wizards.decision import TEXT_ICON, strip_text_icons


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
