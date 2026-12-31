"""Focuses that have their place relative to another one, when that one changes.

A file gives most focuses as an offset to the focus in ``relative_position_id``.
A change to that focus has to leave them where the canvas has them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import fields
from types import MethodType, SimpleNamespace
from typing import Any, cast

import pytest
from ui_fakes import AppFake

import hoi4cm.app as app_module
from hoi4cm.focus_tree.build import build_focuses
from hoi4cm.focus_tree.export import export_focus_tree, export_main_tree
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.models import Focus, FocusSidebarValues
from hoi4cm.ui.theme import XGRID, YGRID

type Places = dict[str, tuple[float, float, str | None]]

_FOCUSES = """
	focus = {
		id = TST_top
		icon = GFX_goal
		x = 5
		y = 1
	}
	focus = {
		id = TST_middle
		icon = GFX_goal
		x = 1
		y = 1
		relative_position_id = TST_top
	}
	focus = {
		id = TST_low
		icon = GFX_goal
		x = 2
		y = 1
		relative_position_id = TST_middle
	}
"""
_MAIN_FILE = f"focus_tree = {{\n\tid = TST_tree\n{_FOCUSES}}}\n"
_SHARED_FILE = _FOCUSES.replace("\tfocus =", "shared_focus =")
_AS_LOADED: Places = {
    "TST_top": (5, 1, None),
    "TST_middle": (1, 1, "TST_top"),
    "TST_low": (2, 1, "TST_middle"),
}


def _as_app(app: AppFake) -> app_module.App:
    return cast(app_module.App, app)


def _load(tree_idx: int, text: str = "", country_tag: str = "") -> AppFake:
    text = text or (_SHARED_FILE if tree_idx else _MAIN_FILE)
    parsed = parse_focus_tree(text, "TST.txt")
    app = AppFake(build_focuses(parsed, tree_idx=tree_idx, country_tag=country_tag))
    stub = cast(Any, app)
    stub._push_undo = MethodType(app_module.App._push_undo, app)
    stub.focus_get = lambda: None
    return app


def _exported(app: AppFake, tree_idx: int, country_tag: str = "") -> Places:
    """What the file says about each focus. Read back, it must match the canvas."""
    info: dict[str, Any] = {
        "tree_id": "TST_tree",
        "country_tag": "TST",
        "type": "shared",
        "had_wrapper": False,
        "shared_focuses": [],
        "joint_focuses": [],
    }
    export = export_focus_tree if tree_idx else export_main_tree
    text = export([*app.focuses.values()], info, focus_lookup=app.focuses)
    parsed = parse_focus_tree(text, "exported.txt")
    assert {
        focus.name: (focus.x, focus.y)
        for focus in build_focuses(parsed, tree_idx, country_tag=country_tag)
    } == {focus.name: (focus.x, focus.y) for focus in app.focuses.values()}
    return {
        block["id"]: (
            float(block["x"]),
            float(block["y"]),
            block.get("relative_position_id"),
        )
        for block in parsed.focuses_data
    }


def _focus(app: AppFake, name: str) -> Focus:
    return app.focuses.by_name[name]


def _type(app: AppFake, target: str, changes: dict[str, Any]) -> None:
    """Select ``target`` and type ``changes`` into the side panel."""
    focus = app.selected = _focus(app, target)
    shown = {
        field.name: getattr(focus, field.name) for field in fields(FocusSidebarValues)
    }
    values = FocusSidebarValues(**{**shown, "offsets": (), **changes})
    cast(Any, app)._read_sidebar_values = lambda: values


def _apply(target: str, **changes: Any) -> Callable[[AppFake], None]:
    def edit(app: AppFake) -> None:
        _type(app, target, changes)
        app_module.App._apply(_as_app(app))

    return edit


def _select_another(target: str, **changes: Any) -> Callable[[AppFake], None]:
    def edit(app: AppFake) -> None:
        _type(app, target, changes)
        app_module.App._autosave(_as_app(app))

    return edit


def _edit_code(target: str, *changes: tuple[str, str]) -> Callable[[AppFake], None]:
    def edit(app: AppFake) -> None:
        focus = _focus(app, target)
        code = app_module.App._build_focus_code(_as_app(app), focus)
        for old, new in changes:
            assert old in code
            code = code.replace(old, new, 1)
        assert app_module.App._apply_focus_code(_as_app(app), focus, code) is True

    return edit


@pytest.mark.parametrize("edit", [_apply, _select_another, _edit_code])
def test_a_focus_that_waits_for_a_name_keeps_its_offset(edit):
    """Its anchor isn't loaded. Another focus gets the name of that, and moves."""
    app = _load(1)
    _focus(app, "TST_low").relative_position_id = "TST_new"
    app.focuses.touch()
    if edit is _edit_code:
        edit("TST_top", ("id = TST_top", "id = TST_new"), ("x = 5", "x = 7"))(app)
    else:
        edit("TST_top", name="TST_new", x=7)(app)
    assert (_focus(app, "TST_new").x, _focus(app, "TST_low")._rel_dx) == (7, 2)
    assert _focus(app, "TST_middle")._rel_dx == -1
    app_module.App._undo(_as_app(app))
    assert _focus(app, "TST_low")._rel_dx == 2
    assert _focus(app, "TST_middle")._rel_dx == 1


