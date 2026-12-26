"""Tests for hoi4cm.focus_tree.parse — text -> structured data, no field loss."""

import threading

import pytest

from hoi4cm.focus_tree.parse import (
    FOCUS_BLOCK_KEY,
    NO_CONTINUOUS_POSITION_KEY,
    NO_REWARD_KEY,
    TREE_COMMENTS_KEY,
    EmptyFocusTreeError,
    FocusTreeParseCancelled,
    parse_focus_tree,
)

# Tab-indented like real HOI4 files (\t -> tab in this non-raw string).
WRAPPED = """\
focus_tree = {
\tid = TST_shared_tree
\tcountry = {
\t\tfactor = 0
\t\tmodifier = {
\t\t\tadd = 20
\t\t\toriginal_tag = TST
\t\t}
\t}
\tcontinuous_focus_position = { x = 50 y = 1200 }
\tshared_focus = OTHER_shared

\tfocus = {
\t\tid = TST_alpha
\t\ticon = GFX_goal_generic_demand_territory
\t\tx = 4
\t\ty = 0
\t\tcost = 7
\t\tsearch_filters = { FOCUS_FILTER_POLITICAL }
\t\tavailable = {
\t\t\thas_war = no
\t\t}
\t\tcompletion_reward = {
\t\t\tadd_political_power = 120
\t\t}
\t\tai_will_do = { factor = 3 }
\t}

\tfocus = {
\t\tid = TST_beta
\t\ticon = GFX_goal_generic_political_pressure
\t\tx = 1
\t\ty = 1
\t\trelative_position_id = TST_alpha
\t\toffset = {
\t\t\tx = 2
\t\t\ty = 0
\t\t\ttrigger = {
\t\t\t\toriginal_tag = TST
\t\t\t}
\t\t}
\t\tprerequisite = { focus = TST_alpha }
\t\tmutually_exclusive = { focus = TST_alpha }
\t\tcompletion_reward = {
\t\t\tadd_stability = 0.05
\t\t}
\t}
}
"""

NO_WRAPPER = """\
joint_focus = {
\tid = JNT_one
\ticon = GFX_goal_generic_political_pressure
\tx = 0
\ty = 0
\tcost = 10
\tjoint_trigger = {
\t\tis_ai = no
\t}
\tcompletion_reward = {
\t\tadd_political_power = 50
\t}
}
"""

# A standalone comment and a commented-out duplicate key inside the reward
# and condition blocks, plus a quoted # marker the strip must not touch.
COMMENT_TREE = """\
focus_tree = {
	id = comment_tree
	country = {
		factor = 0
	}
	continuous_focus_position = { x = 0 y = 0 }

	focus = {
		id = TST_commented
		icon = GFX_goal_generic_demand_territory
		x = 0
		y = 0
		available = {
			# war gate documented in place
			has_war = no
		}
		# completion_reward = { add_political_power = 1 }
		completion_reward = {
			# policy note kept during import
			log = "annotated # inside a string"
			unknown_reward_effect = yes
			custom_flag = {
				flag = TST_note
			}
		}
		completion_reward = {
			add_political_power = 120
		}
	}
}
"""

# Fallback path: top-level shared/joint blocks with comments inside each raw key.
COMMENT_NO_WRAPPER = """\
joint_focus = {
	id = JNT_commented
	icon = GFX_goal_generic_political_pressure
	x = 0
	y = 0
	cost = 10
	joint_trigger = {
		# trigger note kept during import
		is_ai = no
	}
	completion_reward = {
		# reward note kept during import
		add_political_power = 50
	}
}
"""

