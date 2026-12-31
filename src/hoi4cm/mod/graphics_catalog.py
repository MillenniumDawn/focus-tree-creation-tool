"""Index of the images in a mod and the sprites its ``.gfx`` files declare.

A scan reads every ``.gfx`` file once and stores a snapshot in the cache. The
next load checks file times and sizes and reads again only what changed, and a
file the app writes updates the index in place. ``GraphicsMaps`` holds the
name-to-path results the rest of the app uses.
"""

from __future__ import annotations

import bisect
import functools
import hashlib
import json
import os
import re
import stat as stat_module
import threading
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import NamedTuple

from hoi4cm.mod import scan_cache
from hoi4cm.mod.workspace_cache import WorkspaceCache
from hoi4cm.script.syntax import match_brace

_CACHE_VERSION = 4
_IMAGE_EXTENSIONS = (".dds", ".png", ".tga")
# Pre-catalog builds dropped this JSON sidecar in the mod root. The SQLite
# scan cache replaced it; clean the stray file up so it stops confusing users.
_LEGACY_SIDECAR_NAME = ".hoi4cm_gfx_cache.json"
# Consume comments and strings before looking for declarations or fields.
_SPRITE_BLOCK_RE = re.compile(
    r'"[^"]*"?|#[^\n]*|(?<!\w)(?P<sprite>spriteType\s*=\s*\{)'
)
_SPRITE_FIELD_RE = re.compile(
    r'#[^\n]*|(?<!\w)(?P<key>name|texturefile)\s*=\s*"(?P<value>[^"]+)"|"[^"]*"?'
)


class ScanCancelled(Exception):
    """Raised when the graphics inventory walk observes its cancel event.

    Propagates out of :meth:`GraphicsCatalog.refresh` before any committed
    catalog state changes, so the caller can roll back and retry later.
    """


def _check_cancel(cancelled: threading.Event | None) -> None:
    """Abort the walk when *cancelled* (the load's cancel event) is set."""
    if cancelled is not None and cancelled.is_set():
        raise ScanCancelled


# One of each of these three exists per image, tens of thousands in a large mod,
# so they are named tuples: a frozen dataclass is slower to build, hash and compare.
class FileStamp(NamedTuple):
    mtime_ns: int
    ctime_ns: int
    size: int


class PathReference(NamedTuple):
    source_id: str
    relative_path: str

    def resolve(self, source_roots: Mapping[str, str]) -> str:
        if self.source_id == "absolute":
            return self.relative_path
        root = source_roots[self.source_id]
        if self.relative_path == ".":
            return root
        # os.path.join, without its checks: this runs several times per image.
        separator = "" if root.endswith(os.sep) else os.sep
        return f"{root}{separator}{self.relative_path}"


@dataclass(frozen=True)
class DirectoryRecord:
    path: PathReference
    exists: bool
    stamp: FileStamp


class ImageRecord(NamedTuple):
    path: PathReference
    stamp: FileStamp


@dataclass(frozen=True)
class SpriteDeclaration:
    name: str
    texture_path: PathReference
    texture_path_lower: str
    top_level: bool
    strict_extension: bool


@dataclass(frozen=True)
class GfxFileRecord:
    path: PathReference
    stamp: FileStamp
    declarations: tuple[SpriteDeclaration, ...]


@dataclass(frozen=True)
class GraphicsSnapshot:
    directories: tuple[DirectoryRecord, ...]
    images: tuple[ImageRecord, ...]
    gfx_files: tuple[GfxFileRecord, ...]
    unreadable_gfx: tuple[PathReference, ...] = ()
    # True when a listing or entry stat failed; never serialized.
    incomplete: bool = False

    @property
    def cacheable(self) -> bool:
        return (
            not self.unreadable_gfx
            and not self.incomplete
            and all(
                declaration.texture_path.source_id != "absolute"
                for gfx_file in self.gfx_files
                for declaration in gfx_file.declarations
            )
        )

    def to_data(self) -> dict[str, object]:
        return {
            "directories": [
                {
                    "path": _path_to_data(record.path),
                    "exists": record.exists,
                    "stamp": list(record.stamp),
                }
                for record in self.directories
            ],
            "images": [
                [*_path_to_data(record.path), *record.stamp] for record in self.images
            ],
            "gfx_files": [
                {
                    "path": _path_to_data(record.path),
                    "stamp": list(record.stamp),
                    "declarations": [
                        {
                            "name": declaration.name,
                            "texture_path": _path_to_data(declaration.texture_path),
                            "texture_path_lower": declaration.texture_path_lower,
                            "top_level": declaration.top_level,
                            "strict_extension": declaration.strict_extension,
                        }
                        for declaration in record.declarations
                    ],
                }
                for record in self.gfx_files
            ],
            "unreadable_gfx": [_path_to_data(path) for path in self.unreadable_gfx],
        }

    @classmethod
    def from_data(cls, data: Mapping[str, object]) -> GraphicsSnapshot:
        directories = tuple(
            DirectoryRecord(
                path=_path_from_data(item["path"]),
                exists=_as_bool(item["exists"]),
                stamp=_stamp_from_data(item["stamp"]),
            )
            for item in _mapping_items(data.get("directories"))
        )
        images = tuple(
            _image_from_data(item) for item in _list_values(data.get("images"))
        )
        gfx_files = []
        for item in _mapping_items(data.get("gfx_files")):
            declarations = tuple(
                SpriteDeclaration(
                    name=_as_str(declaration["name"]),
                    texture_path=_path_from_data(declaration["texture_path"]),
                    texture_path_lower=_as_str(declaration["texture_path_lower"]),
                    top_level=_as_bool(declaration["top_level"]),
                    strict_extension=_as_bool(declaration["strict_extension"]),
                )
                for declaration in _mapping_items(item.get("declarations"))
            )
            gfx_files.append(
                GfxFileRecord(
                    path=_path_from_data(item["path"]),
                    stamp=_stamp_from_data(item["stamp"]),
                    declarations=declarations,
                )
            )
        return cls(
            directories=directories,
            images=images,
            gfx_files=tuple(gfx_files),
            unreadable_gfx=tuple(
                _path_from_data(item)
                for item in _list_values(data.get("unreadable_gfx", []))
            ),
        )


@dataclass(frozen=True)
class GraphicsScanConfig:
    path_goals: str
    path_ideas_gfx: str
    path_event_pictures: str = ""
    custom_gfx_dirs: tuple[str, ...] = ()


@dataclass(frozen=True)
class AssetRef:
    source_id: str
    relative_path: str
    stamp: FileStamp
    generation: int


@dataclass
class GraphicsMetrics:
    cache_status: str = "miss"
    directory_listings: int = 0
    directory_stats: int = 0
    image_stats: int = 0
    gfx_file_stats: int = 0
    gfx_reads: int = 0


