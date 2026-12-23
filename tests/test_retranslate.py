"""Live language switching: old-language text to new-language text.

The widget walk runs on a real App in ``test_tk_smoke.py``; these tests cover
the matching rules through ``build_translation`` and ``Translation``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hoi4cm.ui.retranslate import build_translation, retranslate_tree

LOCALES = Path(__file__).resolve().parent.parent / "locales"
ENGLISH = {
    "finish": "Finish",
    "done": "Done",
    "count": "Focuses: {count}",
    "pair": "{done} of {total} done",
    "spec": "Loaded {n:,} files",
    "same": "OK",
    "missing": "Only in English",
}
GERMAN = {
    "finish": "Fertig",
    "done": "Fertig",
    "count": "Foki: {count}",
    "pair": "{done} von {total} erledigt",
    "spec": "{n:,} Dateien geladen",
    "same": "OK",
}


def test_exact_text_maps_to_the_new_language():
    translate = build_translation(ENGLISH, GERMAN, ENGLISH)
    assert translate("Only in English") == "Only in English"  # falls back to English
    assert translate("OK") == "OK"
    assert translate("Something the user typed") is None
    assert translate("") is None


def test_padding_around_a_label_is_kept():
    translate = build_translation(GERMAN, ENGLISH, ENGLISH)
    assert translate("   Foki: 1") == "   Focuses: 1"
    assert translate("3 von 4 erledigt  ") == "3 of 4 done  "


def test_a_trailing_symbol_is_kept():
    translate = build_translation(ENGLISH, GERMAN, ENGLISH)
    assert translate("Finish ▸") == "Fertig ▸"
    assert translate("Finish now") is None


def test_placeholders_carry_their_values_across():
    translate = build_translation(ENGLISH, GERMAN, ENGLISH)
    assert translate("Focuses: 12") == "Foki: 12"
    assert translate("3 of 7 done") == "3 von 7 erledigt"
    # A format spec cannot apply to the matched text, so the value is kept as is.
    assert translate("Loaded 1,204 files") == "1,204 Dateien geladen"


def test_a_shared_text_keeps_its_own_key_through_a_round_trip():
    memory: dict[object, str] = {}
    to_german = build_translation(ENGLISH, GERMAN, ENGLISH)
    to_english = build_translation(GERMAN, ENGLISH, ENGLISH)
    assert to_german("Finish", "wizard", memory) == "Fertig"
    assert to_german("Done", "dialog", memory) == "Fertig"
    # German shows "Fertig" twice; each place still knows which key it was.
    assert to_english.exact["Fertig"] == ["done", "finish"]
    assert to_english("Fertig", "wizard", memory) == "Finish"
    assert to_english("Fertig", "dialog", memory) == "Done"


def test_a_changing_key_is_the_first_guess():
    old = {"a.title": "Export", "b.button": "Export"}
    new = {"a.title": "Export", "b.button": "Exportieren"}
    translate = build_translation(old, new, old)
    assert translate.exact["Export"] == ["b.button", "a.title"]
    assert translate("Export") == "Exportieren"


def test_a_remembered_key_wins_over_sorted_order():
    old = {"a": "Fertig", "b": "Fertig"}
    new = {"a": "Finish", "b": "Done"}
    translate = build_translation(old, new, new)
    memory: dict[object, str] = {"slot": "b"}
    assert translate("Fertig", "slot", memory) == "Done"
    assert translate("Fertig", "other", memory) == "Finish"
    assert memory == {"slot": "b", "other": "a"}


def test_a_template_with_too_little_text_is_not_a_pattern():
    old = {"bare": "{name}", "colon": "{name}:"}
    new = {"bare": "<{name}>", "colon": "[{name}]"}
    translate = build_translation(old, new, old)
    assert not translate.patterns
    # Without a pattern these only match their literal template text.
    assert translate("Germany") is None


def test_the_longest_pattern_wins():
    old = {"short": "{a} done", "long": "{a} of {b} done"}
    new = {"short": "{a} fertig", "long": "{a} von {b} fertig"}
    translate = build_translation(old, new, old)
    assert translate("2 of 3 done") == "2 von 3 fertig"
    assert translate("all done") == "all fertig"


class _Tip:
    def __init__(self, text: str) -> None:
        self.text = text


def test_tooltips_are_retranslated():
    tips = [_Tip("Focuses: 4"), _Tip("typed by the user")]
    translate = build_translation(ENGLISH, GERMAN, ENGLISH)

    class _Root:
        def winfo_children(self):
            return []

        def cget(self, _option):
            return ""

    retranslate_tree(_Root(), translate, tips)  # type: ignore[arg-type]
    assert [tip.text for tip in tips] == ["Foki: 4", "typed by the user"]


@pytest.mark.parametrize(
    "lang", sorted(path.stem for path in LOCALES.glob("*.json") if path.stem != "en")
)
def test_every_shipped_locale_round_trips_every_string(lang):
    english = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
    english.pop("_meta")
    other = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
    other.pop("_meta", None)
    there = build_translation(english, other, english)
    back = build_translation(other, english, english)
    memory: dict[object, str] = {}
    for key, text in english.items():
        if "{" in text:
            continue
        shown = there(text, key, memory) or text
        assert (back(shown, key, memory) or shown) == text, key


def test_an_exact_label_beats_a_pattern_on_its_padding():
    french = {"title": "Nouvel arbre de focus", "count": "{count} focus"}
    german = {"title": "Neuer Fokusbaum", "count": "{count} Fokusse"}
    translate = build_translation(french, german, french)
    assert translate("  Nouvel arbre de focus") == "  Neuer Fokusbaum"
    assert translate("  12 focus") == "  12 Fokusse"


def _locale(name):
    return json.loads((LOCALES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("source", ["en", "fr", "de", "es", "zh_CN"])
@pytest.mark.parametrize("target", ["en", "fr", "de", "es", "zh_CN"])
def test_padded_labels_switch_to_their_own_key(source, target):
    english = _locale("en")
    old = {**english, **_locale(source)}
    new = {**english, **_locale(target)}
    translate = build_translation(old, new, english)
    wrong = []
    for key, text in old.items():
        if not isinstance(text, str) or "{" in text or not text.strip():
            continue
        # A label with padding of its own is shown as is; others get padding.
        probe = text if text != text.strip() else "  " + text
        # Any key that shows this text is a fair answer (Chinese uses one
        # text for a padded header and its title).
        keys = translate.exact[text] + translate.exact.get(probe, [])
        allowed = {new[k].strip() for k in keys}
        got = translate(probe, ("probe", key), {})
        if got is None or got.strip() not in allowed:
            wrong.append((key, got))
    assert not wrong