# Comments shallower than the code they sit next to: column-zero comments,
# a comment line holding a commented-out key, and a comment-only raw block.
SHALLOW_COMMENT_TREE = """\
focus_tree = {
	id = shallow_tree
	country = {
		factor = 0
	}
	continuous_focus_position = { x = 0 y = 0 }

	focus = {
		id = TST_shallow
		icon = GFX_goal_generic_demand_territory
		x = 0
		y = 3
		available = {
# war gate at column zero
			has_war = no
		}
		completion_reward = {
# reward note at column zero
			unknown_reward_effect = yes
			# completion_reward = { add_political_power = 1 }
			custom_flag = {
				flag = TST_shallow
			}
		}
		offset = {
			x = 2
			y = 0
			trigger = {
				original_tag = TST
# trigger note at column zero
			}
		}
	}

	focus = {
		id = TST_noteonly
		icon = GFX_goal_generic_political_pressure
		x = 4
		y = 0
		completion_reward = {
# only notes in this block
		}
	}

	focus = {
		id = TST_mixed
		icon = GFX_goal_generic_political_pressure
		x = 2
		y = 0
		completion_reward = {
			add_political_power = 10
\t\t    # spaced under tabbed code
		# shallower than the closing brace
			add_stability = 0.05
		}
	}
}
"""

# ai_will_do with `<`/`>` comparisons, comments and nested modifiers (issue
# #490). The tokenizer reads none of `<`, `>` or the comments, so only the
# verbatim body survives a round trip. The commented-out block must not match.
AI_RAW_TREE = """\
focus_tree = {
\tid = ai_raw_tree
\tfocus = {
\t\tid = TST_ai
\t\tx = 0
\t\ty = 0
\t\t# ai_will_do = { factor = 99 }
\t\tai_will_do = {
\t\t\tbase = 10
\t\t\t# prefer the high-rate path
\t\t\tmodifier = {
\t\t\t\tfactor = 2
\t\t\t\tcheck_variable = { interest_rate > 5 }
\t\t\t\tcheck_variable = { stockpile < 0.5 } # starved
\t\t\t\tOR = {
\t\t\t\t\thas_war = yes
\t\t\t\t\tthreat > 0.3
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
"""
AI_RAW_BODY = """\
base = 10
# prefer the high-rate path
modifier = {
\tfactor = 2
\tcheck_variable = { interest_rate > 5 }
\tcheck_variable = { stockpile < 0.5 } # starved
\tOR = {
\t\thas_war = yes
\t\tthreat > 0.3
\t}
}"""

# focus_tree = { } wrappers holding only shared_focus/joint_focus blocks (or a
# mix), used to pin issue #123: had_wrapper must reflect that a wrapper was
# parsed, not just that a plain `focus` key was found.
WRAPPED_JOINT_ONLY = """\
focus_tree = {
\tid = TST_joint_tree
\tcountry = {
\t\tfactor = 0
\t\tmodifier = {
\t\t\tadd = 20
\t\t\toriginal_tag = TST
\t\t}
\t}
\tcontinuous_focus_position = { x = 0 y = 0 }
\tjoint_focus = {
\t\tid = TST_joint_one
\t\ticon = GFX_x
\t\tx = 0
\t\ty = 0
\t\tcost = 1
\t\tcompletion_reward = {
\t\t\tadd_political_power = 50
\t\t}
\t}
}
"""

WRAPPED_SHARED_ONLY = """\
focus_tree = {
\tid = TST_shared_only_tree
\tcountry = {
\t\tfactor = 0
\t\tmodifier = {
\t\t\tadd = 20
\t\t\toriginal_tag = TST
\t\t}
\t}
\tcontinuous_focus_position = { x = 0 y = 0 }
\tshared_focus = {
\t\tid = TST_shared_one
\t\ticon = GFX_x
\t\tx = 0
\t\ty = 0
\t\tcost = 1
\t\tcompletion_reward = {
\t\t\tadd_political_power = 50
\t\t}
\t}
}
"""

WRAPPED_MIXED = """\
focus_tree = {
\tid = TST_mixed_tree
\tcountry = {
\t\tfactor = 0
\t\tmodifier = {
\t\t\tadd = 20
\t\t\toriginal_tag = TST
\t\t}
\t}
\tcontinuous_focus_position = { x = 0 y = 0 }
\tfocus = {
\t\tid = TST_mixed_focus
\t\ticon = GFX_x
\t\tx = 0
\t\ty = 0
\t\tcost = 1
\t\tcompletion_reward = {
\t\t\tadd_political_power = 50
\t\t}
\t}
\tshared_focus = {
\t\tid = TST_mixed_shared
\t\ticon = GFX_x
\t\tx = 1
\t\ty = 1
\t\tcost = 1
\t\tcompletion_reward = {
\t\t\tadd_political_power = 25
\t\t}
\t}
}
"""


