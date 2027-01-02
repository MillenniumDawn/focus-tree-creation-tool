import copy
import json
import os
import shutil
from pathlib import Path

import pytest

from hoi4cm.core import read_file
from hoi4cm.editor.project_codec import (
    decode_project,
    encode_project,
    project_relative_path,
    read_project,
    resolve_project_paths,
    validate_project_file_path,
    write_project,
)
from hoi4cm.focus_tree.build import build_focuses, build_tree_document
from hoi4cm.focus_tree.export import export_main_tree
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.models import (
    Baseline,
    EditorWorkspace,
    Focus,
    FocusDocument,
    TreeDocument,
    TreeMetadata,
)
from hoi4cm.models.focus import MAX_FOCUS_ID


def test_legacy_two_field_project_loads_known_focus_data():
    legacy = {
        "tree_name": "legacy_tree",
        "focuses": [
            {
                "id": 91,
                "name": "duplicate",
                "x": 3,
                "y": 4,
                "cost": 7,
                "effects": [],
                "prereqs": [],
                "unknown_focus_field": {"kept": True},
            },
            {
                "id": 92,
                "name": "duplicate",
                "x": 5,
                "y": 6,
                "effects": [],
                "prereqs": [],
            },
        ],
    }

    workspace = decode_project(legacy)
    encoded = encode_project(workspace)
    restored = decode_project(encoded)

    assert workspace.main_tree.metadata.tree_id == "legacy_tree"
    assert list(restored.focuses) == [91, 92]
    assert restored.focuses[91].loc_name == ""
    assert "unknown_focus_field" not in restored.focuses[91].to_dict()
    assert restored.focuses.names["duplicate"] == (91, 92)


def test_legacy_decode_still_migrates_pixel_coords():
    legacy = {
        "tree_name": "legacy_tree",
        "focuses": [
            {
                "id": 1,
                "name": "TAG_start",
                "x": 192,
                "y": 384,
                "effects": [],
                "prereqs": [],
            }
        ],
    }

    workspace = decode_project(legacy)

    assert (workspace.focuses[1].x, workspace.focuses[1].y) == (2, 4)


def test_legacy_decode_yields_empty_file_path():
    # The app must not treat this empty file_path as "clear the export target"
    # -- loading an old project keeps whatever export file the user had chosen.
    workspace = decode_project({"tree_name": "legacy_tree", "focuses": []})

    assert workspace.main_tree.file_path == ""


def test_unresolved_script_references_survive_project_and_script_roundtrip():
    source = """focus_tree = {
        id = TST_unresolved
        focus = {
            id = TST_child
            x = 2
            y = 3
            relative_position_id = TST_missing_anchor
            prerequisite = { focus = TST_known focus = TST_missing focus = TST_known2 }
            prerequisite = { focus = TST_missing }
            mutually_exclusive = { focus = TST_missing_mutex }
        }
        focus = { id = TST_known x = 0 y = 0 }
        focus = { id = TST_known2 x = 1 y = 0 }
    }"""
    parsed = parse_focus_tree(source, "unresolved.txt")
    focuses = build_focuses(parsed, tree_idx=0)
    workspace = EditorWorkspace(
        focuses=FocusDocument(focuses),
        main_tree=TreeDocument(
            metadata=TreeMetadata(
                tree_id=parsed.tree_id,
                country_tag=parsed.country_tag,
                country_raw=parsed.country_raw,
                cfp_x=parsed.cfp_x,
                cfp_y=parsed.cfp_y,
            ),
            had_wrapper=parsed.had_wrapper,
        ),
    )
    restored = decode_project(encode_project(workspace))
    child = next(iter(restored.focuses.values()))
    output = export_main_tree(
        list(restored.focuses.values()),
        {"tree_id": parsed.tree_id, "country_tag": "TST", "cfp_x": 0, "cfp_y": 0},
        focus_lookup=dict(restored.focuses.items()),
    )
    reparsed = build_focuses(parse_focus_tree(output, "roundtrip.txt"), tree_idx=0)

    known = restored.focuses.find_by_name("TST_known")
    known2 = restored.focuses.find_by_name("TST_known2")
    assert known is not None and known2 is not None
    assert child.prereqs == [[known.id, known2.id], []]
    assert child._unresolved_prereqs == [["TST_missing"], ["TST_missing"]]
    assert child._unresolved_mutex == ["TST_missing_mutex"]
    assert child.relative_position_id == "TST_missing_anchor"
    assert child._build_gx == 2 and child._build_gy == 3
    prereq_line = next(
        line
        for line in output.splitlines()
        if "TST_known" in line and "TST_missing" in line
    )
    assert {value.strip() for value in prereq_line.split("focus = ")[1:]} == {
        "TST_known",
        "TST_known2",
        "TST_missing }",
    }
    assert reparsed[0]._unresolved_prereqs == child._unresolved_prereqs
    assert reparsed[0]._unresolved_mutex == child._unresolved_mutex
    assert reparsed[0].relative_position_id == child.relative_position_id


