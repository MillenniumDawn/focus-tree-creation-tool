"""Tests for the Tk-free focus-tree export planning pipeline."""

import hashlib

import pytest

from hoi4cm.core.paths import MAX_READ_BYTES, read_file
from hoi4cm.focus_tree.build import build_focuses
from hoi4cm.focus_tree.export_plan import (
    execute_export_plans,
    has_other_tree,
    make_extra_export_plan,
    make_main_export_plan,
    render_export_plan,
)
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.mod.workspace_files import WorkspaceFiles
from hoi4cm.models import Baseline, Focus, TreeDocument, TreeMetadata


def _focus(name, tree_idx=0):
    focus = Focus(id=1, x=0, y=0)
    focus.name = name
    focus.tree_idx = tree_idx
    return focus


def _main_plan(tmp_path, *, loc_language="english", gfx_path=None, gfx_entries=()):
    focus = _focus("TST_root")
    return make_main_export_plan(
        label="Main: TST_focus_tree",
        focus_path=str(tmp_path / "05_TST.txt"),
        loc_path=str(tmp_path / "MD_focus_TST_l_english.yml"),
        focuses=[focus],
        tree_info={
            "tree_id": "TST_focus_tree",
            "country_tag": "TST",
            "cfp_x": None,
            "cfp_y": None,
            "country_raw": "",
            "tree_extras": {},
            "shared_focuses": [],
            "joint_focuses": [],
        },
        focus_lookup={focus.id: focus},
        focus_name_lookup={focus.name: focus},
        loc_language=loc_language,
        gfx_path=gfx_path,
        gfx_entries=gfx_entries,
    )


def _extra_plan(tmp_path, name="TST_shared"):
    focus = _focus(name, tree_idx=1)
    return make_extra_export_plan(
        label="Shared: TST_shared_focuses",
        focus_path=str(tmp_path / f"{name}.txt"),
        focuses=[focus],
        tree_info={
            "type": "shared",
            "tree_id": "TST_shared_focuses",
            "country_tag": "TST",
            "country_raw": "",
            "cfp_x": None,
            "cfp_y": None,
            "had_wrapper": False,
        },
        focus_lookup={focus.id: focus},
        focus_name_lookup={focus.name: focus},
        extra_tree_idx=1,
    )


def test_main_plan_writes_tree_and_localisation_as_one_group(tmp_path):
    plan = _main_plan(tmp_path)
    calls = []

    results = execute_export_plans([plan], lambda entries: calls.append(tuple(entries)))

    assert len(results) == 1
    assert results[0].ok
    assert results[0].written_paths == (plan.focus_path, plan.loc_path)
    assert results[0].localisation_added == 2
    assert len(calls) == 1
    assert [path for path, _text, _encoding in calls[0]] == [
        plan.focus_path,
        plan.loc_path,
    ]
    assert "TST_root" in calls[0][0][1]
    assert "TST_root" in calls[0][1][1]


def test_main_plan_rejects_focus_text_with_double_quote(tmp_path):
    plan = _main_plan(tmp_path)
    plan.focuses[0].text = 'a"b'
    calls = []

    results = execute_export_plans([plan], lambda entries: calls.append(tuple(entries)))

    assert len(results) == 1
    assert isinstance(results[0].error, ValueError)
    assert 'a"b' in str(results[0].error)
    assert calls == []


def test_unmatched_brace_leaves_the_file_alone_and_batch_continues(tmp_path):
    main = _main_plan(tmp_path)
    extra = _extra_plan(tmp_path)
    write = WorkspaceFiles().write_texts
    assert all(result.ok for result in execute_export_plans([main, extra], write))
    written = read_file(main.focus_path)
    main.focuses[0].available_cond = "NOT = { has_war = yes"
    main.focuses[0].cost = 5
    extra.focuses[0].cost = 5

    broken, fine = execute_export_plans([main, extra], write)

    assert "NOT = { has_war = yes" in str(broken.error)
    assert read_file(main.focus_path) == written
    assert fine.ok
    assert "cost = 5" in read_file(extra.focus_path)


