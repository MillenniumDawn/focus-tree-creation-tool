"""Records of the Decision Maker: import, undo, autosave and defaults."""

from __future__ import annotations

import copy
import os
import re
import textwrap
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hoi4cm.core import (
    convert_newlines,
    read_existing_file,
    read_file_with_encoding,
)
from hoi4cm.core.logger import get_logger
from hoi4cm.mod import read_import_localisation
from hoi4cm.script.merge import emptied_blocks, merge_versions
from hoi4cm.script.syntax import (
    emit_scalar,
    extract_named_block,
    find_blocks,
    parse_script,
    unmatched_brace,
)
from hoi4cm.wizards import _generators
from hoi4cm.wizards._loaded import is_in_mod
from hoi4cm.wizards._texts import Text, TextChanges, saved_texts

# A category or a decision: the values of its form fields, by key.
type Record = dict[str, Any]
type Records = list[Record]
type Texts = Mapping[str, str]
# Path, whether it is a categories file, its categories, its decisions, the number of
# decisions, and the error that stopped the import.
type ImportResult = tuple[str, bool, Records, Records, int, Exception | None]
# Kind ("cat" or "dec") and uid of the selected record, None and None without one.
type Selection = tuple[str | None, str | None]
type UndoState = tuple[Records, Records, DecisionFiles | None, Selection]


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


def listed_rows(
    cats: Records, decs_for: Callable[[str], Records], query: str
) -> list[Selection]:
    """Every row of the record list with all its categories open, from the top."""
    rows: list[Selection] = []
    for cat, decs in filter_record_list(cats, decs_for, query):
        rows.append(("cat", cat["uid"]))
        rows.extend(("dec", dec["uid"]) for dec in decs)
    return rows


def row_after_delete(
    rows: list[Selection], left: list[Selection], deleted: Selection
) -> Selection:
    """The row to select once ``deleted`` is gone from ``rows``, which leaves ``left``.

    It is the next decision of the category, else the row above: the decision before
    it or the category itself. A category makes way for the next one, else for the
    one before it. A row that a search hid has no neighbors, so nothing is selected.
    """
    if deleted not in rows:
        return None, None
    place = rows.index(deleted)
    following, before = left[place : place + 1], left[:place]
    if deleted[0] == "cat":
        before = [row for row in before if row[0] == "cat"]
    elif following and following[0][0] == "cat":
        following = []
    return next(iter(following or before[-1:]), (None, None))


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
        blocks.setdefault(name, _without_indent(inner))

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


def _without_indent(inner: str) -> str:
    """The contents of a block as a form shows them, starting at the left margin."""
    return textwrap.dedent(inner).strip()


def _script_block(text: str, key: str) -> str | None:
    """Inner text of the first ``key = { ... }`` block in ``text``."""
    inner = extract_named_block(text, key)
    return _without_indent(inner) if inner is not None else None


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
    record["uid"] = existing["uid"]
    existing.update(record)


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
        raw = convert_newlines(raw, "\n")
        records: Records = []
        import_decision_file_blocks(raw, True, loc, records, [])
        records = [cat for cat in records if cat["cat_id"] in wanted]
        for cat in records:
            cat["_category_file"] = path
        if records:
            found[path] = records
            wanted -= {cat["cat_id"] for cat in records}
    return found


def _edited_file(path: str, loaded: str, edited: str) -> str:
    """The text of ``path`` with the changes from ``loaded`` to ``edited``.

    Anything else in the file stays, whether the wizard knows of it or not.
    """
    name = os.path.basename(path)
    text, _encoding = read_existing_file(path, f"{name} could not be read")
    if loaded == edited:
        return text
    # A category without decisions isn't rendered, but others can have added some.
    kept = "".join(
        f"\n{name} = {{\n}}\n" for name in emptied_blocks(text, loaded, edited)
    )
    merged = merge_versions(text, loaded, edited + kept)
    if merged is None:
        line = unmatched_brace(text)
        place = f" This line has an unmatched brace or quote:\n{line}" if line else ""
        raise ValueError(f"{name} was not saved. Correct its script first.{place}")
    return merged


@dataclass(eq=False)
class _Rendered:
    """What the wizard rendered when its records last matched a file."""

    text: str


