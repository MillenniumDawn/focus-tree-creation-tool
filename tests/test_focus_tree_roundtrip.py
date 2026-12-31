"""Round-trip guard for the focus-tree pipeline.

parse -> build -> export -> reparse must be stable (no fields dropped). The
exporter normalizes whitespace, so the durable guarantee is *text idempotence*:
the second export equals the first. We also check that the structural fields
survive and that key content actually made it into the exported text.
"""

import os

import pytest
from builders import rename_prefix
from focus_tree_helpers import focus_summary as _summary
from focus_tree_helpers import raw_block_renderer
from test_focus_tree_parse import (
    AI_RAW_BODY,
    AI_RAW_TREE,
    COMMENT_NO_WRAPPER,
    COMMENT_TREE,
    NO_WRAPPER,
    QUOTED_FAKE_TREE,
    SHALLOW_COMMENT_TREE,
    WRAPPED,
    WRAPPED_JOINT_ONLY,
    WRAPPED_MIXED,
    WRAPPED_SHARED_ONLY,
)

from hoi4cm.core import read_file
from hoi4cm.focus_tree.build import build_focuses
from hoi4cm.focus_tree.export import export_focus_tree, export_main_tree
from hoi4cm.focus_tree.parse import parse_focus_tree
from hoi4cm.models import Focus, FocusDocument

FIX_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "focus_trees")


def _info(parsed, tree_type):
    return {
        "type": tree_type,
        "file_path": "/tmp/x.txt",
        "tree_id": parsed.tree_id,
        "cfp_x": parsed.cfp_x,
        "cfp_y": parsed.cfp_y,
        "shared_focuses": parsed.shared_refs,
        "joint_focuses": parsed.joint_refs,
        "country_tag": parsed.country_tag,
        "had_wrapper": parsed.had_wrapper,
        "country_raw": parsed.country_raw,
        "tree_extras": parsed.tree_extras,
        "focus_ids": set(),
    }


def _load_and_export_default(src, tree_type="shared"):
    """parse -> build -> export with the production default renderer."""
    parsed = parse_focus_tree(src, "/tmp/issue-358.txt")
    focuses = build_focuses(parsed, tree_idx=1)
    lookup = {f.id: f for f in focuses}
    text = export_focus_tree(focuses, _info(parsed, tree_type), focus_lookup=lookup)
    return focuses, text


def _load_and_export(src, tree_type, path="/tmp/x.txt"):
    parsed = parse_focus_tree(src, path)
    focuses = build_focuses(parsed, tree_idx=1)
    lookup = {f.id: f for f in focuses}
    text = export_focus_tree(
        focuses,
        _info(parsed, tree_type),
        focus_lookup=lookup,
        effect_renderer=raw_block_renderer,
    )
    return focuses, text


def test_reward_comments_survive_default_renderer_import_export():
    """Issue #372: comments inside imported raw reward/condition blocks must
    reach the exported text with the default effect renderer, and a second
    import/export must not drift."""
    _f1, t1 = _load_and_export_default(COMMENT_TREE, "shared")
    assert "# policy note kept during import" in t1
    assert "# war gate documented in place" in t1
    assert "unknown_reward_effect = yes" in t1
    assert 'log = "annotated # inside a string"' in t1
    _f2, t2 = _load_and_export_default(t1, "shared")
    assert "# policy note kept during import" in t2
    assert "# war gate documented in place" in t2
    assert t1 == t2


@pytest.mark.parametrize(
    "source",
    [QUOTED_FAKE_TREE, QUOTED_FAKE_TREE.replace('= "', '= "first line\n')],
    ids=["single-line", "multiline"],
)
def test_quoted_assignments_do_not_replace_raw_blocks_on_round_trip(source):
    _, text = _load_and_export_default(source)
    rewards = parse_focus_tree(text, "/tmp/quoted.txt").raw_rewards

    assert 'completion_reward = { fake = yes }"' in text
    assert "# real reward" in rewards["TST_quoted"]
    assert "add_political_power = 5" in rewards["TST_quoted"]
    assert rewards[("TST_quoted", "available")].strip() == "has_war = no"
    assert rewards["TST_open_brace"].strip() == "add_stability = 0.1"
    assert rewards[("TST_open_brace", "available")].strip() == "has_war = yes"


def test_quoted_focus_and_offset_do_not_create_extra_blocks_on_round_trip():
    source = """focus_tree = {
        id = TST_tree
        focus = {
            id = TST_real
            log = "focus = { id = fake }"
            note = "offset = { x = 9 y = 8 }"
            offset = { x = 1 y = 2 trigger = { has_war = yes } }
        }
    }"""
    focuses, text = _load_and_export_default(source)
    assert [focus.name for focus in focuses] == ["TST_real"]
    parsed = parse_focus_tree(text, "/tmp/quoted.txt")
    (offset,) = parsed.raw_rewards[("TST_real", "_offsets")]
    assert (offset["x"], offset["y"]) == (1, 2)
    assert offset["trigger"].strip() == "has_war = yes"


def test_fallback_block_comments_survive_default_renderer():
    _f1, t1 = _load_and_export_default(COMMENT_NO_WRAPPER, "joint")
    assert "# reward note kept during import" in t1
    assert "# trigger note kept during import" in t1
    _f2, t2 = _load_and_export_default(t1, "joint")
    assert t1 == t2


def test_shallow_reward_and_offset_comments_survive_default_renderer():
    _f1, t1 = _load_and_export_default(SHALLOW_COMMENT_TREE, "shared")
    assert "# reward note at column zero" in t1
    assert "# trigger note at column zero" in t1
    _f2, t2 = _load_and_export_default(t1, "shared")
    assert "# reward note at column zero" in t2
    assert "# trigger note at column zero" in t2
    assert t1 == t2


@pytest.mark.parametrize(
    "src,tree_type",
    [
        (WRAPPED, "shared"),
        (NO_WRAPPER, "joint"),
        (WRAPPED_JOINT_ONLY, "joint"),
        (WRAPPED_SHARED_ONLY, "shared"),
        (WRAPPED_MIXED, "shared"),
    ],
)
def test_export_is_idempotent(src, tree_type):
    _f1, t1 = _load_and_export(src, tree_type)
    _f2, t2 = _load_and_export(t1, tree_type)
    assert t1 == t2


