"""Canonical focus body rendering and Code-tab application."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from copy import deepcopy
from operator import attrgetter
from typing import Any, Literal

from hoi4cm.models import Focus, grid_number
from hoi4cm.models.document import offset_in_file
from hoi4cm.script.effects import render_effect
from hoi4cm.script.syntax import (
    emit_scalar,
    serialize_block,
    strip_comments,
    unmatched_brace,
)

from .build import build_focuses
from .identifiers import focus_identifier
from .parse import (
    FOCUS_BLOCK_KEY,
    NO_REWARD_KEY,
    REPEATED_KEY,
    TREE_COMMENTS_KEY,
    parse_focus_tree,
)

__all__ = [
    "apply_focus_code",
    "place_focus_comments",
    "render_coordinates",
    "render_focus_block",
    "render_focus_body",
    "script_extras",
    "typed_scripts",
    "unmatched_line",
]

EffectRenderer = Callable[[Mapping[str, object]], str]
CoordinatePolicy = Literal["canvas", "raw"]
CompletionRewardPolicy = Literal["main", "extra", "preview"]

_EDITABLE_FIELDS = (
    "name",
    "gfx",
    "x",
    "y",
    "cost",
    "effects",
    "prereqs",
    "mutex",
    "cancel_if_invalid",
    "continue_if_invalid",
    "available_if_capitulated",
    "ai_will_do",
    "ai_will_do_raw",
    "relative_position_id",
    "search_filters",
    "available_cond",
    "bypass_cond",
    "cancel_cond",
    "will_lead_to_war_with",
    "complete_tooltip",
    "select_effect",
    "bypass_effect",
    "allow_branch",
    "text",
    "offsets",
)
_PRESERVED_PARSE_FIELDS = (
    "_raw_gx",
    "_raw_gy",
    "_rel_dx",
    "_rel_dy",
    "_joint_extra",
    "_script_extras",
    "_unresolved_prereqs",
    "_unresolved_mutex",
    "_build_gx",
    "_build_gy",
    "_relative_pending",
    "_icon_script",
)


def _emit_preserved_block(
    out: list[str], key: str, text: str, indent: str, inner_indent: str
) -> None:
    text = (text or "").strip()
    if not text:
        return
    out.append(f"{indent}{key} = {{")
    lines = text.splitlines()
    non_empty = [line for line in lines if line.strip()]
    min_indent = (
        min(len(line) - len(line.lstrip("\t")) for line in non_empty)
        if non_empty
        else 0
    )
    for line in lines:
        stripped = line[min_indent:] if len(line) >= min_indent else line.lstrip("\t")
        out.append(f"{inner_indent}{stripped}")
    out.append(f"{indent}}}")


def _emit_block(out: list[str], key: str, text: str, indent: str) -> None:
    text = text.strip()
    if not text:
        return
    out.append(f"{indent}{key} = {{")
    out.extend(
        f"{indent}\t{line.strip()}" for line in text.splitlines() if line.strip()
    )
    out.append(f"{indent}}}")


def render_coordinates(
    focus: Focus,
    name_lookup: Mapping[str, Focus],
    *,
    policy: CoordinatePolicy,
) -> tuple[float, float, str | None]:
    """The x and y that an export writes, and the focus that they are relative to."""
    if policy == "raw":
        x = getattr(focus, "_raw_gx", focus.x)
        y = getattr(focus, "_raw_gy", focus.y)
    else:
        x, y = focus.x, focus.y

    relative_id = getattr(focus, "relative_position_id", None)
    parent = name_lookup.get(relative_id) if relative_id else None
    if parent is None:
        x, y = offset_in_file(focus) or (x, y)
        return x, y, relative_id

    if policy == "raw":
        dx = getattr(focus, "_rel_dx", None)
        dy = getattr(focus, "_rel_dy", None)
        if dx is None or dy is None:
            dx, dy = x - parent.x, y - parent.y
    else:
        dx, dy = x - parent.x, y - parent.y
    return grid_number(dx), grid_number(dy), relative_id


# The script that a user types into a focus, apart from its effects and offsets.
_typed_fields = attrgetter(
    "allow_branch",
    "available_cond",
    "bypass_cond",
    "cancel_cond",
    "will_lead_to_war_with",
    "complete_tooltip",
    "select_effect",
    "bypass_effect",
    "ai_will_do_raw",
)
_BRACE_OR_QUOTE = re.compile(r'[{}"]')
# What the Code tab shows for a focus without effects.
_EFFECTS_HINT = "# add effects here"
# One name in the field for the search filters. Before a "=" it is none: then the user
# has pasted the whole line from a file.
_FILTER = re.compile(r"""[^\s{}"',;=]+(?=\s*(=)?)""")


