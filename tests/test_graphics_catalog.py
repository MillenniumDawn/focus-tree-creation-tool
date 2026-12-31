import json
import os
import sqlite3

import pytest

from hoi4cm.core.paths import read_file as _read_file
from hoi4cm.mod import graphics_catalog as graphics_catalog_module
from hoi4cm.mod import scan_cache
from hoi4cm.mod.graphics_catalog import (
    DirectoryRecord,
    FileStamp,
    GfxFileRecord,
    GraphicsCatalog,
    GraphicsScanConfig,
    GraphicsSnapshot,
    ImageRecord,
    PathReference,
)
from hoi4cm.mod.workspace_cache import WorkspaceCache


def read_file(path: str) -> str:
    content = _read_file(path)
    assert content is not None
    return content


@pytest.fixture(autouse=True)
def isolate_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(scan_cache, "STATE_DIR", str(tmp_path / "state"))


@pytest.fixture
def graphics_tree(tmp_path):
    interface = tmp_path / "interface"
    goals = tmp_path / "gfx" / "interface" / "goals"
    ideas = tmp_path / "gfx" / "interface" / "ideas"
    decisions = tmp_path / "gfx" / "decisions"
    interface.mkdir()
    goals.mkdir(parents=True)
    ideas.mkdir(parents=True)
    decisions.mkdir(parents=True)
    (interface / "assets.gfx").write_text(
        'spriteType = { name = "GFX_focus_declared" '
        'texturefile = "gfx/interface/goals/declared.dds" }\n'
    )
    (goals / "disk_focus.dds").write_bytes(b"focus")
    (ideas / "disk_idea.png").write_bytes(b"idea")
    (decisions / "disk_decision.tga").write_bytes(b"decision")
    return tmp_path


def _config(**overrides):
    values = {
        "path_goals": "gfx/interface/goals",
        "path_ideas_gfx": "gfx/interface/ideas",
        "custom_gfx_dirs": (),
    }
    values.update(overrides)
    return GraphicsScanConfig(**values)


def test_warm_catalog_load_restats_without_walking_or_reparsing(graphics_tree):
    first = GraphicsCatalog()
    cold_maps = first.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert first.last_metrics.cache_status == "miss"
    assert first.last_metrics.directory_listings > 0
    assert first.last_metrics.image_stats == 3
    assert first.last_metrics.gfx_reads == 1

    second = GraphicsCatalog()
    warm_maps = second.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert second.last_metrics.cache_status == "hit"
    assert second.last_metrics.directory_listings == 0
    # Warm loads restat the known images (cheap) so an in-place overwrite is
    # caught, but they never rewalk directories or reparse .gfx files.
    assert second.last_metrics.image_stats == 3
    assert second.last_metrics.gfx_reads == 0
    assert warm_maps == cold_maps


def test_unreadable_gfx_preserves_siblings_and_is_retried(graphics_tree):
    unreadable = graphics_tree / "interface" / "unreadable.gfx"
    unreadable.write_text(
        'spriteType = { name = "GFX_focus_unreadable" '
        'texturefile = "gfx/interface/goals/unreadable.dds" }\n'
    )
    failed_reads = set()

    def fail_one(path):
        if path == str(unreadable):
            failed_reads.add(path)
            return None
        return read_file(path)

    first = GraphicsCatalog()
    maps = first.refresh(str(graphics_tree), _config(), read_text=fail_one)

    assert maps.sprites["GFX_focus_declared"].endswith("declared.dds")
    assert "GFX_focus_unreadable" not in maps.sprites
    assert first._snapshot.unreadable_gfx == (
        PathReference("mod", "interface/unreadable.gfx"),
    )

    second = GraphicsCatalog()
    warm_maps = second.refresh(str(graphics_tree), _config(), read_text=read_file)

    assert second.last_metrics.cache_status == "miss"
    assert failed_reads == {str(unreadable)}
    assert warm_maps.sprites["GFX_focus_unreadable"].endswith("unreadable.dds")


def test_declaring_files_follow_what_is_written(graphics_tree):
    def declare(name, *sprites):
        path = graphics_tree / "interface" / name
        path.write_text(
            "".join(
                f'spriteType = {{ name = "{sprite}" texturefile = "x.dds" }}\n'
                for sprite in sprites
            )
        )
        return str(path)

    first = declare("a.gfx", "GFX_idea_one", "GFX_other_one", "GFX_other_two")
    second = declare("b.gfx", "GFX_idea_two", "GFX_idea_three")
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert catalog.declaring_files("GFX_idea_") == [second, first]
    assert catalog.declaring_files("GFX_none_") == []

    declare("b.gfx", "GFX_idea_two")
    declare("a.gfx", "GFX_idea_one", "GFX_idea_four")
    for path in (first, second):
        catalog.note_written(path, read_text=read_file)
    assert catalog.declaring_files("GFX_idea_") == [first, second]


def test_failed_rescan_does_not_replace_existing_graphics_cache(graphics_tree):
    config = _config()
    first = GraphicsCatalog()
    first.refresh(str(graphics_tree), config, read_text=read_file)

    gfx_file = graphics_tree / "interface" / "assets.gfx"
    gfx_file.write_text(
        'spriteType = { name = "GFX_focus_retried" '
        'texturefile = "gfx/interface/goals/retried.dds" }\n'
    )

    failed = GraphicsCatalog()
    failed_maps = failed.refresh(
        str(graphics_tree), config, read_text=lambda _path: None
    )
    assert "GFX_focus_retried" not in failed_maps.sprites
    assert "GFX_focus_declared" not in failed_maps.sprites

    retried = GraphicsCatalog()
    retried_maps = retried.refresh(str(graphics_tree), config, read_text=read_file)

    assert retried.last_metrics.cache_status == "miss"
    assert retried_maps.sprites["GFX_focus_retried"].endswith("retried.dds")