def test_v2_decode_drops_absolute_file_paths(tmp_path):
    project = {
        "format": "hoi4cm-project",
        "version": 2,
        "workspace": {
            "main_tree": {"file_path": str(tmp_path / "main.txt")},
            "extra_trees": [{"file_path": str(tmp_path / "shared.txt")}],
        },
    }

    workspace = decode_project(project)

    assert workspace.main_tree.file_path == ""
    assert workspace.extra_trees[0].file_path == ""


def test_v2_decode_drops_parent_file_paths():
    project = {
        "format": "hoi4cm-project",
        "version": 2,
        "workspace": {
            "main_tree": {"file_path": "C:\\outside.txt"},
            "extra_trees": [{"file_path": "..\\outside.txt"}],
        },
    }

    workspace = decode_project(project)

    assert workspace.main_tree.file_path == ""
    assert workspace.extra_trees[0].file_path == ""


def test_validate_project_file_path_requires_containment(tmp_path):
    base = tmp_path / "mod"
    base.mkdir()

    assert validate_project_file_path(str(tmp_path / "outside.txt"), base) == ""
    relative = "common/national_focus/shared.txt"
    expected = base / relative
    assert validate_project_file_path(relative, base) == str(expected)
    assert validate_project_file_path(str(expected), base) == str(expected)


def test_project_destinations_save_relative_and_resolve_after_moving_the_mod(tmp_path):
    mod = tmp_path / "mod"
    main_file = mod / "common" / "national_focus" / "05_TST.txt"
    extra_file = mod / "common" / "national_focus" / "shared_tst.txt"
    for file in (main_file, extra_file):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("", encoding="utf-8")
    workspace = EditorWorkspace(
        focuses=FocusDocument(),
        main_tree=TreeDocument(
            file_path=project_relative_path(str(main_file), str(mod))
        ),
        extra_trees=[
            TreeDocument(
                tree_type="shared",
                file_path=project_relative_path(str(extra_file), str(mod)),
            )
        ],
    )
    project = tmp_path / "project.json"

    write_project(project, workspace)

    text = project.read_text(encoding="utf-8")
    saved = json.loads(text)["workspace"]
    assert saved["main_tree"]["file_path"] == "common/national_focus/05_TST.txt"
    assert (
        saved["extra_trees"][0]["file_path"] == "common/national_focus/shared_tst.txt"
    )
    assert str(tmp_path) not in text
    restored = read_project(project)
    assert getattr(restored, "_rejected_file_paths", None) == ()
    moved = tmp_path / "moved"
    shutil.copytree(mod, moved)
    for root in (mod, moved):
        main_path = validate_project_file_path(restored.main_tree.file_path, root)
        extra_path = validate_project_file_path(restored.extra_trees[0].file_path, root)
        assert main_path == str((root / "common/national_focus/05_TST.txt").resolve())
        assert extra_path == str(
            (root / "common/national_focus/shared_tst.txt").resolve()
        )
        assert Path(main_path).is_file()
        assert Path(extra_path).is_file()


