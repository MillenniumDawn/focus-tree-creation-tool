import pytest

from hoi4cm.mod import localisation


@pytest.mark.parametrize("root", [None, "", "missing"])
def test_lookup_localisation_returns_empty_for_missing_roots(root):
    assert localisation.lookup_localisation(root, "TST") == ("", "")


def test_lookup_localisation_keeps_first_nonempty_values_and_discovery_order(
    tmp_path, monkeypatch
):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    first = folder / "a.yml"
    first.write_text(
        'l_english:\n TST:0 ""\n TST:0 "First title"\n TST:0 "Later title"\n',
        encoding="utf-8",
    )
    second = folder / "b.yml"
    second.write_text(
        'l_english:\n TST:0 "Other title"\n TST_desc:0 "Description"\n',
        encoding="utf-8",
    )
    third = folder / "c.yml"
    third.write_text('l_english:\n TST_desc:0 "Later description"\n', encoding="utf-8")
    reads = []
    read = localisation.read_file_with_encoding

    def tracked(path):
        reads.append(path)
        return read(path)

    monkeypatch.setattr(localisation, "read_file_with_encoding", tracked)

    assert localisation.lookup_localisation(str(tmp_path), "TST") == (
        "First title",
        "Description",
    )
    assert reads == [str(first), str(second)]


def test_lookup_localisation_decodes_values_and_reads_versioned_keys(tmp_path):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    (folder / "raw.yml").write_text(
        'l_english:\n TST = "Not a matched key"\n'
        ' TST:2 "A \\"quoted\\" title"\nTST_desc:0 "Line\\nnext"\n',
        encoding="utf-8",
    )

    assert localisation.lookup_localisation(str(tmp_path), "TST") == (
        'A "quoted" title',
        "Line\nnext",
    )


def test_lookup_localisation_reads_unversioned_colon_keys(tmp_path):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    (folder / "unversioned.yml").write_text(
        'l_english:\n TST: "Title"\n TST_desc: "Description"\n', encoding="utf-8"
    )

    assert localisation.lookup_localisation(str(tmp_path), "TST") == (
        "Title",
        "Description",
    )


@pytest.mark.parametrize("title_suffix,desc_suffix", [(":", ":12"), (":7", ":")])
def test_lookup_localisation_mixes_versioned_and_unversioned_entries(
    tmp_path, title_suffix, desc_suffix
):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    (folder / "values.yml").write_text(
        f'l_english:\n TST{title_suffix} "First"\n'
        f' TST:0 "Later"\n TST_desc{desc_suffix} "Description"\n',
        encoding="utf-8",
    )

    assert localisation.lookup_localisation(str(tmp_path), "TST") == (
        "First",
        "Description",
    )


def test_lookup_localisation_takes_the_first_description_above_a_title(tmp_path):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    (folder / "values.yml").write_text(
        'l_english:\n TST_desc: "First"\n TST_desc: "Later"\n TST: "Title"\n',
        encoding="utf-8",
    )

    assert localisation.lookup_localisation(str(tmp_path), "TST") == ("Title", "First")


def test_lookup_localisation_does_not_confuse_similar_unversioned_keys(tmp_path):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    (folder / "values.yml").write_text(
        'l_english:\n TST_extra: "Wrong"\n TST_desc_extra: "Wrong"\n'
        ' TST: "A \\"quoted\\" title"\n TST_desc: "Line\\nnext"\n',
        encoding="utf-8",
    )

    assert localisation.lookup_localisation(str(tmp_path), "TST") == (
        'A "quoted" title',
        "Line\nnext",
    )


def test_lookup_localisation_only_reads_the_configured_language(tmp_path):
    for language, title in (("english", "English"), ("french", "Français")):
        folder = tmp_path / "localisation" / language
        folder.mkdir(parents=True)
        (folder / "values.yml").write_text(
            f'l_{language}:\n TST:0 "{title}"\n TST_desc:0 "Description"\n',
            encoding="utf-8",
        )

    assert localisation.lookup_localisation(
        str(tmp_path), "TST", language="french"
    ) == (
        "Français",
        "Description",
    )


@pytest.mark.parametrize(
    "failure",
    [
        None,
        OSError("unreadable"),
        ValueError("invalid"),
        UnicodeDecodeError("utf-8", b"x", 0, 1, "invalid"),
    ],
    ids=["unreadable-result", "os-error", "value-error", "decode-error"],
)
def test_lookup_localisation_skips_unreadable_files(tmp_path, monkeypatch, failure):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    bad = folder / "a.yml"
    bad.touch()
    good = folder / "b.yml"
    good.write_text('l_english:\n TST:0 "Title"\n', encoding="utf-8")
    read = localisation.read_file_with_encoding

    def read_with_failure(path):
        if path == str(bad):
            if failure is not None:
                raise failure
            return None, None
        return read(path)

    monkeypatch.setattr(localisation, "read_file_with_encoding", read_with_failure)

    assert localisation.lookup_localisation(str(tmp_path), "TST") == ("Title", "")


@pytest.mark.parametrize("root", [None, "", "missing"])
def test_read_localisation_returns_empty_for_missing_roots(root):
    assert localisation.read_localisation(root) == {}