def test_note_written_ignores_unreadable_gfx_without_mutating_catalog(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    gfx_file = graphics_tree / "interface" / "assets.gfx"
    gfx_file.write_text(
        'spriteType = { name = "GFX_focus_incremental_retry" '
        'texturefile = "gfx/interface/goals/retried.dds" }\n'
    )
    reference = PathReference("mod", "interface/assets.gfx")
    old_record = catalog._gfx_files[reference]
    old_refs = dict(catalog._sprite_refs)
    old_generation = catalog.generation

    assert catalog.note_written(str(gfx_file), read_text=lambda _path: None) is None
    assert catalog._gfx_files[reference] is old_record
    assert catalog._sprite_refs == old_refs
    assert catalog.generation == old_generation

    maps = catalog.note_written(str(gfx_file), read_text=read_file)
    assert maps is not None
    assert maps.sprites["GFX_focus_incremental_retry"].endswith("retried.dds")
    assert maps.removed_sprites == ("GFX_focus_declared",)


def test_successful_incremental_retry_can_be_cached_after_failed_scan(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=lambda _path: None)
    gfx_file = graphics_tree / "interface" / "assets.gfx"

    assert catalog.note_written(str(gfx_file), read_text=read_file) is not None
    catalog.flush_cache()

    fresh = GraphicsCatalog()
    maps = fresh.refresh(str(graphics_tree), _config(), read_text=read_file)

    assert fresh.last_metrics.cache_status == "hit"
    assert maps.sprites["GFX_focus_declared"].endswith("declared.dds")


class _FailingStatEntry:
    """DirEntry stand-in whose stat() fails; DirEntry attributes are read-only."""

    def __init__(self, entry):
        self._entry = entry

    def stat(self, *, follow_symlinks=True):
        raise PermissionError("injected entry stat failure")

    def __getattr__(self, name):
        return getattr(self._entry, name)


def _inject_scandir_failure(monkeypatch, *, directory, fail_stat_of=None):
    """Fail the first listing of *directory* (or the first stat of one entry)."""
    real_scandir = os.scandir
    failed = []

    def flaky_scandir(path):
        if os.fspath(path) != str(directory) or failed:
            return real_scandir(path)
        if fail_stat_of is None:
            failed.append(path)
            raise PermissionError("injected listing failure")
        failed.append(path)
        return iter(
            [
                _FailingStatEntry(entry) if entry.name == fail_stat_of else entry
                for entry in real_scandir(path)
            ]
        )

    monkeypatch.setattr(graphics_catalog_module.os, "scandir", flaky_scandir)
    return failed


@pytest.mark.parametrize("failure", ["listing", "entry_stat"])
def test_transient_scan_failure_is_not_persisted_and_recovers(
    graphics_tree, monkeypatch, failure
):
    ideas = graphics_tree / "gfx" / "interface" / "ideas"
    failed = _inject_scandir_failure(
        monkeypatch,
        directory=ideas,
        fail_stat_of="disk_idea.png" if failure == "entry_stat" else None,
    )

    first = GraphicsCatalog()
    partial = first.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert failed
    assert first._snapshot.incomplete
    assert not any(
        path.endswith("disk_idea.png") for path in partial.idea_sprites.values()
    )
    assert any(path.endswith("disk_focus.dds") for path in partial.sprites.values())
    assert partial.sprites["GFX_focus_declared"].endswith("declared.dds")

    # Nothing changed on disk, yet the partial scan must not validate.
    recovered = GraphicsCatalog()
    full = recovered.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert recovered.last_metrics.cache_status == "miss"
    assert not recovered._snapshot.incomplete
    assert any(path.endswith("disk_idea.png") for path in full.idea_sprites.values())

    warm = GraphicsCatalog()
    warm_maps = warm.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert warm.last_metrics.cache_status == "hit"
    assert warm.last_metrics.directory_listings == 0
    assert warm_maps == full


def test_incomplete_scan_stays_unpersisted_after_incremental_write(
    graphics_tree, monkeypatch
):
    ideas = graphics_tree / "gfx" / "interface" / "ideas"
    _inject_scandir_failure(monkeypatch, directory=ideas)
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    extra = graphics_tree / "gfx" / "interface" / "goals" / "extra.dds"
    extra.write_bytes(b"extra")
    assert catalog.note_written(str(extra), read_text=read_file) is not None
    catalog.flush_cache()

    fresh = GraphicsCatalog()
    fresh.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert fresh.last_metrics.cache_status == "miss"


@pytest.mark.parametrize(
    ("stale_kind", "expected_metrics", "expected_calls"),
    [
        ("directory", (1, 0, 0), ("first",)),
        ("gfx", (2, 1, 0), ("first", "second", "first.gfx")),
        (
            "image",
            (2, 2, 1),
            ("first", "second", "first.gfx", "second.gfx", "first.png"),
        ),
    ],
)
def test_snapshot_validation_stops_at_first_stale_stamp(
    tmp_path, monkeypatch, stale_kind, expected_metrics, expected_calls
):
    first_directory = tmp_path / "first"
    second_directory = tmp_path / "second"
    first_directory.mkdir()
    second_directory.mkdir()
    first_gfx = tmp_path / "first.gfx"
    second_gfx = tmp_path / "second.gfx"
    first_gfx.write_text("")
    second_gfx.write_text("")
    first_image = tmp_path / "first.png"
    second_image = tmp_path / "second.png"
    first_image.write_bytes(b"first")
    second_image.write_bytes(b"second")

    def stamp(path):
        stat = os.stat(path)
        return FileStamp(stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)

    stale_stamp = FileStamp(-1, -1, -1)
    directory_records = (
        DirectoryRecord(
            PathReference("mod", "first"),
            True,
            stale_stamp if stale_kind == "directory" else stamp(first_directory),
        ),
        DirectoryRecord(PathReference("mod", "second"), True, stamp(second_directory)),
    )
    gfx_records = (
        GfxFileRecord(
            PathReference("mod", "first.gfx"),
            stale_stamp if stale_kind == "gfx" else stamp(first_gfx),
            (),
        ),
        GfxFileRecord(PathReference("mod", "second.gfx"), stamp(second_gfx), ()),
    )
    image_records = (
        ImageRecord(
            PathReference("mod", "first.png"),
            stale_stamp if stale_kind == "image" else stamp(first_image),
        ),
        ImageRecord(PathReference("mod", "second.png"), stamp(second_image)),
    )
    snapshot = GraphicsSnapshot(
        directories=directory_records,
        images=image_records,
        gfx_files=gfx_records,
    )

    calls = []
    real_stat = os.stat

    def tracked_stat(path):
        calls.append(path)
        return real_stat(path)

    monkeypatch.setattr(graphics_catalog_module.os, "stat", tracked_stat)
    catalog = GraphicsCatalog()

    assert not catalog._snapshot_is_current(snapshot, {"mod": str(tmp_path)})
    assert catalog.last_metrics.directory_stats == expected_metrics[0]
    assert catalog.last_metrics.gfx_file_stats == expected_metrics[1]
    assert catalog.last_metrics.image_stats == expected_metrics[2]
    assert calls == [str(tmp_path / path) for path in expected_calls]


def _stored_graphics_rows(root):
    connection = sqlite3.connect(scan_cache.database_path(str(root)))
    with connection:
        rows = connection.execute(
            "SELECT schema_version, data FROM graphics_snapshot"
        ).fetchall()
    connection.close()
    return rows


def test_cached_snapshot_stores_only_the_inventory(graphics_tree):
    GraphicsCatalog().refresh(str(graphics_tree), _config(), read_text=read_file)

    [(_version, encoded)] = _stored_graphics_rows(graphics_tree)
    assert set(json.loads(encoded)) == {
        "directories",
        "images",
        "gfx_files",
        "unreadable_gfx",
    }


def test_snapshot_from_an_older_cache_version_is_rescanned(graphics_tree):
    GraphicsCatalog().refresh(str(graphics_tree), _config(), read_text=read_file)
    connection = sqlite3.connect(scan_cache.database_path(str(graphics_tree)))
    with connection:
        connection.execute(
            "UPDATE graphics_snapshot SET schema_version = ?",
            (graphics_catalog_module._CACHE_VERSION - 1,),
        )
    connection.close()

    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    assert catalog.last_metrics.cache_status == "miss"
    assert "GFX_focus_disk_focus" in maps.sprites
    [(version, _encoded)] = _stored_graphics_rows(graphics_tree)
    assert version == graphics_catalog_module._CACHE_VERSION


def test_event_pictures_dir_outside_gfx_is_catalogued(graphics_tree):
    events = graphics_tree / "event_pictures"
    events.mkdir()
    (events / "war_scene.dds").write_bytes(b"scene")

    catalog = GraphicsCatalog()
    catalog.refresh(
        str(graphics_tree),
        _config(path_event_pictures="event_pictures"),
        read_text=read_file,
    )

    found = [catalog.path_for(asset) for asset in catalog.query(under=str(events))]
    assert found == [str(events / "war_scene.dds")]


def test_in_place_image_overwrite_invalidates_cached_snapshot(graphics_tree):
    first = GraphicsCatalog()
    first.refresh(str(graphics_tree), _config(), read_text=read_file)
    before = first.resolve("GFX_focus_disk_focus")

    focus_image = graphics_tree / "gfx" / "interface" / "goals" / "disk_focus.dds"
    focus_image.write_bytes(b"focus-overwritten-with-more-bytes")

    second = GraphicsCatalog()
    second.refresh(str(graphics_tree), _config(), read_text=read_file)

    assert second.last_metrics.cache_status == "miss"
    after = second.resolve("GFX_focus_disk_focus")
    assert before is not None and after is not None
    assert after.stamp != before.stamp


def test_resolve_reports_the_current_image_stamp(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    focus_image = graphics_tree / "gfx" / "interface" / "goals" / "disk_focus.dds"
    stat = os.stat(focus_image)

    asset = catalog.resolve("GFX_focus_disk_focus")

    assert asset is not None
    assert asset.stamp == FileStamp(stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)


def test_declared_dds_uses_fallback_image_stamp(graphics_tree):
    fallback = graphics_tree / "gfx" / "interface" / "goals" / "declared.png"
    fallback.write_bytes(b"fallback")
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    asset = catalog.resolve("GFX_focus_declared")

    assert asset is not None
    stat = fallback.stat()
    assert asset.stamp == FileStamp(stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)

    fallback.write_bytes(b"new fallback with a different size")
    catalog.note_written(str(fallback), read_text=read_file)
    updated = catalog.resolve("GFX_focus_declared")

    assert updated is not None
    assert updated.stamp != asset.stamp


@pytest.mark.parametrize(
    ("setting", "source_id"),
    (
        ("path_goals", "goals"),
        ("path_ideas_gfx", "ideas"),
        ("path_event_pictures", "events"),
    ),
)
def test_incremental_changes_keep_in_mod_configured_source(
    graphics_tree, setting, source_id
):
    image_root = graphics_tree / "custom_assets" / source_id
    image_root.mkdir(parents=True)
    configured = str(image_root.relative_to(graphics_tree))
    catalog = GraphicsCatalog()
    catalog.refresh(
        str(graphics_tree), _config(**{setting: configured}), read_text=read_file
    )
    added = image_root / "added.dds"
    added.write_bytes(b"added")

    assert catalog.note_written(str(added), read_text=read_file) is not None
    assets = catalog.query(under=str(image_root))
    assert len(assets) == 1
    assert assets[0].source_id == source_id

    added.unlink()
    assert catalog.note_deleted(str(added)) is not None
    assert catalog.query(under=str(image_root)) == ()


@pytest.mark.parametrize(
    ("setting", "source_id"),
    (("path_goals", "goals"), ("path_ideas_gfx", "ideas")),
)
def test_incremental_changes_keep_external_configured_source(
    graphics_tree, tmp_path, setting, source_id
):
    image_root = tmp_path / f"external_{source_id}"
    image_root.mkdir()
    catalog = GraphicsCatalog()
    catalog.refresh(
        str(graphics_tree), _config(**{setting: str(image_root)}), read_text=read_file
    )
    added = image_root / "added.dds"
    added.write_bytes(b"added")

    assert catalog.note_written(str(added), read_text=read_file) is not None
    assets = catalog.query(under=str(image_root))
    assert len(assets) == 1
    assert assets[0].source_id == source_id

    added.unlink()
    assert catalog.note_deleted(str(added)) is not None
    assert catalog.query(under=str(image_root)) == ()


def test_cached_graphics_paths_are_relative(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    database = scan_cache.database_path(str(graphics_tree))
    connection = sqlite3.connect(database)
    with connection:
        encoded = connection.execute("SELECT data FROM graphics_snapshot").fetchone()[0]
    connection.close()
    assert str(graphics_tree) not in encoded
    data = json.loads(encoded)
    assert data["images"]
    assert not any(
        relative_path.startswith("/") for _, relative_path, *_ in data["images"]
    )


def test_catalog_query_uses_loaded_snapshot(graphics_tree, monkeypatch):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    monkeypatch.setattr(
        "hoi4cm.mod.graphics_catalog.os.scandir",
        lambda _path: pytest.fail("query must not scan the filesystem"),
    )

    assets = catalog.query(
        under=str(graphics_tree / "gfx" / "interface"), search="disk_idea"
    )
    assert [catalog.path_for(asset) for asset in assets] == [
        str(graphics_tree / "gfx" / "interface" / "ideas" / "disk_idea.png")
    ]


def test_directory_paths_lists_existing_catalogued_directories(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    paths = {os.path.normcase(path) for path in catalog.directory_paths()}
    assert os.path.normcase(str(graphics_tree / "gfx" / "interface" / "goals")) in paths
    assert os.path.normcase(str(graphics_tree / "gfx" / "interface" / "ideas")) in paths
    assert os.path.normcase(str(graphics_tree / "gfx" / "missing")) not in paths


def test_catalog_query_under_uses_directory_prefix_match(graphics_tree):
    goals = graphics_tree / "gfx" / "interface" / "goals"
    sibling = graphics_tree / "gfx" / "interface" / "goals_backup"
    (goals / "nested").mkdir()
    (goals / "nested" / "nested_goal.dds").write_bytes(b"nested")
    sibling.mkdir()
    (sibling / "disk_backup.dds").write_bytes(b"backup")

    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    results = [catalog.path_for(asset) for asset in catalog.query(under=str(goals))]
    assert results == [
        str(goals / "disk_focus.dds"),
        str(goals / "nested" / "nested_goal.dds"),
    ]
    assert str(sibling / "disk_backup.dds") not in results


def test_changed_graphics_path_uses_a_new_cache_entry(graphics_tree):
    alternate = graphics_tree / "gfx" / "alternate_ideas"
    alternate.mkdir()
    (alternate / "alternate.dds").write_bytes(b"")
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    maps = catalog.refresh(
        str(graphics_tree),
        _config(path_ideas_gfx="gfx/alternate_ideas"),
        read_text=read_file,
    )
    assert catalog.last_metrics.cache_status == "miss"
    assert "GFX_idea_alternate" in maps.idea_sprites
    assert "GFX_idea_disk_idea" not in maps.idea_sprites


def test_external_goals_creation_and_removal(graphics_tree, tmp_path_factory):
    external = tmp_path_factory.mktemp("external-goals") / "icons"
    config = _config(path_goals=str(external))

    def refresh(*, cached=True):
        return GraphicsCatalog().refresh(
            str(graphics_tree), config, read_text=read_file, use_cache=cached
        )

    fallback = refresh()
    assert "GFX_focus_disk_focus" in fallback.sprites

    external.mkdir()
    icon = external / "external.dds"
    icon.write_bytes(b"icon")
    active = refresh()
    assert active.sprites["GFX_focus_external"] == str(icon)
    assert "GFX_focus_disk_focus" not in active.sprites
    assert active == refresh(cached=False)

    icon.unlink()
    external.rmdir()

    assert refresh() == refresh(cached=False) == fallback


def test_configured_goals_path_controls_focus_images(graphics_tree):
    alternate = graphics_tree / "gfx" / "alternate_goals"
    alternate.mkdir()
    (alternate / "alternate.dds").write_bytes(b"")

    catalog = GraphicsCatalog()
    maps = catalog.refresh(
        str(graphics_tree),
        _config(path_goals="gfx/alternate_goals"),
        read_text=read_file,
    )
    assert "GFX_focus_alternate" in maps.sprites
    assert "GFX_focus_disk_focus" not in maps.sprites


def test_uppercase_gfx_file_is_decision_only(graphics_tree):
    (graphics_tree / "interface" / "upper.GFX").write_text(
        'spriteType = { name = "GFX_idea_upper" '
        'texturefile = "gfx/interface/ideas/upper.dds" }\n'
    )
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert "GFX_idea_upper" not in maps.idea_sprites
    assert maps.decision_sprites["GFX_idea_upper"].endswith(
        "gfx/interface/ideas/upper.dds"
    )


@pytest.mark.parametrize(
    "image",
    [
        ["mod", "gfx/a.dds", 1, 2],
        ["mod", "/etc/a.dds", 1, 2, 3],
        ["mod", "gfx/a.dds", 1, 2, "3"],
        ["mod", 7, 1, 2, 3],
        "mod",
    ],
    ids=["short", "absolute", "text size", "number path", "not a list"],
)
def test_malformed_cached_image_is_refused(image):
    data = {"directories": [], "images": [image], "gfx_files": []}

    with pytest.raises((TypeError, ValueError)):
        GraphicsSnapshot.from_data(data)


def test_snapshot_survives_a_round_trip(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    data = json.loads(json.dumps(catalog._snapshot.to_data()))

    assert GraphicsSnapshot.from_data(data) == catalog._snapshot


def test_corrupt_graphics_snapshot_degrades_to_rescan(graphics_tree):
    first = GraphicsCatalog()
    expected = first.refresh(str(graphics_tree), _config(), read_text=read_file)
    database = scan_cache.database_path(str(graphics_tree))
    connection = sqlite3.connect(database)
    with connection:
        connection.execute("UPDATE graphics_snapshot SET data = ?", ("{",))
    connection.close()

    second = GraphicsCatalog()
    actual = second.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert second.last_metrics.cache_status == "miss"
    assert second.last_metrics.directory_listings > 0
    assert actual == expected


def test_refresh_removes_legacy_sidecar_only_from_root(graphics_tree):
    sidecar = graphics_tree / ".hoi4cm_gfx_cache.json"
    sidecar.write_text("{}")
    nested = graphics_tree / "gfx" / ".hoi4cm_gfx_cache.json"
    nested.write_text("{}")

    GraphicsCatalog().refresh(str(graphics_tree), _config(), read_text=read_file)

    assert not sidecar.exists()
    assert nested.exists()  # only the exact file in the scanned root is removed


def test_absolute_texturefile_snapshot_is_not_cached(graphics_tree):
    abs_target = graphics_tree / "external" / "goals" / "abs_focus.dds"
    gfx_text = (
        f'spriteType = {{ name = "GFX_focus_abs" texturefile = "{abs_target}" }}\n'
    )
    (graphics_tree / "interface" / "abs.gfx").write_text(gfx_text)

    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert catalog.last_metrics.cache_status == "miss"
    assert maps.sprites["GFX_focus_abs"] == str(abs_target)

    # The absolute texturefile makes the snapshot non-cacheable, so nothing is
    # stored and a fresh catalog is still a miss rather than a warm hit.
    second = GraphicsCatalog()
    second.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert second.last_metrics.cache_status == "miss"


def test_note_deleted_removes_image_from_maps(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    idea_image = graphics_tree / "gfx" / "interface" / "ideas" / "disk_idea.png"
    idea_image.unlink()

    maps = catalog.note_deleted(str(idea_image))

    assert maps is not None
    assert "GFX_idea_disk_idea" not in maps.idea_sprites
    assert catalog.query(search="disk_idea.png") == ()


def test_image_under_decisions_dir_becomes_decision_sprites(graphics_tree):
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    decision_image = str(graphics_tree / "gfx" / "decisions" / "disk_decision.tga")

    assert maps.decision_sprites["GFX_decision_disk_decision"] == decision_image
    assert (
        maps.decision_sprites["GFX_decision_category_disk_decision"] == decision_image
    )


def test_note_written_adds_image_without_rescanning(graphics_tree, monkeypatch):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    added = graphics_tree / "gfx" / "interface" / "ideas" / "new.dds"
    added.write_bytes(b"new")
    real_scandir = os.scandir
    listed = []

    def scandir(path):
        # Only the changed directory is listed, to check it holds no
        # unrecorded entries (issue #453); no graphics root is rewalked.
        if os.path.normcase(str(path)) != os.path.normcase(str(added.parent)):
            pytest.fail("an app write must not rescan graphics roots")
        listed.append(path)
        return real_scandir(path)

    monkeypatch.setattr("hoi4cm.mod.graphics_catalog.os.scandir", scandir)

    maps = catalog.note_written(str(added), read_text=read_file)

    assert len(listed) == 1

    assert maps is not None
    assert maps.idea_sprites["GFX_idea_new"] == str(added)
    assert [catalog.path_for(asset) for asset in catalog.query(search="new.dds")] == [
        str(added)
    ]


def _queried_paths(catalog):
    return sorted(catalog.path_for(asset) for asset in catalog.query())


@pytest.mark.parametrize(
    ("external", "app_file"),
    [
        ("external.dds", "written.dds"),
        ("nested/external.dds", "written.dds"),
        ("nested/external.dds", "nested/written.dds"),
        ("nested/deeper/external.dds", "nested/written.dds"),
    ],
)
def test_app_write_does_not_hide_an_external_addition(
    graphics_tree, external, app_file
):
    """Issue #453: an app write next to an outside addition keeps the gap visible."""
    config = _config()
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), config, read_text=read_file)
    goals = graphics_tree / "gfx" / "interface" / "goals"
    outside = goals / external
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_bytes(b"outside")
    written = goals / app_file
    written.write_bytes(b"written")
    assert catalog.note_written(str(written), read_text=read_file) is not None
    assert str(written.parent) in catalog.directory_paths()
    catalog.flush_cache()

    reopened = GraphicsCatalog()
    maps = reopened.refresh(str(graphics_tree), config, read_text=read_file)
    cold = GraphicsCatalog()
    cold_maps = cold.refresh(
        str(graphics_tree), config, read_text=read_file, use_cache=False
    )

    assert reopened.last_metrics.cache_status == "miss"
    assert maps == cold_maps
    assert _queried_paths(reopened) == _queried_paths(cold)
    assert {str(outside), str(written)} <= set(_queried_paths(reopened))


def test_app_writes_alone_still_warm_load(graphics_tree):
    config = _config()
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), config, read_text=read_file)
    goals = graphics_tree / "gfx" / "interface" / "goals"
    (goals / "new" / "folder").mkdir(parents=True)
    for name in ("first.dds", "second.dds", "new/folder/third.dds"):
        (goals / name).write_bytes(name.encode())
        assert catalog.note_written(str(goals / name), read_text=read_file)
    catalog.flush_cache()

    reopened = GraphicsCatalog()
    maps = reopened.refresh(str(graphics_tree), config, read_text=read_file)
    cold_maps = GraphicsCatalog().refresh(
        str(graphics_tree), config, read_text=read_file, use_cache=False
    )

    assert reopened.last_metrics.cache_status == "hit"
    assert maps == cold_maps


@pytest.mark.parametrize("external", [False, True])
def test_image_overwrite_keeps_query_index_and_refreshes_stamp(
    graphics_tree, tmp_path_factory, monkeypatch, external
):
    folder = (
        tmp_path_factory.mktemp("external")
        if external
        else graphics_tree / "gfx" / "interface" / "goals"
    )
    folder.mkdir(parents=True, exist_ok=True)
    image = folder / "overwrite.dds"
    image.write_bytes(b"first")
    config = _config(custom_gfx_dirs=(str(folder),) if external else ())
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), config, read_text=read_file)
    old_keys = catalog._image_query_keys
    old_refs = catalog._image_query_refs
    old_asset = catalog.query(under=str(folder), search="overwrite.dds")[0]
    monkeypatch.setattr(
        catalog,
        "_rebuild_image_query_index",
        lambda: pytest.fail("same-path overwrite must not rebuild the path index"),
    )

    image.write_bytes(b"new contents with a different size")
    delta = catalog.note_written(str(image), read_text=read_file)

    assert delta is not None
    assert (
        str(image) in delta.sprites.values()
        or str(image) in delta.idea_sprites.values()
    )
    assert catalog._image_query_keys is old_keys
    assert catalog._image_query_refs is old_refs
    asset = catalog.query(under=str(folder), search="OVERWRITE.DDS")[0]
    assert catalog.path_for(asset) == str(image)
    assert asset.stamp != old_asset.stamp
    assert asset.generation == old_asset.generation + 1
    assert catalog._cache_dirty