@dataclass
class GraphicsMaps:
    sprites: dict[str, str] = field(default_factory=dict)
    idea_sprites: dict[str, str] = field(default_factory=dict)
    decision_sprites: dict[str, str] = field(default_factory=dict)
    # refresh() returns complete maps and empty removed lists. Incremental
    # updates (note_written / note_deleted) return only the names whose entry
    # changed, with dropped names listed per family; consumers apply them with
    # update + pop, never clear-and-replace.
    removed_sprites: tuple[str, ...] = ()
    removed_idea_sprites: tuple[str, ...] = ()
    removed_decision_sprites: tuple[str, ...] = ()


@dataclass
class _MapDelta:
    """Names an incremental update must re-apply or drop, per family."""

    upsert: dict[str, set[str]] = field(
        default_factory=lambda: {"sprites": set(), "ideas": set(), "decisions": set()}
    )
    remove: dict[str, set[str]] = field(
        default_factory=lambda: {"sprites": set(), "ideas": set(), "decisions": set()}
    )


@dataclass(frozen=True)
class _ImageClaims:
    """Sprite-map names one image record would derive, per family.

    Idea claims carry a priority: the configured ideas root beats custom dirs,
    matching the order the full derive used to iterate them.
    """

    sprites: tuple[str, ...] = ()
    ideas: tuple[tuple[tuple[int, ...], str], ...] = ()
    decisions: tuple[str, ...] = ()


