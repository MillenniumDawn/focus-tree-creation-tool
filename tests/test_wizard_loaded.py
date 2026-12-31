"""Editing a dynamic modifier or national spirit loaded from the mod."""

import os

import pytest

from hoi4cm.core.app_config import AppConfig
from hoi4cm.mod import ModIndex, ScanSettings, WorkspaceFiles
from hoi4cm.wizards import _loaded, _saves
from hoi4cm.wizards._generators import (
    build_national_spirit_output,
    file_script,
    name_and_desc,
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


def _fail_to_write(monkeypatch, ending):
    """Raise an error for each file whose path has this ending."""
    write = WorkspaceFiles.write_text

    def fail(self, target, *args, **kwargs):
        if str(target).endswith(ending):
            raise OSError("disk full")
        write(self, target, *args, **kwargs)

    monkeypatch.setattr(WorkspaceFiles, "write_text", fail)


def _save_modifier(root, source, mid="UKR_first", **fields):
    results, errors = _saves.save_dyn_mod(
        ModIndex(),
        AppConfig(),
        _Edits(),
        str(root),
        mid=mid,
        source=source,
        **{"name": "First", "desc": "", **_fields(), **fields},
    )
    assert not errors
    return results


@pytest.fixture
def modifier(root):
    path = root / "common" / "dynamic_modifiers" / "99_UKR.txt"
    path.write_text(MODIFIERS, encoding="utf-8")
    block = render_dyn_mod_block(mid="UKR_first", **_fields())
    return path, _loaded.make_source(
        str(path), MODIFIERS, "UKR_first", block, name_and_desc("UKR_first", "", "")
    )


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
    source = _loaded.make_source(str(path), text, "UKR_first", block, [])
    fields["const_lines"] = ["political_power_gain = 0.1"]
    _save_modifier(root, source, **fields)
    assert path.read_text("utf-8") == text.replace(
        "UKR_stability", "UKR_stability\n\tpolitical_power_gain = 0.1"
    )


def test_a_modifier_is_not_tied_to_a_file_the_mod_does_not_have(root, modifier):
    path, source = modifier

    def source_file(mod_root):
        return _loaded.source_file("dynamic modifier", source, "UKR_first", mod_root)

    assert source_file(str(root)) == str(path)
    assert source_file(None) is None
    assert source_file(str(root / "common/ideas")) is None
    path.unlink()
    assert source_file(str(root)) is None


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
    _save_modifier(root, source, name="")
    assert not (root / "interface").exists()
    text = "".join(p.read_text("utf-8-sig") for p in root.rglob("*.yml"))
    assert "UKR_first" not in text


def test_a_loaded_modifier_declares_a_new_icon(root, modifier):
    _path, source = modifier
    _save_modifier(root, source, icon="GFX_idea_fir")
    assert '"GFX_idea_fir"' in _new_icon_file(root).read_text("utf-8")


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


def test_later_saves_keep_what_others_added_to_a_modifier(root, modifier):
    """Here to a condition that the user edits as well. The form doesn't show it."""
    path, source = modifier
    theirs = MODIFIERS.replace(
        "{ always = yes }", "{\n\t\talways = yes\n\t\thas_war = no\n\t}", 1
    )
    path.write_text(theirs, encoding="utf-8")
    sources = [source]
    fields = _fields("0.25")
    _save_modifier(root, source, on_saved=sources.append, **fields)
    assert path.read_text("utf-8") == theirs.replace("0.10", "0.25")

    fields["enable"] = "always = yes\nis_major = yes"
    _save_modifier(root, sources[-1], **fields)

    both = theirs.replace("yes\n\t\thas", "yes\n\t\tis_major = yes\n\t\thas")
    assert path.read_text("utf-8") == both.replace("0.10", "0.25")


def test_a_modifier_from_another_mod_is_saved_as_a_new_file(root, modifier, tmp_path):
    path, source = modifier
    other = tmp_path / "other"
    other.mkdir()
    _save_modifier(other, source)
    assert path.read_text("utf-8") == MODIFIERS
    assert (other / "common" / "dynamic_modifiers" / "UKR_first.txt").is_file()


def test_a_loaded_modifier_keeps_the_texts_others_changed(root, modifier):
    path, _source = modifier
    texts = root / "localisation" / "english" / "UKR_l_english.yml"
    texts.parent.mkdir(parents=True)
    theirs = 'l_english:\n UKR_first: "Their name"\n UKR_first_desc: "Their text"\n'
    texts.write_text(theirs, "utf-8-sig")
    block = render_dyn_mod_block(mid="UKR_first", **_fields())
    known = name_and_desc("UKR_first", "Name", "Text")
    source = _loaded.make_source(str(path), MODIFIERS, "UKR_first", block, known)

    results = _save_modifier(root, source, name="Name", desc="My text")

    assert (
        f"{texts.relative_to(root)}  (1 text updated)",
        "texts",
        "",
    ) in results
    assert texts.read_text("utf-8-sig") == theirs.replace("Their text", "My text")


def test_a_modifier_that_could_not_be_written_is_saved_the_next_time(
    root, modifier, monkeypatch
):
    path, source = modifier
    sources = [source]

    def save():
        return _saves.save_dyn_mod(
            ModIndex(),
            AppConfig(),
            _Edits(),
            str(root),
            mid="UKR_first",
            name="First",
            desc="",
            source=sources[-1],
            on_saved=sources.append,
            **_fields("0.25"),
        )[1]

    with monkeypatch.context() as patch:
        _fail_to_write(patch, "99_UKR.txt")
        assert "disk full" in save()[0]
    assert path.read_text("utf-8") == MODIFIERS

    assert not save()
    assert path.read_text("utf-8") == MODIFIERS.replace("0.10", "0.25")
    assert [p.name for p in path.parent.iterdir()] == ["99_UKR.txt"]


def test_a_new_modifier_is_updated_by_its_next_save(root):
    sources = [""]
    tooltip = [("stability_factor", "UKR_stability", "UKR_stability_tt")]
    for name in ("First", "Second"):
        _save_modifier(
            root,
            sources[-1],
            "UKR_new",
            name=name,
            mod_entries=tooltip,
            on_saved=sources.append,
        )
    path = root / "localisation" / "english" / "UKR_new_l_english.yml"
    assert path.read_text("utf-8-sig") == (
        'l_english:\n UKR_new: "Second"\n UKR_new_desc: ""\n'
        ' modifies_dynamic_modifier_tt: "Modifies $MODIFIER$"\n'
        ' UKR_stability_tt: "Stability Factor"\n'
    )


def _spirit_output(stability="0.05", spirit_id="UKR_spirit"):
    return build_national_spirit_output(
        mod_id=spirit_id,
        picture="GFX_idea_ukr",
        ai_factor="1",
        modifiers=[
            {"key": "stability_factor", "value": stability},
            {"key": "war_support_factor", "value": "0.10"},
        ],
    )


class _SpiritForm:
    """What the National Spirit window keeps between two saves."""

    def __init__(self, root, path, spirit_id="UKR_spirit", source=""):
        self.root = root
        self.path = path
        self.spirit_id = spirit_id
        self.source = source

    def tie(self, source):
        self.source = source

    def save(self, stability="0.05", name="", desc=""):
        output = _spirit_output(stability, self.spirit_id)
        return _saves.save_spirit(
            ModIndex(),
            AppConfig(),
            _Edits(),
            str(self.root),
            str(self.path),
            sid=self.spirit_id,
            slot="country",
            rendered=file_script(output),
            loc_name=name,
            loc_desc=desc,
            source=self.source,
            on_saved=self.tie,
        )


def test_a_loaded_spirit_is_updated_in_place(root):
    path = root / "common" / "ideas" / "Ukraine.txt"
    path.write_bytes(IDEAS.replace("\n", "\r\n").encode())
    source = _loaded.make_source(str(path), IDEAS, "UKR_spirit", _spirit_output(), [])
    form = _SpiritForm(root, path, source=source)

    assert form.save() == ([], [], [])
    assert path.read_bytes() == IDEAS.replace("\n", "\r\n").encode()

    for stability in ("0.20", "0.30", "0.05"):
        saved, warnings, errs = form.save(stability)
        assert [os.path.basename(line) for line in saved] == [
            "Ukraine.txt  (spirit updated)"
        ]
        assert not [*warnings, *errs]
        expected = IDEAS.replace("0.05 # small", f"{stability} # small")
        assert path.read_bytes() == expected.replace("\n", "\r\n").encode()


def test_a_save_remembers_a_spirit_without_what_others_changed(root):
    """The form doesn't show that, so the next edit would undo it."""
    path = root / "common" / "ideas" / "Ukraine.txt"
    source = _loaded.make_source(str(path), IDEAS, "UKR_spirit", _spirit_output(), [])
    form = _SpiritForm(root, path, source=source)
    theirs = IDEAS.replace("always = yes", "always = no")
    path.write_text(theirs, encoding="utf-8")

    form.save("0.20")

    assert path.read_text("utf-8") == theirs.replace("0.05 #", "0.20 #")
    remembered = _loaded.read_source(form.source)
    assert remembered and remembered["text"] in IDEAS.replace("0.05 #", "0.20 #")


@pytest.mark.parametrize("ideas", [None, IDEAS])
def test_a_new_spirit_is_updated_by_its_next_save(root, ideas):
    path = root / "common" / "ideas" / "Ukraine.txt"
    if ideas:
        path.write_text(ideas, encoding="utf-8")
    form = _SpiritForm(root, path, "UKR_new")
    form.save("0.1", "First")
    first = path.read_text("utf-8")
    assert first.count("stability_factor = 0.1\n") == 1

    _saved, warnings, errs = form.save("0.2", "Second", "Text")

    assert not [*warnings, *errs]
    assert path.read_text("utf-8") == first.replace("= 0.1\n", "= 0.2\n")
    texts = root / "localisation" / "english" / "UKR_new_l_english.yml"
    assert texts.read_text("utf-8-sig") == (
        'l_english:\n UKR_new: "Second"\n UKR_new_desc: "Text"\n'
    )


SPIRIT = """		UKR_new = {
			picture = ukr
			allowed_civil_war = { always = yes }
			modifier = {
				stability_factor = 0.05
				war_support_factor = 0.10
			}
			ai_will_do = { factor = 1 }
		}
"""


@pytest.mark.parametrize(
    ("ideas", "expected"),
    [
        (IDEAS, IDEAS.replace("\n\t}\n}", f"\n\n{SPIRIT}\t}}\n}}")),
        (
            "ideas = {\n\tcountry = { }\n}\n",
            f"ideas = {{\n\tcountry = {{ \n{SPIRIT}\t}}\n}}\n",
        ),
    ],
)
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_a_new_spirit_is_added_at_the_end_of_its_slot(root, ideas, expected, newline):
    path = root / "common" / "ideas" / "Ukraine.txt"
    path.write_bytes(ideas.replace("\n", newline).encode())
    _SpiritForm(root, path, "UKR_new").save()
    assert path.read_bytes() == expected.replace("\n", newline).encode()


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_a_spirit_whose_slot_a_file_does_not_have_brings_it_along(root, newline):
    path = root / "common" / "ideas" / "Ukraine.txt"
    ideas = "ideas = {\n\thidden_ideas = {\n\t}\n}"
    path.write_bytes(ideas.replace("\n", newline).encode())
    _SpiritForm(root, path, "UKR_new").save()
    text = path.read_bytes().decode()
    assert text.count("\n") == text.count(newline)
    text = text.replace(newline, "\n")
    assert text.startswith(f"{ideas}\n\n")
    assert f"\nideas = {{\n\tcountry = {{\n{SPIRIT}\t}}\n}}\n" in text


@pytest.mark.parametrize("failing", [".txt", ".yml"])
def test_a_spirit_that_could_not_be_written_is_saved_the_next_time(
    root, monkeypatch, failing
):
    path = root / "common" / "ideas" / "Ukraine.txt"
    texts = root / "localisation" / "english" / "UKR_l_english.yml"
    texts.parent.mkdir(parents=True)
    path.write_text(IDEAS, encoding="utf-8")
    texts.write_text('l_english:\n UKR_spirit: "Old name"\n', "utf-8-sig")
    source = _loaded.make_source(
        str(path),
        IDEAS,
        "UKR_spirit",
        _spirit_output(),
        name_and_desc("UKR_spirit", "Old name", ""),
    )
    form = _SpiritForm(root, path, source=source)

    with monkeypatch.context() as patch:
        _fail_to_write(patch, failing)
        assert "disk full" in form.save("0.2", "New name")[2][0]

    assert form.save("0.2", "New name")[1:] == ([], [])
    assert path.read_text("utf-8") == IDEAS.replace("0.05", "0.2")
    assert texts.read_text("utf-8-sig") == 'l_english:\n UKR_spirit: "New name"\n'


def test_the_texts_of_a_record_are_known_when_its_file_has_another_name(root):
    path = root / "common" / "ideas" / "gone.txt"
    known = [["UKR_spirit", "Old name"]]
    source = _loaded.make_source(
        str(path), IDEAS, "UKR_spirit", _spirit_output(), known
    )
    assert _loaded.known_texts(source, "UKR_spirit", str(root)) == known
    assert _loaded.known_texts(source, "UKR_other", str(root)) == ()
    assert _loaded.known_texts(source, "UKR_spirit", str(root / "other")) == ()


def test_the_mod_has_no_texts_for_a_new_record_with_an_edit(root, monkeypatch):
    monkeypatch.chdir(root)
    source = _loaded.edited_source("", "UKR_new = { }", "UKR_new = { }", "UKR_new")
    assert _loaded.known_texts(source, "UKR_new", str(root)) == ()


def _type_over(source, output, block_id, old, new):
    """The script of a record in which the user typed over ``old``, and its source."""
    shown = _loaded.definition(_loaded.apply_source(source, output, block_id), block_id)
    assert old in shown
    typed = shown.replace(old, new)
    return typed, _loaded.edited_source(source, typed, output, block_id)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("# a constant", "# a constant\n\t# soon: war_support_factor"),
        ("{ always = yes }", "{\n\t\talways = yes\n\t}"),
    ],
)
def test_a_typed_edit_is_saved_as_typed(root, modifier, old, new):
    path, source = modifier
    before = _loaded.definition(MODIFIERS, "UKR_first")
    output = render_dyn_mod_block(mid="UKR_first", **_fields())
    typed, source = _type_over(source, output, "UKR_first", old, new)

    assert _save_modifier(root, source)[0][1] == "updated"

    assert path.read_text("utf-8") == MODIFIERS.replace(before, typed)


