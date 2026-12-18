"""Plan and run focus-tree exports without touching Tkinter or app state."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from hoi4cm.core.logger import get_logger
from hoi4cm.core.paths import read_file
from hoi4cm.mod import append_sprite_types
from hoi4cm.mod.workspace_files import WriteEntry
from hoi4cm.models import Focus

from .build import build_focuses
from .export import export_focus_tree, export_main_tree
from .loc import build_loc_yml
from .parse import parse_focus_tree

_log = get_logger("export_plan")

WriteTexts = Callable[[Iterable[WriteEntry]], None]
ProgressCallback = Callable[[int, int, str], None]


@dataclass(frozen=True)
class ExportPlan:
    """Everything needed to render and write one focus tree."""

    label: str
    tree_type: str
    focus_path: str
    focuses: tuple[Focus, ...]
    tree_info: Mapping[str, object]
    focus_lookup: Mapping[int, Focus]
    focus_name_lookup: Mapping[str, Focus]
    loc_path: str | None = None
    loc_language: str = "english"
    extra_tree_idx: int | None = None
    gfx_path: str | None = None
    gfx_entries: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ExportResult:
    """The outcome of one export plan in a batch."""

    plan: ExportPlan
    written_paths: tuple[str, ...] = ()
    localisation_added: int = 0
    error: Exception | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def make_main_export_plan(
    *,
    label: str,
    focus_path: str,
    loc_path: str,
    focuses: Iterable[Focus],
    tree_info: Mapping[str, object],
    focus_lookup: Mapping[int, Focus],
    focus_name_lookup: Mapping[str, Focus],
    loc_language: str = "english",
    gfx_path: str | None = None,
    gfx_entries: Iterable[tuple[str, str]] = (),
) -> ExportPlan:
    """Create a main-tree plan after the UI has resolved its destinations."""
    return ExportPlan(
        label=label,
        tree_type="main",
        focus_path=focus_path,
        loc_path=loc_path,
        focuses=tuple(focuses),
        tree_info=dict(tree_info),
        focus_lookup=focus_lookup,
        focus_name_lookup=focus_name_lookup,
        loc_language=loc_language,
        gfx_path=gfx_path,
        gfx_entries=tuple(gfx_entries),
    )


def make_extra_export_plan(
    *,
    label: str,
    focus_path: str,
    focuses: Iterable[Focus],
    tree_info: Mapping[str, object],
    focus_lookup: Mapping[int, Focus],
    focus_name_lookup: Mapping[str, Focus],
    extra_tree_idx: int,
    gfx_path: str | None = None,
    gfx_entries: Iterable[tuple[str, str]] = (),
) -> ExportPlan:
    """Create a shared/joint-tree plan after the UI has resolved its destination."""
    return ExportPlan(
        label=label,
        tree_type="extra",
        focus_path=focus_path,
        focuses=tuple(focuses),
        tree_info=dict(tree_info),
        focus_lookup=focus_lookup,
        focus_name_lookup=focus_name_lookup,
        extra_tree_idx=extra_tree_idx,
        gfx_path=gfx_path,
        gfx_entries=tuple(gfx_entries),
    )


def _source_exports_the_same(
    plan: ExportPlan,
    out_text: str,
    read_text: Callable[[str], str | None],
    is_file: Callable[[str], bool],
) -> bool:
    """Whether the file on disk already holds the tree being exported (#547).

    The file is parsed and exported the same way as the tree. When both give
    the same text, the tree has no change the file lacks, so the file is left
    byte for byte as it is rather than rewritten in the tool's own layout. Any
    difference, or a file that cannot be read or parsed, means export as usual.
    """
    tree_idx = 0 if plan.tree_type == "main" else plan.extra_tree_idx
    if tree_idx is None or not is_file(plan.focus_path):
        return False
    try:
        source = read_text(plan.focus_path)
        if source is None:
            return False
        parsed = parse_focus_tree(source, plan.focus_path)
        focuses = build_focuses(parsed, tree_idx=tree_idx)
    except (OSError, ValueError, RecursionError) as error:
        _log.debug("could not compare with %s: %s", plan.focus_path, error)
        return False
    info = {
        **plan.tree_info,
        "tree_id": parsed.tree_id,
        "cfp_x": parsed.cfp_x,
        "cfp_y": parsed.cfp_y,
        "country_raw": parsed.country_raw,
        "tree_extras": parsed.tree_extras,
        "shared_focuses": parsed.shared_refs,
        "joint_focuses": parsed.joint_refs,
        "had_wrapper": parsed.had_wrapper,
    }
    lookup = {**plan.focus_lookup}
    for focus in plan.focuses:
        lookup.pop(focus.id, None)
    lookup.update((focus.id, focus) for focus in focuses)
    names = {**plan.focus_name_lookup}
    names.update((focus.name, focus) for focus in focuses)
    export = export_main_tree if plan.tree_type == "main" else export_focus_tree
    return export(focuses, info, focus_lookup=lookup, focus_name_lookup=names) == (
        out_text
    )


def render_export_plan(
    plan: ExportPlan,
    *,
    read_text: Callable[[str], str | None] = read_file,
    is_file: Callable[[str], bool] = os.path.isfile,
) -> tuple[tuple[WriteEntry, ...], int]:
    """Render a plan into the atomic write group it needs."""
    if plan.tree_type == "main":
        out_text = export_main_tree(
            plan.focuses,
            plan.tree_info,
            focus_lookup=plan.focus_lookup,
            focus_name_lookup=plan.focus_name_lookup,
        )
        if plan.loc_path is not None and is_file(plan.loc_path):
            try:
                existing_loc_text = read_text(plan.loc_path)
            except OSError as error:
                raise OSError(
                    f"Could not read existing localisation file "
                    f"{plan.loc_path}: {error}"
                ) from error
            if existing_loc_text is None:
                raise OSError(
                    f"Could not read existing localisation file: {plan.loc_path}"
                )
            new_loc_text, added_count = build_loc_yml(
                existing_loc_text,
                plan.focuses,
                str(plan.tree_info["country_tag"]),
                language=plan.loc_language,
            )
        else:
            new_loc_text, added_count = build_loc_yml(
                None,
                plan.focuses,
                str(plan.tree_info["country_tag"]),
                language=plan.loc_language,
            )
        writes = [(plan.focus_path, out_text, "utf-8")]
        if _source_exports_the_same(plan, out_text, read_text, is_file):
            writes.clear()
        if new_loc_text is not None and plan.loc_path is not None:
            writes.append((plan.loc_path, new_loc_text, "utf-8-sig"))
    else:
        out_text = export_focus_tree(
            plan.focuses,
            plan.tree_info,
            focus_lookup=plan.focus_lookup,
            focus_name_lookup=plan.focus_name_lookup,
        )
        writes = [(plan.focus_path, out_text, "utf-8")]
        if _source_exports_the_same(plan, out_text, read_text, is_file):
            writes.clear()
        added_count = 0

    if plan.gfx_path is not None and plan.gfx_entries:
        existing_gfx = None
        if is_file(plan.gfx_path):
            try:
                existing_gfx = read_text(plan.gfx_path)
            except OSError as error:
                raise OSError(
                    f"Could not read existing GFX file {plan.gfx_path}: {error}"
                ) from error
            if existing_gfx is None:
                raise OSError(f"Could not read existing GFX file: {plan.gfx_path}")
        new_gfx, gfx_added = append_sprite_types(existing_gfx, plan.gfx_entries)
        if gfx_added:
            writes.append((plan.gfx_path, new_gfx, "utf-8"))
    return tuple(writes), added_count


def execute_export_plans(
    plans: Iterable[ExportPlan],
    write_texts: WriteTexts,
    *,
    progress: ProgressCallback | None = None,
    read_text: Callable[[str], str | None] = read_file,
    is_file: Callable[[str], bool] = os.path.isfile,
) -> list[ExportResult]:
    """Render and write each plan, continuing after individual failures."""
    queued = tuple(plans)
    total = len(queued)
    results = []
    for index, plan in enumerate(queued, start=1):
        if progress is not None:
            progress(index, total, plan.label)
        try:
            writes, added_count = render_export_plan(
                plan, read_text=read_text, is_file=is_file
            )
            write_texts(writes)
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            _log.error("export failed for %s: %s", plan.label, error, exc_info=True)
            results.append(ExportResult(plan=plan, error=error))
        else:
            results.append(
                ExportResult(
                    plan=plan,
                    written_paths=tuple(str(path) for path, _text, _encoding in writes),
                    localisation_added=added_count,
                )
            )
    return results


__all__ = [
    "ExportPlan",
    "ExportResult",
    "execute_export_plans",
    "make_extra_export_plan",
    "make_main_export_plan",
    "render_export_plan",
]
