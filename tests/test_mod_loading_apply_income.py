"""Headless integration for ModLoadingMixin._apply_md_additional_income.

Covers the three MD money-system files that the Additional Income wizard
touches atomically via WorkspaceFiles. Previous smokes only proved the
prompt dialog builds; these pin the file-transform contracts that actually
ship to the mod.
"""

from __future__ import annotations

import os
import re

import pytest
from ui_fakes import AppFake

from hoi4cm.mod import scan_cache as scan_cache_mod


@pytest.fixture(autouse=True)
def isolate_scan_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(scan_cache_mod, "STATE_DIR", str(tmp_path / "scan_cache"))


def _md_app(
    root: str | None, *, loaded: bool = True, language: str = "english"
) -> AppFake:
    app = AppFake()
    app.index.root = root
    app.index.loaded = loaded
    app.index.is_md = loaded
    app.app_config.loc_language = language
    return app


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _money_system_with_block(root: str) -> str:
    p = os.path.join(root, "common", "scripted_effects", "00_money_system.txt")
    _write(p, "calculate_additional_income_rate = {\n\t# existing\n}\n")
    return p


def _money_system_without_block(root: str) -> str:
    p = os.path.join(root, "common", "scripted_effects", "00_money_system.txt")
    _write(p, "# no block here\n")
    return p


def test_apply_income_injects_into_money_system_fixed(tmp_path):
    root = str(tmp_path)
    app = _md_app(root)
    p = _money_system_with_block(root)
    app.index.md_money_system_file = p
    # ensure the other two files exist so the method doesn't create them
    sloc = os.path.join(
        root, "common", "scripted_localisation", "money_scripted_localization.txt"
    )
    _write(sloc, "")
    app.index.md_money_scripted_loc_file = sloc
    yml = os.path.join(root, "localisation", "english", "MD_money_l_english.yml")
    _write(yml, 'l_english:\n ADDITIONAL_INCOME_REVENUES_TOOLTIP: "base"\n')
    app.index.md_money_yml_file = yml

    saved, errs = app._apply_md_additional_income(
        "TAG_spirit", "var_test", "0.5", "TAG_spirit_tt", formula_type="fixed"
    )
    assert not errs
    assert any("00_money_system" in s for s in saved)
    txt = _read(p)
    assert "has_idea = TAG_spirit" in txt
    assert "set_variable = { var_test = 0.5 }" in txt
    assert "additional_income_rate = var_test" in txt


def test_apply_income_preserves_latin1_bytes_around_insertion(tmp_path):
    root = str(tmp_path)
    app = _md_app(root)
    p = os.path.join(root, "common", "scripted_effects", "00_money_system.txt")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    prefix = b"header = 1\r\ncalculate_additional_income_rate = {\r\n\t# caf\xe9\r\n"
    suffix = b"}\r\nfooter = 2\r\n"
    original = prefix + suffix
    with open(p, "wb") as fh:
        fh.write(original)
    app.index.md_money_system_file = p
    sloc = os.path.join(
        root, "common", "scripted_localisation", "money_scripted_localization.txt"
    )
    _write(sloc, "")
    app.index.md_money_scripted_loc_file = sloc
    yml = os.path.join(root, "localisation", "english", "MD_money_l_english.yml")
    yml_original = b"l_english:\r\n # caf\xe9\r\n"
    os.makedirs(os.path.dirname(yml), exist_ok=True)
    with open(yml, "wb") as fh:
        fh.write(yml_original)
    app.index.md_money_yml_file = yml

    saved, errs = app._apply_md_additional_income(
        "TAG_spirit", "var_test", "0.5", "TAG_spirit_tt"
    )

    assert not errs
    with open(p, "rb") as fh:
        updated = fh.read()
    assert b"caf\xe9" in updated
    assert b"\xef\xbf\xbd" not in updated
    insertion_point = original.index(b"}")
    assert updated.startswith(original[:insertion_point])
    assert updated.endswith(original[insertion_point:])
    inserted = updated[len(original[:insertion_point]) : -len(suffix)]
    assert b"\n" in inserted
    assert b"\n" not in inserted.replace(b"\r\n", b"")
    with open(yml, "rb") as fh:
        updated_yml = fh.read()
    assert updated_yml.startswith(yml_original)
    assert b"caf\xe9" in updated_yml
    assert b"ADDITIONAL_INCOME_REVENUES_TOOLTIP" in updated_yml
    assert b"\n" not in updated_yml.replace(b"\r\n", b"")


