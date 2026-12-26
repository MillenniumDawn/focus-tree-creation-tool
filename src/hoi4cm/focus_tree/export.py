"""Serialize focus objects back to HOI4 focus-tree script text.

Pure string building: no tkinter and no file I/O. The caller owns reading and
writing the file.
"""

import re

from hoi4cm.script.effects import render_effect
from hoi4cm.script.syntax import emit_scalar, serialize_block, unmatched_brace

from .codec import place_focus_comments, render_focus_body, render_focus_icon
from .constants import FILE_CONSTANTS_KEY, stored_constants
from .identifiers import checked_focus_names, focus_identifier
from .operations import build_focus_name_lookup
from .parse import FOCUS_BLOCK_KEY, NO_CONTINUOUS_POSITION_KEY, TREE_COMMENTS_KEY


def _country_raw_lines(country_raw):
    """Return country-body lines with unmatched braces neutralized.

    Imported country blocks are normally balanced, but project data can be
    edited independently of the parsed source. An unmatched ``}`` in that
    data would close the generated ``country`` block and inject following
    script at tree level. Preserve balanced content verbatim and comment only
    the first unmatched closer on a line; close unfinished nested blocks so
    later output remains inside the country block.
    """
    lines = []
    depth = 0
    in_quote = False
    for line in country_raw.splitlines():
        rendered = []
        index = 0
        while index < len(line):
            char = line[index]
            if char == '"':
                in_quote = not in_quote
                rendered.append(char)
            elif char == "#" and not in_quote:
                rendered.append(line[index:])
                break
            elif not in_quote and char == "{":
                depth += 1
                rendered.append(char)
            elif not in_quote and char == "}":
                if depth == 0:
                    rendered.append("#" + line[index:])
                    break
                depth -= 1
                rendered.append(char)
            else:
                rendered.append(char)
            index += 1
        if "".join(rendered).strip():
            lines.append("".join(rendered))

    if in_quote:
        lines.append('"')
    for closing_depth in range(depth, 0, -1):
        lines.append("\t" * (closing_depth - 1) + "}")
    return lines


class _Comments:
    """Hand out imported tree-level comments in front of their anchors."""

    def __init__(self, info):
        stored = (info.get("tree_extras") or {}).get(TREE_COMMENTS_KEY) or {}
        self._left = {anchor: list(lines) for anchor, lines in stored.items()}

    def put(self, out, anchor, indent):
        for line in self._left.pop(anchor, ()):
            out.append(f"{indent}{line}")

    def put_rest(self, out, indent, later=()):
        """Write comments whose anchor is gone, such as a renamed focus.

        ``later`` holds the focuses still to be written.
        """
        keep = {"tail", *(f"focus:{focus.name}" for focus in later)}
        for anchor in list(self._left):
            if anchor not in keep:
                self.put(out, anchor, indent)


def _file_preamble(info, comments):
    out: list[str] = []
    for name, literal in stored_constants(
        (info.get("tree_extras") or {}).get(FILE_CONSTANTS_KEY)
    ):
        comments.put(out, f"key:{name}", "")
        out.append(f"{name} = {literal}")
    if out:
        out.append("")
    return out


def _writes_continuous_position(info, cfp_x, cfp_y) -> bool:
    """Leave the position out when the imported source had none and none was set."""
    if cfp_x is not None and cfp_y is not None:
        return True
    return not (info.get("tree_extras") or {}).get(NO_CONTINUOUS_POSITION_KEY)


def _emit_tree_extras(out, info, comments=None):
    """Re-emit unrecognized focus_tree wrapper keys captured at parse time.

    Mirrors how ``_script_extras`` preserves unknown per-focus keys — see
    ``codec.render_focus_body``.
    """
    tree_extras = {
        key: value
        for key, value in (info.get("tree_extras") or {}).items()
        if key
        not in (TREE_COMMENTS_KEY, FILE_CONSTANTS_KEY, NO_CONTINUOUS_POSITION_KEY)
    }
    if not tree_extras:
        return
    if comments is not None:
        for key in tree_extras:
            comments.put(out, f"key:{key}", "\t")
    rendered = serialize_block(
        tree_extras, indent="\t", include_bare_values=True, strip_strings=True
    )
    if rendered:
        out.extend(rendered.splitlines())
        out.append("")


