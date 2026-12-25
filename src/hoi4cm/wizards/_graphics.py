from __future__ import annotations

import os
import weakref
from pathlib import Path
from typing import Any, Protocol

from hoi4cm.mod.discovery import IMAGE_EXTENSIONS, walk_image_paths
from hoi4cm.mod.graphics_catalog import AssetRef
from hoi4cm.mod.index import ModIndex


class ImageCatalog(Protocol):
    def query(
        self, *, under: str | None = None, search: str = ""
    ) -> tuple[AssetRef, ...]: ...

    def path_for(self, asset: AssetRef) -> str: ...

    def sprite_name(self, path: str, prefix: str) -> str: ...


def browser_folders(
    folder: str,
    root_label: str,
    *,
    catalog: ImageCatalog | None,
) -> list[tuple[str, str]]:
    if catalog is None:
        return _filesystem_browser_folders(folder, root_label)

    folder_path = os.path.abspath(folder)
    image_paths = catalog_image_paths(catalog, under=folder_path)
    if not image_paths:
        return _filesystem_browser_folders(folder, root_label)
    direct_image = False
    child_names: set[str] = set()
    for path in image_paths:
        relative = os.path.relpath(path, folder_path)
        parts = Path(relative).parts
        if len(parts) == 1:
            direct_image = True
        elif parts and parts[0] != os.pardir:
            child_names.add(parts[0])

    folders = [(root_label, folder)] if direct_image else []
    folders.extend((name, os.path.join(folder, name)) for name in sorted(child_names))
    return folders


def collect_image_pairs(
    folder: str,
    prefix: str,
    *,
    search: str = "",
    catalog: ImageCatalog | None,
    recursive: bool = True,
) -> list[tuple[str, str]]:
    """``(sprite name, path)`` of each image whose name or file name has ``search``.

    ``catalog`` knows the sprites the mod declares. Without it, and for an image
    without a sprite, the name is ``prefix`` plus the file name.
    """
    if catalog is None:
        paths = walk_image_paths(folder, recursive=recursive)
    else:
        paths = catalog_image_paths(catalog, under=folder)
        if not paths:
            paths = walk_image_paths(folder, recursive=recursive)

    search_text = search.casefold()
    folder_key = os.path.normcase(os.path.abspath(folder))
    pairs = []
    for path in paths:
        if not recursive and not _same_directory(path, folder_key):
            continue
        filename = os.path.basename(path)
        if catalog is None:
            name = prefix + os.path.splitext(filename)[0]
        else:
            name = catalog.sprite_name(path, prefix)
        if (
            search_text not in filename.casefold()
            and search_text not in name.casefold()
        ):
            continue
        pairs.append((name, path))
    return pairs


def find_catalog_image(
    catalog: ImageCatalog,
    folder: str,
    stem: str,
    *,
    extensions: tuple[str, ...] = (".dds", ".tga", ".png"),
    recursive: bool = True,
) -> str | None:
    extension_order = {extension: index for index, extension in enumerate(extensions)}
    candidates = [
        (depth, directory, extension_order[extension], path_key, path)
        for depth, directory, extension, path_key, path in _stem_index(
            catalog, folder, recursive
        ).get(stem.casefold(), ())
        if extension in extension_order
    ]
    if not candidates:
        return None
    return min(candidates)[-1]


def event_picture_path(index: ModIndex, folder: str, gfx_key: str) -> str | None:
    """The image of an event's picture: its sprite's, or a file with its name."""
    path = index.decision_sprites.get(gfx_key)  # has every sprite of the mod
    if path:
        return path
    for prefix in ("GFX_report_event_", "GFX_news_event_", "GFX_"):
        if gfx_key.startswith(prefix):
            stem = gfx_key[len(prefix) :]
            return find_catalog_image(index.graphics_catalog, folder, stem)
    return None


# Per catalog generation: (folder, recursive) -> casefolded stem -> candidates.
# A decision import looks up hundreds of icons; listing the folder once per
# icon made it icons x catalog size.
_STEM_INDEXES: weakref.WeakKeyDictionary[Any, tuple[object, dict]] = (
    weakref.WeakKeyDictionary()
)


def _stem_index(catalog: ImageCatalog, folder: str, recursive: bool) -> dict:
    generation = getattr(catalog, "generation", None)
    cached = None
    if generation is not None:
        try:
            cached = _STEM_INDEXES.get(catalog)
        except TypeError:
            generation = None
    if cached is None or cached[0] != generation:
        cached = (generation, {})
        if generation is not None:
            _STEM_INDEXES[catalog] = cached
    indexes = cached[1]
    key = (folder, recursive)
    index = indexes.get(key)
    if index is not None:
        return index
    index = {}
    folder_key = os.path.normcase(os.path.abspath(folder))
    for path in catalog_image_paths(catalog, under=folder):
        if not recursive and not _same_directory(path, folder_key):
            continue
        filename_stem, extension = os.path.splitext(os.path.basename(path))
        relative = os.path.relpath(path, folder)
        index.setdefault(filename_stem.casefold(), []).append(
            (
                len(Path(relative).parts) - 1,
                os.path.dirname(relative).casefold(),
                extension.casefold(),
                path.casefold(),
                path,
            )
        )
    indexes[key] = index
    return index


def catalog_image_paths(catalog: ImageCatalog, *, under: str) -> tuple[str, ...]:
    return tuple(catalog.path_for(asset) for asset in catalog.query(under=under))


def _filesystem_browser_folders(folder: str, root_label: str) -> list[tuple[str, str]]:
    try:
        entries = os.listdir(folder)
    except OSError:
        return []

    folders = []
    if any(name.lower().endswith(IMAGE_EXTENSIONS) for name in entries):
        folders.append((root_label, folder))
    for name in sorted(entries):
        path = os.path.join(folder, name)
        if os.path.isdir(path):
            folders.append((name, path))
    return folders


def _same_directory(path: str, folder_key: str) -> bool:
    """Whether *path* sits directly in the normalised folder *folder_key*."""
    return os.path.normcase(os.path.abspath(os.path.dirname(path))) == folder_key
