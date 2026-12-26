"""Plan and run focus-tree exports without touching Tkinter or app state."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from hoi4cm.core.logger import get_logger
from hoi4cm.core.paths import read_file
from hoi4cm.mod import LocFinder, append_sprite_types
from hoi4cm.mod.workspace_files import WriteEntry
from hoi4cm.models import Focus
from hoi4cm.script.loc_lines import loc_keys

from .build import build_focuses
from .export import export_focus_tree, export_main_tree
from .loc import (
    build_loc_yml,
    changed_loc_values,
    focus_loc_keys,
    rewrite_loc_values,
)
from .parse import parse_focus_tree
from .source_layout import splice_changed_focuses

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
    mod_root: str | None = None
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
    mod_root: str | None = None,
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
        mod_root=mod_root,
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


def _export_of_source(plan: ExportPlan, source: str) -> str | None:
    """The tool's export of ``source`` in place of the plan's tree, or None.

    ``source`` is parsed and exported the same way as the tree, so its text
    can be compared with the plan's export. A file that cannot be parsed or
    exported gives None.
    """
    tree_idx = 0 if plan.tree_type == "main" else plan.extra_tree_idx
    if tree_idx is None:
        return None
    try:
        return _export_script(plan, source, tree_idx)
    except (OSError, ValueError, RecursionError) as error:
        _log.debug("could not compare with %s: %s", plan.focus_path, error)
        return None


def _export_script(plan: ExportPlan, source: str, tree_idx: int) -> str:
    parsed = parse_focus_tree(source, plan.focus_path)
    focuses = build_focuses(parsed, tree_idx=tree_idx)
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
    return export(focuses, info, focus_lookup=lookup, focus_name_lookup=names)


def _lines(text: str) -> list[str]:
    """The lines of ``text`` that aren't blank, without their indentation."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def _focus_file_text(
    plan: ExportPlan,
    out_text: str,
    read_text: Callable[[str], str | None],
    is_file: Callable[[str], bool],
) -> str | None:
    """The text to write for the plan's focus file, or None to leave it as is.

    When the file on disk already exports to ``out_text``, it is left byte for
    byte as it is (#547). Otherwise only the statements that changed are
    rewritten, or failing that the focus blocks that changed, and the rest keeps
    the file's own layout (#587), as long as the result exports to ``out_text``
    again, apart from blank lines and indentation. In any other case ``out_text`` is
    written whole.
    """
    if not is_file(plan.focus_path):
        return out_text
    try:
        source = read_text(plan.focus_path)
    except OSError as error:
        _log.debug("could not read %s: %s", plan.focus_path, error)
        return out_text
    if source is None:
        return out_text
    source_export = _export_of_source(plan, source)
    if source_export is None:
        return out_text
    if source_export == out_text:
        return None
    for merge in (True, False):
        spliced = splice_changed_focuses(source, source_export, out_text, merge=merge)
        if spliced is None:
            break
        exported = _export_of_source(plan, spliced)
        if exported is not None and _lines(exported) == _lines(out_text):
            return spliced
    return out_text


def _read_loc(path: str, read_text: Callable[[str], str | None]) -> str:
    try:
        text = read_text(path)
    except OSError as error:
        raise OSError(
            f"Could not read existing localisation file {path}: {error}"
        ) from error
    if text is None:
        raise OSError(f"Could not read existing localisation file: {path}")
    return text


def _loc_writes(
    plan: ExportPlan,
    read_text: Callable[[str], str | None],
    is_file: Callable[[str], bool],
) -> tuple[list[WriteEntry], int]:
    """The localisation files to write, and how many keys change.

    Text that another file of the mod defines is not repeated in the tree's own
    file. When it was edited, that other file is updated.
    """
    if plan.loc_path is None:
        return [], 0
    existing = _read_loc(plan.loc_path, read_text) if is_file(plan.loc_path) else None
    missing = focus_loc_keys(plan.focuses) - loc_keys(existing or "")
    elsewhere = LocFinder().find(
        plan.mod_root, missing, language=plan.loc_language, exclude=plan.loc_path
    )
    new_text, changed = build_loc_yml(
        existing,
        plan.focuses,
        str(plan.tree_info["country_tag"]),
        language=plan.loc_language,
        defined_elsewhere=elsewhere,
    )
    writes: list[WriteEntry] = []
    if new_text is not None:
        writes.append((plan.loc_path, new_text, "utf-8-sig"))
    edits = changed_loc_values(
        plan.focuses, {key: found.value for key, found in elsewhere.items()}
    )
    by_path: dict[str, dict[str, str]] = {}
    for key, value in edits.items():
        by_path.setdefault(elsewhere[key].path, {})[key] = value
    for path, values in by_path.items():
        text = rewrite_loc_values(_read_loc(path, read_text), values)
        writes.append((path, text, "utf-8-sig"))
    return writes, changed + len(edits)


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
        loc_writes, added_count = _loc_writes(plan, read_text, is_file)
        focus_text = _focus_file_text(plan, out_text, read_text, is_file)
        writes: list[WriteEntry] = []
        if focus_text is not None:
            writes.append((plan.focus_path, focus_text, "utf-8"))
        writes.extend(loc_writes)
    else:
        out_text = export_focus_tree(
            plan.focuses,
            plan.tree_info,
            focus_lookup=plan.focus_lookup,
            focus_name_lookup=plan.focus_name_lookup,
        )
        focus_text = _focus_file_text(plan, out_text, read_text, is_file)
        writes = [] if focus_text is None else [(plan.focus_path, focus_text, "utf-8")]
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