def test_note_written_reparses_only_changed_gfx_file(graphics_tree, monkeypatch):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    gfx_file = graphics_tree / "interface" / "assets.gfx"
    gfx_file.write_text(
        'spriteType = { name = "GFX_focus_changed" '
        'texturefile = "gfx/interface/goals/changed.dds" }\n'
    )
    reads = []

    def tracked_read(path):
        reads.append(path)
        return read_file(path)

    monkeypatch.setattr(
        "hoi4cm.mod.graphics_catalog.os.scandir",
        lambda _path: pytest.fail("an app write must not rescan graphics roots"),
    )

    maps = catalog.note_written(str(gfx_file), read_text=tracked_read)

    assert maps is not None
    # Incremental maps name only the changed entry, not the whole catalog.
    assert maps.sprites == {
        "GFX_focus_changed": str(
            graphics_tree / "gfx" / "interface" / "goals" / "changed.dds"
        )
    }
    assert maps.removed_sprites == ("GFX_focus_declared",)
    assert reads == [str(gfx_file)]


class _AppliedMaps:
    """Accumulates incremental maps the way ModContext applies them."""

    def __init__(self, sprites, idea_sprites, decision_sprites):
        self.sprites = dict(sprites)
        self.idea_sprites = dict(idea_sprites)
        self.decision_sprites = dict(decision_sprites)

    def apply(self, maps):
        for target, source, removed in (
            (self.sprites, maps.sprites, maps.removed_sprites),
            (self.idea_sprites, maps.idea_sprites, maps.removed_idea_sprites),
            (
                self.decision_sprites,
                maps.decision_sprites,
                maps.removed_decision_sprites,
            ),
        ):
            for name in removed:
                target.pop(name, None)
            target.update(source)