@pytest.mark.parametrize("tree_idx", [0, 1], ids=["main", "shared"])
def test_an_export_after_unloading_an_anchor_keeps_the_offset(tree_idx):
    app = _load(tree_idx)
    top = _focus(app, "TST_top")
    app.focuses.delete_many((top.id,), clean_references=False)
    export = export_focus_tree if tree_idx else export_main_tree
    info = {"tree_id": "T", "country_tag": "TST", "had_wrapper": False}
    text = export([*app.focuses.values()], info, focus_lookup=app.focuses)
    middle, _low = parse_focus_tree(text, "exported.txt").focuses_data
    assert (middle["x"], middle["y"]) == ("1", "1")
    assert middle["relative_position_id"] == "TST_top"


def _drag(target: str, dx: int, dy: int) -> Callable[[AppFake], None]:
    def edit(app: AppFake) -> None:
        focus = _focus(app, target)
        app._drag = {
            "id": focus.id,
            "cx": 0,
            "cy": 0,
            "sx": focus.x,
            "sy": focus.y,
            "moved": False,
            "undo_pushed": False,
            "last_snap": (focus.x, focus.y),
        }
        for step in (1, 2):  # A drag comes in several events.
            event = SimpleNamespace(x=step * dx * XGRID / 2, y=step * dy * YGRID / 2)
            app._foc_mv(focus.id, event)

    return edit


def _nudge(*targets: str) -> Callable[[AppFake], None]:
    def edit(app: AppFake) -> None:
        app._multi_sel = {_focus(app, target).id for target in targets}
        app_module.App._nudge_selection(_as_app(app), 1, 0)

    return edit


def _delete(target: str) -> Callable[[AppFake], None]:
    def edit(app: AppFake) -> None:
        app.selected = _focus(app, target)
        app_module.App._delete_focus(_as_app(app))

    return edit


def _delete_selected(*targets: str) -> Callable[[AppFake], None]:
    def edit(app: AppFake) -> None:
        app._multi_sel = {_focus(app, target).id for target in targets}
        app_module.App._delete_selected(_as_app(app))

    return edit