@pytest.mark.parametrize(
    "src,tree_type",
    [
        (WRAPPED, "shared"),
        (NO_WRAPPER, "joint"),
        (WRAPPED_JOINT_ONLY, "joint"),
        (WRAPPED_SHARED_ONLY, "shared"),
        (WRAPPED_MIXED, "shared"),
    ],
)
def test_structural_fields_survive(src, tree_type):
    f1, t1 = _load_and_export(src, tree_type)
    f2, _t2 = _load_and_export(t1, tree_type)
    assert _summary(f1) == _summary(f2)


@pytest.mark.parametrize(
    "src,tree_type,wrapper_kept",
    [
        (WRAPPED_JOINT_ONLY, "joint", False),
        (WRAPPED_SHARED_ONLY, "shared", True),
        (WRAPPED_MIXED, "shared", True),
    ],
)
def test_shared_or_joint_only_wrapper_export(src, tree_type, wrapper_kept):
    """Issue #123: a wrapped shared-only (or mixed) tree must keep its
    focus_tree = { } wrapper, and with it the country/extras fields it holds.
    Joint trees still unwrap to bare joint_focus = { } blocks by design.
    """
    _f, t1 = _load_and_export(src, tree_type)
    assert ("focus_tree = {" in t1) is wrapper_kept
    if wrapper_kept:
        assert "country = {" in t1
        assert "continuous_focus_position = {" in t1
    else:
        assert "joint_focus = {" in t1


def test_wrapped_content_present():
    _f, t1 = _load_and_export(WRAPPED, "shared")
    for needle in (
        "focus_tree = {",
        "id = TST_shared_tree",
        "original_tag = TST",
        "continuous_focus_position = { x = 50 y = 1200 }",
        "shared_focus = OTHER_shared",
        "id = TST_alpha",
        "add_political_power = 120",
        "search_filters = { FOCUS_FILTER_POLITICAL }",
        "has_war = no",
        "relative_position_id = TST_alpha",
        "offset = {",
        "prerequisite = { focus = TST_alpha }",
        "mutually_exclusive = { focus = TST_alpha }",
        "factor = 3",
    ):
        assert needle in t1, needle


def _unquoted_comment_tails(text):
    """Return the tail text of every unquoted # comment, one per line."""
    tails = []
    for line in text.splitlines():
        in_quote = False
        for index, char in enumerate(line):
            if char == '"':
                in_quote = not in_quote
            elif char == "#" and not in_quote:
                tails.append(line[index:].strip())
                break
    return tails


def test_scanner_edge_case_fixture_round_trips():
    """Quote/comment edge cases survive parse -> export -> parse unchanged.

    The fixture is the one the regex scanners in ``script/syntax.py`` are most
    likely to mis-handle: braces and hashes inside strings, an icon path that
    ends in a backslash, and comments in every position one can appear.
    """
    src = read_file(os.path.join(FIX_DIR, "scanner_edge_cases.txt"))
    f1, t1 = _load_and_export(src, "shared")
    f2, t2 = _load_and_export(t1, "shared")

    assert t1 == t2
    assert _summary(f1) == _summary(f2)
    # Comments inside captured raw blocks survive import (issue #372), and so
    # do the ones outside focus blocks (#534), directly inside one and in the
    # country block (#546).
    assert _unquoted_comment_tails(t1) == [
        "# Edge cases for the regex script scanners in script/syntax.py.",
        "# Braces and hashes inside quoted strings, comments in every position a",
        "# comment can occupy, and the trailing-backslash icon path that must not",
        "# swallow its own closing quote.",
        "# trailing comment after a value",
        "# a comment on its own line inside a block",
        "# and here",
        "# path ends in a backslash",
        "# comment as the first line of a raw block",
        "# comment after a nested block",
        "# completion_reward = { add_stability = 0.5 }",
        "# the commented-out block above must not be picked up as raw text",
        "# quoted, commented",
        "# tail comment",
        "# 2%",
        "#",
    ]
    for needle in (
        # The icon's quotes are dropped on export, but the trailing backslash
        # survives — the closing quote was never mistaken for an escape.
        "icon = gfx\\interface\\goals\\tst\\\n",
        'has_country_flag = "flag_with_{_and_}_and_#_inside"',
        'custom_effect_tooltip = "reward } # tooltip"',
        'has_country_flag = "flag # with hash"',
        "add_political_power = 50",
        "id = TST_comment_between_keys",
    ):
        assert needle in t1, needle
    # The commented-out completion_reward must not have been picked up.
    assert "add_stability = 0.5\n" not in t1


def test_joint_content_present():
    _f, t1 = _load_and_export(NO_WRAPPER, "joint")
    for needle in (
        "joint_focus = {",
        "id = JNT_one",
        "joint_trigger = {",
        "is_ai = no",
        "add_political_power = 50",
    ):
        assert needle in t1, needle


_WAR_TARGET_BLOCK = """\
focus_tree = {
\tid = TST_war_target
\tfocus = {
\t\tid = TST_block
\t\tx = 0
\t\ty = 0
\t\twill_lead_to_war_with = {
\t\t\ttag = GER
\t\t}
\t\tcompletion_reward = {
\t\t\tadd_political_power = 50
\t\t}
\t}
}
"""

_WAR_TARGET_BARE = """\
focus_tree = {
\tid = TST_war_target
\tfocus = {
\t\tid = TST_bare
\t\tx = 0
\t\ty = 0
\t\twill_lead_to_war_with = VEN
\t\tcompletion_reward = {
\t\t\tadd_political_power = 50
\t\t}
\t}
}
"""

_WAR_TARGET_REPEATED = """\
focus_tree = {
\tid = TST_war_target
\tfocus = {
\t\tid = TST_repeated
\t\tx = 0
\t\ty = 0
\t\twill_lead_to_war_with = DEN
\t\twill_lead_to_war_with = NOR
\t\tcompletion_reward = {
\t\t\tadd_political_power = 50
\t\t}
\t}
}
"""