def test_parse_tree_metadata():
    p = parse_focus_tree(WRAPPED, "/tmp/TST_shared_tree.txt")
    assert p.tree_id == "TST_shared_tree"
    assert p.cfp_x == 50
    assert p.cfp_y == 1200
    assert p.country_tag == "TST"
    assert p.shared_refs == ["OTHER_shared"]
    assert p.had_wrapper is True
    assert [f["id"] for f in p.focuses_data] == ["TST_alpha", "TST_beta"]


def test_parse_tree_extras_empty_when_no_unknown_wrapper_keys():
    p = parse_focus_tree(WRAPPED, "/tmp/TST_shared_tree.txt")
    assert p.tree_extras == {}


def test_parse_tree_extras_captures_unknown_wrapper_keys():
    """default/reset_on_civilwar/initial_show_position aren't named fields on
    ParsedFocusTree — they must survive via tree_extras (issue #39)."""
    src = """\
focus_tree = {
\tid = TST_extras_tree
\tcountry = {
\t\tfactor = 0
\t}
\tdefault = yes
\treset_on_civilwar = no
\tinitial_show_position = yes
\tcontinuous_focus_position = { x = 0 y = 0 }
\tshared_focus = OTHER_shared
\tfocus = {
\t\tid = TST_only
\t\ticon = GFX_x
\t\tx = 0
\t\ty = 0
\t\tcost = 1
\t}
}
"""
    p = parse_focus_tree(src, "/tmp/x.txt")
    # Known wrapper fields (id, country, continuous_focus_position, focus,
    # shared_focus) must NOT leak into tree_extras — only genuinely unknown
    # keys belong there.
    assert p.tree_extras == {
        "default": "yes",
        "reset_on_civilwar": "no",
        "initial_show_position": "yes",
    }


def test_parse_keeps_focus_fields():
    p = parse_focus_tree(WRAPPED, "/tmp/TST_shared_tree.txt")
    alpha, beta = p.focuses_data
    assert alpha["icon"] == "GFX_goal_generic_demand_territory"
    assert alpha["x"] == "4"
    assert alpha["cost"] == "7"
    assert alpha["ai_will_do"] == {"factor": "3"}
    assert beta["relative_position_id"] == "TST_alpha"
    assert beta["prerequisite"] == {"focus": "TST_alpha"}
    assert beta["mutually_exclusive"] == {"focus": "TST_alpha"}


def test_parse_raw_rewards_and_conditions():
    p = parse_focus_tree(WRAPPED, "/tmp/TST_shared_tree.txt")
    assert "add_political_power = 120" in p.raw_rewards["TST_alpha"]
    assert "has_war = no" in p.raw_rewards[("TST_alpha", "available")]
    assert "add_stability = 0.05" in p.raw_rewards["TST_beta"]


def test_parse_keeps_ai_will_do_body_verbatim():
    p = parse_focus_tree(AI_RAW_TREE, "/tmp/ai_raw.txt")
    assert p.raw_rewards[("TST_ai", "ai_will_do")].strip() == AI_RAW_BODY


def test_kept_blocks_are_found_by_their_whole_name():
    source = """focus_tree = {
\tid = keys_tree
\tfocus = {
\t\tid = keys_focus
\t\tbypass_effect = { set_country_flag = from_bypass_effect }
\t\tcustom_available = { has_war = from_custom_available }
\t\tcancel = { has_war = from_cancel }
\t\tcompletion_reward = { my_effect = { complete_tooltip = { a = b } } }
\t}
}"""

    parsed = parse_focus_tree(source, "/tmp/keys.txt")

    assert parsed.raw_rewards == {
        "keys_focus": " my_effect = { complete_tooltip = { a = b } } ",
        ("keys_focus", "bypass_effect"): " set_country_flag = from_bypass_effect ",
        ("keys_focus", "cancel"): " has_war = from_cancel ",
    }
    focus = parsed.focuses_data[0]
    assert focus["custom_available"] == {"has_war": "from_custom_available"}


def test_blocks_kept_as_text_are_empty_in_the_fields():
    """Only the weight of ``ai_will_do`` is read from the fields as well."""
    parsed = parse_focus_tree(WRAPPED, "/tmp/TST_shared_tree.txt")

    alpha, beta = parsed.focuses_data
    assert alpha["completion_reward"] == {}
    assert alpha["available"] == {}
    assert alpha["ai_will_do"] == {"factor": "3"}
    assert beta["offset"] == {}


