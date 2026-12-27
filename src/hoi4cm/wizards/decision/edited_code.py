"""Takes the decisions file back into the records after an edit to its code."""

from __future__ import annotations

import copy
from collections import Counter
from collections.abc import Iterable, Sequence
from difflib import SequenceMatcher
from typing import NamedTuple

from hoi4cm.script.merge import renamed_blocks
from hoi4cm.script.syntax import find_blocks, unmatched_brace
from hoi4cm.wizards._generators import generate_decision_block
from hoi4cm.wizards.decision.records import (
    Record,
    Records,
    import_decision_record,
    new_category_record,
)


class _Decision(NamedTuple):
    """A decision in the code, and the category it stands in."""

    cat_id: str
    dec_id: str
    contents: str
    # All of it, with its ID.
    script: str


def _starts(ids: Iterable[str]) -> dict[str, str]:
    """What stands before each ending that is at least half of an ID."""
    return {
        record_id[place + 1 :]: record_id[: place + 1]
        for record_id in ids
        for place in range(len(record_id) // 2)
        if record_id[place] == "_"
    }


def _known_records(
    code: Sequence[_Decision], cats: Records, decs: Records
) -> list[Record | None]:
    """The record of each decision in the code, or None for a new one."""
    cat_ids = {cat["uid"]: cat["cat_id"] for cat in cats}
    # In the order of the code before the edit.
    old = [dec for uid in cat_ids for dec in decs if dec["cat_uid"] == uid]
    left = {dec["uid"]: dec for dec in old}
    known: dict[int, Record] = {}

    def take(old_keys: Iterable[object], new_keys: Iterable[object]) -> None:
        """Pair what is left of both by these keys."""
        waiting: dict[object, list[str]] = {}
        for uid, key in zip(left, old_keys, strict=True):
            waiting.setdefault(key, []).append(uid)
        for at, key in enumerate(new_keys):
            if at not in known and waiting.get(key):
                known[at] = left.pop(waiting[key].pop(0))

    take(
        [(cat_ids[dec["cat_uid"]], dec["dec_id"]) for dec in old],
        [(decision.cat_id, decision.dec_id) for decision in code],
    )
    ids = [decision.dec_id for decision in code]
    take([dec["dec_id"] for dec in left.values()], ids)  # moved to another category
    # A prefix can be replaced in all of the text, which changes the scripts, too.
    starts = _starts(dec["dec_id"] for dec in left.values())
    new_starts = _starts(dec_id for at, dec_id in enumerate(ids) if at not in known)
    prefixes = Counter(
        (start, new_starts[ending])
        for ending, start in starts.items()
        if ending in new_starts
    )
    for (prefix, new_prefix), count in prefixes.items():
        if count > 1:
            old_ids = [dec["dec_id"] for dec in left.values()]
            take([new_prefix + old_id.removeprefix(prefix) for old_id in old_ids], ids)
    # Another new ID belongs to what is gone from its place, if most of that is there.
    matcher = SequenceMatcher(None, [dec["dec_id"] for dec in old], ids, autojunk=False)
    for _tag, start, end, first, last in matcher.get_opcodes():
        gone = [dec for dec in old[start:end] if dec["uid"] in left]
        blocks = {dec["uid"]: generate_decision_block(dec) for dec in gone}
        new = [at for at in range(first, last) if at not in known]
        scripts = {str(at): code[at].script for at in new}
        for place, uid in renamed_blocks(blocks, scripts).items():
            known[int(place)] = left.pop(uid)
    return [known.get(at) for at in range(len(code))]


def _name(record: Record, id_key: str, new_id: str) -> str:
    """The name of a record under its new ID, which stands in for a missing name."""
    return new_id if record["loc_name"] == record[id_key] else record["loc_name"]


class _Categories:
    """The categories before an edit, to find each one of the code in."""

    def __init__(self, cats: Records, decs: Records, ids: set[str]) -> None:
        self._waiting: dict[str, Records] = {}
        for cat in cats:
            self._waiting.setdefault(cat["cat_id"], []).append(cat)
        self._gone = [cat for cat in cats if cat["cat_id"] not in ids]
        self._sizes = Counter(dec["cat_uid"] for dec in decs)

    def take(self, cat_id: str, decs: Sequence[Record | None]) -> Record:
        """A copy of the record for a category with these decisions, or a new one.

        When several files have decisions of one category, there is a record for each
        file, and the code has the category as often. The record is the one that has
        the decisions. It is only taken once, unless it is the last. A category with a
        new ID is the one that most of its decisions were in, if that is gone.
        """
        homes = Counter(dec["cat_uid"] for dec in decs if dec)
        found = self._waiting.get(cat_id) or [
            cat for cat in self._gone if 2 * homes[cat["uid"]] > self._sizes[cat["uid"]]
        ]
        if not found:
            return {**new_category_record(), "cat_id": cat_id, "loc_name": cat_id}
        record = max(found, key=lambda cat: homes[cat["uid"]])
        if len(found) > 1:
            found.remove(record)
        name = _name(record, "cat_id", cat_id)
        return {**copy.deepcopy(record), "cat_id": cat_id, "loc_name": name}


def apply_decisions_code(
    raw: str, old_cats: Records, old_decs: Records
) -> tuple[Records, Records]:
    """Re-import edited decisions-file code against the current wizard records.

    Decisions go through :func:`import_decision_record`, the file importer's
    parser. The decisions file holds no category fields, so a category that
    already exists keeps its record (uid, metadata, extras); a new one starts
    from defaults. Categories without decisions are not in the code and are
    kept. Decisions keep their uid, localisation and chain, also under a new ID.
    Returns ``(cats, decs)``; raises ``ValueError`` for unusable code.
    """
    if line := unmatched_brace(raw):
        raise ValueError(f"This line has an unmatched brace or quote:\n{line}")
    blocks = [
        (cat_id, [_Decision(cat_id, *block) for block in find_blocks(inner)])
        for cat_id, inner, _script in find_blocks(raw)
    ]
    if not blocks:
        raise ValueError("no decision blocks found")
    code = [decision for _cat_id, inside in blocks for decision in inside]
    known = _known_records(code, old_cats, old_decs)
    loc = {}
    for decision, old in zip(code, known, strict=True):
        if old:
            loc[decision.dec_id] = _name(old, "dec_id", decision.dec_id)
            loc[decision.dec_id + "_desc"] = old["loc_desc"]
    before = _Categories(old_cats, old_decs, {cat_id for cat_id, _inside in blocks})
    cats = []
    decs = []
    place = 0
    for cat_id, inside in blocks:
        olds = known[place : place + len(inside)]
        place += len(inside)
        cat = before.take(cat_id, olds)
        cats.append(cat)
        for decision, old in zip(inside, olds, strict=True):
            dec = import_decision_record(
                decision.dec_id, decision.contents, cat["uid"], loc, decision.script
            )
            if old:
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