def test_will_lead_to_war_with_block_round_trips():
    """Issue #76: a will_lead_to_war_with = { ... } block must not degrade.

    The pre-fix exporter wrote it back inline (``will_lead_to_war_with = tag =
    GER``), which is invalid script and lost the block on the next parse.
    """
    _f1, t1 = _load_and_export(_WAR_TARGET_BLOCK, "shared")
    assert "\t\twill_lead_to_war_with = {\n\t\t\ttag = GER\n\t\t}" in t1
    assert "will_lead_to_war_with = tag" not in t1
    assert getattr(_f1[0], "will_lead_to_war_with", "").strip() == "tag = GER"
    _f2, t2 = _load_and_export(t1, "shared")
    assert t1 == t2
    assert _summary(_f1) == _summary(_f2)
    assert getattr(_f2[0], "will_lead_to_war_with", "").strip() == "tag = GER"


@pytest.mark.parametrize(
    "content",
    [
        "#TODO",
        "#TODO\n#NEXT",
        "#TODO\nGER",
        "GER\n#TODO\nSOV",
        "GER #TODO\nSOV",
        "# TODO = { }\nGER\nSOV",
        'tag = "GER#tag"\n#TODO',
    ],
)
def test_will_lead_to_war_with_commented_block_round_trips(content):
    block = "\n".join(f"\t\t\t{line}" for line in content.splitlines())
    source = _WAR_TARGET_BLOCK.replace("\t\t\ttag = GER", block)
    first_focuses, first_text = _load_and_export_default(source, "shared")
    second_focuses, second_text = _load_and_export_default(first_text, "shared")

    assert f"\t\twill_lead_to_war_with = {{\n{block}\n\t\t}}" in first_text
    assert first_focuses[0].will_lead_to_war_with.strip() == content
    assert second_focuses[0].will_lead_to_war_with.strip() == content
    assert first_text == second_text


def test_will_lead_to_war_with_bare_tag_stays_inline():
    """Vanilla bare-tag form (will_lead_to_war_with = VEN) stays inline.

    Regression guard: the field must not gain braces around a single bare tag.
    """
    _f1, t1 = _load_and_export(_WAR_TARGET_BARE, "shared")
    assert "\t\twill_lead_to_war_with = VEN" in t1
    assert "will_lead_to_war_with = {" not in t1
    assert getattr(_f1[0], "will_lead_to_war_with", "").strip() == "VEN"
    _f2, t2 = _load_and_export(t1, "shared")
    assert t1 == t2
    assert _summary(_f1) == _summary(_f2)
    assert getattr(_f2[0], "will_lead_to_war_with", "").strip() == "VEN"


@pytest.mark.parametrize(
    ("second", "expected"),
    [("will_lead_to_war_with = NOR", "NOR"), ("", "tag = GER")],
)
def test_will_lead_to_war_with_never_writes_a_python_dict(second, expected):
    """A repeated block next to a bare tag or another block is one of the two."""
    block = "will_lead_to_war_with = { tag = GER }"
    focus = f"focus = {{ id = TST_mixed {block} {second or block} }}"

    focuses, text = _load_and_export(focus, "shared")

    assert focuses[0].will_lead_to_war_with.strip() == expected
    assert "{'" not in text


def test_will_lead_to_war_with_repeated_bare_tags_round_trips():
    """Issue #88: repeated bare tags must not degrade to a Python list repr.

    Vanilla HOI4 allows several will_lead_to_war_with lines on one focus
    (e.g. GER_weserubung). The pre-fix build path stringified the parsed list,
    exporting `['DEN', 'NOR']` as invalid script.
    """
    _f1, t1 = _load_and_export(_WAR_TARGET_REPEATED, "shared")
    assert "\t\twill_lead_to_war_with = DEN\n\t\twill_lead_to_war_with = NOR" in t1
    assert "['DEN', 'NOR']" not in t1
    assert getattr(_f1[0], "will_lead_to_war_with", "").strip() == "DEN\nNOR"
    _f2, t2 = _load_and_export(t1, "shared")
    assert t1 == t2
    assert _summary(_f1) == _summary(_f2)
    assert getattr(_f2[0], "will_lead_to_war_with", "").strip() == "DEN\nNOR"


@pytest.mark.parametrize(
    "tree_type,had_wrapper,block_keyword",
    [
        ("shared", True, "focus"),
        ("shared", False, "shared_focus"),
        ("joint", False, "joint_focus"),
    ],
)
def test_extra_tree_export_preserves_main_tree_only_focus_fields(
    tree_type, had_wrapper, block_keyword
):
    focus = Focus(id=1, x=3, y=4)
    focus.name = "TST_extra"
    focus.text = "TST_extra_custom_text"
    focus.allow_branch = "OR = {\n\thas_government = democratic\n}"
    focus.cancel_if_invalid = False
    focus.continue_if_invalid = True
    focus.available_if_capitulated = True
    info = {
        "tree_id": "TST_extra_tree",
        "country_tag": "TST",
        "cfp_x": 0,
        "cfp_y": 0,
        "type": tree_type,
        "had_wrapper": had_wrapper,
        "shared_focuses": [],
        "joint_focuses": [],
    }

    text = export_focus_tree(
        [focus],
        info,
        focus_lookup={focus.id: focus},
        effect_renderer=raw_block_renderer,
    )
    parsed = parse_focus_tree(text, "/tmp/x.txt")
    restored = build_focuses(parsed, tree_idx=1)[0]

    assert f"{block_keyword} = {{" in text
    assert "text = TST_extra_custom_text" in text
    focus_indent = "\t\t" if tree_type == "shared" and had_wrapper else "\t"
    assert (
        "allow_branch = {\n"
        f"{focus_indent}\tOR = {{\n"
        f"{focus_indent}\t\thas_government = democratic\n"
        f"{focus_indent}\t}}"
    ) in text
    assert "cancel_if_invalid = no" in text
    assert "continue_if_invalid = yes" in text
    assert "available_if_capitulated = yes" in text
    assert restored.text == focus.text
    assert "has_government = democratic" in restored.allow_branch
    assert restored.cancel_if_invalid is False
    assert restored.continue_if_invalid is True
    assert restored.available_if_capitulated is True