class DecisionFiles:
    """The mod files the wizard's records came from, for saving back to them.

    A save compares the records with what they were when a file was last read or
    written, and changes only what differs. So it keeps what others have changed in
    the file since then.
    """

    def __init__(self) -> None:
        # By path. The categories of a categories file are kept apart, by their ID,
        # because an import can read some of them only.
        self._decisions: dict[str, _Rendered] = {}
        self._categories: dict[str, dict[str, _Rendered]] = {}
        # The texts each mod had for a record, by the mod's folder and the record's uid.
        self._texts: dict[str, dict[str, list[Text]]] = {}
        # The records whose texts in the mod aren't known, by uid. An older version of
        # the app stored them, or their texts came from .yml files the user picked.
        self._unsure: set[str] = set()
        # The files that a save has made, or written without an import of them.
        self._saved_to: set[str] = set()

    def copy(self) -> DecisionFiles:
        """These files for an undo step.

        The copy shares the texts and what was rendered. A file still holds an edit
        that was saved and then undone, so the next save has to change it back.
        """
        files = DecisionFiles()
        files._decisions = dict(self._decisions)
        files._categories = dict(self._categories)
        files._texts = self._texts
        files._unsure = self._unsure
        files._saved_to = self._saved_to
        return files

    def keep_saved(self, undone: DecisionFiles) -> None:
        """Add the files that a save has written since this undo step.

        ``undone`` are the wizard's files up to now. Those from an undone import are
        left out, so that a save doesn't change them.
        """
        for path in self._saved_to:
            if path in undone._decisions:
                self._decisions.setdefault(path, undone._decisions[path])
            if path in undone._categories:
                self._categories.setdefault(path, undone._categories[path])

    def to_autosave(self, uids: Collection[str]) -> dict[str, Any]:
        """The files in the form :meth:`from_autosave` reads.

        ``uids`` are those of the records that the window has.
        """
        return {
            "decisions": {path: seen.text for path, seen in self._decisions.items()},
            "categories": {
                path: {cat_id: seen.text for cat_id, seen in blocks.items()}
                for path, blocks in self._categories.items()
            },
            "texts": {
                folder: {uid: known[uid] for uid in uids if uid in known}
                for folder, known in self._texts.items()
            },
            "unsure": [uid for uid in uids if uid in self._unsure],
        }

    @classmethod
    def from_autosave(cls, data: Any, records: Records) -> DecisionFiles:
        """The files of an autosave with these ``records``.

        An autosave from an older version has none. A save then puts the records into
        the files they came from, but deletes nothing there.
        """
        files = cls()
        with suppress(AttributeError, KeyError, TypeError):
            for path, text in data["decisions"].items():
                files._decisions[path] = _Rendered(str(text))
            for path, blocks in data["categories"].items():
                files._categories[path] = {
                    cat_id: _Rendered(str(text)) for cat_id, text in blocks.items()
                }
            for folder, known in data["texts"].items():
                files._texts[folder] = dict(known)
            files._unsure.update(data["unsure"])
            return files
        files._unsure.update(rec["uid"] for rec in records if rec.get("_source"))
        return files

    def note_imports(
        self, results: Sequence[ImportResult], texts_from: str | None = None
    ) -> None:
        """Remember the files of :func:`read_decision_imports` ``results``.

        ``texts_from`` is the mod that the texts of the records were read from. It is
        None for texts from other files, which a save compares with those of the mod.
        """
        # New records go to the file noted last. Of several files picked together,
        # that is the first.
        for path, is_category, cats, decs, _count, error in reversed(results):
            if error is not None:
                continue
            if texts_from:
                self.note_texts_saved(texts_from, cats, decs, ())
            else:
                self._unsure.update(record["uid"] for record in (*cats, *decs))
            if is_category:
                known = self._categories.pop(path, {})
                self._categories[path] = {**known, **_category_blocks(cats)}
            else:
                self._decisions.pop(path, None)
                rendered = _generators.generate_decisions_script(cats, decs)
                self._decisions[path] = _Rendered(rendered)

    def note_decisions_saved(self, path: str, cats: Records, decs: Records) -> None:
        """Remember that ``path`` holds the decisions of ``cats`` now."""
        if path not in self._decisions:
            self._saved_to.add(path)
        rendered = _generators.generate_decisions_script(cats, decs)
        self._decisions.setdefault(path, _Rendered("")).text = rendered
        for cat in cats:
            cat.setdefault("_decisions_file", path)

    def note_categories_saved(self, path: str, cats: Records) -> None:
        """Remember that ``path`` defines ``cats`` now."""
        if path not in self._categories:
            self._saved_to.add(path)
        known = self._categories.setdefault(path, {})
        blocks = _category_blocks(cats)
        for cat_id in known.keys() - blocks.keys():
            known.pop(cat_id).text = ""
        for cat_id, block in blocks.items():
            known.setdefault(cat_id, block).text = block.text
        for cat in cats:
            cat.setdefault("_category_file", path)

    def note_texts_saved(
        self, mod_root: str, cats: Records, decs: Records, kept: Collection[str]
    ) -> None:
        """Remember that the mod has the texts of these records now.

        It has other ones for the ``kept`` keys.
        """
        known = self._texts.setdefault(str(Path(mod_root).resolve()), {})
        for record, texts in _generators.decision_texts(cats, decs):
            uid = record["uid"]
            known[uid] = saved_texts(texts, known.get(uid), kept)
            self._unsure.discard(uid)

    def text_changes(self, mod_root: str, cats: Records, decs: Records) -> TextChanges:
        """The names and descriptions that the mod doesn't have yet."""
        in_mod = self._texts.get(str(Path(mod_root).resolve()), {})
        changes = TextChanges()
        for record, texts in _generators.decision_texts(cats, decs):
            uid = record["uid"]
            changes.add(texts, None if uid in self._unsure else in_mod.get(uid, ()))
        return changes

    def holds_decisions(self, path: str, cats: Records) -> bool:
        """Whether the wizard's decisions include those in ``path``."""
        return path in self._decisions or any(
            cat.get("_decisions_file") == path for cat in cats
        )

    def holds_categories(self, path: str, cats: Records) -> bool:
        """Whether the wizard's categories include those in ``path``."""
        return path in self._categories or any(
            cat.get("_category_file") == path for cat in cats
        )

    def decision_files(
        self, cats: Records, mod_root: str, default: str
    ) -> dict[str, Records]:
        """``{path: categories}`` for the decisions files of the mod to write.

        New categories, and those from outside the mod, go to the file of the mod that
        was read last, or else to ``default``.
        """
        known, last = _files_in_mod(
            self._decisions, "_decisions_file", cats, mod_root, default
        )
        # A file whose categories were all deleted still has to be written.
        groups: dict[str, Records] = {
            path: [] for path in self._decisions if path in known
        }
        for cat in cats:
            path = cat.get("_decisions_file")
            groups.setdefault(path if path in known else last, []).append(cat)
        return groups

    def category_files(
        self, cats: Records, mod_root: str, default: str
    ) -> dict[str, Records]:
        """``{path: categories}`` for the category files of the mod to write.

        Categories the mod doesn't define go to its file that was read last, or else to
        ``default``. Of several records with the same ID, only the first counts.
        """
        known, last = _files_in_mod(
            self._categories, "_category_file", cats, mod_root, default
        )
        defined = {
            cat["cat_id"]: cat["_category_file"]
            for cat in cats
            if cat.get("_category_file") in known
        }
        groups: dict[str, Records] = {
            path: [] for path in self._categories if path in known
        }
        seen = set()
        for cat in cats:
            if cat["cat_id"] not in seen:
                seen.add(cat["cat_id"])
                groups.setdefault(defined.get(cat["cat_id"], last), []).append(cat)
        return groups

    def render_decisions(self, path: str, cats: Records, decs: Records) -> str:
        """What a save writes to the ``path`` decisions file."""
        if not (os.path.isfile(path) and self.holds_decisions(path, cats)):
            return _generators.generate_decisions_file(cats, decs)
        loaded = self._decisions.get(path)
        edited = _generators.generate_decisions_script(cats, decs)
        return _edited_file(path, loaded.text if loaded else "", edited)

    def render_categories(self, path: str, cats: Records) -> str:
        """What a save writes to the ``path`` categories file."""
        if not (os.path.isfile(path) and self.holds_categories(path, cats)):
            return _generators.generate_decision_categories_file(cats, [])
        loaded = self._categories.get(path, {})
        blocks = _category_blocks(cats)
        # In the same order, the two texts are equal when nothing was edited.
        ordered = [
            blocks[cat_id] for cat_id in {**loaded, **blocks} if cat_id in blocks
        ]
        return _edited_file(
            path,
            "".join("\n\n" + block.text for block in loaded.values()),
            "".join("\n\n" + block.text for block in ordered),
        )


