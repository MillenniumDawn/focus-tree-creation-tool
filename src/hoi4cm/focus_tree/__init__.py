"""Focus-tree loading: parse script text, build focuses, serialize back.

The flow is parse_focus_tree (text -> ParsedFocusTree) -> build_focuses
(-> Focus objects) -> export_focus_tree (Focus objects -> script text).
"""

from .batch_load import batch_load_trees, make_cancel_handle, unmatched_brace_note
from .build import BuildContext, build_focuses, build_tree_document
from .codec import apply_focus_code, render_focus_block, render_focus_body
from .drawio import (
    EmptyDrawioGraphError,
    build_drawio_focuses,
    drawio_to_focus_data,
    parse_drawio_graph,
)
from .export import export_focus_tree, export_main_tree
from .export_plan import (
    ExportPlan,
    ExportResult,
    execute_export_plans,
    has_other_tree,
    kept_changes_note,
    localisation_note,
    make_extra_export_plan,
    make_main_export_plan,
    render_export_plan,
)
from .identifiers import checked_focus_names, focus_identifier
from .loc import (
    LOC_LANGUAGE_NAMES,
    LocTarget,
    build_loc_yml,
    focus_loc_keys,
    focus_texts,
    hydrate_focus_localization,
    loc_file_language,
    parse_loc_values,
)
from .operations import (
    build_focus_name_lookup,
    group_focuses_by_tree,
    prefix_rename_problem,
)
from .parse import (
    EmptyFocusTreeError,
    FocusTreeParseCancelled,
    ParsedFocusTree,
    parse_focus_tree,
)
from .validate import (
    Issue,
    Severity,
    ValidationSnapshot,
    capture_validation_snapshot,
    collect_loc_keys_from_file,
    collect_loc_keys_from_text,
    validate_document,
    worst_severity_per_focus,
)

__all__ = [
    "batch_load_trees",
    "has_other_tree",
    "kept_changes_note",
    "localisation_note",
    "make_cancel_handle",
    "parse_focus_tree",
    "ParsedFocusTree",
    "EmptyFocusTreeError",
    "FocusTreeParseCancelled",
    "BuildContext",
    "apply_focus_code",
    "build_focuses",
    "build_tree_document",
    "build_focus_name_lookup",
    "prefix_rename_problem",
    "export_focus_tree",
    "export_main_tree",
    "ExportPlan",
    "ExportResult",
    "execute_export_plans",
    "make_extra_export_plan",
    "make_main_export_plan",
    "render_export_plan",
    "group_focuses_by_tree",
    "render_focus_block",
    "render_focus_body",
    "unmatched_brace_note",
    "build_loc_yml",
    "focus_loc_keys",
    "focus_texts",
    "checked_focus_names",
    "focus_identifier",
    "hydrate_focus_localization",
    "loc_file_language",
    "parse_loc_values",
    "LOC_LANGUAGE_NAMES",
    "LocTarget",
    "EmptyDrawioGraphError",
    "parse_drawio_graph",
    "drawio_to_focus_data",
    "build_drawio_focuses",
    "Issue",
    "Severity",
    "ValidationSnapshot",
    "capture_validation_snapshot",
    "collect_loc_keys_from_file",
    "collect_loc_keys_from_text",
    "validate_document",
    "worst_severity_per_focus",
]