class GraphicsCatalog:
    def __init__(self) -> None:
        self.generation = 0
        self.last_metrics = GraphicsMetrics()
        self._install_snapshot(GraphicsSnapshot((), (), ()))
        self._source_roots: dict[str, str] = {}
        self._scan_roots: dict[str, str] = {}
        self._sprite_refs: dict[str, PathReference] = {}
        self._idea_refs: dict[str, PathReference] = {}
        self._decision_refs: dict[str, PathReference] = {}
        # Disk-derived names (GFX_focus_*, GFX_idea_*, ...) that would exist
        # even when a .gfx declaration currently shadows them, so a removed
        # declaration can restore them without rescanning every image.
        self._sprite_claims: dict[str, PathReference] = {}
        self._idea_claims: dict[str, tuple[tuple[int, ...], PathReference]] = {}
        self._decision_claims: dict[str, PathReference] = {}
        # Resolved texture path -> the sprites that show it: the names whose
        # decoded image goes stale when that file is rewritten in place. A name
        # with several declarations shows the texture of the last one.
        self._names_by_texture: dict[str, set[str]] = {}
        # name -> (file position, gfx file) of the last declaration of name,
        # so an edited .gfx file knows in O(1) whether it still has the last
        # word or must defer to a later file.
        self._last_declarer: dict[str, tuple[int, PathReference]] = {}
        self._file_order: dict[PathReference, int] = {}
        self._root = ""
        self._use_cache = True
        self._goals_root = ""
        self._ideas_root = ""
        self._gfx_root = ""
        self._custom_roots: tuple[str, ...] = ()
        self._root_identity = ""
        self._config_fingerprint = ""
        # Set when an incremental update patched the in-memory state; the
        # SQLite snapshot is re-stored at the next refresh or flush_cache(),
        # not on every write.
        self._cache_dirty = False
        self._image_query_keys: tuple[str, ...] = ()
        self._image_query_refs: tuple[PathReference, ...] = ()

    def refresh(
        self,
        root: str,
        config: GraphicsScanConfig,
        *,
        read_text: Callable[[str], str | None],
        cancelled: threading.Event | None = None,
        use_cache: bool = True,
    ) -> GraphicsMaps:
        """Rebuild the catalog from *root*'s interface/gfx/extra trees.

        With *use_cache* false the SQLite snapshot is neither read nor written,
        including by later deferred flushes.

        Raises :class:`ScanCancelled` when *cancelled* is set during the
        inventory walk; committed catalog state is left untouched in that
        case, so a cancelled refresh cannot poison a previous mod's maps.
        """
        previous_metrics = self.last_metrics
        previous_cache_dirty = self._cache_dirty
        self.last_metrics = GraphicsMetrics()
        if use_cache:
            self._flush_cache()
        root = os.path.abspath(root)
        source_roots = self._source_roots_for(root, config)
        root_identity = _root_identity(root)
        goals_root = _configured_path(root, config.path_goals)
        if not os.path.isdir(goals_root):
            goals_root = os.path.join(root, "gfx", "interface")
        config_fingerprint = _config_fingerprint(config, goals_root)
        cached_data = None
        if use_cache:
            cached_data = WorkspaceCache(scan_cache.database_path(root)).load_graphics(
                schema_version=_CACHE_VERSION,
                root_identity=root_identity,
                config_fingerprint=config_fingerprint,
            )

        try:
            snapshot = self._load_snapshot(
                cached_data, source_roots, cancelled=cancelled
            )
            if snapshot is None:
                snapshot = self._scan_snapshot(
                    root,
                    config,
                    source_roots,
                    read_text,
                    goals_root=goals_root,
                    cancelled=cancelled,
                )
                self._cache_dirty = True
            else:
                self.last_metrics.cache_status = "hit"
            _check_cancel(cancelled)
        except ScanCancelled:
            self.last_metrics = previous_metrics
            self._cache_dirty = previous_cache_dirty
            raise

        self.generation += 1
        self._install_snapshot(snapshot)
        self._source_roots = source_roots
        self._scan_roots = self._extra_scan_roots(root, config, goals_root)
        self._root = root
        self._use_cache = use_cache
        self._goals_root = goals_root
        self._ideas_root = _configured_path(root, config.path_ideas_gfx)
        self._gfx_root = os.path.join(root, "gfx")
        self._custom_roots = tuple(
            os.path.abspath(path) for path in config.custom_gfx_dirs
        )
        self._root_identity = root_identity
        self._config_fingerprint = config_fingerprint
        self._derive_references(root, config)
        self._rebuild_image_query_index()
        _remove_legacy_sidecar(root)
        if self._cache_dirty:
            self._flush_cache()
        return self._materialize_maps()

    def _install_snapshot(self, snapshot: GraphicsSnapshot) -> None:
        self._snapshot = snapshot
        self._directories = {record.path: record for record in snapshot.directories}
        self._images = {record.path: record for record in snapshot.images}
        self._gfx_files = {record.path: record for record in snapshot.gfx_files}

    def note_written(
        self, path: str, *, read_text: Callable[[str], str | None]
    ) -> GraphicsMaps | None:
        if not self._root:
            return None
        absolute_path = os.path.abspath(path)
        reference = self._reference_for_path(absolute_path)
        if reference is None:
            return None
        suffix = os.path.splitext(absolute_path)[1]
        suffix_lower = suffix.lower()
        if suffix_lower not in _IMAGE_EXTENSIONS and suffix_lower != ".gfx":
            return None
        try:
            path_stat = os.stat(absolute_path)
        except OSError:
            return self.note_deleted(absolute_path)

        if suffix_lower in _IMAGE_EXTENSIONS:
            new_path = reference not in self._images
            delta = self._apply_image_record(
                reference, ImageRecord(reference, _stamp_from_stat(path_stat))
            )
            self._update_directories(absolute_path)
            if new_path:
                self._rebuild_image_query_index()
        elif self._is_interface_file(absolute_path):
            text = read_text(absolute_path)
            if text is None:
                return None
            interface_root = os.path.join(self._root, "interface")
            record = GfxFileRecord(
                reference,
                _stamp_from_stat(path_stat),
                tuple(
                    _parse_declarations(
                        text,
                        top_level=os.path.normcase(os.path.dirname(absolute_path))
                        == os.path.normcase(interface_root),
                        strict_extension=os.path.basename(absolute_path).endswith(
                            ".gfx"
                        ),
                    )
                ),
            )
            delta = self._apply_gfx_record(reference, record)
            self._update_directories(absolute_path)
        else:
            return None
        self.generation += 1
        self._cache_dirty = True
        return self._materialize_delta(delta)

    def note_deleted(self, path: str) -> GraphicsMaps | None:
        if not self._root:
            return None
        absolute_path = os.path.abspath(path)
        reference = self._reference_for_path(absolute_path)
        if reference is None:
            return None
        image_record = self._images.pop(reference, None)
        gfx_record = self._gfx_files.pop(reference, None)
        if image_record is None and gfx_record is None:
            return None
        self._file_order.pop(reference, None)
        self._update_directories(absolute_path)
        delta = _MapDelta()
        if image_record is not None:
            self._unclaim_image(image_record, absolute_path, delta)
            self._upsert_declared_at(absolute_path, delta)
            self._rebuild_image_query_index()
        if gfx_record is not None:
            declared = {item.name: item for item in gfx_record.declarations}
            for name, declaration in declared.items():
                last = self._last_declarer.get(name)
                if last is not None and last[1] == reference:
                    self._remove_declared_name(name, declaration, delta)
        self.generation += 1
        self._cache_dirty = True
        return self._materialize_delta(delta)

    def flush_cache(self) -> None:
        """Persist the patched snapshot if it changed since the last store."""
        self._flush_cache()

    def _flush_cache(self) -> None:
        if not self._cache_dirty or not self._root or not self._use_cache:
            return
        snapshot = self._snapshot_for_store()
        if not snapshot.cacheable:
            return
        stored = WorkspaceCache(scan_cache.database_path(self._root)).store_graphics(
            snapshot.to_data(),
            schema_version=_CACHE_VERSION,
            root_identity=self._root_identity,
            config_fingerprint=self._config_fingerprint,
        )
        if stored:
            self._cache_dirty = False

    def _snapshot_for_store(self) -> GraphicsSnapshot:
        return GraphicsSnapshot(
            directories=tuple(self._directories.values()),
            images=tuple(self._images.values()),
            gfx_files=tuple(self._gfx_files.values()),
            unreadable_gfx=tuple(
                path
                for path in self._snapshot.unreadable_gfx
                if path not in self._gfx_files
            ),
            incomplete=self._snapshot.incomplete,
        )

    def resolve(self, gfx_name: str, *, family: str = "sprites") -> AssetRef | None:
        references = {
            "sprites": self._sprite_refs,
            "ideas": self._idea_refs,
            "decisions": self._decision_refs,
        }.get(family)
        if references is None:
            raise ValueError(f"unknown graphics family: {family}")
        path = references.get(gfx_name)
        if path is None:
            return None
        return AssetRef(
            source_id=path.source_id,
            relative_path=path.relative_path,
            stamp=self._stamp_for_path(path),
            generation=self.generation,
        )

    def declares(self, name: str) -> bool:
        """Whether a ``.gfx`` file of the mod declares this sprite.

        ``GraphicsMaps`` also has names made from image files, which a wizard can
        show but the game does not know.
        """
        return name in self._last_declarer

    def declared_names(self) -> frozenset[str]:
        return frozenset(self._last_declarer)

    def declaring_files(self, prefix: str) -> list[str]:
        """The ``.gfx`` files that declare names like this, the fullest one first."""
        files = Counter(
            file
            for name, (_position, file) in self._last_declarer.items()
            if name.startswith(prefix)
        )
        return [file.resolve(self._source_roots) for file, _n in files.most_common()]

    def sprite_name(self, path: str, prefix: str) -> str | None:
        """The name that shows the image at ``path`` when script uses it.

        Of the sprites that show the image, that is the one closest to ``prefix`` plus
        the file name. An image without a sprite gets exactly that name, or None when
        it is the name of a sprite with another image.
        """
        stem = os.path.splitext(os.path.basename(path))[0]
        usual = prefix + stem
        names = self._names_at(path)
        if usual in names:
            return usual
        if not names:
            return None if self.declares(usual) else usual
        return min(
            names,
            key=lambda name: (
                name.endswith("_shine"),
                not name.startswith(prefix),
                name not in (stem, "GFX_" + stem),
                name,
            ),
        )

    def directory_paths(self) -> tuple[str, ...]:
        paths: list[str] = []
        for record in self._directories.values():
            if not record.exists:
                continue
            try:
                paths.append(record.path.resolve(self._source_roots))
            except KeyError:
                continue
        return tuple(paths)

    def query(
        self, *, under: str | None = None, search: str = ""
    ) -> tuple[AssetRef, ...]:
        under_path = _query_key(under) if under is not None else None
        search_text = search.casefold().strip()
        keys = self._image_query_keys
        if under_path is None:
            key_refs: Iterable[tuple[str, PathReference]] = zip(
                keys, self._image_query_refs, strict=True
            )
        else:
            start, end = _path_prefix_range(under_path)
            start_index = bisect.bisect_left(keys, start)
            end_index = bisect.bisect_left(keys, end)
            key_refs = zip(
                keys[start_index:end_index],
                self._image_query_refs[start_index:end_index],
                strict=True,
            )

        assets: list[AssetRef] = []
        for key, ref in key_refs:
            record = self._images.get(ref)
            if record is None:
                continue
            if search_text and search_text not in key:
                continue
            assets.append(
                AssetRef(
                    source_id=ref.source_id,
                    relative_path=ref.relative_path,
                    stamp=record.stamp,
                    generation=self.generation,
                )
            )
        return tuple(assets)

    def _rebuild_image_query_index(self) -> None:
        # Single-pass dict dedupe keeps the rebuild O(n) instead of the
        # previous sort + linear walk. `setdefault` drops duplicate keys
        # while preserving first-seen order; sort once at the end.
        seen: dict[str, PathReference] = {}
        for record in self._images.values():
            try:
                key = _query_key(record.path.resolve(self._source_roots))
            except KeyError:
                continue
            seen.setdefault(key, record.path)
        if not seen:
            self._image_query_keys = ()
            self._image_query_refs = ()
            return
        ordered = sorted(seen.items())
        self._image_query_keys = tuple(item[0] for item in ordered)
        self._image_query_refs = tuple(item[1] for item in ordered)

    def path_for(self, asset: AssetRef) -> str:
        return PathReference(asset.source_id, asset.relative_path).resolve(
            self._source_roots
        )

    def _apply_image_record(
        self, reference: PathReference, record: ImageRecord
    ) -> _MapDelta:
        self._images[reference] = record
        delta = _MapDelta()
        absolute_path = record.path.resolve(self._source_roots)
        self._apply_image_claims(record, absolute_path, delta)
        self._upsert_declared_at(absolute_path, delta)
        return delta

    def _apply_gfx_record(
        self, reference: PathReference, record: GfxFileRecord
    ) -> _MapDelta:
        delta = _MapDelta()
        old_declaration: SpriteDeclaration | None
        old_record = self._gfx_files.get(reference)
        old_by_name = (
            {declaration.name: declaration for declaration in old_record.declarations}
            if old_record is not None
            else {}
        )
        new_by_name = {
            declaration.name: declaration for declaration in record.declarations
        }
        self._gfx_files[reference] = record
        position = self._file_order.get(reference)
        if position is None:
            position = max(self._file_order.values(), default=-1) + 1
            self._file_order[reference] = position

        for name, old_declaration in old_by_name.items():
            if name in new_by_name:
                continue
            last = self._last_declarer.get(name)
            if last is not None and last[1] == reference:
                self._remove_declared_name(name, old_declaration, delta)
        for name, new_declaration in new_by_name.items():
            old_declaration = old_by_name.get(name)
            if old_declaration is not None:
                # A re-declared name can switch families (texture path, or the
                # top-level/strict flags that gate the sprite maps).
                for family in _declaration_families(old_declaration):
                    if (
                        family not in _declaration_families(new_declaration)
                        and self._refs_for(family).get(name)
                        == old_declaration.texture_path
                    ):
                        del self._refs_for(family)[name]
                        if not self._restore_claim(family, name, delta):
                            delta.remove[family].add(name)
            last = self._last_declarer.get(name)
            if (
                last is not None
                and last[1] != reference
                and self._file_order.get(last[1], -1) >= position
            ):
                continue  # a later file still has the last word on this name
            old_texture = (
                old_declaration.texture_path if old_declaration is not None else None
            )
            families_changed = old_declaration is not None and set(
                _declaration_families(old_declaration)
            ) != set(_declaration_families(new_declaration))
            self._index_name(name, new_declaration.texture_path)
            for family in _declaration_families(new_declaration):
                self._refs_for(family)[name] = new_declaration.texture_path
                if old_texture != new_declaration.texture_path or families_changed:
                    # Only names whose entry actually changed need re-applying;
                    # a same-texture rewrite leaves the decoded image valid.
                    delta.upsert[family].add(name)
            self._last_declarer[name] = (position, reference)
        return delta

    def _remove_declared_name(
        self, name: str, old_declaration: SpriteDeclaration, delta: _MapDelta
    ) -> None:
        self._index_name(name, None)
        for family in _declaration_families(old_declaration):
            refs = self._refs_for(family)
            if refs.get(name) == old_declaration.texture_path:
                del refs[name]
                delta.remove[family].add(name)
        # Another file may still declare the name; last-wins like the full
        # derive. Otherwise the disk-derived claim (if any) can surface.
        winner = None
        winner_position = -1
        for file_ref, gfx_record in self._gfx_files.items():
            file_position = self._file_order.get(file_ref, 0)
            for declaration in gfx_record.declarations:
                if declaration.name == name and file_position >= winner_position:
                    winner = (file_position, file_ref, declaration)
                    winner_position = file_position
        if winner is None:
            self._last_declarer.pop(name, None)
            self._unshadow(name, delta)
        else:
            winner_position, file_ref, declaration = winner
            self._last_declarer[name] = (winner_position, file_ref)
            self._index_name(name, declaration.texture_path)
            for family in _declaration_families(declaration):
                self._refs_for(family)[name] = declaration.texture_path
                delta.upsert[family].add(name)

    def _unshadow(self, name: str, delta: _MapDelta) -> None:
        for family in ("sprites", "ideas", "decisions"):
            self._restore_claim(family, name, delta)

    def _restore_claim(self, family: str, name: str, delta: _MapDelta) -> bool:
        """Surface the disk-derived claim for a name a declaration stopped covering."""
        if family == "sprites":
            claim = self._sprite_claims.get(name)
        elif family == "ideas":
            idea_claim = self._idea_claims.get(name)
            claim = idea_claim[1] if idea_claim is not None else None
        else:
            claim = self._decision_claims.get(name)
        if claim is None:
            return False
        self._refs_for(family).setdefault(name, claim)
        delta.upsert[family].add(name)
        return True

    def _unclaim_image(
        self, record: ImageRecord, absolute_path: str, delta: _MapDelta
    ) -> None:
        claims = self._claim_names_for(record, absolute_path)
        removed: list[tuple[str, str]] = []
        for name in claims.sprites:
            if self._sprite_claims.get(name) == record.path:
                del self._sprite_claims[name]
                if self._sprite_refs.get(name) == record.path:
                    del self._sprite_refs[name]
                    delta.remove["sprites"].add(name)
                    removed.append(("sprites", name))
        for _priority, name in claims.ideas:
            claim = self._idea_claims.get(name)
            if claim is not None and claim[1] == record.path:
                del self._idea_claims[name]
                if self._idea_refs.get(name) == record.path:
                    del self._idea_refs[name]
                    delta.remove["ideas"].add(name)
                    removed.append(("ideas", name))
        for name in claims.decisions:
            if self._decision_claims.get(name) == record.path:
                del self._decision_claims[name]
                if self._decision_refs.get(name) == record.path:
                    del self._decision_refs[name]
                    delta.remove["decisions"].add(name)
                    removed.append(("decisions", name))
        if not removed:
            return
        # A sibling with the same stem may now win the dropped names.
        stem = _stem(record.path)
        for candidate in self._images.values():
            if _stem(candidate.path) != stem:
                continue
            try:
                candidate_path = candidate.path.resolve(self._source_roots)
            except KeyError:
                continue
            self._apply_image_claims(candidate, candidate_path)
        for family, name in removed:
            if self._refs_for(family).get(name) is not None:
                delta.upsert[family].add(name)

    def _apply_image_claims(
        self, record: ImageRecord, absolute_path: str, delta: _MapDelta | None = None
    ) -> None:
        claims = self._claim_names_for(record, absolute_path)
        for name in claims.sprites:
            self._claim_sprite(name, record.path)
            if delta is not None:
                delta.upsert["sprites"].add(name)
        for priority, name in claims.ideas:
            self._claim_idea(name, priority, record.path)
            if delta is not None:
                delta.upsert["ideas"].add(name)
        for name in claims.decisions:
            self._claim_decision(name, record.path)
            if delta is not None:
                delta.upsert["decisions"].add(name)

    def _claim_sprite(self, name: str, path: PathReference) -> None:
        if name in self._sprite_claims:
            return
        self._sprite_claims[name] = path
        self._sprite_refs.setdefault(name, path)

    def _claim_idea(
        self, name: str, priority: tuple[int, ...], path: PathReference
    ) -> None:
        existing = self._idea_claims.get(name)
        if existing is not None and existing[0] <= priority:
            return
        old_path = existing[1] if existing is not None else None
        self._idea_claims[name] = (priority, path)
        if old_path is not None and self._idea_refs.get(name) == old_path:
            self._idea_refs[name] = path
        else:
            self._idea_refs.setdefault(name, path)

    def _claim_decision(self, name: str, path: PathReference) -> None:
        if name in self._decision_claims:
            return
        self._decision_claims[name] = path
        self._decision_refs.setdefault(name, path)

    def _claim_names_for(self, record: ImageRecord, absolute_path: str) -> _ImageClaims:
        stem = _stem(record.path)
        sprites: list[str] = []
        ideas: list[tuple[tuple[int, ...], str]] = []
        decisions: list[str] = []
        path_key = _path_key(absolute_path)
        if self._goals_root and _key_is_under(path_key, _root_key(self._goals_root)):
            sprites.append(f"GFX_focus_{stem}")
        if self._ideas_root and _key_is_under(path_key, _root_key(self._ideas_root)):
            ideas.append(((2,), f"GFX_idea_{stem}"))
        for index, custom_root in enumerate(self._custom_roots):
            if _key_is_under(path_key, _root_key(custom_root)):
                ideas.append(((3, index), f"GFX_idea_{stem}"))
                break
        if self._gfx_root and _key_is_under(path_key, _root_key(self._gfx_root)):
            relative = path_key[len(_root_key(self._root)) :].lower()
            if "decisions" in relative:
                decisions.append(f"GFX_decision_{stem}")
                decisions.append(f"GFX_decision_category_{stem}")
            elif "ideas" in relative:
                decisions.append(f"GFX_idea_{stem}")
            elif "goals" not in relative and "focus" not in relative:
                decisions.append(f"GFX_{stem}")
        return _ImageClaims(tuple(sprites), tuple(ideas), tuple(decisions))

    def _index_name(self, name: str, texture: PathReference | None) -> None:
        """Move ``name`` to the sprites that show ``texture``.

        Call this before the change to ``_decision_refs``, which has the old texture.
        """
        shown = self._decision_refs.get(name)
        if shown is not None:
            self._names_by_texture.get(self._texture_key(shown), set()).discard(name)
        if texture is not None:
            key = self._texture_key(texture)
            self._names_by_texture.setdefault(key, set()).add(name)

    def _texture_key(self, texture: PathReference) -> str:
        return _query_key(texture.resolve(self._source_roots))

    def _names_at(self, absolute_path: str) -> set[str]:
        """The sprites that show the image at ``absolute_path``."""
        names: set[str] = set()
        for key in _texture_keys(absolute_path):
            names.update(self._names_by_texture.get(key, ()))
        return names

    def _upsert_declared_at(self, absolute_path: str, delta: _MapDelta) -> None:
        """Mark declared names whose displayed image is ``absolute_path``."""
        for name in self._names_at(absolute_path):
            for family in ("sprites", "ideas", "decisions"):
                ref = self._refs_for(family).get(name)
                if self._shows_image(ref, absolute_path):
                    delta.upsert[family].add(name)

    def _shows_image(self, ref: PathReference | None, absolute_path: str) -> bool:
        """Whether ``ref`` displays ``absolute_path``: its own file or the
        first same-stem fallback of a missing DDS, as ``_stamp_for_path``
        picks it. A write or delete there changes what ``ref`` shows."""
        if ref is None:
            return False
        key = _absolute_key(absolute_path)
        for candidate in _image_candidates(ref):
            try:
                resolved = candidate.resolve(self._source_roots)
            except KeyError:
                return False
            if _absolute_key(resolved) == key:
                return True
            if candidate in self._images:
                return False
        return False

    def _materialize_delta(self, delta: _MapDelta) -> GraphicsMaps:
        def resolve_family(refs, names):
            return {
                name: refs[name].resolve(self._source_roots)
                for name in names
                if name in refs
            }

        return GraphicsMaps(
            sprites=resolve_family(self._sprite_refs, delta.upsert["sprites"]),
            idea_sprites=resolve_family(self._idea_refs, delta.upsert["ideas"]),
            decision_sprites=resolve_family(
                self._decision_refs, delta.upsert["decisions"]
            ),
            removed_sprites=tuple(sorted(delta.remove["sprites"])),
            removed_idea_sprites=tuple(sorted(delta.remove["ideas"])),
            removed_decision_sprites=tuple(sorted(delta.remove["decisions"])),
        )

    def _refs_for(self, family: str) -> dict[str, PathReference]:
        return {
            "sprites": self._sprite_refs,
            "ideas": self._idea_refs,
            "decisions": self._decision_refs,
        }[family]

    def _update_directories(self, changed_path: str) -> None:
        directory = os.path.dirname(changed_path)
        reached_scan = False
        while True:
            reference = self._reference_for_path(directory)
            if reference is None:
                break
            known = self._directories.get(reference)
            if known is None and reached_scan:
                break  # Above the scanned roots, such as the mod folder itself.
            reached_scan = reached_scan or known is not None
            try:
                directory_stat = os.stat(directory)
            except OSError:
                record = DirectoryRecord(reference, False, FileStamp(0, 0, 0))
            else:
                record = DirectoryRecord(
                    reference, True, _stamp_from_stat(directory_stat)
                )
            # A new or changed directory may also hold entries added outside
            # the app. Keep its old stamp, or a blank one, unless every entry
            # is inventoried, so a warm load sees the mismatch and rescans
            # instead of trusting the gap.
            if (
                known == record
                or not record.exists
                or self._listing_is_inventoried(directory)
            ):
                self._directories[reference] = record
            elif known is None:
                self._directories[reference] = DirectoryRecord(
                    reference, True, FileStamp(0, 0, 0)
                )
            parent = os.path.dirname(directory)
            if parent == directory:
                break
            directory = parent

    def _listing_is_inventoried(self, directory: str) -> bool:
        """Whether every entry a scan would record in ``directory`` is known."""
        parent = self._reference_for_path(directory)
        if parent is None:
            return False
        read_gfx = self._is_interface_file(os.path.join(directory, "_"))
        prefix = "" if parent.relative_path == "." else parent.relative_path + os.sep
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    suffix = os.path.splitext(entry.name)[1].lower()
                    reference = PathReference(parent.source_id, prefix + entry.name)
                    if entry.is_dir(follow_symlinks=False):
                        known = reference in self._directories
                    elif suffix in _IMAGE_EXTENSIONS:
                        known = reference in self._images
                    elif read_gfx and suffix == ".gfx":
                        known = reference in self._gfx_files
                    else:
                        continue
                    if not known:
                        return False
        except OSError:
            return False
        return True

    def _reference_for_path(self, path: str) -> PathReference | None:
        candidates = sorted(
            self._scan_roots.items(),
            key=lambda item: len(item[1]),
            reverse=True,
        )
        for source_id, source_root in candidates:
            if _is_under(path, source_root):
                return _reference_for(source_id, self._source_roots[source_id], path)
        if _is_under(path, self._root):
            return _reference_for("mod", self._root, path)
        return None

    def _stamp_for_path(self, path: PathReference) -> FileStamp:
        for candidate in _image_candidates(path):
            record = self._images.get(candidate)
            if record is not None:
                return record.stamp
        return FileStamp(0, 0, 0)

    def _is_interface_file(self, path: str) -> bool:
        return _is_under(path, os.path.join(self._root, "interface"))

    def _load_snapshot(
        self,
        data: Mapping[str, object] | None,
        source_roots: Mapping[str, str],
        *,
        cancelled: threading.Event | None = None,
    ) -> GraphicsSnapshot | None:
        if data is None:
            return None
        try:
            snapshot = GraphicsSnapshot.from_data(data)
        except KeyError, TypeError, ValueError:
            return None
        return (
            snapshot
            if self._snapshot_is_current(snapshot, source_roots, cancelled=cancelled)
            else None
        )

    def _snapshot_is_current(
        self,
        snapshot: GraphicsSnapshot,
        source_roots: Mapping[str, str],
        *,
        cancelled: threading.Event | None = None,
    ) -> bool:
        if snapshot.unreadable_gfx:
            return False
        for record in snapshot.directories:
            _check_cancel(cancelled)
            self.last_metrics.directory_stats += 1
            try:
                stat = os.stat(record.path.resolve(source_roots))
            except KeyError, OSError:
                if record.exists:
                    return False
                continue
            if not record.exists or not stat_module.S_ISDIR(stat.st_mode):
                return False
            if _stamp_from_stat(stat) != record.stamp:
                return False

        for gfx_record in snapshot.gfx_files:
            _check_cancel(cancelled)
            self.last_metrics.gfx_file_stats += 1
            try:
                stat = os.stat(gfx_record.path.resolve(source_roots))
            except KeyError, OSError:
                return False
            if _stamp_from_stat(stat) != gfx_record.stamp:
                return False

        # Stat the known image paths too. Directory mtimes don't change when a
        # file is overwritten in place, so an image edit that keeps the same
        # name would otherwise leave a stale FileStamp — and that stamp is the
        # thumbnail cache key. Restatting is cheaper than a full rescan.
        for image_record in snapshot.images:
            _check_cancel(cancelled)
            self.last_metrics.image_stats += 1
            try:
                stat = os.stat(image_record.path.resolve(source_roots))
            except KeyError, OSError:
                return False
            if _stamp_from_stat(stat) != image_record.stamp:
                return False
        return True

    def _scan_snapshot(
        self,
        root: str,
        config: GraphicsScanConfig,
        source_roots: Mapping[str, str],
        read_text: Callable[[str], str | None],
        *,
        goals_root: str,
        cancelled: threading.Event | None = None,
    ) -> GraphicsSnapshot:
        directories: list[DirectoryRecord] = []
        images: list[ImageRecord] = []
        gfx_files: list[GfxFileRecord] = []
        unreadable_gfx: list[PathReference] = []
        skipped: list[str] = []
        scanned_roots: list[str] = []

        interface_root = os.path.join(root, "interface")
        gfx_root = os.path.join(root, "gfx")
        self._scan_tree(
            "mod",
            root,
            interface_root,
            read_gfx=True,
            read_text=read_text,
            directories=directories,
            images=images,
            gfx_files=gfx_files,
            unreadable_gfx=unreadable_gfx,
            skipped=skipped,
            cancelled=cancelled,
        )
        scanned_roots.append(interface_root)
        self._scan_tree(
            "mod",
            root,
            gfx_root,
            read_gfx=False,
            read_text=read_text,
            directories=directories,
            images=images,
            gfx_files=gfx_files,
            unreadable_gfx=unreadable_gfx,
            skipped=skipped,
            cancelled=cancelled,
        )
        scanned_roots.append(gfx_root)

        ideas_root = _configured_path(root, config.path_ideas_gfx)
        extra_roots = [("goals", goals_root), ("ideas", ideas_root)]
        if config.path_event_pictures:
            extra_roots.append(
                ("events", _configured_path(root, config.path_event_pictures))
            )
        extra_roots.extend(
            (f"custom:{index}", os.path.abspath(path))
            for index, path in enumerate(config.custom_gfx_dirs)
        )
        for source_id, scan_root in extra_roots:
            if any(_is_under(scan_root, existing) for existing in scanned_roots):
                continue
            source_root = source_roots[source_id]
            self._scan_tree(
                source_id,
                source_root,
                scan_root,
                read_gfx=False,
                read_text=read_text,
                directories=directories,
                images=images,
                gfx_files=gfx_files,
                unreadable_gfx=unreadable_gfx,
                skipped=skipped,
                cancelled=cancelled,
            )
            scanned_roots.append(scan_root)

        return GraphicsSnapshot(
            directories=tuple(directories),
            images=tuple(images),
            gfx_files=tuple(gfx_files),
            unreadable_gfx=tuple(unreadable_gfx),
            incomplete=bool(skipped),
        )

    def _scan_tree(
        self,
        source_id: str,
        source_root: str,
        scan_root: str,
        *,
        read_gfx: bool,
        read_text: Callable[[str], str | None],
        directories: list[DirectoryRecord],
        images: list[ImageRecord],
        gfx_files: list[GfxFileRecord],
        unreadable_gfx: list[PathReference],
        skipped: list[str],
        cancelled: threading.Event | None = None,
    ) -> None:
        def scan(directory: str, *, top_level: bool) -> None:
            _check_cancel(cancelled)
            path_ref = _reference_for(source_id, source_root, directory)
            self.last_metrics.directory_stats += 1
            try:
                stat = os.stat(directory)
            except OSError:
                directories.append(DirectoryRecord(path_ref, False, FileStamp(0, 0, 0)))
                return
            if not stat_module.S_ISDIR(stat.st_mode):
                directories.append(DirectoryRecord(path_ref, False, FileStamp(0, 0, 0)))
                return

            directories.append(DirectoryRecord(path_ref, True, _stamp_from_stat(stat)))
            self.last_metrics.directory_listings += 1
            try:
                entries = list(os.scandir(directory))
            except OSError:
                skipped.append(directory)
                return

            child_directories = []
            for entry in entries:
                _check_cancel(cancelled)
                try:
                    is_directory = entry.is_dir(follow_symlinks=False)
                except OSError:
                    skipped.append(entry.path)
                    continue
                if is_directory:
                    child_directories.append(entry.path)
                    continue
                suffix = os.path.splitext(entry.name)[1]
                suffix_lower = suffix.lower()
                if suffix_lower in _IMAGE_EXTENSIONS:
                    self.last_metrics.image_stats += 1
                    try:
                        entry_stat = entry.stat(follow_symlinks=False)
                    except OSError:
                        skipped.append(entry.path)
                        continue
                    images.append(
                        ImageRecord(
                            _reference_for(source_id, source_root, entry.path),
                            _stamp_from_stat(entry_stat),
                        )
                    )
                if not read_gfx or suffix_lower != ".gfx":
                    continue
                self.last_metrics.gfx_file_stats += 1
                try:
                    entry_stat = entry.stat(follow_symlinks=False)
                except OSError:
                    skipped.append(entry.path)
                    continue
                self.last_metrics.gfx_reads += 1
                text = read_text(entry.path)
                if text is None:
                    unreadable_gfx.append(
                        _reference_for(source_id, source_root, entry.path)
                    )
                    continue
                declarations = tuple(
                    _parse_declarations(
                        text,
                        top_level=top_level,
                        strict_extension=entry.name.endswith(".gfx"),
                    )
                )
                gfx_files.append(
                    GfxFileRecord(
                        _reference_for(source_id, source_root, entry.path),
                        _stamp_from_stat(entry_stat),
                        declarations,
                    )
                )
            for child in child_directories:
                scan(child, top_level=False)

        scan(scan_root, top_level=True)

    def _derive_references(self, root: str, config: GraphicsScanConfig) -> None:
        self._sprite_refs = {}
        self._idea_refs = {}
        self._decision_refs = {}
        sprite_claims: dict[str, PathReference] = {}
        idea_claims: dict[str, tuple[tuple[int, ...], PathReference]] = {}
        decision_claims: dict[str, PathReference] = {}
        for record in self._images.values():
            try:
                full_path = record.path.resolve(self._source_roots)
            except KeyError:
                continue
            claims = self._claim_names_for(record, full_path)
            for name in claims.sprites:
                sprite_claims.setdefault(name, record.path)
            for priority, name in claims.ideas:
                existing = idea_claims.get(name)
                if existing is None or priority < existing[0]:
                    idea_claims[name] = (priority, record.path)
            for name in claims.decisions:
                decision_claims.setdefault(name, record.path)
        self._sprite_claims = sprite_claims
        self._idea_claims = idea_claims
        self._decision_claims = decision_claims
        self._names_by_texture = {}
        self._last_declarer = {}
        self._file_order = {}
        for position, (file_ref, gfx_record) in enumerate(self._gfx_files.items()):
            self._file_order[file_ref] = position
            for declaration in gfx_record.declarations:
                self._last_declarer[declaration.name] = (position, file_ref)
                for family in _declaration_families(declaration):
                    self._refs_for(family)[declaration.name] = declaration.texture_path
        for name, path in self._decision_refs.items():
            self._names_by_texture.setdefault(self._texture_key(path), set()).add(name)
        # Declared entries win; disk-derived claims only fill gaps.
        for name, path in sprite_claims.items():
            self._sprite_refs.setdefault(name, path)
        for name, (_priority, path) in idea_claims.items():
            self._idea_refs.setdefault(name, path)
        for name, path in decision_claims.items():
            self._decision_refs.setdefault(name, path)

    def _materialize_maps(self) -> GraphicsMaps:
        return GraphicsMaps(
            sprites={
                key: path.resolve(self._source_roots)
                for key, path in self._sprite_refs.items()
            },
            idea_sprites={
                key: path.resolve(self._source_roots)
                for key, path in self._idea_refs.items()
            },
            decision_sprites={
                key: path.resolve(self._source_roots)
                for key, path in self._decision_refs.items()
            },
        )

    @staticmethod
    def _source_roots_for(root: str, config: GraphicsScanConfig) -> dict[str, str]:
        source_roots = {"mod": root}
        goals_root = _configured_path(root, config.path_goals)
        ideas_root = _configured_path(root, config.path_ideas_gfx)
        source_roots["goals"] = root if _is_under(goals_root, root) else goals_root
        source_roots["ideas"] = root if _is_under(ideas_root, root) else ideas_root
        if config.path_event_pictures:
            events_root = _configured_path(root, config.path_event_pictures)
            source_roots["events"] = (
                root if _is_under(events_root, root) else events_root
            )
        source_roots.update(
            {
                f"custom:{index}": os.path.abspath(path)
                for index, path in enumerate(config.custom_gfx_dirs)
            }
        )
        return source_roots

    @staticmethod
    def _extra_scan_roots(
        root: str, config: GraphicsScanConfig, goals_root: str
    ) -> dict[str, str]:
        interface_root = os.path.join(root, "interface")
        gfx_root = os.path.join(root, "gfx")
        candidates = [
            ("goals", goals_root),
            ("ideas", _configured_path(root, config.path_ideas_gfx)),
        ]
        if config.path_event_pictures:
            candidates.append(
                ("events", _configured_path(root, config.path_event_pictures))
            )
        candidates.extend(
            (f"custom:{index}", os.path.abspath(path))
            for index, path in enumerate(config.custom_gfx_dirs)
        )
        # Mirrors the scan-skip in _scan_snapshot: a root nested inside an
        # already-scanned root is scanned under that outer root, never on its
        # own, so _reference_for_path must not attribute paths to it either.
        scanned = [interface_root, gfx_root]
        roots = {}
        for source_id, scan_root in candidates:
            if any(_is_under(scan_root, existing) for existing in scanned):
                continue
            roots[source_id] = scan_root
            scanned.append(scan_root)
        return roots


