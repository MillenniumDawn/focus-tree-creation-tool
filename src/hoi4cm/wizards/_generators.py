"""Pure, headless-testable script/loc generators for the wizards.

Each generator takes plain-data snapshots of what the wizard dialogs build
(state from StringVar/Text widgets, captured into dicts at the call site)
and returns the rendered script/loc text. Keeping them out of the closures
in `open_*_wizard(app)` makes them callable from `tests/` without a display
(see `docs/dev/wizards.md` and `docs/dev/testing.md`).
"""

import json
import re
import textwrap

from hoi4cm.focus_tree.loc import LocTarget
from hoi4cm.script.events import raw_assignments
from hoi4cm.script.loc_lines import loc_line
from hoi4cm.script.merge import is_mergeable, merge_block
from hoi4cm.script.syntax import emit_scalar, match_brace, parse_script

_BRACE = re.compile(r'"[^"]*"?|#.*|[{}]')


def _indent_lines(text, n=1):
    """Indent each line of a script by the blocks it is in, plus ``n`` tabs.

    With an unmatched brace, the lines keep the indentation they have. It shows
    ``unmatched_brace`` which one that is.
    """
    lines = []
    depth = lowest = n
    for line in map(str.strip, text.splitlines()):
        braces = _BRACE.findall(line)
        tabs = depth - line.startswith("}")
        lines.append(line and "\t" * tabs + line)
        depth += braces.count("{") - braces.count("}")
        lowest = min(lowest, tabs)
    if lowest < n or depth != n:
        return textwrap.indent(text, "\t" * n)
    return "\n".join(lines)


_DECISION_MODELED_KEYS = frozenset(
    {
        "allowed",
        "icon",
        "target_root_trigger",
        "target_trigger",
        "state_target",
        "on_map_mode",
        "targets",
        "targets_dynamic",
        "target_non_existing",
        "target_array",
        "visible",
        "available",
        "highlight_states",
        "days_mission_timeout",
        "selectable_mission",
        "is_good",
        "is_mission",
        "activation",
        "cost",
        "ai_hint_pp_cost",
        "custom_cost_trigger",
        "custom_cost_text",
        "days_remove",
        "days_re_enable",
        "fire_only_once",
        "fixed_random_seed",
        "war_with_target_on_complete",
        "war_with_target_on_remove",
        "war_with_on_complete",
        "war_with_on_remove",
        "war_with_on_timeout",
        "modifier",
        "complete_effect",
        "timeout_effect",
        "remove_effect",
        "cancel_trigger",
        "cancel_effect",
        "cancel_if_not_visible",
        "remove_trigger",
        "ai_will_do",
        "priority",
    }
)

# Keep category keys separate from nested decision assignments.
_DECISION_CATEGORY_MODELED_KEYS = frozenset(
    {
        "allowed",
        "visible",
        "icon",
        "picture",
        "priority",
        "visible_when_empty",
        "scripted_gui",
        "highlight_states",
        "on_map_area",
    }
)


def _skip_script_string(source, position):
    end = source.find('"', position + 1)
    return len(source) if end == -1 else end + 1


def _skip_script_comment(source, position):
    end = source.find("\n", position)
    return len(source) if end == -1 else end


def _skip_space_and_comments(source, position):
    while position < len(source):
        if source[position].isspace():
            position += 1
        elif source[position] == "#":
            position = _skip_script_comment(source, position)
        else:
            break
    return position


def _assignment_end(source, position):
    position = _skip_space_and_comments(source, position)
    if source.startswith("{", position):
        return min(match_brace(source, position) + 1, len(source))
    while position < len(source) and source[position] != "\n":
        if source[position] == '"':
            position = _skip_script_string(source, position)
        else:
            position += 1
    return position


def _top_level_assignments(source):
    assignments = []
    position = 0
    depth = 0
    identifier = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    while position < len(source):
        char = source[position]
        if char == '"':
            position = _skip_script_string(source, position)
            continue
        if char == "#":
            position = _skip_script_comment(source, position)
            continue
        if char == "{":
            depth += 1
            position += 1
            continue
        if char == "}":
            depth = max(depth - 1, 0)
            position += 1
            continue
        if depth == 0 and (char.isalpha() or char == "_"):
            match = identifier.match(source, position)
            if match:
                equals = _skip_space_and_comments(source, match.end())
                if equals < len(source) and source[equals] == "=":
                    raw_start = match.start()
                    while raw_start > 0 and source[raw_start - 1] in " \t":
                        raw_start -= 1
                    raw_end = _assignment_end(source, equals + 1)
                    assignments.append((match.group(), raw_start, raw_end))
                    position = raw_end
                    continue
                position = match.end()
                continue
        position += 1
    return assignments


def capture_decision_extras(source, modeled_keys=None):
    """Capture unmodelled top-level decision assignments as raw text."""
    modeled = (
        _DECISION_MODELED_KEYS if modeled_keys is None else frozenset(modeled_keys)
    )
    extras = []
    for name, start, end in _top_level_assignments(source):
        if name not in modeled:
            raw = textwrap.dedent(source[start:end]).strip()
            if raw:
                extras.append(raw)
    return extras


def render_decision_extras(extras, indent=2):
    """Indent captured decision assignments for re-emission."""
    if isinstance(extras, str):
        extras = [extras]
    lines = []
    for extra in extras or []:
        if not isinstance(extra, str) or not extra.strip():
            continue
        lines.extend(_indent_lines(textwrap.dedent(extra).strip(), indent).splitlines())
    return lines