def test_apply_income_gdp_pct_and_population(tmp_path):
    root = str(tmp_path)
    app = _md_app(root)
    for formula, expected in [
        ("gdp_pct", "gdp_total"),
        ("population", "population_total"),
    ]:
        p = _money_system_with_block(root)
        app.index.md_money_system_file = p
        sloc = os.path.join(
            root, "common", "scripted_localisation", "money_scripted_localization.txt"
        )
        _write(sloc, "")
        app.index.md_money_scripted_loc_file = sloc
        yml = os.path.join(root, "localisation", "english", "MD_money_l_english.yml")
        _write(yml, 'l_english:\n ADDITIONAL_INCOME_REVENUES_TOOLTIP: "x"\n')
        app.index.md_money_yml_file = yml
        saved, errs = app._apply_md_additional_income(
            f"ID_{formula}", f"var_{formula}", "1.0", "tt", formula_type=formula
        )
        assert not errs
        txt = _read(p)
        assert expected in txt
        assert f"var_{formula}" in txt


def test_apply_income_idempotent_skips_duplicate(tmp_path):
    root = str(tmp_path)
    app = _md_app(root)
    p = _money_system_with_block(root)
    app.index.md_money_system_file = p
    sloc = os.path.join(
        root, "common", "scripted_localisation", "money_scripted_localization.txt"
    )
    _write(sloc, "")
    app.index.md_money_scripted_loc_file = sloc
    yml = os.path.join(root, "localisation", "english", "MD_money_l_english.yml")
    _write(yml, 'l_english:\n ADDITIONAL_INCOME_REVENUES_TOOLTIP: "x"\n')
    app.index.md_money_yml_file = yml
    app._apply_md_additional_income("TAG_spirit", "var_test", "0.5", "tt")
    saved2, errs2 = app._apply_md_additional_income(
        "TAG_spirit", "var_test", "0.5", "tt"
    )
    assert not errs2
    assert any("already contains" in s for s in saved2)
    txt = _read(p)
    assert txt.count("has_idea = TAG_spirit") == 1


def test_apply_income_compares_whole_ids(tmp_path):
    root = str(tmp_path)
    app = _md_app(root)
    app.index.md_money_system_file = _money_system_with_block(root)

    for idea in ("UKR_grain_deal_2", "UKR_grain_deal", "UKR_grain_deal"):
        _saved, errs = app._apply_md_additional_income(
            idea, "UKR_other_income", "0.05", f"{idea}_TT"
        )
        assert not errs

    effect = _read(app.index.md_money_system_file)
    texts = _read(app.index.md_money_scripted_loc_file)
    tooltip = _read(app.index.md_money_yml_file)
    for idea in ("UKR_grain_deal_2", "UKR_grain_deal"):
        assert effect.count(f"has_idea = {idea} }}") == 1
        assert texts.count(f"name = additional_income_summary_{idea}\n") == 1
    assert (
        '"[additional_income_summary_UKR_grain_deal_2]'
        '[additional_income_summary_UKR_grain_deal]"'
    ) in tooltip


def test_apply_income_missing_block_reports_error(tmp_path):
    root = str(tmp_path)
    app = _md_app(root)
    p = _money_system_without_block(root)
    app.index.md_money_system_file = p
    sloc = os.path.join(
        root, "common", "scripted_localisation", "money_scripted_localization.txt"
    )
    _write(sloc, "")
    app.index.md_money_scripted_loc_file = sloc
    yml = os.path.join(root, "localisation", "english", "MD_money_l_english.yml")
    _write(yml, 'l_english:\n ADDITIONAL_INCOME_REVENUES_TOOLTIP: "x"\n')
    app.index.md_money_yml_file = yml
    saved, errs = app._apply_md_additional_income("TAG_spirit", "var_test", "0.5", "tt")
    assert any("Could not find" in e for e in errs)