def _refuse_unmatched_brace(focus, body):
    """Don't write it, because the game would lose every focus after this one."""
    if line := unmatched_brace("\n".join(body)):
        raise ValueError(
            f"Focus {focus.name} has an unmatched brace or quote in this line:\n{line}"
        )


def _outer_keyword(focus):
    """``shared_focus`` or ``joint_focus`` for a block outside the wrapper."""
    return (getattr(focus, "_script_extras", None) or {}).get(FOCUS_BLOCK_KEY)


def _split_outer_blocks(focuses):
    """``(before, inside, after)`` the ``focus_tree`` wrapper, in file order.

    Shared and joint blocks that lead the list stay above the wrapper, any
    later ones go below it.
    """
    lead = 0
    while lead < len(focuses) and _outer_keyword(focuses[lead]):
        lead += 1
    rest = focuses[lead:]
    return (
        focuses[:lead],
        [focus for focus in rest if not _outer_keyword(focus)],
        [focus for focus in rest if _outer_keyword(focus)],
    )


def _put_bare_blocks(out, focuses, comments, render_body, default="shared_focus"):
    """Write blocks outside a wrapper; a new focus follows its neighbour's keyword."""
    keyword = default
    for focus in focuses:
        keyword = _outer_keyword(focus) or keyword
        comments.put(out, f"focus:{focus.name}", "")
        out.append(f"{keyword} = {{")
        out.extend(place_focus_comments(render_body(focus, "\t"), focus, "\t"))
        out.append("}")
        out.append("")