def test_a_project_remembers_the_files_its_trees_were_read_from(tmp_path):
    mod, moved = tmp_path / "mod", tmp_path / "moved"
    paths = [str(mod / name) for name in ("main.txt", "shared.txt")]
    scripts = ["focus_tree = {}", "x"]
    texts = [{"english": {"A": "Älpha"}}, {}]
    written = {"english": {"A": "Mine"}, "german": {"A": "Meins"}}

    def copied_in(root: Path) -> str:
        return str(root / "copy.txt")

    main, shared = (
        TreeDocument(file_path=path, baseline=Baseline.of(path, script, known))
        for path, script, known in zip(paths, scripts, texts, strict=True)
    )
    for place in (mod, tmp_path / "another mod"):
        path = copied_in(place)
        main.baseline.update(Baseline.of(path, "copy", written, place=str(place)))
    project = tmp_path / "project.json"
    write_project(
        project, EditorWorkspace(main_tree=main, extra_trees=[shared]), str(mod)
    )
    assert "another" not in project.read_text(encoding="utf-8")

    moved.mkdir()
    for path, script in zip(paths, scripts, strict=True):
        (moved / Path(path).name).write_text(script, encoding="utf-8")
    restored = read_project(project)
    # The mod can be loaded after the project.
    assert restored.main_tree.baseline.texts(str(moved)) == written
    resolve_project_paths(restored, str(moved))
    assert restored.main_tree.baseline.texts(str(moved)) == written
    assert restored.main_tree.baseline.texts(str(tmp_path)) == {}

    assert restored.main_tree.extras == {}
    assert restored.main_tree.baseline.script(copied_in(moved)) == "copy"
    assert restored.main_tree.baseline.script(copied_in(mod)) is None
    trees = (restored.main_tree, *restored.extra_trees)
    assert [
        tree.baseline.script(path.replace(str(mod), str(moved)))
        for tree, path in zip(trees, paths, strict=True)
    ] == scripts
    assert [tree.baseline.read_texts() for tree in trees] == texts


def test_a_project_waits_for_the_mod_that_has_its_files(tmp_path):
    mod, other = tmp_path / "mod", tmp_path / "other"
    for root in (mod, other):
        root.mkdir()
    for path in (mod / "main.txt", mod / "shared.txt", other / "shared.txt"):
        path.write_text("x", encoding="utf-8")
    trees = [
        TreeDocument(file_path=str(mod / name), baseline=Baseline.of(name, "x"))
        for name in ("main.txt", "shared.txt")
    ]
    saved = EditorWorkspace(main_tree=trees[0], extra_trees=trees[1:])
    workspace = decode_project(encode_project(saved, str(mod)))
    # A file that was opened itself keeps its path.
    own = os.path.join(mod, ".", "shared.txt")
    workspace.extra_trees.append(
        TreeDocument(file_path=own, baseline=Baseline.of(own, "x"))
    )

    def paths() -> list[str]:
        opened = (workspace.main_tree, *workspace.extra_trees)
        known = [tree.baseline.known[0].path for tree in opened]
        return [*(tree.file_path for tree in opened), *known]

    resolve_project_paths(workspace, None)
    assert paths() == ["main.txt", "shared.txt", own] * 2
    resolve_project_paths(workspace, str(other))
    in_other = str((other / "shared.txt").resolve())
    assert paths() == ["main.txt", in_other, own] * 2
    resolve_project_paths(workspace, str(mod))
    in_mod = str((mod / "main.txt").resolve())
    assert paths() == [in_mod, in_other, own] * 2


def test_a_project_without_known_files_does_not_mention_them(tmp_path):
    outside = str(tmp_path / "outside.txt")
    tree = TreeDocument(baseline=Baseline.of(outside, "x"))
    data = encode_project(EditorWorkspace(main_tree=tree), str(tmp_path / "mod"))
    assert "baseline" not in data["workspace"]["main_tree"]
    assert decode_project(data).main_tree.baseline == Baseline()
    data["workspace"]["main_tree"]["baseline"] = "not an object"
    data["workspace"]["main_tree"]["baseline_texts"] = ["not a text"]
    assert decode_project(data).main_tree.baseline == Baseline()


def test_the_texts_of_a_tree_outside_the_mod_are_saved(tmp_path):
    texts = {"english": {"TST_a": "Alpha"}}
    baseline = Baseline.of(str(tmp_path / "outside.txt"), "x", texts)
    workspace = EditorWorkspace(main_tree=TreeDocument(baseline=baseline))
    tree = decode_project(encode_project(workspace, str(tmp_path / "mod"))).main_tree
    assert tree.baseline.known == [] and tree.baseline.read_texts() == texts
    assert tree.extras == {}