def test_raw_key_scan_keeps_the_first_occurrence_of_a_repeated_key():
    source = """focus_tree = {
\tid = dup_tree
\tfocus = {
\t\tid = dup_focus
\t\tavailable = { has_war = first }
\t\tavailable = { has_war = second }
\t}
}"""

    rewards = parse_focus_tree(source, "/tmp/dup.txt").raw_rewards

    assert "first" in rewards[("dup_focus", "available")]
    assert "second" not in rewards[("dup_focus", "available")]


QUOTED_FAKE_TREE = """\
focus_tree = {
\tid = quoted_tree
\tfocus = {
\t\tid = TST_quoted
\t\tlog = "completion_reward = { fake = yes }"
\t\tnote = "available = { fake_gate = yes }"
\t\tavailable = {
\t\t\thas_war = no
\t\t}
\t\tcompletion_reward = {
\t\t\t# real reward
\t\t\tadd_political_power = 5
\t\t}
\t}
\tfocus = {
\t\tid = TST_open_brace
\t\tlog = "completion_reward = {"
\t\tnote = "available = {"
\t\tavailable = {
\t\t\thas_war = yes
\t\t}
\t\tcompletion_reward = {
\t\t\tadd_stability = 0.1
\t\t}
\t}
}
"""


def test_parse_raw_blocks_ignore_quoted_fake_assignments():
    rewards = parse_focus_tree(QUOTED_FAKE_TREE, "/tmp/quoted.txt").raw_rewards

    reward = rewards["TST_quoted"]
    assert "add_political_power = 5" in reward
    assert "# real reward" in reward
    assert "fake" not in reward
    available = rewards[("TST_quoted", "available")]
    assert "has_war = no" in available
    assert "fake_gate" not in available


def test_parse_raw_blocks_ignore_quoted_open_brace_without_close():
    rewards = parse_focus_tree(QUOTED_FAKE_TREE, "/tmp/quoted.txt").raw_rewards

    assert rewards["TST_open_brace"].strip() == "add_stability = 0.1"
    assert rewards[("TST_open_brace", "available")].strip() == "has_war = yes"


def test_parse_preserves_reward_and_condition_comments():
    p = parse_focus_tree(COMMENT_TREE, "/tmp/comment_tree.txt")
    reward = p.raw_rewards["TST_commented"]
    assert "# policy note kept during import" in reward
    assert 'log = "annotated # inside a string"' in reward
    assert "unknown_reward_effect = yes" in reward
    assert "flag = TST_note" in reward
    # The commented-out duplicate key stays a comment (the mask scan cannot
    # hit it) and the real first completion_reward keeps first-hit priority.
    assert "add_political_power = 1" not in reward
    assert "add_political_power = 120" not in reward
    assert (
        "# war gate documented in place"
        in p.raw_rewards[("TST_commented", "available")]
    )
    assert "has_war = no" in p.raw_rewards[("TST_commented", "available")]


def test_parse_preserves_comments_in_fallback_blocks():
    p = parse_focus_tree(COMMENT_NO_WRAPPER, "/tmp/joint_commented.txt")
    reward = p.raw_rewards["JNT_commented"]
    assert "# reward note kept during import" in reward
    assert "add_political_power = 50" in reward
    joint_extra = p.raw_rewards[("JNT_commented", "_joint_extra")]
    assert "# trigger note kept during import" in joint_extra
    assert "is_ai = no" in joint_extra


def test_parse_preserves_shallow_and_column_zero_comments():
    p = parse_focus_tree(SHALLOW_COMMENT_TREE, "/tmp/shallow.txt")
    reward = p.raw_rewards["TST_shallow"]
    assert reward.startswith("# reward note at column zero")
    assert "unknown_reward_effect = yes" in reward
    assert "# completion_reward = { add_political_power = 1 }" in reward
    assert "flag = TST_shallow" in reward
    available = p.raw_rewards[("TST_shallow", "available")]
    assert available.startswith("# war gate at column zero")
    assert "has_war = no" in available
    # The repeated comment-only block keeps its comment, # included.
    assert p.raw_rewards["TST_noteonly"].startswith("# only notes in this block")
    trigger = p.raw_rewards[("TST_shallow", "_offsets")][0]["trigger"]
    assert "original_tag = TST" in trigger
    assert "# trigger note at column zero" in trigger