def test_the_form_changes_only_its_own_line_of_a_typed_script(root, modifier):
    path, source = modifier
    before = _loaded.definition(MODIFIERS, "UKR_first")
    output = render_dyn_mod_block(mid="UKR_first", **_fields("0.25"))
    typed, source = _type_over(source, output, "UKR_first", "# a constant", "# mine")

    _save_modifier(root, source, **_fields("0.30"))

    typed = typed.replace("0.25", "0.30")
    assert path.read_text("utf-8") == MODIFIERS.replace(before, typed)


def test_a_typed_edit_keeps_what_others_changed_in_the_file(root, modifier):
    path, source = modifier
    output = render_dyn_mod_block(mid="UKR_first", **_fields())
    _typed, source = _type_over(source, output, "UKR_first", "= no }", "= no } #")
    theirs = MODIFIERS.replace("0.10", "0.15")
    path.write_text(theirs, encoding="utf-8")

    _save_modifier(root, source)

    assert path.read_text("utf-8") == theirs.replace("= no }", "= no } #")


def test_a_new_modifier_is_saved_as_typed_and_then_updated(root):
    fields = {**_fields(), "icon": ""}
    output = render_dyn_mod_block(mid="UKR_new", **fields)
    typed, source = _type_over("", output, "UKR_new", "0.10", "0.10 # mine")
    sources = [source]

    _save_modifier(root, source, "UKR_new", on_saved=sources.append, **fields)
    path = root / "common" / "dynamic_modifiers" / "UKR_new.txt"
    assert path.read_text("utf-8") == f"{typed}\n"

    fields["const_lines"] = ["political_power_gain = 0.2"]
    _save_modifier(root, sources[-1], "UKR_new", **fields)
    assert path.read_text("utf-8") == f"{typed}\n".replace("0.10", "0.2")


