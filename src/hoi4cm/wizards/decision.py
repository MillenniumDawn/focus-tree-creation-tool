# ruff: noqa: E501, F821, UP031, E741, B007, B008, B023, S311
# This file was extracted from hoi4_content_maker.py. The wizard body
# retains the original monolith's style (long lines, ambiguous names,
# percent-format strings, nested helpers referenced before def). Tightening
# any of this is a separate refactor.

"""Decision / Decision Category builder wizard."""

import copy
import json
import os
import re
import tkinter as tk
import traceback
import uuid
from functools import partial
from tkinter import filedialog, messagebox

from hoi4cm.core import (
    autosave_path,
    convert_newlines,
    newline_style,
    parse_loc_values,
    read_file_with_encoding,
    sanitize_component,
    tr,
)
from hoi4cm.core.image import PIL_OK, PILImage, PILImageTk
from hoi4cm.core.logger import get_logger
from hoi4cm.mod import WorkspaceFiles, glob_script_paths, read_import_localisation
from hoi4cm.script import merge_defined_text
from hoi4cm.script.merge import merge_statements
from hoi4cm.script.syntax import (
    emit_scalar,
    extract_named_block,
    find_blocks,
    parse_script,
    tokenize,
)
from hoi4cm.ui import (
    open_gfx_placement_editor,
    open_universal_gfx_browser,
    report_error,
    report_write_failure,
    run_bg,
    theme,
)
from hoi4cm.ui.block_list import Block, VirtualBlockList
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.widgets import grab_when_visible
from hoi4cm.wizards import _generators
from hoi4cm.wizards._graphics import find_catalog_image
from hoi4cm.wizards._image_loader import TkImageLoader
from hoi4cm.wizards._layout import WizardLayout, button, on_text_change
from hoi4cm.wizards._saves import save_decisions
from hoi4cm.wizards._shared import (
    format_save_summary,
    make_scrolled_listbox,
    open_effect_picker,
    open_trigger_picker,
    pack_action_footer,
)


def _loc_text(text):
    """Localisation text as the preview shows it, with real line breaks."""
    text = text.replace("\\n", "\n").replace("\\\\n", "\n")
    return text.rstrip("\\").strip()


class RecordRows:
    """The record list rows that exist now, by record uid.

    The list builds and destroys rows as it scrolls, so each row leaves this
    registry when its widget is destroyed.
    """

    def __init__(self) -> None:
        self.live: dict[str, tuple[tk.Frame, tk.Frame, tk.Frame]] = {}

    def add(self, uid: str, row: tk.Frame, bar: tk.Frame, body: tk.Frame) -> None:
        widgets = (row, bar, body)
        self.live[uid] = widgets

        def forget(_event) -> None:
            # A newer row may already stand for the same record.
            if self.live.get(uid) is widgets:
                del self.live[uid]

        row.bind("<Destroy>", forget)

    def highlight(self, selected_uid: object) -> None:
        """Recolor the rows without rebuilding them."""
        for uid, (row, bar, body) in self.live.items():
            background = theme.FC_SEL if uid == selected_uid else theme.BG_PANEL
            row.config(bg=background)
            body.config(bg=background)
            bar.config(bg=theme.GOLD if uid == selected_uid else background)


def filter_record_list(cats, decs_for, query):
    """Categories to list with their decisions, narrowed by a search query.

    A category that matches keeps all its decisions. Otherwise it shows only
    the ones that match, and disappears when none do.
    """
    query = query.strip().lower()

    def matches(record, id_key):
        return (
            query in record[id_key].lower()
            or query in (record["loc_name"] or "").lower()
        )

    listed = []
    for cat in cats:
        decs = decs_for(cat["uid"])
        if query and not matches(cat, "cat_id"):
            decs = [dec for dec in decs if matches(dec, "dec_id")]
            if not decs:
                continue
        listed.append((cat, decs))
    return listed


def loc_text_height(text, wraplength):
    """Lines the preview reserves for a localisation string, from 2 to 12."""
    text = _loc_text(text)
    lines = text.count("\n") + len(text) // max(1, wraplength // 7 * 6)
    return min(max(2, lines), 12)


def _decision_icon_key(dec):
    key = dec.get("icon", "").strip()
    return key if not key or key.startswith("GFX_") else "GFX_decision_" + key


def _decision_pp_cost(dec):
    """The political power cost to show, or an empty string."""
    return dec.get("cost", "").strip() if dec["cost_type"] == "pp" else ""


def _decision_has_tags(dec):
    """Whether the record list shows a tag line under the decision's name."""
    return bool(dec["targeted"] != "none" or _decision_pp_cost(dec) or dec["chain"])


def _preview_decision_name(dec):
    prefix = "↗ " if dec.get("targeted", "none") != "none" else ""
    return prefix + (dec["loc_name"] or dec["dec_id"])


def _preview_category_text(cat):
    """Name, picture key and description of a category's preview header."""
    return (
        cat["loc_name"] or cat["cat_id"],
        cat.get("picture", "").strip(),
        cat.get("loc_desc", "").strip(),
    )


def _decision_targets(value):
    """Space-joined script tokens for a decision's parsed ``targets`` value.

    ``parse_script`` returns a brace block as ``{"_values": [...]}`` and a
    bare scalar as its token, so both forms keep their source order and text;
    ``emit_scalar`` keeps quotes on any token that is not a bare word.
    """
    if isinstance(value, dict):
        value = value.get("_values")
    if isinstance(value, str):
        value = [value]
    return " ".join(
        emit_scalar(item) for item in value or [] if isinstance(item, str) and item
    )


def _decision_targeting(fields):
    """Targeting values from a decision's parsed top-level assignments.

    ``fields`` is ``parse_script``'s mapping, so comments and nested blocks
    never reach here. Absent keys keep the record defaults.
    """
    targeting = {"targets": _decision_targets(fields.get("targets"))}
    for key in ("on_map_mode", "target_array"):
        value = fields.get(key)
        if isinstance(value, str) and value:
            targeting[key] = emit_scalar(value)
    scope = fields.get("state_target")
    if isinstance(scope, str) and scope not in ("", "yes"):
        targeting["state_target_scope"] = emit_scalar(scope)
    return targeting


# A HOI4 text icon: £pol_power, £treasury|2, £map|$FRAME$ or £crypto£ (#578).
TEXT_ICON = re.compile(r"£[A-Za-z0-9_]+(?:\|(?:\d+|\$\w+\$))?£?")


def strip_text_icons(text: str) -> str:
    """Drop text icons, and the space before each, for plain display."""
    return re.sub(r"\s*" + TEXT_ICON.pattern, "", text)


def import_decision_record(dec_name, dec_inner, cat_uid, loc, raw=""):
    """Parse one imported decision using the same path as the wizard dialog.

    ``raw`` is the whole ``name = { ... }`` block. Rendering the record keeps
    that text and changes only what was edited.
    """

    # Top-level keys only: a nested block or a comment can hold the same names,
    # such as the ``modifier`` inside ``ai_will_do``.
    fields = parse_script(dec_inner)
    blocks: dict[str, str] = {}
    for name, inner, _ in find_blocks(dec_inner):
        blocks.setdefault(name, inner.strip())

    def _value(key):
        value = fields.get(key)
        if isinstance(value, list):
            value = next((item for item in value if isinstance(item, str)), None)
        return value.strip() if isinstance(value, str) else None

    d = new_decision_record(cat_uid)
    # New-record defaults must not leak into a file that omits these fields.
    d.update(cost="", ai_will_do="")
    d["dec_id"] = dec_name
    d["loc_name"] = loc.get(dec_name, dec_name)
    d["loc_desc"] = loc.get(dec_name + "_desc", "")

    # ── scalar fields ──
    for dkey, hkey in {
        "cost": "cost",
        "days_remove": "days_remove",
        "days_re_enable": "days_re_enable",
        "priority": "priority",
        "icon": "icon",
        "war_complete_tag": "war_with_on_complete",
        "war_remove_tag": "war_with_on_remove",
        "war_with_on_timeout": "war_with_on_timeout",
    }.items():
        if v := _value(hkey):
            d[dkey] = v

    # ── boolean flags ──
    d["fire_only_once"] = fields.get("fire_only_once") == "yes"
    if _value("fixed_random_seed") not in (None, "yes"):
        d["fixed_random_seed"] = False
    if fields.get("is_mission") == "yes" or any(
        key in fields
        for key in (
            "days_mission_timeout",
            "selectable_mission",
            "is_good",
            "activation",
            "timeout_effect",
        )
    ):
        d["is_mission"] = True
    if isinstance(fields.get("days_mission_timeout"), str):
        d["mission_timeout"] = fields["days_mission_timeout"]
    elif d["is_mission"]:
        # Keep a missing timeout missing; a later mission toggle keeps the default.
        d["mission_timeout"] = ""
    # An omitted selectable_mission is false for imported missions in HOI4.
    # Ordinary decisions retain the wizard default if converted later.
    if d["is_mission"]:
        d["selectable_mission"] = fields.get("selectable_mission") == "yes"
    if fields.get("is_good") in ("yes", "no"):
        d["is_good"] = fields["is_good"] == "yes"
    if _value("cancel_if_not_visible") == "yes":
        d["cancel_if_not_visible"] = True
    if _value("targets_dynamic") == "yes":
        d["targets_dynamic"] = True
    if _value("target_non_existing") == "yes":
        d["target_non_existing"] = True
    if _value("war_with_target_on_complete") == "yes":
        d["war_target_complete"] = True
    if _value("war_with_target_on_remove") == "yes":
        d["war_target_remove"] = True

    # ── cost type detection ──
    if "custom_cost_trigger" in fields:
        d["cost_type"] = "custom"
        d["custom_cost_trigger"] = blocks.get("custom_cost_trigger", "")
        for key in ("custom_cost_text", "ai_hint_pp_cost"):
            if v := _value(key):
                d[key] = v
    elif d["cost"]:
        d["cost_type"] = "pp"

    # ── block fields ──
    for key in (
        "allowed",
        "visible",
        "available",
        "cancel_trigger",
        "complete_effect",
        "remove_effect",
        "cancel_effect",
        "ai_will_do",
        "modifier",
        "remove_trigger",
        "highlight_states",
        "target_trigger",
        "target_root_trigger",
        "activation",
        "timeout_effect",
    ):
        if key in blocks:
            d[key] = blocks[key]

    # ── targeting detection ──
    # Parsed top-level keys only: a comment or a nested block that names a
    # targeting key must not flip the mode or leak into the output.
    if "state_target" in fields:
        d["targeted"] = "state"
    elif "targets" in fields or "target_array" in fields:
        d["targeted"] = "country"
    if d["targeted"] != "none":
        d.update(_decision_targeting(fields))
    d["_extras"] = _generators.capture_decision_extras(dec_inner)
    if raw:
        rendered = _generators.render_decision_fields(
            d, targeted=d["targeted"], cost_type=d["cost_type"]
        )
        d["_source"] = _generators.imported_source(raw, rendered.strip())

    return d


def _script_block(text, key):
    """Inner text of the first ``key = { ... }`` block in ``text``."""
    inner = extract_named_block(text, key)
    return inner.strip() if inner is not None else None


def _script_value(text, key):
    """The scalar value of ``key = value`` in ``text``."""
    m = re.search(rf"\b{re.escape(key)}\s*=\s*([^\s{{}}#\n]+)", text)
    return m.group(1).strip() if m else None


_CATEGORY_KEYS = frozenset(
    (
        "icon",
        "picture",
        "scripted_gui",
        "priority",
        "allowed",
        "visible",
        "highlight_states",
        "target_root_trigger",
        "visible_when_empty",
        "on_map_area",
    )
)


def import_category_record(cat_name, cat_inner, loc):
    """Parse one imported decision category block into a category record."""
    c = new_category_record()
    c["cat_id"] = cat_name
    c["loc_name"] = loc.get(cat_name, cat_name)
    c["loc_desc"] = loc.get(cat_name + "_desc", "")
    # Only the category's own assignments, not those of the decisions inside it.
    cat_inner = "\n".join(
        cat_inner[start:end]
        for name, start, end in _generators._top_level_assignments(cat_inner)
        if name in _CATEGORY_KEYS
    )
    for field in ("icon", "picture", "scripted_gui", "priority"):
        v = _script_value(cat_inner, field)
        if v:
            c[field] = v
    for field, key in [
        ("allowed", "allowed"),
        ("visible", "visible"),
        ("highlight_states", "highlight_states"),
        ("map_trigger", "target_root_trigger"),
    ]:
        v = _script_block(cat_inner, key)
        if v is not None:
            c[field] = v
    if _script_value(cat_inner, "visible_when_empty") == "yes":
        c["visible_when_empty"] = True
    oma = _script_block(cat_inner, "on_map_area")
    if oma is not None:
        c["on_map_area"] = True
        c["map_state"] = _script_value(oma, "state") or ""
        c["map_name"] = _script_value(oma, "name") or ""
        c["map_zoom"] = _script_value(oma, "zoom") or "850"
    return c


def _merge_category(categories, record):
    """Add ``record``, or update the category with its id, keeping that uid."""
    existing = next(
        (item for item in categories if item["cat_id"] == record["cat_id"]), None
    )
    if existing is None:
        categories.append(record)
        return
    uid = existing["uid"]
    existing.update(record)
    existing["uid"] = uid


def import_decision_file_blocks(raw, is_category_file, loc, categories, decisions):
    """Add one imported file's categories and decisions; return the decision count.

    A categories file only defines or updates categories, keeping their
    unmodelled keys; a decisions file adds each category and its decisions.
    """
    imported = 0
    for cat_name, cat_inner, cat_raw in find_blocks(raw):
        if cat_name in ("add_namespace", "namespace"):
            continue
        c = import_category_record(cat_name, cat_inner, loc)
        if is_category_file:
            c["_extras"] = _generators.capture_decision_extras(
                cat_inner, _generators._DECISION_CATEGORY_MODELED_KEYS
            )
            c["_source"] = _generators.imported_source(
                cat_raw, _generators.render_category_fields(c)
            )
            _merge_category(categories, c)
            continue
        categories.append(c)
        for dec_name, dec_inner, dec_raw in find_blocks(cat_inner):
            decisions.append(
                import_decision_record(dec_name, dec_inner, c["uid"], loc, dec_raw)
            )
            imported += 1
    return imported


def merge_decisions_file(source, cats, decs):
    """The wizard's decisions in the layout of the ``source`` file.

    Comments, blank lines and anything outside the decisions stay as they are
    in ``source``, and only the blocks that were edited, added or removed
    change.
    """
    rendered = _generators.generate_decisions_file(cats, decs)
    old_cats, old_decs = [], []
    import_decision_file_blocks(source, False, {}, old_cats, old_decs)
    old = _generators.generate_decisions_file(old_cats, old_decs)
    if rendered == old:
        return source  # even one with braces the merge can't pair
    nested = {cat["cat_id"] for cat in old_cats}
    merged = merge_statements(source, old, rendered, nested=nested)
    return rendered if merged is None else merged


def merge_categories_file(source, cats, loaded):
    """The categories ``cats`` in the layout of the ``source`` file.

    A category that is in ``source`` but not in ``cats`` is removed only if it
    is in ``loaded``, the IDs the wizard read from that file.
    """
    in_file = []
    import_decision_file_blocks(source, True, {}, in_file, [])
    by_id = {}
    for cat in cats:
        by_id.setdefault(cat["cat_id"], cat)
    kept = [
        by_id.pop(cat["cat_id"], cat)
        for cat in in_file
        if cat["cat_id"] in by_id or cat["cat_id"] not in loaded
    ]
    rendered = _generators.generate_decision_categories_file(
        [*kept, *by_id.values()], []
    )
    old = _generators.generate_decision_categories_file(in_file, [])
    if rendered == old:
        return source
    merged = merge_statements(source, old, rendered)
    return rendered if merged is None else merged


def find_category_files(decision_paths, cats, loc):
    """Read the definitions of ``cats`` from the mod's category files.

    Looks in the ``categories`` folder next to each decisions file. Returns
    ``{path: records}`` holding only the asked-for categories, so that saving
    decisions never defines a category a second time.
    """
    wanted = {cat["cat_id"] for cat in cats}
    found = {}
    folders = dict.fromkeys(
        os.path.join(os.path.dirname(path), "categories") for path in decision_paths
    )
    for path in (
        os.path.join(folder, name)
        for folder in folders
        if os.path.isdir(folder)
        for name in sorted(os.listdir(folder))
        if name.lower().endswith(".txt")
    ):
        raw, _encoding = read_file_with_encoding(path)
        if not raw or not any(cat_id in raw for cat_id in wanted):
            continue
        records = []
        import_decision_file_blocks(raw, True, loc, records, [])
        records = [cat for cat in records if cat["cat_id"] in wanted]
        for cat in records:
            cat["_category_file"] = path
        if records:
            found[path] = records
            wanted -= {cat["cat_id"] for cat in records}
    return found


def forget_missing_files(cats, mod_root):
    """Drop the source files of restored ``cats`` that aren't in this mod."""
    root = os.path.join(os.path.abspath(mod_root), "") if mod_root else None
    for cat in cats:
        for key in ("_decisions_file", "_category_file"):
            path = cat.get(key)
            if path and not (
                root and os.path.abspath(path).startswith(root) and os.path.isfile(path)
            ):
                del cat[key]


class DecisionFiles:
    """The mod files the wizard's records came from, for saving back to them."""

    def __init__(self) -> None:
        self._decisions: list[str] = []
        # Which categories were read from each categories file.
        self._loaded: dict[str, set[str]] = {}

    def note_imports(self, results) -> None:
        """Remember the files of :func:`read_decision_imports` ``results``."""
        for path, is_category, cats, _decs, _count, error in results:
            if error is not None:
                continue
            if is_category:
                ids = {cat["cat_id"] for cat in cats}
                self._loaded.setdefault(path, set()).update(ids)
            elif path not in self._decisions:
                self._decisions.append(path)

    def decisions_target(self, chosen, cats, default):
        """The file for decisions that came from none."""
        origins = (cat.get("_decisions_file") for cat in cats)
        return chosen or next(filter(None, origins), "") or default

    def holds_decisions(self, path, cats):
        """Whether the wizard's decisions include those in ``path``."""
        return any(
            not decision_save_needs_confirmation(path, imported, True)
            for imported in self._decisions
        ) or any(cat.get("_decisions_file") == path for cat in cats)

    def holds_categories(self, path, cats):
        """Whether ``cats`` were read from the ``path`` categories file."""
        return path in self._loaded or any(
            cat.get("_category_file") == path for cat in cats
        )

    def decision_files(self, cats, main_path):
        """``{path: categories}`` for the decisions files to write."""
        if not self.holds_decisions(main_path, cats):
            return {main_path: list(cats)}
        # A file whose categories were all deleted still has to be written.
        groups = {path: [] for path in (main_path, *self._decisions)}
        for cat in cats:
            groups.setdefault(cat.get("_decisions_file") or main_path, []).append(cat)
        return groups

    def category_files(self, cats, new_path):
        """``{path: categories}`` for the category files to write.

        Categories defined nowhere go to ``new_path``. Of several records with
        the same ID, only the first counts.
        """
        defined = {}
        for cat in cats:
            if cat.get("_category_file"):
                defined.setdefault(cat["cat_id"], cat["_category_file"])
        groups = {path: [] for path in self._loaded}
        seen = set()
        for cat in cats:
            if cat["cat_id"] not in seen:
                seen.add(cat["cat_id"])
                path = defined.get(cat["cat_id"], new_path)
                groups.setdefault(path, []).append(cat)
        return groups

    def render_decisions(self, path, cats, decs):
        text = None
        if os.path.isfile(path) and self.holds_decisions(path, cats):
            text, _encoding = read_file_with_encoding(path)
        if text is None:
            return _generators.generate_decisions_file(cats, decs)
        return merge_decisions_file(text, cats, decs)

    def render_categories(self, path, cats):
        text = None
        if self.holds_categories(path, cats):
            text, _encoding = read_file_with_encoding(path)
        if text is None:
            return _generators.generate_decision_categories_file(cats, [])
        return merge_categories_file(text, cats, self._loaded.get(path, ()))

    def renderers(self, decision_files, category_files, decs):
        """``[(path, render)]`` for the files besides the two main ones."""
        return [
            *(
                (path, partial(self.render_decisions, path, cats, decs))
                for path, cats in decision_files.items()
            ),
            *(
                (path, partial(self.render_categories, path, cats))
                for path, cats in category_files.items()
            ),
        ]


def _import_localisation(yml_paths, mod_root, source_path, language):
    """Localisation for an import, or none when it cannot be read."""
    try:
        return read_import_localisation(
            yml_paths, mod_root, source_path, language=language
        )
    except Exception:  # pylint: disable=broad-exception-caught
        get_logger("decision").exception("import localisation failed")
        return {}