def _assert_incremental_matches_refresh(graphics_tree, config, applied):
    fresh = GraphicsCatalog()
    maps = fresh.refresh(str(graphics_tree), config, read_text=read_file)
    assert applied.sprites == maps.sprites
    assert applied.idea_sprites == maps.idea_sprites
    assert applied.decision_sprites == maps.decision_sprites


def test_incremental_updates_match_full_refresh(graphics_tree):
    config = _config()
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), config, read_text=read_file)
    applied = _AppliedMaps(maps.sprites, maps.idea_sprites, maps.decision_sprites)

    def written(rel, content=b"data"):
        path = graphics_tree / rel
        path.write_bytes(content)
        result = catalog.note_written(str(path), read_text=read_file)
        assert result is not None
        applied.apply(result)
        _assert_incremental_matches_refresh(graphics_tree, config, applied)
        return path

    # new goal image, then an in-place overwrite
    goal = written("gfx/interface/goals/incremental.dds")
    written("gfx/interface/goals/incremental.dds", b"overwritten with more bytes")

    # new .gfx file declaring the sprite, then an append to it
    gfx = written(
        "interface/incremental.gfx",
        b'spriteType = { name = "GFX_focus_incremental" '
        b'texturefile = "gfx/interface/goals/incremental.dds" }\n',
    )
    written(
        "interface/incremental.gfx",
        b'spriteType = { name = "GFX_focus_incremental" '
        b'texturefile = "gfx/interface/goals/incremental.dds" }\n'
        b'spriteType = { name = "GFX_focus_second" '
        b'texturefile = "gfx/interface/goals/second.dds" }\n',
    )

    # rename the declaration: the old name falls back to the disk-derived claim
    written(
        "interface/incremental.gfx",
        b'spriteType = { name = "GFX_focus_renamed" '
        b'texturefile = "gfx/interface/goals/incremental.dds" }\n'
        b'spriteType = { name = "GFX_focus_second" '
        b'texturefile = "gfx/interface/goals/second.dds" }\n',
    )

    # delete the image: declared names stay, the disk-derived one goes
    goal.unlink()
    applied.apply(catalog.note_deleted(str(goal)))
    _assert_incremental_matches_refresh(graphics_tree, config, applied)

    # delete the .gfx: both declared names go
    gfx.unlink()
    applied.apply(catalog.note_deleted(str(gfx)))
    _assert_incremental_matches_refresh(graphics_tree, config, applied)