def test_a_typed_edit_goes_along_when_the_modifier_gets_a_new_id(root, modifier):
    path, source = modifier
    output = render_dyn_mod_block(mid="UKR_first", **_fields())
    typed, source = _type_over(source, output, "UKR_first", "# a constant", "# mine")

    _save_modifier(root, source, mid="UKR_copy")

    assert path.read_text("utf-8") == MODIFIERS
    copy = (path.parent / "UKR_copy.txt").read_text("utf-8")
    assert copy == typed.replace("UKR_first", "UKR_copy") + "\n"


def test_a_new_ai_value_leaves_the_modifiers_of_ai_will_do_alone():
    block = """UKR_spirit = {
	picture = ukr
	ai_will_do = {
		base = 1
		modifier = { factor = 0 has_war = yes } # not in a war
	}
}"""
    ideas = f"ideas = {{ country = {{\n{block}\n}} }}"
    fields = {"mod_id": "UKR_spirit", "picture": "ukr", "ai_key": "base"}
    output = build_national_spirit_output(ai_factor="1", **fields)
    source = _loaded.make_source("ideas.txt", ideas, "UKR_spirit", output, [])

    output = build_national_spirit_output(ai_factor="5", **fields)
    shown = _loaded.apply_source(source, output, "UKR_spirit")

    assert block.replace("base = 1", "base = 5") in shown


