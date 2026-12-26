"""Headless tests for the wizard state helpers in issue #165."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, cast

import pytest

from hoi4cm.script.syntax import parse_script
from hoi4cm.wizards.decision.records import (
    DECISION_UNDO_LIMIT,
    Selection,
    dedup_decision_state,
    listed_rows,
    push_decision_undo,
    restore_decision_autosave,
    restore_decision_state,
    row_after_delete,
    serialize_decision_state,
    snapshot_decision_state,
)
from hoi4cm.wizards.decision.window import record_shortcut_applies
from hoi4cm.wizards.national_spirit import (
    _ideas_target,
    _spirit_identity,
    spirit_autosave_snapshot,
)


def test_spirit_identity_accepts_only_scalar_picture_and_name():
    assert _spirit_identity({}, "TAG_id") == ("GFX_idea_TAG_id", "TAG_id")
    fields = parse_script("picture = icon name = key")
    assert _spirit_identity(fields, "TAG_id") == ("icon", "key")
    for invalid in ("picture = {}", "name = one name = two"):
        with pytest.raises(ValueError, match="TAG_id"):
            _spirit_identity(parse_script(invalid), "TAG_id")


def test_without_a_mod_the_selected_ideas_file_tells_its_folder(tmp_path):
    path = str(tmp_path / "common" / "ideas" / "Ukraine.txt")
    app = SimpleNamespace(index=SimpleNamespace(root=None), edit_ideas_file=path)
    assert _ideas_target(app, "UKR_new", None) == (str(tmp_path), path)
    app.index.root = "loaded_mod"
    assert _ideas_target(app, "UKR_new", None) == ("loaded_mod", path)


def _cat(uid: str, cat_id: str = "TAG_one", **extra: Any) -> dict[str, Any]:
    record = {"uid": uid, "cat_id": cat_id, "_extras": []}
    record.update(extra)
    return record


def _dec(uid: str, cat_uid: str = "c1", **extra: Any) -> dict[str, Any]:
    record = {"uid": uid, "cat_uid": cat_uid}
    record.update(extra)
    return record


# Rows of the decision list


def test_the_record_list_has_a_row_for_each_match():
    def named(record: dict[str, Any], id_key: str, name: str) -> dict[str, Any]:
        return {**record, id_key: name, "loc_name": ""}

    cats = [named(_cat(uid), "cat_id", f"{uid}_cat") for uid in ("A", "B")]
    decs = [
        named(_dec(uid, cat_uid), "dec_id", f"{uid}_dec")
        for cat_uid, uid in (("B", "b1"), ("A", "a1"), ("B", "b2"))
    ]

    def rows(query: str) -> list[str | None]:
        def decs_for(cat_uid: str) -> list[dict[str, Any]]:
            return [dec for dec in decs if dec["cat_uid"] == cat_uid]

        listed = listed_rows(cats, decs_for, query)
        assert [kind for kind, _uid in listed] == [
            "cat" if uid in ("A", "B") else "dec" for _kind, uid in listed
        ]
        return [uid for _kind, uid in listed]

    assert rows("") == ["A", "a1", "B", "b1", "b2"]
    assert rows("b2") == ["B", "b2"]
    assert rows("nothing") == []


@pytest.mark.parametrize(
    ("rows", "deleted", "left", "selected"),
    [
        ("A a b B c", "a", "A b B c", "b"),
        ("A a b B c", "b", "A a B c", "a"),
        ("A a B b", "a", "A B b", "A"),
        ("A a B b C", "B", "A a C", "C"),
        ("A a B b", "B", "A a", "A"),
        ("A a", "A", "", ""),
        # During a search, a category leaves the list with its last match.
        ("A a B b c", "a", "B b c", "b"),
        ("A a B b", "b", "A a", "a"),
        ("A a", "a", "", ""),
        # The search hides the deleted decision itself.
        ("A a", "b", "A a", ""),
    ],
)
def test_a_deleted_row_makes_way_for_its_neighbor(rows, deleted, left, selected):
    def parsed(names: str) -> list[Selection]:
        """Rows from their names. A capital letter is a category."""
        return [("cat" if name.isupper() else "dec", name) for name in names.split()]

    after = row_after_delete(parsed(rows), parsed(left), *parsed(deleted))
    assert after == (*parsed(selected), (None, None))[0]


# Decision undo and autosave helpers


def test_decision_undo_depth_is_bounded_at_thirty():
    stack = []
    for index in range(DECISION_UNDO_LIMIT + 5):
        push_decision_undo(stack, [_cat(f"c{index}")], [_dec(f"d{index}", f"c{index}")])
    assert len(stack) == DECISION_UNDO_LIMIT
    assert stack[0][0][0]["uid"] == "c5"
    assert stack[-1][0][0]["uid"] == "c34"


def test_decision_undo_snapshots_isolate_nested_mutable_values():
    cats = [_cat("c1", _extras=[{"value": ["original"]}])]
    decs = [_dec("d1", details={"value": ["original"]})]
    snapshot = snapshot_decision_state(cats, decs)

    cats[0]["_extras"][0]["value"].append("live")
    decs[0]["details"]["value"].append("live")
    assert snapshot[0][0]["_extras"] == [{"value": ["original"]}]
    assert snapshot[1][0]["details"] == {"value": ["original"]}

    snapshot[0][0]["_extras"][0]["value"].append("snapshot")
    assert cats[0]["_extras"][0]["value"] == ["original", "live"]


def test_restore_decision_state_is_in_place_and_detached():
    cats = [_cat("live")]
    decs = [_dec("live-dec", "live")]
    cats_id, decs_id = id(cats), id(decs)
    snapshot = snapshot_decision_state([_cat("saved")], [_dec("saved-dec", "saved")])

    restore_decision_state(cats, decs, snapshot)
    assert id(cats) == cats_id and id(decs) == decs_id
    assert cats == [_cat("saved")]
    assert decs == [_dec("saved-dec", "saved")]
    cats[0]["_extras"].append("live edit")
    assert snapshot[0][0]["_extras"] == []


def test_restore_decision_state_rejects_malformed_snapshot_atomically():
    cats = [_cat("live")]
    decs = [_dec("live-dec", "live")]
    before = (snapshot_decision_state(cats, decs), id(cats), id(decs))

    with pytest.raises(ValueError, match="invalid decision snapshot"):
        restore_decision_state(cats, decs, ([_cat("saved")], [{"uid": "no-cat-uid"}]))

    assert (cats, decs) == before[0]
    assert id(cats) == before[1] and id(decs) == before[2]


def test_serialize_decision_state_is_detached_and_preserves_unknown_fields():
    cats = [_cat("c1", note={"nested": [1]})]
    decs = [_dec("d1", note={"nested": [2]})]
    payload = serialize_decision_state(cats, decs)

    cats[0]["note"]["nested"].append(3)
    decs[0]["note"]["nested"].append(4)
    assert payload == {
        "cats": [_cat("c1", note={"nested": [1]})],
        "decs": [_dec("d1", note={"nested": [2]})],
    }


def test_restore_decision_autosave_deduplicates_by_uid_and_drops_orphans():
    payload = {
        "cats": [
            _cat("c1", "TAG_same", note="first"),
            _cat("c1", "TAG_duplicate", note="duplicate uid"),
            _cat("c2", "TAG_same", note="distinct uid"),
        ],
        "decs": [
            _dec("d1", "c1", unknown_field={"keep": True}),
            _dec("d2", "c2"),
            _dec("orphan", "missing"),
        ],
        "older_build_field": "preserved by source payload",
    }

    restored = restore_decision_autosave(payload)
    assert restored is not None
    assert restored == (
        [
            _cat("c1", "TAG_same", note="first"),
            _cat("c2", "TAG_same", note="distinct uid"),
        ],
        [_dec("d1", "c1", unknown_field={"keep": True}), _dec("d2", "c2")],
    )
    assert restored[0][0] is not payload["cats"][0]
    assert len(payload["cats"]) == 3 and len(payload["decs"]) == 3


def test_decision_autosave_json_round_trip_keeps_extra_fields():
    payload = serialize_decision_state(
        [_cat("c1", "TAG_é", old_field=["kept"])],
        [_dec("d1", old_decision_field={"nested": True})],
    )
    restored = restore_decision_autosave(json.loads(json.dumps(payload)))
    assert restored is not None
    assert restored == (payload["cats"], payload["decs"])


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {"cats": [], "decs": []},
        {"cats": 1, "decs": []},
        {"cats": [_cat("c1")], "decs": "bad"},
        {"cats": [1], "decs": []},
        {"cats": [{"uid": "c1"}], "decs": []},
        {"cats": [_cat("c1")], "decs": [{"uid": "d1"}]},
        {"cats": [], "decs": [_dec("orphan", "missing")]},
    ],
)
def test_malformed_or_empty_decision_autosave_is_not_restorable(payload):
    live_cats = [_cat("live")]
    live_decs = [_dec("live-dec", "live")]
    before = snapshot_decision_state(live_cats, live_decs)

    assert restore_decision_autosave(payload) is None
    assert (live_cats, live_decs) == before


def test_decision_dedup_is_non_mutating_and_keeps_same_cat_id():
    cats = [_cat("c1", "TAG_one"), _cat("c1", "TAG_one"), _cat("c2", "TAG_one")]
    decs = [_dec("d1", "c1"), _dec("orphan", "gone")]

    unique_cats, kept_decs = dedup_decision_state(cats, decs)
    assert [cat["uid"] for cat in unique_cats] == ["c1", "c2"]
    assert unique_cats[0] is cats[0]
    assert [dec["uid"] for dec in kept_decs] == ["d1"]
    assert len(cats) == 3 and len(decs) == 2


@pytest.mark.parametrize(
    ("widget_class", "applies"),
    [
        ("Entry", False),
        ("Text", False),
        ("Spinbox", False),
        ("TEntry", False),
        ("TCombobox", False),
        ("TSpinbox", False),
        ("Toplevel", True),
        ("Canvas", True),
        ("Button", True),
        ("Listbox", True),
        ("", True),
    ],
)
def test_record_shortcuts_yield_to_text_editing_widgets(widget_class, applies):
    assert record_shortcut_applies(widget_class) is applies


# National-spirit autosave snapshot


def test_spirit_snapshot_takes_collected_values_and_deep_copies_modifiers():
    values = {"mod_id": "MD", "loc_name": "Gründung"}
    modifiers: list[dict[str, Any]] = [
        {"key": "stability_weekly", "value": "0.1", "nested": ["a"]}
    ]
    snapshot = cast(dict[str, Any], spirit_autosave_snapshot(values, modifiers))

    values["mod_id"] = "changed"
    modifiers[0]["nested"].append("live")
    snapshot["modifiers"][0]["nested"].append("snapshot")
    assert snapshot["mod_id"] == "MD"
    assert snapshot["loc_name"] == "Gründung"
    assert snapshot["modifiers"][0]["nested"] == ["a", "snapshot"]
    assert modifiers[0]["nested"] == ["a", "live"]


def test_spirit_snapshot_accepts_empty_state():
    assert spirit_autosave_snapshot({}, []) == {"modifiers": []}