def test_parse_preserves_mixed_indent_rewards():
    p = parse_focus_tree(SHALLOW_COMMENT_TREE, "/tmp/shallow_mixed.txt")
    # A comment further left than the script loses its tabs, but not its spaces.
    assert p.raw_rewards["TST_mixed"].splitlines()[:-1] == [
        "add_political_power = 10",
        "    # spaced under tabbed code",
        "# shallower than the closing brace",
        "add_stability = 0.05",
    ]


def test_parse_structured_offsets():
    p = parse_focus_tree(WRAPPED, "/tmp/TST_shared_tree.txt")
    offsets = p.raw_rewards[("TST_beta", "_offsets")]
    assert len(offsets) == 1
    assert offsets[0]["x"] == 2
    assert offsets[0]["y"] == 0
    assert "original_tag = TST" in offsets[0]["trigger"]


def test_an_offset_may_leave_out_an_axis_or_its_trigger():
    offsets = "offset = { x = -3 trigger = { tag = GER } } offset = { y = -1 }"

    parsed = parse_focus_tree(f"focus = {{ id = f {offsets} }}", "/tmp/offsets.txt")

    assert parsed.raw_rewards[("f", "_offsets")] == [
        {"x": -3, "y": 0, "trigger": " tag = GER "},
        {"x": 0, "y": -1, "trigger": ""},
    ]


def test_parse_no_wrapper_fallback():
    p = parse_focus_tree(NO_WRAPPER, "/tmp/joint_file.txt")
    assert p.had_wrapper is False
    # No focus_tree wrapper -> tree name falls back to the filename.
    assert p.tree_id == "joint_file"
    assert [f["id"] for f in p.focuses_data] == ["JNT_one"]
    assert "joint_trigger" in p.raw_rewards[("JNT_one", "_joint_extra")]
    assert "is_ai = no" in p.raw_rewards[("JNT_one", "_joint_extra")]


def test_malformed_nested_focus_fallback_recovers_each_focus():
    source = """\
focus_tree = {
	id = broken_tree
	focus = {
		id = broken_first
	}
	focus = {
		id = broken_second
		focus = {
			id = broken_nested
		}
}
"""

    parsed = parse_focus_tree(source, "/tmp/broken.txt")

    assert [focus["id"] for focus in parsed.focuses_data] == [
        "broken_first",
        "broken_second",
        "broken_nested",
    ]


def _ids(parsed):
    return [focus["id"] for focus in parsed.focuses_data]


@pytest.mark.parametrize(
    ("reward_end", "reward"), [("}", {}), ("", {"add_stability": "0.1"})]
)
def test_a_missing_brace_affects_only_its_own_focus(reward_end, reward):
    source = f"""\
focus_tree = {{
	id = broken_tree
	focus = {{
		id = broken
		x = 1
		completion_reward = {{
			add_stability = 0.1
		{reward_end}
"""
    source += """
	# in front of the first
	focus = {
		id = first
		icon = GFX_first
		available = { has_war = yes }
	}
	shared_focus = {
		id = second
	}
	country = { modifier = { add = 10 tag = GER } }
	default = no
}
"""

    parsed = parse_focus_tree(source, "/tmp/broken.txt")

    assert _ids(parsed) == ["broken", "first", "second"]
    broken, first, _second = parsed.focuses_data
    assert broken == {"id": "broken", "x": "1", "completion_reward": reward}
    assert first["icon"] == "GFX_first"
    assert ("broken", "available") not in parsed.raw_rewards
    assert parsed.raw_rewards[("first", "available")] == " has_war = yes "
    # The tree around them is read as if nothing were missing.
    assert parsed.country_raw == " modifier = { add = 10 tag = GER } "
    assert parsed.country_tag == "GER"
    assert parsed.tree_extras["default"] == "no"