def test_read_localisation_decodes_values_and_keeps_the_first_definition(tmp_path):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    (folder / "a.yml").write_text(
        'l_english:\n TST:0 "First"\n TST_desc: "Line\\nnext \\"q\\""\n',
        encoding="utf-8",
    )
    (folder / "b.yml").write_text(
        'l_english:\n TST:0 "Later"\n OTHER:1 "Other"\n', encoding="utf-8"
    )

    assert localisation.read_localisation(str(tmp_path)) == {
        "TST": "First",
        "TST_desc": 'Line\nnext "q"',
        "OTHER": "Other",
    }


def test_read_localisation_only_reads_the_configured_language(tmp_path):
    for language, title in (("english", "English"), ("french", "Français")):
        folder = tmp_path / "localisation" / language
        folder.mkdir(parents=True)
        (folder / "values.yml").write_text(
            f'l_{language}:\n TST:0 "{title}"\n', encoding="utf-8"
        )

    assert localisation.read_localisation(str(tmp_path), language="french") == {
        "TST": "Français"
    }


@pytest.mark.parametrize(
    "failure",
    [
        None,
        OSError("unreadable"),
        ValueError("invalid"),
        UnicodeDecodeError("utf-8", b"x", 0, 1, "invalid"),
    ],
    ids=["unreadable-result", "os-error", "value-error", "decode-error"],
)
def test_read_localisation_skips_unreadable_files(tmp_path, monkeypatch, failure):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    bad = folder / "a.yml"
    bad.touch()
    (folder / "b.yml").write_text('l_english:\n TST:0 "Title"\n', encoding="utf-8")
    read = localisation.read_file_with_encoding

    def read_with_failure(path):
        if path == str(bad):
            if failure is not None:
                raise failure
            return None, None
        return read(path)

    monkeypatch.setattr(localisation, "read_file_with_encoding", read_with_failure)

    assert localisation.read_localisation(str(tmp_path)) == {"TST": "Title"}


def _write_loc(root, name, body, language="english"):
    folder = root / "localisation" / language
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(f"l_{language}:\n{body}", encoding="utf-8")
    return path


def test_localisation_root_prefers_the_imported_files_own_mod(tmp_path):
    other = tmp_path / "other_mod"
    (other / "localisation").mkdir(parents=True)
    source = other / "common" / "decisions" / "categories" / "x.txt"
    source.parent.mkdir(parents=True)

    assert localisation.localisation_root(str(tmp_path / "loaded"), str(source)) == (
        str(other)
    )


def test_localisation_root_falls_back_to_the_loaded_mod(tmp_path):
    source = tmp_path / "loose" / "events" / "x.txt"
    source.parent.mkdir(parents=True)

    assert localisation.localisation_root("loaded", str(source)) == "loaded"


def test_localisation_root_falls_back_to_the_folder_layout(tmp_path):
    source = tmp_path / "loose" / "events" / "x.txt"
    source.parent.mkdir(parents=True)

    assert localisation.localisation_root(None, str(source)) == str(tmp_path / "loose")


def test_read_import_localisation_reads_only_the_picked_files(tmp_path):
    _write_loc(tmp_path, "mod.yml", ' TST:0 "From mod"\n')
    picked = tmp_path / "picked.yml"
    picked.write_text('l_english:\n TST:0 "Picked \\"q\\""\n', encoding="utf-8")
    source = tmp_path / "events" / "x.txt"

    assert localisation.read_import_localisation(
        [str(picked)], str(tmp_path), str(source)
    ) == {"TST": 'Picked "q"'}


def test_read_import_localisation_reads_the_source_mods_language(tmp_path):
    _write_loc(tmp_path, "mod.yml", ' TST:0 "English"\n')
    _write_loc(tmp_path, "mod.yml", ' TST:0 "Français"\n', language="french")
    source = tmp_path / "events" / "x.txt"
    source.parent.mkdir()

    assert localisation.read_import_localisation(
        (), None, str(source), language="french"
    ) == {"TST": "Français"}


def test_lookup_localisation_keeps_a_value_it_cannot_decode(tmp_path):
    folder = tmp_path / "localisation" / "english"
    folder.mkdir(parents=True)
    (folder / "odd.yml").write_text(
        'l_english:\n TST: "The "big" one"\n TST_desc: "50\\% off"\n', encoding="utf-8"
    )
    assert localisation.lookup_localisation(str(tmp_path), "TST") == (
        'The "big" one',
        "50\\% off",
    )


def test_all_definitions_of_the_asked_keys_are_found_the_games_one_first(tmp_path):
    folder = tmp_path / "localisation" / "english"
    (folder / "replace").mkdir(parents=True)
    plain, replacing = folder / "a.yml", folder / "replace" / "z.yml"
    plain.write_text(
        'l_english:\n TST: "One"\n TST_x: "No"\n TST: "50\\% \\n"\n', encoding="utf-8"
    )
    replacing.write_text('l_english:\n TST:0 "A \\"third\\" one"\n', encoding="utf-8")
    find = localisation.find_loc_definitions
    definition = localisation.LocDefinition
    assert find(str(tmp_path), {"TST", "TST_y"}) == {
        "TST": [
            definition(str(replacing), 'A "third" one'),
            definition(str(plain), "One"),
            definition(str(plain), "50\\% \\n"),
        ]
    }


def test_no_file_is_read_without_a_key_to_find(tmp_path, monkeypatch):
    (tmp_path / "localisation" / "english").mkdir(parents=True)
    (tmp_path / "localisation" / "english" / "a.yml").touch()
    monkeypatch.setattr(localisation, "read_file_with_encoding", None)
    assert localisation.find_loc_definitions(str(tmp_path), set()) == {}