# highlight_states typed with its own wrapper; its contents also hold keys such
# as highlight_states_targets.
_HIGHLIGHT_BLOCK = re.compile(r"highlight_states\s*=")

_EVENT_TEXT_FIELDS = (("title", "t"), ("desc", "d"))


def _event_loc_key(ev, field, suffix, eid):
    return getattr(ev, f"{field}_key", "") or f"{eid}.{suffix}"


def _event_text_lines(ev):
    """The ``title`` and ``desc`` lines, quoting a custom key that needs it."""
    lines = []
    for field, suffix in _EVENT_TEXT_FIELDS:
        key = emit_scalar(_event_loc_key(ev, field, suffix, ev.eid))
        lines.append(f"\t{field} = {key}")
    return lines


# These blocks of an event have several fields, or parts that the form doesn't show, as
# the modifiers of ``mean_time_to_happen``. An edit leaves the rest of them alone.
_EVENT_NESTED_BLOCKS = ("option", "ai_chance", "mean_time_to_happen")


def render_event_txt(ev):
    """Render a single HOI4 event block from an event data object.

    An imported event keeps the script it was read from, with only the edited
    parts changed. See :func:`render_event_fields`.
    """
    return keep_source(
        getattr(ev, "source", None),
        render_event_fields(ev),
        nested=_EVENT_NESTED_BLOCKS,
    )


def render_event_fields(ev):
    """Render an event block from the record's fields alone.

    The event object is duck-typed: only attribute reads (not method
    calls), so a plain `types.SimpleNamespace` works in tests.

    Required fields on `ev`:
        etype           e.g. "country_event"
        eid             event id (namespace.number)
        title_text
        desc_text
        picture         gfx key ("" for none)
        major           bool
        fire_once       bool
        triggered       bool
        hidden          bool
        trigger_code    str (raw)
        mtth_days       str (raw, "" when not set)
        mtth_months     str (raw, "" when not set)
        immediate       str (raw)
        options         list of dicts with keys: name, text, effects, ai_chance

    Optional ``title_key`` / ``desc_key`` pin a custom localisation key; blank
    or absent means ``<eid>.t`` / ``<eid>.d``. An option's ``ai_key`` says how its
    script gives the AI chance: ``base`` when absent, or ``factor``. ``ai_modifiers``
    is the rest of that block (raw).
    """
    out = [f"{ev.etype} = {{", f"\tid = {ev.eid}", *_event_text_lines(ev)]
    if ev.picture:
        out.append(f"\tpicture = {ev.picture}")
    for key, flag in (
        ("major", ev.major),
        ("fire_only_once", ev.fire_once),
        ("is_triggered_only", ev.triggered),
        ("hidden", ev.hidden),
    ):
        if flag:
            out.append(f"\t{key} = yes")
    if trigger := ev.trigger_code.strip():
        out += ["\ttrigger = {", _indent_lines(trigger, 2), "\t}"]
    if ev.mtth_days or ev.mtth_months:
        out.append("\tmean_time_to_happen = {")
        if ev.mtth_days:
            out.append(f"\t\tdays = {ev.mtth_days}")
        if ev.mtth_months:
            out.append(f"\t\tmonths = {ev.mtth_months}")
        out.append("\t}")
    if immediate := ev.immediate.strip():
        # MD puts a blank line before this block, and no log line in it.
        out += ["", "\timmediate = {", _indent_lines(immediate, 2), "\t}"]
    out.append("")
    for option in ev.options:
        out += _event_option_lines(option)
    out.append("}")
    return "\n".join(out)


def _event_option_lines(option):
    """The ``option`` block of one option of an event."""
    name = option.get("name", "opt")
    lines = ["\toption = {"]
    if name:
        lines.append(f"\t\tname = {emit_scalar(name)}")
    if effects := option.get("effects", "").strip():
        # MD logs an option only when it has effects.
        if "log = " not in effects:
            lines.append(f'\t\tlog = "[GetDateText]: [This.GetName]: {name} executed"')
        lines.append(_indent_lines(effects, 2))
    chance = option.get("ai_chance", "1")
    if chance:
        chance = f"{option.get('ai_key', 'base')} = {chance}"
    if modifiers := option.get("ai_modifiers", "").strip():
        script = f"{chance}\n{modifiers}".strip()
        lines += ["\t\tai_chance = {", _indent_lines(script, 3), "\t\t}"]
    elif chance:
        lines.append(f"\t\tai_chance = {{ {chance} }}")
    lines.append("\t}")
    return lines


def event_namespaces(events):
    """Namespaces the events' IDs need, once each, in first-use order."""
    return list(dict.fromkeys(ev.eid.split(".")[0] for ev in events))


def generate_events_txt(events):
    """Render a multi-event .txt file from a list of event data objects."""
    if not events:
        return ""
    lines = ["# Generated by HOI4 Content Maker", ""]
    for ns in event_namespaces(events):
        lines.append(f"add_namespace = {ns}")
    lines.append("")
    for ev in events:
        lines.append(render_event_txt(ev))
        lines.append("")
    return "\n".join(lines)


def event_texts(event):
    """The localisation keys of an event, each with its text, which can be blank."""
    return [
        (
            _event_loc_key(event, field, suffix, event.eid),
            getattr(event, f"{field}_text"),
        )
        for field, suffix in _EVENT_TEXT_FIELDS
    ] + [
        (name, option.get("text", name))
        for option in event.options
        if (name := option["name"])
    ]