def export_focus_tree(
    focuses_in_tree,
    info,
    *,
    focus_lookup,
    effect_renderer=render_effect,
    focus_name_lookup=None,
):
    """Return the full script text for one extra (shared/joint) tree.

    ``focuses_in_tree`` is the list of focuses to write. ``info`` is the tree
    metadata dict (``tree_id``, ``country_tag``, ``cfp_x``/``cfp_y``, ``type``,
    ``had_wrapper``, ``shared_focuses``, ``joint_focuses``, ``country_raw`` —
    the verbatim ``country = { ... }`` body captured on import, blank falls
    back to the canned block — and ``tree_extras``, other unrecognized
    ``focus_tree`` wrapper keys such as ``default`` or ``reset_on_civilwar``).
    ``focus_lookup`` is a ``{id: Focus}`` mapping covering every loaded focus
    (for prerequisite / mutex / relative-position name resolution).
    ``effect_renderer`` renders one effect dict to script text.
    """
    focuses_in_tree = tuple(focuses_in_tree)
    exported_names = checked_focus_names(focuses_in_tree)
    tid = re.sub(r"[^A-Za-z0-9_]", "_", info["tree_id"].strip()) or "TAG_focus_tree"
    country_tag = info.get("country_tag", "TAG")
    cfp_x = info.get("cfp_x")
    cfp_y = info.get("cfp_y")
    is_joint = info.get("type") == "joint"

    # name → focus, built once (keep first match) so relative_position_id
    # resolution below is O(1) per focus instead of scanning all focuses.
    name_to_focus = (
        build_focus_name_lookup(focus_lookup.values())
        if focus_name_lookup is None
        else focus_name_lookup
    )

    def render_body(focus, indent):
        body = [f"{indent}id = {emit_scalar(exported_names[focus.name])}"]
        body.extend(render_focus_icon(focus, indent))
        body.extend(
            render_focus_body(
                focus,
                focus_lookup=focus_lookup,
                focus_name_lookup=name_to_focus,
                indent=indent,
                effect_renderer=effect_renderer,
                coordinate_policy="raw",
                completion_reward_policy="extra",
                include_joint_extra=True,
            )
        )
        _refuse_unmatched_brace(focus, body)
        return body

    comments = _Comments(info)
    out = _file_preamble(info, comments)
    had_wrapper = info.get("had_wrapper", False)
    if is_joint or not had_wrapper:
        # Bare blocks without a focus_tree wrapper:
        #   joint trees               -> joint_focus = { ... }
        #   shared trees (no wrapper) -> shared_focus = { ... }
        # A focus that was read from such a block keeps its own keyword.
        default = "joint_focus" if is_joint else "shared_focus"
        _put_bare_blocks(out, focuses_in_tree, comments, render_body, default)
        comments.put_rest(out, "")
        comments.put(out, "tail", "")
    else:
        # Shared tree with focus_tree = { } wrapper -> focus = { } blocks inside.
        before, inside, after = _split_outer_blocks(focuses_in_tree)
        _put_bare_blocks(out, before, comments, render_body)
        comments.put(out, "head", "")
        out.append("focus_tree = {")
        comments.put(out, "key:id", "\t")
        out.append(f"\tid = {tid}")
        out.append("")
        country_raw = (info.get("country_raw") or "").strip()
        comments.put(out, "key:country", "\t")
        out.append("\tcountry = {")
        if country_raw:
            for ln in _country_raw_lines(country_raw):
                out.append(f"\t\t{ln}")
        else:
            out.append("\t\tfactor = 0")
            out.append("\t\tmodifier = {")
            out.append("\t\t\tadd = 20")
            out.append(f"\t\t\toriginal_tag = {country_tag}")
            out.append("\t\t}")
        out.append("\t}")
        out.append("")
        comments.put(out, "key:shared_focus", "\t")
        comments.put(out, "key:joint_focus", "\t")
        for sf in info.get("shared_focuses", []):
            out.append(f"\tshared_focus = {emit_scalar(focus_identifier(sf))}")
        for jf in info.get("joint_focuses", []):
            out.append(f"\tjoint_focus = {emit_scalar(focus_identifier(jf))}")
        if info.get("shared_focuses") or info.get("joint_focuses"):
            out.append("")
        if _writes_continuous_position(info, cfp_x, cfp_y):
            if cfp_x is None or cfp_y is None:
                if focuses_in_tree:
                    cfp_x = min(f.x for f in focuses_in_tree) * 100
                    cfp_y = max(f.y for f in focuses_in_tree) * 100
                else:
                    cfp_x = cfp_y = 0
            comments.put(out, "key:continuous_focus_position", "\t")
            out.append(f"\tcontinuous_focus_position = {{ x = {cfp_x} y = {cfp_y} }}")
            out.append("")
        _emit_tree_extras(out, info, comments)
        for f in inside:
            comments.put(out, f"focus:{f.name}", "\t")
            out.append("\tfocus = {")
            out.extend(place_focus_comments(render_body(f, "\t\t"), f, "\t\t"))
            out.append("\t}")
            out.append("")
        comments.put(out, "end", "\t")
        comments.put_rest(out, "\t", later=after)
        out.append("}")
        if after:
            out.append("")
            _put_bare_blocks(out, after, comments, render_body)
        comments.put(out, "tail", "")
    return "\n".join(out)