def typed_scripts(focus: Focus) -> tuple[str, ...]:
    """The parts of a focus that hold script, each as it is exported.

    Validation collects them for all focuses on the Tk thread, so this has to be fast.
    """
    triggers = [str(offset.get("trigger", "")) for offset in focus.offsets]
    effects = map(_effect_script, focus.effects)
    return (*_typed_fields(focus), *triggers, *effects)


def _effect_script(effect: Mapping[str, object]) -> str:
    fields = effect.get("fields")
    if effect.get("type") == "_raw_block" and isinstance(fields, dict):
        return str(fields.get("raw", ""))  # as most are, and faster than to render it
    return render_effect(effect)


def unmatched_line(scripts: tuple[str, ...]) -> str:
    """The first line with an unmatched brace or quote in :func:`typed_scripts`, or "".

    Each part counts for itself. Two mistakes in different ones can add up to an even
    number of braces.
    """
    for script in scripts:
        if _BRACE_OR_QUOTE.search(script) and (line := unmatched_brace(script)):
            return line
    return ""


def _reindent_effect(text: str, indent: str) -> str:
    source_indent = "\t\t\t"
    return "\n".join(
        (
            f"{indent}{line[len(source_indent) :]}"
            if line.startswith(source_indent)
            else line
        )
        for line in text.splitlines()
    )


def _filter_names(typed: str) -> str:
    """The names in the field for the search filters, as an import joins them.

    With anything else than one space between them, the exported tree is never the same
    as its file, and an export then writes the whole file anew.
    """
    found = _FILTER.finditer(strip_comments(typed))
    names = " ".join(name.group() for name in found if not name[1])
    return names or "FOCUS_FILTER_POLITICAL"


def script_extras(focus: Focus) -> dict[str, Any]:
    """The keys of an imported focus that the app doesn't know, and notes about it.

    A note has a key that starts with ``#``, see parse.py.
    """
    return getattr(focus, "_script_extras", None) or {}


def _render_reward(
    focus: Focus,
    indent: str,
    effect_renderer: EffectRenderer,
    policy: CompletionRewardPolicy,
) -> list[str]:
    if NO_REWARD_KEY in script_extras(focus) and not focus.effects:
        return []
    inner_indent = indent + "\t"
    out = ["", f"{indent}completion_reward = {{"]
    has_raw_reward = any(effect.get("type") == "_raw_block" for effect in focus.effects)
    if policy == "main" and not has_raw_reward:
        focus_label = focus.name.replace('"', "_")
        out.append(
            f'{inner_indent}log = "[GetDateText]: [Root.GetName]: Focus {focus_label}"'
        )
    if focus.effects:
        for effect in focus.effects:
            rendered = _reindent_effect(effect_renderer(effect), inner_indent)
            if rendered.strip():
                out.append(rendered)
    elif policy == "main":
        out.append(f"{inner_indent}# TODO: add effects")
    elif policy == "preview":
        out.append(f"{inner_indent}{_EFFECTS_HINT}")
    out.append(f"{indent}}}")
    return out