def _extra_tree_info(**overrides):
    info = {
        "tree_id": "TST_shared_tree",
        "country_tag": "TST",
        "cfp_x": 0,
        "cfp_y": 0,
        "type": "shared",
        "had_wrapper": True,
        "shared_focuses": [],
        "joint_focuses": [],
    }
    info.update(overrides)
    return info


def test_extra_tree_export_preserves_country_raw_verbatim():
    """export_focus_tree must not discard an imported country block (#39)."""
    focus = Focus(id=2, x=0, y=0)
    focus.name = "TST_root"
    country_raw = "base = 0\nmodifier = {\n\tadd = 20\n\toriginal_tag=TST\n}"
    info = _extra_tree_info(country_raw=country_raw)

    text = export_focus_tree(
        [focus],
        info,
        focus_lookup={focus.id: focus},
        effect_renderer=raw_block_renderer,
    )
    expected_country_block = "\n".join(
        [
            "\tcountry = {",
            "\t\tbase = 0",
            "\t\tmodifier = {",
            "\t\t\tadd = 20",
            "\t\t\toriginal_tag=TST",
            "\t\t}",
            "\t}",
        ]
    )
    assert expected_country_block in text
    # The canned default must not also appear alongside the verbatim block.
    assert "factor = 0" not in text


def test_extra_tree_export_falls_back_to_canned_country_block_when_blank():
    focus = Focus(id=3, x=0, y=0)
    focus.name = "TST_root"
    info = _extra_tree_info()  # no country_raw override -> blank

    text = export_focus_tree(
        [focus],
        info,
        focus_lookup={focus.id: focus},
        effect_renderer=raw_block_renderer,
    )
    assert "factor = 0" in text
    assert "original_tag = TST" in text


def test_extra_tree_export_emits_tree_extras():
    """Wrapper-level keys with no named field (default, reset_on_civilwar,
    initial_show_position, ...) must survive via tree_extras (#39)."""
    focus = Focus(id=4, x=0, y=0)
    focus.name = "TST_root"
    info = _extra_tree_info(tree_extras={"default": "yes", "reset_on_civilwar": "no"})

    text = export_focus_tree(
        [focus],
        info,
        focus_lookup={focus.id: focus},
        effect_renderer=raw_block_renderer,
    )
    assert "\tdefault = yes" in text
    assert "\treset_on_civilwar = no" in text


def test_extra_tree_export_omits_tree_extras_block_when_empty():
    focus = Focus(id=5, x=0, y=0)
    focus.name = "TST_root"
    info = _extra_tree_info()

    text = export_focus_tree(
        [focus],
        info,
        focus_lookup={focus.id: focus},
        effect_renderer=raw_block_renderer,
    )
    assert "default" not in text


def test_extra_tree_roundtrip_preserves_country_raw_and_tree_extras():
    """Full parse -> export -> reparse cycle for both fields at once."""
    src = """\
focus_tree = {
\tid = TST_shared_tree
\tcountry = {
\t\tbase = 0
\t\tmodifier = {
\t\t\tadd = 20
\t\t\toriginal_tag = TST
\t\t}
\t}
\tdefault = yes
\treset_on_civilwar = no
\tcontinuous_focus_position = { x = 0 y = 0 }
\tfocus = {
\t\tid = TST_only
\t\ticon = GFX_x
\t\tx = 0
\t\ty = 0
\t\tcost = 1
\t\tcompletion_reward = {
\t\t\tadd_political_power = 1
\t\t}
\t}
}
"""
    focuses1, t1 = _load_and_export(src, "shared")
    focuses2, t2 = _load_and_export(t1, "shared")
    assert t1 == t2
    assert _summary(focuses1) == _summary(focuses2)
    assert "\tdefault = yes" in t1
    assert "\treset_on_civilwar = no" in t1
    assert "base = 0" in t1
    assert "factor = 0" not in t1  # canned block must not appear alongside it


def test_extra_tree_export_reflects_canvas_move():
    """Issue #115: a canvas move (drag / sidebar X-Y edit) on an extra-tree
    focus must be reflected in the exported raw/relative coordinates, not
    the stale values captured at load."""
    src = """\
focus_tree = {
\tid = TST_shared_tree
\tcontinuous_focus_position = { x = 0 y = 0 }
\tfocus = {
\t\tid = TST_root
\t\tx = 0
\t\ty = 0
\t\tcompletion_reward = {
\t\t\tadd_political_power = 1
\t\t}
\t}
\tfocus = {
\t\tid = TST_child
\t\tx = 1
\t\ty = 1
\t\trelative_position_id = TST_root
\t\tcompletion_reward = {
\t\t\tadd_political_power = 1
\t\t}
\t}
}
"""
    parsed = parse_focus_tree(src, "/tmp/x.txt")
    document = FocusDocument(build_focuses(parsed, tree_idx=1))
    child = document.by_name["TST_child"]

    assert document.move(child.id, child.x + 3, child.y - 2)

    assert (child._raw_gx, child._raw_gy) == (4, -1)
    assert (child._rel_dx, child._rel_dy) == (4, -1)

    text = export_focus_tree(
        list(document.values()),
        _info(parsed, "shared"),
        focus_lookup=dict(document.items()),
        effect_renderer=raw_block_renderer,
    )
    assert "relative_position_id = TST_root" in text
    assert "x = 4" in text
    assert "y = -1" in text