@pytest.mark.parametrize("version", ["legacy", "current"])
def test_effects_of_an_older_project_are_upgraded(version):
    old = {"type": "set_state_owner", "fields": {"tag": "GER"}}
    saved = {"id": 1, "name": "TST_a", "effects": [old, "broken"]}
    data = {"tree_name": "TST", "focuses": [saved]}
    if version == "current":
        data = encode_project(EditorWorkspace())
        data["workspace"]["focuses"] = [saved]
    [focus] = decode_project(data).focuses.values()
    assert focus.effects == [{"type": "set_state_owner_to", "fields": {"tag": "GER"}}]


@pytest.mark.parametrize("version", ["legacy", "current"])
def test_a_tree_of_an_older_project_lost_its_decimals_until_it_is_imported(version):
    data = {"tree_name": "TST", "focuses": []}
    if version == "current":
        data = encode_project(EditorWorkspace())
        assert data["workspace"]["main_tree"].pop("decimals") is True
    workspace = decode_project(data)
    parsed = parse_focus_tree("shared_focus = { id = A x = 1 y = 1.5 }", "tst.txt")
    workspace.extra_trees.append(build_tree_document(parsed, "shared", "tst.txt"))
    for _ in range(2):
        [imported] = workspace.extra_trees
        assert workspace.main_tree.decimals_lost and not imported.decimals_lost
        workspace = decode_project(encode_project(workspace))
    assert workspace.main_tree.extras == {}


def test_a_project_of_a_pre_release_remembers_one_file():
    known = Baseline.of("main.txt", "x")
    data = encode_project(EditorWorkspace(main_tree=TreeDocument(baseline=known)))
    tree = data["workspace"]["main_tree"]
    [tree["baseline"]] = tree["baseline"]
    assert decode_project(data).main_tree.baseline == known


def test_project_relative_path_keeps_a_safe_relative_path(tmp_path):
    relative = "common/national_focus/shared.txt"

    assert project_relative_path(relative, str(tmp_path)) == relative
    assert project_relative_path(relative, None) == relative
    assert project_relative_path("common\\national_focus\\x.txt", None) == (
        "common/national_focus/x.txt"
    )


def test_project_relative_path_makes_a_contained_absolute_path_relative(tmp_path):
    inside = tmp_path / "common" / "x.txt"

    assert project_relative_path(str(inside), str(tmp_path)) == "common/x.txt"
    assert project_relative_path(inside, str(tmp_path)) == "common/x.txt"


@pytest.mark.parametrize(
    "path",
    [
        "",
        None,
        42,
        "../outside.txt",
        "common/../../outside.txt",
        "..\\outside.txt",
        "C:\\mods\\x.txt",
        "C:x.txt",
        "\\\\server\\share\\x.txt",
        "/etc/passwd",
    ],
)
def test_project_relative_path_drops_unsafe_input(tmp_path, path):
    assert project_relative_path(path, str(tmp_path)) == ""


def test_project_relative_path_drops_absolute_paths_outside_the_root(tmp_path):
    mod = tmp_path / "mod"
    mod.mkdir()

    assert project_relative_path(str(tmp_path / "outside.txt"), str(mod)) == ""
    assert project_relative_path(str(tmp_path / "mod_evil" / "x.txt"), str(mod)) == ""
    assert (
        project_relative_path(str(mod / "common" / ".." / ".." / "x.txt"), str(mod))
        == ""
    )
    assert project_relative_path(str(mod), str(mod)) == ""


@pytest.mark.parametrize("root", [None, ""])
def test_project_relative_path_drops_absolute_paths_without_a_root(tmp_path, root):
    assert project_relative_path(str(tmp_path / "x.txt"), root) == ""