def test_apply_income_no_mod_loaded(tmp_path):
    app = _md_app(None, loaded=False)
    saved, errs = app._apply_md_additional_income("TAG_spirit", "var_test", "0.5", "tt")
    assert saved == []
    assert any("No mod loaded" in e for e in errs)


def test_apply_income_creates_missing_sloc_and_yml(tmp_path):
    root = str(tmp_path)
    app = _md_app(root)
    p = _money_system_with_block(root)
    app.index.md_money_system_file = p
    # do not create sloc/yml beforehand — let the method create them
    app.index.md_money_scripted_loc_file = ""
    app.index.md_money_yml_file = ""
    # ensure scan finds nothing
    app.index.rescan_md_money(app.app_config.loc_language)
    saved, errs = app._apply_md_additional_income(
        "NEW_spirit", "var_new", "2.0", "NEW_tt"
    )
    assert not errs
    sloc = os.path.join(
        root, "common", "scripted_localisation", "money_scripted_localization.txt"
    )
    yml = os.path.join(root, "localisation", "english", "MD_money_l_english.yml")
    assert os.path.isfile(sloc)
    assert os.path.isfile(yml)
    assert "additional_income_summary_NEW_spirit" in _read(sloc)
    assert "[additional_income_summary_NEW_spirit]" in _read(yml)


def test_apply_income_creates_configured_language_yml(tmp_path):
    root = str(tmp_path)
    app = _md_app(root, language="french")
    app.index.md_money_system_file = _money_system_with_block(root)
    app.index.md_money_scripted_loc_file = ""
    app.index.md_money_yml_file = ""

    saved, errs = app._apply_md_additional_income(
        "NEW_spirit", "var_new", "2.0", "NEW_tt"
    )

    yml = os.path.join(root, "localisation", "french", "MD_money_l_french.yml")
    assert not errs
    assert any("MD_money_l_french.yml" in path for path in saved)
    assert _read(yml).startswith("\ufeffl_french:\n")


def test_apply_income_appends_to_existing_tooltip(tmp_path):
    root = str(tmp_path)
    app = _md_app(root)
    p = _money_system_with_block(root)
    app.index.md_money_system_file = p
    sloc = os.path.join(
        root, "common", "scripted_localisation", "money_scripted_localization.txt"
    )
    _write(sloc, "")
    app.index.md_money_scripted_loc_file = sloc
    yml = os.path.join(root, "localisation", "english", "MD_money_l_english.yml")
    _write(yml, 'l_english:\n ADDITIONAL_INCOME_REVENUES_TOOLTIP: "first line"\n')
    app.index.md_money_yml_file = yml
    app._apply_md_additional_income("SPIRIT_A", "var_a", "0.1", "tt_a")
    app._apply_md_additional_income("SPIRIT_B", "var_b", "0.2", "tt_b")
    txt = _read(yml)
    assert "[additional_income_summary_SPIRIT_A]" in txt
    assert "[additional_income_summary_SPIRIT_B]" in txt


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("terminated", [False, True])
@pytest.mark.parametrize("encoding", ["utf-8-sig", "latin-1"])
@pytest.mark.parametrize("path_kind", ["wizard_tooltip", "money_tooltip"])
def test_income_localisation_append_separates_entries(
    tmp_path, newline, terminated, encoding, path_kind
):
    from hoi4cm.focus_tree.loc import parse_loc_values
    from hoi4cm.wizards.additional_income import _save_tooltip_localisation

    root = str(tmp_path)
    app = _md_app(root)
    path = tmp_path / "localisation" / "english" / "MD_money_l_english.yml"
    path.parent.mkdir(parents=True)
    original_text = f'l_english:{newline} OLD: "Café"' + (newline if terminated else "")
    original = original_text.encode(encoding)
    path.write_bytes(original)
    if path_kind == "wizard_tooltip":
        app.edit_loc_file = str(path)
        result = _save_tooltip_localisation(app, "TAG_spirit", "TAG_tt", "Tip")
        assert not any(line.startswith("❌") for line in result)
        key = "TAG_tt"
    else:
        app.index.md_money_system_file = _money_system_with_block(root)
        sloc = tmp_path / "common" / "scripted_localisation" / "money.txt"
        sloc.parent.mkdir(parents=True)
        sloc.write_text("", encoding="utf-8")
        app.index.md_money_scripted_loc_file = str(sloc)
        app.index.md_money_yml_file = str(path)
        _saved, errors = app._apply_md_additional_income(
            "TAG_spirit", "var_test", "0.5", "TAG_tt"
        )
        assert not errors
        key = "ADDITIONAL_INCOME_REVENUES_TOOLTIP"
    after = path.read_bytes()
    assert after.startswith(original)
    assert after.count(b"\xef\xbb\xbf") == (1 if encoding == "utf-8-sig" else 0)
    text = after.decode(encoding)
    assert text.startswith(original_text + ("" if terminated else newline))
    assert key in parse_loc_values(text)
    if newline == "\r\n":
        assert "\n" not in text.replace("\r\n", "")
    else:
        assert "\r" not in text


