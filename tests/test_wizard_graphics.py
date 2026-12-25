from pathlib import Path
from typing import cast

import pytest

from hoi4cm.mod.graphics_catalog import AssetRef, FileStamp, GraphicsCatalog
from hoi4cm.mod.index import ModIndex
from hoi4cm.wizards._graphics import (
    browser_folders,
    collect_image_pairs,
    event_picture_path,
    find_catalog_image,
)


class FakeCatalog:
    def __init__(self, paths, sprites=None):
        self.paths = tuple(paths)
        self.sprites = sprites or {}
        self.queries = []

    def query(self, *, under=None, search=""):
        self.queries.append((under, search))
        return tuple(
            AssetRef("fake", str(index), FileStamp(0, 0, 0), 1)
            for index, path in enumerate(self.paths)
            if under is None or Path(path).is_relative_to(under)
        )

    def path_for(self, asset):
        return self.paths[int(asset.relative_path)]

    def sprite_name(self, path, prefix):
        return self.sprites.get(path, prefix + Path(path).stem)


def test_collect_image_pairs_uses_catalog_and_filters_filename(tmp_path):
    root = tmp_path / "gfx" / "ideas"
    paths = (
        str(root / "alpha.dds"),
        str(root / "matching-folder" / "beta.png"),
        str(root / "nested" / "matching.tga"),
    )
    catalog = FakeCatalog(paths)

    pairs = collect_image_pairs(str(root), "GFX_idea_", search="MATCH", catalog=catalog)

    assert pairs == [("GFX_idea_matching", paths[2])]
    assert catalog.queries == [(str(root), "")]


def test_collect_image_pairs_offers_the_sprites_of_the_mod(tmp_path):
    root = tmp_path / "gfx" / "event_pictures"
    paths = (str(root / "summit.dds"), str(root / "parade.dds"))
    catalog = FakeCatalog(paths, {paths[0]: "GFX_politics_talks"})

    def pairs(search):
        return collect_image_pairs(
            str(root), "GFX_report_event_", search=search, catalog=catalog
        )

    assert pairs("") == [
        ("GFX_politics_talks", paths[0]),
        ("GFX_report_event_parade", paths[1]),
    ]
    # Both the sprite and the file name find the picture.
    assert pairs("talks") == pairs("SUMMIT") == [("GFX_politics_talks", paths[0])]


def test_collect_image_pairs_falls_back_to_recursive_folder_scan(tmp_path):
    root = tmp_path / "selected"
    nested = root / "nested"
    nested.mkdir(parents=True)
    (root / "root.dds").touch()
    (nested / "nested.PNG").touch()
    (nested / "ignored.jpg").touch()

    pairs = collect_image_pairs(str(root), "GFX_", catalog=None)

    assert pairs == [
        ("GFX_root", str(root / "root.dds")),
        ("GFX_nested", str(nested / "nested.PNG")),
    ]


def test_collect_image_pairs_falls_back_when_catalog_is_stale(tmp_path):
    root = tmp_path / "event_pictures"
    root.mkdir()
    image = root / "new.png"
    image.touch()

    pairs = collect_image_pairs(str(root), "GFX_event_", catalog=FakeCatalog(()))

    assert pairs == [("GFX_event_new", str(image))]


@pytest.mark.parametrize("use_catalog", [True, False])
def test_nonrecursive_image_pairs_keep_duplicate_stems(tmp_path, use_catalog):
    root = tmp_path / "selected"
    nested = root / "nested"
    nested.mkdir(parents=True)
    paths = (root / "same.dds", root / "same.PNG", nested / "same.tga")
    for path in paths:
        path.touch()
    catalog = FakeCatalog(tuple(map(str, paths))) if use_catalog else None
    expected_paths = paths[:2] if use_catalog else sorted(paths[:2], key=str)

    assert collect_image_pairs(str(root), "GFX_", catalog=catalog, recursive=False) == [
        ("GFX_same", str(path)) for path in expected_paths
    ]


def test_browser_folders_uses_catalog_image_locations(tmp_path):
    root = tmp_path / "event_pictures"
    paths = (
        str(root / "root.dds"),
        str(root / "country" / "nested" / "one.png"),
        str(root / "news" / "two.tga"),
    )

    folders = browser_folders(str(root), "[event_pictures]", catalog=FakeCatalog(paths))

    assert folders == [
        ("[event_pictures]", str(root)),
        ("country", str(root / "country")),
        ("news", str(root / "news")),
    ]


def test_browser_folders_preserves_selected_folder_fallback(tmp_path):
    root = tmp_path / "selected"
    (root / "empty").mkdir(parents=True)
    (root / "icon.dds").touch()

    folders = browser_folders(str(root), "[selected folder]", catalog=None)

    assert folders == [
        ("[selected folder]", str(root)),
        ("empty", str(root / "empty")),
    ]


def test_browser_folders_falls_back_when_catalog_is_stale(tmp_path):
    root = tmp_path / "event_pictures"
    root.mkdir()
    (root / "new.dds").touch()

    folders = browser_folders(str(root), "[event_pictures]", catalog=FakeCatalog(()))

    assert folders == [("[event_pictures]", str(root))]


def test_find_catalog_image_prefers_flat_path_and_extension_order(tmp_path):
    root = tmp_path / "decisions"
    paths = (
        str(root / "nested" / "icon.dds"),
        str(root / "icon.png"),
        str(root / "icon.tga"),
    )

    result = find_catalog_image(FakeCatalog(paths), str(root), "ICON")

    assert result == str(root / "icon.tga")


def test_event_picture_path_prefers_the_sprite_of_the_mod(tmp_path):
    pictures = tmp_path / "gfx" / "event_pictures"
    index = ModIndex()
    index.decision_sprites = {"GFX_politics_talks": str(tmp_path / "talks.dds")}
    catalog = FakeCatalog((str(pictures / "parade.dds"),))
    index.graphics_catalog = cast(GraphicsCatalog, catalog)

    def shown(key):
        return event_picture_path(index, str(pictures), key)

    assert shown("GFX_politics_talks") == str(tmp_path / "talks.dds")
    for prefix in ("GFX_report_event_", "GFX_news_event_", "GFX_"):
        assert shown(prefix + "parade") == str(pictures / "parade.dds")
    assert shown("GFX_missing") is None
    assert shown("parade") is None


class _GenerationCatalog(FakeCatalog):
    generation = 1


def test_find_catalog_image_lists_a_folder_once_per_generation(tmp_path):
    """#530: repeated icon lookups reuse one stem index per catalog generation."""
    root = tmp_path / "decisions"
    paths = (str(root / "a.dds"), str(root / "b.png"), str(root / "sub" / "c.dds"))
    catalog = _GenerationCatalog(paths)

    assert find_catalog_image(catalog, str(root), "A") == str(root / "a.dds")
    assert find_catalog_image(catalog, str(root), "b") == str(root / "b.png")
    assert find_catalog_image(catalog, str(root), "missing") is None
    assert len(catalog.queries) == 1
    assert find_catalog_image(catalog, str(root), "c", recursive=False) is None
    assert find_catalog_image(catalog, str(root), "c") == str(root / "sub" / "c.dds")
    assert len(catalog.queries) == 2

    catalog.generation = 2
    assert find_catalog_image(catalog, str(root), "a") == str(root / "a.dds")
    assert len(catalog.queries) == 3