def test_incremental_idea_claim_prefers_ideas_dir_over_custom_dir(
    graphics_tree, tmp_path
):
    custom = tmp_path / "external_custom"
    custom.mkdir()
    config = _config(custom_gfx_dirs=(str(custom),))
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), config, read_text=read_file)
    applied = _AppliedMaps(maps.sprites, maps.idea_sprites, maps.decision_sprites)

    custom_image = custom / "collide.dds"
    custom_image.write_bytes(b"custom")
    applied.apply(catalog.note_written(str(custom_image), read_text=read_file))
    assert applied.idea_sprites["GFX_idea_collide"] == str(custom_image)

    ideas_image = graphics_tree / "gfx" / "interface" / "ideas" / "collide.dds"
    ideas_image.write_bytes(b"ideas")
    applied.apply(catalog.note_written(str(ideas_image), read_text=read_file))
    # the configured ideas root beats custom dirs, even when written second
    assert applied.idea_sprites["GFX_idea_collide"] == str(ideas_image)
    _assert_incremental_matches_refresh(graphics_tree, config, applied)


def test_deleting_first_same_stem_image_reclaims_the_name(graphics_tree):
    config = _config()
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), config, read_text=read_file)
    applied = _AppliedMaps(maps.sprites, maps.idea_sprites, maps.decision_sprites)

    goals = graphics_tree / "gfx" / "interface" / "goals"
    sub = goals / "sub"
    sub.mkdir()
    top = goals / "dup.dds"
    top.write_bytes(b"top")
    applied.apply(catalog.note_written(str(top), read_text=read_file))
    sibling = sub / "dup.dds"
    sibling.write_bytes(b"sub")
    applied.apply(catalog.note_written(str(sibling), read_text=read_file))
    assert applied.sprites["GFX_focus_dup"] == str(top)

    top.unlink()
    applied.apply(catalog.note_deleted(str(top)))
    assert applied.sprites["GFX_focus_dup"] == str(sibling)
    _assert_incremental_matches_refresh(graphics_tree, config, applied)