def _files_in_mod(
    files: Iterable[str], key: str, cats: Records, mod_root: str, default: str
) -> tuple[set[str], str]:
    """The files of this mod, and the one that was read last or else ``default``.

    The window can stay open while another mod is loaded, and files can be imported
    from anywhere.
    """
    # A session from an older version knows its files only by the records.
    paths = [*(cat[key] for cat in cats if key in cat), *files]
    known = {path for path in set(paths) if is_in_mod(path, mod_root)}
    return known, next((path for path in reversed(paths) if path in known), default)


def _category_blocks(cats: Records) -> dict[str, _Rendered]:
    """What the wizard renders for each category, by ID."""
    return {
        cat["cat_id"]: _Rendered(_generators.generate_category_block(cat))
        for cat in cats
    }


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
            raw, _encoding = read_existing_file(path, "decision file could not be read")
            count = import_decision_file_blocks(
                convert_newlines(raw, "\n"), is_category, loc, categories, decisions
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
) -> tuple[int, list[Exception]]:
    """Add :func:`read_decision_imports` results to the wizard's records.

    Returns the number of decisions and the errors.
    """
    count = 0
    errors = []
    for _path, is_category, cats, decs, imported, error in results:
        if error is not None:
            errors.append(error)
        elif is_category:
            for cat in cats:
                _merge_category(categories, cat)
        else:
            categories.extend(cats)
            decisions.extend(decs)
        count += imported
    return count, errors


