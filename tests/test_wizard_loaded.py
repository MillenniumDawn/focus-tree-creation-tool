"""Editing a dynamic modifier or national spirit loaded from the mod."""

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.mod import ModIndex, ScanSettings
from hoi4cm.wizards import _loaded, _saves
from hoi4cm.wizards._generators import (
    build_national_spirit_output,
    render_dyn_mod_block,
)

MODIFIERS = """# Ukraine
UKR_first = {
	enable = { always = yes }
	icon = GFX_idea_first

	remove_trigger = { has_war = no } # gone in peace
	stability_factor = UKR_stability
	political_power_gain = 0.10 # a constant
}

UKR_second = {
	enable = { always = yes }
}
"""

IDEAS = """ideas = {
	country = {
		UKR_spirit = {
			picture = GFX_idea_ukr
			allowed_civil_war = { always = yes }
			research_bonus = { infantry = 0.1 }
			modifier = {
				stability_factor = 0.05 # small
				war_support_factor = 0.10
			}
		}
	}
}
"""


class _Edits:
    edit_ideas_file = ""
    edit_loc_file = ""
    edit_scripted_loc_file = ""


@pytest.fixture
def root(tmp_path):
    (tmp_path / "common" / "dynamic_modifiers").mkdir(parents=True)
    (tmp_path / "common" / "ideas").mkdir()
    return tmp_path


def _fields(constant="0.10"):
    return {
        "scope": "country",
        "icon": "GFX_idea_first",
        "enable": "always = yes",
        "mod_entries": [("stability_factor", "UKR_stability", "")],
        "const_lines": [f"political_power_gain = {constant}"],
    }


def _save_modifier(root, source, mid="UKR_first", **fields):
    results, errors = _saves.save_dyn_mod(
        ModIndex(),
        AppConfig(),
        _Edits(),
        str(root),
        mid=mid,
        name="First",
        desc="",
        source=source,
        **(fields or _fields()),
    )
    assert not errors
    return results


@pytest.fixture
def modifier(root):
    path = root / "common" / "dynamic_modifiers" / "99_UKR.txt"
    path.write_text(MODIFIERS, encoding="utf-8")
    block = render_dyn_mod_block(mid="UKR_first", **_fields())
    return path, _loaded.make_source(str(path), MODIFIERS, "UKR_first", block)


def test_a_loaded_modifier_goes_back_to_its_own_file(root, modifier):
    path, source = modifier
    results = _save_modifier(root, source)
    assert results[0][1] == "unchanged"
    assert path.read_text("utf-8") == MODIFIERS

    _save_modifier(root, source, **_fields("0.25"))
    assert path.read_text("utf-8") == MODIFIERS.replace("0.10", "0.25")
    assert [p.name for p in path.parent.iterdir()] == ["99_UKR.txt"]


def test_a_line_added_to_a_loaded_modifier_brings_no_heading(root):
    text = "UKR_first = {\n\tstability_factor = UKR_stability\n}\n"
    path = root / "common" / "dynamic_modifiers" / "99_UKR.txt"
    path.write_text(text, encoding="utf-8")
    fields = {**_fields(), "enable": "", "icon": "", "const_lines": []}
    block = render_dyn_mod_block(mid="UKR_first", **fields)
    source = _loaded.make_source(str(path), text, "UKR_first", block)
    fields["const_lines"] = ["political_power_gain = 0.1"]
    _save_modifier(root, source, **fields)
    assert path.read_text("utf-8") == text.replace(
        "UKR_stability", "UKR_stability\n\tpolitical_power_gain = 0.1"
    )


def test_a_modifier_is_not_tied_to_a_file_the_mod_does_not_have(root, modifier):
    path, source = modifier
    assert _loaded.source_file(source, "UKR_first", str(root)) == str(path)
    assert _loaded.source_file(source, "UKR_first", None) is None
    assert _loaded.source_file(source, "UKR_first", str(root / "common/ideas")) is None
    path.unlink()
    assert _loaded.source_file(source, "UKR_first", str(root)) is None


def test_a_modifier_loaded_through_a_link_goes_back_to_its_own_file(root, modifier):
    path, source = modifier
    link = root.with_name(f"{root.name}_link")
    try:
        link.symlink_to(root, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"directory symlinks are unavailable: {exc}")
    _save_modifier(link, source, **_fields("0.25"))
    assert path.read_text("utf-8") == MODIFIERS.replace("0.10", "0.25")


def test_a_loaded_modifier_adds_no_blank_text_or_second_icon(root, modifier):
    _path, source = modifier
    _results, errors = _saves.save_dyn_mod(
        ModIndex(),
        AppConfig(),
        _Edits(),
        str(root),
        mid="UKR_first",
        name="",
        desc="",
        source=source,
        **_fields(),
    )
    assert not errors
    assert not (root / "interface").exists()
    text = "".join(p.read_text("utf-8-sig") for p in root.rglob("*.yml"))
    assert "UKR_first" not in text


def test_a_loaded_modifier_declares_a_new_icon(root, modifier):
    _path, source = modifier
    _save_modifier(root, source, **{**_fields(), "icon": "GFX_idea_fir"})
    sprites = (root / "interface" / "ideas.gfx").read_text("utf-8")
    assert '"GFX_idea_fir"' in sprites


