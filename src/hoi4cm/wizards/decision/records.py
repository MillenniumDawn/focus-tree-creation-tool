"""Records of the Decision Maker: import, undo, autosave and defaults."""

from __future__ import annotations

import copy
import os
import re
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from functools import partial
from typing import Any

from hoi4cm.core import read_existing_file, read_file_with_encoding
from hoi4cm.core.logger import get_logger
from hoi4cm.mod import read_import_localisation
from hoi4cm.script.merge import merge_statements
from hoi4cm.script.syntax import (
    emit_scalar,
    extract_named_block,
    find_blocks,
    parse_script,
    tokenize,
)
from hoi4cm.wizards import _generators

# A category or a decision: the values of its form fields, by key.
type Record = dict[str, Any]
type Records = list[Record]
type Texts = Mapping[str, str]
# Path, whether it is a categories file, its categories, its decisions, the number of
# decisions, and the error that stopped the import.
type ImportResult = tuple[str, bool, Records, Records, int, Exception | None]
type UndoState = tuple[Records, Records, DecisionFiles | None]


def filter_record_list(
    cats: Records, decs_for: Callable[[str], Records], query: str
) -> list[tuple[Record, Records]]:
    """Categories to list with their decisions, narrowed by a search query.

    A category that matches keeps all its decisions. Otherwise it shows only
    the ones that match, and disappears when none do.
    """
    query = query.strip().lower()

    def matches(record: Record, id_key: str) -> bool:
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


# A decision with one of these keys is a mission.
_MISSION_KEYS = (
    "days_mission_timeout",
    "selectable_mission",
    "is_good",
    "activation",
    "timeout_effect",
)


def _import_mission(record: Record, fields: Mapping[str, Any]) -> None:
    """Fill in what makes the decision with these ``fields`` a mission."""
    if fields.get("is_good") in ("yes", "no"):
        record["is_good"] = fields["is_good"] == "yes"
    if fields.get("is_mission") == "yes" or any(key in fields for key in _MISSION_KEYS):
        record["is_mission"] = True
        # Keep a missing timeout missing; a later mission toggle keeps the default.
        timeout = fields.get("days_mission_timeout")
        record["mission_timeout"] = timeout if isinstance(timeout, str) else ""
        # An omitted selectable_mission is false for imported missions in HOI4.
        # Ordinary decisions retain the wizard default if converted later.
        record["selectable_mission"] = fields.get("selectable_mission") == "yes"


def import_decision_record(
    dec_name: str, dec_inner: str, cat_uid: str, loc: Texts, raw: str = ""
) -> Record:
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

    def _value(key: str) -> str | None:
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

    d["fire_only_once"] = fields.get("fire_only_once") == "yes"
    if _value("fixed_random_seed") not in (None, "yes"):
        d["fixed_random_seed"] = False
    _import_mission(d, fields)
    for dkey, hkey in {
        "cancel_if_not_visible": "cancel_if_not_visible",
        "targets_dynamic": "targets_dynamic",
        "target_non_existing": "target_non_existing",
        "war_target_complete": "war_with_target_on_complete",
        "war_target_remove": "war_with_target_on_remove",
    }.items():
        if _value(hkey) == "yes":
            d[dkey] = True

    if "custom_cost_trigger" in fields:
        d["cost_type"] = "custom"
        d["custom_cost_trigger"] = blocks.get("custom_cost_trigger", "")
        for key in ("custom_cost_text", "ai_hint_pp_cost"):
            if v := _value(key):
                d[key] = v
    elif d["cost"]:
        d["cost_type"] = "pp"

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
        d.update(decision_targeting(fields))
    d["_extras"] = _generators.capture_decision_extras(dec_inner)
    if raw:
        rendered = _generators.render_decision_fields(
            d, targeted=d["targeted"], cost_type=d["cost_type"]
        )
        d["_source"] = _generators.imported_source(raw, rendered.strip())

    return d


def _script_block(text: str, key: str) -> str | None:
    """Inner text of the first ``key = { ... }`` block in ``text``."""
    inner = extract_named_block(text, key)
    return inner.strip() if inner is not None else None


def _script_value(text: str, key: str) -> str | None:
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


def import_category_record(cat_name: str, cat_inner: str, loc: Texts) -> Record:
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


def _merge_category(categories: Records, record: Record) -> None:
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


def import_decision_file_blocks(
    raw: str,
    is_category_file: bool,
    loc: Texts,
    categories: Records,
    decisions: Records,
) -> int:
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