def _take_category(
    cat_id: str, dec_ids: Collection[str], known: Records, decs: Records
) -> Record:
    """A copy of the record for a category in the code, or a new one.

    When several files have decisions of one category, there is a ``known`` record for
    each file, and the code has the category as often. The record is the one that has
    the decisions in the block. It is taken out of ``known``, unless it is the last.
    """
    if not known:
        return {**new_category_record(), "cat_id": cat_id, "loc_name": cat_id}
    homes = [dec["cat_uid"] for dec in decs if dec["dec_id"] in dec_ids]
    found = max(known, key=lambda cat: homes.count(cat["uid"]))
    if len(known) > 1:
        known.remove(found)
    return copy.deepcopy(found)


def apply_decisions_code(
    raw: str, old_cats: Records, old_decs: Records
) -> tuple[Records, Records]:
    """Re-import edited decisions-file code against the current wizard records.

    Decisions go through :func:`import_decision_record`, the file importer's
    parser. The decisions file holds no category fields, so a category that
    already exists keeps its record (uid, metadata, extras); a new one starts
    from defaults. Categories without decisions are not in the code and are
    kept. Decisions keep their uid, localisation and chain by ID. Returns
    ``(cats, decs)``; raises ``ValueError`` for unusable code.
    """
    if line := unmatched_brace(raw):
        raise ValueError(f"This line has an unmatched brace or quote:\n{line}")
    category_blocks = [
        block
        for block in find_blocks(raw)
        if block[0] not in ("add_namespace", "namespace")
    ]
    if not category_blocks:
        raise ValueError("no decision blocks found")
    old_by_id: dict[str, Records] = {}
    for cat in old_cats:
        old_by_id.setdefault(cat["cat_id"], []).append(cat)
    loc = {}
    replaced: dict[str, Records] = {}
    for dec in old_decs:
        loc[dec["dec_id"]] = dec["loc_name"]
        loc[dec["dec_id"] + "_desc"] = dec["loc_desc"]
        replaced.setdefault(dec["dec_id"], []).append(dec)
    cats = []
    decs = []
    for cat_name, cat_inner, _ in category_blocks:
        blocks = find_blocks(cat_inner)
        names = {block[0] for block in blocks}
        cat = _take_category(cat_name, names, old_by_id.get(cat_name, []), old_decs)
        cats.append(cat)
        for dec_name, dec_inner, dec_raw in blocks:
            dec = import_decision_record(dec_name, dec_inner, cat["uid"], loc, dec_raw)
            if replaced.get(dec_name):
                old = replaced[dec_name].pop(0)
                dec.update(uid=old["uid"], chain=old["chain"])
            decs.append(dec)
    # The code tab omits empty categories, so the user cannot have removed them. Of a
    # category that is still there, no record goes: one of them has its icon and texts.
    in_code = {cat["uid"] for cat in cats}
    kept_ids = {cat["cat_id"] for cat in cats}
    used_uids = {dec["cat_uid"] for dec in old_decs}
    for index, cat in enumerate(old_cats):
        if cat["uid"] not in in_code and (
            cat["uid"] not in used_uids or cat["cat_id"] in kept_ids
        ):
            cats.insert(index, copy.deepcopy(cat))
    return cats, decs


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
    selected: Selection = (None, None),
    limit: int = DECISION_UNDO_LIMIT,
) -> None:
    """Append a ``(cats, decs, files, selected)`` copy, at most ``limit`` entries.

    ``files`` is the wizard's :class:`DecisionFiles`. Without it, a save after an
    undone import would delete what the import had read from those files. ``selected``
    is the record the undo goes back to.
    """
    copies = snapshot_decision_state(cats, decs)
    stack.append((*copies, files and files.copy(), selected))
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
