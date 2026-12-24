"""Regression tests for the select-away sidebar dirty check.

A missed field in the match silently drops an edit when the user clicks
another focus. The apply path must touch indexes only when name changes.
"""

from unittest.mock import patch

import pytest
from builders import make_focus
from test_focus_tree_parse import AI_RAW_TREE

from hoi4cm.focus_tree.build import build_focuses
from hoi4cm.focus_tree.codec import render_focus_block
from hoi4cm.focus_tree.loc import hydrate_focus_localization
from hoi4cm.focus_tree.operations import build_focus_name_lookup
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.models import (
    Focus,
    FocusDocument,
    FocusSidebarValues,
    apply_sidebar_values,
    form_focus_id,
    parse_ai_will_do,
    parse_focus_cost,
    sidebar_values_match_focus,
)
from hoi4cm.script import dict_to_raw
from hoi4cm.script.syntax import parse_script


def _values(focus=None, **overrides):
    focus = focus or make_focus()
    base = FocusSidebarValues(
        name=focus.name,
        icon=focus.icon,
        gfx=focus.gfx,
        cost=focus.cost,
        ai_will_do=focus.ai_will_do,
        ai_will_do_raw=getattr(focus, "ai_will_do_raw", "").strip(),
        x=focus.x,
        y=focus.y,
        loc_name=getattr(focus, "loc_name", ""),
        desc=focus.desc,
        search_filters=focus.search_filters,
        available_cond=focus.available_cond,
        bypass_cond=focus.bypass_cond,
        cancel_cond=focus.cancel_cond,
        cancel_if_invalid=focus.cancel_if_invalid,
        continue_if_invalid=focus.continue_if_invalid,
        available_if_capitulated=focus.available_if_capitulated,
        offsets=tuple(dict(offset) for offset in focus.offsets),
    )
    if not overrides:
        return base
    return FocusSidebarValues(**{**base.__dict__, **overrides})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("base = 3", 3),
        ("factor = 2.5", 2),
        ("base = 1.9", 1),
        ("", 1),
        # Import reads the parsed dict factor-first, not base-first.
        ("base = 4\n\tfactor = 9", 9),
        # A factor only nested inside a modifier block is not the top value.
        ("modifier = {\n\tfactor = 2\n}", 1),
        ("modifier = { factor = 100 }\nbase = 3", 3),
        # Negatives and fractions survive like build()'s int(float(...)).
        ("base = -2", -2),
        ("factor = -1.5", -1),
        ("base = +3", 3),
        # Comments and quoted strings never count as assignments.
        ("# factor = 9\nbase = 2", 2),
        ('base = "5"', 5),
        # A key assigned a whole block falls back to 1, like import.
        ("factor = { modifier = { factor = 100 } }", 1),
        # Identifiers merely containing the key are not assignments.
        ("ai_factor = 6\nbase = 4", 4),
        ("factorial = 2\nbase = 4", 4),
        # Duplicated keys parse as lists and fall back to 1, like import.
        ("factor = 2\nfactor = 3", 1),
        ("base = 2\nbase = 3", 1),
        # Inline comments end at the value.
        ("factor = 3# comment\nbase = 2", 3),
        # Infinite float tokens are not int()-able and fall back to 1.
        ("factor = inf", 1),
        ("base = -inf", 1),
        ("factor = 1e999", 1),
        ("base = -1e999", 1),
    ],
)
def test_parse_ai_will_do_matches_import_semantics(raw, expected):
    assert parse_ai_will_do(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        # Paradox strings carry no escapes, so the quoted text ends at the
        # first closing quote and what follows parses as script.
        'note = "escaped \\" factor = 9 rest"\nbase = 2',
        "factor = 2\nfactor = 3",
        "base = 2\nbase = 3",
        "factor = 3# comment\nbase = 2",
    ],
)
def test_parse_ai_will_do_agrees_with_the_script_parser(raw):
    """The sidebar read reuses parse_script, not homemade token rules."""
    parsed = parse_script(raw)
    value = parsed.get("factor", parsed.get("base", 1))
    if not isinstance(value, str | int | float):
        expected = 1
    else:
        try:
            expected = int(float(value))
        except ValueError:
            expected = 1
    assert parse_ai_will_do(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("10", 10),
        ("10.0", 10),
        ("7.5", 7.5),
        (" 3.25 ", 3.25),
        ("0", 0),
    ],
)
def test_parse_focus_cost_keeps_fractions_and_normalizes_whole_numbers(raw, expected):
    assert parse_focus_cost(raw) == expected
    assert type(parse_focus_cost(raw)) is type(expected)