def render_focus_body(
    focus: Focus,
    *,
    focus_lookup: Mapping[int, Focus],
    focus_name_lookup: Mapping[str, Focus],
    indent: str,
    effect_renderer: EffectRenderer = render_effect,
    coordinate_policy: CoordinatePolicy = "canvas",
    completion_reward_policy: CompletionRewardPolicy = "main",
    include_joint_extra: bool = False,
) -> list[str]:
    """Render fields after a focus's ``id`` and ``icon`` lines."""
    out: list[str] = []
    inner_indent = indent + "\t"
    text = getattr(focus, "text", "").strip()
    if text:
        out.append(f"{indent}text = {emit_scalar(text)}")

    x, y, relative_id = render_coordinates(
        focus, focus_name_lookup, policy=coordinate_policy
    )
    out.extend((f"{indent}x = {x}", f"{indent}y = {y}"))
    if relative_id:
        relative_name = emit_scalar(focus_identifier(relative_id))
        out.append(f"{indent}relative_position_id = {relative_name}")

    for offset in getattr(focus, "offsets", []):
        out.extend(
            (
                f"{indent}offset = {{",
                f"{inner_indent}x = {offset['x']}",
                f"{inner_indent}y = {offset['y']}",
            )
        )
        trigger = str(offset.get("trigger", ""))
        _emit_preserved_block(
            out, "trigger", trigger, inner_indent, f"{inner_indent}\t"
        )
        out.append(f"{indent}}}")

    extras = {
        key: value
        for key, value in script_extras(focus).items()
        if not key.startswith("#")
    }
    if extras:
        rendered_extras = serialize_block(
            extras, indent=indent, include_bare_values=True, strip_strings=True
        )
        if rendered_extras:
            out.extend(rendered_extras.splitlines())

    out.append(f"{indent}cost = {focus.cost}")
    if include_joint_extra:
        joint_extra = getattr(focus, "_joint_extra", "").strip()
        out.extend(f"{indent}{line}" for line in joint_extra.splitlines())

    unresolved_groups = getattr(focus, "_unresolved_prereqs", [])
    for group_index, group in enumerate(focus.prereqs):
        valid = [focus_id for focus_id in group if focus_id in focus_lookup]
        unresolved = (
            unresolved_groups[group_index]
            if group_index < len(unresolved_groups)
            else []
        )
        values = " ".join(
            f"focus = {emit_scalar(focus_identifier(focus_lookup[focus_id].name))}"
            for focus_id in valid
        )
        if unresolved:
            unresolved_values = " ".join(
                f"focus = {emit_scalar(name)}" for name in unresolved
            )
            values = f"{values} {unresolved_values}".strip()
        if values:
            out.append(f"{indent}prerequisite = {{ {values} }}")
    for focus_id in focus.mutex:
        if focus_id in focus_lookup:
            mutex_name = emit_scalar(focus_identifier(focus_lookup[focus_id].name))
            out.append(f"{indent}mutually_exclusive = " f"{{ focus = {mutex_name} }}")
    out.extend(
        f"{indent}mutually_exclusive = {{ focus = {emit_scalar(name)} }}"
        for name in getattr(focus, "_unresolved_mutex", [])
    )

    filters = _filter_names(focus.search_filters)
    out.append(f"{indent}search_filters = {{ {filters} }}")
    _emit_preserved_block(
        out, "allow_branch", getattr(focus, "allow_branch", ""), indent, inner_indent
    )
    for key, attribute in (
        ("available", "available_cond"),
        ("bypass", "bypass_cond"),
        ("cancel", "cancel_cond"),
    ):
        _emit_preserved_block(
            out, key, getattr(focus, attribute, ""), indent, inner_indent
        )

    war_target = getattr(focus, "will_lead_to_war_with", "").strip()
    if war_target:
        lines = [ln.strip() for ln in war_target.splitlines() if ln.strip()]
        has_comments = strip_comments(war_target) != war_target
        if (
            not has_comments
            and len(lines) > 1
            and all(not re.search(r"[\s{=]", ln) for ln in lines)
        ):
            # repeated bare tags (vanilla GER_weserubung form): one line each
            out.extend(f"{indent}will_lead_to_war_with = {ln}" for ln in lines)
        elif has_comments or re.search(r"[\s{=]", war_target):
            # block content (e.g. tag = GER) gets re-wrapped; a bare vanilla
            # tag (will_lead_to_war_with = VEN) stays inline
            _emit_preserved_block(
                out, "will_lead_to_war_with", war_target, indent, inner_indent
            )
        else:
            out.append(f"{indent}will_lead_to_war_with = {emit_scalar(war_target)}")
    _emit_block(out, "complete_tooltip", getattr(focus, "complete_tooltip", ""), indent)
    _emit_block(out, "select_effect", getattr(focus, "select_effect", ""), indent)
    if not focus.cancel_if_invalid:
        out.append(f"{indent}cancel_if_invalid = no")
    if focus.continue_if_invalid:
        out.append(f"{indent}continue_if_invalid = yes")
    if focus.available_if_capitulated:
        out.append(f"{indent}available_if_capitulated = yes")

    out.extend(_render_reward(focus, indent, effect_renderer, completion_reward_policy))
    _emit_block(out, "bypass_effect", getattr(focus, "bypass_effect", ""), indent)

    out.append("")
    if getattr(focus, "ai_will_do_raw", "").strip():
        _emit_preserved_block(
            out, "ai_will_do", focus.ai_will_do_raw, indent, inner_indent
        )
    else:
        out.extend(
            (
                f"{indent}ai_will_do = {{",
                f"{inner_indent}base = {focus.ai_will_do}",
                f"{indent}}}",
            )
        )
    return out