def _declaration_families(declaration: SpriteDeclaration) -> tuple[str, ...]:
    families = ["decisions"]
    if declaration.top_level and declaration.strict_extension:
        if (
            "goals" in declaration.texture_path_lower
            or "focus" in declaration.texture_path_lower
        ):
            families.append("sprites")
        if (
            "ideas" in declaration.texture_path_lower
            or "idea" in declaration.texture_path_lower
        ):
            families.append("ideas")
    return tuple(families)


def _parse_declarations(
    text: str, *, top_level: bool, strict_extension: bool
) -> Iterable[SpriteDeclaration]:
    # The shared script scanners treat LF as the comment terminator.
    # Normalize CR-only and CRLF files without changing characters in values.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    for block in _iter_sprite_blocks(text):
        fields: dict[str, str] = {}
        for match in _SPRITE_FIELD_RE.finditer(block):
            key = match.group("key")
            if key is not None:
                fields.setdefault(key, match.group("value"))
        if "name" not in fields or "texturefile" not in fields:
            continue
        texture_raw = (
            fields["texturefile"].strip().replace("\\\\", "/").replace("\\", "/")
        )
        texture_path = texture_raw.replace("/", os.sep)
        reference = (
            PathReference("absolute", texture_path)
            if os.path.isabs(texture_path)
            else PathReference("mod", texture_path)
        )
        yield SpriteDeclaration(
            name=fields["name"].strip(),
            texture_path=reference,
            texture_path_lower=texture_raw.lower(),
            top_level=top_level,
            strict_extension=strict_extension,
        )