@pytest.mark.parametrize("country_tag", ["TST", "OTH"])
def test_a_deleted_focus_leaves_its_offsets_to_what_is_placed_relative_to_it(
    country_tag: str,
):
    """The game moves a focus along when an offset moves the one it is relative to."""
    text = _SHARED_FILE
    for name, x, trigger in (
        ("TST_top", -3, "original_tag = TST"),
        ("TST_middle", 20, "has_completed_focus = TST_top"),
        ("TST_low", 7, "original_tag = TST"),
    ):
        line = f"\t\tid = {name}\n"
        offset = f"\t\toffset = {{ x = {x} y = 1 trigger = {{ {trigger} }} }}\n"
        assert text.count(line) == 1
        text = text.replace(line, line + offset)
    app = _load(1, text, country_tag)
    top, middle, low = (focus.offsets for focus in app.focuses.values())
    place = _focus(app, "TST_low").x, _focus(app, "TST_low").y

    def written() -> tuple[float | None, float | None, list[dict[str, object]]]:
        info = {"tree_id": "T", "type": "shared", "had_wrapper": False}
        text = export_focus_tree(
            [*app.focuses.values()], info, focus_lookup=app.focuses
        )
        again = _focus(_load(1, text, country_tag), "TST_low")
        focus = _focus(app, "TST_low")
        assert (focus.x, focus.y) == (again.x, again.y) == place
        return again._raw_gx, again._raw_gy, focus.offsets

    assert written() == (2, 1, low)
    _delete("TST_middle")(app)
    assert written() == (3, 2, [*low, *middle])
    _delete("TST_top")(app)
    assert written() == (8, 3, [*low, *middle, *top])
    app_module.App._undo(_as_app(app))
    app_module.App._undo(_as_app(app))
    assert written() == (2, 1, low)


def test_the_form_shows_the_offsets_that_a_focus_gets_from_a_deleted_one(
    monkeypatch: pytest.MonkeyPatch,
):
    """Or else the next click would write the old ones back."""
    monkeypatch.setattr(app_module.messagebox, "askyesno", lambda *_a, **_kw: True)
    app = _load(1)
    app.selected = low = _focus(app, "TST_low")
    _delete_selected("TST_middle")(app)
    assert app.selected is low
    cast(Any, app)._populate.assert_called_once_with(low)


@pytest.mark.parametrize(
    "others", ["original_tag = TST", "OR = { original_tag = AAA original_tag = TST }"]
)
def test_an_offset_for_all_other_countries_does_not_move_a_focus(others: str):
    offsets = (
        "\t\toffset = { x = 7 trigger = { original_tag = TST } }\n"
        f"\t\toffset = {{ x = -7 trigger = {{ NOT = {{ {others} }} }} }}\n"
    )
    line = "\t\tid = TST_top\n"
    app = _load(1, _SHARED_FILE.replace(line, line + offsets), "TST")
    assert _focus(app, "TST_top").x - _focus(_load(1), "TST_top").x == 7


def test_the_offset_of_a_deleted_focus_counts_when_its_anchor_is_loaded_later():
    first, middle, low = (
        f"shared_focus{part}" for part in _SHARED_FILE.split("shared_focus")[1:]
    )
    offset = "\t\toffset = { x = 20 y = 3 trigger = { original_tag = TST } }\n"
    middle = middle.replace("\t\tx = 1\n", f"{offset}\t\tx = 1\n")
    app = _load(1, middle + low, "TST")
    _delete("TST_middle")(app)

    [top] = build_focuses(
        parse_focus_tree(first, "top.txt"),
        tree_idx=2,
        existing_focuses=app.focuses.values(),
    )

    focus = _focus(app, "TST_low")
    assert (focus.x, focus.y) == (top.x + 1 + 20 + 2, top.y + 1 + 3 + 1)
    assert (focus._raw_gx, focus._raw_gy) == (1 + 2, 1 + 1)