def place_focus_comments(lines: list[str], focus: Focus, indent: str) -> list[str]:
    """Put a focus's imported comments back in front of their keys (#546).

    ``lines`` are the focus block's inner lines at ``indent``. A comment goes
    before the first line for its key; one whose key is no longer written, and
    the ones that closed the block, go at the end.
    """
    stored = script_extras(focus).get(TREE_COMMENTS_KEY)
    if not stored:
        return lines
    pending = {anchor: list(texts) for anchor, texts in stored.items()}
    out: list[str] = []
    for line in lines:
        if line.startswith(indent) and not line.startswith(indent + "\t"):
            key = re.match(r"[^\s=<>{}]+", line[len(indent) :])
            if key:
                out.extend(indent + text for text in pending.pop(f"key:{key[0]}", ()))
        out.append(line)
    for texts in pending.values():
        out.extend(indent + text for text in texts)
    return out


def render_focus_icon(focus: Focus, indent: str) -> list[str]:
    """Render imported conditional/repeated icons without losing their order."""
    script = getattr(focus, "_icon_script", None)
    if isinstance(script, dict) and script.get("preview") == focus.gfx:
        return serialize_block(
            {"icon": script["value"]}, indent=indent, include_bare_values=True
        ).splitlines()
    return [f"{indent}icon = {emit_scalar(focus.gfx)}"]


def render_focus_block(
    focus: Focus,
    *,
    focus_lookup: Mapping[int, Focus],
    focus_name_lookup: Mapping[str, Focus],
    effect_renderer: EffectRenderer = render_effect,
) -> str:
    """Render the editable Code-tab block for one focus."""
    indent = "\t\t"
    body = [
        f"{indent}id = {focus.name}",
        *render_focus_icon(focus, indent),
        *render_focus_body(
            focus,
            focus_lookup=focus_lookup,
            focus_name_lookup=focus_name_lookup,
            indent=indent,
            effect_renderer=effect_renderer,
            completion_reward_policy="preview",
            include_joint_extra=True,
        ),
    ]
    return "\n".join(["focus = {", *place_focus_comments(body, focus, indent), "}"])