def _iter_sprite_blocks(text: str) -> Iterable[str]:
    offset = 0
    while offset < len(text):
        match = _SPRITE_BLOCK_RE.search(text, offset)
        if match is None:
            return
        if match.group("sprite") is None:
            offset = match.end()
            continue
        close = match_brace(text, match.end() - 1)
        end = min(close + 1, len(text))
        yield text[match.start() : end]
        offset = end


def _stamp_from_stat(stat: os.stat_result) -> FileStamp:
    return FileStamp(
        mtime_ns=stat.st_mtime_ns,
        ctime_ns=stat.st_ctime_ns,
        size=stat.st_size,
    )


def _stem(path: PathReference) -> str:
    return os.path.splitext(os.path.basename(path.relative_path))[0]


def _reference_for(source_id: str, source_root: str, path: str) -> PathReference:
    relative_path = os.path.relpath(path, source_root)
    return PathReference(source_id, relative_path)


def _image_candidates(path: PathReference) -> tuple[PathReference, ...]:
    if not path.relative_path.lower().endswith(".dds"):
        return (path,)
    stem = os.path.splitext(path.relative_path)[0]
    return (
        path,
        PathReference(path.source_id, stem + ".png"),
        PathReference(path.source_id, stem + ".tga"),
    )


def _absolute_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _query_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path)).casefold()