def test_a_repeated_id_in_the_file_does_not_stop_the_export(tmp_path):
    """The tree can be right again, after one of the two was renamed or deleted."""
    plan = _main_plan(tmp_path)
    block = "\tfocus = {\n\t\tid = TST_root\n\t}\n"
    (tmp_path / "05_TST.txt").write_text(
        f"focus_tree = {{\n\tid = TST_focus_tree\n{block}{block}}}\n", encoding="utf-8"
    )

    (result,) = execute_export_plans([plan], WorkspaceFiles().write_texts)

    assert result.ok
    assert read_file(plan.focus_path).count("id = TST_root\n") == 1


def test_two_focuses_with_one_id_in_the_file_are_not_mixed_up(tmp_path):
    """An import has put their script together, so it can't be written."""
    plan = _main_plan(tmp_path)
    block = "\tfocus = {{\n\t\tid = TST_root\n\t\tavailable = {{ tag = {} }}\n\t}}\n"
    source = (
        "focus_tree = {\n\tid = TST_focus_tree\n"
        f"{block.format('GER')}{block.format('SOV')}}}\n"
    )
    (tmp_path / "05_TST.txt").write_text(source, encoding="utf-8")

    (result,) = execute_export_plans([plan], WorkspaceFiles().write_texts)

    assert "two different focuses with the ID TST_root" in str(result.error)
    assert read_file(plan.focus_path) == source


def test_main_plan_writes_focus_gfx_declarations(tmp_path):
    gfx_path = tmp_path / "interface" / "TST_focus.gfx"
    plan = _main_plan(
        tmp_path,
        gfx_path=str(gfx_path),
        gfx_entries=(("GFX_focus_custom", "gfx/interface/goals/custom.dds"),),
    )

    results = execute_export_plans([plan], WorkspaceFiles().write_texts)

    assert results[0].ok
    assert results[0].written_paths[-1] == str(gfx_path)
    assert 'name = "GFX_focus_custom"' in gfx_path.read_text()


def test_missing_focus_gfx_file_is_created_with_declarations(tmp_path):
    gfx_path = tmp_path / "interface" / "TST_focus.gfx"
    plan = _main_plan(
        tmp_path,
        gfx_path=str(gfx_path),
        gfx_entries=(("GFX_focus_custom", "gfx/interface/goals/custom.dds"),),
    )

    results = execute_export_plans([plan], WorkspaceFiles().write_texts)

    assert results[0].ok
    assert gfx_path.is_file()
    assert 'name = "GFX_focus_custom"' in gfx_path.read_text()


def test_main_plan_does_not_duplicate_existing_focus_gfx_declarations(tmp_path):
    gfx_path = tmp_path / "interface" / "TST_focus.gfx"
    gfx_path.parent.mkdir()
    existing = (
        "spriteTypes = {\n"
        '\tspriteType = { name = "GFX_focus_custom" '
        'texturefile = "gfx/interface/goals/custom.dds" }\n'
        "}\n"
    )
    gfx_path.write_text(existing)
    plan = _main_plan(
        tmp_path,
        gfx_path=str(gfx_path),
        gfx_entries=(("GFX_focus_custom", "gfx/interface/goals/custom.dds"),),
    )

    results = execute_export_plans([plan], WorkspaceFiles().write_texts)

    assert results[0].ok
    assert str(gfx_path) not in results[0].written_paths
    assert gfx_path.read_text() == existing