def test_parse_focus_cost_accepts_constant_or_unchanged_imported_symbol():
    assert parse_focus_cost(" @HOL_duration ") == "@HOL_duration"
    assert parse_focus_cost("old_scalar", current="old_scalar") == "old_scalar"
    assert parse_focus_cost("10", current="@HOL_duration") == 10


def test_parse_focus_cost_rejects_non_numeric():
    with pytest.raises(ValueError):
        parse_focus_cost("not-a-number")


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        # An untouched imported id keeps characters sanitizing would eat.
        ("allied-focus.2", "allied-focus.2"),
        ("tag:shared_focus", "tag:shared_focus"),
        ("plain_id", "plain_id"),
    ],
)
def test_form_focus_id_keeps_an_untouched_imported_id(current, expected):
    assert form_focus_id(current, current) == expected


def test_untouched_imported_unsanitized_id_selectaway_is_not_dirty():
    """Selecting away on an imported colon/dash id must not read as a rename."""
    focus = make_focus(name="allied-focus.2")
    values = _values(focus, name=form_focus_id(focus.name, focus.name))
    assert values.name == "allied-focus.2"
    assert sidebar_values_match_focus(focus, values) is True


@pytest.mark.parametrize(
    ("raw", "current", "expected"),
    [
        # Editing the field triggers the usual sanitization.
        ("my focus", "my_focus", "my_focus"),
        ("untouched", "other", "untouched"),
        # No current id (new focus) still sanitizes.
        ("weird id", None, "weird_id"),
        ("FRA_Élysée", "FRA_x", "FRA_Elysee"),
    ],
)
def test_form_focus_id_sanitizes_edited_or_new_ids(raw, current, expected):
    assert form_focus_id(raw, current) == expected


@pytest.mark.parametrize(
    "aiblock",
    [
        {"factor": 2},
        {"base": "-2"},
        {"factor": 2.5},
        {"base": 4, "factor": 9},
        {"modifier": {"factor": 2}},
        {"base": 3, "modifier": {"factor": 100}},
        {},
    ],
)
def test_parse_ai_will_do_matches_build_import_semantics(aiblock):
    """Sidebar read must agree with build_focuses over the parsed dict."""
    try:
        factor = aiblock.get("factor", aiblock.get("base", 1))
        expected = int(float(factor)) if factor is not None else 1
    except ValueError, TypeError:
        expected = 1
    assert parse_ai_will_do(dict_to_raw(aiblock)) == expected


def test_matching_form_is_noop():
    focus = make_focus()
    assert sidebar_values_match_focus(focus, _values(focus)) is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "renamed"),
        ("icon", "★"),
        ("gfx", "GFX_other"),
        ("cost", 99),
        ("ai_will_do", 7),
        ("ai_will_do_raw", "base = 9"),
        ("x", 3),
        ("y", 4),
        ("loc_name", "Localized title"),
        ("desc", "changed"),
        ("search_filters", "FOCUS_FILTER_INDUSTRY"),
        ("available_cond", "always = yes"),
        ("bypass_cond", "always = yes"),
        ("cancel_cond", "always = yes"),
        ("cancel_if_invalid", False),
        ("continue_if_invalid", True),
        ("available_if_capitulated", True),
        ("offsets", ({"x": 1, "y": 2, "trigger": "tag = TST"},)),
    ],
)
def test_each_form_field_counts_as_a_change(field, value):
    focus = make_focus()
    assert sidebar_values_match_focus(focus, _values(focus, **{field: value})) is False


def test_ai_will_do_raw_strips_focus_whitespace_for_match():
    focus = make_focus(ai_will_do_raw="  base = 1\n")
    values = _values(focus, ai_will_do_raw="base = 1")
    assert sidebar_values_match_focus(focus, values) is True


_PADDED_TREE = """\
focus_tree = {
\tid = TST_tree
\tfocus = {
\t\tid = TST_padded
\t\tx = 0
\t\ty = 0
\t\tavailable = {
\t\t\thas_country_flag = foo
\t\t}
\t\tbypass = { has_war = yes }
\t\tcancel = {
\t\t\talways = no
\t\t}
\t\toffset = {
\t\t\tx = 1
\t\t\ty = -1
\t\t\ttrigger = {
\t\t\t\thas_dlc = "X"
\t\t\t}
\t\t}
\t}
}
"""


def _padded_focus():
    parsed = parse_focus_tree(_PADDED_TREE, "/tmp/padded.txt")
    return list(build_focuses(parsed, tree_idx=1))[0]