def test_a_renamed_modifier_becomes_a_new_one_with_the_same_script(root, modifier):
    path, source = modifier
    _save_modifier(root, source, mid="UKR_copy")
    assert path.read_text("utf-8") == MODIFIERS
    copy = (path.parent / "UKR_copy.txt").read_text("utf-8")
    assert copy.startswith("UKR_copy = {")
    assert "remove_trigger = { has_war = no } # gone in peace" in copy


def test_a_save_keeps_what_changed_in_the_file_since_loading(root, modifier):
    path, source = modifier
    changed = MODIFIERS.replace("has_war = no", "has_war = yes").replace(
        "\tpolitical_power_gain", "\twar_support_factor = 0.1\n\tpolitical_power_gain"
    )
    path.write_text(changed, encoding="utf-8")
    _save_modifier(root, source, **_fields("0.25"))
    assert path.read_text("utf-8") == changed.replace("0.10", "0.25")


def test_a_modifier_from_another_mod_is_saved_as_a_new_file(root, modifier, tmp_path):
    path, source = modifier
    other = tmp_path / "other"
    other.mkdir()
    _save_modifier(other, source)
    assert path.read_text("utf-8") == MODIFIERS
    assert (other / "common" / "dynamic_modifiers" / "UKR_first.txt").is_file()


def test_a_loaded_spirit_is_updated_in_place(root):
    path = root / "common" / "ideas" / "Ukraine.txt"
    path.write_bytes(IDEAS.replace("\n", "\r\n").encode())

    def output(stability):
        return build_national_spirit_output(
            mod_id="UKR_spirit",
            picture="GFX_idea_ukr",
            ai_factor="1",
            modifiers=[
                {"key": "stability_factor", "value": stability},
                {"key": "war_support_factor", "value": "0.10"},
            ],
        )

    source = _loaded.make_source(str(path), IDEAS, "UKR_spirit", output("0.05"))

    def save(stability):
        shown = _loaded.apply_source(source, output(stability), "UKR_spirit")
        assert "research_bonus = { infantry = 0.1 }" in shown
        saved, warnings, errs = _saves.save_spirit(
            ModIndex(),
            AppConfig(),
            _Edits(),
            str(root),
            str(path),
            sid="UKR_spirit",
            slot="country",
            ideas_block=shown.split("# LOCALISATION")[0],
            loc_name="",
            loc_desc="",
            source=source,
        )
        assert not errs
        assert warnings == ["Localisation keys already present — skipped."]
        return any("Ukraine.txt" in entry for entry in saved)

    assert not save("0.05")
    assert path.read_bytes() == IDEAS.replace("\n", "\r\n").encode()
    assert save("0.20")
    expected = IDEAS.replace("0.05 # small", "0.20 # small").replace("\n", "\r\n")
    assert path.read_bytes() == expected.encode()


@pytest.mark.parametrize("raw", ["", "{", "[]", '{"file": "x"}'])
def test_a_damaged_source_is_ignored(raw, tmp_path):
    assert _loaded.read_source(raw) is None
    assert _loaded.apply_source(raw, "A = { }", "A") == "A = { }"
    assert _loaded.source_file(raw, "A", str(tmp_path)) is None


def test_a_missing_or_unclosed_block_gives_no_source():
    assert _loaded.make_source("x.txt", "A = {", "A", "A = { }") == ""
    assert _loaded.make_source("x.txt", "# A = { }", "A", "A = { }") == ""


def _save_new_modifier(root):
    """Save a modifier with the icon ``GFX_idea_first`` and return ideas.gfx."""
    index = ModIndex()
    index.scan(str(root), ScanSettings(use_cache=False))
    _results, errors = _saves.save_dyn_mod(
        index,
        AppConfig(),
        _Edits(),
        str(root),
        mid="UKR_new",
        name="New",
        desc="",
        **_fields(),
    )
    assert not errors
    gfx = root / "interface" / "ideas.gfx"
    return gfx.read_text(encoding="utf-8") if gfx.exists() else None


def test_a_new_modifier_does_not_redeclare_an_icon_of_the_mod(root):
    (root / "interface").mkdir()
    (root / "interface" / "UKR.gfx").write_text(
        'spriteTypes = { spriteType = { name = "GFX_idea_first" '
        'texturefile = "gfx/interface/ukr/first.dds" } }\n'
    )
    assert _save_new_modifier(root) is None


def test_a_new_modifier_declares_its_icon_where_the_picture_is(root):
    icon = root / "gfx" / "interface" / "ideas" / "UKR" / "first.png"
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"icon")

    gfx = _save_new_modifier(root)

    assert gfx is not None
    assert 'name = "GFX_idea_first"' in gfx
    assert 'texturefile = "gfx/interface/ideas/UKR/first.png"' in gfx


def test_a_new_modifier_expects_an_icon_that_is_missing_in_the_ideas_folder(root):
    gfx = _save_new_modifier(root)

    assert gfx is not None
    assert 'texturefile = "gfx/interface/ideas/first.dds"' in gfx