def merge_decisions_file(source: str, cats: Records, decs: Records) -> str:
    """The wizard's decisions in the layout of the ``source`` file.

    Comments, blank lines and anything outside the decisions stay as they are
    in ``source``, and only the blocks that were edited, added or removed
    change.
    """
    rendered = _generators.generate_decisions_file(cats, decs)
    loaded = {dec["_source"]["text"] for dec in decs if dec.get("_source")}
    in_file = [
        (name, [_unedited_block(*block, loaded) for block in find_blocks(inner)])
        for name, inner, _raw in find_blocks(source)
        if name not in ("add_namespace", "namespace")
    ]
    old = _generators.join_decision_blocks(in_file)
    if rendered == old:
        return source  # even one with braces the merge can't pair
    nested = {name for name, _blocks in in_file}
    merged = merge_statements(source, old, rendered, nested=nested)
    return rendered if merged is None else merged


def _unedited_block(name: str, inner: str, raw: str, loaded: Collection[str]) -> str:
    """What the wizard renders for a decision of a file as long as it is unedited.

    ``loaded`` holds the script of the decisions that were read from files. They
    render as that script, so there is no need to read them again.
    """
    script = raw.strip()
    if script in loaded:
        return "\t" + script
    record = import_decision_record(name, inner, "", {}, raw)
    return _generators.generate_decision_block(
        record, targeted=record["targeted"], cost_type=record["cost_type"]
    )


def merge_categories_file(source: str, cats: Records, loaded: Collection[str]) -> str:
    """The categories ``cats`` in the layout of the ``source`` file.

    A category that is in ``source`` but not in ``cats`` is removed only if it
    is in ``loaded``, the IDs the wizard read from that file.
    """
    in_file: Records = []
    import_decision_file_blocks(source, True, {}, in_file, [])
    by_id: dict[str, Record] = {}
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


def find_category_files(
    decision_paths: Iterable[str], cats: Records, loc: Texts
) -> dict[str, Records]:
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
        records: Records = []
        import_decision_file_blocks(raw, True, loc, records, [])
        records = [cat for cat in records if cat["cat_id"] in wanted]
        for cat in records:
            cat["_category_file"] = path
        if records:
            found[path] = records
            wanted -= {cat["cat_id"] for cat in records}
    return found


def forget_missing_files(cats: Records, mod_root: str | None) -> None:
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

    def note_imports(self, results: Iterable[ImportResult]) -> None:
        """Remember the files of :func:`read_decision_imports` ``results``."""
        for path, is_category, cats, _decs, _count, error in results:
            if error is not None:
                continue
            if is_category:
                ids = {cat["cat_id"] for cat in cats}
                self._loaded.setdefault(path, set()).update(ids)
            elif path not in self._decisions:
                self._decisions.append(path)

    def decisions_target(self, chosen: str | None, cats: Records, default: str) -> str:
        """The file for decisions that came from none."""
        origins = (cat.get("_decisions_file") for cat in cats)
        return chosen or next(filter(None, origins), "") or default

    def holds_decisions(self, path: str, cats: Records) -> bool:
        """Whether the wizard's decisions include those in ``path``."""
        return any(
            not decision_save_needs_confirmation(path, imported, True)
            for imported in self._decisions
        ) or any(cat.get("_decisions_file") == path for cat in cats)

    def holds_categories(self, path: str, cats: Records) -> bool:
        """Whether ``cats`` were read from the ``path`` categories file."""
        return path in self._loaded or any(
            cat.get("_category_file") == path for cat in cats
        )

    def decision_files(self, cats: Records, main_path: str) -> dict[str, Records]:
        """``{path: categories}`` for the decisions files to write."""
        if not self.holds_decisions(main_path, cats):
            return {main_path: list(cats)}
        # A file whose categories were all deleted still has to be written.
        groups: dict[str, Records] = {
            path: [] for path in (main_path, *self._decisions)
        }
        for cat in cats:
            groups.setdefault(cat.get("_decisions_file") or main_path, []).append(cat)
        return groups

    def category_files(self, cats: Records, new_path: str) -> dict[str, Records]:
        """``{path: categories}`` for the category files to write.

        Categories defined nowhere go to ``new_path``. Of several records with
        the same ID, only the first counts.
        """
        defined: dict[str, str] = {}
        for cat in cats:
            if cat.get("_category_file"):
                defined.setdefault(cat["cat_id"], cat["_category_file"])
        groups: dict[str, Records] = {path: [] for path in self._loaded}
        seen = set()
        for cat in cats:
            if cat["cat_id"] not in seen:
                seen.add(cat["cat_id"])
                path = defined.get(cat["cat_id"], new_path)
                groups.setdefault(path, []).append(cat)
        return groups

    def render_decisions(self, path: str, cats: Records, decs: Records) -> str:
        text = None
        if os.path.isfile(path) and self.holds_decisions(path, cats):
            text, _encoding = read_file_with_encoding(path)
        if text is None:
            return _generators.generate_decisions_file(cats, decs)
        return merge_decisions_file(text, cats, decs)

    def render_categories(self, path: str, cats: Records) -> str:
        text = None
        if self.holds_categories(path, cats):
            text, _encoding = read_file_with_encoding(path)
        if text is None:
            return _generators.generate_decision_categories_file(cats, [])
        return merge_categories_file(text, cats, self._loaded.get(path, ()))

    def renderers(
        self,
        decision_files: dict[str, Records],
        category_files: dict[str, Records],
        decs: Records,
    ) -> list[tuple[str, Callable[[], str]]]:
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