_DAMAGED_EDIT = '{"file": "", "id": "A", "text": "", "rendered": "", "edit": %s}'


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "{",
        "[]",
        '{"file": "x"}',
        _DAMAGED_EDIT % "5",
        _DAMAGED_EDIT % '{"text": "A = { }"}',
    ],
)
def test_a_damaged_source_is_ignored(raw, tmp_path):
    assert _loaded.read_source(raw) is None
    assert _loaded.apply_source(raw, "A = { }", "A") == "A = { }"
    assert _loaded.source_file("spirit", raw, "A", str(tmp_path)) is None


def test_a_missing_or_unclosed_block_gives_no_source():
    assert _loaded.make_source("x.txt", "A = {", "A", "A = { }", []) == ""
    assert _loaded.make_source("x.txt", "# A = { }", "A", "A = { }", []) == ""


def _new_icon_file(root):
    """Where the first idea icon of a mod goes."""
    return root / "interface" / f"{root.name}_idea_icons.gfx"


def _save_new_modifier(root, mid="UKR_new", **options):
    """Save a modifier with the icon ``GFX_idea_first``. Returns the new icon file."""
    index = ModIndex()
    index.scan(str(root), ScanSettings(use_cache=False))
    _results, errors = _saves.save_dyn_mod(
        index,
        AppConfig(),
        _Edits(),
        str(root),
        mid=mid,
        name="New",
        desc="",
        **_fields(),
        **options,
    )
    assert not errors
    gfx = _new_icon_file(root)
    return gfx.read_text(encoding="utf-8") if gfx.exists() else None


