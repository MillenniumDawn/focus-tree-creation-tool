"""Plan and run focus-tree exports without touching Tkinter or app state."""

from __future__ import annotations

import os
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import NamedTuple

from hoi4cm.core.i18n import tr
from hoi4cm.core.logger import get_logger
from hoi4cm.core.paths import convert_newlines, read_file
from hoi4cm.mod import LocDefinition, LocFinder, append_sprite_types
from hoi4cm.mod.workspace_files import WriteEntry
from hoi4cm.models import Baseline, Focus, TreeDocument, TreeTexts
from hoi4cm.script.loc_lines import loc_keys
from hoi4cm.script.syntax import unmatched_brace

from .build import build_focuses
from .codec import CoordinatePolicy, render_coordinates, script_extras
from .export import export_focus_tree, export_main_tree
from .loc import (
    build_loc_yml,
    changed_loc_values,
    focus_loc_keys,
    focus_texts,
    parse_loc_values,
    rewrite_loc_values,
)
from .parse import NO_REWARD_KEY, ParsedFocusTree, parse_focus_tree
from .source_layout import merge_focus_file, merge_focus_file_versions, repeated_id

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
    # The file for texts that the mod doesn't have yet. Without one, none are written.
    loc_path: str | None = None
    # Whether the file with most of the tree's texts comes before ``loc_path``.
    finds_loc_file: bool = False
    loc_language: str = "english"
    mod_root: str | None = None
    extra_tree_idx: int | None = None
    gfx_path: str | None = None
    gfx_entries: tuple[tuple[str, str], ...] = ()
    # The one of the tree. An export doesn't change it.
    baseline: Baseline = field(default_factory=Baseline)


@dataclass(frozen=True)
class ExportResult:
    """The outcome of one export plan in a batch."""

    plan: ExportPlan
    written_paths: tuple[str, ...] = ()
    # The localisation file of the tree, and how many texts changed.
    loc_path: str = ""
    localisation_added: int = 0
    error: Exception | None = None
    # What the baseline of the tree has to become, when there was no error.
    baseline: Baseline = field(default_factory=Baseline)
    # The files that keep something which the tree doesn't have.
    changed_elsewhere: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.error is None


def kept_changes_note(results: Iterable[ExportResult]) -> str:
    """What to add to the message about an export that kept changes of others, or ""."""
    paths = {path: None for result in results for path in result.changed_elsewhere}
    if not paths:
        return ""
    return "\n\n" + tr(
        "export.changes_kept",
        "These files have changed since you opened them. The changes were kept:\n"
        "{files}\nImport again to see them here.",
        files="\n".join(f"  {os.path.basename(path)}" for path in paths),
    )


def localisation_note(result: ExportResult) -> str:
    """What to add to the message about an export that changed texts, or ""."""
    if not result.localisation_added:
        return ""
    return "\n" + tr(
        "export.localisation_added",
        "Localisation: {file}  (texts written: {count})",
        file=os.path.basename(result.loc_path),
        count=result.localisation_added,
    )


def has_other_tree(path: str, tree: TreeDocument) -> bool:
    """Whether the focus file ``path`` has something else in it than ``tree``.

    The file that a tree was read from or written to is its own, also after its ID
    was changed. Any other file has to have a tree with the same ID.
    """
    if tree.baseline.script(path) is not None:
        return False
    text = read_file(path)
    if text is not None and not text.strip():
        return False
    try:
        return parse_focus_tree(text or "", path).tree_id != tree.metadata.tree_id
    except ValueError:
        return True