def test_project_relative_path_drops_a_symlink_that_escapes_the_root(tmp_path):
    mod = tmp_path / "mod"
    outside = tmp_path / "outside"
    mod.mkdir()
    outside.mkdir()
    try:
        (mod / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")

    assert project_relative_path(str(mod / "link" / "x.txt"), str(mod)) == ""


def test_v2_roundtrip_preserves_workspace_and_tree_metadata():
    main = Focus(id=1, x=1, y=2)
    main.id = MAX_FOCUS_ID
    main.name = "same_name"
    main.loc_name = "Same Name"
    extra = Focus(id=2, x=8, y=9)
    extra.id = 7
    extra.name = "same_name"
    extra.tree_idx = 1
    workspace = EditorWorkspace(
        focuses=FocusDocument((main, extra)),
        main_tree=TreeDocument(
            metadata=TreeMetadata(
                tree_id="main_tree",
                country_tag="ABC",
                country_name="Example",
                country_raw="factor = 0",
                focus_prefix="ABC_",
                cfp_x=11,
                cfp_y=12,
                shared_focuses=["shared_tree"],
                joint_focuses=["joint_tree"],
            ),
            metadata_extras={"future_metadata_field": {"kept": True}},
        ),
        extra_trees=[
            TreeDocument(
                metadata=TreeMetadata(tree_id="shared_tree", country_tag="ABC"),
                tree_type="shared",
                file_path="common/national_focus/shared.txt",
                had_wrapper=False,
                extras={"future_tree_field": 42},
            )
        ],
        canvas_min=(-4, -5),
        canvas_max=(40, 50),
        canvas_extras={"future_canvas_field": [1, 2, 3]},
        default_focus_prefix="ABC_",
        workspace_extras={"future_workspace_field": {"enabled": True}},
        extras={"future_root_field": [1, 2, 3]},
    )

    restored = decode_project(encode_project(workspace))

    assert restored.main_tree.metadata == workspace.main_tree.metadata
    assert restored.extra_trees == workspace.extra_trees
    assert restored.canvas_min == (-4, -5)
    assert restored.canvas_max == (40, 50)
    assert restored.canvas_extras == {"future_canvas_field": [1, 2, 3]}
    assert restored.default_focus_prefix == "ABC_"
    assert restored.workspace_extras == {"future_workspace_field": {"enabled": True}}
    assert restored.extras == {"future_root_field": [1, 2, 3]}
    assert list(restored.focuses) == [MAX_FOCUS_ID, extra.id]
    assert restored.focuses[MAX_FOCUS_ID].loc_name == "Same Name"
    assert restored.focuses.names["same_name"] == (MAX_FOCUS_ID, extra.id)


def test_a_copy_in_a_project_of_an_older_version_has_a_tree():
    """There, a copy was missing in its tree and stayed when the tree was unloaded."""
    focuses = [{"id": 1}, {"id": 2, "tree_idx": 1}, {"id": 3, "tree_idx": 1}]
    trees = [{"metadata": {"tree_id": "shared"}, "focus_ids": [2]}]
    project = {"version": 2, "workspace": {"focuses": focuses, "extra_trees": trees}}

    loaded = decode_project(project)
    assert loaded.focuses.ids_in_tree(1) == {2, 3}
    saved = encode_project(loaded)["workspace"]
    assert saved["extra_trees"][0]["focus_ids"] == [2, 3]
    assert saved["main_tree"]["focus_ids"] == [1]

    trees.clear()
    unloaded = decode_project(project)
    assert unloaded.focuses.ids_in_tree(0) == {1, 2, 3}


def test_new_document_ids_are_independent_after_large_project_roundtrip():
    """A loaded large ID does not affect a different document's allocator."""
    assert FocusDocument().new_focus().id == 1


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("ids", [(MAX_FOCUS_ID + 1, MAX_FOCUS_ID + 2), (7, "7")])
def test_invalid_project_ids_reject_without_losing_existing_data(legacy, ids):
    existing = Focus(id=3)
    live = FocusDocument([existing])
    focuses = [
        {"id": 20, "name": "valid_first"},
        {"id": ids[0], "name": "first", "mutex": [ids[1]]},
        {"id": ids[1], "name": "second", "prereqs": [[ids[0]]]},
    ]
    project = (
        {"focuses": focuses}
        if legacy
        else {
            "format": "hoi4cm-project",
            "version": 2,
            "workspace": {
                "focuses": focuses,
                "main_tree": {"focus_ids": [ids[0]]},
                "extra_trees": [{"focus_ids": [ids[1]]}],
            },
        }
    )
    original = copy.deepcopy(project)
    with pytest.raises(ValueError, match="focus.*id"):
        live.load(decode_project(project).focuses)

    assert project == original
    assert list(live.values()) == [existing]


def test_duplicate_document_load_keeps_existing_data():
    existing = Focus(id=4)
    document = FocusDocument([existing])
    revision = document.revision
    first = Focus.from_dict({"id": 7, "name": "first"})
    second = Focus.from_dict({"id": 7, "name": "second"})

    with pytest.raises(ValueError, match="duplicate id: 7"):
        document.load([first, second])

    assert list(document.values()) == [existing]
    assert document.revision == revision
    assert document.first_by_name == {existing.name: existing.id}


def test_near_cap_add_duplicate_save_reload_preserves_ids_and_references(tmp_path):
    parent = Focus.from_dict({"id": MAX_FOCUS_ID - 2, "name": "parent"})
    child = Focus(id=MAX_FOCUS_ID - 1)
    child.name = "child"
    child.tree_idx = 1
    child.prereqs = [[parent.id]]
    child.mutex = [parent.id]
    workspace = EditorWorkspace(
        focuses=FocusDocument([parent, child]),
        main_tree=TreeDocument(),
        extra_trees=[TreeDocument()],
    )
    duplicate = child.duplicate(workspace.focuses.allocate_id())
    duplicate.name = "duplicate"
    workspace.focuses.add(duplicate)
    path = tmp_path / "at_cap.json"

    write_project(path, workspace)
    restored = read_project(path)

    assert encode_project(restored) == encode_project(workspace)
    assert set(restored.focuses) == {MAX_FOCUS_ID - 2, MAX_FOCUS_ID - 1, MAX_FOCUS_ID}
    assert restored.focuses[child.id].prereqs == [[parent.id]]
    assert restored.focuses[duplicate.id].mutex == [parent.id]
    with pytest.raises(ValueError, match="allocator exhausted"):
        restored.focuses.allocate_id()
    assert encode_project(restored) == encode_project(workspace)


def test_v2_roundtrip_preserves_grid_coords_that_are_multiples_of_96():
    """Grid coords that happen to be multiples of 96 (XGRID) must survive a
    current-format save/load unchanged -- they aren't legacy pixel coords."""
    focus = Focus(id=6, x=96, y=192)
    workspace = EditorWorkspace(
        focuses=FocusDocument([focus]),
        main_tree=TreeDocument(metadata=TreeMetadata(tree_id="TAG_focus_tree")),
    )

    restored = decode_project(encode_project(workspace))

    assert (restored.focuses[focus.id].x, restored.focuses[focus.id].y) == (96, 192)


def test_imported_focus_export_survives_project_save_load(tmp_path):
    fixture = (
        Path(__file__).parent / "fixtures" / "focus_trees" / "project_roundtrip.txt"
    )
    source = read_file(str(fixture))
    assert source is not None

    parsed = parse_focus_tree(source, str(fixture))
    focuses = build_focuses(parsed, tree_idx=0)
    workspace = EditorWorkspace(
        focuses=FocusDocument(focuses),
        main_tree=TreeDocument(
            metadata=TreeMetadata(
                tree_id=parsed.tree_id,
                country_tag=parsed.country_tag,
                country_raw=parsed.country_raw,
                cfp_x=parsed.cfp_x,
                cfp_y=parsed.cfp_y,
                shared_focuses=parsed.shared_refs,
                joint_focuses=parsed.joint_refs,
            ),
            had_wrapper=parsed.had_wrapper,
        ),
    )

    def export(workspace):
        return export_main_tree(
            list(workspace.focuses.values()),
            {
                "tree_id": workspace.main_tree.metadata.tree_id,
                "country_tag": workspace.main_tree.metadata.country_tag,
                "country_raw": workspace.main_tree.metadata.country_raw,
                "cfp_x": workspace.main_tree.metadata.cfp_x,
                "cfp_y": workspace.main_tree.metadata.cfp_y,
                "shared_focuses": workspace.main_tree.metadata.shared_focuses,
                "joint_focuses": workspace.main_tree.metadata.joint_focuses,
                "tree_extras": workspace.main_tree.extras,
            },
            focus_lookup=dict(workspace.focuses.items()),
        )

    direct_export = export(workspace)
    write_project(tmp_path / "project.json", workspace)
    restored = read_project(tmp_path / "project.json")
    assert export(restored) == direct_export

    imported = next(focus for focus in focuses if focus.name == "TST_project_child")
    reloaded = restored.focuses.find_by_name("TST_project_child")
    assert reloaded is not None
    for attr in (
        "_raw_gx",
        "_raw_gy",
        "_rel_dx",
        "_rel_dy",
        "_joint_extra",
        "_script_extras",
    ):
        assert getattr(reloaded, attr) == getattr(imported, attr)


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        2,
        {},
        {"tree_name": "TST"},
        {"focuses": {}},
        {"version": 2, "workspace": {"name": "unrelated"}},
        {"version": 2, "workspace": {"focuses": None}},
    ],
)
def test_unrecognized_json_is_not_a_project(payload):
    with pytest.raises(ValueError, match="not a HOI4 Content Maker project"):
        decode_project(payload)