def import_localisation(
    yml_paths: Sequence[str], mod_root: str | None, source_path: str, language: str
) -> dict[str, str]:
    """Localisation for an import, or none when it cannot be read."""
    try:
        return read_import_localisation(
            yml_paths, mod_root, source_path, language=language
        )
    except Exception:  # pylint: disable=broad-exception-caught
        get_logger("decision").exception("import localisation failed")
        return {}


def is_category_path(path: str) -> bool:
    """Whether a .txt holds categories, going by its folder and name."""
    path = os.path.normpath(path)
    folder = os.path.basename(os.path.dirname(path)).casefold()
    name = os.path.basename(path).casefold()
    return folder == "categories" or name.endswith("_categories.txt")


def repeated_category_ids(paths: Iterable[str], cats: Records) -> list[str]:
    """IDs of loaded categories that the files at ``paths`` hold as well, sorted."""
    loaded = {cat["cat_id"] for cat in cats} - {"add_namespace", "namespace"}
    repeated: set[str] = set()
    for path in paths:
        try:
            raw, _encoding = read_existing_file(
                path, "decision category file could not be read"
            )
        except (OSError, ValueError) as exc:
            get_logger("decision").debug("duplicate scan failed %s: %s", path, exc)
            continue
        repeated |= loaded & set(
            re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\{", raw)
        )
    return sorted(repeated)


def scripted_loc_keys(raw: str) -> dict[str, str]:
    """Map each ``defined_text`` name to the localisation key of its first text."""
    return dict(
        re.findall(
            r"defined_text\s*=\s*\{[^}]*?name\s*=\s*(\S+)[^}]*?"
            r"localization_key\s*=\s*(\S+)",
            raw,
            re.DOTALL,
        )
    )


def scripted_loc_blocks(
    cats: Records, decs_for: Callable[[str], Records]
) -> list[dict[str, Any]]:
    """A ``defined_text`` for the name of every record, in list order."""
    blocks: list[dict[str, Any]] = []
    for cat in cats:
        ids = [cat["cat_id"], *(dec["dec_id"] for dec in decs_for(cat["uid"]))]
        blocks.extend(
            {"name": f"GET_{key}_name", "texts": [], "default": key}
            for key in map(str.strip, ids)
            if key
        )
    return blocks


def apply_record_texts(
    cats: Records, decs: Records, texts: Texts, name_key: str, desc_key: str
) -> int:
    """Set the names and descriptions ``texts`` has; return how many names it had.

    ``name_key`` and ``desc_key`` give the key of a record's text, with ``{id}``
    for the record's ID.
    """
    matched = 0
    records = [(cat, cat["cat_id"]) for cat in cats]
    records += [(dec, dec["dec_id"]) for dec in decs]
    for record, record_id in records:
        record_id = record_id.strip()
        name = texts.get(name_key.format(id=record_id))
        if name is not None:
            record["loc_name"] = name
            matched += 1
        desc = texts.get(desc_key.format(id=record_id))
        if desc is not None:
            record["loc_desc"] = desc
    return matched


def read_decision_imports(
    paths: Iterable[str], is_category_path: Callable[[str], bool], loc: Texts
) -> list[ImportResult]:
    """Read and parse decision import files into new records, off the Tk thread.

    Returns one ``(path, is_category, categories, decisions, count, error)``
    per path, in order. A file that fails has an ``error`` and no records, and
    does not stop the files picked with it.
    """
    results: list[ImportResult] = []
    for path in paths:
        is_category = is_category_path(path)
        categories: Records = []
        decisions: Records = []
        try:
            raw, encoding = read_existing_file(path, "decision file could not be read")
            count = import_decision_file_blocks(
                raw, is_category, loc, categories, decisions
            )
            for cat in categories:
                cat["_category_file" if is_category else "_decisions_file"] = path
        except Exception as e:
            results.append((path, is_category, [], [], 0, e))
            continue
        results.append((path, is_category, categories, decisions, count, None))
    results.extend(_implied_category_files(results, loc))
    return results


def _implied_category_files(
    results: list[ImportResult], loc: Texts
) -> list[ImportResult]:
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


def adopt_decision_imports(
    results: Iterable[ImportResult], categories: Records, decisions: Records
) -> tuple[int, list[str], list[str], list[Exception]]:
    """Add :func:`read_decision_imports` results to the wizard's records.

    Returns ``(count, decision_paths, category_paths, errors)``.
    """
    count = 0
    paths: dict[bool, list[str]] = {False: [], True: []}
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


def apply_decisions_code(
    raw: str, old_cats: Records, old_decs: Records
) -> tuple[Records, Records]:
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


def loaded_text_keys(cats: Records, decs: Records) -> set[str]:
    """The localisation keys of the records that were imported."""
    ids = [cat["cat_id"].strip() for cat in cats if cat.get("_source")]
    ids += [dec["dec_id"].strip() for dec in decs if dec.get("_source")]
    return {*ids, *(f"{record_id}_desc" for record_id in ids)}


def decision_save_needs_confirmation(
    target_path: str, import_source: str | None, target_exists: bool
) -> bool:
    """Return whether saving would overwrite a file not imported by the wizard."""
    if not target_exists:
        return False
    target = os.path.normcase(os.path.abspath(target_path))
    source = os.path.normcase(os.path.abspath(import_source)) if import_source else None
    return target != source


# Undo depth for the decision wizard: oldest snapshots are dropped past this.
DECISION_UNDO_LIMIT = 30


def snapshot_decision_state(cats: Records, decs: Records) -> tuple[Records, Records]:
    """Detached deep copy of the wizard's category and decision lists.

    Undo snapshots must not alias the live lists: edits mutate the records
    in place, so each snapshot stores its own copies.
    """
    return (copy.deepcopy(cats), copy.deepcopy(decs))


def push_decision_undo(
    stack: list[UndoState],
    cats: Records,
    decs: Records,
    files: DecisionFiles | None = None,
    limit: int = DECISION_UNDO_LIMIT,
) -> None:
    """Append a ``(cats, decs, files)`` copy, keeping at most ``limit`` entries.

    ``files`` is the wizard's :class:`DecisionFiles`. Without it, a save after an
    undone import would delete what the import had read from those files.
    """
    stack.append((*snapshot_decision_state(cats, decs), copy.deepcopy(files)))
    if len(stack) > limit:
        stack.pop(0)


def _valid_decision_state(cats: object, decs: object) -> bool:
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


def restore_decision_state(
    cats: Records, decs: Records, snapshot: Sequence[Records]
) -> None:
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


def serialize_decision_state(cats: Records, decs: Records) -> dict[str, Records]:
    """Return a detached ``{'cats': …, 'decs': …}`` autosave payload."""
    return copy.deepcopy({"cats": cats, "decs": decs})


def restore_decision_autosave(data: object) -> tuple[Records, Records] | None:
    """Validate and deduplicate a decoded autosave without touching live state.

    Empty, malformed, or orphan-only payloads return ``None``. Unknown
    category and decision fields are retained in the detached records.
    """
    if not isinstance(data, dict):
        return None
    cats: Any = data.get("cats")
    decs: Any = data.get("decs")
    if not _valid_decision_state(cats, decs) or not (cats or decs):
        return None
    cats, decs = dedup_decision_state(cats, decs)
    if not (cats or decs):
        return None
    return copy.deepcopy((cats, decs))


def dedup_decision_state(cats: Records, decs: Records) -> tuple[Records, Records]:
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


def new_category_record() -> Record:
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


def new_decision_record(cat_uid: object = "") -> Record:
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


def _decision_targets(value: Any) -> str:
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


def decision_targeting(fields: Mapping[str, Any]) -> dict[str, str]:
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


def decision_has_tags(dec: Record) -> bool:
    """Whether the record list shows a tag line under the decision's name."""
    return bool(dec["targeted"] != "none" or decision_pp_cost(dec) or dec["chain"])


def decision_pp_cost(dec: Record) -> str:
    """The political power cost to show, or an empty string."""
    return dec.get("cost", "").strip() if dec["cost_type"] == "pp" else ""