@pytest.mark.parametrize("tree_type", ("main", "shared", "joint"))
def test_prefix_rename_round_trips_relative_anchors_and_raw_offsets(tree_type):
    src = """\
focus_tree = {
    id = TST_tree
    focus = {
        id = OLD_root
        x = 2
        y = 3
        completion_reward = { add_political_power = 1 }
    }
    focus = {
        id = OTHER_child
        x = 4
        y = -1
        relative_position_id = OLD_root
        offset = {
            x = 1
            y = 0
            trigger = { has_war = no }
        }
        prerequisite = { focus = OLD_root }
        mutually_exclusive = { focus = OLD_root }
        completion_reward = { add_political_power = 2 }
    }
    focus = {
        id = THIRD_grandchild
        x = 1
        y = 2
        relative_position_id = OTHER_child
        completion_reward = { add_political_power = 3 }
    }
    focus = {
        id = FOURTH_unrelated
        x = 8
        y = 9
        relative_position_id = outside_tree
        completion_reward = { add_political_power = 4 }
    }
}
"""
    parsed = parse_focus_tree(src, "/tmp/prefix-rename.txt")
    tree_idx = 0 if tree_type == "main" else 1
    document = FocusDocument(build_focuses(parsed, tree_idx=tree_idx))
    root = document.find_by_name("OLD_root")
    child = document.find_by_name("OTHER_child")
    assert root is not None and child is not None
    assert (child._raw_gx, child._raw_gy) == (4, -1)
    assert (child._rel_dx, child._rel_dy) == (4, -1)

    rename_prefix(document, "OLD_", "RENAMED_")
    child = document.find_by_name("OTHER_child")
    assert child is not None
    assert child.relative_position_id == "RENAMED_root"
    assert child.prereqs == [[root.id]]
    assert child.mutex == [root.id]
    assert (child._raw_gx, child._raw_gy) == (4, -1)
    assert (child._rel_dx, child._rel_dy) == (4, -1)
    unrelated = document.find_by_name("FOURTH_unrelated")
    assert unrelated is not None
    assert unrelated.relative_position_id == "outside_tree"

    if tree_type == "main":
        text = export_main_tree(
            list(document.values()),
            _info(parsed, tree_type),
            focus_lookup=document,
            effect_renderer=raw_block_renderer,
        )
    else:
        text = export_focus_tree(
            list(document.values()),
            _info(parsed, tree_type),
            focus_lookup=document,
            effect_renderer=raw_block_renderer,
        )
    assert "relative_position_id = RENAMED_root" in text
    assert "relative_position_id = OTHER_child" in text
    assert "has_war = no" in text

    reimported = FocusDocument(
        build_focuses(
            parse_focus_tree(text, "/tmp/prefix-rename-export.txt"), tree_idx=tree_idx
        )
    )
    imported_child = reimported.find_by_name("OTHER_child")
    imported_grandchild = reimported.find_by_name("THIRD_grandchild")
    imported_unrelated = reimported.find_by_name("FOURTH_unrelated")
    assert imported_child is not None
    assert imported_grandchild is not None
    assert imported_unrelated is not None
    assert imported_child.relative_position_id == "RENAMED_root"
    assert imported_grandchild.relative_position_id == "OTHER_child"
    assert (imported_child._raw_gx, imported_child._raw_gy) == (4, -1)
    assert (imported_child._rel_dx, imported_child._rel_dy) == (4, -1)


def test_prefix_rename_cross_tree_export_keeps_parent_anchor_and_offsets():
    parent = Focus(id=1, x=3, y=7)
    parent.name = "OLD_parent"
    child = Focus(id=2, x=5, y=8)
    child.name = "OTHER_child"
    child.tree_idx = 2
    child.relative_position_id = parent.name
    child._raw_gx, child._raw_gy = 2, 1
    child._rel_dx, child._rel_dy = 2, 1
    document = FocusDocument((parent, child))
    parsed = parse_focus_tree(
        "focus_tree = { id = TST_tree focus = { id = OLD_parent x = 3 y = 7 } }",
        "/tmp/cross-tree-prefix-rename.txt",
    )

    rename_prefix(document, "OLD_", "NEW_")
    text = export_focus_tree(
        [document[child.id]],
        _info(parsed, "main"),
        focus_lookup=document,
        effect_renderer=raw_block_renderer,
    )

    assert "relative_position_id = NEW_parent" in text
    imported = build_focuses(
        parse_focus_tree(text, "/tmp/cross-tree-prefix-export.txt"), tree_idx=2
    )[0]
    assert imported.relative_position_id == "NEW_parent"
    assert (imported._raw_gx, imported._raw_gy) == (2, 1)
    assert (imported._rel_dx, imported._rel_dy) == (2, 1)


def test_extra_tree_export_empty_completion_reward_omits_todo_block():
    """Issue #115: an extra-tree focus with no completion_reward must not
    gain a synthesized log line + TODO comment on export."""
    focus = Focus(id=6, x=0, y=0)
    focus.name = "TST_root"
    info = _extra_tree_info()

    text = export_focus_tree(
        [focus],
        info,
        focus_lookup={focus.id: focus},
        effect_renderer=raw_block_renderer,
    )
    assert "completion_reward = {\n\t\t}" in text
    assert "TODO" not in text
    assert "executed" not in text


# ── Fixture-file round-trips (see tests/fixtures/focus_trees/) ────────────

FIXTURE_FILES = [
    ("wrapper_basic.txt", "shared"),
    ("offset_original_tag.txt", "shared"),
    ("bare_focus.txt", "shared"),
    ("bare_shared_focus.txt", "shared"),
]


def _load_and_export_fixture(fname, tree_type):
    path = os.path.join(FIX_DIR, fname)
    raw = read_file(path)
    return _load_and_export(raw, tree_type, path=path)


@pytest.mark.parametrize("fname,tree_type", FIXTURE_FILES)
def test_fixture_export_is_idempotent(fname, tree_type):
    _f1, t1 = _load_and_export_fixture(fname, tree_type)
    _f2, t2 = _load_and_export(t1, tree_type)
    assert t1 == t2


def test_multiword_scalar_values_round_trip():
    """Quoted values containing whitespace survive parse -> export -> parse.

    Regression test for #75: export previously dropped quotes on scalar
    values, truncating any value containing whitespace on re-parse.
    """
    src = (
        "focus_tree = {\n"
        "\tid = TST_tree\n"
        "\tfocus = {\n"
        "\t\tid = TST_a\n"
        "\t\tx = 0\n"
        "\t\ty = 0\n"
        '\t\ttext = "Multi word title"\n'
        '\t\ticon = "gfx/with a space/goal.dds"\n'
        "\t\tcost = 7\n"
        "\t}\n"
        "}\n"
    )
    f1, t1 = _load_and_export(src, "shared")
    # Exported text must re-quote values containing whitespace.
    assert 'text = "Multi word title"' in t1
    assert 'icon = "gfx/with a space/goal.dds"' in t1
    # Round-trip must preserve the values intact.
    f2, _t2 = _load_and_export(t1, "shared")
    assert f2[0].text == "Multi word title"
    assert f2[0].gfx == "gfx/with a space/goal.dds"