def test_corrupt_project_format_and_workspace_are_rejected():
    with pytest.raises(ValueError, match="unsupported project format"):
        decode_project({"format": "not-hoi4cm", "version": 2, "workspace": {}})

    with pytest.raises(ValueError, match="project workspace must be an object"):
        decode_project({"format": "hoi4cm-project", "version": 2, "workspace": []})


def test_malformed_canvas_and_metadata_use_defaults():
    project = {
        "format": "hoi4cm-project",
        "version": 2,
        "workspace": {
            "canvas": "not an object",
            "main_tree": {"metadata": "not an object"},
        },
    }

    restored = decode_project(project)

    assert restored.canvas_min == (0, 0)
    assert restored.canvas_max == (9, 9)
    assert restored.canvas_extras == {}
    assert restored.main_tree.metadata == TreeMetadata()


def test_future_project_version_is_rejected_without_legacy_fallback():
    project = {
        "format": "hoi4cm-project",
        "version": 3,
        "workspace": {"focuses": [{"id": 1, "name": "kept"}]},
    }

    with pytest.raises(ValueError, match="unsupported project version"):
        decode_project(project)


# ── on-disk writes (issue #46) ───────────────────────────────────────


def _one_focus_workspace():
    focus = Focus(id=7, x=1, y=2)
    focus.name = "TAG_start"
    return EditorWorkspace(
        focuses=FocusDocument([focus]),
        main_tree=TreeDocument(metadata=TreeMetadata(tree_id="TAG_focus_tree")),
    )