def _padded_form(focus, **overrides):
    """The values the form reads back for an untouched imported ``focus``."""
    shown = {
        "ai_will_do_raw": f"base = {focus.ai_will_do}",
        "available_cond": focus.available_cond.strip(),
        "bypass_cond": focus.bypass_cond.strip(),
        "cancel_cond": focus.cancel_cond.strip(),
        "offsets": tuple(
            {**offset, "trigger": offset["trigger"].strip()} for offset in focus.offsets
        ),
    }
    return _values(focus, **{**shown, **overrides})


def test_untouched_imported_block_padding_is_not_dirty():
    """Import keeps whitespace around blocks; the form reads every field back
    stripped, so selecting away from an untouched focus must not look like an
    edit."""
    focus = _padded_focus()
    assert focus.available_cond != focus.available_cond.strip()
    assert focus.bypass_cond != focus.bypass_cond.strip()
    assert focus.cancel_cond != focus.cancel_cond.strip()
    trigger = focus.offsets[0]["trigger"]
    assert isinstance(trigger, str)
    assert trigger != trigger.strip()
    assert sidebar_values_match_focus(focus, _padded_form(focus)) is True


@pytest.mark.parametrize(
    "field",
    ["available_cond", "bypass_cond", "cancel_cond"],
)
def test_padded_condition_with_changed_text_is_still_dirty(field):
    focus = _padded_focus()
    values = _padded_form(focus, **{field: "changed = yes"})
    assert sidebar_values_match_focus(focus, values) is False


def test_padded_offset_with_changed_trigger_is_still_dirty():
    focus = _padded_focus()
    values = _padded_form(
        focus, offsets=({"x": 1, "y": -1, "trigger": "changed = yes"},)
    )
    assert sidebar_values_match_focus(focus, values) is False


def test_untouched_hydrated_localization_padding_is_not_dirty():
    """Loc values keep trailing spaces and newlines; the form strips them."""
    focus = _padded_focus()
    hydrate_focus_localization(
        ' TST_padded:0 "Title "\n TST_padded_desc:0 "Text.\\n"\n', [focus]
    )
    assert focus.loc_name != focus.loc_name.strip()
    assert focus.desc != focus.desc.strip()
    values = _padded_form(
        focus, loc_name=focus.loc_name.strip(), desc=focus.desc.strip()
    )
    assert sidebar_values_match_focus(focus, values) is True


def test_apply_name_change_returns_true_and_writes_fields():
    focus = make_focus(desc="old")
    values = _values(focus, name="new_name", desc="new")
    document = FocusDocument((focus,))
    revision = document.revision

    assert apply_sidebar_values(focus, values) is True
    assert focus.name == "new_name"
    assert focus.desc == "new"
    assert document.revision == revision  # caller decides when to touch


def test_apply_non_name_change_returns_false():
    focus = make_focus()
    values = _values(focus, desc="edited", loc_name="Localized title", cost=12)

    assert apply_sidebar_values(focus, values) is False
    assert focus.desc == "edited"
    assert focus.loc_name == "Localized title"
    assert focus.cost == 12
    assert focus.name == "keep"


def test_an_unrelated_edit_keeps_the_space_around_a_description():
    focus = make_focus()
    focus.desc = "Text\n\n"

    apply_sidebar_values(focus, _values(focus, desc="Text", cost=12))

    assert focus.cost == 12
    assert focus.desc == "Text\n\n"


def test_apply_copies_offsets_so_form_list_is_not_shared():
    focus = make_focus()
    offset = {"x": 1, "y": 2, "trigger": ""}
    values = _values(focus, offsets=(offset,))

    apply_sidebar_values(focus, values)
    offset["x"] = 99

    assert focus.offsets == [{"x": 1, "y": 2, "trigger": ""}]


def test_name_change_needs_touch_position_change_uses_move_only():
    focus = make_focus(name="old", x=0, y=0)
    document = FocusDocument((focus,))
    baseline = document.revision

    # Position-only edit: move patches indexes; no touch.
    pos_values = _values(focus, x=5, y=6)
    assert sidebar_values_match_focus(focus, pos_values) is False
    assert apply_sidebar_values(focus, pos_values) is False
    assert document.move(focus.id, pos_values.x, pos_values.y) is True
    assert document.revision == baseline + 1
    assert document.validate_indexes()
    assert document.first_by_name == {"old": 1}

    # Name edit: indexes stale until touch.
    name_values = _values(focus, name="new")
    assert apply_sidebar_values(focus, name_values) is True
    assert not document.validate_indexes()
    document.touch()
    assert document.first_by_name == {"new": 1}
    assert document.validate_indexes()