@pytest.mark.parametrize(
    ("name", "disk_image", "home_texture", "away_texture", "home_map"),
    [
        (
            "GFX_focus_shifted",
            "gfx/interface/goals/shifted.dds",
            "gfx/interface/goals/declared_shifted.dds",
            "gfx/interface/ideas/declared_shifted.png",
            "sprites",
        ),
        (
            "GFX_idea_shifted",
            "gfx/interface/ideas/shifted.png",
            "gfx/interface/ideas/declared_shifted.png",
            "gfx/interface/goals/declared_shifted.dds",
            "idea_sprites",
        ),
    ],
)
def test_declaration_switching_families_restores_shadowed_disk_claim(
    graphics_tree, name, disk_image, home_texture, away_texture, home_map
):
    config = _config()
    disk_path = graphics_tree / disk_image
    disk_path.write_bytes(b"disk")
    gfx = graphics_tree / "interface" / "shifted.gfx"
    gfx.write_text(
        f'spriteType = {{ name = "{name}" texturefile = "{home_texture}" }}\n'
    )
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), config, read_text=read_file)
    applied = _AppliedMaps(maps.sprites, maps.idea_sprites, maps.decision_sprites)
    # the declaration shadows the disk claim
    assert getattr(applied, home_map)[name] == str(graphics_tree / home_texture)

    # leaving the family surfaces the disk claim; coming back shadows it again
    for texture, expected_home in (
        (away_texture, str(disk_path)),
        (home_texture, str(graphics_tree / home_texture)),
    ):
        gfx.write_text(
            f'spriteType = {{ name = "{name}" texturefile = "{texture}" }}\n'
        )
        delta = catalog.note_written(str(gfx), read_text=read_file)
        assert delta is not None
        applied.apply(delta)
        assert getattr(applied, home_map)[name] == expected_home
        _assert_incremental_matches_refresh(graphics_tree, config, applied)
        if texture == away_texture:
            # the restored claim is an upsert, not a drop
            removed = {
                "sprites": delta.removed_sprites,
                "idea_sprites": delta.removed_idea_sprites,
            }[home_map]
            assert name not in removed
            assert getattr(delta, home_map)[name] == str(disk_path)


def test_snapshot_store_is_deferred_until_flush(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    added = graphics_tree / "gfx" / "interface" / "goals" / "deferred.dds"
    added.write_bytes(b"deferred")
    catalog.note_written(str(added), read_text=read_file)

    # the write is not persisted per-file: a fresh catalog still rescans
    fresh = GraphicsCatalog()
    fresh.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert fresh.last_metrics.cache_status == "miss"

    catalog.flush_cache()
    fresh = GraphicsCatalog()
    fresh.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert fresh.last_metrics.cache_status == "hit"
    assert fresh.resolve("GFX_focus_deferred") is not None


def test_failed_snapshot_store_keeps_catalog_dirty_until_retry(
    graphics_tree, monkeypatch
):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    added = graphics_tree / "gfx" / "interface" / "goals" / "retry.dds"
    added.write_bytes(b"retry")
    catalog.note_written(str(added), read_text=read_file)

    original_store = WorkspaceCache.store_graphics
    attempts = 0

    def store_once_then_succeed(cache, data, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return False
        return original_store(cache, data, **kwargs)

    monkeypatch.setattr(WorkspaceCache, "store_graphics", store_once_then_succeed)

    catalog.flush_cache()
    assert catalog._cache_dirty
    catalog.flush_cache()
    assert not catalog._cache_dirty

    fresh = GraphicsCatalog()
    fresh.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert attempts == 2
    assert fresh.last_metrics.cache_status == "hit"
    assert fresh.resolve("GFX_focus_retry") is not None


def test_refresh_flushes_pending_writes(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    added = graphics_tree / "gfx" / "interface" / "goals" / "pending.dds"
    added.write_bytes(b"pending")
    catalog.note_written(str(added), read_text=read_file)

    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    fresh = GraphicsCatalog()
    fresh.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert fresh.last_metrics.cache_status == "hit"
    assert fresh.resolve("GFX_focus_pending") is not None


def test_note_written_reports_declared_names_for_eviction(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    goal = graphics_tree / "gfx" / "interface" / "goals" / "declared.dds"
    goal.write_bytes(b"new bytes")

    maps = catalog.note_written(str(goal), read_text=read_file)

    # the declaration texture changed on disk, so its name must be evicted
    assert maps is not None
    assert "GFX_focus_declared" in maps.sprites
    assert "GFX_focus_disk_focus" not in maps.sprites


def test_duplicate_name_across_gfx_files_last_file_wins(graphics_tree):
    """Duplicate declarations across files resolve in write order.

    A fresh full refresh derives in scandir order, which is arbitrary, so this
    test pins the incremental contract directly instead of comparing maps.
    """
    config = _config()
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), config, read_text=read_file)
    applied = _AppliedMaps(maps.sprites, maps.idea_sprites, maps.decision_sprites)

    def declare(rel, *textures):
        path = graphics_tree / rel
        path.write_text(
            "".join(
                'spriteType = { name = "GFX_focus_dup" '
                f'texturefile = "gfx/interface/goals/{texture}" }}\n'
                for texture in textures
            )
        )
        applied.apply(catalog.note_written(str(path), read_text=read_file))
        return path

    def shown():
        """The picture the sprite shows, which is also the one it gets a name for."""
        path = applied.sprites["GFX_focus_dup"]
        for texture in ("a.dds", "a2.dds", "b.dds"):
            other = os.path.join(os.path.dirname(path), texture)
            name = catalog.sprite_name(other, "")
            assert (name == "GFX_focus_dup") == (other == path), texture
        return os.path.basename(path)

    declare("interface/dup_a.gfx", "a.dds")
    second = declare("interface/dup_b.gfx", "b.dds")
    assert shown() == "b.dds"

    # rewriting the EARLIER file must not displace the later file's declaration
    declare("interface/dup_a.gfx", "a.dds", "a2.dds")
    assert shown() == "b.dds"

    # deleting the LATER file resurfaces the last declaration of the earlier file
    second.unlink()
    applied.apply(catalog.note_deleted(str(second)))
    assert shown() == "a2.dds"


def test_note_written_ignores_untracked_files(graphics_tree):
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    outside = graphics_tree / "gfx" / "not_under_interface.gfx"
    outside.write_text(
        'spriteType = { name = "GFX_focus_outside" '
        'texturefile = "gfx/interface/goals/x.dds" }\n'
    )
    assert catalog.note_written(str(outside), read_text=read_file) is None
    assert catalog.resolve("GFX_focus_outside") is None

    text = graphics_tree / "gfx" / "interface" / "goals" / "notes.txt"
    text.write_text("not an image")
    assert catalog.note_written(str(text), read_text=read_file) is None


def test_note_written_before_any_refresh_is_ignored(graphics_tree):
    catalog = GraphicsCatalog()
    image = graphics_tree / "gfx" / "interface" / "goals" / "x.dds"
    image.write_bytes(b"x")
    assert catalog.note_written(str(image), read_text=read_file) is None


def test_incremental_fuzz_matches_full_refresh(graphics_tree, tmp_path):
    """A seeded random write/delete sequence must never diverge from a fresh
    full refresh. A name is declared in one file only, sometimes twice, so the full
    derive's arbitrary scandir order can't flip a last-wins duplicate (pinned
    separately above)."""
    import random

    rng = random.Random(20260802)
    custom = tmp_path / "external_custom"
    custom.mkdir()
    config = _config(custom_gfx_dirs=(str(custom),))
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), config, read_text=read_file)
    applied = _AppliedMaps(maps.sprites, maps.idea_sprites, maps.decision_sprites)

    roots = [
        graphics_tree / "gfx" / "interface" / "goals",
        graphics_tree / "gfx" / "interface" / "ideas",
        graphics_tree / "gfx" / "decisions",
        graphics_tree / "gfx" / "misc",
        custom,
    ]
    gfx_dir = graphics_tree / "interface"
    images = {}  # path -> content, so deletes/overwrites hit real files
    gfx_files = {}  # path -> [(name, texture), ...]
    name_counter = 0

    def check():
        fresh = GraphicsCatalog()
        maps = fresh.refresh(str(graphics_tree), config, read_text=read_file)
        assert applied.sprites == maps.sprites
        assert applied.idea_sprites == maps.idea_sprites
        assert applied.decision_sprites == maps.decision_sprites
        for under in (None, str(graphics_tree), *(str(root) for root in roots)):
            for search in ("", "IMG_", "disk"):
                expected = fresh.query(under=under, search=search)
                actual = catalog.query(under=under, search=search)
                assert [
                    (asset.source_id, asset.relative_path, asset.stamp)
                    for asset in actual
                ] == [
                    (asset.source_id, asset.relative_path, asset.stamp)
                    for asset in expected
                ]
        for asset in fresh.query():
            path = fresh.path_for(asset)
            for prefix in ("GFX_focus_", "GFX_fuzz_"):
                name = catalog.sprite_name(path, prefix)
                assert name == fresh.sprite_name(path, prefix), path

    for _ in range(120):
        roll = rng.random()
        if roll < 0.4:  # write an image (sometimes overwriting)
            root = rng.choice(roots)
            name = f"img_{rng.randrange(8)}"
            path = root / f"{name}.dds"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"content {rng.randrange(10**9)}".encode())
            images[str(path)] = True
            applied.apply(catalog.note_written(str(path), read_text=read_file))
        elif roll < 0.6:  # delete an image
            if not images:
                continue
            path = rng.choice(list(images))
            del images[path]
            os.unlink(path)
            applied.apply(catalog.note_deleted(path))
        elif gfx_files and roll < 0.65:  # delete a .gfx file
            path = rng.choice(list(gfx_files))
            del gfx_files[path]
            os.unlink(path)
            applied.apply(catalog.note_deleted(path))
        else:  # rewrite or create a .gfx file
            if gfx_files and rng.random() < 0.5:
                path = rng.choice(list(gfx_files))
                declarations = gfx_files[path]
                keep = [
                    d for d in declarations if rng.random() < 0.6
                ]  # partial rewrite
            else:
                path = str(gfx_dir / f"fuzz_{rng.randrange(4)}.gfx")
                keep = []
            additions = [
                (
                    f"GFX_fuzz_{name_counter + index}",
                    f"gfx/interface/goals/goal_{rng.randrange(4)}.dds",
                )
                for index in range(rng.randrange(4))
            ]
            name_counter += len(additions)
            declarations = keep + additions
            if declarations and rng.random() < 0.3:
                twice, _texture = rng.choice(declarations)
                texture = f"gfx/interface/goals/img_{rng.randrange(8)}.dds"
                declarations.append((twice, texture))
            gfx_files[path] = declarations
            text = "".join(
                f'spriteType = {{ name = "{name}" texturefile = "{tex}" }}\n'
                for name, tex in declarations
            )
            with open(path, "w", encoding="utf-8") as stream:
                stream.write(text)
            applied.apply(catalog.note_written(path, read_text=read_file))
        check()


