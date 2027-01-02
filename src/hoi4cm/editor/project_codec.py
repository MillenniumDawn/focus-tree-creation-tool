"""Read and write project files (``.json``).

Older files are upgraded while they are read. File paths inside a project are
stored relative to the mod folder, and a path that leaves it is dropped.
"""

from __future__ import annotations

import json
import ntpath
import os
from collections.abc import Callable, Mapping
from dataclasses import asdict
from pathlib import Path, PurePath
from typing import Any

from hoi4cm.core.safe_path import safe_join
from hoi4cm.editor.recovery_eligibility import RECOVERY_KEY, validate_recovery
from hoi4cm.mod.workspace_files import WorkspaceFiles
from hoi4cm.models import (
    Baseline,
    EditorWorkspace,
    Focus,
    FocusDocument,
    KnownFile,
    TreeDocument,
    TreeMetadata,
)
from hoi4cm.models.baseline import MOD_FOLDER
from hoi4cm.script.effects import upgrade_effect

PROJECT_FORMAT = "hoi4cm-project"
PROJECT_VERSION = 2
_NOT_A_PROJECT = "This file is not a HOI4 Content Maker project"
_KNOWN_ROOT_KEYS = {
    "format",
    "version",
    "workspace",
    "tree_name",
    "focuses",
    RECOVERY_KEY,
}
_SEMANTIC_FOCUS_ATTRS = (
    "_raw_gx",
    "_raw_gy",
    "_rel_dx",
    "_rel_dy",
    "_joint_extra",
    "_script_extras",
    "_unresolved_prereqs",
    "_unresolved_mutex",
    "_build_gx",
    "_build_gy",
    "_relative_pending",
    "_icon_script",
)


def encode_project(
    workspace: EditorWorkspace, mod_root: str | None = None
) -> dict[str, Any]:
    """Encode the live workspace, with file paths relative to ``mod_root``."""
    data = {
        key: value for key, value in workspace.extras.items() if key != RECOVERY_KEY
    }
    data.update(
        {
            "format": PROJECT_FORMAT,
            "version": PROJECT_VERSION,
            "workspace": {
                **workspace.workspace_extras,
                "main_tree": {
                    **_encode_tree(workspace.main_tree, mod_root),
                    "focus_ids": sorted(workspace.focuses.ids_in_tree(0)),
                },
                "extra_trees": [
                    {
                        **_encode_tree(tree, mod_root),
                        # Older versions read these two only here.
                        "focus_ids": sorted(workspace.focuses.ids_in_tree(number)),
                        "country_raw": tree.metadata.country_raw,
                    }
                    for number, tree in enumerate(workspace.extra_trees, 1)
                ],
                "focuses": [
                    _encode_focus(focus) for focus in workspace.focuses.values()
                ],
                "canvas": {
                    **workspace.canvas_extras,
                    "min": list(workspace.canvas_min),
                    "max": list(workspace.canvas_max),
                },
                "default_focus_prefix": workspace.default_focus_prefix,
            },
        }
    )
    return data


def decode_project(data: object) -> EditorWorkspace:
    if not isinstance(data, Mapping):
        raise ValueError(_NOT_A_PROJECT)
    validate_recovery(data)
    workspace = _decode_project(data)
    workspace.__dict__["_loaded_from_recovery"] = RECOVERY_KEY in data
    return workspace


def _decode_project(data: Mapping[str, Any]) -> EditorWorkspace:
    rejected_paths: list[str] = []
    format_name = data.get("format")
    raw_workspace = data.get("workspace")
    if format_name is not None:
        if format_name != PROJECT_FORMAT:
            raise ValueError(f"unsupported project format: {format_name!r}")
        if data.get("version") != PROJECT_VERSION:
            raise ValueError(f"unsupported project version: {data.get('version')!r}")
        if not isinstance(raw_workspace, Mapping):
            raise ValueError("project workspace must be an object")
        workspace = _decode_v2(data, rejected_paths)
    elif data.get("version") == PROJECT_VERSION and isinstance(raw_workspace, Mapping):
        if not isinstance(raw_workspace.get("focuses"), list):
            raise ValueError(_NOT_A_PROJECT)
        workspace = _decode_v2(data, rejected_paths)
    elif isinstance(data.get("focuses"), list):
        workspace = _decode_legacy(data)
    else:
        raise ValueError(_NOT_A_PROJECT)
    # In older versions, a tree could leave focuses behind when it was unloaded. They
    # would go to the next tree that gets its number.
    last = len(workspace.extra_trees)
    left = [focus.id for focus in workspace.focuses.values() if focus.tree_idx > last]
    workspace.focuses.set_trees(dict.fromkeys(left, 0))
    workspace.__dict__["_rejected_file_paths"] = tuple(rejected_paths)
    return workspace