def test_by_name_matches_build_focus_name_lookup_first_wins():
    first = make_focus(name="duplicate")
    first.id = 10
    second = make_focus(name="duplicate")
    second.id = 20
    other = make_focus(name="unique")
    other.id = 30
    document = FocusDocument((first, second, other))

    built = build_focus_name_lookup(document.values())
    view = document.by_name

    assert built.keys() == set(view)
    assert built["duplicate"] is view["duplicate"] is first
    assert built["unique"] is view["unique"] is other


def test_by_name_missing_key_raises_key_error():
    document = FocusDocument((make_focus(),))

    with pytest.raises(KeyError):
        _ = document.by_name["missing"]


def test_render_focus_block_accepts_document_by_name():
    parent = Focus(id=2, x=0, y=0)
    parent.id = 1
    parent.name = "PARENT"
    child = Focus(id=3, x=3, y=4)
    child.id = 2
    child.name = "CHILD"
    child.relative_position_id = "PARENT"
    document = FocusDocument((parent, child))

    via_view = render_focus_block(
        child,
        focus_lookup=document,
        focus_name_lookup=document.by_name,
    )
    via_built = render_focus_block(
        child,
        focus_lookup=document,
        focus_name_lookup=build_focus_name_lookup(document.values()),
    )

    assert via_view == via_built
    assert "relative_position_id = PARENT" in via_view
    assert "x = 3" in via_view
    assert "y = 4" in via_view


def _large_document(
    size: int = 8_000,
) -> tuple[FocusDocument, Focus, FocusSidebarValues]:
    focuses = []
    for index in range(1, size + 1):
        focus = Focus(id=4, x=index % 64, y=index // 64)
        focus.id = index
        focus.name = f"F_{index}"
        focus.ai_will_do_raw = "base = 1"
        focuses.append(focus)
    document = FocusDocument(focuses)
    selected = focuses[0]
    return document, selected, _values(selected)


def test_matched_form_path_does_not_rebuild_indexes_at_scale():
    document, selected, values = _large_document()
    baseline = document.revision
    rebuilds = 0
    original = document.rebuild_indexes

    def counted_rebuild() -> None:
        nonlocal rebuilds
        rebuilds += 1
        original()

    document.rebuild_indexes = counted_rebuild  # type: ignore[method-assign]

    assert sidebar_values_match_focus(selected, values) is True
    # Early-return path the autosave takes: no write, no touch, no rebuild.
    assert rebuilds == 0
    assert document.revision == baseline
    assert document.validate_indexes()


def test_by_name_get_does_not_scan_all_focuses():
    document, selected, _unused = _large_document(size=4_000)
    visits = {"n": 0}
    real_values = document.values

    def counting_values():
        visits["n"] += 1
        return real_values()

    with patch.object(document, "values", side_effect=counting_values):
        got = document.by_name.get(selected.name)

    assert got is selected
    assert visits["n"] == 0


def test_empty_ai_raw_matches_the_base_line_the_form_shows():
    """A new focus has no raw block; the form shows ``base = N`` for it."""
    focus = make_focus(ai_will_do_raw="", ai_will_do=3)
    values = _values(focus, ai_will_do_raw="base = 3")
    assert sidebar_values_match_focus(focus, values) is True


def test_empty_ai_raw_still_notices_an_edited_base_line():
    focus = make_focus(ai_will_do_raw="", ai_will_do=3)
    values = _values(focus, ai_will_do_raw="base = 4", ai_will_do=4)
    assert sidebar_values_match_focus(focus, values) is False


def _imported_ai_focus():
    parsed = parse_focus_tree(AI_RAW_TREE, "/tmp/ai_raw.txt")
    return build_focuses(parsed, tree_idx=1)[0]


def _code_tab_text(focus):
    return render_focus_block(
        focus,
        focus_lookup={focus.id: focus},
        focus_name_lookup=build_focus_name_lookup([focus]),
    )


def test_untouched_form_of_an_imported_ai_block_is_not_dirty_issue_490():
    focus = _imported_ai_focus()
    assert sidebar_values_match_focus(focus, _values(focus)) is True


def test_sidebar_weight_edit_replaces_the_body_and_the_export_follows_issue_490():
    """The text box is the weight: the edited body is exported as typed."""
    focus = _imported_ai_focus()
    edited = focus.ai_will_do_raw.replace("base = 10", "base = 25", 1)
    values = _values(focus, ai_will_do_raw=edited, ai_will_do=parse_ai_will_do(edited))

    assert sidebar_values_match_focus(focus, values) is False
    apply_sidebar_values(focus, values)

    assert focus.ai_will_do == 25
    code = _code_tab_text(focus)
    assert "base = 25" in code
    assert "base = 10" not in code
    assert "check_variable = { interest_rate > 5 }" in code
    assert "# prefer the high-rate path" in code
    assert "\t\t\t\t\tthreat > 0.3" in code