@pytest.mark.parametrize("incremental", [False, True])
@pytest.mark.parametrize("line_ending", ["\n", "\r\n", "\r"])
def test_gfx_declarations_ignore_comments_and_quoted_syntax(
    graphics_tree, incremental, line_ending
):
    gfx_file = graphics_tree / "interface" / "assets.gfx"
    catalog = GraphicsCatalog()
    if incremental:
        catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    text = """spriteTypes = {
    # spriteType = { name = "GFX_focus_fake" texturefile = "gfx/fake.dds" }
    spriteType = {
        # name = "GFX_focus_wrong" }
        # texturefile = "gfx/interface/goals/wrong.dds" {
        note = "} spriteType = { name = fake"
        name = "GFX_focus_live"
        texturefile = "gfx\\interface\\goals\\live.dds"
    }
    # spriteType = { name = "GFX_focus_live" texturefile = "goals/disabled.dds" }
    spriteType = { name = "GFX_focus_path"
        texturefile = "gfx\\interface\\goals\\path.dds" }
    spriteType = { name = "GFX_focus_next"
        texturefile = "gfx/interface/goals/next.dds" }
    spriteType = { name = "GFX_focus_live"
        texturefile = "gfx/interface/goals/winner.dds" }
    # spriteType = { name = "GFX_focus_live" texturefile = "goals/disabled2.dds" }
}
"""
    gfx_file.write_bytes(text.replace("\n", line_ending).encode())
    if incremental:
        maps = catalog.note_written(str(gfx_file), read_text=read_file)
    else:
        maps = catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert maps is not None
    assert maps.sprites["GFX_focus_live"] == str(
        graphics_tree / "gfx/interface/goals/winner.dds"
    )
    assert maps.sprites["GFX_focus_path"] == str(
        graphics_tree / "gfx/interface/goals/path.dds"
    )
    assert maps.sprites["GFX_focus_next"] == str(
        graphics_tree / "gfx/interface/goals/next.dds"
    )
    assert "GFX_focus_fake" not in maps.sprites
    assert "GFX_focus_wrong" not in maps.sprites


def test_gfx_quoted_texture_path_preserves_unicode_separator(graphics_tree):
    gfx_file = graphics_tree / "interface" / "assets.gfx"
    gfx_file.write_text(
        'spriteType = { name = "GFX_focus_unicode" '
        'texturefile = "gfx/interface/goals/my\u2028icon.dds" }\n',
        encoding="utf-8",
    )
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), _config(), read_text=read_file)
    assert maps.sprites["GFX_focus_unicode"] == str(
        graphics_tree / "gfx/interface/goals/my\u2028icon.dds"
    )


def test_is_under_matches_on_separator_boundaries(tmp_path):
    """#531: the cached root check keeps commonpath's containment rules."""
    from hoi4cm.mod.graphics_catalog import _is_under

    root = tmp_path / "gfx" / "goals"
    assert _is_under(str(root / "a.dds"), str(root))
    assert _is_under(str(root / "x" / "a.dds"), str(root) + os.sep)
    assert _is_under(str(root), str(root))
    assert _is_under(str(root / ".." / "goals" / "a.dds"), str(root))
    assert not _is_under(str(tmp_path / "gfx" / "goals2" / "a.dds"), str(root))
    assert not _is_under(str(tmp_path / "gfx" / "a.dds"), str(root))