def choose_project_save_path(
    current_path: str | None,
    *,
    save_as: bool,
    choose_path: Callable[[], str | None],
) -> str | None:
    """Reuse the existing path for quick-save, otherwise ask for a destination."""
    if current_path and not save_as:
        return current_path
    return choose_path()


def write_project(
    path: str | Path, workspace: EditorWorkspace, mod_root: str | None = None
) -> None:
    """Save the project atomically — a failed write leaves the old file intact."""
    write_project_text(path, serialize_project(workspace, mod_root))


def serialize_project(workspace: EditorWorkspace, mod_root: str | None = None) -> str:
    """Encode once for identical primary and sibling recovery files."""
    return json.dumps(encode_project(workspace, mod_root), indent=2)


def write_project_text(path: str | Path, text: str) -> None:
    """Atomically write an already serialized project."""
    WorkspaceFiles().write_text(path, text, encoding="utf-8")


def read_project(path: str | Path) -> EditorWorkspace:
    with open(path, encoding="utf-8") as file:
        return decode_project(json.load(file))


def _encode_focus(focus: Focus) -> dict[str, Any]:
    data = focus.to_dict()
    for attr in _SEMANTIC_FOCUS_ATTRS:
        if hasattr(focus, attr):
            data[attr] = getattr(focus, attr)
    return data


def _encode_tree(tree: TreeDocument, mod_root: str | None) -> dict[str, Any]:
    data = dict(tree.extras)
    data.update(
        {
            "metadata": {**tree.metadata_extras, **asdict(tree.metadata)},
            "tree_type": tree.tree_type,
            "decimals": not tree.decimals_lost,
            "file_path": project_relative_path(tree.file_path, mod_root),
            "had_wrapper": tree.had_wrapper,
        }
    )
    known = [
        {"path": path, "packed": file.packed}
        for file in tree.baseline.known
        if (path := project_relative_path(file.path, mod_root))
    ]
    if known:
        data["baseline"] = known
    known = [
        {"path": path, "packed": file.packed}
        for file in tree.baseline.known_texts
        if (path := _place_in_project(file.path, mod_root)) or not file.path
    ]
    if known:
        data["baseline_texts"] = known
    return data


def _place_in_project(place: str, mod_root: str | None) -> str:
    """The folder of a mod, or a file in it, or "" for one that can't be saved."""
    if place and mod_root and os.path.realpath(place) == os.path.realpath(mod_root):
        return MOD_FOLDER
    return project_relative_path(place, mod_root)


def _decode_focus(data: Mapping[str, Any], *, legacy: bool = False) -> Focus:
    focus = Focus.from_dict(data, legacy=legacy)
    focus.effects = [upgrade_effect(effect) for effect in focus.effects]
    return focus


def _decode_v2(data: Mapping[str, Any], rejected_paths: list[str]) -> EditorWorkspace:
    raw_workspace = data["workspace"]
    raw_canvas = raw_workspace.get("canvas", {})
    if not isinstance(raw_canvas, Mapping):
        raw_canvas = {}
    canvas_min = _pair(raw_canvas.get("min"), (0, 0))
    canvas_max = _pair(raw_canvas.get("max"), (9, 9))
    return EditorWorkspace(
        focuses=FocusDocument(
            _decode_focus(focus) for focus in raw_workspace.get("focuses", [])
        ),
        main_tree=_decode_tree(
            raw_workspace.get("main_tree", {}), "main", rejected_paths
        ),
        extra_trees=[
            _decode_tree(tree, tree.get("tree_type", "shared"), rejected_paths)
            for tree in raw_workspace.get("extra_trees", [])
        ],
        canvas_min=canvas_min,
        canvas_max=canvas_max,
        canvas_extras={
            key: value for key, value in raw_canvas.items() if key not in {"min", "max"}
        },
        default_focus_prefix=raw_workspace.get("default_focus_prefix", ""),
        infer_focus_prefix="default_focus_prefix" not in raw_workspace,
        workspace_extras={
            key: value
            for key, value in raw_workspace.items()
            if key
            not in {
                "main_tree",
                "extra_trees",
                "focuses",
                "canvas",
                "default_focus_prefix",
            }
        },
        extras={
            key: value for key, value in data.items() if key not in _KNOWN_ROOT_KEYS
        },
    )


def _decode_legacy(data: Mapping[str, Any]) -> EditorWorkspace:
    metadata = TreeMetadata(tree_id=data.get("tree_name", "TAG_focus_tree"))
    return EditorWorkspace(
        focuses=FocusDocument(
            _decode_focus(focus, legacy=True) for focus in data["focuses"]
        ),
        main_tree=TreeDocument(metadata=metadata, decimals_lost=True),
        infer_focus_prefix=True,
        extras={
            key: value
            for key, value in data.items()
            if key not in {"tree_name", "focuses", RECOVERY_KEY}
        },
    )