def generate_event_loc_yml(events, *, loc_language="english"):
    """Render a localisation YML block for a list of event data objects.

    Entries with blank text are left out, so an unresolved key never gets a
    placeholder that could shadow its real translation. A key shared by
    several events or options is written once.
    """
    if not events:
        return ""
    lines = [LocTarget(loc_language).header(), ""]
    written = set()
    for event in events:
        for key, text in event_texts(event):
            if text.strip() and key not in written:
                written.add(key)
                lines.append(loc_line(key, text))
        lines.append("")
    return "\n".join(lines)


def build_event_scripted_loc_blocks(events):
    """GET_<id>_title / GET_<id>_desc blocks using the exported loc keys."""
    blocks = []
    for event in events:
        eid = (event.eid or "").strip()
        if not eid:
            continue
        for field, suffix in _EVENT_TEXT_FIELDS:
            blocks.append(
                {
                    "name": f"GET_{eid}_{field}",
                    "texts": [],
                    "default": emit_scalar(_event_loc_key(event, field, suffix, eid)),
                }
            )
    return blocks


def _strip_val(v):
    if v is None or isinstance(v, bool):
        return ""
    if not isinstance(v, str):
        v = str(v)
    return v.strip()


def keep_source(source, rendered, nested=()):
    """``rendered`` applied to the script a record was imported from.

    ``source`` is ``{"text", "rendered"}``: the block as it was written and
    what the wizard rendered for it unedited. A new record has none.
    """
    if not source:
        return rendered
    if rendered == source["rendered"]:
        return source["text"]
    merged = merge_block(source["text"], source["rendered"], rendered, nested=nested)
    return rendered if merged is None else merged


def imported_source(text, rendered):
    """The ``source`` to store for a block, or None when it can't be kept."""
    text = text.strip()
    return {"text": text, "rendered": rendered} if is_mergeable(text) else None


def generate_decision_block(dec, *, targeted=None, cost_type=None):
    """Render one decision block at the standard 1-tab indent.

    An imported decision keeps the script it was read from, with only the
    edited parts changed. See :func:`render_decision_fields`.
    """
    rendered = render_decision_fields(dec, targeted=targeted, cost_type=cost_type)
    return "\t" + keep_source(dec.get("_source"), rendered.strip())


def images_with_conditions(source, field):
    """The script of each ``icon`` or ``picture``, or nothing if all are plain keys."""
    images = [
        source[start:end]
        for name, _value, start, end in raw_assignments(source)
        if name == field
    ]
    if not any("{" in image for image in images):
        return ""
    return _indent_lines("\n".join(images), 0)


def _image_key(image):
    """The key of an icon or picture, which is a block when it has a condition."""
    if isinstance(image, dict):
        # An icon has ``key`` and ``trigger``. A picture has a condition under each key.
        sprites = (name for name in image if name.startswith("GFX_"))
        image = image.get("key", next(sprites, ""))
    return image if isinstance(image, str) else ""


def shown_image(record, field):
    """The key of a record's ``icon`` or ``picture`` for the list and the preview.

    Only the game knows which one of several with conditions it shows. This is the one
    without a condition then, or else the first.
    """
    script = record.get(f"{field}_script")
    if not script:
        return _strip_val(record.get(field))
    images = parse_script(script).get(field)
    if isinstance(images, list):
        images = next((image for image in images if isinstance(image, str)), images[0])
    return _image_key(images)


def _image_lines(record, field, tabs, prefix=""):
    """``field = key``, or the script of an icon or picture that has conditions."""
    if script := _strip_val(record.get(f"{field}_script")):
        return [_indent_lines(script, len(tabs))]
    key = _strip_val(record.get(field))
    if key and not key.startswith("GFX_"):
        key = prefix + key
    return [f"{tabs}{field} = {key}"] if key else []