def test_wizard_tooltip_existing_key_is_unchanged(tmp_path):
    from hoi4cm.wizards.additional_income import _save_tooltip_localisation

    app = _md_app(str(tmp_path))
    path = tmp_path / "existing.yml"
    original = b'l_english:\n TAG_tt:0 "Keep me"'
    path.write_bytes(original)
    app.edit_loc_file = str(path)
    assert not _save_tooltip_localisation(app, "TAG_spirit", "TAG_tt", "Keep me\n")
    (note,) = _save_tooltip_localisation(app, "TAG_spirit", "TAG_tt", "Tip\n")
    assert note.startswith("⚠ 'TAG_tt' has another text")
    assert path.read_bytes() == original


def test_wizard_tooltip_is_not_defined_a_second_time_in_another_file(tmp_path):
    from hoi4cm.wizards.additional_income import _save_tooltip_localisation

    app = _md_app(str(tmp_path))
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    (folder / "MD_money_l_english.yml").write_bytes(b'l_english:\n TAG_tt: "Mine\\n"\n')

    result = _save_tooltip_localisation(app, "TAG_spirit", "TAG_tt", "Tip\n")

    assert ["another text" in line for line in result] == [True]
    assert [path.name for path in folder.iterdir()] == ["MD_money_l_english.yml"]


@pytest.mark.parametrize("indent", ["", " "])
@pytest.mark.parametrize("version", ["", "0"])
def test_wizard_tooltip_existing_keys_keep_one_definition(tmp_path, version, indent):
    from hoi4cm.wizards.additional_income import _save_tooltip_localisation

    app = _md_app(str(tmp_path))
    path = tmp_path / "existing.yml"
    original = f'l_english:\n{indent}TAG_a:{version} "Keep A"\n'.encode()
    path.write_bytes(original)
    app.edit_loc_file = str(path)

    # TAG_a exists, TAG_b and TAG_c are new, then TAG_b and TAG_a repeat.
    for key in ("TAG_a", "TAG_b", "TAG_c", "TAG_b", "TAG_a"):
        result = _save_tooltip_localisation(app, "TAG_spirit", key, f"Tip {key}")
        assert not any(line.startswith("❌") for line in result)

    raw = path.read_bytes().decode("utf-8")
    assert raw == original.decode() + ' TAG_b: "Tip TAG_b"\n TAG_c: "Tip TAG_c"\n'
    for key in ("TAG_a", "TAG_b", "TAG_c"):
        assert len(re.findall(rf"^ ?{key}:", raw, re.MULTILINE)) == 1