def test_unreadable_existing_gfx_fails_plan_without_changing_any_files(tmp_path):
    gfx_path = tmp_path / "interface" / "TST_focus.gfx"
    gfx_path.parent.mkdir()
    with gfx_path.open("wb") as gfx_file:
        gfx_file.truncate(MAX_READ_BYTES + 1)
    plan = _main_plan(
        tmp_path,
        gfx_path=str(gfx_path),
        gfx_entries=(("GFX_focus_custom", "gfx/interface/goals/custom.dds"),),
    )
    focus_path = tmp_path / "05_TST.txt"
    loc_path = tmp_path / "MD_focus_TST_l_english.yml"
    focus_path.write_bytes(b"existing focus bytes")
    loc_path.write_bytes(b"existing localisation bytes")
    original_bytes = {path: path.read_bytes() for path in (focus_path, loc_path)}
    gfx_digest = hashlib.sha256(gfx_path.read_bytes()).digest()
    second_plan = _extra_plan(tmp_path, "TST_second")
    writer_calls = []

    def write_texts(entries):
        writer_calls.append(tuple(entries))
        WorkspaceFiles().write_texts(entries)

    results = execute_export_plans(
        [plan, second_plan],
        write_texts,
    )

    assert isinstance(results[0].error, OSError)
    assert not results[0].ok
    assert str(gfx_path) in str(results[0].error)
    assert results[1].ok
    assert len(writer_calls) == 1
    assert writer_calls[0][0][0] == second_plan.focus_path
    assert {path: path.read_bytes() for path in original_bytes} == original_bytes
    assert hashlib.sha256(gfx_path.read_bytes()).digest() == gfx_digest


def test_gfx_read_oserror_fails_before_writer_and_preserves_bytes(tmp_path):
    gfx_path = tmp_path / "interface" / "TST_focus.gfx"
    gfx_path.parent.mkdir()
    gfx_path.write_bytes(b"existing gfx bytes")
    plan = _main_plan(
        tmp_path,
        gfx_path=str(gfx_path),
        gfx_entries=(("GFX_focus_custom", "gfx/interface/goals/custom.dds"),),
    )
    writes = []

    def read_text(path):
        if path == str(gfx_path):
            raise PermissionError("access denied")
        return read_file(path)

    results = execute_export_plans(
        [plan],
        lambda entries: writes.extend(entries),
        read_text=read_text,
    )

    assert isinstance(results[0].error, OSError)
    assert not results[0].ok
    assert str(gfx_path) in str(results[0].error)
    assert writes == []
    assert gfx_path.read_bytes() == b"existing gfx bytes"


def test_main_plan_with_unresolved_focus_icon_has_no_gfx_write(tmp_path):
    gfx_path = tmp_path / "interface" / "TST_focus.gfx"
    plan = _main_plan(
        tmp_path,
        gfx_path=str(gfx_path),
        gfx_entries=(),
    )

    results = execute_export_plans([plan], WorkspaceFiles().write_texts)

    assert results[0].ok
    assert not gfx_path.exists()


def test_main_plan_snapshots_non_english_localisation_header(tmp_path):
    plan = _main_plan(tmp_path, loc_language="french")
    calls = []

    execute_export_plans([plan], lambda entries: calls.append(tuple(entries)))

    assert calls[0][1][1].startswith("l_french:\n")


def test_main_plan_exports_german_localisation_header(tmp_path):
    plan = _main_plan(tmp_path, loc_language="german")
    calls = []

    execute_export_plans([plan], lambda entries: calls.append(tuple(entries)))

    assert calls[0][1][1].startswith("l_german:\n")


def test_unreadable_localisation_fails_plan_and_batch_continues(tmp_path):
    gfx_path = tmp_path / "TST_focus.gfx"
    plan = _main_plan(
        tmp_path,
        gfx_path=str(gfx_path),
        gfx_entries=(("GFX_focus_custom", "gfx/interface/goals/custom.dds"),),
    )
    focus_path = tmp_path / "05_TST.txt"
    loc_path = tmp_path / "MD_focus_TST_l_english.yml"
    focus_path.write_bytes(b"original focus")
    gfx_path.write_bytes(b"original gfx")
    with loc_path.open("wb") as loc_file:
        loc_file.truncate(MAX_READ_BYTES + 1)
    original = {path: path.read_bytes() for path in (focus_path, loc_path, gfx_path)}
    second = _extra_plan(tmp_path, "TST_second")
    calls = []

    def write_texts(entries):
        calls.append(tuple(entries))
        WorkspaceFiles().write_texts(entries)

    results = execute_export_plans([plan, second], write_texts)

    assert isinstance(results[0].error, OSError)
    assert str(loc_path) in str(results[0].error)
    assert results[0].written_paths == ()
    assert results[1].ok
    assert len(calls) == 1
    assert calls[0][0][0] == second.focus_path
    assert {path: path.read_bytes() for path in original} == original
    assert (tmp_path / "TST_second.txt").is_file()