def test_newline_in_scalar_value_is_quoted():
    """A scalar value containing a newline must be quoted on export.

    Unquoted, a newline in a scalar value would break the file structure
    by closing the enclosing block early and leaving the remainder as
    stray top-level tokens. Quoting keeps the file parseable.
    """
    src = (
        "focus_tree = {\n"
        "\tid = TST_tree\n"
        "\tfocus = {\n"
        "\t\tid = TST_a\n"
        "\t\tx = 0\n"
        "\t\ty = 0\n"
        '\t\ttext = "Line one\nLine two"\n'
        "\t\tcost = 7\n"
        "\t}\n"
        "}\n"
    )
    f1, t1 = _load_and_export(src, "shared")
    # The exported text must quote the value containing a newline.
    assert 'text = "Line one' in t1
    assert 'Line two"' in t1
    # Round-trip must preserve the newline in the value.
    f2, _t2 = _load_and_export(t1, "shared")
    assert "Line one" in f2[0].text
    assert "Line two" in f2[0].text


@pytest.mark.parametrize("fname,tree_type", FIXTURE_FILES)
def test_fixture_structural_fields_survive(fname, tree_type):
    f1, t1 = _load_and_export_fixture(fname, tree_type)
    f2, _t2 = _load_and_export(t1, tree_type)
    assert _summary(f1) == _summary(f2)


_WS_REWARD_TREE = """\
focus_tree = {
	id = TST_ws_tree
	focus = {
		id = TST_ws
		x = 0
		y = 0
		completion_reward = {
		}
	}
	focus = {
		id = TST_absent
		x = 1
		y = 0
	}
	focus = {
		id = TST_real
		x = 2
		y = 0
		completion_reward = {
			add_political_power = 50
			foo_bar = 3
		}
	}
}
"""


def test_empty_completion_reward_export_is_idempotent_issue_358():
    """Absent and whitespace-only rewards keep no blank line on export."""
    _f1, t1 = _load_and_export_default(_WS_REWARD_TREE)
    assert "completion_reward = {\n\n" not in t1
    _f2, t2 = _load_and_export_default(t1)
    assert t2 == t1
    assert "completion_reward = {\n\n" not in t2


def test_nonempty_reward_survives_empty_effect_skip_issue_358():
    """The empty-rendered-effect skip keeps real and unknown effects."""
    focus1, t1 = _load_and_export_default(_WS_REWARD_TREE)
    focus2, t2 = _load_and_export_default(t1)
    assert t2 == t1
    assert "\t\t\tadd_political_power = 50" in t1
    assert "\t\t\tfoo_bar = 3" in t1
    assert _summary(focus1) == _summary(focus2)


def test_supplied_raw_block_keeps_comments_and_quoted_hash_issue_358():
    """An explicitly supplied _raw_block keeps its comments through export."""
    focus = Focus(id=9, x=0, y=0)
    focus.name = "TST_raw"
    focus.effects = [
        {
            "type": "_raw_block",
            "fields": {
                "raw": (
                    "# keep this comment\n"
                    'custom_effect_tooltip = "reward } # inside"\n'
                    "foo_bar = 3"
                )
            },
        }
    ]
    info = _extra_tree_info()
    text = export_focus_tree([focus], info, focus_lookup={focus.id: focus})
    assert "# keep this comment" in text
    assert 'custom_effect_tooltip = "reward } # inside"' in text
    assert "foo_bar = 3" in text


@pytest.mark.parametrize("quoted", [False, True])
@pytest.mark.parametrize("tree_type", ["main", "joint"])
def test_quoted_focus_id_preserves_raw_blocks_on_round_trip(quoted, tree_type):
    focus_id = '"quoted_focus"' if quoted else "quoted_focus"
    source = f"""focus_tree = {{
        id = test
        focus = {{
            id = {focus_id}
            x = 0
            y = 0
            cost = 1
            available = {{ # condition comment
                has_country_flag = ready
            }}
            offset = {{ x = 1 y = 2 trigger = {{ # offset comment
                always = yes
            }} }}
            joint_trigger = {{ # joint comment
                always = yes
            }}
            completion_reward = {{ # reward comment
                add_political_power = 42
            }}
        }}
    }}"""

    def roundtrip(text):
        parsed = parse_focus_tree(text, "/tmp/quoted-id.txt")
        focuses = build_focuses(parsed, tree_idx=1)
        lookup = {focus.id: focus for focus in focuses}
        exporter = export_main_tree if tree_type == "main" else export_focus_tree
        return focuses, exporter(focuses, _info(parsed, tree_type), focus_lookup=lookup)

    focuses, first = roundtrip(source)
    assert focuses[0].name == "quoted_focus"
    for marker in ("# condition comment", "# offset comment", "# reward comment"):
        assert marker in first
    if tree_type == "joint":
        assert "# joint comment" in first
    assert "add_political_power = 42" in first
    _, second = roundtrip(first)
    assert first == second


@pytest.mark.parametrize(
    "decoy",
    [
        "prerequisite = { id = decoy }",
        'text = "id = decoy"',
        'text = "hello\nid = decoy\nworld"',
    ],
)
def test_raw_blocks_use_top_level_focus_id(decoy):
    source = f"""focus_tree = {{
        id = test
        focus = {{
            {decoy}
            id = "real"
            x = 0 y = 0 cost = 1
            completion_reward = {{ # preserved reward
                add_political_power = 42
            }}
        }}
    }}"""
    focuses, exported = _load_and_export_default(source)
    assert focuses[0].name == "real"
    assert "# preserved reward" in exported
    assert "add_political_power = 42" in exported


def test_raw_blocks_preserved_with_quoted_id_key():
    source = """focus_tree = {
        id = tree
        focus = {
            "id" = "real"
            x = 0 y = 0 cost = 1
            completion_reward = { # preserved reward
                add_political_power = 42
            }
        }
    }"""
    focuses, exported = _load_and_export_default(source)
    assert focuses[0].name == "real"
    assert "# preserved reward" in exported
    assert "add_political_power = 42" in exported