def _solid_png(path, colour):
    image_module = pytest.importorskip("PIL.Image")
    image_module.new("RGBA", (2, 2), colour).save(path)


def test_declared_alias_follows_its_active_dds_fallback(graphics_tree):
    """Issue #455: an alias over a missing DDS refreshes when its fallback does."""
    decode_image = pytest.importorskip("hoi4cm.ui.image_broker").decode_image
    transform = pytest.importorskip("hoi4cm.ui.image_broker").ImageTransform(
        size=(2, 2)
    )
    goals = graphics_tree / "gfx" / "interface" / "goals"
    (graphics_tree / "interface" / "alias.gfx").write_text(
        'spriteType = { name = "GFX_custom_alias" '
        'texturefile = "gfx/interface/goals/aliased.dds" }\n'
    )
    png = goals / "aliased.png"
    tga = goals / "aliased.tga"
    _solid_png(png, (255, 0, 0, 255))
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    def shown():
        asset = catalog.resolve("GFX_custom_alias")
        assert asset is not None
        path = catalog.path_for(asset)
        return asset.stamp, decode_image(path, transform).getpixel((0, 0))

    before_stamp, before_pixel = shown()
    assert before_pixel == (255, 0, 0, 255)

    _solid_png(png, (0, 0, 255, 255))
    maps = catalog.note_written(str(png), read_text=read_file)
    assert maps is not None
    assert "GFX_custom_alias" in maps.sprites
    assert "GFX_focus_declared" not in maps.sprites
    after_stamp, after_pixel = shown()
    assert after_stamp != before_stamp
    assert after_pixel == (0, 0, 255, 255)

    # A TGA behind the active PNG changes nothing that is shown.
    tga.write_bytes(b"inactive")
    maps = catalog.note_written(str(tga), read_text=read_file)
    assert maps is not None
    assert "GFX_custom_alias" not in maps.sprites

    png.unlink()
    maps = catalog.note_deleted(str(png))
    assert maps is not None
    assert "GFX_custom_alias" in maps.sprites
    stamp = catalog.resolve("GFX_custom_alias").stamp
    tga_stat = tga.stat()
    assert stamp == FileStamp(
        tga_stat.st_mtime_ns, tga_stat.st_ctime_ns, tga_stat.st_size
    )

    tga.unlink()
    maps = catalog.note_deleted(str(tga))
    assert maps is not None
    assert "GFX_custom_alias" in maps.sprites
    assert catalog.resolve("GFX_custom_alias").stamp == FileStamp(0, 0, 0)


def _declare(root, *sprites):
    """Write a .gfx file that declares ``(name, texture path)`` sprites."""
    path = root / "interface" / "named.gfx"
    path.write_text(
        "spriteTypes = {\n"
        + "".join(
            f'\tspriteType = {{ name = "{name}" texturefile = "{texture}" }}\n'
            for name, texture in sprites
        )
        + "}\n"
    )
    return path


@pytest.mark.parametrize(
    ("declared", "prefix", "expected"),
    [
        ([], "GFX_focus_", "GFX_focus_icon"),
        (["GFX_focus_icon", "GFX_focus_a"], "GFX_focus_", "GFX_focus_icon"),
        (["icon", "icon_shine"], "GFX_focus_", "icon"),
        (["GFX_icon", "GFX_goal_icon"], "GFX_focus_", "GFX_icon"),
        (["GFX_politics", "GFX_news_event_x"], "GFX_news_event_", "GFX_news_event_x"),
        (["zeta", "alpha"], "GFX_", "alpha"),
        (["only_shine"], "GFX_", "only_shine"),
    ],
)
def test_sprite_name_prefers_a_sprite_the_mod_declares(
    graphics_tree, declared, prefix, expected
):
    texture = "gfx/interface/goals/icon.dds"
    (graphics_tree / texture).write_bytes(b"icon")
    _declare(graphics_tree, *((name, texture) for name in declared))
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    assert catalog.sprite_name(str(graphics_tree / texture), prefix) == expected


@pytest.mark.parametrize(
    "texture",
    [
        "gfx/interface/goals/Icon.DDS",  # the game ignores case
        "gfx//interface//goals//icon.dds",
        "gfx/interface/goals/icon.png",  # the game loads the .dds next to it
    ],
)
def test_sprite_name_matches_a_texture_path_like_the_game(graphics_tree, texture):
    (graphics_tree / "gfx/interface/goals/icon.dds").write_bytes(b"icon")
    _declare(graphics_tree, ("my_icon", texture))
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    path = str(graphics_tree / "gfx/interface/goals/icon.dds")
    assert catalog.sprite_name(path, "GFX_focus_") == "my_icon"


def test_sprite_name_is_one_that_shows_the_picture(graphics_tree):
    goals = graphics_tree / "gfx/interface/goals"
    (goals / "sub").mkdir()
    for file in ("logo.dds", "sub/logo.dds", "both.dds", "spare.dds"):
        (goals / file).write_bytes(file.encode())

    def name(path):
        return catalog.sprite_name(str(goals / path), "GFX_focus_")

    _declare(
        graphics_tree,
        ("GFX_focus_both", "gfx/interface/goals/both.dds"),
        ("shared", "gfx/interface/goals/both.dds"),
        ("shared", "gfx/interface/goals/spare.dds"),
        ("GFX_focus_logo", "gfx/interface/goals/both.dds"),
        ("GFX_focus_logo", "gfx/interface/goals/sub/logo.dds"),
    )
    catalog = GraphicsCatalog()
    catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    # The last declaration of a name counts.
    assert name("spare.dds") == "shared"
    assert name("sub/logo.dds") == "GFX_focus_logo"
    assert name("both.dds") == "GFX_focus_both"
    # Its usual name shows the other logo.
    assert name("logo.dds") is None

    gfx = _declare(graphics_tree, ("shared", "gfx/interface/goals/both.dds"))
    catalog.note_written(str(gfx), read_text=read_file)
    assert name("both.dds") == "shared"
    assert name("spare.dds") == "GFX_focus_spare"
    assert name("logo.dds") == name("sub/logo.dds") == "GFX_focus_logo"


def test_declares_knows_only_names_from_gfx_files(graphics_tree):
    catalog = GraphicsCatalog()
    maps = catalog.refresh(str(graphics_tree), _config(), read_text=read_file)

    # The image shows in the browsers under this name, but the game has no sprite.
    assert "GFX_focus_disk_focus" in maps.sprites
    assert not catalog.declares("GFX_focus_disk_focus")
    assert catalog.declared_names() == {"GFX_focus_declared"}

    before = catalog.declared_names()
    gfx = _declare(
        graphics_tree, ("GFX_focus_disk_focus", "gfx/interface/goals/disk_focus.dds")
    )
    catalog.note_written(str(gfx), read_text=read_file)
    assert catalog.declares("GFX_focus_disk_focus")
    assert "GFX_focus_disk_focus" not in before

    gfx.unlink()
    catalog.note_deleted(str(gfx))
    assert not catalog.declares("GFX_focus_disk_focus")