def read_decision_imports(paths, is_category_path, loc):
    """Read and parse decision import files into new records, off the Tk thread.

    Returns one ``(path, is_category, categories, decisions, count, error)``
    per path, in order. A file that fails has an ``error`` and no records, and
    does not stop the files picked with it.
    """
    results = []
    for path in paths:
        is_category = is_category_path(path)
        categories, decisions = [], []
        try:
            raw, encoding = read_file_with_encoding(path)
            if raw is None or encoding is None:
                raise OSError("decision file could not be read")
            count = import_decision_file_blocks(
                raw, is_category, loc, categories, decisions
            )
            for cat in categories:
                cat["_category_file" if is_category else "_decisions_file"] = path
        except Exception as e:  # noqa: BLE001
            results.append((path, is_category, [], [], 0, e))
            continue
        results.append((path, is_category, categories, decisions, count, None))
    results.extend(_implied_category_files(results, loc))
    return results


def _implied_category_files(results, loc):
    """Import results for the category files behind imported decisions files."""
    picked = {cat["cat_id"] for result in results if result[1] for cat in result[2]}
    paths = [result[0] for result in results if not result[1]]
    wanted = [
        cat
        for result in results
        if not result[1]
        for cat in result[2]
        if cat["cat_id"] not in picked
    ]
    try:
        found = find_category_files(paths, wanted, loc)
    except OSError as error:
        get_logger("decision").debug("category files not read: %s", error)
        return []
    return [(path, True, cats, [], 0, None) for path, cats in found.items()]


def adopt_decision_imports(results, categories, decisions):
    """Add :func:`read_decision_imports` results to the wizard's records.

    Returns ``(count, decision_paths, category_paths, errors)``.
    """
    count = 0
    paths = {False: [], True: []}
    errors = []
    for path, is_category, cats, decs, imported, error in results:
        if error is not None:
            errors.append(error)
            continue
        paths[is_category].append(path)
        if is_category:
            for cat in cats:
                _merge_category(categories, cat)
        else:
            categories.extend(cats)
            decisions.extend(decs)
        count += imported
    return count, paths[False], paths[True], errors


def apply_decisions_code(raw, old_cats, old_decs):
    """Re-import edited decisions-file code against the current wizard records.

    Decisions go through :func:`import_decision_record`, the file importer's
    parser. The decisions file holds no category fields, so a category that
    already exists keeps its record (uid, metadata, extras); a new one starts
    from defaults. Categories without decisions are not in the code and are
    kept. Decisions keep their localisation by ID. Returns
    ``(cats, decs)``; raises ``ValueError`` for unusable code.
    """
    tokens = tokenize(raw)
    if tokens.count("{") != tokens.count("}"):
        raise ValueError("unbalanced braces in decisions text")
    category_blocks = [
        block
        for block in find_blocks(raw)
        if block[0] not in ("add_namespace", "namespace")
    ]
    if not category_blocks:
        raise ValueError("no decision blocks found")
    old_by_id = {cat["cat_id"]: cat for cat in old_cats}
    loc = {}
    for dec in old_decs:
        loc[dec["dec_id"]] = dec["loc_name"]
        loc[dec["dec_id"] + "_desc"] = dec["loc_desc"]
    cats = []
    decs = []
    for cat_name, cat_inner, _ in category_blocks:
        if cat_name in old_by_id:
            cat = copy.deepcopy(old_by_id[cat_name])
        else:
            cat = new_category_record()
            cat.update(cat_id=cat_name, loc_name=cat_name)
        cats.append(cat)
        for dec_name, dec_inner, dec_raw in find_blocks(cat_inner):
            decs.append(
                import_decision_record(dec_name, dec_inner, cat["uid"], loc, dec_raw)
            )
    # The code tab omits empty categories, so the user cannot have removed them.
    in_code = {name for name, _, _ in category_blocks}
    used_uids = {dec["cat_uid"] for dec in old_decs}
    for index, cat in enumerate(old_cats):
        if cat["cat_id"] not in in_code and cat["uid"] not in used_uids:
            cats.insert(index, copy.deepcopy(cat))
    return cats, decs


def collect_decision_state(evars, dec=None):
    """Collect decision render knobs from widget vars.

    The two Tk-only knobs ``targeted``/``cost_type`` live in ``evars``
    (``tk.StringVar`` in the dialog, any ``.get()`` fake in tests).
    When the var is missing *or* empty/whitespace the ``dec`` fallback
    is used when given, otherwise the wizard default (``"none"``/``"pp"``)
    — the two call sites previously disagreed here; this is the single source.
    Empty strings previously propagated as ``""`` and rendered a broken
    targeted block; they now fall through to the default.
    """

    def _resolve(key, fallback):
        var = evars.get(key) if isinstance(evars, dict) else None
        if var is not None and hasattr(var, "get"):
            try:
                val = var.get()
                sval = val if isinstance(val, str) else str(val)
                if isinstance(sval, str) and not sval.strip():
                    raise ValueError("empty")
                return sval
            except Exception:
                pass
        if isinstance(dec, dict):
            dval = dec.get(key, fallback)
            if isinstance(dval, str) and not dval.strip():
                return fallback
            return (
                dval
                if isinstance(dval, str)
                else str(dval) if dval is not None else fallback
            )
        return fallback

    return {
        "targeted": _resolve("targeted", "none"),
        "cost_type": _resolve("cost_type", "pp"),
    }


def loaded_text_keys(cats, decs):
    """The localisation keys of the records that were imported."""
    ids = [cat["cat_id"].strip() for cat in cats if cat.get("_source")]
    ids += [dec["dec_id"].strip() for dec in decs if dec.get("_source")]
    return {*ids, *(f"{record_id}_desc" for record_id in ids)}


def decision_save_needs_confirmation(target_path, import_source, target_exists):
    """Return whether saving would overwrite a file not imported by the wizard."""
    if not target_exists:
        return False
    target = os.path.normcase(os.path.abspath(target_path))
    source = os.path.normcase(os.path.abspath(import_source)) if import_source else None
    return target != source


# Undo depth for the decision wizard: oldest snapshots are dropped past this.
DECISION_UNDO_LIMIT = 30


def snapshot_decision_state(cats, decs):
    """Detached deep copy of the wizard's category and decision lists.

    Undo snapshots must not alias the live lists: edits mutate the records
    in place, so each snapshot stores its own copies.
    """
    return (copy.deepcopy(cats), copy.deepcopy(decs))


def push_decision_undo(stack, cats, decs, files=None, limit=DECISION_UNDO_LIMIT):
    """Append a ``(cats, decs, files)`` copy, keeping at most ``limit`` entries.

    ``files`` is the wizard's :class:`DecisionFiles`. Without it, a save after an
    undone import would delete what the import had read from those files.
    """
    stack.append((*snapshot_decision_state(cats, decs), copy.deepcopy(files)))
    if len(stack) > limit:
        stack.pop(0)


def _valid_decision_state(cats, decs):
    return (
        isinstance(cats, list)
        and isinstance(decs, list)
        and all(
            isinstance(cat, dict)
            and isinstance(cat.get("uid"), str)
            and bool(cat["uid"])
            and isinstance(cat.get("cat_id"), str)
            for cat in cats
        )
        and all(
            isinstance(dec, dict)
            and isinstance(dec.get("uid"), str)
            and bool(dec["uid"])
            and isinstance(dec.get("cat_uid"), str)
            for dec in decs
        )
    )


def restore_decision_state(cats, decs, snapshot):
    """Atomically replace the live lists from a validated undo snapshot."""
    try:
        cats_snap, decs_snap = snapshot
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid decision snapshot") from exc
    if not _valid_decision_state(cats_snap, decs_snap):
        raise ValueError("invalid decision snapshot")
    restored_cats, restored_decs = copy.deepcopy((cats_snap, decs_snap))
    cats[:] = restored_cats
    decs[:] = restored_decs


def serialize_decision_state(cats, decs):
    """Return a detached ``{'cats': …, 'decs': …}`` autosave payload."""
    return copy.deepcopy({"cats": cats, "decs": decs})


def restore_decision_autosave(data):
    """Validate and deduplicate a decoded autosave without touching live state.

    Empty, malformed, or orphan-only payloads return ``None``. Unknown
    category and decision fields are retained in the detached records.
    """
    if not isinstance(data, dict):
        return None
    cats, decs = data.get("cats"), data.get("decs")
    if not _valid_decision_state(cats, decs) or not (cats or decs):
        return None
    cats, decs = dedup_decision_state(cats, decs)
    if not (cats or decs):
        return None
    return copy.deepcopy((cats, decs))


def dedup_decision_state(cats, decs):
    """Collapse duplicate-uid categories and drop orphaned decisions.

    Returns ``(unique_cats, kept_decs)``; kept records are the input objects
    (not copies) and the inputs are left untouched. Only the same ``uid``
    appearing more than once is treated as a duplicate — categories that
    merely share a logical ``cat_id`` are never merged. A decision whose
    ``cat_uid`` matches no surviving category is an orphan and is dropped.
    """
    seen_uids = set()
    unique_cats = []
    for c in cats:
        if c["uid"] not in seen_uids:
            seen_uids.add(c["uid"])
            unique_cats.append(c)
    valid_uids = {c["uid"] for c in unique_cats}
    kept_decs = [d for d in decs if d["cat_uid"] in valid_uids]
    return (unique_cats, kept_decs)


def new_category_record() -> dict[str, object]:
    """Return a fresh wizard category record with default fields."""
    return dict(
        uid=str(uuid.uuid4()),
        cat_id="TAG_my_category",
        loc_name="My Category",
        loc_desc="",
        icon="",
        picture="",
        allowed="",
        visible="",
        priority="1",
        visible_when_empty=False,
        on_map_area=False,
        map_state="123",
        map_name="my_map_area",
        map_zoom="850",
        map_trigger="",
        scripted_gui="",
        highlight_states="",
        _extras=[],
    )


def new_decision_record(cat_uid: object = "") -> dict[str, object]:
    """Return a fresh wizard decision record linked to ``cat_uid``."""
    if not isinstance(cat_uid, str):
        cat_uid = ""
    return dict(
        uid=str(uuid.uuid4()),
        cat_uid=cat_uid,
        dec_id="TAG_my_decision",
        loc_name="My Decision",
        loc_desc="",
        icon="",
        allowed="",
        visible="",
        available="",
        cost_type="pp",
        cost="25",
        custom_cost_trigger="",
        custom_cost_text="",
        ai_hint_pp_cost="",
        cost_var="",
        cost_amount="",
        days_remove="",
        days_re_enable="",
        fire_only_once=False,
        fixed_random_seed=True,
        is_mission=False,
        mission_timeout="100",
        selectable_mission=True,
        is_good=False,
        activation="",
        timeout_effect="",
        war_with_on_timeout="",
        targeted="none",
        targets="",
        targets_dynamic=False,
        target_non_existing=False,
        target_array="",
        target_trigger="",
        target_root_trigger="",
        state_target_scope="yes",
        on_map_mode="map_and_decisions_view",
        war_complete_tag="",
        war_remove_tag="",
        war_target_complete=False,
        war_target_remove=False,
        complete_effect="",
        remove_effect="",
        cancel_effect="",
        cancel_trigger="",
        cancel_if_not_visible=False,
        modifier="",
        remove_trigger="",
        ai_will_do="base = 0",
        priority="1",
        chain="",
        highlight_states="",
        _extras=[],
    )


_TEXT_EDITING_WIDGET_CLASSES = frozenset(
    {"Entry", "Text", "Spinbox", "TEntry", "TCombobox", "TSpinbox"}
)


def record_shortcut_applies(widget_class: str) -> bool:
    """Return False when the key belongs to native text editing."""
    return widget_class not in _TEXT_EDITING_WIDGET_CLASSES


def _record_key_handler(action):
    """Wrap a record shortcut so it yields to a focused text field."""

    def _handler(event):
        widget = event.widget
        widget_class = widget.winfo_class() if isinstance(widget, tk.Misc) else ""
        if record_shortcut_applies(widget_class):
            action()

    return _handler


def _bind_preview_cache_release(win, app, cache):
    """Release a decision window's preview cache when the window itself
    is destroyed, so wm-protocol close, direct destroy() and parent
    teardown all release it exactly once."""

    # A tag of the window's own, so destroying a child widget does not run this.
    tag = f"DecisionCacheRelease{id(cache)}"
    win.bindtags((tag, *win.bindtags()))
    win.bind_class(
        tag, "<Destroy>", lambda _e: app.wiz_img_caches.release_window_cache(cache)
    )