def _path_prefix_range(prefix: str) -> tuple[str, str]:
    normalized_prefix = prefix if prefix.endswith(os.sep) else prefix + os.sep
    return normalized_prefix, normalized_prefix + "\uffff"


def _texture_keys(path: str) -> tuple[str, ...]:
    """Keys of the texture paths the image at ``path`` can stand for.

    That is its own path, and the same name in another format.
    """
    key = _query_key(path)
    stem, extension = os.path.splitext(key)
    others = (".png", ".tga") if extension == ".dds" else (".dds",)
    return (key, *(stem + other for other in others))


def _configured_path(root: str, configured_path: str) -> str:
    return os.path.abspath(os.path.join(root, configured_path))


def _remove_legacy_sidecar(root: str) -> None:
    sidecar = os.path.join(root, _LEGACY_SIDECAR_NAME)
    try:
        if os.path.isfile(sidecar):
            os.remove(sidecar)
    except OSError:
        pass


def _path_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


# Roots are few and fixed during a refresh; image paths are tens of thousands.
_root_key = functools.lru_cache(maxsize=256)(_path_key)


def _key_is_under(path_key: str, root_key: str) -> bool:
    """Containment on separator boundaries for two normalised paths."""
    if path_key == root_key:
        return True
    prefix = root_key if root_key.endswith(os.sep) else root_key + os.sep
    return path_key.startswith(prefix)