def render_decision_fields(dec, *, targeted=None, cost_type=None):
    """Render one decision block at the standard 1-tab indent.

    `dec` is a dict (built from the form's StringVars/Text widgets) with
    the keys the wizard populates; the two widget-only knobs are passed
    explicitly so the function stays free of Tk references.

    `targeted`   in {None, "none", "state", "country"}; "none" when None.
    `cost_type`  in {None, "pp", "custom"}; "pp" when None.
    """
    if targeted is None:
        targeted = "none"
    if cost_type is None:
        cost_type = "pp"

    T1 = "\t"
    T2 = "\t\t"
    s = _strip_val
    lines = [f"{T1}{dec['dec_id']} = {{"]

    if s(dec["allowed"]):
        allowed_indented = _indent_lines(s(dec["allowed"]), 3)
        lines.append(f"{T2}allowed = {{\n{allowed_indented}\n{T2}}}")

    # icon (always second, after allowed)
    lines += _image_lines(dec, "icon", T2, prefix="GFX_decision_")

    if targeted != "none":
        if s(dec["target_root_trigger"]):
            trig_indented = _indent_lines(s(dec["target_root_trigger"]), 3)
            lines.append(f"{T2}target_root_trigger = {{\n{trig_indented}\n{T2}}}")
        if s(dec["target_trigger"]):
            trig_indented = _indent_lines(s(dec["target_trigger"]), 3)
            lines.append(f"{T2}target_trigger = {{\n{trig_indented}\n{T2}}}")
        if targeted == "state":
            scope = s(dec.get("state_target_scope", "any"))
            if scope in ("yes", "any", ""):
                lines.append(f"{T2}state_target = yes")
            else:
                lines.append(f"{T2}state_target = {scope}")
            lines.append(
                f"{T2}on_map_mode = {dec.get('on_map_mode', 'map_and_decisions_view')}"
            )
        elif targeted == "country":
            # country targeted: state_target = yes is NOT used
            pass
        if s(dec["targets"]):
            lines.append(f"{T2}targets = {{ {s(dec['targets'])} }}")
        if dec.get("targets_dynamic"):
            lines.append(f"{T2}targets_dynamic = yes")
        if dec.get("target_non_existing"):
            lines.append(f"{T2}target_non_existing = yes")
        if s(dec["target_array"]):
            lines.append(f"{T2}target_array = {s(dec['target_array'])}")
            if targeted == "country" and s(dec.get("on_map_mode", "")):
                lines.append(f"{T2}on_map_mode = {s(dec['on_map_mode'])}")

    if s(dec["visible"]):
        vis_indented = _indent_lines(s(dec["visible"]), 3)
        lines.append(f"{T2}visible = {{\n{vis_indented}\n{T2}}}")
    if s(dec["available"]):
        avail_indented = _indent_lines(s(dec["available"]), 3)
        lines.append(f"{T2}available = {{\n{avail_indented}\n{T2}}}")

    if s(dec.get("highlight_states", "")):
        hs = s(dec["highlight_states"])
        if not _HIGHLIGHT_BLOCK.match(hs):
            hs_indented = _indent_lines(hs, 3)
            lines.append(f"{T2}highlight_states = {{\n{hs_indented}\n{T2}}}")
        else:
            lines.append(_indent_lines(hs, 2))

    if targeted == "none" and s(dec.get("on_map_mode", "")):
        lines.append(f"{T2}on_map_mode = {s(dec['on_map_mode'])}")

    if dec.get("is_mission"):
        timeout = s(dec.get("mission_timeout", "100"))
        if timeout:
            lines.append(f"{T2}days_mission_timeout = {timeout}")
        selectable = "yes" if dec.get("selectable_mission") else "no"
        lines.append(f"{T2}selectable_mission = {selectable}")
        if dec.get("is_good"):
            lines.append(f"{T2}is_good = yes")
        if s(dec.get("activation", "")):
            act_indented = _indent_lines(s(dec["activation"]), 3)
            lines.append(f"{T2}activation = {{\n{act_indented}\n{T2}}}")

    if cost_type == "pp":
        if s(dec.get("cost", "")):
            lines.append(f"{T2}cost = {s(dec['cost'])}")
    else:
        if s(dec.get("ai_hint_pp_cost", "")):
            lines.append(f"{T2}ai_hint_pp_cost = {s(dec['ai_hint_pp_cost'])}")
        if s(dec.get("custom_cost_trigger", "")):
            cc_indented = _indent_lines(s(dec["custom_cost_trigger"]), 3)
            lines.append(f"{T2}custom_cost_trigger = {{\n{cc_indented}\n{T2}}}")
        if s(dec.get("custom_cost_text", "")):
            lines.append(f"{T2}custom_cost_text = {s(dec['custom_cost_text'])}")

    if s(dec.get("days_remove", "")):
        lines.append(f"{T2}days_remove = {s(dec['days_remove'])}")
    if s(dec.get("days_re_enable", "")):
        lines.append(f"{T2}days_re_enable = {s(dec['days_re_enable'])}")
    if dec.get("fire_only_once"):
        lines.append(f"{T2}fire_only_once = yes")
    if not dec.get("fixed_random_seed", True):
        lines.append(f"{T2}fixed_random_seed = no")

    if targeted != "none":
        if dec.get("war_target_complete"):
            lines.append(f"{T2}war_with_target_on_complete = yes")
        if dec.get("war_target_remove"):
            lines.append(f"{T2}war_with_target_on_remove = yes")
    else:
        for field, key in (
            ("war_complete_tag", "war_with_on_complete"),
            ("war_remove_tag", "war_with_on_remove"),
            ("war_with_on_timeout", "war_with_on_timeout"),
        ):
            if s(dec.get(field, "")):
                lines.append(f"{T2}{key} = {s(dec[field])}")

    if s(dec.get("modifier", "")):
        mod_indented = _indent_lines(s(dec["modifier"]), 3)
        lines.append(f"{T2}modifier = {{\n{mod_indented}\n{T2}}}")

    # complete_effect (always emitted when there's an id)
    if s(dec.get("complete_effect", "")):
        ce = s(dec["complete_effect"])
        if "log = " not in ce:
            dec_id = s(dec["dec_id"])
            log_line = f'\t\t\tlog = "[GetDateText]: [Root.GetName]: Decision {dec_id}"'
            ce = log_line + ("\n" + _indent_lines(ce.strip(), 3) if ce.strip() else "")
        else:
            ce = _indent_lines(ce.strip(), 3)
        lines.append(f"{T2}complete_effect = {{\n{ce}\n{T2}}}")
    elif s(dec.get("dec_id", "")):
        dec_id = s(dec["dec_id"])
        lines.append(f"{T2}complete_effect = {{")
        lines.append(f'\t\t\tlog = "[GetDateText]: [Root.GetName]: Decision {dec_id}"')
        lines.append(f"{T2}}}")

    if dec.get("is_mission") and s(dec.get("timeout_effect", "")):
        timeout_indented = _indent_lines(s(dec["timeout_effect"]), 3)
        lines.append(f"{T2}timeout_effect = {{\n{timeout_indented}\n{T2}}}")

    if s(dec.get("remove_effect", "")):
        re_txt = s(dec["remove_effect"])
        if "log = " not in re_txt:
            dec_id = s(dec["dec_id"])
            log_line = f'\t\t\tlog = "[GetDateText]: [Root.GetName]: Decision {dec_id}"'
            re_txt = log_line + (
                "\n" + _indent_lines(re_txt.strip(), 3) if re_txt.strip() else ""
            )
        else:
            re_txt = _indent_lines(re_txt.strip(), 3)
        lines.append(f"{T2}remove_effect = {{\n{re_txt}\n{T2}}}")

    if s(dec.get("cancel_trigger", "")):
        ct_indented = _indent_lines(s(dec["cancel_trigger"]), 3)
        lines.append(f"{T2}cancel_trigger = {{\n{ct_indented}\n{T2}}}")

    if s(dec.get("cancel_effect", "")):
        ce_indented = _indent_lines(s(dec["cancel_effect"]), 3)
        lines.append(f"{T2}cancel_effect = {{\n{ce_indented}\n{T2}}}")

    if dec.get("cancel_if_not_visible"):
        lines.append(f"{T2}cancel_if_not_visible = yes")

    if s(dec.get("remove_trigger", "")):
        rt_indented = _indent_lines(s(dec["remove_trigger"]), 3)
        lines.append(f"{T2}remove_trigger = {{\n{rt_indented}\n{T2}}}")

    if s(dec.get("ai_will_do", "")):
        ai_indented = _indent_lines(s(dec["ai_will_do"]), 3)
        lines.append(f"{T2}ai_will_do = {{\n{ai_indented}\n{T2}}}")

    if s(dec.get("priority", "")) not in ("", "1"):
        lines.append(f"{T2}priority = {s(dec['priority'])}")

    lines.extend(render_decision_extras(dec.get("_extras", []), indent=2))
    lines.append(f"{T1}}}")
    return "\n".join(lines)


