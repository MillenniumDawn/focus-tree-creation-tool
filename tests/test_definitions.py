"""Finding the file of a mod that defines an ID."""

import pytest

from hoi4cm.mod import definitions
from hoi4cm.mod.definitions import (
    defined_ids,
    find_definitions,
    find_second_definitions,
)

# A file with each kind of record: its folder, a script, and the IDs it defines.
RECORDS = {
    "spirit": (
        "common/ideas",
        "ideas = {\n\tcountry = {\n\t\tTAG_a = { cost = 1 }\n\t}\n"
        "\thidden_ideas = {\n\t\tlaw = no\n\t\tTAG.b-2 = {\n\t\t\tmodifier = { x = 1 }"
        "\n\t\t}\n\t}\n}\nideas = { country = { TAG_c = { } } }\n",
        ["TAG_a", "TAG.b-2", "TAG_c"],
    ),
    "event": (
        "events",
        "add_namespace = tag\ncountry_event = {\n\tid = tag.1\n"
        "\timmediate = { country_event = { id = tag.8 } news_event = tag.9 }\n}\n"
        'news_event = { id = "tag.2" }\nstate_event = { title = no_id }\n',
        ["tag.1", "tag.2"],
    ),
    "dynamic modifier": (
        "common/dynamic_modifiers",
        "@x = 1\nTAG_a = {\n\tenable = { always = yes }\n}\nTAG_b = { }\n",
        ["TAG_a", "TAG_b"],
    ),
    "decision": (
        "common/decisions",
        "TAG_group = {\n\tTAG_a = {\n\t\tvisible = { }\n\t}\n\tTAG_b = { }\n}\n"
        "TAG_other = {\n}\nTAG_group = { TAG_c = { cost = 1 } }\n",
        ["TAG_a", "TAG_b", "TAG_c"],
    ),
    "category": (
        "common/decisions/categories",
        "TAG_group = {\n\ticon = x\n\tallowed = { tag = TAG }\n}\nTAG_other = { }\n",
        ["TAG_group", "TAG_other"],
    ),
}


def _write(root, folder, name, text):
    path = root / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return str(path)


@pytest.mark.parametrize("kind", RECORDS)
@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_every_definition_of_a_script_is_found(tmp_path, kind, newline):
    folder, script, ids = RECORDS[kind]
    script = f"# TAG_z = {{ }}\n{script}".replace("\n", newline)
    assert sorted(defined_ids(kind, script)) == sorted(ids)

    path = _write(tmp_path, folder, "some.txt", script)
    asked = ["TAG_z", *ids, "tag.8", "tag.9", "country", "modifier", "TAG"]
    assert find_definitions(kind, asked, str(tmp_path)) == dict.fromkeys(ids, path)


@pytest.mark.parametrize("count", [1, definitions._FEW_IDS + 1])
def test_each_id_is_looked_for_in_all_files(tmp_path, count):
    paths = [
        _write(tmp_path, "common/dynamic_modifiers", f"{n}.txt", f"TAG_{n} = {{ }}\n")
        for n in range(count)
    ]
    _write(tmp_path, "common/dynamic_modifiers", "z.md", "TAG_none = { }\n")
    ids = ["TAG_none", *(f"TAG_{n}" for n in reversed(range(count)))]
    found = find_definitions("dynamic modifier", ids, str(tmp_path))
    assert found == {f"TAG_{n}": paths[n] for n in range(count)}
    assert list(found) == ids[1:]


def test_a_mod_can_lack_the_folder_or_a_readable_script(tmp_path):
    root = str(tmp_path)
    assert not find_definitions("event", ["tag.1"], root)
    broken = _write(tmp_path, "events", "a.txt", "country_event = {\n\tid = tag.1\n")
    _write(tmp_path, "events", "b.txt", "")
    (tmp_path / "events" / "c.txt").mkdir()
    path = _write(tmp_path, "events", "d.txt", "country_event = { id = tag.2 }")
    assert find_definitions("event", ["tag.1", "tag.2"], root) == {
        "tag.1": broken,
        "tag.2": path,
    }
    assert not find_definitions("event", [], root)


def test_one_file_is_looked_in_first(tmp_path):
    root = tmp_path / "mod"
    first = _write(root, "events", "a.txt", "country_event = { id = tag.1 }\n")
    second = _write(root, "events", "b.txt", "country_event = { id = tag.1 }\n")
    outside = _write(tmp_path, "other", "c.txt", "country_event = { id = tag.1 }\n")

    def find(also):
        return find_definitions("event", ["tag.1"], str(root), also=also)["tag.1"]

    assert find("") == find(str(root / "events" / "missing.txt")) == first
    for path in (second, outside):
        assert find(path) == path


BEFORE = "TAG_a = { }\nTAG_twice = { }\nTAG_twice = { }\n"


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        (BEFORE, {}),
        (BEFORE + "TAG_new = { }\n", {}),
        # One that the mod has twice already isn't the fault of this save.
        (BEFORE.replace("TAG_a", "TAG_b"), {}),
        ("TAG_a = { x = 1 }\nTAG_twice = { }\n", {}),
        (BEFORE + "TAG_a = { }\n", {"TAG_a": "edited"}),
        (BEFORE + "TAG_twice = { }\n", {"TAG_twice": "edited"}),
        (BEFORE + "TAG_new = { }\nTAG_new = { }\n", {"TAG_new": "edited"}),
        (BEFORE + "TAG_other = { }\n", {"TAG_other": "other"}),
        (BEFORE.replace("TAG_a", "TAG_other"), {"TAG_other": "other"}),
    ],
)
def test_a_save_is_checked_for_second_definitions(tmp_path, after, expected):
    folder = "common/dynamic_modifiers"
    paths = {
        "edited": _write(tmp_path, folder, "edited.txt", BEFORE),
        "other": _write(tmp_path, folder, "other.txt", "TAG_other = { }\n"),
    }
    files = {paths["edited"]: (BEFORE, after)}
    assert find_second_definitions("dynamic modifier", str(tmp_path), files) == {
        record_id: paths[name] for record_id, name in expected.items()
    }


def test_a_definition_can_move_between_the_files_of_a_save(tmp_path):
    folder = "common/dynamic_modifiers"
    first = _write(tmp_path, folder, "a.txt", "TAG_a = { }\nTAG_b = { }\n")
    second = _write(tmp_path, folder, "b.txt", "TAG_c = { }\n")

    def check(new_first, new_second):
        files = {
            first: ("TAG_a = { }\nTAG_b = { }\n", new_first),
            second: ("TAG_c = { }\n", new_second),
        }
        return find_second_definitions("dynamic modifier", str(tmp_path), files)

    assert not check("TAG_b = { }\n", "TAG_c = { }\nTAG_a = { }\n")
    assert not check("TAG_a = { }\nTAG_c = { }\n", "TAG_b = { }\n")
    # The message names the file that has had it all along.
    assert check("TAG_a = { }\nTAG_b = { }\n", "TAG_b = { }\n") == {"TAG_b": first}
    assert check("TAG_c = { }\n", "TAG_c = { }\n") == {"TAG_c": second}