def _is_under(path: str, parent: str) -> bool:
    return _key_is_under(_path_key(path), _root_key(parent))


def _root_identity(root: str) -> str:
    normalized = os.path.normcase(os.path.abspath(root))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _config_fingerprint(config: GraphicsScanConfig, goals_root: str) -> str:
    payload = json.dumps(
        {
            "path_goals": config.path_goals,
            "effective_goals": os.path.normcase(goals_root),
            "path_ideas_gfx": config.path_ideas_gfx,
            "path_event_pictures": config.path_event_pictures,
            "custom_gfx_dirs": [
                os.path.normcase(os.path.abspath(path))
                for path in config.custom_gfx_dirs
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _path_to_data(path: PathReference) -> list[object]:
    if path.source_id == "absolute" or os.path.isabs(path.relative_path):
        raise ValueError("absolute paths are not cacheable")
    return [path.source_id, path.relative_path]


def _path_from_data(data: object) -> PathReference:
    source_id, relative_path = map(_as_str, _list_values(data))
    if source_id == "absolute" or os.path.isabs(relative_path):
        raise ValueError("cached path must be relative")
    return PathReference(source_id, relative_path)


def _stamp_from_data(data: object) -> FileStamp:
    return FileStamp(*map(_as_int, _list_values(data)))


def _image_from_data(data: object) -> ImageRecord:
    values = _list_values(data)
    return ImageRecord(_path_from_data(values[:2]), _stamp_from_data(values[2:]))


def _mapping_items(data: object) -> tuple[Mapping[str, object], ...]:
    return tuple(_as_mapping(item) for item in _list_values(data))


def _list_values(data: object) -> list[object]:
    if not isinstance(data, list):
        raise TypeError("expected list")
    return data


def _as_mapping(data: object) -> Mapping[str, object]:
    if not isinstance(data, dict):
        raise TypeError("expected mapping")
    if not all(isinstance(key, str) for key in data):
        raise TypeError("expected string keys")
    return data


def _as_str(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("expected string")
    return value


def _as_bool(value: object) -> bool:
    if not isinstance(value, bool):
        raise TypeError("expected bool")
    return value


def _as_int(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("expected int")
    return value


__all__ = [
    "AssetRef",
    "FileStamp",
    "GraphicsCatalog",
    "GraphicsMaps",
    "GraphicsMetrics",
    "GraphicsScanConfig",
]
