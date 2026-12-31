"""What a national spirit has from its ID, and which spirits share a name."""

from pathlib import Path
from typing import Any, cast

import pytest

from hoi4cm.wizards import national_spirit
from hoi4cm.wizards._generators import (
    build_national_spirit_output,
    name_and_desc,
)
from hoi4cm.wizards._loaded import make_source
from hoi4cm.wizards._readers import read_spirit, record_script
from hoi4cm.wizards._spirit_names import (
    IdDefaults,
    spirits_named,
    spirits_with_these_texts,
)

NEW = {
    "name_key": "TAG_my_spirit",
    "picture": "GFX_idea_TAG_my_spirit",
    "allowed": "original_tag = TAG",
}
IDEAS = """ideas = {
	country = {
		UKR_reform = { picture = reform }
		UKR_reform_2 = { name = UKR_reform }
		UKR_reform_3 = { name = "UKR_reform" }
		UKR_other = { name = UKR_reform_2 }
	}
	hidden_ideas = {
		UKR_reform_4 = { name = UKR_reform }
	}
}
"""


def _enter(fields: dict[str, str], *ids: str, is_new: bool = True) -> dict[str, str]:
    """The fields after each of the ``ids`` was in the form for a moment."""
    from_id = IdDefaults("TAG_my_spirit", "TAG")
    for spirit_id in ids:
        fields = {**fields, **from_id.follow(spirit_id, fields, is_new=is_new)}
    return fields


@pytest.fixture
def root(tmp_path: Path) -> Path:
    ideas = tmp_path / "common" / "ideas"
    ideas.mkdir(parents=True)
    (ideas / "UKR.txt").write_text(IDEAS, encoding="utf-8")
    (ideas / "zz.txt").write_text(
        "ideas = {\n\tcountry = {\n\t\tUKR_last = { name = UKR_reform }\n"
        "\t\tUKR_reform_3 = { name = UKR_reform }\n\t}\n}\n",
        encoding="utf-8",
    )
    return tmp_path


def _source(root: Path, spirit_id: str, texts: list[tuple[str, str]]) -> str:
    """The source of a spirit that the wizard has loaded, with its texts."""
    output = f"ideas = {{\n\tcountry = {{\n\t\t{spirit_id} = {{\n\t\t}}\n\t}}\n}}"
    path = root / "common" / "ideas" / "UKR.txt"
    return make_source(str(path), IDEAS, spirit_id, output, texts)


def test_the_name_picture_and_tag_follow_an_id_that_is_typed():
    typed = "UKR_spirit"
    keys = [typed[:end] for end in range(len(typed) + 1)]

    assert _enter(NEW, *keys) == {
        "name_key": "UKR_spirit",
        "picture": "GFX_idea_UKR_spirit",
        "allowed": "original_tag = UKR",
    }


def test_the_tag_waits_for_an_id_that_has_one():
    assert _enter(NEW, "ukr_x", "UK_x", "NATO_x")["allowed"] == "original_tag = TAG"
    assert _enter(NEW, "UKR_a", "", "B", "B52_b")["allowed"] == "original_tag = B52"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name_key", "UKR_shared"),
        ("name_key", ""),
        ("picture", "GFX_idea_ukr"),
        ("allowed", "tag = UKR"),
        ("allowed", ""),
    ],
)
def test_a_field_that_the_user_has_changed_stays(field, value):
    after = _enter({**NEW, field: value}, "UKR_a", "POL_b")

    assert after.pop(field) == value
    assert (
        after.items()
        <= {
            "name_key": "POL_b",
            "picture": "GFX_idea_POL_b",
            "allowed": "original_tag = POL",
        }.items()
    )


def test_a_copy_of_a_spirit_from_the_mod_keeps_its_picture():
    after = _enter(NEW, "UKR_copy", is_new=False)

    assert (after["name_key"], after["picture"]) == ("UKR_copy", NEW["picture"])