def test_localisation_read_oserror_names_path_and_skips_writer(tmp_path):
    plan = _main_plan(tmp_path)
    loc_path = tmp_path / "MD_focus_TST_l_english.yml"
    loc_path.write_bytes(b"original localisation")
    calls = []

    def read_text(_path):
        raise PermissionError("access denied")

    results = execute_export_plans([plan], calls.append, read_text=read_text)

    assert isinstance(results[0].error, OSError)
    assert str(loc_path) in str(results[0].error)
    assert calls == []
    assert loc_path.read_bytes() == b"original localisation"


def test_a_focus_file_that_cannot_be_read_is_not_overwritten(tmp_path):
    plan = _main_plan(tmp_path)
    (tmp_path / "05_TST.txt").write_text("focus_tree = {}", encoding="utf-8")
    calls = []

    [result] = execute_export_plans([plan], calls.append, read_text=lambda _path: None)

    assert isinstance(result.error, OSError)
    assert plan.focus_path in str(result.error)
    assert calls == []


@pytest.mark.parametrize(
    ("script", "is_other"),
    [
        ("focus_tree = { id = TST_tree focus = { id = TST_a } }", False),
        ("focus_tree = { id = FRA_tree focus = { id = FRA_a } }", True),
        ("shared_focus = { id = SHARED_a }", True),
        ("focus_tree = { id = FRA_tree focus = {", True),
        ("# nothing yet", True),
        (" \n", False),
        ("x" * (MAX_READ_BYTES + 1), True),
    ],
)
def test_a_file_has_another_tree_unless_the_id_or_the_history_matches(
    tmp_path, script, is_other
):
    path = tmp_path / "05_TST.txt"
    path.write_text(script, encoding="utf-8")
    tree = TreeDocument(TreeMetadata(tree_id="TST_tree"))
    assert has_other_tree(str(path), tree) is is_other

    tree.baseline = Baseline.of(str(path), "as it was read")
    assert not has_other_tree(str(path), tree)


def test_missing_localisation_is_created(tmp_path):
    plan = _main_plan(tmp_path)

    result = execute_export_plans([plan], WorkspaceFiles().write_texts)[0]

    assert result.ok
    assert plan.loc_path in result.written_paths
    assert "TST_root" in (tmp_path / "MD_focus_TST_l_english.yml").read_text(
        encoding="utf-8-sig"
    )


def test_unchanged_localisation_is_not_written(tmp_path):
    plan = _main_plan(tmp_path)
    loc_path = tmp_path / "MD_focus_TST_l_english.yml"
    original = (
        b'\xef\xbb\xbfl_english:\r\n TST_root: "Existing"\r\n'
        b' TST_root_desc: "Existing"\r\n'
    )
    loc_path.write_bytes(original)

    result = execute_export_plans([plan], WorkspaceFiles().write_texts)[0]

    assert result.ok
    assert result.localisation_added == 0
    assert result.written_paths == (plan.focus_path,)
    assert loc_path.read_bytes() == original


def test_batch_continues_after_one_plan_fails(tmp_path):
    first = _extra_plan(tmp_path, "TST_first")
    second = _extra_plan(tmp_path, "TST_second")
    written = []

    def write_texts(entries):
        batch = tuple(entries)
        if batch[0][0] == first.focus_path:
            raise OSError("disk full")
        written.extend(batch)

    results = execute_export_plans([first, second], write_texts)

    assert results[0].error is not None
    assert results[1].ok
    assert [path for path, _text, _encoding in written] == [second.focus_path]


