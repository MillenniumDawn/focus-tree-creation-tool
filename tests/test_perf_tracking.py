"""Smoke coverage for the perf tracking harness.

Deliberately tiny: the heavy timing lives in ``scripts/track_perf.py`` and
stays out of the default suite. These tests pin the report schema and the
determinism of the synthetic workloads, not the numbers.
"""

import json

import track_perf

from hoi4cm.core.undo import UndoStack
from hoi4cm.models import Focus, FocusDocument
from hoi4cm.perf import AREAS, focus_tree_text, run_all, run_area
from hoi4cm.perf.tracking import _focus_document, _undo_cycle

EXPECTED_AREAS = (
    "parse",
    "build",
    "batch_load",
    "undo",
    "graphics_scan",
    "scene",
    "export",
)


def test_tracked_areas_match_documented_set():
    assert tuple(AREAS) == EXPECTED_AREAS


def test_run_all_tiny_reports_every_area_with_schema():
    report = run_all(preset="tiny")
    assert [r.area for r in report.results] == list(EXPECTED_AREAS)
    for result in report.results:
        assert result.repeats == 2
        assert result.median_ms >= 0
        assert result.min_ms <= result.median_ms <= result.max_ms
        assert isinstance(result.workload, dict) and result.workload
        assert isinstance(result.extra, dict)


def test_run_area_subset_and_unknown_area():
    report = run_all(areas=["parse"], preset="tiny")
    assert [r.area for r in report.results] == ["parse"]
    assert report.results[0].workload["focuses"] == 12
    try:
        run_area("nope", preset="tiny")
    except KeyError:
        pass
    else:
        raise AssertionError("expected KeyError for unknown area")


def test_synthetic_workloads_are_deterministic():
    assert focus_tree_text(12) == focus_tree_text(12)
    first = run_area("parse", preset="tiny")
    second = run_area("parse", preset="tiny")
    assert first.workload == second.workload


def test_undo_fixture_is_a_populated_focus_document():
    document = _focus_document(30)
    assert isinstance(document, FocusDocument)
    assert len(document) == 30
    assert len(document.first_by_name) == 30
    assert document.id_set == frozenset(document)


def _fixture_cost(focus: Focus) -> int | float:
    assert isinstance(focus.cost, int | float)
    return focus.cost


def test_undo_fixture_pushes_share_the_document_id_set():
    document = _focus_document(30)
    first, second = list(document)[:2]
    cached = document.id_set
    stack = UndoStack()

    stack.push("one", document, touched_ids=(first,))
    document[second].cost = _fixture_cost(document[second]) + 1
    document.mark_content_changed()
    stack.push("two", document, touched_ids=(second,))

    assert document.id_set is cached
    assert stack._stack[0][3] is cached
    assert stack._stack[1][3] is cached


def test_sparse_undo_redo_keeps_membership_cache_until_insertion():
    document = _focus_document(30)
    first, second = list(document)[:2]
    cached = document.id_set
    stack = UndoStack()
    stack.push("edit", document, touched_ids=(first, second))
    for focus_id in (first, second):
        focus = document[focus_id]
        focus.cost = _fixture_cost(focus) + 1
    document.mark_content_changed()

    assert stack.undo(document, Focus.from_dict) is not None
    assert document.id_set is cached
    assert stack.redo(document, Focus.from_dict) is not None
    assert document.id_set is cached

    added = document.new_focus()
    document.extend((added,), replace=True)
    assert document.id_set is not cached
    assert document.id_set == cached | {added.id}


def test_undo_cycle_restores_values_through_the_document():
    document = _focus_document(30)
    first, second = list(document)[:2]
    before = (_fixture_cost(document[first]), _fixture_cost(document[second]))
    stack = UndoStack()

    steps = _undo_cycle(stack, document, first, second)

    assert len(steps) == 4
    assert (document[first].cost, document[second].cost) == (
        before[0] + 1,
        before[1] + 1,
    )
    assert len(stack) == 1
    assert stack.undo(document, Focus.from_dict) is not None
    assert (document[first].cost, document[second].cost) == before
    assert document.validate_indexes()


def test_report_json_roundtrip_has_expected_keys():
    payload = json.loads(run_all(areas=["build"], preset="tiny").to_json())
    assert payload["tool"] == "track_perf"
    assert payload["preset"] == "tiny"
    assert payload["python"] and payload["platform"]
    (entry,) = payload["areas"]
    assert entry["area"] == "build"
    assert {"median_ms", "min_ms", "max_ms", "workload", "extra"} <= set(entry)


def test_cli_writes_report_file(tmp_path):
    out = tmp_path / "perf.json"
    assert (
        track_perf.main(
            [
                "--areas",
                "parse",
                "--preset",
                "tiny",
                "--repeats",
                "1",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert [a["area"] for a in payload["areas"]] == ["parse"]


def test_cli_rejects_unknown_area():
    assert track_perf.main(["--areas", "nope", "--preset", "tiny"]) == 2