def test_write_project_round_trips_through_a_file(tmp_path):
    path = tmp_path / "nested" / "project.json"

    write_project(path, _one_focus_workspace())

    restored = read_project(path)
    assert restored.main_tree.metadata.tree_id == "TAG_focus_tree"
    assert [f.name for f in restored.focuses.values()] == ["TAG_start"]


def test_failed_project_write_keeps_the_previous_save(tmp_path, monkeypatch):
    path = tmp_path / "project.json"
    write_project(path, _one_focus_workspace())
    original = path.read_text(encoding="utf-8")
    monkeypatch.setattr(
        "hoi4cm.mod.workspace_files.os.replace",
        lambda *_args: (_ for _ in ()).throw(OSError("disk full")),
    )

    with pytest.raises(OSError, match="disk full"):
        write_project(path, _one_focus_workspace())

    assert path.read_text(encoding="utf-8") == original
    assert list(tmp_path.glob(".*.tmp")) == []


# ── duplicate after load (issue #116) ────────────────────────────


def test_duplicate_after_save_load_gets_a_small_unique_id():
    workspace = EditorWorkspace(
        focuses=FocusDocument([Focus(id=9, x=1, y=1), Focus(id=10, x=2, y=2)]),
        main_tree=TreeDocument(metadata=TreeMetadata(tree_id="TAG_focus_tree")),
    )

    restored = decode_project(encode_project(workspace))
    existing_ids = set(restored.focuses)
    original = restored.focuses[max(existing_ids)]
    duplicate = original.duplicate(restored.focuses.allocate_id())

    assert duplicate.id not in existing_ids
    assert duplicate.id < 100_000


def test_imported_tree_comments_survive_project_save_load(tmp_path):
    """Issue #534: tree-level comments ride in tree_extras through a project."""
    source = (
        "# Header\nfocus_tree = {\n\tid = TST_tree\n"
        "\t# Before a\n\tfocus = {\n\t\tid = TST_a\n\t}\n}\n"
    )
    parsed = parse_focus_tree(source, "x.txt")
    workspace = EditorWorkspace(
        focuses=FocusDocument(build_focuses(parsed, tree_idx=0)),
        main_tree=TreeDocument(
            metadata=TreeMetadata(tree_id=parsed.tree_id),
            extras={"tree_extras": parsed.tree_extras},
        ),
    )
    write_project(tmp_path / "project.json", workspace)
    restored = read_project(tmp_path / "project.json")
    assert restored.main_tree.extras["tree_extras"] == {
        "#comments": {"head": ["# Header"], "focus:TST_a": ["# Before a"]},
        "#no_continuous_focus_position": True,
    }