def _parse_dyn_mod_line(line):
    """Parse a 'modifier = var = tooltip' modifier line.

    Returns a (modifier, var, tooltip) tuple; empty strings when fields
    are absent. The wizard uses this same shape over lines pasted into a
    Text widget for the dynamic-modifier builder.
    """
    parts = [part.strip() for part in line.split("=", 2)]
    modifier = parts[0] if len(parts) > 0 else ""
    var = parts[1] if len(parts) > 1 else ""
    tooltip = parts[2] if len(parts) > 2 else ""
    return modifier, var, tooltip


def parse_dyn_mod_lines(raw):
    """Parse raw modifier lines into a list of (modifier, var, tooltip).

    Skips blank lines and `#`-comments. Each kept line must have at least
    a modifier key and a variable name.
    """
    entries = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        modifier, var, tooltip = _parse_dyn_mod_line(line)
        if modifier and var:
            entries.append((modifier, var, tooltip))
    return entries


# The line above and below each heading in the output of the next two wizards.
_RULE = f"# {'=' * 60}"


def file_script(output):
    """The script under the first heading of a wizard's output, which its file gets."""
    # A comment in the script can look like a heading, but it is indented.
    return re.split(f"(?m)^{_RULE}\n", output, maxsplit=3)[2].strip()


def dyn_mod_fields(state):
    """The arguments of ``render_dyn_mod_block``, bar the ID, for the form's text."""
    constants = map(str.strip, state["const"].splitlines())
    return {
        "scope": state["scope"].strip(),
        "icon": state["icon"].strip(),
        "enable": state["enable"].strip(),
        "mod_entries": parse_dyn_mod_lines(state["mods_raw"]),
        "const_lines": [line for line in constants if line and line[0] != "#"],
    }


def render_dyn_mod_block(*, mid, scope, icon, enable, mod_entries, const_lines):
    """Render the ``mid = { ... }`` block a save writes to common/dynamic_modifiers."""
    icon_gfx = (icon if icon.startswith("GFX_") else f"GFX_idea_{icon}") if icon else ""
    lines = [f"{mid} = {{"]
    if scope != "country":
        lines.append(f"\tscope = {scope}")
    if icon_gfx:
        lines.append(f"\ticon = {icon_gfx}")
    if enable:
        lines += ["\tenable = {", _indent_lines(enable, 2), "\t}"]
    lines.append("")
    lines.extend(f"\t{modifier} = {var}" for modifier, var, _ in mod_entries)
    if const_lines:
        lines.append("")
        lines.extend(f"\t{ln}" for ln in const_lines)
    lines.append("}")
    return "\n".join(lines)