_REF_TREE = """focus_tree = {
    id = tree
    country = { factor = 0 }
    shared_focus = "QUOTED_shared"
    shared_focus = BARE_shared
    shared_focus = BARE_shared
    shared_focus=COMPACT_shared}
    joint_focus="QUOTED_joint"
    joint_focus = BARE_joint
    # shared_focus = COMMENTED_shared
    note = "shared_focus = INSIDE_STRING joint_focus = INSIDE_STRING"
    focus = {
        id = real
        x = 0 y = 0 cost = 1
    }
    shared_focus = {
        id = block_shared
        x = 1 y = 1 cost = 1
    }
    shared_focus = LAST_shared
}"""


def test_scalar_refs_use_script_token_boundaries():
    """Issue #436: quoted, compact, repeated, and block forms of the keys."""
    parsed = parse_focus_tree(_REF_TREE, "/tmp/x.txt")
    assert parsed.shared_refs == [
        "QUOTED_shared",
        "BARE_shared",
        "BARE_shared",
        "COMPACT_shared",
        "LAST_shared",
    ]
    assert parsed.joint_refs == ["QUOTED_joint", "BARE_joint"]


def test_scalar_refs_round_trip_through_export():
    _focuses, exported = _load_and_export_default(_REF_TREE)
    lines = [line.strip() for line in exported.splitlines()]
    assert [x for x in lines if x.startswith("shared_focus = ") and "{" not in x] == [
        "shared_focus = QUOTED_shared",
        "shared_focus = BARE_shared",
        "shared_focus = BARE_shared",
        "shared_focus = COMPACT_shared",
        "shared_focus = LAST_shared",
    ]
    assert [x for x in lines if x.startswith("joint_focus = ")] == [
        "joint_focus = QUOTED_joint",
        "joint_focus = BARE_joint",
    ]
    # The commented-out reference comes back as a comment, never as a line.
    assert "shared_focus = COMMENTED_shared" not in lines
    assert "INSIDE_STRING" not in exported


def _exported_ai_block(text):
    """Return ``(lines between the braces, the block's own indent)``."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.strip() == "ai_will_do = {")
    indent = lines[start][: len(lines[start]) - len(lines[start].lstrip())]
    end = lines.index(f"{indent}}}", start)
    return lines[start + 1 : end], indent


def test_ai_will_do_comparisons_comments_and_nesting_round_trip_issue_490():
    focuses, t1 = _load_and_export_default(AI_RAW_TREE)
    assert focuses[0].ai_will_do == 10
    assert focuses[0].ai_will_do_raw == AI_RAW_BODY

    body, indent = _exported_ai_block(t1)
    assert body == [f"{indent}\t{line}" for line in AI_RAW_BODY.splitlines()]
    # The commented-out block comes back as a comment, never as script.
    assert not any("factor = 99" in line.split("#")[0] for line in t1.splitlines())

    _f2, t2 = _load_and_export_default(t1)
    assert t2 == t1


def test_ai_will_do_space_indented_source_keeps_relative_nesting_issue_490():
    spaced = AI_RAW_TREE.replace("\t", "    ")
    focuses, text = _load_and_export_default(spaced)
    assert focuses[0].ai_will_do == 10

    body, indent = _exported_ai_block(text)
    assert body == [
        f"{indent}\t{line}" for line in AI_RAW_BODY.replace("\t", "    ").splitlines()
    ]


def test_ai_will_do_one_line_block_keeps_its_content_issue_490():
    src = (
        "focus_tree = {\n\tid = t\n"
        "\tfocus = {\n\t\tid = TST_one\n\t\tx = 0\n\t\ty = 0\n"
        "\t\tai_will_do = { factor = 3 check_variable = { rate >= 2 } }\n"
        "\t}\n}\n"
    )
    focuses, text = _load_and_export_default(src)
    assert focuses[0].ai_will_do == 3
    assert "factor = 3 check_variable = { rate >= 2 }" in text


_COMMENTED_TREE = """\
# Writers: someone
# Coders: someone else
focus_tree = {
\t# The tree's id
\tid = TST_commented_tree
\t# Who gets it
\tcountry = {
\t\tfactor = 0
\t}
\tcontinuous_focus_position = { x = 0 y = 0 }

\t# Economy tree
\tfocus = {
\t\tid = TST_first
\t\tx = 0
\t\ty = 0
\t\tcost = 1
\t}
\t## Second branch
\t# with two lines
\tfocus = {
\t\tid = TST_second
\t\tx = 1
\t\ty = 0
\t\tcost = 1
\t}
\t# Trailing note in the tree
}
# File footer
"""


def _lines(text):
    return [line.strip() for line in text.splitlines()]


def test_tree_level_comments_keep_their_place_through_export():
    """Issue #534: comments outside focus blocks survive import and export."""
    parsed = parse_focus_tree(_COMMENTED_TREE, "/tmp/x.txt")
    focuses = build_focuses(parsed, tree_idx=0)
    info = _info(parsed, "shared")
    text = export_main_tree(focuses, info, focus_lookup={f.id: f for f in focuses})
    lines = _lines(text)

    assert lines[:3] == [
        "# Writers: someone",
        "# Coders: someone else",
        "focus_tree = {",
    ]
    assert lines[lines.index("# The tree's id") + 1] == "id = TST_commented_tree"
    assert lines[lines.index("# Who gets it") + 1] == "country = {"
    assert lines[lines.index("# Economy tree") + 1] == "focus = {"
    assert lines[lines.index("# Economy tree") + 2] == "id = TST_first"
    second = lines.index("## Second branch")
    assert lines[second + 1 : second + 4] == [
        "# with two lines",
        "focus = {",
        "id = TST_second",
    ]
    assert lines[-3:] == ["# Trailing note in the tree", "}", "# File footer"]
    # No comment leaks into the wrapper keys.
    assert "#comments" not in text

    reparsed = parse_focus_tree(text, "/tmp/x.txt")
    assert reparsed.tree_extras == parsed.tree_extras


def test_tree_level_comments_survive_extra_tree_export():
    focuses, text = _load_and_export(_COMMENTED_TREE, "shared")
    lines = _lines(text)
    assert lines[0] == "# Writers: someone"
    assert lines[lines.index("# Economy tree") + 2] == "id = TST_first"
    assert lines[-1] == "# File footer"