@pytest.mark.parametrize(
    ("lines", "copied"),
    [
        (["cost = 1"], ["picture = UKR_old", "cost = 1"]),
        (["picture = ukr"], ["picture = ukr"]),
        (
            ["name = UKR_old # as the ID"],
            ["name = UKR_new # as the ID", "picture = UKR_old"],
        ),
        (
            ["picture = UKR_old", "name = UKR_old"],
            ["picture = UKR_old", "name = UKR_new"],
        ),
        (
            ["name = UKR_shared", "picture = ukr"],
            ["name = UKR_shared", "picture = ukr"],
        ),
    ],
)
def test_a_copy_of_a_spirit_has_its_own_name_and_the_same_picture(lines, copied):
    def script(spirit_id: str, lines: list[str]) -> str:
        return "\n\t\t\t".join([f"\t\t{spirit_id} = {{", *lines]) + "\n\t\t}"

    def output(values: dict[str, str]) -> str:
        return build_national_spirit_output(**values)

    old = script("UKR_old", lines)
    fields = ("mod_id", "name_key", "picture", "id_lines", "cost")
    shown = {name: read_spirit(old.strip())[name] for name in fields}
    source = make_source("UKR.txt", old, "UKR_old", output(shown), [])
    follow = IdDefaults("UKR_old", "UKR").follow
    changed = follow("UKR_new", {**shown, "allowed": ""}, is_new=False)
    shown |= {"mod_id": "UKR_new", **changed}

    assert record_script(source, output(shown), "UKR_new") == script("UKR_new", copied)


def test_spirits_named_finds_every_spirit_with_that_key(root):
    named = ["UKR_reform", "UKR_reform_2", "UKR_reform_3", "UKR_reform_4", "UKR_last"]

    assert spirits_named(str(root), "UKR_reform") == named
    assert spirits_named(str(root), "UKR_reform_2") == ["UKR_other"]
    assert spirits_named(str(root), "UKR_refor") == []


def test_spirits_named_skips_a_file_that_cannot_be_read(root, monkeypatch):
    import hoi4cm.wizards._spirit_names as module

    read = module.read_file_with_encoding

    def fail(path):
        if path.endswith("UKR.txt"):
            raise OSError("locked")
        return read(path)

    monkeypatch.setattr(module, "read_file_with_encoding", fail)
    assert spirits_named(str(root), "UKR_reform") == ["UKR_last", "UKR_reform_3"]


def test_an_edited_text_names_the_other_spirits_that_show_it(root):
    before = name_and_desc("UKR_reform", "Reform", "")
    source = _source(root, "UKR_reform_2", before)
    others = ["UKR_reform", "UKR_reform_3", "UKR_reform_4", "UKR_last"]

    def sharing(texts, spirit_id="UKR_reform_2", source=source):
        return spirits_with_these_texts(source, spirit_id, texts, str(root))

    assert sharing(before) == []
    assert sharing(name_and_desc("UKR_reform", "New", "")) == others
    assert sharing(name_and_desc("UKR_reform", "Reform", "Text")) == others
    # Another key, another ID or a new spirit: these texts of the mod stay.
    assert sharing(name_and_desc("UKR_own", "New", "")) == []
    assert sharing(name_and_desc("UKR_reform", "New", ""), "UKR_copy") == []
    assert sharing(name_and_desc("UKR_reform", "New", ""), source="") == []


@pytest.mark.parametrize(("count", "named"), [(1, 1), (10, 10), (11, 10)])
def test_the_question_names_ten_spirits_at_most(monkeypatch, count, named):
    others = [f"UKR_{number:02}" for number in range(count)]
    asked: list[str] = []

    def ask(_title: str, message: str, **_options: Any) -> bool:
        asked.append(message)
        return False

    monkeypatch.setattr(national_spirit.messagebox, "askyesno", ask)
    monkeypatch.setattr(
        national_spirit, "spirits_with_these_texts", lambda *_args: others
    )

    assert not national_spirit._may_change_texts(cast(Any, None), "", "", "UKR_a", [])

    assert [line for line in asked[0].splitlines() if line in others] == others[:named]
    assert ("\n..." in asked[0]) is (count > named)