def build_dyn_mod_output(
    *,
    mod_id,
    scope="country",
    icon="",
    enable="",
    mods_raw="",
    const="",
    loc_name="",
    loc_desc="",
    loc_language="english",
):
    """Render the three-file dyn-mod wizard preview (modifier def, focus
    snippet, localisation). The definition is the block that a save writes.
    """
    mid = mod_id.strip() or "TAG_my_dynamic_modifier"
    name = loc_name.strip()
    desc = loc_desc.strip()
    loc_target = LocTarget(loc_language)
    fields = dyn_mod_fields(
        {
            "scope": scope,
            "icon": icon,
            "enable": enable,
            "mods_raw": mods_raw,
            "const": const,
        }
    )
    mod_entries = fields["mod_entries"]

    dm = [
        _RULE,
        f"# FILE: common/dynamic_modifiers/{mid}.txt",
        _RULE,
        "",
        render_dyn_mod_block(mid=mid, **fields),
        "",
    ]
    dm += [
        "",
        _RULE,
        "# FOCUS SNIPPET — modern add_to_variable pattern",
        "# Use this inside completion_reward = { }",
        _RULE,
        "",
        "\t\tcompletion_reward = {",
        "\t\t\t# Show player which dynamic modifier is being changed",
        "\t\t\t# Use adds_dynamic_modifier_tt if this focus also calls add_dynamic_modifier",  # noqa: E501
        "\t\t\t# Use modifies_dynamic_modifier_tt if only changing variables (no add_dynamic_modifier)",  # noqa: E501
        "\t\t\tcustom_effect_tooltip = {",
        "\t\t\t\tlocalization_key = modifies_dynamic_modifier_tt",
        f"\t\t\t\tMODIFIER = {mid}",
        "\t\t\t}",
    ]
    for _modifier, var, tooltip in mod_entries:
        if tooltip:
            dm.append(f"\t\t\tadd_to_variable = {{ {var} = 0.05 tooltip = {tooltip} }}")
        else:
            dm.append(f"\t\t\tadd_to_variable = {{ {var} = 0.05 }}")
    dm += ["\t\t}", ""]

    dm += [
        "",
        _RULE,
        "# LOCALISATION — paste into "
        f"localisation/{loc_target.dirname()}/{loc_target.filename('TAG')}",
        "# File must be UTF-8-BOM encoded",
        _RULE,
        "",
        loc_line(mid, name),
        loc_line(f"{mid}_desc", desc),
        ' modifies_dynamic_modifier_tt: "Modifies $MODIFIER$"',
        ' adds_dynamic_modifier_tt: "Adds $MODIFIER$ which grants:"  # for activation focuses',  # noqa: E501
    ]
    if mod_entries:
        dm.append("")
        dm.append(" # Tooltip keys for each modifier stat:")
        for modifier, _var, tooltip in mod_entries:
            if tooltip:
                dm.append(f' {tooltip}: "PLACEHOLDER — describe the {modifier} change"')

    return "\n".join(dm)


def build_national_spirit_output(
    *,
    mod_id,
    name_key="",
    picture="",
    id_lines="",
    slot="country",
    cost="",
    removal_cost="",
    loc_name="",
    loc_desc="",
    ai_factor="",
    ai_key="",
    allowed="",
    available="",
    cancel="",
    visible="",
    on_add="",
    on_remove="",
    rule="",
    extra_modifiers="",
    modifiers=None,
    loc_language="english",
):
    """Render the national-spirit (idea) wizard preview output.

    The data shape is what the wizard's form widgets build: scalar IDs
    via StringVar, multi-line blocks via Text widgets. Tests build the
    same dict shape directly. ``ai_key`` says how the script gives the AI
    value: ``factor`` when blank, or ``base``. ``id_lines`` names the lines
    that the script has even when they give the spirit's own ID, which the
    game takes without them: ``name``, ``picture`` (when blank) or ``none``.
    """
    sid = (mod_id or "").strip() or "TAG_my_spirit"
    namekey = (name_key or "").strip() or sid
    # The game puts "GFX_idea_" in front of an idea's picture itself.
    pic = (picture or "").strip().removeprefix("GFX_idea_") or sid
    slot = (slot or "").strip() or "country"
    cost = (cost or "").strip()
    removal = (removal_cost or "").strip()
    loc_n = (loc_name or "").strip()
    loc_d = (loc_desc or "").strip()
    ai_f = (ai_factor or "").strip()
    loc_target = LocTarget(loc_language)

    def _block(name, body):
        return [f"\t\t\t{name} = {{", _indent_lines(body, 4), "\t\t\t}"]

    out = []
    out.append(_RULE)
    out.append(f"# FILE: common/ideas/{sid}.txt")
    out.append(_RULE)
    out.append("")
    out.append("ideas = {")
    out.append(f"\t{slot} = {{")
    out.append(f"\t\t{sid} = {{")
    out += [
        f"\t\t\t{line} = {value}"
        for line, value in (("name", namekey), ("picture", pic))
        if value != sid or line in (id_lines or "picture")
    ]
    if slot == "country":
        out.append("\t\t\tallowed_civil_war = { always = yes }")
    if cost:
        out.append(f"\t\t\tcost = {cost}")
    if removal:
        out.append(f"\t\t\tremoval_cost = {removal}")
    if allowed:
        out += _block("allowed", allowed)
    if available:
        out += _block("available", available)
    if visible:
        out += _block("visible", visible)
    if cancel:
        out += _block("cancel", cancel)
    if on_add:
        out += _block("on_add", on_add)
    if on_remove:
        out += _block("on_remove", on_remove)
    if rule:
        out += _block("rule", rule)

    # Collect modifiers: explicit list first, then any `extra_modifiers`
    # Text-widget content that parses to key=value lines.
    all_mods = list(modifiers) if modifiers else []
    if extra_modifiers:
        for line in extra_modifiers.splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                parts = line.split("=", 1)
                all_mods.append({"key": parts[0].strip(), "value": parts[1].strip()})
    if all_mods:
        valid_mods = []
        for m in all_mods:
            if not isinstance(m, dict):
                continue
            k = m.get("key")
            v = m.get("value")
            if not isinstance(k, str) or not k.strip():
                continue
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            valid_mods.append((k.strip(), str(v).strip()))
        if valid_mods:
            out.append("\t\t\tmodifier = {")
            for k, v in valid_mods:
                out.append(f"\t\t\t\t{k} = {v}")
            out.append("\t\t\t}")

    if ai_f:
        out.append(f"\t\t\tai_will_do = {{ {ai_key or 'factor'} = {ai_f} }}")

    out.append("\t\t}")
    out.append("\t}")
    out.append("}")
    out.append("")
    out.append(_RULE)
    out.append(
        "# LOCALISATION  "
        f"localisation/{loc_target.dirname()}/{loc_target.filename(sid)}"
    )
    out.append(_RULE)
    out.append("")
    out += [loc_line(*text) for text in name_and_desc(namekey, loc_n, loc_d)]
    return "\n".join(out)