@pytest.mark.parametrize("country_tag", ["TST", "OTH"])
@pytest.mark.parametrize("deleted", [["TST_middle"], ["TST_middle", "TST_top"]])
def test_a_main_focus_stays_in_place_when_a_shared_one_is_deleted(
    deleted: list[str], country_tag: str
):
    """The canvas has the offsets for the country in its place already."""
    offsets = {
        "TST_top": "\t\toffset = { x = 3 y = 2 trigger = { original_tag = TST } }\n",
        "TST_middle": (
            # Another country with the same offset comes first in the alphabet.
            "\t\toffset = { x = 20 y = 0 trigger = { original_tag = AAA } }\n"
            "\t\toffset = { x = 20 y = 0 trigger = { original_tag = TST } }\n"
            "\t\toffset = { x = 1 y = 0 trigger = { has_war = yes } }\n"
        ),
    }
    shared = _SHARED_FILE
    for name, offset in offsets.items():
        shared = shared.replace(f"\t\tid = {name}\n", f"\t\tid = {name}\n{offset}")
    main = "focus_tree = {\n\tid = M\n\tfocus = { id = TST_main x = 1 y = 4 "
    main += "relative_position_id = TST_middle }\n}\n"
    app = _load(1, shared, country_tag)
    [focus] = build_focuses(
        parse_focus_tree(main, "main.txt"), 0, existing_focuses=app.focuses.values()
    )
    app.focuses.extend([focus])
    app.workspace.main_tree.metadata.country_tag = country_tag
    middle = _focus(app, "TST_middle")
    x, y = focus.x, focus.y
    assert (x, y) == (middle.x + 1, middle.y + 4)

    for name in deleted:
        _delete(name)(app)

    assert (focus.x, focus.y) == (x, y)
    info: dict[str, Any] = {"tree_id": "M", "country_tag": country_tag}
    text = export_main_tree([focus], info, focus_lookup=app.focuses)
    [block] = parse_focus_tree(text, "main.txt").focuses_data
    anchor = _focus(app, "TST_top") if len(deleted) == 1 else Focus(id=1)
    # In the game, the anchor and the offsets that are left move it from there.
    assert (int(block["x"]) + anchor.x, int(block["y"]) + anchor.y) == (x, y)
    left = [str(offset["trigger"]).strip() for offset in focus.offsets]
    if country_tag == "TST":
        assert left == ["original_tag = AAA", "has_war = yes"]
    else:
        assert left.count("original_tag = TST") == len(deleted)


def test_the_place_of_a_main_focus_includes_the_offset_of_an_anchor_with_decimals():
    offset = "\t\toffset = { x = 3 y = 0 trigger = { original_tag = TST } }\n"
    shared = _SHARED_FILE.replace("\t\tx = 5\n", f"{offset}\t\tx = 7.2\n")
    app = _load(1, shared, "TST")
    main = (
        "focus_tree = { focus = { id = A x = 1 y = 1 relative_position_id = TST_top } }"
    )
    parsed = parse_focus_tree(main, "main.txt")
    [focus] = build_focuses(parsed, 0, existing_focuses=app.focuses.values())
    app.focuses.extend([focus])
    app.workspace.main_tree.metadata.country_tag = "TST"
    _delete("TST_top")(app)
    # With the offset, the game would move it once more.
    assert (focus.x, focus.y, focus.offsets) == (11.2, 2, [])


_RENAMED: Places = {
    "TST_top": (5, 1, None),
    "TST_new": (1, 1, "TST_top"),
    "TST_low": (2, 1, "TST_new"),
}
_MOVED: Places = {
    "TST_top": (5, 1, None),
    "TST_middle": (4, 3, "TST_top"),
    "TST_low": (-1, -1, "TST_middle"),
}
_RENAMED_AND_MOVED: Places = {
    "TST_top": (5, 1, None),
    "TST_new": (4, 3, "TST_top"),
    "TST_low": (-1, -1, "TST_new"),
}
_NEW_NAME = ("id = TST_middle", "id = TST_new")
_NEW_PLACE = ("x = 1\n\t\ty = 1", "x = 4\n\t\ty = 3")