@pytest.mark.parametrize("version", ["", "0"])
def test_apply_income_unversioned_tooltip_key_keeps_one_definition(tmp_path, version):
    root = str(tmp_path)
    app = _md_app(root)
    app.index.md_money_system_file = _money_system_with_block(root)
    sloc = os.path.join(
        root, "common", "scripted_localisation", "money_scripted_localization.txt"
    )
    _write(sloc, "")
    app.index.md_money_scripted_loc_file = sloc
    yml = os.path.join(root, "localisation", "english", "MD_money_l_english.yml")
    head = f"l_english:\n ADDITIONAL_INCOME_REVENUES_TOOLTIP:{version} "
    _write(yml, head + '"base"\n')
    app.index.md_money_yml_file = yml

    # Two different additions, then the first one again.
    for idea, var in [
        ("SPIRIT_A", "var_a"),
        ("SPIRIT_B", "var_b"),
        ("SPIRIT_A", "var_a"),
    ]:
        _saved, errs = app._apply_md_additional_income(idea, var, "0.1", f"tt_{idea}")
        assert not errs

    raw = _read(yml)
    assert raw == head + (
        '"base\\n[additional_income_summary_SPIRIT_A]'
        '[additional_income_summary_SPIRIT_B]"\n'
    )
    assert len(re.findall(r"^ ADDITIONAL_INCOME_REVENUES_TOOLTIP:", raw, re.M)) == 1
    sloc_raw = _read(sloc)
    for idea in ("SPIRIT_A", "SPIRIT_B"):
        assert raw.count(f"[additional_income_summary_{idea}]") == 1
        assert sloc_raw.count(f"name = additional_income_summary_{idea}\n") == 1


def test_wizard_tooltip_creates_file_and_reports_missing_selection(tmp_path):
    from hoi4cm.wizards.additional_income import _save_tooltip_localisation

    app = _md_app(str(tmp_path))
    app.edit_loc_file = str(tmp_path / "missing.yml")
    errors = _save_tooltip_localisation(app, "TAG_spirit", "TAG_tt", "Tip")
    assert any("no longer exists" in error for error in errors)
    assert not os.path.exists(app.edit_loc_file)
    app.edit_loc_file = ""
    result = _save_tooltip_localisation(app, "TAG_spirit", "TAG_tt", "Tip")
    target = tmp_path / "localisation" / "english" / "TAG_spirit_l_english.yml"
    path = os.path.join("localisation", "english", "TAG_spirit_l_english.yml")
    assert result == [f"✅ {path}  (+1 keys)"]
    assert target.read_bytes().startswith(b"\xef\xbb\xbfl_english:\n TAG_tt:")


class _Var:
    def __init__(self, value):
        self._value = value

    def get(self):
        return self._value


def test_wizard_tooltip_custom_text_round_trips(tmp_path):
    from hoi4cm.focus_tree.loc import parse_loc_values
    from hoi4cm.wizards.additional_income import (
        _save_tooltip_localisation,
        collect_additional_income_state,
    )

    entered = ' Café "quoted" 収入 +5% '
    state = collect_additional_income_state({"tooltip_text": _Var(entered)})
    assert state["tooltip_text"] == entered.strip()

    app = _md_app(str(tmp_path))
    path = tmp_path / "custom.yml"
    path.write_bytes(b'\xef\xbb\xbfl_english:\n OLD: "Keep"\n')
    app.edit_loc_file = str(path)
    result = _save_tooltip_localisation(
        app, "TAG_spirit", "TAG_tt", state["tooltip_text"]
    )
    assert not any(line.startswith("❌") for line in result)
    values = parse_loc_values(path.read_text(encoding="utf-8-sig"))
    assert values == {"OLD": "Keep", "TAG_tt": entered.strip()}


@pytest.mark.parametrize("version", ["", "0"])
def test_apply_income_targets_exact_tooltip_key(tmp_path, version):
    root = str(tmp_path)
    app = _md_app(root)
    app.index.md_money_system_file = _money_system_with_block(root)
    sloc = os.path.join(root, "common", "scripted_localisation", "money.txt")
    _write(sloc, "")
    app.index.md_money_scripted_loc_file = sloc
    yml = os.path.join(root, "localisation", "english", "MD_money_l_english.yml")
    app.index.md_money_yml_file = yml
    suffix_key = ' X_ADDITIONAL_INCOME_REVENUES_TOOLTIP: "Do not edit"\n'
    target = f'\tADDITIONAL_INCOME_REVENUES_TOOLTIP:{version} "Keep \\"quotes\\""'
    _write(yml, f"l_english:\n{suffix_key}{target}\n")

    _saved, errs = app._apply_md_additional_income(
        "TAG_spirit", "var_test", "0.5", "TAG_spirit_tt"
    )

    assert not errs
    assert _read(yml) == (
        f"l_english:\n{suffix_key}{target[:-1]}"
        '\\n[additional_income_summary_TAG_spirit]"\n'
    )