def test_a_missing_brace_in_front_of_the_tree_leaves_the_tree_alone():
    source = """\
shared_focus = {
	id = broken
	available = { has_war = yes
}
focus_tree = {
	country = { factor = 1 }
	id = whole_tree
	focus = { id = inside }
}
"""

    parsed = parse_focus_tree(source, "/tmp/broken.txt")

    assert parsed.tree_id == "whole_tree"
    assert parsed.had_wrapper is True
    assert _ids(parsed) == ["broken", "inside"]


def test_only_a_shared_focus_outside_the_tree_keeps_its_keyword():
    source = """\
shared_focus = { id = above }
style = { id = no_tree }
focus_tree = {
	id = whole_tree
	default = no
	focus = { id = open
	joint_focus = { id = inside }
}
joint_focus = { id = below }
focus = { id = plain }
"""

    parsed = parse_focus_tree(source, "/tmp/outside.txt")

    assert parsed.tree_id == "whole_tree"
    keywords = {
        focus["id"]: focus.get(FOCUS_BLOCK_KEY) for focus in parsed.focuses_data
    }
    assert keywords == {
        "above": "shared_focus",
        "open": None,
        "inside": None,
        "below": "joint_focus",
        "plain": None,
    }
    assert parsed.tree_extras == {"default": "no", NO_CONTINUOUS_POSITION_KEY: True}


def test_an_effect_that_lists_focuses_holds_no_focus():
    source = """\
focus_tree = {
	id = list_tree
	focus = {
		id = lists
		completion_reward = {
			reduce_focus_completion_cost = {
				focus = {
					other
					lists
				}
				cost = 20
			}
			other_effect = { focus = { valid = yes } }
			other_effect = { focus = { limit = { tag = GER } id = lists } }
		}
		ai_will_do = { base = 2 }
	}
	# in front of the other
	focus = {
		available = { focus = { a b } }
		id = other
	}
	inlay_window = { focus = { a b } }
}
"""

    parsed = parse_focus_tree(source, "/tmp/list.txt")

    assert _ids(parsed) == ["lists", "other"]
    assert parsed.focuses_data[0]["ai_will_do"] == {"base": "2"}
    assert "other\n\t\tlists" in parsed.raw_rewards["lists"]
    assert parsed.raw_rewards[("other", "available")] == " focus = { a b } "
    assert parsed.tree_extras["inlay_window"] == {"focus": {"_values": ["a", "b"]}}
    assert parsed.tree_extras[TREE_COMMENTS_KEY] == {
        "focus:other": ["# in front of the other"]
    }


def test_a_tree_may_have_any_number_of_focuses():
    count = 6000
    source = "".join(
        f"\tfocus = {{\n\t\tid = f{number}\n\t\tbypass = {{ has_war = yes }}\n\t}}\n"
        for number in range(count)
    )

    parsed = parse_focus_tree(f"focus_tree = {{\n{source}}}", "/tmp/large.txt")

    assert len(parsed.focuses_data) == len(parsed.raw_rewards) == count


@pytest.mark.parametrize("closed", [0, 4000, 8000])
def test_too_deeply_nested_blocks_are_refused(closed):
    source = "focus = {\n" * 8000 + "id = too_deep\n" + "}\n" * closed

    with pytest.raises(EmptyFocusTreeError, match="nesting too deep in deep.txt"):
        parse_focus_tree(source, "/tmp/deep.txt")


@pytest.mark.parametrize("place", ["above", "below", "missing"])
def test_the_country_block_is_the_one_of_the_tree(place):
    country = "\tcountry = { factor = 0 modifier = { add = 10 tag = GER } }\n"
    focus = "\tfocus = {\n\t\tid = f\n\t\tcompletion_reward = {\n"
    focus += "\t\t\tevery_country = { add_stability = 0.1 }\n\t\t}\n\t}\n"
    body = {"above": country + focus, "below": focus + country, "missing": focus}

    parsed = parse_focus_tree(f"focus_tree = {{\n{body[place]}}}\n", "/tmp/t.txt")

    if place == "missing":
        assert parsed.country_raw == ""
    else:
        expected = " factor = 0 modifier = { add = 10 tag = GER } "
        assert parsed.country_raw == expected
        assert parsed.country_tag == "GER"