def open_decision_wizard(app):
    """HOI4 Decision / Decision Category maker — matches mockup layout."""
    win = tk.Toplevel(app)
    win.title(tr("wizard.decision.title", "Decision Maker"))
    layout = WizardLayout(
        win,
        tr("wizard.decision.header", "DECISION MAKER"),
        properties=tr("decision.properties_header", "  DECISION PROPERTIES"),
    )

    # ── Auto-save / undo infrastructure ─────────────────────────────────────
    # Snapshot/serialize/restore/dedup live in the module-level pure helpers
    # above; this closure only wires them to the live lists and repaints.
    _autosave_path = autosave_path("decision.json")
    _undo_stack = []  # detached (cats, decs, files) snapshots, bounded below
    _dec_prev_img_cache: dict = {}
    app.wiz_img_caches.register_window_cache(_dec_prev_img_cache)
    _bind_preview_cache_release(win, app, _dec_prev_img_cache)

    def _snapshot():
        """Push current state onto undo stack."""
        push_decision_undo(_undo_stack, dm_cats, dm_decs, _files)

    def _do_undo():
        nonlocal _files
        if not _undo_stack:
            _dm_status.config(
                text=tr("common.status.nothing_to_undo", "  !  Nothing to undo")
            )
            return
        *records, _files = _undo_stack.pop()
        restore_decision_state(dm_cats, dm_decs, records)
        _rebuild_tree()
        _rebuild_editor()
        _dm_status.config(text=tr("common.status.undo_applied", "  undo applied"))

    def _autosave():
        """Save current state to JSON sidecar."""
        try:
            text = json.dumps(
                serialize_decision_state(dm_cats, dm_decs), ensure_ascii=False, indent=2
            )
            with open(_autosave_path, "w", encoding="utf-8") as f:
                f.write(text)
        except (OSError, TypeError, ValueError) as exc:
            get_logger("decision").debug("autosave failed: %s", exc)

    def _on_dec_win_close():
        # _collect and other helpers may not yet be defined in the closure if the
        # window construction failed early — use a defensive lookup so we never
        # raise NameError during window teardown.
        try:
            _c_fn = _collect  # noqa: F821 - late-bound closure
        except NameError:
            _c_fn = None
        try:
            if _c_fn:
                _c_fn()
        except (tk.TclError, ValueError, RuntimeError) as exc:
            get_logger("decision").debug("collect on close failed: %s", exc)
        try:
            _as_fn = _autosave  # noqa: F821 - late-bound closure
        except NameError:
            _as_fn = None
        try:
            if _as_fn:
                _as_fn()
        except (OSError, ValueError) as exc:
            get_logger("decision").debug("autosave on close failed: %s", exc)
        try:
            win.destroy()
        except tk.TclError:
            pass

    # ── safe blended colours (pre-computed, no alpha appending) ─────────────
    # blend(fg, alpha, bg=#161b27):  used for tag bg, section hr, etc.

    # ── data model ───────────────────────────────────────────────────────────
    dm_cats = []
    dm_decs = []
    sel: dict[str, object] = {"uid": None, "type": None}
    _files = DecisionFiles()

    # ── helpers ──────────────────────────────────────────────────────────────
    def _get_cat(uid):
        return next((c for c in dm_cats if c["uid"] == uid), None)

    def _get_dec(uid):
        return next((d for d in dm_decs if d["uid"] == uid), None)

    def _decs_for(cat_uid):
        return [d for d in dm_decs if d["cat_uid"] == cat_uid]

    def _dedup_cats():
        """Drop duplicate-uid categories and orphaned decisions in place."""
        unique_cats, kept_decs = dedup_decision_state(dm_cats, dm_decs)
        dm_cats[:] = unique_cats
        dm_decs[:] = kept_decs

    # ── TITLE BAR ────────────────────────────────────────────────────────────
    _dm_status = layout.status
    button(
        layout.header,
        tr("decision.new_category", "+ New Category"),
        lambda: (_collect(), _snapshot(), _add_cat()),
        theme.GREEN,
    )
    button(
        layout.header,
        tr("decision.new_decision", "+ New Decision"),
        lambda: (_collect(), _snapshot(), _add_dec()),
        theme.BLUE,
    )
    button(layout.header, tr("common.undo", "Undo"), _do_undo)

    # Bound on the window, not app-wide, so the keys stay inside this wizard and
    # go away with it. Text fields keep their native Delete, Undo and Ctrl+D.
    win.bind("<Control-z>", _record_key_handler(_do_undo))
    win.bind("<Control-Z>", _record_key_handler(_do_undo))

    def _key_delete():
        if sel["type"] == "dec" and sel["uid"]:
            _delete_dec(sel["uid"])
        elif sel["type"] == "cat" and sel["uid"]:
            _delete_cat(sel["uid"])

    win.bind("<Delete>", _record_key_handler(_key_delete))

    def _key_duplicate():
        if sel["type"] == "dec" and sel["uid"]:
            _duplicate_dec(sel["uid"])
        elif sel["type"] == "cat" and sel["uid"]:
            _duplicate_cat(sel["uid"])

    win.bind("<Control-d>", _record_key_handler(_key_duplicate))
    win.bind("<Control-D>", _record_key_handler(_key_duplicate))

    # Auto-save every 60 seconds while window is open
    def _periodic_autosave():
        try:
            _collect()
            _autosave()
        except (OSError, ValueError, tk.TclError) as exc:
            get_logger("decision").debug("periodic autosave failed: %s", exc)
        try:
            win.after(60000, _periodic_autosave)
        except tk.TclError:
            pass

    win.after(60000, _periodic_autosave)

    left_f = layout.records

    hdr_row = tk.Frame(left_f, bg=theme.BG_DARK)
    hdr_row.pack(fill="x")
    tk.Label(
        hdr_row,
        text=tr("decision.tree_header", "  CATEGORIES & DECISIONS"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        anchor="w",
        pady=6,
    ).pack(side="left", fill="x", expand=True)
    tk.Frame(left_f, bg=theme.BORDER_G, height=1).pack(fill="x")

    # ── Search bar ──────────────────────────────────────────────────────────
    _tree_filter = tk.StringVar()
    search_row = tk.Frame(left_f, bg=theme.BG_PANEL)
    search_row.pack(fill="x", padx=4, pady=3)
    tk.Label(
        search_row,
        text="🔍",
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(side="left", padx=(2, 0))
    filter_entry = tk.Entry(
        search_row,
        textvariable=_tree_filter,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        relief="flat",
        font=(theme.UI_FONT, 9),
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    filter_entry.pack(side="left", fill="x", expand=True, ipady=3, padx=4)

    tk.Button(
        search_row,
        text="✕",
        command=lambda: _tree_filter.set(""),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=2,
    ).pack(side="left")
    # Show All / Hide All quick buttons
    vis_row = tk.Frame(left_f, bg=theme.BG_PANEL)
    vis_row.pack(fill="x", padx=4, pady=2)
    tk.Label(
        vis_row,
        text=tr("common.preview", "Preview:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
    ).pack(side="left", padx=(2, 4))

    def _set_all_cats_visible(value):
        for c in dm_cats:
            cat_visible[c["uid"]] = value
        _rebuild_tree()
        _rebuild_editor()
        _rebuild_right()

    def _show_only_selected():
        target_uid = None
        if sel["type"] == "cat" and sel["uid"]:
            target_uid = sel["uid"]
        elif sel["type"] == "dec" and sel["uid"]:
            dec = _get_dec(sel["uid"])
            if dec:
                target_uid = dec["cat_uid"]
        if target_uid:
            for c in dm_cats:
                cat_visible[c["uid"]] = c["uid"] == target_uid
            _rebuild_tree()
            _rebuild_editor()
            _rebuild_right()

    tk.Button(
        vis_row,
        text=tr("decision.show_all", "Show All"),
        command=lambda: _set_all_cats_visible(True),
        bg=theme.BG_CARD,
        fg=theme.TEAL,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=6,
        pady=2,
    ).pack(side="left", padx=1)
    tk.Button(
        vis_row,
        text=tr("decision.hide_all", "Hide All"),
        command=lambda: _set_all_cats_visible(False),
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=6,
        pady=2,
    ).pack(side="left", padx=1)
    tk.Button(
        vis_row,
        text=tr("decision.solo", "Solo"),
        command=_show_only_selected,
        bg=theme.BG_CARD,
        fg=theme.GOLD,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=6,
        pady=2,
        highlightthickness=1,
        highlightbackground=theme.YELLOW_BD,
    ).pack(side="left", padx=1)
    tk.Frame(left_f, bg=theme.BORDER_G, height=1).pack(fill="x")

    tree_status = tk.Label(
        left_f,
        text="",
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        anchor="w",
        pady=3,
    )
    tree_status.pack(side="bottom", fill="x")
    tree_list = VirtualBlockList(left_f, background=theme.BG_PANEL)
    tree_list.pack(fill="both", expand=True)

    cat_expanded = {}
    cat_visible = {}  # uid -> bool; True=shown in preview & code, False=hidden
    _tree_filter.trace_add("write", lambda *_: _rebuild_tree())

    _tree_rows = RecordRows()
    _tree_icon_refs = set()
    _preview_img_refs = {}  # cache key -> image shown in the preview

    def _rebuild_tree():
        _tree_icon_refs.clear()
        filt = _tree_filter.get()
        blocks = []
        for cat, decs in filter_record_list(dm_cats, _decs_for, filt):
            exp = bool(filt.strip()) or cat_expanded.get(cat["uid"], True)
            blocks.append(
                Block(
                    lambda parent, cat=cat, count=len(decs), exp=exp: _tree_cat_row(
                        parent, cat, count, exp
                    ),
                    "category",
                )
            )
            if exp:
                blocks.extend(
                    Block(
                        lambda parent, dec=dec: _tree_dec_row(parent, dec),
                        ("decision", _decision_has_tags(dec)),
                    )
                    for dec in decs
                )
        tree_list.set_blocks(blocks)

        total_d = sum(len(_decs_for(c["uid"])) for c in dm_cats)
        tree_status.config(
            text=tr(
                "decision.status.tree_counts",
                "  {decisions} decisions  ·  {categories} categories",
                decisions=total_d,
                categories=len(dm_cats),
            )
        )

    def _tree_cat_row(parent, cat, count, exp):
        row = tk.Frame(parent, bg=theme.BG_PANEL)
        is_sel = sel["uid"] == cat["uid"] and sel["type"] == "cat"

        # category row
        crow = tk.Frame(row, bg=theme.BG_PANEL, cursor="hand2")
        crow.pack(fill="x")
        bg_c = theme.FC_SEL if is_sel else theme.BG_PANEL
        lbar = tk.Frame(crow, bg=theme.GOLD if is_sel else theme.BG_PANEL, width=2)
        lbar.pack(side="left", fill="y")
        inn = tk.Frame(crow, bg=bg_c)
        inn.pack(fill="x", expand=True)
        tk.Label(
            inn,
            text="▼" if exp else "▶",
            bg=bg_c,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            width=2,
        ).pack(side="left", padx=(6, 2), pady=6)
        # Try to show category icon GFX, fall back to folder emoji
        _cicon_key = cat.get("icon", "").strip()
        _cicon_img = _load_dec_icon(_cicon_key, 24) if _cicon_key else None
        if _cicon_img:
            _cicon_lbl = tk.Label(inn, image=_cicon_img, bg=bg_c)
            _tree_icon_refs.add(_cicon_img)
            _cicon_lbl.pack(side="left", padx=(0, 2))
        else:
            tk.Label(inn, text="📁", bg=bg_c, font=(theme.UI_FONT, 12)).pack(
                side="left"
            )
        info = tk.Frame(inn, bg=bg_c)
        info.pack(side="left", fill="x", expand=True, padx=6, pady=4)
        _vis_fg = theme.GOLD if cat_visible.get(cat["uid"], True) else theme.TEXT_DIM
        _cat_disp = _strip_loc_codes(cat["loc_name"] or cat["cat_id"])
        tk.Label(
            info,
            text=("🚫 " if not cat_visible.get(cat["uid"], True) else "") + _cat_disp,
            bg=bg_c,
            fg=_vis_fg,
            font=(theme.UI_FONT, 10),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            info,
            text=cat["cat_id"],
            bg=bg_c,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
        ).pack(fill="x")
        # visibility + count tag area
        vis = cat_visible.get(cat["uid"], True)
        # eye toggle button
        eye_btn = tk.Button(
            inn,
            text="👁" if vis else "🚫",
            bg=bg_c,
            fg=theme.TEAL if vis else theme.RED,
            relief="flat",
            font=(theme.UI_FONT, 10),
            cursor="hand2",
            padx=4,
            pady=0,
            highlightthickness=0,
            bd=0,
        )
        eye_btn.pack(side="right", padx=(0, 2), pady=4)

        def _toggle_vis(uid=cat["uid"]):
            cat_visible[uid] = not cat_visible.get(uid, True)
            _rebuild_tree()
            _rebuild_editor()
            _rebuild_right()

        eye_btn.config(command=_toggle_vis)
        # count tag
        tag_f = tk.Frame(
            inn,
            bg=theme.YELLOW_BG if vis else theme.BG_CARD,
            highlightthickness=1,
            highlightbackground=theme.YELLOW_BD if vis else theme.BORDER_G,
        )
        tag_f.pack(side="right", padx=2, pady=6)
        tk.Label(
            tag_f,
            text=str(count),
            bg=theme.YELLOW_BG if vis else theme.BG_CARD,
            fg=theme.GOLD if vis else theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            padx=5,
            pady=1,
        ).pack()
        tk.Frame(row, bg=theme.BORDER, height=1).pack(fill="x")

        _tree_rows.add(cat["uid"], crow, lbar, inn)

        def _on_cat(e, uid=cat["uid"]):
            cat_expanded[uid] = not cat_expanded.get(uid, True)
            sel["uid"] = uid
            sel["type"] = "cat"
            _rebuild_tree()
            _rebuild_editor()

        for w in (crow, inn, info, tag_f):
            w.bind("<Button-1>", _on_cat)
        lbar.bind("<Button-1>", _on_cat)
        return row

    def _tree_dec_row(parent, dec):
        row = tk.Frame(parent, bg=theme.BG_PANEL)
        is_dsel = sel["uid"] == dec["uid"] and sel["type"] == "dec"
        drow = tk.Frame(row, bg=theme.BG_PANEL, cursor="hand2")
        drow.pack(fill="x")
        bg_d = theme.FC_SEL if is_dsel else theme.BG_PANEL
        dlbar = tk.Frame(drow, bg=theme.BLUE if is_dsel else theme.BG_PANEL, width=2)
        dlbar.pack(side="left", fill="y")
        dinn = tk.Frame(drow, bg=bg_d)
        dinn.pack(fill="x", expand=True)
        # Keeps rows one height whether or not the icon is found.
        tk.Frame(dinn, bg=bg_d, width=1, height=22).pack(side="left", pady=5)
        # Try to show decision icon GFX, fall back to clipboard emoji
        _dicon_key = dec.get("icon", "").strip()
        _dicon_img = _load_dec_icon(_dicon_key, 20) if _dicon_key else None
        if _dicon_img:
            _dicon_lbl = tk.Label(dinn, image=_dicon_img, bg=bg_d)
            _tree_icon_refs.add(_dicon_img)
            _dicon_lbl.pack(side="left", padx=(28, 2), pady=5)
        else:
            tk.Label(dinn, text="📋", bg=bg_d, font=(theme.UI_FONT, 10)).pack(
                side="left", padx=(28, 4), pady=5
            )
        dinfo = tk.Frame(dinn, bg=bg_d)
        dinfo.pack(side="left", fill="x", expand=True, pady=4)
        _dec_disp = _strip_loc_codes(dec["loc_name"] or dec["dec_id"])
        tk.Label(
            dinfo,
            text=_dec_disp,
            bg=bg_d,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 10),
            anchor="w",
        ).pack(fill="x")
        # tag row
        tagrow = tk.Frame(dinfo, bg=bg_d)
        tagrow.pack(fill="x")
        if dec["targeted"] != "none":
            _tag(tagrow, "T", theme.TEAL, theme.CYAN_BG, theme.CYAN_BD)
        if dec["cost_type"] == "pp" and dec.get("cost", "").strip():
            _tag(
                tagrow,
                f"{dec['cost']}PP",
                theme.GOLD,
                theme.YELLOW_BG,
                theme.YELLOW_BD,
            )
        if dec["chain"]:
            _tag(
                tagrow,
                dec["chain"][:8],
                theme.PURPLE,
                theme.PURPLE_BG,
                theme.PURPLE_BD,
            )
        tk.Frame(row, bg=theme.BORDER, height=1).pack(fill="x")
        _tree_rows.add(dec["uid"], drow, dlbar, dinn)

        def _on_dec(e, uid=dec["uid"]):
            sel["uid"] = uid
            sel["type"] = "dec"
            _tree_rows.highlight(sel["uid"])  # fast highlight, no rebuild
            _rebuild_editor()

        for w in (drow, dinn, dinfo, tagrow):
            w.bind("<Button-1>", _on_dec)
        dlbar.bind("<Button-1>", _on_dec)
        return row

    def _tag(parent, text, fg, bg, bd):
        f = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=bd)
        f.pack(side="left", padx=(0, 3), pady=1)
        tk.Label(
            f, text=text, bg=bg, fg=fg, font=(theme.UI_FONT, 8), padx=4, pady=0
        ).pack()

    def _add_cat():
        c = new_category_record()
        dm_cats.append(c)
        sel["uid"] = c["uid"]
        sel["type"] = "cat"
        _rebuild_tree()
        _rebuild_editor()

    def _add_dec():
        if sel["type"] == "cat":
            cat_uid = sel["uid"]
        elif sel["type"] == "dec":
            cat_uid = (_get_dec(sel["uid"]) or {}).get("cat_uid", "")
        else:
            cat_uid = dm_cats[0]["uid"] if dm_cats else None
        if not cat_uid:
            messagebox.showwarning(
                tr("decision.dialog.no_category.title", "No Category"),
                tr("decision.dialog.no_category.body", "Add a category first."),
                parent=win,
            )
            return
        d = new_decision_record(cat_uid)
        dm_decs.append(d)
        sel["uid"] = d["uid"]
        sel["type"] = "dec"
        _rebuild_tree()
        _rebuild_editor()

    mid_hdr = layout.heading
    mid_frm = layout.form

    # ── editor widget helpers (all target mid_frm) ───────────────────────────
    _evars = {}  # key -> tk var or Text widget

    def _form_changed(*_):
        _collect()
        _rebuild_right()

    def _sv(key, val):
        if key in _evars and isinstance(_evars[key], tk.StringVar):
            return _evars[key]  # already registered, return existing var
        v = tk.StringVar(value=str(val))
        _evars[key] = v
        v.trace_add("write", _form_changed)
        return v

    def _bv(key, val):
        if key in _evars and isinstance(_evars[key], tk.BooleanVar):
            return _evars[key]
        v = tk.BooleanVar(value=bool(val))
        _evars[key] = v
        v.trace_add("write", _form_changed)
        return v

    def _reg_text(key, widget, initial=""):
        if initial:
            widget.insert("1.0", str(initial))
        _evars[key] = widget
        on_text_change(widget, _form_changed)
        return widget

    def _sec(label, color=theme.GOLD):
        """Section header with coloured underline — matches SectionHeader in mockup."""
        f = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        f.pack(fill="x", padx=14, pady=(12, 4))
        tk.Label(
            f,
            text=label.upper(),
            bg=theme.BG_PANEL,
            fg=color,
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Frame(mid_frm, bg=color, height=1).pack(fill="x", padx=14, pady=(0, 4))

    def _field(label, var, mono=False, hint=""):
        """Labelled entry — matches Field component."""
        f = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        f.pack(fill="x", padx=14, pady=2)
        lbl_text = label.upper()
        tk.Label(
            f,
            text=lbl_text,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
        ).pack(fill="x")
        ent = tk.Entry(
            f,
            textvariable=var,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT if mono else theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        ent.pack(fill="x", ipady=4, pady=(2, 0))
        if hint:
            tk.Label(
                f,
                text=hint,
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8, "italic"),
            ).pack(fill="x")
        return ent

    def _toggle(label, var, hint_tag=None):
        """Toggle switch — matches Toggle component."""
        row = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        row.pack(fill="x", padx=14, pady=3)
        # small checkbox styled as toggle
        chk = tk.Checkbutton(
            row,
            variable=var,
            bg=theme.BG_PANEL,
            activebackground=theme.BG_PANEL,
            selectcolor=theme.GREEN,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            relief="flat",
            bd=0,
        )
        chk.pack(side="left")
        tk.Label(
            row,
            text=label,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(side="left")
        if hint_tag:
            _inline_tag(row, hint_tag, theme.ORANGE, theme.ORANGE_BG, theme.ORANGE_BD)
        var.trace_add("write", _form_changed)

    def _inline_tag(parent, text, fg, bg, bd):
        f = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=bd)
        f.pack(side="left", padx=4)
        tk.Label(f, text=text, bg=bg, fg=fg, font=(theme.UI_FONT, 8), padx=4).pack()

    def _triggerblock(label, key, initial="", hint=None, rows=2):
        """Trigger / code textarea — matches TriggerBlock."""
        f = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        f.pack(fill="x", padx=14, pady=2)
        hrow = tk.Frame(f, bg=theme.BG_PANEL)
        hrow.pack(fill="x")
        tk.Label(
            hrow,
            text=label.upper(),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
        ).pack(side="left")
        if hint:
            _inline_tag(hrow, hint, theme.TEAL, theme.CYAN_BG, theme.CYAN_BD)
        t = tk.Text(
            f,
            bg=theme.BG_CARD,
            fg=theme.GREEN,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            height=rows,
            wrap="none",
            undo=True,
        )
        t.pack(fill="x", pady=(2, 0))
        tk.Button(
            hrow,
            text=tr("trigger_picker.button", "+ Insert trigger"),
            command=lambda tw=t: open_trigger_picker(
                win, tw, on_insert=lambda: (_collect(), _rebuild_right())
            ),
            bg=theme.BG_CARD,
            fg=theme.BLUE,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=6,
            pady=1,
            highlightthickness=1,
            highlightbackground=theme.CYAN_BD,
        ).pack(side="right")
        return _reg_text(key, t, initial)

    def _effectblock(label, key, initial="", rows=4):
        """Effect textarea + Effect Picker button - matches TextArea with extra button."""
        f = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        f.pack(fill="x", padx=14, pady=2)
        tk.Label(
            f,
            text=label.upper(),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
        ).pack(fill="x")
        t = tk.Text(
            f,
            bg=theme.BG_CARD,
            fg=theme.GREEN,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            height=rows,
            wrap="none",
            undo=True,
        )
        t.pack(fill="x", pady=(2, 0))
        brow = tk.Frame(f, bg=theme.BG_PANEL)
        brow.pack(fill="x", pady=(2, 0))
        tk.Button(
            brow,
            text=tr("effect_picker.button", "+ Effect Picker"),
            command=lambda tw=t: open_effect_picker(win, tw),
            bg=theme.BG_CARD,
            fg=theme.BLUE,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=8,
            pady=2,
            highlightthickness=1,
            highlightbackground=theme.BLUE_BD,
        ).pack(side="right")
        return _reg_text(key, t, initial)

    def _gfx_field(label, key, initial="", prefix_note="", warn=""):
        """GFX drop zone - matches GfxDropZone component."""
        f = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        f.pack(fill="x", padx=14, pady=2)
        tk.Label(
            f,
            text=label.upper(),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
        ).pack(fill="x", pady=(0, 2))
        drop_outer = tk.Frame(
            f,
            bg=theme.BG_CARD,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        drop_outer.pack(fill="x")
        icon_lbl = tk.Label(
            drop_outer,
            text="🖼",
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 14),
        )
        icon_lbl.pack(side="left", padx=6, pady=5)
        sv = _sv(key, initial)
        ent = tk.Entry(
            drop_outer,
            textvariable=sv,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 10),
            relief="flat",
            highlightthickness=0,
        )
        ent.pack(side="left", fill="x", expand=True, ipady=4)
        tk.Label(
            drop_outer,
            text=tr("gfx.drag_drop_hint", "<- drag .dds/.png/.tga"),
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 7),
        ).pack(side="left", padx=3)

        def _browse():
            def _on_sel(gfx_key, path):
                sv.set(gfx_key)

            open_universal_gfx_browser(
                win,
                _on_sel,
                title=tr("gfx.browser_for", "GFX Browser - {label}", label=label),
                gfx_hints=["decisions", "ideas"],
                index=app.index,
                config=app.app_config,
            )

        tk.Button(
            drop_outer,
            text=tr("common.browse", "Browse"),
            command=_browse,
            bg=theme.BG_CARD,
            fg=theme.PURPLE,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=8,
            pady=4,
            highlightthickness=1,
            highlightbackground=theme.PURPLE_BD,
        ).pack(side="right", padx=4)

        def _on_drop(e):
            try:
                files = win.tk.splitlist(e.data)
                if files:
                    stem = os.path.splitext(os.path.basename(files[0]))[0]
                    sv.set("GFX_decision_" + stem)
                    drop_outer.configure(highlightbackground=theme.BORDER_G)
            except (OSError, ValueError, tk.TclError) as exc:
                get_logger("decision").debug("drop handling failed: %s", exc)

        try:
            register = getattr(
                drop_outer, "drop_target_register", lambda *_a, **_k: None
            )
            bind_dnd = getattr(drop_outer, "dnd_bind", lambda *_a, **_k: None)
            register("DND_Files")
            bind_dnd("<<Drop>>", _on_drop)
        except tk.TclError:
            pass
        if prefix_note:
            tk.Label(
                f,
                text="ℹ  " + prefix_note,
                bg=theme.BG_PANEL,
                fg=theme.TEAL,
                font=(theme.UI_FONT, 8),
                anchor="w",
                wraplength=380,
            ).pack(fill="x")
        if warn:
            tk.Label(
                f,
                text="⚠  " + warn,
                bg=theme.BG_PANEL,
                fg=theme.ORANGE,
                font=(theme.UI_FONT, 8),
                anchor="w",
                wraplength=380,
            ).pack(fill="x")

    def _type_badge(parent, text, fg, bg, bd):
        f = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=bd)
        f.pack(side="left", padx=(0, 6))
        tk.Label(
            f, text=text, bg=bg, fg=fg, font=(theme.UI_FONT, 9, "bold"), padx=6, pady=2
        ).pack()

    # ── collect current editor state back into data model ────────────────────
    def _safe_evar_get(v):
        """Safely read an evar widget value — returns None if widget destroyed."""
        try:
            if isinstance(v, tk.Text):
                return v.get("1.0", "end-1c") if v.winfo_exists() else None
            return v.get()
        except tk.TclError:
            return None

    def _collect():
        # Write back to the object the editor is CURRENTLY showing, tracked by
        # _editor_state — NOT sel. On a selection change sel already points at
        # the newly clicked item, so using it here would copy the on-screen
        # values into the wrong object and make edits "leak" to every decision.
        uid = _editor_state.get("uid")
        etype = _editor_state.get("type")
        if uid is None:
            return
        if etype == "cat":
            c = _get_cat(uid)
            if not c:
                return
            for k in (
                "cat_id",
                "loc_name",
                "loc_desc",
                "icon",
                "picture",
                "allowed",
                "visible",
                "priority",
                "map_state",
                "map_name",
                "map_zoom",
                "map_trigger",
                "scripted_gui",
            ):
                if k in _evars:
                    val = _safe_evar_get(_evars[k])
                    if val is not None:
                        c[k] = val
            for k in ("visible_when_empty", "on_map_area"):
                if k in _evars:
                    val = _safe_evar_get(_evars[k])
                    if val is not None:
                        c[k] = bool(val)
        elif etype == "dec":
            d = _get_dec(uid)
            if not d:
                return
            for k in (
                "dec_id",
                "loc_name",
                "loc_desc",
                "icon",
                "allowed",
                "visible",
                "available",
                "cost",
                "custom_cost_trigger",
                "custom_cost_text",
                "ai_hint_pp_cost",
                "cost_var",
                "cost_amount",
                "days_remove",
                "days_re_enable",
                "mission_timeout",
                "activation",
                "war_with_on_timeout",
                "targets",
                "target_array",
                "target_trigger",
                "target_root_trigger",
                "state_target_scope",
                "on_map_mode",
                "war_complete_tag",
                "war_remove_tag",
                "cancel_trigger",
                "modifier",
                "remove_trigger",
                "ai_will_do",
                "priority",
                "chain",
                "highlight_states",
            ):
                if k in _evars:
                    val = _safe_evar_get(_evars[k])
                    if val is not None:
                        d[k] = val
            for k in (
                "fire_only_once",
                "fixed_random_seed",
                "is_mission",
                "selectable_mission",
                "is_good",
                "targets_dynamic",
                "target_non_existing",
                "cancel_if_not_visible",
                "war_target_complete",
                "war_target_remove",
            ):
                if k in _evars:
                    val = _safe_evar_get(_evars[k])
                    if val is not None:
                        d[k] = bool(val)
            for k in ("cost_type", "targeted"):
                if k in _evars:
                    val = _safe_evar_get(_evars[k])
                    if val is not None:
                        d[k] = val
            for k in (
                "complete_effect",
                "remove_effect",
                "cancel_effect",
                "timeout_effect",
            ):
                if k in _evars:
                    val = _safe_evar_get(_evars[k])
                    if val is not None:
                        d[k] = val

    # ── BUILD CATEGORY EDITOR ────────────────────────────────────────────────
    def _delete_cat(uid):
        """Delete a category and all its decisions (with confirmation)."""
        c = _get_cat(uid)
        if not c:
            return
        n = len(_decs_for(uid))
        if n:
            msg = tr(
                "decision.dialog.delete_category.with_decisions",
                "Delete category '{name}' and its {count} decision(s)?",
                name=c["cat_id"],
                count=n,
            )
        else:
            msg = tr(
                "decision.dialog.delete_category.empty",
                "Delete category '{name}'?",
                name=c["cat_id"],
            )
        if not messagebox.askyesno(
            tr("decision.dialog.delete_category.title", "Delete Category"),
            msg,
            parent=win,
        ):
            return
        _collect()
        _snapshot()
        # dm_cats / dm_decs are closure-scoped lists — mutate in place
        dm_decs[:] = [d for d in dm_decs if d["cat_uid"] != uid]
        dm_cats[:] = [c for c in dm_cats if c["uid"] != uid]
        if dm_cats:
            sel["uid"] = dm_cats[0]["uid"]
            sel["type"] = "cat"
        else:
            sel["uid"] = None
            sel["type"] = None
        _rebuild_tree()
        _rebuild_editor()

    def _duplicate_cat(uid):
        """Duplicate a category with all its decisions."""
        _collect()
        _snapshot()
        c = _get_cat(uid)
        if not c:
            return
        nc = copy.deepcopy(c)
        nc["uid"] = str(uuid.uuid4())
        nc["cat_id"] = c["cat_id"] + "_copy"
        dm_cats.append(nc)
        for d in _decs_for(uid):
            new_dec = copy.deepcopy(d)
            new_dec["uid"] = str(uuid.uuid4())
            new_dec["cat_uid"] = nc["uid"]
            new_dec["dec_id"] = d["dec_id"] + "_copy"
            dm_decs.append(new_dec)
        sel["uid"] = nc["uid"]
        sel["type"] = "cat"
        _rebuild_tree()
        _rebuild_editor()

    def _delete_dec(uid):
        """Delete a single decision."""
        d = _get_dec(uid)
        if not d:
            return
        if not messagebox.askyesno(
            tr("decision.dialog.delete_decision.title", "Delete Decision"),
            tr(
                "decision.dialog.delete_decision.body",
                "Delete decision '{name}'?",
                name=d["dec_id"],
            ),
            parent=win,
        ):
            return
        _collect()
        _snapshot()
        cat_uid = d["cat_uid"]
        dm_decs[:] = [x for x in dm_decs if x["uid"] != uid]
        # Select sibling or parent cat
        siblings = _decs_for(cat_uid)
        if siblings:
            sel["uid"] = siblings[0]["uid"]
            sel["type"] = "dec"
        elif _get_cat(cat_uid):
            sel["uid"] = cat_uid
            sel["type"] = "cat"
        else:
            sel["uid"] = None
            sel["type"] = None
        _rebuild_tree()
        _rebuild_editor()

    def _duplicate_dec(uid):
        """Duplicate a decision."""
        _collect()
        _snapshot()
        d = _get_dec(uid)
        if not d:
            return
        new_dec = copy.deepcopy(d)
        new_dec["uid"] = str(uuid.uuid4())
        new_dec["dec_id"] = d["dec_id"] + "_copy"
        dm_decs.append(new_dec)
        sel["uid"] = new_dec["uid"]
        sel["type"] = "dec"
        _rebuild_tree()
        _rebuild_editor()

    def _build_cat_editor(cat):
        mid_hdr.config(
            text=tr("decision.category_properties_header", "  CATEGORY PROPERTIES")
        )
        tk.Label(mid_frm, text="", bg=theme.BG_PANEL, height=1).pack()
        # type badge + id + action buttons
        top = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        top.pack(fill="x", padx=14, pady=(4, 8))
        _type_badge(top, "CATEGORY", theme.GOLD, theme.YELLOW_BG, theme.YELLOW_BD)
        tk.Label(
            top,
            text=cat["cat_id"],
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11),
        ).pack(side="left")
        # Delete + Duplicate buttons (right-aligned)
        tk.Button(
            top,
            text=tr("common.duplicate", "Duplicate"),
            command=lambda: _duplicate_cat(cat["uid"]),
            bg=theme.BG_CARD,
            fg=theme.TEAL,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=6,
            pady=2,
        ).pack(side="right", padx=(4, 0))
        tk.Button(
            top,
            text=tr("common.delete", "Delete"),
            command=lambda: _delete_cat(cat["uid"]),
            bg=theme.BG_CARD,
            fg=theme.RED,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=6,
            pady=2,
        ).pack(side="right", padx=(4, 0))

        _sec(tr("decision.section.identity", "Identity"), theme.GOLD)
        _field(
            tr("decision.field.category_id", "Category ID"),
            _sv("cat_id", cat["cat_id"]),
            mono=True,
            hint=tr(
                "decision.hint.category_id",
                "Used in decisions files:  my_category = { ... }",
            ),
        )
        _field(
            tr("decision.field.display_name_loc", "Display Name (localisation)"),
            _sv("loc_name", cat["loc_name"]),
            hint=tr(
                "decision.hint.loc_key_colour",
                "Loc key shown in-game. Use §Y...§! for colour.",
            ),
        )
        _field(
            tr("decision.field.description_loc", "Description (localisation)"),
            _sv("loc_desc", cat["loc_desc"]),
            hint=tr(
                "decision.hint.category_tooltip",
                "Tooltip text shown when hovering the category.",
            ),
        )

        _sec(
            tr("decision.section.gfx_icon_picture", "GFX - Icon + Picture"),
            theme.PURPLE,
        )
        _gfx_field(
            tr("common.icon", "Icon"),
            "icon",
            cat["icon"],
            prefix_note=tr(
                "decision.note.category_icon_prefix",
                "Auto-prefixed → GFX_decision_category_<n>  "
                "(or use full GFX_ name directly)",
            ),
        )
        _gfx_field(
            tr(
                "decision.field.picture_category_detail",
                "Picture (category detail panel)",
            ),
            "picture",
            cat["picture"],
            warn=tr(
                "decision.warn.category_picture",
                "Picture only renders if a localisation description is set above",
            ),
        )
        # Visual placement button
        prow = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        prow.pack(fill="x", padx=14, pady=(4, 2))
        tk.Button(
            prow,
            text=tr("gfx_placement.open_visual_editor", "Visual Placement Editor ->"),
            command=lambda c=cat: _open_placement_cat(c),
            bg=theme.YELLOW_BG,
            fg=theme.GOLD,
            relief="flat",
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            padx=10,
            pady=5,
            highlightthickness=1,
            highlightbackground=theme.YELLOW_BD,
        ).pack(side="left")

        _sec(tr("decision.section.triggers", "Triggers"), theme.TEAL)
        _triggerblock(
            tr(
                "decision.field.allowed_category",
                "allowed  (checked ONCE at game start)",
            ),
            "allowed",
            cat["allowed"],
            hint=tr("decision.tag.once_only", "once-only"),
        )
        _triggerblock(
            tr("decision.field.visible_category", "visible  (checked every frame)"),
            "visible",
            cat["visible"],
            hint=tr("decision.tag.per_frame", "per-frame"),
        )

        _sec(tr("decision.section.options", "Options"), theme.BLUE)
        _field(
            tr("decision.field.priority", "Priority"),
            _sv("priority", cat["priority"]),
            mono=True,
            hint=tr(
                "decision.hint.category_priority",
                "Higher = closer to top.  Default = 1",
            ),
        )
        _toggle(
            tr(
                "decision.toggle.visible_when_empty",
                "visible_when_empty — show category even with no visible decisions",
            ),
            _bv("visible_when_empty", cat["visible_when_empty"]),
        )
        on_map_v = _bv("on_map_area", cat["on_map_area"])
        _toggle(
            tr(
                "decision.toggle.on_map_area",
                "on_map_area — camera move button at top of list",
            ),
            on_map_v,
        )
        _field(
            tr("decision.field.scripted_gui", "Scripted GUI"),
            _sv("scripted_gui", _generators._strip_val(cat["scripted_gui"])),
            mono=True,
            hint=tr(
                "decision.hint.scripted_gui",
                "Name of a scripted GUI to show inside the category",
            ),
        )

        map_host = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        map_host.pack(fill="x")

        def _toggle_map(*_):
            for w in map_host.winfo_children():
                w.destroy()
            if not on_map_v.get():
                return
            cf = tk.Frame(
                map_host,
                bg=theme.BG_CARD,
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
            )
            cf.pack(fill="x", padx=14, pady=4)
            tk.Label(
                cf,
                text=tr("decision.section.on_map_area_config", "  ON MAP AREA CONFIG"),
                bg=theme.BG_CARD,
                fg=theme.TEAL,
                font=(theme.UI_FONT, 9, "bold"),
                pady=4,
                anchor="w",
            ).pack(fill="x")
            for lbl2, k2, dflt2, ht2 in [
                ("Target state", "map_state", cat["map_state"], "state ID"),
                ("Name (loc key)", "map_name", cat["map_name"], "localisation key"),
                (
                    "Zoom level",
                    "map_zoom",
                    cat["map_zoom"],
                    "50–3000  (lower = more zoomed in)",
                ),
            ]:
                r2 = tk.Frame(cf, bg=theme.BG_CARD)
                r2.pack(fill="x", padx=8, pady=1)
                tk.Label(
                    r2,
                    text=lbl2.upper(),
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                    anchor="w",
                ).pack(fill="x")
                tk.Entry(
                    r2,
                    textvariable=_sv(k2, dflt2),
                    bg=theme.BG_DARK,
                    fg=theme.TEXT,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                ).pack(fill="x", ipady=3, pady=(2, 4))
                if ht2:
                    tk.Label(
                        r2,
                        text=ht2,
                        bg=theme.BG_CARD,
                        fg=theme.TEXT_DIM,
                        font=(theme.UI_FONT, 8, "italic"),
                    ).pack(fill="x")
            tk.Label(
                cf,
                text="  TARGET_ROOT_TRIGGER",
                bg=theme.BG_CARD,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8),
                anchor="w",
                padx=8,
            ).pack(fill="x")
            mt = tk.Text(
                cf,
                bg=theme.BG_DARK,
                fg=theme.GREEN,
                insertbackground=theme.BLUE,
                font=(theme.MONO_FONT, 9),
                relief="flat",
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
                height=2,
                wrap="none",
            )
            mt.pack(fill="x", padx=8, pady=(2, 6))
            _reg_text("map_trigger", mt, cat.get("map_trigger", ""))

        on_map_v.trace_add("write", _toggle_map)
        _toggle_map()

    # ── BUILD DECISION EDITOR ────────────────────────────────────────────────
    def _build_dec_editor(dec):
        mid_hdr.config(text=tr("decision.properties_header", "  DECISION PROPERTIES"))
        tk.Label(mid_frm, text="", bg=theme.BG_PANEL, height=1).pack()
        # type badge row — DECISION + tags
        top = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        top.pack(fill="x", padx=14, pady=(4, 8))
        _type_badge(top, "DECISION", theme.BLUE, theme.BLUE_BG, theme.BLUE_BD)
        if dec["targeted"] != "none":
            _type_badge(top, "TARGETED", theme.TEAL, theme.CYAN_BG, theme.CYAN_BD)
        if dec["is_mission"]:
            _type_badge(top, "MISSION", theme.PURPLE, theme.PURPLE_BG, theme.PURPLE_BD)
        if dec["fire_only_once"]:
            _type_badge(top, "ONCE", theme.ORANGE, theme.ORANGE_BG, theme.ORANGE_BD)
        tk.Label(
            top,
            text=dec["dec_id"],
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11),
        ).pack(side="left")
        tk.Button(
            top,
            text=tr("common.duplicate", "Duplicate"),
            command=lambda: _duplicate_dec(dec["uid"]),
            bg=theme.BG_CARD,
            fg=theme.TEAL,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=6,
            pady=2,
        ).pack(side="right", padx=(4, 0))
        tk.Button(
            top,
            text=tr("common.delete", "Delete"),
            command=lambda: _delete_dec(dec["uid"]),
            bg=theme.BG_CARD,
            fg=theme.RED,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=6,
            pady=2,
        ).pack(side="right", padx=(4, 0))

        _sec(tr("decision.section.identity", "Identity"), theme.GOLD)
        _field(
            tr("decision.field.decision_id", "Decision ID"),
            _sv("dec_id", dec["dec_id"]),
            mono=True,
            hint=tr("decision.hint.decision_id", "Unique key, e.g. TAG_my_decision"),
        )
        _field(
            tr("decision.field.display_name_loc", "Display Name (localisation)"),
            _sv("loc_name", dec["loc_name"]),
            hint=tr(
                "decision.hint.loc_key_colour",
                "Loc key shown in-game. Use §Y...§! for colour.",
            ),
        )
        _field(
            tr(
                "decision.field.description_loc_optional",
                "Description (localisation, optional)",
            ),
            _sv("loc_desc", dec.get("loc_desc", "")),
        )
        _gfx_field(
            tr("common.icon", "Icon"),
            "icon",
            dec["icon"],
            prefix_note=tr(
                "decision.note.decision_icon_prefix",
                "Auto-prefixed → GFX_decision_<n>  (or full GFX_ name). "
                "Supports conditional icon blocks.",
            ),
        )
        _field(
            tr("decision.field.chain_group", "Chain / group tag (visual only)"),
            _sv("chain", dec["chain"]),
            mono=True,
        )

        _sec(tr("decision.section.triggers", "Triggers"), theme.TEAL)
        _triggerblock(
            tr(
                "decision.field.allowed_decision",
                "allowed  (once-only at game start)",
            ),
            "allowed",
            dec["allowed"],
            hint=tr("decision.tag.once_only", "once-only"),
        )
        _triggerblock(
            tr(
                "decision.field.visible_decision",
                "visible  (per-frame — makes decision show)",
            ),
            "visible",
            dec["visible"],
            hint=tr("decision.tag.per_frame", "per-frame"),
        )
        _triggerblock(
            tr(
                "decision.field.available_decision",
                "available  (per-frame — enables or greys out)",
            ),
            "available",
            dec["available"],
            hint=tr("decision.tag.per_frame", "per-frame"),
        )

        _sec(tr("decision.section.cost", "Cost"), theme.BLUE)
        use_custom_v = tk.BooleanVar(value=(dec["cost_type"] != "pp"))
        _evars["_use_custom"] = use_custom_v
        _toggle(
            tr("decision.toggle.custom_cost", "Use custom cost (non-PP cost)"),
            use_custom_v,
            hint_tag=tr("decision.tag.visual_only", "visual only"),
        )

        cost_host = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        cost_host.pack(fill="x")

        def _rebuild_cost(*_):
            if not cost_host.winfo_exists():
                return
            for w in cost_host.winfo_children():
                w.destroy()
            if not use_custom_v.get():
                _evars["cost_type"] = tk.StringVar(value="pp")
                # inline field inside cost_host
                cf = tk.Frame(cost_host, bg=theme.BG_PANEL)
                cf.pack(fill="x", padx=14, pady=2)
                tk.Label(
                    cf,
                    text=tr("decision.cost_pp", "COST (POLITICAL POWER)"),
                    bg=theme.BG_PANEL,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                ).pack(fill="x")
                sv2 = _sv("cost", dec["cost"])
                tk.Entry(
                    cf,
                    textvariable=sv2,
                    bg=theme.BG_CARD,
                    fg=theme.TEXT,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 10),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                ).pack(fill="x", ipady=4, pady=(2, 0))
                tk.Label(
                    cf,
                    text=tr("decision.cost_hint", "Can be a variable.  Default = 0"),
                    bg=theme.BG_PANEL,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8, "italic"),
                ).pack(fill="x")
            else:
                _evars["cost_type"] = tk.StringVar(value="custom")
                cf = tk.Frame(
                    cost_host,
                    bg=theme.BG_CARD,
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                )
                cf.pack(fill="x", padx=14, pady=4)
                # build trigger block inside card
                tk.Label(
                    cf,
                    text="CUSTOM_COST_TRIGGER",
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                    padx=4,
                ).pack(fill="x", pady=(4, 0))
                ct = tk.Text(
                    cf,
                    bg=theme.BG_DARK,
                    fg=theme.GREEN,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                    height=2,
                    wrap="none",
                )
                ct.pack(fill="x", padx=4, pady=2)
                _reg_text("custom_cost_trigger", ct, dec["custom_cost_trigger"])
                for lbl2, k2, dflt2, ht2 in [
                    (
                        tr(
                            "decision.field.custom_cost_text",
                            "custom_cost_text (loc key)",
                        ),
                        "custom_cost_text",
                        dec["custom_cost_text"],
                        "",
                    ),
                    (
                        "ai_hint_pp_cost",
                        "ai_hint_pp_cost",
                        dec["ai_hint_pp_cost"],
                        tr(
                            "decision.hint.ai_hint_pp_cost",
                            "Tell AI how much PP to save (optional)",
                        ),
                    ),
                ]:
                    r2 = tk.Frame(cf, bg=theme.BG_CARD)
                    r2.pack(fill="x", padx=4, pady=1)
                    tk.Label(
                        r2,
                        text=lbl2.upper(),
                        bg=theme.BG_CARD,
                        fg=theme.TEXT_DIM,
                        font=(theme.UI_FONT, 8),
                    ).pack(fill="x")
                    tk.Entry(
                        r2,
                        textvariable=_sv(k2, dflt2),
                        bg=theme.BG_DARK,
                        fg=theme.TEXT,
                        insertbackground=theme.BLUE,
                        font=(theme.MONO_FONT, 9),
                        relief="flat",
                        highlightthickness=1,
                        highlightbackground=theme.BORDER_G,
                    ).pack(fill="x", ipady=3, pady=(2, 4))
                    if ht2:
                        tk.Label(
                            r2,
                            text=ht2,
                            bg=theme.BG_CARD,
                            fg=theme.TEXT_DIM,
                            font=(theme.UI_FONT, 8, "italic"),
                        ).pack(fill="x")
                # warning banner inside card
                wb = tk.Frame(
                    cf,
                    bg=theme.ORANGE_BG,
                    highlightthickness=1,
                    highlightbackground=theme.ORANGE_BD,
                )
                wb.pack(fill="x", padx=4, pady=(2, 6))
                tk.Label(
                    wb,
                    text=tr(
                        "decision.warn.custom_cost",
                        "⚠ Custom cost does NOT deduct anything automatically —\n"
                        "add hidden_effect in complete_effect to subtract manually",
                    ),
                    bg=theme.ORANGE_BG,
                    fg=theme.ORANGE,
                    font=(theme.UI_FONT, 8),
                    justify="left",
                    padx=6,
                    pady=4,
                ).pack(fill="x")

        use_custom_v.trace_add("write", _rebuild_cost)
        _rebuild_cost()

        _sec(tr("decision.section.timer", "Timer"), theme.PURPLE)
        _field(
            tr(
                "decision.field.days_remove",
                "days_remove  (-1 = never auto-removes, blank = no timer)",
            ),
            _sv("days_remove", dec["days_remove"]),
            mono=True,
        )
        _field(
            tr(
                "decision.field.days_re_enable",
                "days_re_enable  (cooldown, blank = next day)",
            ),
            _sv("days_re_enable", dec["days_re_enable"]),
            mono=True,
        )
        _toggle(
            tr(
                "decision.toggle.fire_only_once",
                "fire_only_once — disappears after first use",
            ),
            _bv("fire_only_once", dec["fire_only_once"]),
        )
        _toggle(
            tr(
                "decision.toggle.fixed_random_seed",
                "fixed_random_seed — same random result each use (default ON)",
            ),
            _bv("fixed_random_seed", dec["fixed_random_seed"]),
        )

        _sec(tr("decision.section.mission_mode", "Mission Mode"), theme.PURPLE)
        miss_v = _bv("is_mission", dec["is_mission"])
        _evars["_is_mission"] = miss_v
        _toggle(
            tr(
                "decision.toggle.mission_mode",
                "Turn into a MISSION (adds days_mission_timeout)",
            ),
            miss_v,
        )
        miss_host = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        miss_host.pack(fill="x")

        def _rebuild_mission(*_):
            if not miss_host.winfo_exists():
                return
            for w in miss_host.winfo_children():
                w.destroy()
            if not miss_v.get():
                return
            cf = tk.Frame(
                miss_host,
                bg=theme.BG_CARD,
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
            )
            cf.pack(fill="x", padx=14, pady=4)
            # fields inside card
            for lbl2, k2, dflt2 in [
                ("days_mission_timeout", "mission_timeout", dec["mission_timeout"]),
            ]:
                r2 = tk.Frame(cf, bg=theme.BG_CARD)
                r2.pack(fill="x", padx=6, pady=2)
                tk.Label(
                    r2,
                    text=lbl2.upper(),
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                ).pack(fill="x")
                tk.Entry(
                    r2,
                    textvariable=_sv(k2, dflt2),
                    bg=theme.BG_DARK,
                    fg=theme.TEXT,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                ).pack(fill="x", ipady=3, pady=(2, 4))

            def _mtoggle(lbl3, k3, v3):
                rr = tk.Frame(cf, bg=theme.BG_CARD)
                rr.pack(fill="x", padx=6, pady=1)
                bv2 = _bv(k3, v3)
                tk.Checkbutton(
                    rr,
                    variable=bv2,
                    bg=theme.BG_CARD,
                    activebackground=theme.BG_CARD,
                    selectcolor=theme.GREEN,
                    font=(theme.UI_FONT, 9),
                    cursor="hand2",
                ).pack(side="left")
                tk.Label(
                    rr,
                    text=lbl3,
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 9),
                ).pack(side="left")

            _mtoggle(
                tr(
                    "decision.toggle.selectable_mission",
                    "selectable_mission - player must click to activate",
                ),
                "selectable_mission",
                dec["selectable_mission"],
            )
            _mtoggle(
                tr(
                    "decision.toggle.is_good",
                    "is_good - swaps tooltip to show 'Effects when failed'",
                ),
                "is_good",
                dec["is_good"],
            )
            # activation trigger
            tk.Label(
                cf,
                text=tr(
                    "decision.field.activation",
                    "ACTIVATION  (REPLACES VISIBLE - CHECKED DAILY)",
                ),
                bg=theme.BG_CARD,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8),
                padx=6,
            ).pack(fill="x", pady=(4, 0))
            at = tk.Text(
                cf,
                bg=theme.BG_DARK,
                fg=theme.GREEN,
                insertbackground=theme.BLUE,
                font=(theme.MONO_FONT, 9),
                relief="flat",
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
                height=2,
                wrap="none",
            )
            at.pack(fill="x", padx=6, pady=2)
            _reg_text("activation", at, dec["activation"])
            # warning
            wb2 = tk.Frame(
                cf,
                bg=theme.ORANGE_BG,
                highlightthickness=1,
                highlightbackground=theme.ORANGE_BD,
            )
            wb2.pack(fill="x", padx=6, pady=(0, 2))
            tk.Label(
                wb2,
                text=tr(
                    "decision.warn.mission_visible",
                    "⚠ visible = {} does NOTHING in missions — use activation instead",
                ),
                bg=theme.ORANGE_BG,
                fg=theme.ORANGE,
                font=(theme.UI_FONT, 8),
                padx=4,
                pady=3,
            ).pack(fill="x")
            # timeout_effect
            tk.Label(
                cf,
                text=tr(
                    "decision.field.timeout_effect",
                    "TIMEOUT_EFFECT  (FIRES IF TIMER RUNS OUT)",
                ),
                bg=theme.BG_CARD,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8),
                padx=6,
            ).pack(fill="x", pady=(4, 0))
            te = tk.Text(
                cf,
                bg=theme.BG_DARK,
                fg=theme.GREEN,
                insertbackground=theme.BLUE,
                font=(theme.MONO_FONT, 9),
                relief="flat",
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
                height=2,
                wrap="none",
            )
            te.pack(fill="x", padx=6, pady=(2, 6))
            _reg_text("timeout_effect", te, dec.get("timeout_effect", ""))

        miss_v.trace_add("write", _rebuild_mission)
        _rebuild_mission()

        _sec(tr("decision.section.targeting", "Targeting"), theme.TEAL)
        tgt_country_v = tk.BooleanVar(value=(dec["targeted"] == "country"))
        tgt_state_v = tk.BooleanVar(value=(dec["targeted"] == "state"))
        _evars["_tgt_country"] = tgt_country_v
        _evars["_tgt_state"] = tgt_state_v

        def _on_tgt_country(*_):
            if tgt_country_v.get():
                tgt_state_v.set(False)
            _sync_targeted()

        def _on_tgt_state(*_):
            if tgt_state_v.get():
                tgt_country_v.set(False)
            _sync_targeted()

        def _sync_targeted():
            if tgt_country_v.get():
                _evars["targeted"] = tk.StringVar(value="country")
            elif tgt_state_v.get():
                _evars["targeted"] = tk.StringVar(value="state")
            else:
                _evars["targeted"] = tk.StringVar(value="none")
            _rebuild_tgt()

        row_tgt = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        row_tgt.pack(fill="x", padx=14, pady=3)
        tk.Checkbutton(
            row_tgt,
            variable=tgt_country_v,
            bg=theme.BG_PANEL,
            activebackground=theme.BG_PANEL,
            selectcolor=theme.GREEN,
            font=(theme.UI_FONT, 9),
            cursor="hand2",
        ).pack(side="left")
        tk.Label(
            row_tgt,
            text=tr(
                "decision.targeted_country", "Targeted decision (FROM = target country)"
            ),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(side="left")
        tgt_country_v.trace_add("write", _on_tgt_country)
        row_tst = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        row_tst.pack(fill="x", padx=14, pady=3)
        tk.Checkbutton(
            row_tst,
            variable=tgt_state_v,
            bg=theme.BG_PANEL,
            activebackground=theme.BG_PANEL,
            selectcolor=theme.GREEN,
            font=(theme.UI_FONT, 9),
            cursor="hand2",
        ).pack(side="left")
        tk.Label(
            row_tst,
            text=tr("decision.targeted_state", "State targeted (FROM = target state)"),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(side="left")
        tgt_state_v.trace_add("write", _on_tgt_state)

        tgt_host = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        tgt_host.pack(fill="x")
        tgt_sub_tab = tk.StringVar(value="countries")

        def _rebuild_tgt(*_):
            if not tgt_host.winfo_exists():
                return
            for w in tgt_host.winfo_children():
                w.destroy()
            targeted = (
                "country"
                if tgt_country_v.get()
                else ("state" if tgt_state_v.get() else "none")
            )
            _evars["targeted"] = tk.StringVar(value=targeted)
            if targeted == "none":
                # standard war warnings card
                cf = tk.Frame(
                    tgt_host,
                    bg=theme.BG_CARD,
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                )
                cf.pack(fill="x", padx=14, pady=4)
                war_c_v = _bv("war_target_complete", dec["war_complete_tag"] != "")
                war_r_v = _bv("war_target_remove", dec["war_remove_tag"] != "")

                def _mtog2(lbl3, bv2, parent=cf):
                    rr = tk.Frame(parent, bg=theme.BG_CARD)
                    rr.pack(fill="x", padx=6, pady=1)
                    tk.Checkbutton(
                        rr,
                        variable=bv2,
                        bg=theme.BG_CARD,
                        activebackground=theme.BG_CARD,
                        selectcolor=theme.GREEN,
                        font=(theme.UI_FONT, 9),
                        cursor="hand2",
                    ).pack(side="left")
                    tk.Label(
                        rr,
                        text=lbl3,
                        bg=theme.BG_CARD,
                        fg=theme.TEXT_DIM,
                        font=(theme.UI_FONT, 9),
                    ).pack(side="left")

                _mtog2("war_with_on_complete = TAG", war_c_v)
                _mtog2("war_with_on_remove = TAG", war_r_v)
                war_host = tk.Frame(cf, bg=theme.BG_CARD)
                war_host.pack(fill="x", padx=6, pady=(0, 4))

                def _rebuild_war_tag(*_):
                    if not war_host.winfo_exists():
                        return
                    for w in war_host.winfo_children():
                        w.destroy()
                    if war_c_v.get() or war_r_v.get():
                        rr2 = tk.Frame(war_host, bg=theme.BG_CARD)
                        rr2.pack(fill="x", pady=1)
                        tk.Label(
                            rr2,
                            text=tr("decision.field.target_tag", "TARGET TAG"),
                            bg=theme.BG_CARD,
                            fg=theme.TEXT_DIM,
                            font=(theme.UI_FONT, 8),
                        ).pack(fill="x")
                        tk.Entry(
                            rr2,
                            textvariable=_sv(
                                "war_complete_tag", dec["war_complete_tag"]
                            ),
                            bg=theme.BG_DARK,
                            fg=theme.TEXT,
                            insertbackground=theme.BLUE,
                            font=(theme.MONO_FONT, 9),
                            relief="flat",
                            highlightthickness=1,
                            highlightbackground=theme.BORDER_G,
                        ).pack(fill="x", ipady=3, pady=(2, 4))

                war_c_v.trace_add("write", _rebuild_war_tag)
                war_r_v.trace_add("write", _rebuild_war_tag)
                _rebuild_war_tag()
                return
            # targeted card
            cf = tk.Frame(
                tgt_host,
                bg=theme.BG_CARD,
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
            )
            cf.pack(fill="x", padx=14, pady=4)
            # sub-tab row: targets={} | target_array | target_trigger
            tab_row = tk.Frame(cf, bg=theme.BG_CARD)
            tab_row.pack(fill="x", padx=6, pady=6)
            TABS = [
                ("countries", "targets = {}"),
                ("array", "target_array"),
                ("trigger", "target_trigger"),
            ]
            for tid2, tlbl2 in TABS:
                is_active = tgt_sub_tab.get() == tid2
                fb = tk.Frame(
                    tab_row,
                    bg=theme.BLUE_BG if is_active else theme.BG_CARD,
                    highlightthickness=1,
                    highlightbackground=theme.BLUE_BD if is_active else theme.BORDER_G,
                )
                fb.pack(side="left", padx=(0, 4))

                def _mktab2(t=tid2):
                    tgt_sub_tab.set(t)
                    _rebuild_tgt()

                tk.Button(
                    fb,
                    text=tlbl2,
                    command=_mktab2,
                    bg=theme.BLUE_BG if is_active else theme.BG_CARD,
                    fg=theme.BLUE if is_active else theme.TEXT_DIM,
                    relief="flat",
                    font=(theme.UI_FONT, 9),
                    cursor="hand2",
                    padx=8,
                    pady=3,
                ).pack()
            # sub-tab content
            sub = tgt_sub_tab.get()
            if sub == "countries":
                r2 = tk.Frame(cf, bg=theme.BG_CARD)
                r2.pack(fill="x", padx=6, pady=2)
                tk.Label(
                    r2,
                    text="TARGETS = { TAG TAG TAG ... }",
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                ).pack(fill="x")
                tk.Entry(
                    r2,
                    textvariable=_sv("targets", dec["targets"]),
                    bg=theme.BG_DARK,
                    fg=theme.TEXT,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                ).pack(fill="x", ipady=3, pady=(2, 4))

                def _mtog3(lbl3, k3, v3):
                    rr = tk.Frame(cf, bg=theme.BG_CARD)
                    rr.pack(fill="x", padx=6, pady=1)
                    bv2 = _bv(k3, v3)
                    tk.Checkbutton(
                        rr,
                        variable=bv2,
                        bg=theme.BG_CARD,
                        activebackground=theme.BG_CARD,
                        selectcolor=theme.GREEN,
                        font=(theme.UI_FONT, 9),
                        cursor="hand2",
                    ).pack(side="left")
                    tk.Label(
                        rr,
                        text=lbl3,
                        bg=theme.BG_CARD,
                        fg=theme.TEXT_DIM,
                        font=(theme.UI_FONT, 9),
                    ).pack(side="left")

                _mtog3(
                    tr(
                        "decision.toggle.targets_dynamic",
                        "targets_dynamic — include civil war / dynamic countries",
                    ),
                    "targets_dynamic",
                    dec["targets_dynamic"],
                )
                _mtog3(
                    tr(
                        "decision.toggle.target_non_existing",
                        "target_non_existing — allow non-existing countries",
                    ),
                    "target_non_existing",
                    dec["target_non_existing"],
                )
            elif sub == "array":
                r2 = tk.Frame(cf, bg=theme.BG_CARD)
                r2.pack(fill="x", padx=6, pady=2)
                tk.Label(
                    r2,
                    text=tr(
                        "decision.field.target_array", "TARGET_ARRAY (GAME ARRAY NAME)"
                    ),
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                ).pack(fill="x")
                tk.Entry(
                    r2,
                    textvariable=_sv("target_array", dec["target_array"]),
                    bg=theme.BG_DARK,
                    fg=theme.TEXT,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                ).pack(fill="x", ipady=3, pady=(2, 4))
                tk.Label(
                    r2,
                    text=tr(
                        "decision.hint.target_array",
                        "e.g. enemies, allies, controlled_states",
                    ),
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8, "italic"),
                ).pack(fill="x")
            else:  # trigger
                tk.Label(
                    cf,
                    text=tr(
                        "decision.field.target_trigger",
                        "TARGET_TRIGGER  (ROOT = DECIDER, FROM = TARGET)",
                    ),
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                    padx=6,
                ).pack(fill="x", pady=(4, 0))
                tt = tk.Text(
                    cf,
                    bg=theme.BG_DARK,
                    fg=theme.GREEN,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                    height=3,
                    wrap="none",
                )
                tt.pack(fill="x", padx=6, pady=(2, 4))
                _reg_text("target_trigger", tt, dec["target_trigger"])
            # target_root_trigger always visible
            tk.Label(
                cf,
                text=tr(
                    "decision.field.target_root_trigger",
                    "TARGET_ROOT_TRIGGER  "
                    "(ROOT ONLY — RUNS BEFORE TARGET_TRIGGER FOR PERFORMANCE)",
                ),
                bg=theme.BG_CARD,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 7),
                padx=6,
                wraplength=380,
            ).pack(fill="x", pady=(6, 0))
            rt = tk.Text(
                cf,
                bg=theme.BG_DARK,
                fg=theme.GREEN,
                insertbackground=theme.BLUE,
                font=(theme.MONO_FONT, 9),
                relief="flat",
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
                height=2,
                wrap="none",
            )
            rt.pack(fill="x", padx=6, pady=(2, 4))
            _reg_text("target_root_trigger", rt, dec["target_root_trigger"])
            if targeted == "state":
                r3 = tk.Frame(cf, bg=theme.BG_CARD)
                r3.pack(fill="x", padx=6, pady=2)
                tk.Label(
                    r3,
                    text=tr("decision.field.state_target_scope", "STATE_TARGET SCOPE"),
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                ).pack(fill="x")
                scope_opts = [
                    "yes",
                    "any_owned_state",
                    "any_controlled_state",
                    "any",
                    "europe",
                    "africa",
                    "north_america",
                    "south_america",
                    "asia",
                    "oceania",
                    "middle_east",
                ]
                sv_scope = _sv("state_target_scope", dec["state_target_scope"])
                om = tk.OptionMenu(r3, sv_scope, *scope_opts)
                om.config(
                    bg=theme.BG_DARK,
                    fg=theme.TEXT,
                    activebackground=theme.BORDER_G,
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                    font=(theme.MONO_FONT, 9),
                )
                om["menu"].config(bg=theme.BG_DARK, fg=theme.TEXT)
                om.pack(fill="x", pady=2)
                tk.Label(
                    r3,
                    text="any / any_owned_state / any_controlled_state / europe / africa ...",
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8, "italic"),
                ).pack(fill="x")
                r4 = tk.Frame(cf, bg=theme.BG_CARD)
                r4.pack(fill="x", padx=6, pady=2)
                tk.Label(
                    r4,
                    text="ON_MAP_MODE",
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                ).pack(fill="x")
                mode_opts = ["map_only", "decision_view_only", "map_and_decisions_view"]
                sv_mode = _sv("on_map_mode", dec["on_map_mode"])
                om2 = tk.OptionMenu(r4, sv_mode, *mode_opts)
                om2.config(
                    bg=theme.BG_DARK,
                    fg=theme.TEXT,
                    activebackground=theme.BORDER_G,
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                    font=(theme.MONO_FONT, 9),
                )
                om2["menu"].config(bg=theme.BG_DARK, fg=theme.TEXT)
                om2.pack(fill="x", pady=2)
            # war warnings (targeted)
            tk.Label(
                cf,
                text=tr(
                    "decision.field.war_warnings_targeted", "WAR WARNINGS (TARGETED)"
                ),
                bg=theme.BG_CARD,
                fg=theme.RED,
                font=(theme.UI_FONT, 9, "bold"),
                padx=6,
                pady="8 2",
            ).pack(fill="x")

            def _wt(lbl3, k3, v3):
                rr = tk.Frame(cf, bg=theme.BG_CARD)
                rr.pack(fill="x", padx=6, pady=1)
                bv2 = _bv(k3, v3)
                tk.Checkbutton(
                    rr,
                    variable=bv2,
                    bg=theme.BG_CARD,
                    activebackground=theme.BG_CARD,
                    selectcolor=theme.GREEN,
                    font=(theme.UI_FONT, 9),
                    cursor="hand2",
                ).pack(side="left")
                tk.Label(
                    rr,
                    text=lbl3,
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 9),
                ).pack(side="left")

            _wt(
                tr(
                    "decision.toggle.war_with_target_on_complete",
                    "war_with_target_on_complete — warn FROM on complete",
                ),
                "war_target_complete",
                dec["war_target_complete"],
            )
            _wt(
                tr(
                    "decision.toggle.war_with_target_on_remove",
                    "war_with_target_on_remove — warn FROM on remove",
                ),
                "war_target_remove",
                dec["war_target_remove"],
            )
            # small bottom pad
            tk.Label(cf, text="", bg=theme.BG_CARD, pady=3).pack()

        _rebuild_tgt()

        _sec(
            tr("decision.section.highlight_map", "Highlight States & Map Mode"),
            theme.TEAL,
        )
        tk.Label(
            mid_frm,
            text=tr(
                "decision.hint.highlight_map",
                "  Paste raw highlight_states block. For non-targeted decisions that show on map, also set on_map_mode.",
            ),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
            wraplength=380,
        ).pack(fill="x", padx=14)
        _triggerblock(
            tr(
                "decision.field.highlight_states",
                "highlight_states  (optional - highlights states on map)",
            ),
            "highlight_states",
            dec.get("highlight_states", ""),
            rows=3,
        )
        # on_map_mode for non-targeted decisions — store in the shared "on_map_mode" field
        _field(
            tr(
                "decision.field.on_map_mode",
                "on_map_mode  (non-targeted, e.g. map_and_decisions_view - leave blank to omit)",
            ),
            _sv("on_map_mode", dec.get("on_map_mode", "")),
            mono=True,
        )

        _sec(tr("decision.section.effects", "Effects"), theme.GREEN)
        _effectblock(
            tr(
                "decision.field.complete_effect",
                "complete_effect  (fires immediately on selection)",
            ),
            "complete_effect",
            dec["complete_effect"],
            rows=4,
        )

        # timer effects — shown only when days_remove is set
        timer_host = tk.Frame(mid_frm, bg=theme.BG_PANEL)
        timer_host.pack(fill="x")

        def _rebuild_timer_fx(*_):
            if not timer_host.winfo_exists():
                return
            for w in timer_host.winfo_children():
                w.destroy()
            dr = _evars.get("days_remove")
            val = (dr.get() if isinstance(dr, tk.StringVar) else "") if dr else ""
            if not val.strip():
                return

            # these are rendered directly into mid_frm via helpers but we need a
            # sub-frame approach — inline build:
            def _sub_effectblock(lbl3, k3, v3, rows2=3):
                sf = tk.Frame(timer_host, bg=theme.BG_PANEL)
                sf.pack(fill="x", padx=14, pady=2)
                tk.Label(
                    sf,
                    text=lbl3.upper(),
                    bg=theme.BG_PANEL,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                ).pack(fill="x")
                t2 = tk.Text(
                    sf,
                    bg=theme.BG_CARD,
                    fg=theme.GREEN,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                    height=rows2,
                    wrap="none",
                    undo=True,
                )
                t2.pack(fill="x", pady=(2, 0))
                br2 = tk.Frame(sf, bg=theme.BG_PANEL)
                br2.pack(fill="x", pady=(2, 0))
                tk.Button(
                    br2,
                    text=tr("effect_picker.button", "+ Effect Picker"),
                    command=lambda tw=t2: open_effect_picker(win, tw),
                    bg=theme.BG_CARD,
                    fg=theme.BLUE,
                    relief="flat",
                    font=(theme.UI_FONT, 8),
                    cursor="hand2",
                    padx=8,
                    pady=2,
                    highlightthickness=1,
                    highlightbackground=theme.BLUE_BD,
                ).pack(side="right")
                _reg_text(k3, t2, v3)

            def _sub_trigblock(lbl3, k3, v3):
                sf = tk.Frame(timer_host, bg=theme.BG_PANEL)
                sf.pack(fill="x", padx=14, pady=2)
                tk.Label(
                    sf,
                    text=lbl3.upper(),
                    bg=theme.BG_PANEL,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8),
                ).pack(fill="x")
                t2 = tk.Text(
                    sf,
                    bg=theme.BG_CARD,
                    fg=theme.GREEN,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                    height=2,
                    wrap="none",
                    undo=True,
                )
                t2.pack(fill="x", pady=(2, 0))
                _reg_text(k3, t2, v3)

            def _sub_toggle2(lbl3, k3, v3):
                rr = tk.Frame(timer_host, bg=theme.BG_PANEL)
                rr.pack(fill="x", padx=14, pady=3)
                bv2 = _bv(k3, v3)
                tk.Checkbutton(
                    rr,
                    variable=bv2,
                    bg=theme.BG_PANEL,
                    activebackground=theme.BG_PANEL,
                    selectcolor=theme.GREEN,
                    font=(theme.UI_FONT, 9),
                    cursor="hand2",
                ).pack(side="left")
                tk.Label(
                    rr,
                    text=lbl3,
                    bg=theme.BG_PANEL,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 9),
                ).pack(side="left")

            _sub_effectblock(
                tr(
                    "decision.field.remove_effect",
                    "remove_effect  (fires when timer ends)",
                ),
                "remove_effect",
                dec["remove_effect"],
            )
            _sub_effectblock(
                tr(
                    "decision.field.cancel_effect",
                    "cancel_effect  (fires on early cancel, no remove_effect)",
                ),
                "cancel_effect",
                dec["cancel_effect"],
                rows2=2,
            )
            _sub_trigblock(
                tr(
                    "decision.field.cancel_trigger",
                    "cancel_trigger  (cancels timer without remove_effect)",
                ),
                "cancel_trigger",
                dec["cancel_trigger"],
            )
            _sub_toggle2(
                tr(
                    "decision.toggle.cancel_if_not_visible",
                    "cancel_if_not_visible - auto-cancel when not visible",
                ),
                "cancel_if_not_visible",
                dec["cancel_if_not_visible"],
            )
            _sub_effectblock(
                tr("decision.field.modifier", "modifier  (active during timer)"),
                "modifier",
                dec["modifier"],
                rows2=2,
            )
            _sub_trigblock(
                tr(
                    "decision.field.remove_trigger",
                    "remove_trigger  (instantly fires remove_effect)",
                ),
                "remove_trigger",
                dec["remove_trigger"],
            )

        if "days_remove" in _evars:
            _evars["days_remove"].trace_add("write", _rebuild_timer_fx)
        _rebuild_timer_fx()

        _sec(tr("decision.section.ai", "AI"), theme.ORANGE)
        # red warning banner
        rb = tk.Frame(
            mid_frm,
            bg=theme.RED_BG,
            highlightthickness=1,
            highlightbackground=theme.RED_BD,
        )
        rb.pack(fill="x", padx=14, pady=(0, 4))
        tk.Label(
            rb,
            text=tr(
                "decision.warning.ai_will_do_required",
                "AI will NEVER take this decision by default - ai_will_do is required",
            ),
            bg=theme.RED_BG,
            fg=theme.RED,
            font=(theme.UI_FONT, 9),
            padx=6,
            pady=4,
        ).pack(fill="x")
        _triggerblock(
            tr(
                "decision.field.ai_will_do",
                "ai_will_do  (MTTH block - base + modifier triggers)",
            ),
            "ai_will_do",
            dec["ai_will_do"],
            rows=3,
        )
        _field(
            tr("decision.field.priority_raw", "priority"),
            _sv("priority", dec["priority"]),
            mono=True,
            hint=tr(
                "decision.hint.ai_priority", "Higher = shown earlier in AI evaluation"
            ),
        )

    # ── rebuild_editor  (clears mid_frm and dispatches) ──────────────────────
    # Track what type is currently built so we know when to do a full rebuild
    _editor_state: dict[str, object] = {"type": None, "uid": None}

    def _rebuild_editor():
        # _collect() here saves the PREVIOUSLY shown object: _editor_state still
        # holds the old uid because we don't update it until the end of this
        # function (below), after the new editor is built.
        _collect()  # save current edits before switching
        uid = sel["uid"]
        new_type = sel["type"]
        obj = (
            _get_cat(uid)
            if new_type == "cat"
            else (_get_dec(uid) if new_type == "dec" else None)
        )

        for w in mid_frm.winfo_children():
            w.destroy()
        _evars.clear()
        if new_type == "cat" and obj:
            _build_cat_editor(obj)
        elif new_type == "dec" and obj:
            _build_dec_editor(obj)
        else:
            tk.Label(
                mid_frm,
                text=tr(
                    "decision.empty_selection",
                    "\n  Select a category or decision\n  from the tree on the left.",
                ),
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 10),
                justify="center",
            ).pack(pady=40)
        _editor_state["type"] = new_type
        _editor_state["uid"] = uid if obj else None
        layout.canvas.yview_moveto(0)
        if _rtab.get() == "preview":
            _rebuild_right()

    # ════════════════════════════════════════════════════════════════════════
    # RIGHT  ─ Preview / Chain / Code
    # ════════════════════════════════════════════════════════════════════════
    right_f = layout.preview

    # tab bar
    tab_bar = tk.Frame(right_f, bg=theme.BG_PANEL)
    tab_bar.pack(fill="x")
    _rtab = tk.StringVar(value="preview")
    _tab_btns = {}
    for tid, tlbl in [
        ("preview", tr("decision.tab.preview", "Preview")),
        ("chain", tr("decision.tab.chain_view", "Chain View")),
        ("code", tr("tab.code", "Code")),
    ]:

        def _mktab(t=tid):
            _rtab.set(t)
            _update_tab_styles()
            _rebuild_right()

        b = tk.Button(
            tab_bar,
            text=tlbl,
            command=_mktab,
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            relief="flat",
            font=(theme.UI_FONT, 10),
            cursor="hand2",
            padx=14,
            pady=8,
            bd=0,
        )
        b.pack(side="left")
        _tab_btns[tid] = b
    tk.Button(
        tab_bar,
        text=tr("common.refresh", "Refresh"),
        command=lambda: _rebuild_right(),
        bg=theme.BG_CARD,
        fg=theme.TEAL,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=8,
        pady=2,
        highlightthickness=1,
        highlightbackground=theme.TEAL,
    ).pack(side="right", padx=(0, 6), pady=4)
    tk.Label(
        tab_bar,
        text=tr("decision.preview.approximate_hint", "approximate in-game appearance"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "italic"),
    ).pack(side="right", padx=10)
    tk.Frame(tab_bar, bg=theme.BORDER_G, height=1).pack(side="bottom", fill="x")

    def _update_tab_styles():
        for tid2, b2 in _tab_btns.items():
            active = _rtab.get() == tid2
            b2.config(
                fg=theme.TEXT if active else theme.TEXT_DIM,
                bg=theme.BG_DARK if active else theme.BG_PANEL,
            )

    right_body = tk.Frame(right_f, bg=theme.BG_DARK)
    right_body.pack(fill="both", expand=True)

    _rr_job: list[str | None] = [None]

    def _rebuild_right():
        # Debounce: cancel pending rebuild and schedule new one 80ms out
        if _rr_job[0] is not None:
            try:
                win.after_cancel(_rr_job[0])
            except tk.TclError:
                pass

        def _do_rebuild():
            _rr_job[0] = None
            for w in right_body.winfo_children():
                w.destroy()
            t = _rtab.get()
            if t == "preview":
                _build_preview()
            elif t == "chain":
                _build_chain()
            elif t == "code":
                _build_code()
            _update_tab_styles()

        _rr_job[0] = win.after(80, _do_rebuild)

    # ── PREVIEW ──────────────────────────────────────────────────────────────
    # ── shared preview image cache: gfx_key -> PhotoImage|None ─────────────
    # Registered on app.wiz_img_caches near the top of this closure.

    _dds_supported = False
    if PILImage is not None:
        try:
            extensions = getattr(PILImage, "registered_extensions", lambda: {})()
            _dds_supported = "DDS" in str(extensions.get(".dds", "")).upper()
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            get_logger("decision").debug("dds check failed: %s", exc)
            _dds_supported = False

    def _to_photo(pil):
        tk_image = PILImageTk
        if tk_image is None:
            return None
        return tk_image.PhotoImage(pil)

    def _decode_dec_icon(gfx_key, size=24):
        if not gfx_key or PILImage is None:
            return None
        path = (
            app.index.decision_sprites.get(gfx_key)
            or app.index.idea_sprites.get(gfx_key)
            or app.index.sprites.get(gfx_key)
        )
        if not path:
            stem = gfx_key
            for pfx in ("GFX_decision_category_", "GFX_decision_", "GFX_idea_", "GFX_"):
                if gfx_key.startswith(pfx):
                    stem = gfx_key[len(pfx) :]
                    break
            if app.index.root:
                for sub in (
                    "gfx/interface/decisions",
                    "gfx/interface/decisions/categories",
                    "gfx/interface",
                    "gfx/interface/ideas",
                ):
                    path = find_catalog_image(
                        app.index.graphics_catalog,
                        os.path.join(app.index.root, sub.replace("/", os.sep)),
                        stem,
                        recursive=False,
                    )
                    if path:
                        break
                if not path:
                    path = find_catalog_image(
                        app.index.graphics_catalog,
                        os.path.join(app.index.root, "gfx", "interface", "decisions"),
                        stem,
                    )
        if path:
            candidates = [path]
            # If .dds fails, try .png/.tga with same stem
            stem_no_ext = os.path.splitext(path)[0]
            for ext in (".png", ".tga", ".dds"):
                alt = stem_no_ext + ext
                if alt != path and os.path.isfile(alt):
                    candidates.append(alt)
            for cpath in candidates:
                try:
                    with PILImage.open(cpath) as source:
                        pil = source.convert("RGBA")
                    rs = getattr(PILImage, "LANCZOS", getattr(PILImage, "ANTIALIAS", 1))
                    return pil.resize((size, size), rs)
                except (OSError, ValueError) as _ico_err:
                    get_logger("ico").warning("PIL failed %s: %s", cpath, _ico_err)
        else:
            get_logger("ico").warning(
                "no path for %r  (decision_sprites=%d, root=%s)",
                gfx_key,
                len(app.index.decision_sprites),
                bool(app.index.root),
            )
        return None

    def _load_dec_icon(gfx_key, size=24):
        """Load a decision icon image, returns PhotoImage or None. Cached."""
        if not gfx_key or PILImageTk is None:
            return None
        cache_key = (gfx_key, size)
        if cache_key in _dec_prev_img_cache:
            cached = _dec_prev_img_cache[cache_key]
            if cached is not None:
                return cached
            # cached None — retry in case mod was reloaded with new sprites
        pil = _decode_dec_icon(gfx_key, size)
        img = PILImageTk.PhotoImage(pil) if pil is not None else None
        _dec_prev_img_cache[cache_key] = img
        return img

    def _decode_cat_picture(gfx_key, w=64, h=64):
        if not gfx_key or PILImage is None:
            return None
        # Try key as-is, then with common category prefixes
        path = (
            app.index.decision_sprites.get(gfx_key)
            or app.index.idea_sprites.get(gfx_key)
            or app.index.sprites.get(gfx_key)
            or app.index.decision_sprites.get(
                "GFX_decision_cat_" + gfx_key.split("_")[-1]
            )
        )
        if not path and app.index.root:
            stem = gfx_key
            for pfx in (
                "GFX_decision_category_",
                "GFX_decision_cat_",
                "GFX_decision_",
                "GFX_idea_",
                "GFX_",
            ):
                if gfx_key.startswith(pfx):
                    stem = gfx_key[len(pfx) :]
                    break
            for sub in (
                "gfx/interface/decisions",
                "gfx/interface/decisions/categories",
                "gfx/interface",
                "gfx/interface/ideas",
                "gfx",
            ):
                for ext in (".dds", ".tga", ".png"):
                    p = os.path.join(
                        app.index.root, sub.replace("/", os.sep), stem + ext
                    )
                    if os.path.isfile(p):
                        path = p
                        break
                if path:
                    break
        if path:
            candidates = [path]
            stem_no_ext = os.path.splitext(path)[0]
            for ext in (".png", ".tga", ".dds"):
                alt = stem_no_ext + ext
                if alt != path and os.path.isfile(alt):
                    candidates.append(alt)
            for cpath in candidates:
                try:
                    with PILImage.open(cpath) as source:
                        pil = source.convert("RGBA")
                    rs = getattr(PILImage, "LANCZOS", getattr(PILImage, "ANTIALIAS", 1))
                    pw, ph = pil.size
                    ratio = min(w / max(pw, 1), h / max(ph, 1))
                    return pil.resize(
                        (max(1, int(pw * ratio)), max(1, int(ph * ratio))), rs
                    )
                except (OSError, ValueError) as exc:
                    get_logger("decision").debug(
                        "PIL cat picture failed %s: %s", cpath, exc
                    )
        return None

    def _load_cat_picture(gfx_key, w=64, h=64):
        """Load a category picture image. Cached."""
        if not gfx_key or PILImageTk is None:
            return None
        cache_key = (gfx_key, w, h)
        if cache_key in _dec_prev_img_cache:
            cached = _dec_prev_img_cache[cache_key]
            if cached is not None:
                return cached
        pil = _decode_cat_picture(gfx_key, w, h)
        img = PILImageTk.PhotoImage(pil) if pil is not None else None
        _dec_prev_img_cache[cache_key] = img
        return img

    # ── HOI4 loc renderer ────────────────────────────────────────────────────
    _HOI4_CLR = {
        "Y": theme.GAME_CODE_Y,  # gold
        "R": theme.GAME_CODE_R,  # red
        "G": theme.GAME_CODE_G,  # green
        "B": theme.GAME_CODE_B,  # blue
        "W": theme.GAME_CODE_W,  # white/near-white
        "b": theme.GAME_CODE_LB,  # light blue
        "g": theme.GAME_CODE_LG,  # light green
        "T": theme.GAME_CODE_T,  # teal/purple
        "H": theme.GAME_CODE_H,  # orange
        "L": theme.GAME_CODE_L,  # grey
    }

    def _strip_loc_codes(text):
        """Strip all HOI4 loc codes from a string for plain tree display."""
        text = text.replace("\\n", " ").replace("\n", " ")
        text = re.sub(r"§[A-Za-z0-9!]", "", text)  # §Y §2 §! etc
        text = strip_text_icons(text)  # £pol_power, £treasury|2
        text = re.sub(
            r"\$([^$]{1,40})\$",  # $2The Gas$ → The Gas
            lambda m: re.sub(r"^\d+", "", m.group(1)),
            text,
        )
        text = re.sub(r"\[([A-Z]{2,5})\](\S+)", r"\2", text)  # [TAG]Word → Word
        text = re.sub(
            r"\[([A-Z]{2,5}):[^\]]+\]",
            lambda m: m.group(1),
            text,  # [TAG:X] → TAG
        )
        text = re.sub(r"\[[^\]]{1,80}\]", "", text)  # remaining [tokens]
        return text.strip()

    def _hoi4_loc_widget(
        parent,
        text,
        bg,
        base_fg=theme.GAME_TEXT,
        font=("Palatino Linotype", 9),
        wraplength=300,
    ):
        """Render a HOI4 localisation string with colour codes and scripted loc
        tokens into a read-only tk.Text widget that matches the parent bg."""
        height = loc_text_height(text, wraplength)
        text = _loc_text(text)
        w = int(wraplength / 7)  # approx chars per line for Text width
        txt = tk.Text(
            parent,
            bg=bg,
            fg=base_fg,
            font=font,
            relief="flat",
            bd=0,
            highlightthickness=0,
            wrap="word",
            width=w,
            height=height,
            cursor="arrow",
            state="normal",
            exportselection=False,
            spacing1=1,
            spacing2=1,
            spacing3=1,
        )
        txt.pack(side="left", fill="x", expand=True, padx=(0, 4))

        # Configure colour tags
        txt.tag_config("base", foreground=base_fg)
        for code, colour in _HOI4_CLR.items():
            txt.tag_config(f"clr_{code}", foreground=colour)
        txt.tag_config(
            "scrloc",
            foreground=theme.GAME_SCRIPTED_LOC,
            font=(font[0], font[1], "italic"),
        )
        txt.tag_config(
            "var", foreground=theme.PURPLE, font=(font[0], font[1], "italic")
        )
        txt.tag_config("bold", font=(font[0], font[1], "bold"))

        # ── Tokenise and insert ──────────────────────────────────────────────
        # Tokens: §X colour codes, [Scope.Func] scripted loc, $var$ variables,

        # ── Single-pass tokeniser ───────────────────────────────────────
        # Handles: §Y colour  §2 number-colour  §!  [TAG:X]  [TAG]Word  $var$

        TOKEN = re.compile(
            r"(§[A-Za-z0-9!]"  # §Y §2 §!
            r"|\[([A-Z]{2,5})\](\S*)"  # [TAG] optionally followed by a word
            r"|\[([^\]]{1,80})\]"  # [any:token]
            r"|\$([^$]{1,40})\$"  # $var$
            r")"
        )
        text = TEXT_ICON.sub("◆", text)  # a text icon shows as a placeholder

        colour_stack = []

        def _cur_clr():
            return colour_stack[-1] if colour_stack else "base"

        pos = 0
        for m in TOKEN.finditer(text):
            # Insert any plain text before this token
            if m.start() > pos:
                txt.insert("end", text[pos : m.start()], (_cur_clr(),))
            pos = m.end()

            full, bare_tag, bare_word, bracket_inner, var_inner = (
                m.group(0),
                m.group(2),
                m.group(3),
                m.group(4),
                m.group(5),
            )

            if full.startswith("§"):
                code = full[1:]
                if code == "!":
                    if colour_stack:
                        colour_stack.pop()
                elif code in _HOI4_CLR:
                    colour_stack.append(f"clr_{code}")
                # number codes (§2 etc) — just suppress
                continue

            if bare_tag is not None:
                # [TAG]Word  or  [TAG] (standalone)
                word = bare_word or bare_tag  # fallback to tag itself
                name = app.app_config.country_tag_names.get(bare_tag, None)
                label = f"\U0001f3f3 {name or word}"
                txt.insert("end", label, ("scrloc",))
                continue

            if bracket_inner is not None:
                inner = bracket_inner
                # Match TAG:Func  OR  TAG·Func  (·  = middle-dot from old renderer)
                mc = re.match(r"([A-Z]{2,5})[:·\.](\w+)", inner)
                if mc:
                    tag = mc.group(1)
                    name = app.app_config.country_tag_names.get(tag, None)
                    label = name or tag
                else:
                    label = inner[:20]
                txt.insert("end", label, ("scrloc",))
                continue

            if var_inner is not None:
                # $2The Gas Pipeline$ → strip leading digits
                clean = re.sub(r"^\d+", "", var_inner)
                txt.insert("end", clean, ("var",))
                continue

        # Any trailing plain text
        if pos < len(text):
            txt.insert("end", text[pos:], (_cur_clr(),))

        txt.config(state="disabled")
        return txt

    _dds_warned = [False]

    CHAIN_ICONS = {"hacking": "💻", "drugs": "🧪", "currency": "💵"}

    def _build_preview():
        _preview_img_refs.clear()
        _collect()
        # ── DDS warning banner ────────────────────────────────────────────────
        if (
            PIL_OK
            and not _dds_supported
            and app.index.loaded
            and app.index.decision_sprites
            and not _dds_warned[0]
        ):
            # Check if any sprites are .dds — show warning only once per session
            has_dds = any(
                str(v).lower().endswith(".dds")
                for v in list(app.index.decision_sprites.values())[:20]
            )
            if has_dds:
                _dds_warned[0] = True
                warn_f = tk.Frame(right_body, bg=theme.ORANGE_BG)
                warn_f.pack(fill="x")
                tk.Label(
                    warn_f,
                    text=tr(
                        "decision.warning.dds_support",
                        "Icons are .dds files - install 'pillow-dds' for full GFX support: pip install pillow-dds",
                    ),
                    bg=theme.ORANGE_BG,
                    fg=theme.AMBER,
                    font=(theme.UI_FONT, 8),
                    pady=4,
                    padx=8,
                ).pack(anchor="w")

        blocks = []
        for cat in dm_cats:
            if cat_visible.get(cat["uid"], True):
                gap = 16 if blocks else 8
                blocks.extend(_preview_category_blocks(cat, gap))
        rows = VirtualBlockList(right_body, padx=10)
        rows.pack(fill="both", expand=True)
        rows.set_blocks(blocks, bottom_padding=8)

    def _preview_category_blocks(cat, gap):
        """The header block of one category, then one block per decision."""
        decs = _decs_for(cat["uid"])
        name, picture, desc = _preview_category_text(cat)
        blocks = [
            Block(
                lambda parent: _preview_header(parent, cat, last=not decs),
                (
                    "header",
                    loc_text_height(name, 320),
                    bool(picture),
                    loc_text_height(desc, 300) if desc else 0,
                    not decs,
                ),
                gap_before=gap,
            )
        ]
        for i, dec in enumerate(decs):
            last = i == len(decs) - 1
            blocks.append(
                Block(
                    lambda parent, dec=dec, i=i, last=last: _preview_row(
                        parent, dec, i, last=last
                    ),
                    ("row", loc_text_height(_preview_decision_name(dec), 240), last),
                )
            )
        return blocks

    def _preview_panel(parent, *, first=False, last=False):
        """A slice of the category panel; slices stack into one bordered box."""
        border = tk.Frame(parent, bg=theme.GAME_TILE_BORDER)
        panel = tk.Frame(border, bg=theme.GAME_PANEL_BG)
        panel.pack(fill="both", expand=True, padx=1, pady=(int(first), int(last)))
        return border, panel

    def _bind_gfx_menu(widget, gfx_key):
        """Right-click to copy the GFX key."""

        def _copy():
            win.clipboard_clear()
            win.clipboard_append(gfx_key)

        def _show(e):
            m = tk.Menu(
                win,
                tearoff=0,
                bg=theme.BG_CARD,
                fg=theme.TEXT,
                activebackground=theme.BLUE,
                font=(theme.UI_FONT, 9),
            )
            m.add_command(
                label=tr(
                    "decision.menu.copy_gfx_key",
                    "Copy GFX key: {gfx_key}",
                    gfx_key=gfx_key,
                ),
                command=_copy,
            )
            m.post(e.x_root, e.y_root)

        widget.bind("<Button-3>", _show)

    def _preview_image(box, image, key, decode, *, text, font_size):
        """Show image in box, or a placeholder while a worker looks for it."""
        if image:
            _preview_img_refs[key] = image
            tk.Label(box, image=image, bg=theme.GAME_TILE).pack(expand=True)
            return
        placeholder = tk.Label(
            box, text=text, bg=theme.GAME_TILE, font=(theme.UI_FONT, font_size)
        )
        placeholder.pack(expand=True)
        if not key[0]:
            return

        def _paint(_item, img):
            if img:
                _dec_prev_img_cache[key] = img
                _preview_img_refs[key] = img
                placeholder.config(image=img)

        def _load():
            try:
                if not box.winfo_exists():
                    return
            except tk.TclError:
                return
            TkImageLoader(box).submit(
                key,
                lambda item: decode(*item),
                realizer=_to_photo,
                apply=_paint,
            )

        win.after(10, _load)

    def _preview_header(parent, cat, *, last):
        border, panel = _preview_panel(parent, first=True, last=last)
        name, pic_key, desc_txt = _preview_category_text(cat)
        hdr = tk.Frame(panel, bg=theme.GAME_HEADER_BG)
        hdr.pack(fill="x")
        # category icon (32x32)
        icon_key = cat.get("icon", "").strip()
        cat_img = _load_dec_icon(icon_key, 32) if icon_key else None
        if cat_img:
            _preview_img_refs[(icon_key, 32)] = cat_img
            ic_lbl = tk.Label(
                hdr,
                image=cat_img,
                bg=theme.GAME_HEADER_BG,
                width=32,
                height=32,
                bd=0,  # same height as the fallback frame
            )
        else:
            ic_lbl = tk.Frame(hdr, bg=theme.GAME_TILE, width=32, height=32)
            ic_lbl.pack_propagate(False)
        ic_lbl.pack(side="left", padx=8, pady=6)
        if icon_key:
            _bind_gfx_menu(ic_lbl, icon_key)
        _hoi4_loc_widget(
            hdr,
            name,
            bg=theme.GAME_HEADER_BG,
            base_fg=theme.GAME_TEXT,
            font=("Palatino Linotype", 12, "bold"),
            wraplength=320,
        )
        tk.Frame(panel, bg=theme.GAME_TILE, height=1).pack(fill="x")

        # ── Desc row: picture + description ──────────────────────────────
        if pic_key or desc_txt:
            pic_row = tk.Frame(panel, bg=theme.GAME_PANEL_BG)
            pic_row.pack(fill="x", padx=10, pady=8)
            if pic_key:
                pic_box = tk.Frame(
                    pic_row,
                    bg=theme.GAME_TILE,
                    highlightthickness=1,
                    highlightbackground=theme.GAME_TILE_BORDER,
                    width=64,
                    height=64,
                )
                pic_box.pack(side="left", padx=(0, 10))
                pic_box.pack_propagate(False)
                _preview_image(
                    pic_box,
                    _load_cat_picture(pic_key, 64, 64),
                    (pic_key, 64, 64),
                    _decode_cat_picture,
                    text="🎖",
                    font_size=24,
                )
            if desc_txt:
                _hoi4_loc_widget(
                    pic_row,
                    desc_txt,
                    bg=theme.GAME_PANEL_BG,
                    base_fg=theme.GAME_TEXT_DIM,
                    font=("Palatino Linotype", 9),
                    wraplength=300,
                )
        tk.Frame(panel, bg=theme.GAME_TILE, height=1).pack(fill="x")
        return border

    def _preview_row(parent, dec, i, *, last):
        border, panel = _preview_panel(parent, last=last)
        bg_d = theme.GAME_ROW_A if i % 2 == 0 else theme.GAME_ROW_B
        drow = tk.Frame(panel, bg=bg_d, cursor="hand2")
        drow.pack(fill="x")

        # icon (24x24 image or emoji fallback)
        icon_box = tk.Frame(
            drow,
            bg=theme.GAME_TILE,
            highlightthickness=1,
            highlightbackground=theme.GAME_TILE_BORDER,
            width=26,
            height=26,
        )
        icon_box.pack(side="left", padx=(10, 6), pady=4)
        icon_box.pack_propagate(False)
        icon_key = _decision_icon_key(dec)
        if icon_key:
            _bind_gfx_menu(icon_box, icon_key)
        _preview_image(
            icon_box,
            _load_dec_icon(icon_key, 24),
            (icon_key, 24),
            _decode_dec_icon,
            text=CHAIN_ICONS.get(dec.get("chain", "").lower(), "⚖"),
            font_size=9,
        )

        # decision name — render with HOI4 loc codes
        name_lbl = _hoi4_loc_widget(
            drow,
            _preview_decision_name(dec),
            bg=bg_d,
            base_fg=theme.GAME_TEXT,
            font=("Palatino Linotype", 10),
            wraplength=240,
        )
        name_lbl.config(cursor="hand2")
        clickable = [drow, icon_box, name_lbl]

        cost = _decision_pp_cost(dec)
        if cost:
            lpp = tk.Label(drow, text="🏛", bg=bg_d, font=(theme.UI_FONT, 9))
            lpp.pack(side="left", padx=(0, 1))
            lco = tk.Label(
                drow,
                text=cost,
                bg=bg_d,
                fg=theme.GAME_CODE_Y,
                font=(theme.UI_FONT, 9),
            )
            lco.pack(side="left", padx=(0, 6))
            clickable += [lpp, lco]

        # availability indicator (green = available, grey = unknown)
        ind = tk.Frame(drow, bg=theme.GREEN, width=12, height=12)
        ind.pack(side="right", padx=(2, 8), pady=8)
        clickable.append(ind)

        # ── click → select in editor ──
        def _on_prev_click(e, uid=dec["uid"]):
            sel["uid"] = uid
            sel["type"] = "dec"
            _tree_rows.highlight(sel["uid"])
            _rebuild_editor()
            return "break"  # prevent Text widget from getting focus

        for w in clickable:
            w.bind("<Button-1>", _on_prev_click)
        if not last:
            tk.Frame(panel, bg=theme.GAME_DIVIDER, height=1).pack(fill="x")
        return border

    # ── CHAIN VIEW ────────────────────────────────────────────────────────────
    def _build_chain():
        _collect()
        all_decs = [d for cat in dm_cats for d in _decs_for(cat["uid"])]
        chains = {}
        for d in all_decs:
            c = d.get("chain", "").strip() or "misc"
            if c not in chains:
                chains[c] = []
            chains[c].append(d)

        CCOLORS = {
            "hacking": theme.BLUE,
            "drugs": theme.ORANGE,
            "currency": theme.GOLD,
            "misc": theme.TEXT_DIM,
        }
        blocks = [Block(_chain_intro, "intro")]
        for ci, (chain, decs) in enumerate(chains.items()):
            cc = CCOLORS.get(
                chain,
                [theme.BLUE, theme.TEAL, theme.ORANGE, theme.PURPLE, theme.GREEN][
                    ci % 5
                ],
            )
            blocks.append(
                Block(
                    lambda parent, chain=chain, count=len(decs), cc=cc: _chain_header(
                        parent, chain, count, cc
                    ),
                    "header",
                    gap_before=10,
                )
            )
            blocks.extend(
                Block(
                    lambda parent, dec=dec, cc=cc: _chain_card(parent, dec, cc),
                    ("card", (dec["loc_name"] or "").count("\n")),
                    gap_before=2,
                )
                for dec in decs
            )
        blocks.append(Block(_chain_assignment, "assignment", gap_before=14))
        rows = VirtualBlockList(right_body, padx=10)
        rows.pack(fill="both", expand=True)
        rows.set_blocks(blocks, bottom_padding=14)

    def _chain_intro(parent):
        return tk.Label(
            parent,
            text=tr(
                "decision.chain.description",
                "  Decision chains - decisions sharing a chain tag are visualised as a group",
            ),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
            pady=8,
        )

    def _chain_header(parent, chain, count, color):
        return tk.Label(
            parent,
            text=tr(
                "decision.chain.header",
                "  ── {chain} CHAIN  ({count} decisions)",
                chain=chain.upper(),
                count=count,
            ),
            bg=theme.BG_DARK,
            fg=color,
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
            pady=3,
        )

    def _chain_card(parent, dec, cc):
        row = tk.Frame(parent, bg=theme.BG_DARK)
        # connector dot
        dot_f = tk.Frame(row, bg=theme.BG_DARK, width=20)
        dot_f.pack(side="left", fill="y", padx=(6, 0))
        dot_f.pack_propagate(False)
        tk.Canvas(
            dot_f, bg=theme.BG_DARK, highlightthickness=0, width=20, height=30
        ).pack(fill="y", expand=True)
        # card
        card = tk.Frame(
            row, bg=theme.BG_CARD, highlightthickness=1, highlightbackground=cc
        )
        card.pack(side="left", fill="x", expand=True, padx=(0, 6), pady=1)
        tk.Label(
            card,
            text=dec["loc_name"] or dec["dec_id"],
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 10),
            anchor="w",
            padx=10,
            pady=5,
        ).pack(fill="x")
        tag_row = tk.Frame(card, bg=theme.BG_CARD)
        tag_row.pack(fill="x", padx=10, pady=(0, 5))
        _tag(
            tag_row,
            "targeted" if dec["targeted"] != "none" else "standard",
            theme.TEAL if dec["targeted"] != "none" else theme.TEXT_DIM,
            theme.CYAN_BG if dec["targeted"] != "none" else theme.BG_CARD,
            theme.CYAN_BD if dec["targeted"] != "none" else theme.BORDER_G,
        )
        if dec["cost_type"] == "pp" and dec.get("cost", "").strip():
            _tag(
                tag_row,
                f"PP {dec['cost']}",
                theme.GOLD,
                theme.YELLOW_BG,
                theme.YELLOW_BD,
            )
        _tag(
            tag_row,
            dec["dec_id"],
            theme.TEXT_DIM,
            theme.BG_DARK,
            theme.BORDER_G,
        )
        return row

    def _chain_assignment(parent):
        asgn = tk.Frame(
            parent,
            bg=theme.BG_CARD,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        tk.Label(
            asgn,
            text=tr("decision.chain.assignment", "  CHAIN ASSIGNMENT"),
            bg=theme.BG_CARD,
            fg=theme.GOLD,
            font=(theme.UI_FONT, 9, "bold"),
            pady=4,
        ).pack(anchor="w")
        tk.Label(
            asgn,
            text=tr(
                "decision.chain.assignment_hint",
                "  Assign decisions to chains to track sequences. Chains are stored as comments - no engine impact.",
            ),
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            wraplength=360,
            justify="left",
        ).pack(fill="x", padx=6)
        inp_row = tk.Frame(asgn, bg=theme.BG_CARD)
        inp_row.pack(fill="x", padx=6, pady=8)
        chain_inp = tk.Entry(
            inp_row,
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        chain_inp.insert(0, "chain name...")
        chain_inp.pack(side="left", fill="x", expand=True, ipady=4)
        tk.Button(
            inp_row,
            text=tr("decision.chain.new", "+ New Chain"),
            bg=theme.CYAN_BG,
            fg=theme.TEAL,
            relief="flat",
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            padx=10,
            pady=4,
            highlightthickness=1,
            highlightbackground=theme.CYAN_BD,
        ).pack(side="right", padx=4)
        return asgn

    # ── CODE VIEW ────────────────────────────────────────────────────────────
    def _build_code():
        _collect()
        # sub-tabs
        sub_f = tk.Frame(right_body, bg=theme.BG_PANEL)
        sub_f.pack(fill="x")
        ctab_v = tk.StringVar(value="decisions")
        cv = tk.Canvas(right_body, bg=theme.BG_DARK, highlightthickness=0)
        sb = ThemedScrollbar(right_body, orient="vertical", command=cv.yview)
        sb_h = ThemedScrollbar(right_body, orient="horizontal")
        code_t = tk.Text(
            cv,
            bg=theme.BG_DEEP,
            fg=theme.TEXT_MUTED,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            wrap="none",
            undo=True,
            highlightthickness=0,
            xscrollcommand=sb_h.set,
        )
        sb_h.config(command=code_t.xview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        # Pack sb_h before cv so horizontal scrollbar sits below the canvas
        sb_h.pack(side="bottom", fill="x")
        cv.pack(fill="both", expand=True)
        cwin = cv.create_window((0, 0), window=code_t, anchor="nw")
        code_t.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfig(cwin, width=e.width))

        # ── Syntax highlighting config ────────────────────────────────────────
        code_t.tag_config("kw_block", foreground=theme.SYN_KEYWORD)  # block keywords
        code_t.tag_config("kw_value", foreground=theme.SYN_VALUE)  # yes/no values
        code_t.tag_config("kw_number", foreground=theme.SYN_NUMBER)  # numbers
        code_t.tag_config("kw_comment", foreground=theme.SYN_COMMENT)  # # comments
        code_t.tag_config("kw_string", foreground=theme.SYN_STRING)  # "strings"
        code_t.tag_config("kw_gfx", foreground=theme.SYN_GFX)  # GFX_ references
        code_t.tag_config("kw_scope", foreground=theme.SYN_SCOPE)  # scope keywords
        _HL_BLOCKS = re.compile(
            r"\b(allowed|visible|available|trigger|effect|"
            r"modifier|complete_effect|remove_effect|cancel_effect|"
            r"timeout_effect|ai_will_do|immediate|on_map_area|"
            r"activation|highlight_states|targets|war_with_on_timeout|"
            r"remove_trigger|cancel_trigger|target_trigger|"
            r"target_root_trigger|defined_text|text)\b"
        )
        _HL_SCOPES = re.compile(
            r"\b(country_event|news_event|state_event|unit_leader_event|"
            r"character_event|ROOT|FROM|PREV|THIS|any_country|"
            r"every_country|random_country|owner|controller)\b"
        )
        _HL_YESNO = re.compile(r"\byes\b|\bno\b")
        _HL_NUMBER = re.compile(r"(?<![\w])(-?\d+\.?\d*)(?![\w])")
        _HL_COMMENT = re.compile(r"#[^\n]*")
        _HL_STRING = re.compile(r'"[^"\n]*"')
        _HL_GFX = re.compile(r"\bGFX_[\w]+")

        def _apply_highlight(event=None):
            for tag in (
                "kw_block",
                "kw_value",
                "kw_number",
                "kw_comment",
                "kw_string",
                "kw_gfx",
                "kw_scope",
            ):
                code_t.tag_remove(tag, "1.0", "end")
            text = code_t.get("1.0", "end")

            def _mark(pattern, tag):
                for m in pattern.finditer(text):
                    s = f"1.0 + {m.start()} chars"
                    e = f"1.0 + {m.end()} chars"
                    code_t.tag_add(tag, s, e)

            _mark(_HL_COMMENT, "kw_comment")
            _mark(_HL_STRING, "kw_string")
            _mark(_HL_BLOCKS, "kw_block")
            _mark(_HL_SCOPES, "kw_scope")
            _mark(_HL_GFX, "kw_gfx")
            _mark(_HL_YESNO, "kw_value")
            _mark(_HL_NUMBER, "kw_number")

        # Debounced — run highlight 400ms after last keystroke
        _hl_job: list[str | None] = [None]

        def _sched_highlight(e=None):
            if _hl_job[0]:
                win.after_cancel(_hl_job[0])
            _hl_job[0] = win.after(400, _apply_highlight)

        code_t.bind("<KeyRelease>", _sched_highlight)

        # Wrap toggle button added to bot later
        _wrap_mode = [False]  # False=no wrap, True=word wrap

        def _toggle_wrap():
            _wrap_mode[0] = not _wrap_mode[0]
            code_t.config(wrap="word" if _wrap_mode[0] else "none")
            wrap_btn.config(
                text=(
                    tr("common.unwrap", "Unwrap")
                    if _wrap_mode[0]
                    else tr("common.wrap", "Wrap")
                )
            )

        def _load(tab):
            code_t.config(state="normal")
            code_t.delete("1.0", "end")
            if tab == "decisions":
                code_t.insert("1.0", _gen_decisions_file())
            elif tab == "categories":
                code_t.insert("1.0", _gen_categories_file())
            elif tab == "yml":
                code_t.insert("1.0", _gen_yml())
            elif tab == "scripted_loc":
                code_t.insert("1.0", _gen_scripted_loc())

        for tid2, tlbl2 in [
            ("decisions", "decisions .txt"),
            ("categories", "categories .txt"),
            ("yml", "localisation .yml"),
            ("scripted_loc", "scripted_loc .txt"),
        ]:

            def _mksub(t=tid2):
                ctab_v.set(t)
                _load(t)
                for b2 in sub_f.winfo_children():
                    if isinstance(b2, tk.Button):
                        b2.config(
                            fg=(
                                theme.TEXT
                                if b2.cget("text") == tlbl2
                                else theme.TEXT_DIM
                            )
                        )

            b3 = tk.Button(
                sub_f,
                text=tlbl2,
                command=_mksub,
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                relief="flat",
                font=(theme.UI_FONT, 9),
                cursor="hand2",
                padx=12,
                pady=5,
            )
            b3.pack(side="left")
        bot = tk.Frame(right_body, bg=theme.BG_DARK)
        bot.pack(fill="x", before=cv)

        def _apply_code_edits():
            """Re-import whatever is in the code editor back into dm_cats/dm_decs."""
            raw = code_t.get("1.0", "end-1c").strip()
            if not raw:
                _dm_status.config(
                    text=tr("decision.status.nothing_to_apply", "  x  Nothing to apply")
                )
                return
            tab = ctab_v.get()
            if tab not in ("decisions", "scripted_loc"):
                _dm_status.config(
                    text=tr(
                        "decision.status.only_code_tabs_apply",
                        "  !  Only 'decisions .txt' and 'scripted_loc .txt' edits can be applied",
                    )
                )
                return
            if tab == "scripted_loc":
                if app.edit_scripted_loc_file:
                    try:
                        existing, encoding = read_file_with_encoding(
                            app.edit_scripted_loc_file
                        )
                        if existing is None or encoding is None:
                            raise OSError(
                                "selected scripted loc file could not be read"
                            )
                        WorkspaceFiles().write_text(
                            app.edit_scripted_loc_file,
                            convert_newlines(
                                merge_defined_text(existing, raw),
                                newline_style(existing),
                            ),
                            encoding=encoding,
                        )
                        _dm_status.config(
                            text=tr(
                                "decision.status.scripted_loc_saved",
                                "  ✓  Scripted loc saved to {file}",
                                file=os.path.basename(app.edit_scripted_loc_file),
                            )
                        )
                    except (OSError, ValueError, TypeError, RuntimeError) as _ex:
                        report_write_failure(
                            win,
                            app.edit_scripted_loc_file,
                            _ex,
                            title=tr("dialog.save_error.title", "Save Error"),
                        )
                else:
                    win.clipboard_clear()
                    win.clipboard_append(raw)
                    _dm_status.config(
                        text=tr(
                            "decision.status.copied_no_scripted_loc",
                            "  ok  Copied (no scripted loc file set in Edit Targets)",
                        )
                    )
                return

            _snapshot()
            old_cats = list(dm_cats)
            old_decs = list(dm_decs)
            try:
                new_cats, new_decs = apply_decisions_code(raw, old_cats, old_decs)
                dm_cats[:] = new_cats
                dm_decs[:] = new_decs
                imported = len(new_decs)
                _dedup_cats()
                _rebuild_tree()
                _rebuild_editor()
                try:
                    _build_preview()
                except tk.TclError:
                    pass
                _autosave()
                _dm_status.config(
                    text=tr(
                        "decision.status.code_applied",
                        "  ✓  Applied — {categories} categories, "
                        "{decisions} decisions parsed from code",
                        categories=len(dm_cats),
                        decisions=imported,
                    )
                )
            except Exception as _ex:  # noqa: BLE001
                dm_cats[:] = old_cats
                dm_decs[:] = old_decs
                report_error(
                    tr("decision.error.parse", "Parse error: {error}", error=_ex),
                    _ex,
                    parent=win,
                    title=tr("dialog.parse_error.title", "Parse Error"),
                )
                traceback.print_exc()

        tk.Button(
            bot,
            text=tr("decision.code.apply_edits", "Apply edits"),
            command=_apply_code_edits,
            bg=theme.BG_CARD,
            fg=theme.GREEN,
            relief="flat",
            font=(theme.UI_FONT, 9, "bold"),
            cursor="hand2",
            padx=10,
            pady=3,
            highlightthickness=1,
            highlightbackground=theme.GREEN,
        ).pack(side="left", padx=6, pady=3)
        tk.Label(
            bot,
            text=tr(
                "decision.code.edit_hint",
                "Edit code directly then click Apply to save changes",
            ),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
        ).pack(side="left")
        tk.Button(
            bot,
            text=tr("common.copy_to_clipboard", "Copy to Clipboard"),
            command=lambda: [
                win.clipboard_clear(),
                win.clipboard_append(code_t.get("1.0", "end-1c")),
                _dm_status.config(text=tr("common.status.copied", "  ok  Copied")),
            ],
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            relief="flat",
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            padx=10,
            pady=3,
        ).pack(side="right", padx=6, pady=3)
        wrap_btn = tk.Button(
            bot,
            text=tr("common.wrap", "Wrap"),
            command=_toggle_wrap,
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            relief="flat",
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            padx=10,
            pady=3,
        )
        wrap_btn.pack(side="right", padx=2, pady=3)
        # Line/char count label
        _line_lbl = tk.Label(
            bot,
            text="",
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="e",
        )
        _line_lbl.pack(side="right", padx=8)

        def _update_line_count(e=None):
            txt = code_t.get("1.0", "end-1c")
            lines = txt.count("\n") + 1
            chars = len(txt)
            _line_lbl.config(
                text=tr(
                    "decision.code.line_count",
                    "{lines} lines · {chars} chars",
                    lines=lines,
                    chars=chars,
                )
            )

        code_t.bind(
            "<KeyRelease>",
            lambda e: (_sched_highlight(e), _update_line_count(e)),
            add=True,
        )
        _load("decisions")
        _apply_highlight()
        _update_line_count()

    # ── PLACEMENT EDITOR shortcut ────────────────────────────────────────────
    def _open_placement_cat(cat):
        existing = []
        if cat.get("icon"):
            p = app.index.idea_sprites.get(
                cat["icon"], app.index.sprites.get(cat["icon"], "")
            )
            existing.append(
                {
                    "gfx_key": cat["icon"],
                    "abs_path": p,
                    "role": "icon",
                    "x": 8,
                    "y": 6,
                    "w": 24,
                    "h": 24,
                }
            )
        if cat.get("picture"):
            p = app.index.idea_sprites.get(
                cat["picture"], app.index.sprites.get(cat["picture"], "")
            )
            existing.append(
                {
                    "gfx_key": cat["picture"],
                    "abs_path": p,
                    "role": "picture",
                    "x": 8,
                    "y": 44,
                    "w": 120,
                    "h": 90,
                }
            )

        def _on_confirm(placed, code):
            for it in placed:
                if it["role"] == "icon" and "icon" in _evars:
                    _evars["icon"].set(it["gfx_key"])
                elif it["role"] == "picture" and "picture" in _evars:
                    _evars["picture"].set(it["gfx_key"])
            _collect()
            _rebuild_right()

        open_gfx_placement_editor(
            win,
            initial_items=existing,
            on_confirm=_on_confirm,
            index=app.index,
            config=app.app_config,
        )

    # ════════════════════════════════════════════════════════════════════════
    # CODE GENERATION
    # ════════════════════════════════════════════════════════════════════════
    def _gen_scripted_loc():
        """Generate scripted_localisation defined_text blocks (in _generators.py)."""
        return _generators.generate_decision_scripted_loc(dm_cats, dm_decs)

    def _gen_decisions_file():
        _collect()
        return _generators.generate_decisions_file(dm_cats, dm_decs)

    def _gen_categories_file():
        _collect()
        return _generators.generate_decision_categories_file(dm_cats, dm_decs)

    def _gen_yml():
        _collect()
        return _generators.generate_decision_loc_yml(
            dm_cats, dm_decs, loc_language=app.app_config.loc_language
        )

    # ── import / export ───────────────────────────────────────────────────────
    def _browse_mod_decisions():
        if not app.index.loaded or not app.index.root:
            messagebox.showinfo(
                tr("dialog.no_mod_loaded.title", "No Mod Loaded"),
                tr(
                    "decision.dialog.load_mod_to_browse",
                    "Load a mod first to browse existing decisions.",
                ),
                parent=win,
            )
            return
        dec_dir = os.path.join(app.index.root, "common", "decisions")
        if not os.path.isdir(dec_dir):
            messagebox.showinfo(
                tr("dialog.not_found.title", "Not Found"),
                tr(
                    "decision.dialog.no_decisions_dir",
                    "No common/decisions/ directory found in mod.",
                ),
                parent=win,
            )
            return
        files = glob_script_paths(dec_dir)
        if not files:
            messagebox.showinfo(
                tr("dialog.no_files_found.title", "No Files Found"),
                tr(
                    "decision.dialog.no_decision_files",
                    "No .txt files found in common/decisions/.",
                ),
                parent=win,
            )
            return

        dlg = tk.Toplevel(win)
        dlg.title(tr("decision.browse_mod_decisions.title", "Browse Mod Decisions"))
        dlg.configure(bg=theme.BG_DARK)
        dlg.geometry("520x440")
        dlg.resizable(True, True)
        grab_when_visible(dlg)
        tk.Label(
            dlg,
            text=tr("decision.browse_mod_decisions.header", "BROWSE MOD DECISIONS"),
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11, "bold"),
            pady=8,
        ).pack(fill="x", padx=12)
        tk.Label(
            dlg,
            text=tr(
                "decision.browse_mod_decisions.hint",
                "Select a file to import. Already-loaded decisions are preserved.",
            ),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(fill="x", padx=12)
        tk.Frame(dlg, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(4, 0))

        frm = tk.Frame(dlg, bg=theme.BG_DARK)
        frm.pack(fill="both", expand=True, padx=10, pady=6)
        lb = make_scrolled_listbox(frm, selectmode="extended")
        for fp in files:
            lb.insert("end", f"  {os.path.basename(fp)}")

        def _do_import():
            sel = lb.curselection()
            if not sel:
                return
            selected = [files[i] for i in sel]
            # Check for duplicate category IDs before importing
            existing_cat_ids = {c["cat_id"] for c in dm_cats}
            new_cats = []
            for fp in selected:
                try:
                    raw, encoding = read_file_with_encoding(fp)
                    if raw is None or encoding is None:
                        raise OSError("decision category file could not be read")
                    for m in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\{", raw):
                        cid = m.group(1)
                        if (
                            cid not in ("add_namespace", "namespace")
                            and cid in existing_cat_ids
                        ):
                            new_cats.append(cid)
                except (OSError, ValueError) as exc:
                    get_logger("decision").debug(
                        "duplicate scan failed %s: %s", fp, exc
                    )
            if new_cats:
                dupes = ", ".join(sorted(set(new_cats)))
                if not messagebox.askyesno(
                    tr(
                        "decision.dialog.duplicate_categories.title",
                        "Duplicate Categories",
                    ),
                    f"These category IDs already exist:\n{dupes}\n\n"
                    + tr(
                        "decision.dialog.duplicate_categories.body",
                        "Import anyway? (duplicates will be added as new entries)",
                    ),
                    parent=dlg,
                ):
                    return
            dlg.destroy()
            _snapshot()
            _import_txt(_paths=selected)

        lb.bind("<Double-Button-1>", lambda e: _do_import())
        pack_action_footer(
            dlg, tr("common.import_selected", "Import Selected"), _do_import
        )

    def _import_txt(_paths=None):

        def _is_category_path(path):
            normalized = os.path.normpath(path)
            parent = os.path.basename(os.path.dirname(normalized)).casefold()
            filename = os.path.basename(normalized).casefold()
            return parent == "categories" or filename.endswith("_categories.txt")

        paths = _paths or filedialog.askopenfilenames(
            parent=win,
            title=tr(
                "filedialog.import_decisions",
                "Import decisions .txt (+ optionally loc .yml)",
            ),
            filetypes=[
                (tr("filetype.hoi4_files", "HOI4 files"), "*.txt *.yml"),
                (tr("filetype.txt", "TXT"), "*.txt"),
                (tr("filetype.yml", "YML"), "*.yml"),
                (tr("filetype.all", "All"), "*.*"),
            ],
        )
        if not paths:
            return

        txt_paths = [p for p in paths if p.lower().endswith(".txt")]
        decision_paths = [p for p in txt_paths if not _is_category_path(p)]
        category_paths = [p for p in txt_paths if _is_category_path(p)]

        def _finish_import(results):
            imported, imported_decision_paths, imported_category_paths, errors = (
                adopt_decision_imports(results, dm_cats, dm_decs)
            )
            for error in errors:
                report_error(
                    str(error),
                    error,
                    parent=win,
                    title=tr("dialog.import_error.title", "Import Error"),
                )

            # Save works while an import loads, so its target only moves to a
            # file once that file's records are in.
            if imported_decision_paths:
                app.edit_decisions_file = imported_decision_paths[0]
            if imported_category_paths:
                app.edit_decisions_cat_file = imported_category_paths[0]
            _files.note_imports(results)

            _autosave()
            _dm_status.config(
                text=tr(
                    "decision.status.imported_rebuilding",
                    "  ✓  Imported {count} decisions — rebuilding...",
                    count=imported,
                )
            )
            win.update_idletasks()
            _rebuild_tree()
            win.after(
                50,
                lambda: (
                    _rebuild_editor(),
                    _dm_status.config(
                        text=tr(
                            "decision.status.imported",
                            "  ✓  Imported {count} decisions",
                            count=imported,
                        )
                    ),
                ),
            )

        yml_paths = [p for p in paths if p.lower().endswith(".yml")]
        source_path = (txt_paths or list(paths))[0]
        mod_root = app.index.root
        language = app.app_config.loc_language
        _dm_status.config(
            text=tr("common.status.reading_localisation", "  Reading localisation…")
        )

        run_bg(
            win,
            lambda: read_decision_imports(
                decision_paths + category_paths,
                _is_category_path,
                _import_localisation(yml_paths, mod_root, source_path, language),
            ),
            _finish_import,
            lambda exc: _finish_import([(source_path, False, [], [], 0, exc)]),
        )

    def _import_scripted_loc():
        """Load a scripted_localisation .txt and apply loc keys to existing decisions/cats."""
        paths = filedialog.askopenfilenames(
            parent=win,
            title=tr(
                "filedialog.import_scripted_localisation",
                "Import scripted_localisation .txt files",
            ),
            filetypes=[
                (tr("filetype.hoi4_txt", "HOI4 txt"), "*.txt"),
                (tr("filetype.all", "All"), "*.*"),
            ],
        )
        if not paths:
            return
        # Build map: defined_text name -> localization_key (from first text block)
        sloc_map = {}
        for path in paths:
            try:
                raw, encoding = read_file_with_encoding(path)
                if raw is None or encoding is None:
                    raise OSError("scripted localisation file could not be read")
                for m in re.finditer(
                    r"defined_text\s*=\s*\{[^}]*?name\s*=\s*(\S+)[^}]*?"
                    r"localization_key\s*=\s*(\S+)",
                    raw,
                    re.DOTALL,
                ):
                    sloc_map[m.group(1)] = m.group(2)
            except (OSError, ValueError) as exc:
                get_logger("decision").debug(
                    "scripted loc read failed %s: %s", path, exc
                )
        if not sloc_map:
            _dm_status.config(
                text=tr(
                    "decision.status.no_defined_text",
                    "  ⚠  No defined_text blocks found",
                )
            )
            return
        updated = 0
        # Match GET_{id}_name -> loc_name key, GET_{id}_desc -> loc_desc key
        for c in dm_cats:
            cid = c["cat_id"].strip()
            key_name = f"GET_{cid}_name"
            if key_name in sloc_map:
                c["loc_name"] = sloc_map[key_name]
                updated += 1
            key_desc = f"GET_{cid}_desc"
            if key_desc in sloc_map:
                c["loc_desc"] = sloc_map[key_desc]
        for d in dm_decs:
            did = d["dec_id"].strip()
            key_name = f"GET_{did}_name"
            if key_name in sloc_map:
                d["loc_name"] = sloc_map[key_name]
                updated += 1
            key_desc = f"GET_{did}_desc"
            if key_desc in sloc_map:
                d["loc_desc"] = sloc_map[key_desc]
        _dm_status.config(
            text=tr(
                "decision.status.scripted_loc_applied",
                "  ✓  Scripted loc applied — {count} entries matched",
                count=updated,
            )
        )
        win.after(30, lambda: (_rebuild_tree(), _rebuild_editor()))

    def _import_yml_loc():
        """Load a localisation .yml and apply names/descs to existing decisions/cats."""
        paths = filedialog.askopenfilenames(
            parent=win,
            title=tr(
                "filedialog.import_localisation_yml", "Import localisation .yml files"
            ),
            filetypes=[
                (tr("filetype.yml_localisation", "YML localisation"), "*.yml"),
                (tr("filetype.all", "All"), "*.*"),
            ],
        )
        if not paths:
            return
        loc2 = {}
        for path in paths:
            try:
                raw, encoding = read_file_with_encoding(path)
                if raw is None or encoding is None:
                    raise OSError("localisation file could not be read")
                loc2.update(parse_loc_values(raw))
            except OSError as e:
                report_error(
                    str(e),
                    e,
                    parent=win,
                    title=tr("dialog.yml_error.title", "YML Error"),
                )
                return
        updated = 0
        for c in dm_cats:
            if c["cat_id"] in loc2:
                c["loc_name"] = loc2[c["cat_id"]]
                updated += 1
            if c["cat_id"] + "_desc" in loc2:
                c["loc_desc"] = loc2[c["cat_id"] + "_desc"]
        for d in dm_decs:
            if d["dec_id"] in loc2:
                d["loc_name"] = loc2[d["dec_id"]]
                updated += 1
            if d["dec_id"] + "_desc" in loc2:
                d["loc_desc"] = loc2[d["dec_id"] + "_desc"]
        _dm_status.config(
            text=tr(
                "decision.status.localisation_applied",
                "  ✓  Localisation applied — {count} entries matched",
                count=updated,
            )
        )
        win.after(30, lambda: (_rebuild_tree(), _rebuild_editor()))

    def _export_txt():
        _collect()
        path = filedialog.asksaveasfilename(
            parent=win,
            title=tr("filedialog.export_decisions", "Export decisions .txt"),
            defaultextension=".txt",
            filetypes=[
                (tr("filetype.hoi4_decisions", "HOI4 decisions"), "*.txt"),
                (tr("filetype.all", "All"), "*.*"),
            ],
        )
        if not path:
            return
        cat_path = path.replace(".txt", "_categories.txt")
        try:
            # Both files or neither: a half-written pair is worse than no export.
            WorkspaceFiles().write_texts(
                [
                    (path, _gen_decisions_file(), "utf-8"),
                    (cat_path, _gen_categories_file(), "utf-8"),
                ]
            )
            _dm_status.config(text=tr("decision.status.exported", "  ✓  Exported"))
        except (OSError, ValueError, TypeError, RuntimeError) as e:
            report_error(
                str(e),
                e,
                parent=win,
                title=tr("dialog.export_error.title", "Export Error"),
            )

    def _copy_yml():
        _collect()
        win.clipboard_clear()
        win.clipboard_append(_gen_yml())
        _dm_status.config(
            text=tr("common.status.yml_copied", "  ok  YML copied to clipboard")
        )

    def _save_to_mod():
        _collect()
        if not dm_cats:
            messagebox.showwarning(
                tr("decision.dialog.empty.title", "Empty"),
                tr("decision.dialog.empty.body", "No categories to save."),
                parent=win,
            )
            return
        if app.index.root and os.path.isdir(app.index.root):
            mod_root = app.index.root
        else:
            mod_root = filedialog.askdirectory(
                parent=win,
                title=tr("filedialog.decision_mod_root", "Select MOD ROOT folder"),
            )
            if not mod_root:
                return
        ns = sanitize_component(
            dm_cats[0]["cat_id"].split("_")[0] if dm_cats else "TAG", fallback="TAG"
        )
        # Prefer the imported/user-set edit target so we overwrite the source file in place
        dec_path = _files.decisions_target(
            app.edit_decisions_file,
            dm_cats,
            os.path.join(mod_root, "common", "decisions", f"{ns}_decisions.txt"),
        )
        # Confirm both paired targets before writing either file.
        cat_path = app.edit_decisions_cat_file or os.path.join(
            mod_root, "common", "decisions", "categories", f"{ns}_categories.txt"
        )
        decision_files = _files.decision_files(dm_cats, dec_path)
        category_files = _files.category_files(dm_cats, cat_path)
        if (
            os.path.isfile(dec_path)
            and not _files.holds_decisions(dec_path, dm_cats)
            and not messagebox.askyesno(
                tr(
                    "decision.dialog.overwrite_decisions.title",
                    "Overwrite Existing Decisions",
                ),
                tr(
                    "decision.dialog.overwrite_decisions.body",
                    "This decisions file was not imported by the wizard.\n"
                    "Overwrite its existing contents?",
                ),
                parent=win,
            )
        ):
            return
        if (
            cat_path in category_files
            and os.path.isfile(cat_path)
            and not _files.holds_categories(cat_path, dm_cats)
            and not messagebox.askyesno(
                tr(
                    "decision.dialog.overwrite_categories.title",
                    "Overwrite Existing Decision Categories",
                ),
                tr(
                    "decision.dialog.overwrite_categories.body",
                    "This decision categories file was not imported by the wizard.\n"
                    "Overwrite its existing contents?",
                ),
                parent=win,
            )
        ):
            return
        main_decisions = decision_files.pop(dec_path)
        main_categories = category_files.pop(cat_path, None)
        sloc_blocks = []
        if app.edit_scripted_loc_file:
            for cat in dm_cats:
                cid = cat["cat_id"].strip()
                if cid:
                    sloc_blocks.append(
                        {"name": f"GET_{cid}_name", "texts": [], "default": cid}
                    )
                for dec in _decs_for(cat["uid"]):
                    did = dec["dec_id"].strip()
                    if did:
                        sloc_blocks.append(
                            {"name": f"GET_{did}_name", "texts": [], "default": did}
                        )
        saved, errs = save_decisions(
            app.index,
            app.app_config,
            app,
            mod_root,
            on_written=app.note_mod_file_written,
            ns=ns,
            dec_path=dec_path,
            cat_path=cat_path,
            render_decisions=lambda: _files.render_decisions(
                dec_path, main_decisions, dm_decs
            ),
            render_categories=(
                None
                if main_categories is None
                else lambda: _files.render_categories(cat_path, main_categories)
            ),
            other_files=_files.renderers(decision_files, category_files, dm_decs),
            render_yml=_gen_yml,
            sloc_blocks=sloc_blocks,
            loaded_keys=loaded_text_keys(dm_cats, dm_decs),
        )

        msg = format_save_summary(saved, (), errs)
        messagebox.showinfo(
            tr("dialog.saved_to_mod.title", "Saved to Mod"), msg, parent=win
        )
        _dm_status.config(text=tr("common.status.saved_to_mod", "  ok  Saved to mod"))

    button(
        layout.header,
        tr("common.import_txt", "Import .txt"),
        lambda: (_snapshot(), _import_txt()),
        theme.TEAL,
    )
    button(
        layout.header,
        tr("common.import_yml_loc", "Import .yml loc"),
        _import_yml_loc,
        theme.TEAL,
    )
    button(
        layout.header,
        tr("common.import_scripted_loc", "Import scripted_loc"),
        _import_scripted_loc,
        theme.TEAL,
    )
    if app.index.loaded:
        button(
            layout.header,
            tr("common.browse_mod", "Browse Mod"),
            _browse_mod_decisions,
            theme.BLUE,
        )
    button(layout.footer, tr("common.export_txt", "Export .txt"), _export_txt)
    button(layout.footer, tr("common.copy_yml", "Copy .yml"), _copy_yml)
    layout.actions(
        save=_save_to_mod,
        save_hint=tr("common.save_to_mod", "Save to Mod"),
        generate=lambda: _gen_categories_file() + "\n" + _gen_decisions_file(),
        close=_on_dec_win_close,
    )

    # ── Autosave restore prompt ──────────────────────────────────────────────
    def _try_restore():
        if not os.path.isfile(_autosave_path):
            return
        try:
            with open(_autosave_path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as exc:
            get_logger("decision").debug("autosave restore failed: %s", exc)
            return
        saved = restore_decision_autosave(data)
        if saved is None:
            return
        cats, decs = saved
        forget_missing_files(cats, app.index.root)
        if messagebox.askyesno(
            tr("decision.dialog.restore_autosave.title", "Restore autosave"),
            tr(
                "decision.dialog.restore_autosave.body",
                "An autosave was found with {categories} categories "
                "and {decisions} decisions.\nRestore it?",
                categories=len(cats),
                decisions=len(decs),
            ),
            parent=win,
        ):
            restore_decision_state(dm_cats, dm_decs, saved)
            # Select first cat and rebuild everything now that data is loaded
            if dm_cats:
                sel["uid"] = dm_cats[0]["uid"]
                sel["type"] = "cat"
            _rebuild_tree()
            _rebuild_editor()

    _rebuild_tree()
    _rebuild_editor()
    win.after(50, _try_restore)