def apply_focus_code(
    focus: Focus,
    code: str,
    *,
    focus_lookup: Mapping[int, Focus],
    country_tag: str = "",
) -> None:
    """Validate Code-tab text and atomically update an existing focus."""
    # The parser reads what it can, so it would drop fields or put one into another.
    if line := unmatched_brace(code):
        raise ValueError(f"This line has an unmatched brace or quote:\n{line}")
    parsed = parse_focus_tree(code, "code_tab_focus.txt")
    if len(parsed.focuses_data) != 1:
        raise ValueError("Code tab must contain exactly one focus block")
    if repeated := parsed.focuses_data[0].get(REPEATED_KEY):
        raise ValueError(f"The focus has this more than once: {', '.join(repeated)}")

    existing = [
        candidate for candidate in focus_lookup.values() if candidate is not focus
    ]
    candidate = build_focuses(
        parsed,
        focus.tree_idx,
        country_tag=country_tag,
        existing_focuses=existing,
        register_focuses=False,
    )[0]
    candidate.prereqs = [
        [focus.id if value == candidate.id else value for value in group]
        for group in candidate.prereqs
    ]
    candidate.mutex = [
        focus.id if value == candidate.id else value for value in candidate.mutex
    ]
    for field in _EDITABLE_FIELDS:
        value = getattr(candidate, field, None)
        if isinstance(value, str):
            setattr(candidate, field, value.strip())
    for effect in candidate.effects:
        fields = effect.get("fields")
        if not isinstance(fields, dict):
            continue
        raw = fields.get("raw")
        if isinstance(raw, str):
            fields["raw"] = raw.strip()
    candidate.effects = [
        effect
        for effect in candidate.effects
        if _effect_script(effect) != _EFFECTS_HINT
    ]
    for offset in candidate.offsets:
        trigger = offset.get("trigger", "")
        if isinstance(trigger, str):
            offset["trigger"] = trigger.strip()

    _preserve_raw_coordinates(focus, candidate, focus_lookup)
    # The Code tab shows every block as ``focus``, so its text can't tell.
    keyword = script_extras(focus).get(FOCUS_BLOCK_KEY)
    if keyword:
        candidate._script_extras = {
            FOCUS_BLOCK_KEY: keyword,
            **script_extras(candidate),
        }

    values = {
        field: deepcopy(getattr(candidate, field))
        for field in (*_EDITABLE_FIELDS, *_PRESERVED_PARSE_FIELDS)
        if hasattr(candidate, field)
    }
    for field in _PRESERVED_PARSE_FIELDS:
        if field not in values and hasattr(focus, field):
            delattr(focus, field)
    for field, value in values.items():
        setattr(focus, field, value)


def _preserve_raw_coordinates(
    focus: Focus, candidate: Focus, focus_lookup: Mapping[int, Focus]
) -> None:
    if not hasattr(focus, "_raw_gx") or candidate.offsets != focus.offsets:
        return
    if focus._raw_gx is None or focus._raw_gy is None:
        return

    focus_by_name = {item.name: item for item in focus_lookup.values()}
    original_parent = focus_by_name.get(getattr(focus, "relative_position_id", ""))
    if original_parent is None:
        offset_x = focus.x - focus._raw_gx
        offset_y = focus.y - focus._raw_gy
    else:
        raw_dx = getattr(focus, "_rel_dx", None)
        raw_dy = getattr(focus, "_rel_dy", None)
        if raw_dx is None or raw_dy is None:
            raw_dx, raw_dy = focus._raw_gx, focus._raw_gy
        offset_x = focus.x - original_parent.x - raw_dx
        offset_y = focus.y - original_parent.y - raw_dy

    rel_id = candidate.relative_position_id
    candidate_parent = focus_by_name.get(rel_id) if rel_id else None
    if candidate_parent is None:
        candidate._raw_gx = grid_number(candidate.x - offset_x)
        candidate._raw_gy = grid_number(candidate.y - offset_y)
        return

    candidate._rel_dx = grid_number(candidate.x - candidate_parent.x - offset_x)
    candidate._rel_dy = grid_number(candidate.y - candidate_parent.y - offset_y)
    candidate._raw_gx = candidate._rel_dx
    candidate._raw_gy = candidate._rel_dy