@pytest.mark.parametrize("tree_idx", [0, 1], ids=["main", "shared"])
@pytest.mark.parametrize(
    ("edit", "exported"),
    [
        (_apply("TST_middle", name="TST_new"), _RENAMED),
        (_apply("TST_middle", x=9, y=4), _MOVED),
        (_apply("TST_middle", name="TST_new", x=9, y=4), _RENAMED_AND_MOVED),
        (_select_another("TST_middle", name="TST_new"), _RENAMED),
        (_select_another("TST_middle", x=9, y=4), _MOVED),
        (_select_another("TST_middle", name="TST_new", x=9, y=4), _RENAMED_AND_MOVED),
        (_edit_code("TST_middle", _NEW_NAME), _RENAMED),
        (_edit_code("TST_middle", _NEW_PLACE), _MOVED),
        (_edit_code("TST_middle", _NEW_NAME, _NEW_PLACE), _RENAMED_AND_MOVED),
        (_drag("TST_middle", 3, 2), _MOVED),
        (
            _nudge("TST_middle"),
            {
                "TST_top": (5, 1, None),
                "TST_middle": (2, 1, "TST_top"),
                "TST_low": (1, 1, "TST_middle"),
            },
        ),
        (
            _nudge("TST_middle", "TST_low"),
            {
                "TST_top": (5, 1, None),
                "TST_middle": (2, 1, "TST_top"),
                "TST_low": (2, 1, "TST_middle"),
            },
        ),
        (
            _delete("TST_middle"),
            {"TST_top": (5, 1, None), "TST_low": (3, 2, "TST_top")},
        ),
        (
            _delete("TST_top"),
            {"TST_middle": (6, 2, None), "TST_low": (2, 1, "TST_middle")},
        ),
        (_delete_selected("TST_top", "TST_middle"), {"TST_low": (8, 3, None)}),
    ],
    ids=[
        "apply-name",
        "apply-place",
        "apply-both",
        "select-another-name",
        "select-another-place",
        "select-another-both",
        "code-name",
        "code-place",
        "code-both",
        "drag",
        "nudge",
        "nudge-both",
        "delete",
        "delete-first",
        "delete-two",
    ],
)
def test_what_is_placed_relative_to_a_changed_focus_stays_in_place(
    monkeypatch: pytest.MonkeyPatch,
    tree_idx: int,
    edit: Callable[[AppFake], None],
    exported: Places,
):
    monkeypatch.setattr(app_module.messagebox, "askyesno", lambda *_a, **_kw: True)
    app = _load(tree_idx)
    assert _exported(app, tree_idx) == _AS_LOADED

    edit(app)

    assert _exported(app, tree_idx) == exported
    app_module.App._undo(_as_app(app))
    assert _exported(app, tree_idx) == _AS_LOADED
    app_module.App._redo(_as_app(app))
    assert _exported(app, tree_idx) == exported


@pytest.mark.parametrize("tree_idx", [0, 1], ids=["main", "shared"])
@pytest.mark.parametrize(
    ("edit", "changed"),
    [
        (
            _drag("TST_middle", 10, 2),
            {"TST_middle": (11, 3.5), "TST_low": (2.6, -1)},
        ),
        (
            _drag("TST_top", -10, 0),
            {"TST_top": (2.6, 1), "TST_middle": (11, 1.5)},
        ),
        (_nudge("TST_low"), {"TST_low": (13.6, 1)}),
        (
            _nudge("TST_top", "TST_middle"),
            {"TST_top": (13.6, 1), "TST_low": (11.6, 1)},
        ),
        (
            _apply("TST_middle", x=14, y=4.25),
            {"TST_middle": (1.4, 3.25), "TST_low": (12.2, -0.75)},
        ),
        (
            _edit_code("TST_middle", ("y = 1.5", "y = 0.5")),
            {"TST_middle": (1, 0.5), "TST_low": (12.6, 2)},
        ),
        (_delete("TST_middle"), {"TST_middle": None, "TST_low": (13.6, 2.5)}),
    ],
    ids=["drag", "drag-anchor", "nudge", "nudge-both", "apply", "code", "delete"],
)
def test_a_focus_between_two_cells_keeps_its_decimals(tree_idx, edit, changed):
    text = _SHARED_FILE if tree_idx else _MAIN_FILE
    for whole, between in (
        ("x = 1\n\t\ty = 1\n", "x = 1\n\t\ty = 1.5\n"),
        ("x = 2\n", "x = 12.6\n"),
        ("x = 5\n", "x = 12.6\n"),
    ):
        assert text.count(whole) == 1
        text = text.replace(whole, between)
    app = _load(tree_idx, text)

    def written() -> dict[str, tuple[float, float]]:
        return {name: place[:2] for name, place in _exported(app, tree_idx).items()}

    loaded = {"TST_top": (12.6, 1), "TST_middle": (1, 1.5), "TST_low": (12.6, 1)}
    assert written() == loaded
    edit(app)
    edited = {name: place for name, place in {**loaded, **changed}.items() if place}
    assert written() == edited
    app_module.App._undo(_as_app(app))
    assert written() == loaded
    app_module.App._redo(_as_app(app))
    assert written() == edited