def test_comments_between_bare_shared_focus_blocks_survive_export():
    src = """\
# Header
shared_focus = {
\tid = TST_a
\tx = 0
\ty = 0
\tcost = 1
}
# Before b
shared_focus = {
\tid = TST_b
\tx = 1
\ty = 0
\tcost = 1
}
# Footer
"""
    _, text = _load_and_export(src, "shared")
    lines = _lines(text)
    assert lines[:2] == ["# Header", "shared_focus = {"]
    assert lines[lines.index("# Before b") + 2] == "id = TST_b"
    assert lines[-1] == "# Footer"


def test_comment_of_a_renamed_focus_is_kept_at_the_tree_end():
    parsed = parse_focus_tree(_COMMENTED_TREE, "/tmp/x.txt")
    focuses = build_focuses(parsed, tree_idx=0)
    next(f for f in focuses if f.name == "TST_first").name = "TST_renamed"
    text = export_main_tree(
        focuses, _info(parsed, "shared"), focus_lookup={f.id: f for f in focuses}
    )
    lines = _lines(text)
    assert lines.index("# Economy tree") < lines.index("}", len(lines) - 3)
    assert lines.count("# Economy tree") == 1


_COMMENTED_FOCUS = """\
shared_focus = {
\tid = TST_union
\t# Members
\tavailable = {
\t\tis_ai = no
\t}
\t#Libya
\t#Nigeria
\tx = 4  # column
\ty = 0
\tcost = 5
\t# closing note
}
"""


def test_comments_inside_a_focus_block_survive_export():
    """Issue #546: comments between a focus's keys keep their place."""
    focuses, text = _load_and_export(_COMMENTED_FOCUS, "shared")
    lines = _lines(text)
    assert lines[lines.index("# Members") + 1] == "available = {"
    assert lines[lines.index("#Libya") : lines.index("#Libya") + 4] == [
        "#Libya",
        "#Nigeria",
        "# column",
        "x = 4",
    ]
    assert lines[-2:] == ["# closing note", "}"]
    _, again = _load_and_export(text, "shared")
    assert again == text


def test_focus_comments_show_in_the_code_tab_and_survive_applying_it():
    from hoi4cm.focus_tree.codec import apply_focus_code, render_focus_block

    parsed = parse_focus_tree(_COMMENTED_FOCUS, "/tmp/x.txt")
    [focus] = build_focuses(parsed, tree_idx=1)
    lookup = {focus.id: focus}
    names = {focus.name: focus}
    code = render_focus_block(focus, focus_lookup=lookup, focus_name_lookup=names)
    assert "\t\t#Libya" in code.splitlines()
    apply_focus_code(focus, code, focus_lookup=lookup)
    again = render_focus_block(focus, focus_lookup=lookup, focus_name_lookup=names)
    assert again == code


def test_comment_between_constant_name_and_equals_stays_with_the_definition():
    source = (
        "@tier\n# tier note\n= 15\n"
        "focus_tree = { id = HOL_tree focus = { id = HOL_first cost = @tier } }"
    )
    _, text = _load_and_export_default(source)
    assert text.startswith("# tier note\n@tier = 15\n")
    assert "cost = @tier" in text
    _, again = _load_and_export_default(text)
    assert again == text


@pytest.mark.parametrize("kind", ["main", "shared", "joint"])
def test_symbolic_costs_and_file_definitions_survive_project_and_export(kind):
    source = (
        '# tier note\n@tier = 15\n@label = "text with # { brace"\n@alias = @tier\n'
        "other = { @nested = 123 }\nother@event = 1\n"
    )
    inner = "id = HOL_first cost = @tier x = 1 y = 2"
    if kind == "joint":
        source += f"joint_focus = {{ {inner} }}"
    else:
        source += f"focus_tree = {{ id = HOL_tree focus = {{ {inner} }} }}"
    parsed = parse_focus_tree(source, "HOL.txt")
    (imported,) = build_focuses(parsed, tree_idx=0)
    restored = Focus.from_dict(imported.to_dict())
    assert restored.cost == "@tier"
    restored.x += 1
    renderer = export_main_tree if kind == "main" else export_focus_tree
    info = _info(parsed, kind)
    lookup = {restored.id: restored}

    def render():
        return renderer([restored], info, focus_lookup=lookup)

    result = render()
    header = '# tier note\n@tier = 15\n@label = "text with # { brace"\n'
    assert result.startswith(header)
    assert result.count("@alias = @tier") == 1
    assert "@nested =" not in result
    assert "@event =" not in result
    assert "#file_constants" not in result
    assert "cost = @tier" in result
    (reparsed,) = build_focuses(parse_focus_tree(result, "copy.txt"), tree_idx=0)
    assert reparsed.cost == "@tier"

    restored.cost = 10
    assert "cost = 10" in render()
    assert "cost = @tier" not in render()


_NO_POSITION = """focus_tree = {
\tid = TST_focus
\tcountry = { base = 0 }
\tfocus = {
\t\tid = TST_root
\t\tx = 4
\t\ty = 2
\t\tcost = 5
\t}
}
"""


@pytest.mark.parametrize("tree_type", ["main", "shared"])
def test_a_tree_without_a_continuous_position_exports_without_one(tree_type):
    parsed = parse_focus_tree(_NO_POSITION, "/tmp/issue-569.txt")
    focuses = build_focuses(parsed, tree_idx=0 if tree_type == "main" else 1)
    lookup = {f.id: f for f in focuses}
    export = export_main_tree if tree_type == "main" else export_focus_tree
    info = _info(parsed, tree_type)
    text = export(focuses, info, focus_lookup=lookup)
    assert "continuous_focus_position" not in text
    assert "no_continuous" not in text

    # A position the user sets afterwards is written.
    text = export(focuses, {**info, "cfp_x": 300, "cfp_y": 900}, focus_lookup=lookup)
    assert "continuous_focus_position = { x = 300 y = 900 }" in text


def test_a_new_tree_keeps_the_computed_continuous_position():
    focus = Focus(id=1, x=4, y=2)
    info = {"tree_id": "TST_focus", "country_tag": "TST", "cfp_x": None, "cfp_y": None}
    text = export_main_tree([focus], info, focus_lookup={focus.id: focus})
    assert "continuous_focus_position = { x = 400 y = 200 }" in text