@pytest.mark.parametrize(
    ("country", "tag"),
    [
        ("{ modifier = { tag = fra original_tag = ger } }", "GER"),
        ("{ modifier = { tag = X } }", "TAG"),
        ("{ modifier = { tag = { } } }", "TAG"),
        ("{ modifier = { tag = GER } modifier = { tag = FRA } }", "TAG"),
        ("{ factor = 1 }", "TAG"),
        ("GER", "TAG"),
    ],
)
def test_the_country_tag_is_a_placeholder_when_the_tree_names_none(country, tag):
    source = f"focus_tree = {{ country = {country} focus = {{ id = f }} }}"

    assert parse_focus_tree(source, "/tmp/country.txt").country_tag == tag


@pytest.mark.parametrize(
    ("position", "expected"),
    [
        ("{ x = 5 y = -7 }", (5, -7)),
        ("{ x = 5 }", (5, None)),
        ("{ x = 5 y = top }", (5, None)),
        ("{ x = { } y = 5 }", (None, 5)),
        ("5", (None, None)),
    ],
)
def test_a_continuous_position_without_a_number_is_none(position, expected):
    source = f"continuous_focus_position = {position} focus = {{ id = f }}"

    parsed = parse_focus_tree(f"focus_tree = {{ {source} }}", "/tmp/position.txt")

    assert (parsed.cfp_x, parsed.cfp_y) == expected


def test_a_block_without_a_name_does_not_stop_the_reader():
    source = "focus = { id = f bypass = { has_war = yes } = { a = b } }"

    parsed = parse_focus_tree(source, "/tmp/nameless.txt")

    assert _ids(parsed) == ["f"]
    assert parsed.raw_rewards == {("f", "bypass"): " has_war = yes "}


def test_the_first_of_a_repeated_name_counts():
    source = """\
focus_tree = {
	id = one
	id = two
	country = { modifier = { tag = GER tag = FRA } }
	focus = {
		id = first
		id = second
		relative_position_id = a
		relative_position_id = b
		bypass = { has_war = yes }
	}
}
"""

    parsed = parse_focus_tree(source, "/tmp/repeated.txt")

    assert (parsed.tree_id, parsed.country_tag) == ("one", "GER")
    focus = parsed.focuses_data[0]
    assert (focus["id"], focus["relative_position_id"]) == ("first", "a")
    assert parsed.raw_rewards == {("first", "bypass"): " has_war = yes "}


def test_a_focus_without_an_id_does_not_change_the_others():
    source = """\
shared_focus = {
	x = 1
}
# about the second
shared_focus = {
	id = second
}
"""

    parsed = parse_focus_tree(source, "/tmp/shared.txt")

    assert parsed.focuses_data == [
        {"id": "second", FOCUS_BLOCK_KEY: "shared_focus", NO_REWARD_KEY: True}
    ]
    assert parsed.tree_extras == {
        TREE_COMMENTS_KEY: {"focus:second": ["# about the second"]}
    }


def test_parse_cancellation_is_checked_for_each_focus():
    checks = 0

    def cancelled():
        nonlocal checks
        checks += 1
        return checks == 3

    with pytest.raises(FocusTreeParseCancelled):
        parse_focus_tree(WRAPPED, "/tmp/cancelled.txt", cancelled=cancelled)

    assert checks == 3


def test_parse_stops_for_a_cancellation_event():
    cancelled = threading.Event()
    assert parse_focus_tree(WRAPPED, "/tmp/event.txt", cancelled=cancelled)

    cancelled.set()

    with pytest.raises(FocusTreeParseCancelled):
        parse_focus_tree(WRAPPED, "/tmp/event.txt", cancelled=cancelled)


@pytest.mark.parametrize(
    "src,ids",
    [
        (WRAPPED_JOINT_ONLY, ["TST_joint_one"]),
        (WRAPPED_SHARED_ONLY, ["TST_shared_one"]),
        (WRAPPED_MIXED, ["TST_mixed_focus", "TST_mixed_shared"]),
    ],
)
def test_had_wrapper_true_for_shared_or_joint_only_wrapper(src, ids):
    """Issue #123: a wrapper holding only shared_focus/joint_focus blocks (or
    a mix) must still be recorded as wrapped, not just one with a plain
    `focus` key."""
    p = parse_focus_tree(src, "/tmp/x.txt")
    assert p.had_wrapper is True
    assert [f["id"] for f in p.focuses_data] == ids