def test_a_new_modifier_does_not_redeclare_an_icon_of_the_mod(root):
    (root / "interface").mkdir()
    (root / "interface" / "UKR.gfx").write_text(
        'spriteTypes = { spriteType = { name = "GFX_idea_first" '
        'texturefile = "gfx/interface/ukr/first.dds" } }\n'
    )
    assert _save_new_modifier(root, is_new_icon=lambda *_: pytest.fail("asked")) is None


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


def _sprites(*names):
    declared = "".join(
        f'\tspriteType = {{\n\t\tname = "{name}"\n\t\ttexturefile = "x.dds"\n\t}}\n'
        for name in names
    )
    return f"spriteTypes = {{\n{declared}}}\n"


def test_a_new_icon_joins_the_other_idea_icons_of_the_mod(root):
    files = {
        "MD_ideas.gfx": _sprites("GFX_idea_a", "GFX_idea_b"),
        "MD_other.gfx": _sprites("GFX_idea_c", "GFX_x", "GFX_y", "GFX_z"),
    }
    (root / "interface").mkdir()
    for name, text in files.items():
        (root / "interface" / name).write_text(text, encoding="utf-8")

    assert _save_new_modifier(root) is None

    saved = {p.name: p.read_text("utf-8") for p in (root / "interface").iterdir()}
    assert saved.keys() == files.keys()
    assert saved["MD_other.gfx"] == files["MD_other.gfx"]
    before = files["MD_ideas.gfx"].removesuffix("}\n")
    assert saved["MD_ideas.gfx"].startswith(before)
    assert saved["MD_ideas.gfx"].count('name = "GFX_idea_first"') == 1


@pytest.mark.parametrize("has_one", [False, True])
def test_a_new_icon_never_goes_to_the_file_that_the_base_game_has(root, has_one):
    """The mod's file would replace the one of the base game with all its icons."""
    base_game_path = root / "interface" / "ideas.gfx"
    if has_one:
        base_game_path.parent.mkdir()
        base_game_path.write_text(_sprites("GFX_idea_a"), encoding="utf-8")

    gfx = _save_new_modifier(root)

    assert gfx is not None and 'name = "GFX_idea_first"' in gfx
    assert base_game_path.exists() == has_one
    if has_one:
        assert base_game_path.read_text("utf-8") == _sprites("GFX_idea_a")


def test_an_icon_that_the_mod_does_not_have_is_declared_only_if_it_is_new(root):
    asked = []

    def is_new_icon(*question):
        asked.append(question)
        return False

    assert _save_new_modifier(root, is_new_icon=is_new_icon) is None
    file = _new_icon_file(root).relative_to(root)
    picture = "gfx/interface/ideas/first.dds"
    assert asked == [("GFX_idea_first", str(file), picture)]
    assert not (root / "interface").exists()

    icon = root / picture
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"icon")
    gfx = _save_new_modifier(root, "UKR_second", is_new_icon=is_new_icon)
    assert len(asked) == 1, "asked for an icon with a picture in the mod"
    assert gfx is not None and f'texturefile = "{picture}"' in gfx