def _decode_tree(
    data: Mapping[str, Any], default_type: str, rejected_paths: list[str]
) -> TreeDocument:
    metadata_data = data.get("metadata", {})
    if not isinstance(metadata_data, Mapping):
        metadata_data = {}
    metadata_fields = TreeMetadata.__dataclass_fields__
    metadata = TreeMetadata(
        **{key: value for key, value in metadata_data.items() if key in metadata_fields}
    )
    # Older projects keep an extra tree's country block beside its metadata.
    metadata.country_raw = metadata.country_raw or data.get("country_raw") or ""
    known = {
        "metadata",
        "tree_type",
        "file_path",
        "had_wrapper",
        "decimals",
        "focus_ids",
        "country_raw",
        "baseline",
        "baseline_texts",
    }
    raw_file_path = data.get("file_path", "")
    file_path = validate_project_file_path(raw_file_path)
    if raw_file_path and not file_path:
        path_text = str(raw_file_path)
        if path_text not in rejected_paths:
            rejected_paths.append(path_text)
    return TreeDocument(
        metadata=metadata,
        tree_type=data.get("tree_type", default_type),
        decimals_lost=not data.get("decimals"),
        file_path=file_path,
        destination_specified="file_path" in data,
        had_wrapper=bool(data.get("had_wrapper", True)),
        metadata_extras={
            key: value
            for key, value in metadata_data.items()
            if key not in metadata_fields
        },
        extras={key: value for key, value in data.items() if key not in known},
        baseline=Baseline(
            _decode_known(data.get("baseline")),
            _decode_known(data.get("baseline_texts")),
        ),
    )


def _decode_known(data: object) -> list[KnownFile]:
    # Pre-releases of 0.5 had a single file here.
    files = data if isinstance(data, list) else [data]
    return [
        KnownFile(str(file.get("path", "")), str(file.get("packed", "")))
        for file in files
        if isinstance(file, Mapping)
    ]


def validate_project_file_path(
    path: object, base: str | os.PathLike[str] | None = None
) -> str:
    if isinstance(path, os.PathLike):
        path = os.fspath(path)
    if not isinstance(path, str) or not path:
        return ""
    normalized = path.replace("\\", "/")
    if ".." in normalized.split("/"):
        return ""
    if ntpath.splitdrive(path)[0] and not os.path.isabs(path):
        return ""
    if os.path.isabs(path) or ntpath.isabs(path) or normalized.startswith("/"):
        if base is None or not os.path.isabs(path):
            return ""
    if base is None:
        return path
    try:
        return safe_join(base, normalized)
    except OSError, TypeError, ValueError:
        return ""


def project_relative_path(path: object, root: str | None) -> str:
    """Return *path* as a POSIX path relative to *root*, or "" if it can't be saved.

    A safe relative path passes through. An absolute path is kept only when it
    resolves inside *root*, so a saved project never holds a path the decoder
    would reject.
    """
    if isinstance(path, os.PathLike):
        path = os.fspath(path)
    if not isinstance(path, str) or not path:
        return ""
    if validate_project_file_path(path):
        return path.replace("\\", "/")
    if not root:
        return ""
    resolved = validate_project_file_path(path, root)
    if not resolved:
        return ""
    relative = os.path.relpath(resolved, os.path.realpath(root))
    return "" if relative == os.curdir else PurePath(relative).as_posix()


def resolve_project_paths(workspace: EditorWorkspace, mod_root: str | None) -> None:
    """Point the trees of a project at their files in the loaded mod.

    A path stays relative without a mod, and when the mod doesn't have the file. The
    tree is from another one then, which can be loaded next.
    """
    if not mod_root:
        return
    for tree in (workspace.main_tree, *workspace.extra_trees):
        if tree.file_path and not os.path.isabs(tree.file_path):
            path = validate_project_file_path(tree.file_path, mod_root)
            if not os.path.isfile(path):
                continue
            tree.file_path = path
        for file in (*tree.baseline.known, *tree.baseline.known_texts):
            # The first texts can be without a path.
            if file.path and not os.path.isabs(file.path):
                path = validate_project_file_path(file.path, mod_root)
                file.path = path or file.path


def _pair(value: object, default: tuple[int, int]) -> tuple[int, int]:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return int(value[0]), int(value[1])
    return default


__all__ = [
    "PROJECT_FORMAT",
    "PROJECT_VERSION",
    "decode_project",
    "validate_project_file_path",
    "encode_project",
    "project_relative_path",
    "read_project",
    "resolve_project_paths",
    "write_project",
]