def _duplicate(target: str) -> Callable[[AppFake], None]:
    def edit(app: AppFake) -> None:
        app.selected = _focus(app, target)
        cast(Any, app)._redraw_now = lambda: None
        app_module.App._duplicate_focus(_as_app(app))

    return edit


def _load_with_offset(anchor: str = "TST_top") -> AppFake:
    """A shared tree with an offset for the country, which only the canvas includes."""
    line = "\t\trelative_position_id = {}\n"
    place = "\t\tx = 1\n\t\ty = 1\n"
    text = _SHARED_FILE.replace("x = 5", "x = 1").replace(
        place + line.format("TST_top"),
        "\t\tx = 2.6\n\t\ty = 2.6\n"
        "\t\toffset = { x = 10 y = 10 trigger = { original_tag = TST } }\n"
        + (line.format(anchor) if anchor else ""),
    )
    app = _load(1, text, "TST")
    middle, start = _focus(app, "TST_middle"), int(anchor == "TST_top")
    assert (middle.x, middle.y) == (start + 12.6, start + 12.6)
    return app


@pytest.mark.parametrize("anchor", ["TST_top", ""])
@pytest.mark.parametrize(
    ("edit", "changed"),
    [
        (_edit_code("TST_middle", ("cost = 10", "cost = 5")), {}),
        (
            _edit_code("TST_middle", ("x = 2.6", "x = 4")),
            {"TST_middle": (4, 2.6), "TST_low": (0.6, 1)},
        ),
        (_duplicate("TST_middle"), {"TST_middle_copy": (3.6, 2.6)}),
        (_nudge("TST_middle"), {"TST_middle": (3.6, 2.6), "TST_low": (1, 1)}),
    ],
    ids=["code", "code-moves", "duplicate", "nudge"],
)
def test_the_file_has_a_shared_focus_without_the_offset_for_the_country(
    edit, changed, anchor
):
    app = _load_with_offset(anchor)

    def written() -> dict[str, tuple[float, float]]:
        places = _exported(app, 1, "TST")
        return {name: place[:2] for name, place in places.items()}

    loaded = {"TST_top": (1, 1), "TST_middle": (2.6, 2.6), "TST_low": (2, 1)}
    assert written() == loaded
    edit(app)
    assert written() == {**loaded, **changed}
    app_module.App._undo(_as_app(app))
    assert written() == loaded
    app_module.App._redo(_as_app(app))
    assert written() == {**loaded, **changed}


@pytest.mark.parametrize("line", ["\t\t\tx = 20\n", ""])
def test_a_new_offset_in_the_code_tab_leaves_the_place_in_the_file_alone(line: str):
    """As in the form, the canvas follows at the next import."""
    app = _load_with_offset()
    _edit_code("TST_middle", ("\t\t\tx = 10\n", line))(app)
    middle = _focus(app, "TST_middle")
    assert middle.offsets[0]["x"] == (20 if line else 0)
    assert (middle.x, middle.y) == (13.6, 13.6)
    assert (middle._rel_dx, middle._rel_dy) == (2.6, 2.6)


def test_a_focus_and_its_copy_go_to_an_anchor_that_is_loaded_later():
    app = _load_with_offset("TST_later")
    _duplicate("TST_middle")(app)
    _edit_code("TST_middle", ("cost = 10", "cost = 5"))(app)
    later = parse_focus_tree("shared_focus = { id = TST_later x = 50 y = 30 }", "l.txt")
    build_focuses(later, 2, existing_focuses=app.focuses.values())
    places = {name: (focus.x, focus.y) for name, focus in app.focuses.by_name.items()}
    assert places["TST_middle"] == (62.6, 42.6)
    assert places["TST_middle_copy"] == (63.6, 42.6)
