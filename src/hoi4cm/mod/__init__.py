"""Mod discovery: a pure asset index plus GFX helpers.

The loaded index, user settings, and PhotoImage cache are owned by the App.
This package does not construct a process-wide mix of those lifetimes.
"""

from hoi4cm.mod.context import detect_loc_file, find_loc_files
from hoi4cm.mod.definitions import find_definitions, find_second_definitions
from hoi4cm.mod.discovery import (
    flat_image_paths,
    glob_script_paths,
    script_paths,
    walk_image_paths,
)
from hoi4cm.mod.gfx_writer import (
    DEFAULT_FOCUS_ICON,
    SpriteTypeEntry,
    append_sprite_types,
    build_focus_sprite_entries,
    build_sprite_type,
    resolve_focus_image_paths,
    resolve_mod_texture_path,
)
from hoi4cm.mod.graphics_catalog import (
    AssetRef,
    GraphicsCatalog,
    GraphicsScanConfig,
)
from hoi4cm.mod.index import ModIndex, ScanSettings
from hoi4cm.mod.localisation import (
    LocDefinition,
    LocFinder,
    find_loc_definitions,
    hydrate_focuses_from_mod,
    lookup_localisation,
    read_import_localisation,
    read_localisation,
)
from hoi4cm.mod.workspace_files import (
    WorkspaceFiles,
    WriteEntry,
    notifying_workspace_files,
)

__all__ = [
    "LocDefinition",
    "LocFinder",
    "hydrate_focuses_from_mod",
    "AssetRef",
    "DEFAULT_FOCUS_ICON",
    "GraphicsCatalog",
    "GraphicsScanConfig",
    "ModIndex",
    "ScanSettings",
    "SpriteTypeEntry",
    "WorkspaceFiles",
    "WriteEntry",
    "append_sprite_types",
    "build_focus_sprite_entries",
    "build_sprite_type",
    "detect_loc_file",
    "find_definitions",
    "find_loc_definitions",
    "find_loc_files",
    "find_second_definitions",
    "flat_image_paths",
    "glob_script_paths",
    "lookup_localisation",
    "notifying_workspace_files",
    "read_import_localisation",
    "read_localisation",
    "resolve_focus_image_paths",
    "resolve_mod_texture_path",
    "script_paths",
    "walk_image_paths",
]