def export_main_tree(
    focuses_in_tree,
    info,
    *,
    focus_lookup,
    effect_renderer=render_effect,
    focus_name_lookup=None,
):
    """Return the full script text for the main focus tree (``tree_idx == 0``).

    ``focuses_in_tree`` is the main tree's focuses, in display order. ``info``
    is the tree metadata dict: ``tree_id``, ``country_tag``, ``cfp_x``/``cfp_y``
    (``None`` to auto-derive from the focuses), ``country_raw`` (the verbatim
    ``country = { ... }`` body captured on import — blank falls back to the
    MD-convention default block), ``shared_focuses``/``joint_focuses``
    (reference lines preserved from import), and ``tree_extras`` (other
    unrecognized ``focus_tree`` wrapper keys, such as ``default`` or
    ``reset_on_civilwar``, preserved verbatim). ``focus_lookup`` is the full
    ``{id: Focus}`` map (every loaded focus, including linked focuses) used to
    resolve prerequisite/mutex/relative-position names. ``effect_renderer``
    renders one effect dict to script text, exactly like ``export_focus_tree``.

    Both exporters use the canonical focus body codec. This path selects main
    tree coordinate and completion-reward policies.
    """
    focuses_in_tree = tuple(focuses_in_tree)
    exported_names = checked_focus_names(focuses_in_tree)
    tid = re.sub(r"[^A-Za-z0-9_]", "_", info["tree_id"].strip()) or "TAG_focus_tree"
    country_tag = info.get("country_tag", "TAG")
    cfp_x = info.get("cfp_x")
    cfp_y = info.get("cfp_y")

    name_to_focus = (
        build_focus_name_lookup(focus_lookup.values())
        if focus_name_lookup is None
        else focus_name_lookup
    )

    def render_body(focus, indent):
        body = [f"{indent}id = {emit_scalar(exported_names[focus.name])}"]
        body.extend(render_focus_icon(focus, indent))
        body.extend(
            render_focus_body(
                focus,
                focus_lookup=focus_lookup,
                focus_name_lookup=name_to_focus,
                indent=indent,
                effect_renderer=effect_renderer,
                coordinate_policy="canvas",
                completion_reward_policy="main",
                include_joint_extra=True,
            )
        )
        _refuse_unmatched_brace(focus, body)
        return body

    comments = _Comments(info)
    out = _file_preamble(info, comments)
    if not info.get("had_wrapper", True) and any(map(_outer_keyword, focuses_in_tree)):
        # A shared or joint file opened as the main tree stays one.
        _put_bare_blocks(out, focuses_in_tree, comments, render_body)
        comments.put_rest(out, "")
        comments.put(out, "tail", "")
        return "\n".join(out)
    before, inside, after = _split_outer_blocks(focuses_in_tree)
    _put_bare_blocks(out, before, comments, render_body)
    comments.put(out, "head", "")
    out.append("focus_tree = {")
    comments.put(out, "key:id", "\t")
    out.append(f"\tid = {tid}")
    out.append("")

    country_raw = (info.get("country_raw") or "").strip()
    comments.put(out, "key:country", "\t")
    out.append("\tcountry = {")
    if country_raw:
        for ln in _country_raw_lines(country_raw):
            out.append(f"\t\t{ln}")
    else:
        out.append("\t\tbase = 0")
        out.append("\t\tmodifier = {")
        out.append("\t\t\tadd = 100")
        out.append(f"\t\t\toriginal_tag = {country_tag}")
        out.append("\t\t}")
    out.append("\t}")
    out.append("")

    comments.put(out, "key:shared_focus", "\t")
    comments.put(out, "key:joint_focus", "\t")
    for sf in info.get("shared_focuses", []):
        out.append(f"\tshared_focus = {emit_scalar(focus_identifier(sf))}")
    for jf in info.get("joint_focuses", []):
        out.append(f"\tjoint_focus = {emit_scalar(focus_identifier(jf))}")
    if info.get("shared_focuses") or info.get("joint_focuses"):
        out.append("")

    if _writes_continuous_position(info, cfp_x, cfp_y):
        if cfp_x is None or cfp_y is None:
            if focuses_in_tree:
                cfp_x = min(f.x for f in focuses_in_tree) * 100
                cfp_y = max(f.y for f in focuses_in_tree) * 100
            else:
                cfp_x = cfp_y = 0
        comments.put(out, "key:continuous_focus_position", "\t")
        out.append(f"\tcontinuous_focus_position = {{ x = {cfp_x} y = {cfp_y} }}")
        out.append("")
    _emit_tree_extras(out, info, comments)

    for f in inside:
        comments.put(out, f"focus:{f.name}", "\t")
        out.append("\tfocus = {")
        out.extend(place_focus_comments(render_body(f, "\t\t"), f, "\t\t"))
        out.append("\t}")
        out.append("")

    comments.put(out, "end", "\t")
    comments.put_rest(out, "\t", later=after)
    out.append("}")
    if after:
        out.append("")
        _put_bare_blocks(out, after, comments, render_body)
    comments.put(out, "tail", "")
    return "\n".join(out)