def _decs_for_uid(decs, uid):
    """Return the decisions whose cat_uid matches uid (wizard's `_decs_for`)."""
    return [d for d in decs if d["cat_uid"] == uid]


def generate_decision_scripted_loc(cats, decs):
    """Render the scripted_localisation defined_text blocks.

    `cats` and `decs` are the wizard's data dicts; each decision carries a
    `cat_uid` field linking it to a category.
    """
    out = [
        "# ================================================================",
        "# FILE: common/scripted_localisation/TAG_scripted_loc.txt",
        "# ================================================================",
        "# These defined_text blocks let you reference decision/category names",
        "# dynamically in localisation via [GetVariableName]",
        "# ================================================================\n",
    ]
    for cat in cats:
        cid = cat["cat_id"].strip()
        if not cid:
            continue
        out.append("defined_text = {")
        out.append(f"\tname = GET_{cid}_name")
        out.append("\ttext = {")
        out.append(f"\t\tlocalization_key = {cid}")
        out.append("\t}")
        out.append("}\n")
        if cat.get("loc_desc", "").strip():
            out.append("defined_text = {")
            out.append(f"\tname = GET_{cid}_desc")
            out.append("\ttext = {")
            out.append(f"\t\tlocalization_key = {cid}_desc")
            out.append("\t}")
            out.append("}\n")
        for dec in _decs_for_uid(decs, cat["uid"]):
            did = dec["dec_id"].strip()
            if not did:
                continue
            out.append("defined_text = {")
            out.append(f"\tname = GET_{did}_name")
            out.append("\ttext = {")
            out.append(f"\t\tlocalization_key = {did}")
            out.append("\t}")
            out.append("}\n")
            if dec.get("loc_desc", "").strip():
                out.append("defined_text = {")
                out.append(f"\tname = GET_{did}_desc")
                out.append("\ttext = {")
                out.append(f"\t\tlocalization_key = {did}_desc")
                out.append("\t}")
                out.append("}\n")
    return "\n".join(out)


def _value_lines(record, fields, tabs):
    """``key = value`` for each ``{key: field}`` whose field isn't blank."""
    values = {key: _strip_val(record.get(field)) for key, field in fields.items()}
    return [f"{tabs}{key} = {value}" for key, value in values.items() if value]


def render_category_fields(cat):
    """Render one decision category block from its record's fields."""
    T1 = "\t"
    T2 = "\t\t"
    out = []
    out.append(f"{cat['cat_id']} = {{")
    if _strip_val(cat["allowed"]):
        allowed_ind = _indent_lines(_strip_val(cat["allowed"]), 2)
        out.append(f"{T1}allowed = {{\n{allowed_ind}\n{T1}}}")
    if _strip_val(cat["visible"]):
        vis_ind = _indent_lines(_strip_val(cat["visible"]), 2)
        out.append(f"{T1}visible = {{\n{vis_ind}\n{T1}}}")
    out += _image_lines(cat, "icon", T1) + _image_lines(cat, "picture", T1)
    if _strip_val(cat["priority"]) not in ("", "1"):
        out.append(f"{T1}priority = {_strip_val(cat['priority'])}")
    if cat.get("visible_when_empty"):
        out.append(f"{T1}visible_when_empty = yes")
    if _strip_val(cat.get("scripted_gui", "")):
        out.append(f"{T1}scripted_gui = {_strip_val(cat['scripted_gui'])}")
    if _strip_val(cat.get("highlight_states", "")):
        hs = _strip_val(cat["highlight_states"])
        if not _HIGHLIGHT_BLOCK.match(hs):
            out.append(f"{T1}highlight_states = {{\n{_indent_lines(hs, 2)}\n{T1}}}")
        else:
            out.append(_indent_lines(hs, 1))
    if cat["on_map_area"]:
        out.append(f"{T1}on_map_area = {{")
        fields = {"state": "map_state", "name": "map_name", "zoom": "map_zoom"}
        out += _value_lines(cat, fields, T2)
        if _strip_val(cat.get("map_trigger", "")):
            trig_ind = _indent_lines(_strip_val(cat["map_trigger"]), 3)
            out.append(f"{T2}target_root_trigger = {{\n{trig_ind}\n{T2}}}")
        out.append(f"{T1}}}")
    out.extend(render_decision_extras(cat.get("_extras", []), indent=1))
    out.append("}")
    return "\n".join(out)


def generate_category_block(cat):
    """One category definition; an imported one keeps the script it was read from."""
    return keep_source(cat.get("_source"), render_category_fields(cat))


def decision_scripts(cats, decs):
    """Each category and decision as its ID and script, in the order of the list."""
    for cat in cats:
        yield cat["cat_id"], generate_category_block(cat)
        for dec in _decs_for_uid(decs, cat["uid"]):
            yield dec["dec_id"], generate_decision_block(
                dec, targeted=dec.get("targeted"), cost_type=dec.get("cost_type")
            )


def generate_decision_categories_file(cats, decs):
    """Render the common/decisions/categories/...txt file."""
    out = [
        "# ================================================================",
        "# FILE: common/decisions/categories/TAG_categories.txt",
        "# ================================================================\n",
    ]
    for cat in cats:
        out.append(generate_category_block(cat))
        out.append("")
    return "\n".join(out)