@pytest.mark.parametrize("first_line", ["@A = 1", "# a note"])
def test_parse_strips_bom(first_line):
    source = f"{first_line}\n{NO_WRAPPER}"
    p = parse_focus_tree("\ufeff" + source, "/tmp/joint_file.txt")
    assert [f["id"] for f in p.focuses_data] == ["JNT_one"]
    assert p == parse_focus_tree(source, "/tmp/joint_file.txt")


def test_parse_empty_raises_with_block_diagnostic():
    # Has a focus_tree keyword but no valid focus IDs inside.
    src = "focus_tree = {\n\tid = X\n}\n"
    with pytest.raises(EmptyFocusTreeError) as exc:
        parse_focus_tree(src, "/tmp/bad.txt")
    msg = str(exc.value)
    assert "No focus data found in bad.txt" in msg
    assert "Blocks found: focus_tree" in msg


def test_parse_empty_no_blocks_diagnostic():
    with pytest.raises(EmptyFocusTreeError) as exc:
        parse_focus_tree("# only a comment\nfoo = bar\n", "/tmp/none.txt")
    assert "No recognized block types found." in str(exc.value)


def test_empty_focus_tree_error_is_value_error():
    assert issubclass(EmptyFocusTreeError, ValueError)


def test_parse_quoted_hash_and_braces_without_losing_following_fields():
    source = """focus_tree = {
    id = quoted_tree
    focus = {
        id = quoted_focus
        custom_text = "value # with { braces } inside"
        x = 3 # real comment }
        y = 4
    }
}"""

    parsed = parse_focus_tree(source, "/tmp/quoted.txt")

    assert parsed.focuses_data[0]["custom_text"] == "value # with { braces } inside"
    assert parsed.focuses_data[0]["x"] == "3"
    assert parsed.focuses_data[0]["y"] == "4"


def test_parse_keeps_one_line_focus_trailing_comment_on_that_focus():
    src = (
        "focus_tree = {\n\tid = T\n"
        "\tfocus = { id = TST_one x = 0 y = 0 }  # one-liner\n"
        "\tfocus = {\n\t\tid = TST_two\n\t}  # closes two\n"
        "}\n"
    )
    comments = parse_focus_tree(src, "x.txt").tree_extras[TREE_COMMENTS_KEY]
    assert comments == {"focus:TST_one": ["# one-liner"], "end": ["# closes two"]}


def test_a_comment_behind_code_belongs_to_the_key_that_starts_the_line():
    source = """\
style = {
	# in a block of the file
} focus_tree = { # about the name
	default = no # about the default
	search = { # in a block of the tree
	}
	id = behind_code
	focus = { id = f # about the name of the focus  \t
		available = { has_war = no } # about the block
		bypass = { # in the block
		}
		x = 1
	}
	country = { factor = 1 } # about the country
}
# at the end
"""

    parsed = parse_focus_tree(source, "/tmp/behind.txt")

    assert parsed.tree_extras[TREE_COMMENTS_KEY] == {
        "key:default": ["# about the name", "# about the default"],
        "key:country": ["# about the country"],
        "tail": ["# at the end"],
    }
    assert parsed.raw_rewards[("f", "_comments")] == {
        "key:id": ["# about the name of the focus"],
        "key:available": ["# about the block"],
    }


def test_a_run_of_comment_lines_belongs_to_what_follows_it():
    source = """\
# one
# two
focus_tree = { # three
	# four
	id = runs
	focus = {
		id = first
		# five

		# six
		x = 1 # seven
		# eight
	}
	# nine
	# ten
}
# eleven
# twelve
"""

    parsed = parse_focus_tree(source, "/tmp/runs.txt")

    assert parsed.tree_extras[TREE_COMMENTS_KEY] == {
        "head": ["# one", "# two"],
        "key:id": ["# three", "# four"],
        "end": ["# nine", "# ten"],
        "tail": ["# eleven", "# twelve"],
    }
    assert parsed.raw_rewards[("first", "_comments")] == {
        "key:x": ["# five", "# six", "# seven"],
        "end": ["# eight"],
    }