def make_main_export_plan(
    *,
    label: str,
    focus_path: str,
    loc_path: str,
    focuses: Iterable[Focus],
    tree_info: Mapping[str, object],
    focus_lookup: Mapping[int, Focus],
    focus_name_lookup: Mapping[str, Focus],
    finds_loc_file: bool = False,
    loc_language: str = "english",
    mod_root: str | None = None,
    gfx_path: str | None = None,
    gfx_entries: Iterable[tuple[str, str]] = (),
    baseline: Baseline | None = None,
) -> ExportPlan:
    """Create a main-tree plan after the UI has resolved its destinations."""
    return ExportPlan(
        label=label,
        tree_type="main",
        focus_path=focus_path,
        loc_path=loc_path,
        finds_loc_file=finds_loc_file,
        focuses=tuple(focuses),
        tree_info=dict(tree_info),
        focus_lookup=focus_lookup,
        focus_name_lookup=focus_name_lookup,
        loc_language=loc_language,
        mod_root=mod_root,
        gfx_path=gfx_path,
        gfx_entries=tuple(gfx_entries),
        baseline=baseline or Baseline(),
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
    loc_path: str | None = None,
    loc_language: str = "english",
    mod_root: str | None = None,
    gfx_path: str | None = None,
    gfx_entries: Iterable[tuple[str, str]] = (),
    baseline: Baseline | None = None,
) -> ExportPlan:
    """Create a shared/joint-tree plan after the UI has resolved its destination."""
    return ExportPlan(
        label=label,
        tree_type="extra",
        focus_path=focus_path,
        loc_path=loc_path,
        finds_loc_file=True,
        loc_language=loc_language,
        mod_root=mod_root,
        focuses=tuple(focuses),
        tree_info=dict(tree_info),
        focus_lookup=focus_lookup,
        focus_name_lookup=focus_name_lookup,
        extra_tree_idx=extra_tree_idx,
        gfx_path=gfx_path,
        gfx_entries=tuple(gfx_entries),
        baseline=baseline or Baseline(),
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


# What a focus can refer to in another tree.
_REFERENCE = re.compile(r'\b(?:focus|relative_position_id)\s*=\s*"?([^\s{}="#]+)')


def _forget_decimals(plan: ExportPlan, parsed: ParsedFocusTree) -> None:
    """Read positions with a decimal as the version did that the tree is from: 0, 0.

    Where the tree still has that, it is no edit, and the file keeps its numbers.
    """
    in_tree = {focus.name: focus for focus in plan.focuses}
    policy: CoordinatePolicy = "canvas" if plan.tree_type == "main" else "raw"
    for fields in parsed.focuses_data:
        if "." not in f"{fields.get('x')} {fields.get('y')}":
            continue
        focus = in_tree.get(fields.get("id", ""))
        # One that isn't in the tree can have got another name there.
        if focus is None or render_coordinates(
            focus, plan.focus_name_lookup, policy=policy
        )[:2] == (0, 0):
            fields["x"] = fields["y"] = 0


def _export_script(plan: ExportPlan, source: str, tree_idx: int) -> str:
    parsed = parse_focus_tree(source, plan.focus_path)
    if plan.tree_info.get("decimals_lost"):
        _forget_decimals(plan, parsed)
    # As in the import, focuses of the other trees give a position or a prerequisite.
    own = {focus.id for focus in plan.focuses}
    others = [
        focus
        for name in dict.fromkeys(_REFERENCE.findall(source))
        if (focus := plan.focus_name_lookup.get(name)) and focus.id not in own
    ]
    focuses = build_focuses(
        parsed,
        tree_idx=tree_idx,
        existing_focuses=others,
        id_floor=max(plan.focus_lookup, default=0),
        register_focuses=False,
    )
    # A project from an older version doesn't say which focuses have no reward, so the
    # export of its tree has an empty one for them. That is no edit.
    unknown = {
        focus.name
        for focus in plan.focuses
        if NO_REWARD_KEY not in script_extras(focus)
    }
    for focus in focuses:
        if focus.name in unknown:
            script_extras(focus).pop(NO_REWARD_KEY, None)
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


def _is_same_script(one: str, other: str) -> bool:
    """Whether two exports hold the same.

    Blank lines and indentation don't count, nor where the comments are: the one above
    a deleted focus stays there in the file, but an export has it at the end.
    """
    lines, others = _lines(one), _lines(other)
    if lines == others:
        return True
    script, other_script = (
        [line for line in text if not line.startswith("#")] for text in (lines, others)
    )
    return script == other_script and Counter(lines) == Counter(others)


def _with_edits(
    plan: ExportPlan, source: str, source_export: str | None, out_text: str
) -> str:
    """``source`` with the edits of the plan's tree, which exports to ``out_text``.

    When ``source`` exports to that already, it is left byte for byte as it is (#547).
    Otherwise only the statements that changed are rewritten, or failing that the
    focus blocks that changed, and the rest keeps the file's own layout (#587), as
    long as the result has the same export as the tree. In any other case it is
    ``out_text``.
    """
    if source_export is None:
        return out_text
    if source_export == out_text:
        return source
    for whole in (False, True):
        merged = merge_focus_file(source, source_export, out_text, whole=whole)
        if merged is None:
            break
        exported = _export_of_source(plan, merged)
        if exported is not None and _is_same_script(exported, out_text):
            return merged
    return out_text


class _FocusFile(NamedTuple):
    """What an export makes of the focus file."""

    # None to leave the file as it is.
    text: str | None
    # The file with the edits made here, but without what others changed in it.
    baseline: str
    # The file that the edits were compared with, or "" when there is none yet.
    source: str = ""
    changed_elsewhere: bool = False


def _focus_file(
    plan: ExportPlan,
    out_text: str,
    loaded: str | None,
    read_text: Callable[[str], str | None],
    is_file: Callable[[str], bool],
) -> _FocusFile:
    """Put the edits of the plan's tree, which exports to ``out_text``, into its file.

    ``loaded`` is the file as the app last read or wrote it, or None when that isn't
    known. What others have changed in it since then stays.
    """
    current = ""
    if is_file(plan.focus_path):
        current = _read_existing(plan.focus_path, read_text, "focus")
    if not current or current.isspace():
        return _FocusFile(out_text, out_text)
    source = current if loaded is None or _is_same_text(loaded, current) else loaded
    source_export = _export_of_source(plan, source)
    if source_export is None and (focus_id := repeated_id(source)):
        raise ValueError(
            f"The file has two different focuses with the ID {focus_id}, and their "
            "script was mixed up when it was opened. Give one of them another ID in a "
            "text editor, and import the tree again."
        )
    edited = _with_edits(plan, source, source_export, out_text)
    if edited == source:
        return _FocusFile(None, source, source, changed_elsewhere=source is not current)
    if line := unmatched_brace(current):
        # An export has even braces again, but in the wrong place.
        raise ValueError(
            "The file has an unmatched brace or quote, so your edits can't be put into "
            f"it. Correct this line in a text editor and export again:\n{line}\n"
            "To write the whole tree from here instead, delete the file and export "
            "again."
        )
    if source is current:
        return _FocusFile(edited, edited, source)
    if edited == out_text and source_export is not None:
        # The edits didn't fit the layout of the file, so compare two exports.
        merged = merge_focus_file_versions(current, source_export, out_text)
    else:
        merged = merge_focus_file_versions(current, source, edited)
    if merged is None:
        raise ValueError(
            "The file has changed since you opened the tree, and your edits can't be "
            "combined with that. Check it for a focus ID that is missing or there "
            "twice. To write the whole tree from here instead, delete the file and "
            "export again."
        )
    return _FocusFile(
        None if _is_same_text(merged, current) else merged,
        edited,
        source,
        changed_elsewhere=not _is_same_text(merged, edited),
    )


def _is_same_text(one: str, other: str) -> bool:
    return convert_newlines(one, "\n") == convert_newlines(other, "\n")


def _read_existing(path: str, read_text: Callable[[str], str | None], kind: str) -> str:
    """The text of a file that exists. ``kind`` is for the message when it fails."""
    try:
        text = read_text(path)
    except OSError as error:
        raise OSError(f"Could not read existing {kind} file {path}: {error}") from error
    if text is None:
        raise OSError(f"Could not read existing {kind} file: {path}")
    return text


# By the folder of the mod and the language, then by the key.
_FoundTexts = Mapping[tuple[str | None, str], Mapping[str, LocDefinition]]


def _find_texts(plans: Iterable[ExportPlan]) -> _FoundTexts:
    """Where the mod has the texts of the trees that look for their localisation file.

    For all of them at once, because each search goes through all of the localisation.
    """
    wanted: dict[tuple[str | None, str], set[str]] = {}
    for plan in plans:
        if plan.finds_loc_file:
            keys = wanted.setdefault((plan.mod_root, plan.loc_language), set())
            keys |= focus_loc_keys(plan.focuses)
    return {
        (mod_root, language): LocFinder().find(mod_root, keys, language=language)
        for (mod_root, language), keys in wanted.items()
    }


class _LocFiles(NamedTuple):
    """What an export makes of the localisation files."""

    # The one of the tree.
    path: str
    writes: list[WriteEntry]
    # How many keys change.
    changed: int
    changed_elsewhere: set[str]
    # What ``Baseline.texts`` has to return for the mod after the export.
    texts: TreeTexts


_ID = re.compile(r'\bid\s*=\s*"?([^\s{}="#]+)')


def _keys_in(script: str, plan: ExportPlan) -> set[str]:
    """The keys of the plan's focuses that a focus file already has."""
    names = set(_ID.findall(script))
    return focus_loc_keys(focus for focus in plan.focuses if focus.name in names)


def _is_same_path(one: str, other: str) -> bool:
    return os.path.normcase(os.path.normpath(one)) == os.path.normcase(
        os.path.normpath(other)
    )


def _place(plan: ExportPlan) -> str:
    """What the localisation of an export belongs to, for the baseline."""
    return plan.mod_root or plan.loc_path or ""


def _loc_files(
    plan: ExportPlan,
    loc_path: str,
    source: str,
    found_texts: _FoundTexts,
    read_text: Callable[[str], str | None],
    is_file: Callable[[str], bool],
) -> _LocFiles:
    """Put the names and descriptions of the plan's focuses into the localisation.

    Text that another file of the mod defines is not repeated in the tree's own
    file, ``loc_path``. When it was edited, that other file is updated. A text that is
    still the one that the app last read or wrote wasn't edited, and is left alone.
    ``source`` is the focus file before the edits.
    """
    read = plan.baseline.read_texts()
    language = next(iter(read), plan.loc_language)
    translated = language != plan.loc_language
    known = plan.baseline.texts(_place(plan))
    written = known.get(plan.loc_language)
    if written is None:
        # The first export to a copy writes all texts: its mod can have older ones.
        is_copy = plan.baseline.script(plan.focus_path) is None
        written = {} if translated or is_copy else read.get(language, {})
    found = found_texts.get((plan.mod_root, plan.loc_language), {})
    keys = focus_loc_keys(plan.focuses)
    old_keys = _keys_in(source, plan)
    if plan.finds_loc_file:
        files = Counter(found[key].path for key in sorted(old_keys & found.keys()))
        for path, _count in files.most_common(1):
            loc_path = path
    existing = None
    if is_file(loc_path):
        existing = _read_existing(loc_path, read_text, "localisation")
    missing = keys - loc_keys(existing or "")
    if plan.finds_loc_file:
        # The game shows the text of the file that was found, also when the one of the
        # tree has the key as well.
        elsewhere = {
            key: found[key]
            for key in keys & found.keys()
            if key in missing or not _is_same_path(found[key].path, loc_path)
        }
    else:
        elsewhere = LocFinder().find(
            plan.mod_root, missing, language=plan.loc_language, exclude=loc_path
        )
    texts = focus_texts(plan.focuses)
    originals = plan.baseline.texts_in(language) if translated else []
    unedited = {
        key
        for key, text in texts.items()
        if any(record.get(key) == text for record in (written, *originals))
    }
    if existing is None or translated:
        # The tree's own file is gone, or the texts are in another language than the
        # files. Add those that no file has, and leave the translated ones alone.
        unedited &= (keys - missing) | elsewhere.keys()
    if plan.tree_type != "main":
        # A focus that came without a text can have one in the base game.
        if plan.baseline.known:
            first_script = plan.baseline.script(plan.baseline.known[0].path)
            old_keys |= _keys_in(first_script or "", plan)
        unedited |= old_keys - texts.keys()
    new_text, added = build_loc_yml(
        existing,
        plan.focuses,
        str(plan.tree_info["country_tag" if plan.tree_type == "main" else "tree_id"]),
        language=plan.loc_language,
        defined_elsewhere=elsewhere,
        unedited=unedited | elsewhere.keys(),
    )
    writes: list[WriteEntry] = []
    if new_text is not None:
        writes.append((loc_path, new_text, "utf-8-sig"))
    defined = {key: definition.value for key, definition in elsewhere.items()}
    changed = changed_loc_values(plan.focuses, parse_loc_values(existing) | defined)
    edits = {
        key: value
        for key, value in changed.items()
        if key in elsewhere and key not in unedited
    }
    by_path: dict[str, dict[str, str]] = {}
    for key, value in edits.items():
        by_path.setdefault(elsewhere[key].path, {})[key] = value
    for path, values in by_path.items():
        text = _read_existing(path, read_text, "localisation")
        writes.append((path, rewrite_loc_values(text, values), "utf-8-sig"))
    changed_elsewhere = {
        elsewhere[key].path if key in elsewhere else loc_path
        for key in unedited & changed.keys()
        if texts[key] == written.get(key)
    }
    if translated:
        # Of the others, only the text in the language of the tree is known.
        texts = {key: text for key, text in texts.items() if key not in unedited}
    return _LocFiles(
        loc_path,
        writes,
        added + len(edits),
        changed_elsewhere,
        {**known, plan.loc_language: {**written, **texts}},
    )


class RenderedExport(NamedTuple):
    """The files to write for a plan, as one group, and what an ExportResult needs."""

    writes: tuple[WriteEntry, ...]
    localisation_added: int
    baseline: Baseline
    changed_elsewhere: tuple[str, ...]
    loc_path: str


def render_export_plan(
    plan: ExportPlan,
    *,
    read_text: Callable[[str], str | None] = read_file,
    is_file: Callable[[str], bool] = os.path.isfile,
    found_texts: _FoundTexts | None = None,
) -> RenderedExport:
    """Render a plan into the atomic write group it needs.

    ``found_texts`` is what :func:`_find_texts` returned for this plan and others.
    """
    export = export_main_tree if plan.tree_type == "main" else export_focus_tree
    out_text = export(
        plan.focuses,
        plan.tree_info,
        focus_lookup=plan.focus_lookup,
        focus_name_lookup=plan.focus_name_lookup,
    )
    loaded = plan.baseline.script(plan.focus_path)
    script = _focus_file(plan, out_text, loaded, read_text, is_file)
    writes: list[WriteEntry] = []
    if script.text is not None:
        writes.append((plan.focus_path, script.text, "utf-8"))
    changed_elsewhere = [plan.focus_path] if script.changed_elsewhere else []
    loc_path = ""
    added_count = 0
    texts: TreeTexts = {}
    if plan.loc_path is not None:
        found_texts = _find_texts([plan]) if found_texts is None else found_texts
        loc = _loc_files(
            plan, plan.loc_path, script.source, found_texts, read_text, is_file
        )
        loc_path = loc.path
        writes += loc.writes
        added_count = loc.changed
        changed_elsewhere += sorted(loc.changed_elsewhere)
        texts = loc.texts

    if plan.gfx_path is not None and plan.gfx_entries:
        existing_gfx = None
        if is_file(plan.gfx_path):
            existing_gfx = _read_existing(plan.gfx_path, read_text, "GFX")
        new_gfx, gfx_added = append_sprite_types(existing_gfx, plan.gfx_entries)
        if gfx_added:
            writes.append((plan.gfx_path, new_gfx, "utf-8"))
    return RenderedExport(
        tuple(writes),
        added_count,
        Baseline.of(plan.focus_path, script.baseline, texts, place=_place(plan)),
        tuple(changed_elsewhere),
        loc_path,
    )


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
    found_texts = _find_texts(queued)
    results = []
    for index, plan in enumerate(queued, start=1):
        if progress is not None:
            progress(index, total, plan.label)
        try:
            export = render_export_plan(
                plan, read_text=read_text, is_file=is_file, found_texts=found_texts
            )
            write_texts(export.writes)
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            _log.error("export failed for %s: %s", plan.label, error, exc_info=True)
            results.append(ExportResult(plan=plan, error=error))
        else:
            results.append(
                ExportResult(
                    plan=plan,
                    written_paths=tuple(
                        str(path) for path, _text, _encoding in export.writes
                    ),
                    loc_path=export.loc_path,
                    localisation_added=export.localisation_added,
                    baseline=export.baseline,
                    changed_elsewhere=export.changed_elsewhere,
                )
            )
    return results


__all__ = [
    "ExportPlan",
    "ExportResult",
    "execute_export_plans",
    "has_other_tree",
    "kept_changes_note",
    "localisation_note",
    "make_extra_export_plan",
    "make_main_export_plan",
    "render_export_plan",
]