def generate_decisions_script(cats, decs):
    """Render each decision in its category, with its targeting and cost modes."""
    out = []
    for cat in cats:
        cat_decs = _decs_for_uid(decs, cat["uid"])
        if not cat_decs:
            continue
        out.append(f"{cat['cat_id']} = {{")
        for dec in cat_decs:
            out.append(
                "\n"
                + generate_decision_block(
                    dec, targeted=dec.get("targeted"), cost_type=dec.get("cost_type")
                )
            )
        out.append("}\n")
    return "\n".join(out)


def generate_decisions_file(cats, decs):
    """Render the common/decisions/...txt file."""
    header = [
        "# ================================================================",
        "# FILE: common/decisions/TAG_decisions.txt",
        "# ================================================================\n",
    ]
    return "\n".join([*header, generate_decisions_script(cats, decs)])


def name_and_desc(record_id, name, desc):
    """The localisation keys of a record, each with its text, which can be blank."""
    record_id = record_id.strip()
    return [(record_id, name), (f"{record_id}_desc", desc)] if record_id else []


def decision_texts(cats, decs):
    """Each category and decision with its texts, in the order of a decisions file."""
    for cat in cats:
        records = [(cat["cat_id"], cat)]
        records += [(dec["dec_id"], dec) for dec in _decs_for_uid(decs, cat["uid"])]
        for record_id, record in records:
            desc = record.get("loc_desc", "")
            yield record, name_and_desc(record_id, record["loc_name"], desc)


def generate_decision_loc_yml(cats, decs, *, loc_language="english"):
    """Render a localisation YML block for the decision wizard."""
    lines = [LocTarget(loc_language).header()]
    for _record, texts in decision_texts(cats, decs):
        # Blank lines at the start of a text make room for a picture.
        lines += [loc_line(key, text) for key, text in texts if text.strip()]
    return "\n".join(lines) + "\n"


def build_income_blocks(idea_id, variable_name, amount, tooltip_key, formula_type):
    """Return the rate injection, scripted localization and tooltip token."""
    base = {"gdp_pct": "gdp_total", "population": "population_total"}.get(formula_type)
    rate = f"\t\tset_variable = {{ {variable_name} = {base or amount} }}\n"
    if base:
        rate += f"\t\tmultiply_variable = {{ {variable_name} = {amount} }}\n"
    injection = (
        "\n\tif = {\n"
        f"\t\tlimit = {{ has_idea = {idea_id} }}\n"
        f"{rate}"
        f"\t\tadd_to_variable = {{ additional_income_rate = {variable_name} }}\n"
        "\t}"
    )
    name = f"additional_income_summary_{idea_id}"
    defined = (
        "\ndefined_text = {\n"
        f"\tname = {name}\n"
        "\ttext = {\n"
        f"\t\ttrigger = {{ has_idea = {idea_id} }}\n"
        f'\t\tlocalization_key = "{tooltip_key}"\n'
        "\t}\n}\n"
    )
    return injection, defined, f"[{name}]"


def income_tooltip(state):
    """The text of an income in the tooltip: the user's, or else the usual one."""
    text = state["tooltip_text"].replace("\\n", "\n").strip()
    if not text:
        text = f"$$[?{state['variable_name']}|+3] from §Y${state['idea_id']}$§!"
    # The next income of the tooltip follows without a line break of its own.
    return text + "\n"


def build_income_output(state):
    """Preview the snippets to insert, not replacements for whole mod files."""
    rate, defined, token = build_income_blocks(
        state["idea_id"],
        state["variable_name"],
        state["amount"],
        state["tooltip_key"],
        state["formula_type"],
    )
    output = (
        f"# 00_money_system.txt: calculate_additional_income_rate{rate}\n\n"
        f"# money_scripted_localization.txt{defined}\n"
        f"# ADDITIONAL_INCOME_REVENUES_TOOLTIP\n{token}\n"
        f"{loc_line(state['tooltip_key'], income_tooltip(state))}\n"
    )
    if state["mode"] == "also_spirit":
        output += "\n# common/ideas\n" + income_spirit_from_state(state)
    return output


def income_spirit_from_state(state):
    return build_income_spirit_snippet(
        idea_id=state["idea_id"],
        country_tag=state["country_tag"],
        tooltip_key=state["tooltip_key"],
        spirit_name=state["spirit_name"],
        spirit_desc=state["spirit_desc"],
    )


def build_income_spirit_snippet(
    *,
    idea_id,
    country_tag,
    tooltip_key,
    spirit_name="",
    spirit_desc="",
):
    """Render the additional-income wizard's "also create a spirit" snippet.

    Returns the raw text to paste into an ideas file, plus a localisation
    hint comment. The wizard clipboard-copies exactly this string.
    """
    return (
        f"\t{idea_id} = {{\n"
        f"\t\tname = {idea_id}\n"
        f"\t\tallowed_civil_war = {{ always = yes }}\n"
        f"\t\tpicture = {idea_id}\n"
        f"\t\tcancel = {{\n"
        f"\t\t\tNOT = {{ original_tag = {country_tag} }}\n"
        f"\t\t}}\n"
        f"\t\tmodifier = {{\n"
        f"\t\t\tcustom_modifier_tooltip = {tooltip_key}\n"
        f"\t\t}}\n"
        f"\t}}\n"
        f"\n"
        f"\t# Localisation needed:\n"
        f"\t# {idea_id}: {json.dumps(spirit_name, ensure_ascii=False)}\n"
        f"\t# {idea_id}_desc: {json.dumps(spirit_desc, ensure_ascii=False)}"
    )