def test_failed_main_plan_preserves_the_atomic_write_group(tmp_path):
    plan = _main_plan(tmp_path)
    calls = []

    def write_texts(entries):
        calls.append(tuple(entries))
        raise OSError("disk full")

    results = execute_export_plans([plan], write_texts)

    assert results[0].error is not None
    assert len(calls) == 1
    assert [path for path, _text, _encoding in calls[0]] == [
        plan.focus_path,
        plan.loc_path,
    ]


def test_export_plans_share_lookup_mappings(tmp_path):
    focus = _focus("TST_root")
    lookup = {focus.id: focus}
    names = {focus.name: focus}
    main = make_main_export_plan(
        label="Main: TST_focus_tree",
        focus_path=str(tmp_path / "05_TST.txt"),
        loc_path=str(tmp_path / "MD_focus_TST_l_english.yml"),
        focuses=[focus],
        tree_info={
            "tree_id": "TST_focus_tree",
            "country_tag": "TST",
            "cfp_x": None,
            "cfp_y": None,
            "country_raw": "",
            "tree_extras": {},
            "shared_focuses": [],
            "joint_focuses": [],
        },
        focus_lookup=lookup,
        focus_name_lookup=names,
    )
    extra = make_extra_export_plan(
        label="Shared: TST_shared_focuses",
        focus_path=str(tmp_path / "TST_shared.txt"),
        focuses=[focus],
        tree_info={
            "type": "shared",
            "tree_id": "TST_shared_focuses",
            "country_tag": "TST",
            "country_raw": "",
            "cfp_x": None,
            "cfp_y": None,
            "had_wrapper": False,
        },
        focus_lookup=lookup,
        focus_name_lookup=names,
        extra_tree_idx=1,
    )

    assert main.focus_lookup is lookup
    assert extra.focus_lookup is lookup
    assert main.focus_name_lookup is names
    assert extra.focus_name_lookup is names


def test_batch_reports_progress_for_each_plan(tmp_path):
    plans = [_extra_plan(tmp_path, "TST_one"), _extra_plan(tmp_path, "TST_two")]
    progress = []

    def report(index, total, label):
        progress.append((index, total, label))

    execute_export_plans(plans, lambda _entries: None, progress=report)

    assert progress == [(1, 2, plans[0].label), (2, 2, plans[1].label)]


def test_export_leaves_a_source_that_already_holds_the_tree_untouched(tmp_path):
    """Issue #547: an unedited import is not rewritten in the tool's layout."""
    source = (
        "# Header\nshared_focus = { id = TST_a  x = 0 y = 0 cost = 5 }\n\n"
        "shared_focus = {\n    id = TST_b # odd spacing\n    x = 1\n    y = 0\n}\n"
    )
    path = tmp_path / "tree.txt"
    path.write_text(source, encoding="utf-8")
    parsed = parse_focus_tree(source, str(path))
    focuses = build_focuses(parsed, tree_idx=1)

    def plan_for(items):
        return make_extra_export_plan(
            label="tree",
            focus_path=str(path),
            focuses=items,
            tree_info={
                "type": "shared",
                "tree_id": parsed.tree_id,
                "had_wrapper": parsed.had_wrapper,
                "tree_extras": parsed.tree_extras,
            },
            focus_lookup={focus.id: focus for focus in items},
            focus_name_lookup={focus.name: focus for focus in items},
            extra_tree_idx=1,
        )

    writes = render_export_plan(plan_for(focuses)).writes
    assert writes == ()

    focuses[0].cost = 9
    writes = render_export_plan(plan_for(focuses)).writes
    assert [path for path, _text, _encoding in writes] == [str(path)]
    assert "cost = 9" in writes[0][1]
