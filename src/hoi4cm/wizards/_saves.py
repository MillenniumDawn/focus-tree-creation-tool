"""Wizard writes to mod files, with no Tk.

Each wizard's dialog collects its form state and resolves the target paths,
then hands plain values to one function here. Existing files keep their bytes:
content is appended, or one block is replaced, in the file's own encoding and
newline style.
"""

import os
import re
from typing import Any

from hoi4cm.core import (
    add_error,
    append_scripted_loc,
    convert_newlines,
    get_logger,
    newline_style,
    read_existing_file,
    read_file_with_encoding,
    sanitize_component,
)
from hoi4cm.mod import (
    append_sprite_types,
    notifying_workspace_files,
    resolve_mod_texture_path,
)
from hoi4cm.script.events import EventIndex, event_definition_ids, event_tokens
from hoi4cm.script.merge import merge_versions
from hoi4cm.script.syntax import match_brace, unmatched_brace
from hoi4cm.wizards._generators import (
    build_event_scripted_loc_blocks,
    event_namespaces,
    event_texts,
    name_and_desc,
    render_dyn_mod_block,
)
from hoi4cm.wizards._loaded import (
    apply_source,
    existing_mod_file,
    find_definition,
    is_in_mod,
    known_texts,
    make_source,
    read_source,
    source_file,
    update_definition,
)
from hoi4cm.wizards._texts import TextChanges, save_texts, saved_texts, shown_path

_READ_MISSING = "missing"
_READ_FAILED = "read-failed"
_READ_CONTENT = "content"

# Any other character would end the ID in the script.
_ID = re.compile(r'[^\s{}="#<>]+')


def check_records(records):
    """Refuse to write records that would break their file for the game.

    ``records`` are pairs of an ID and the script for it. The error names each record
    with an unmatched brace or quote, or with an ID the game can't read.
    """
    problems: dict[str, str] = {}
    for record_id, script in records:
        record_id = record_id.strip()
        if not record_id:
            problem = "An entry has no ID. Give it one, or delete it."
        elif not _ID.fullmatch(record_id):
            problem = f'{record_id}: an ID cannot have a space or any of {{}}="#<>.'
        elif line := unmatched_brace(script):
            problem = f"{record_id}: this line has an unmatched brace or quote:\n{line}"
        else:
            continue
        problems.setdefault(record_id, problem)
    if problems:
        raise ValueError("\n".join(problems.values()))


def _duplicate_ids(ids):
    """IDs that occur more than once, each listed once in first-repeat order."""
    seen = set()
    duplicates: dict[str, None] = {}
    for value in ids:
        if value in seen:
            duplicates[value] = None
        seen.add(value)
    return list(duplicates)


def _append_banner(encoding):
    """The appended-content banner, plain ASCII if ``encoding`` lacks box chars."""
    banner = "# ── Appended by HOI4 Content Maker ─────────────────────────────────"
    try:
        banner.encode(encoding)
    except UnicodeEncodeError:
        return "# Appended by HOI4 Content Maker"
    return banner


def _declared_namespaces(source):
    """Collect namespaces declared by top-level ``add_namespace`` lines."""
    tokens = event_tokens(source)
    declared = set()
    depth = 0
    for i, token in enumerate(tokens):
        if token == "{":
            depth += 1
        elif token == "}":
            depth -= 1
        elif (
            depth == 0
            and token == "add_namespace"
            and i + 2 < len(tokens)
            and tokens[i + 1] == "="
        ):
            value = tokens[i + 2]
            declared.add(value[1:-1] if value.startswith('"') else value)
    return declared


def _read_existing_file_with_encoding(path):
    if not os.path.exists(path):
        return _READ_MISSING, None, None
    try:
        content, encoding = read_file_with_encoding(path)
    except OSError, UnicodeDecodeError, ValueError:
        return _READ_FAILED, None, None
    if content is None or encoding is None:
        return _READ_FAILED, None, None
    return _READ_CONTENT, content, encoding


def _save_texts(
    wf, config, edits, mod_root, name, changes, saved, warnings, errs, *, heading=""
):
    """Save changed texts and report the outcome to the lists.

    Returns the keys whose text the mod kept, or None when an error stopped it.
    """
    try:
        kept = save_texts(
            wf,
            config,
            mod_root,
            name,
            changes,
            saved,
            selected=edits.edit_loc_file,
            heading=heading,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        errs.append(f"Localisation: {exc}")
        return None
    if kept:
        more = f" and {len(kept) - 10} more" if len(kept) > 10 else ""
        warnings.append(
            "The mod has other texts for these keys, so yours were not saved: "
            + ", ".join(kept[:10])
            + more
        )
    return kept


def _save_name_and_desc(
    wf,
    config,
    edits,
    mod_root,
    source,
    record_id,
    texts,
    saved,
    warnings,
    errs,
    *,
    defaults=None,
):
    """Save the ``texts`` of a spirit or dynamic modifier with this ``source``.

    Returns the texts for its new source.
    """
    known = known_texts(source, record_id, mod_root)
    changes = TextChanges(defaults=defaults or {})
    changes.add(texts, known)
    if source_file(source, record_id, mod_root) is None:
        # A new record gets both keys, so that a blank one can be filled in later.
        changes.defaults = dict(texts) | changes.defaults
    name = sanitize_component(record_id)
    kept = _save_texts(
        wf, config, edits, mod_root, name, changes, saved, warnings, errs
    )
    return known if kept is None else saved_texts(texts, known, kept)


def _update_loaded_spirit(source, sid, ideas_block, existing, ideas_path, mod_root):
    """``existing`` with a loaded spirit's edits, or None for any other spirit."""
    span = find_definition(ideas_block, sid)
    if (
        span is None
        or source_file(source, sid, mod_root) != os.path.abspath(ideas_path)
        or find_definition(existing, sid) is None
    ):
        return None
    return update_definition(source, existing, sid, ideas_block[slice(*span)])


def _add_to_slot(existing, slot, sid, ideas_block):
    """``existing`` with a new spirit from ``ideas_block`` at the end of its slot.

    Without that slot, the whole block goes to the end of the file.
    """
    span = find_definition(ideas_block, sid)
    match = re.search(rf"\b{re.escape(slot)}\s*=\s*\{{", existing)
    close = match_brace(existing, match.end() - 1) if match else len(existing)
    if span is None or close >= len(existing):
        return existing + convert_newlines(
            f"\n\n{ideas_block}\n", newline_style(existing)
        )
    spirit = "\t\t" + ideas_block[slice(*span)]
    line = existing.rfind("\n", 0, close) + 1
    if existing[line:close].strip():  # the brace is not on a line of its own
        added, position = f"\n{spirit}\n\t", close
    else:
        added, position = f"\n{spirit}\n", line
    added = convert_newlines(added, newline_style(existing))
    return existing[:position] + added + existing[position:]


def _spirit_scripted_loc(sid, texts):
    """The defined_text blocks that name a spirit and its description, if any."""
    (name_key, _name), (desc_key, desc) = texts
    keys = {f"GET_{sid}_name": name_key, f"GET_{sid}_desc": desc and desc_key}
    return [
        {"name": name, "texts": [], "default": key} for name, key in keys.items() if key
    ]


def save_spirit(
    index,
    config,
    edits,
    mod_root,
    ideas_path,
    *,
    sid,
    slot,
    rendered,
    loc_name,
    loc_desc,
    name_key="",
    source="",
    on_saved=lambda source: None,
    on_written=None,
):
    """Add one national spirit to the ideas and localisation files.

    ``rendered`` is the ``ideas = { ... }`` that the wizard writes for the form alone.
    The game reads the name from ``name_key``, or from the ID when that is blank.
    A spirit with a :mod:`_loaded` ``source`` is updated in its own file instead.
    ``on_saved`` gets the source of a spirit that was saved, for the next save.
    Returns ``(saved, warnings, errs)`` for ``format_save_summary``.
    """
    try:
        check_records([(sid, rendered)])
    except ValueError as exc:
        return [], [], [f"Ideas: {exc}"]
    ideas_block = apply_source(source, rendered, sid)

    saved: list[str] = []
    errs: list[str] = []
    warnings: list[str] = []
    wf = notifying_workspace_files(index, mod_root, on_written)
    file_text = None  # with the spirit in it

    # ── SAFE APPEND to ideas file ─────────────────────────────────────
    try:
        os.makedirs(os.path.dirname(ideas_path), exist_ok=True)
        selected_ideas = bool(edits.edit_ideas_file)
        file_exists = os.path.isfile(ideas_path)
        if selected_ideas and not file_exists:
            raise OSError("selected ideas file no longer exists")
        ideas_encoding: str | None = "utf-8"
        if file_exists:
            existing, ideas_encoding = read_existing_file(
                ideas_path, "ideas file could not be read"
            )
            # Check if spirit ID already defined
            updated = _update_loaded_spirit(
                source, sid, ideas_block, existing, ideas_path, mod_root
            )
            if updated is not None:
                if updated != existing:
                    wf.write_text(ideas_path, updated, encoding=ideas_encoding)
                    rel = os.path.relpath(ideas_path, mod_root)
                    saved.append(rel + "  (spirit updated)")
                file_text = updated
            elif re.search(r"\b" + re.escape(sid) + r"\s*=\s*\{", existing):
                warnings.append(
                    f"The file already has the spirit '{sid}', so yours was not saved. "
                    "Open it with Browse Existing to change it."
                )
            else:
                file_text = _add_to_slot(existing, slot, sid, ideas_block)
                wf.write_text(ideas_path, file_text, encoding=ideas_encoding)
                rel = os.path.relpath(ideas_path, mod_root)
                saved.append(rel + "  (spirit appended into existing file)")
        else:
            file_text = f"{ideas_block}\n"
            wf.write_text(ideas_path, file_text, encoding="utf-8")
            rel = os.path.relpath(ideas_path, mod_root)
            saved.append(rel + "  (new file created)")

    except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
        errs.append("Ideas: " + str(exc))

    texts = name_and_desc(name_key or sid, loc_name, loc_desc)
    known = _save_name_and_desc(
        wf, config, edits, mod_root, source, sid, texts, saved, warnings, errs
    )
    if file_text is not None:
        on_saved(make_source(ideas_path, ideas_block, sid, rendered, known))

    # ── SCRIPTED LOC ─────────────────────────────────────────────────
    if edits.edit_scripted_loc_file:
        append_scripted_loc(
            edits.edit_scripted_loc_file,
            _spirit_scripted_loc(sid, texts),
            saved,
            errs,
            mod_root,
            require_existing=True,
        )

    return saved, warnings, errs


def event_file(ev, mod_root):
    """The file of this mod an event was loaded from, or None.

    None for a new or renamed event, too. A renamed one is a new event.
    """
    source = getattr(ev, "source", None) or {}
    if not source.get("file") or source.get("id") != ev.eid:
        return None
    return existing_mod_file(source["file"], mod_root)


def _known_event_texts(ev, mod_root):
    """The texts this mod had for an event, as :meth:`TextChanges.add` takes them.

    They count when the file of the event is gone, too. It can have a new name.
    """
    source = getattr(ev, "source", None) or {}
    is_known = source.get("file") and source.get("id") == ev.eid
    return ev.known_texts if is_known and is_in_mod(source["file"], mod_root) else ()


def _edited_event(ev, current, edited):
    """The new text of a loaded event that reads ``current``, or None if unedited."""
    loaded = ev.source["text"]
    if edited == loaded:
        return None
    if current != loaded:
        # Someone else changed the event since it was loaded. Keep both edits.
        return merge_versions(current, loaded, edited) or edited
    return edited


def _update_events_in(wf, path, events, scripts):
    """Write edits of ``events`` into ``path``.

    Returns the events the file holds, and how many of them changed.
    """
    text, encoding = read_existing_file(path, "events file could not be read")
    index = EventIndex(text)
    held, edits = [], []
    for ev in events:
        span = index.find(ev.eid, ev.source["text"])
        if span is None:
            continue
        current = convert_newlines(text[slice(*span)], "\n")
        edited = _edited_event(ev, current, scripts[ev])
        held.append(ev)
        if edited is not None:
            edits.append((*span, convert_newlines(edited, newline_style(text))))
    for start, end, edited in sorted(edits, reverse=True):
        text = text[:start] + edited + text[end:]
    if edits:
        wf.write_text(path, text, encoding=encoding)
    return held, len(edits)


def _update_loaded_events(wf, mod_root, events, scripts, on_saved):
    """Write edits of loaded events into the files they came from.

    Returns the events no file holds any more and the summary lines.
    """
    files = {id(ev): event_file(ev, mod_root) for ev in events}
    done, saved = set(), []
    for path in dict.fromkeys(filter(None, files.values())):
        group = [ev for ev in events if files[id(ev)] == path]
        held, count = _update_events_in(wf, path, group, scripts)
        if count:
            rel = os.path.relpath(path, mod_root)
            saved.append(f"{rel}  ({count} event{'s' if count != 1 else ''} updated)")
        for ev in held:
            done.add(id(ev))
            on_saved(ev, path, scripts[ev])
    return [ev for ev in events if id(ev) not in done], saved


def _append_events(
    wf,
    mod_root,
    ev_file,
    events,
    scripts,
    on_saved,
    *,
    must_exist,
    saved,
    warnings,
):
    """Append events to ``ev_file``, skipping IDs it already defines."""
    os.makedirs(os.path.dirname(ev_file), exist_ok=True)
    existing_ids = set()
    declared = set()
    file_exists = os.path.isfile(ev_file)
    if must_exist and not file_exists:
        raise OSError("selected events file no longer exists")
    event_encoding: str | None = "utf-8"
    if file_exists:
        raw, event_encoding = read_existing_file(
            ev_file, "events file could not be read"
        )
        existing_ids = set(event_definition_ids(raw))
        declared = _declared_namespaces(raw)

    to_append = [ev for ev in events if ev.eid not in existing_ids]
    skipped = [ev.eid for ev in events if ev.eid in existing_ids]
    if skipped:
        warnings.append("Already in file (skipped): " + ", ".join(skipped))

    if to_append:
        lines: list[str] = []
        missing_ns = [n for n in event_namespaces(to_append) if n not in declared]
        if not file_exists:
            lines.extend(f"add_namespace = {n}" for n in missing_ns)
            lines.append("")
        else:
            lines.append("")
            lines.append(_append_banner(event_encoding))
            lines.extend(f"add_namespace = {n}" for n in missing_ns)
        for ev in to_append:
            lines += ["", scripts[ev]]

        ev_content = "\n".join(lines) + "\n"
        if file_exists:
            wf.append_text(ev_file, ev_content, encoding=event_encoding)
        else:
            wf.write_text(ev_file, ev_content, encoding=event_encoding)
        rel = os.path.relpath(ev_file, mod_root)
        for ev in to_append:
            on_saved(ev, ev_file, scripts[ev])
        saved.append(
            f"{rel}  (+{len(to_append)} event{'s' if len(to_append) != 1 else ''})"
        )
    else:
        warnings.append("No new events to append — all IDs already present in file.")


def save_events(
    index,
    config,
    edits,
    mod_root,
    ev_file,
    *,
    ns,
    events,
    render_event,
    on_saved=lambda ev, path, script: None,
    on_written=None,
):
    """Add events to the events and localisation files.

    An event loaded from the mod is updated in its own file instead. ``on_saved``
    is called with each event written or found unchanged, its file and its script.
    Returns ``(saved, warnings, errs)`` for ``format_save_summary``.
    """
    try:
        scripts = {ev: render_event(ev) for ev in events}
        check_records((ev.eid, script) for ev, script in scripts.items())
    except ValueError as exc:
        return [], [], [f"Events: {exc}"]
    duplicates = _duplicate_ids(ev.eid for ev in events)
    if duplicates:
        return [], [], ["Events: duplicate IDs in this batch: " + ", ".join(duplicates)]

    saved: list[str] = []
    errs: list[str] = []
    warnings: list[str] = []

    wf = notifying_workspace_files(index, mod_root, on_written)

    # Before the script is saved, which ties a new event to its file.
    known = {id(ev): _known_event_texts(ev, mod_root) for ev in events}

    # ── EVENTS: safe append — never touch existing content ────────────
    new_events: list[Any] = []
    try:
        new_events, updated = _update_loaded_events(
            wf, mod_root, events, scripts, on_saved
        )
        saved.extend(updated)
        if new_events:
            _append_events(
                wf,
                mod_root,
                ev_file,
                new_events,
                scripts,
                on_saved,
                must_exist=bool(edits.edit_events_file),
                saved=saved,
                warnings=warnings,
            )
    except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
        errs.append("Events file: " + str(exc))

    # ── LOCALISATION ─────────────────────────────────────────────────
    texts = [(ev, event_texts(ev), known[id(ev)]) for ev in events]
    changes = TextChanges()
    for ev, now, known in texts:
        changes.add(now, known)
        if ev in new_events:
            # Its texts can be gone from the mod, too.
            filled = {key: text for key, text in now if text.strip() and text != key}
            changes.defaults = filled | changes.defaults
    kept = _save_texts(
        wf,
        config,
        edits,
        mod_root,
        ns,
        changes,
        saved,
        warnings,
        errs,
        heading=f"##########Events - {ns}##########",
    )
    for ev, now, known in texts:
        ev.known_texts = known if kept is None else saved_texts(now, known, kept)

    # ── SCRIPTED LOC ─────────────────────────────────────────────────
    if edits.edit_scripted_loc_file:
        _save_event_scripted_loc(
            edits.edit_scripted_loc_file, events, saved, errs, mod_root
        )

    return saved, warnings, errs


def _save_event_scripted_loc(path, events, saved, errs, mod_root):
    try:
        blocks = build_event_scripted_loc_blocks(events)
    except ValueError as exc:
        errs.append(f"Scripted Loc: {exc}")
        return
    append_scripted_loc(path, blocks, saved, errs, mod_root, require_existing=True)


def _replace_or_append_block(src, block_id, new_block):
    """Replace the top-level ``block_id = { ... }`` in ``src``, or append it."""
    pattern = re.compile(r"^[ \t]*" + re.escape(block_id) + r"\s*=\s*\{", re.MULTILINE)
    m = pattern.search(src)
    style = newline_style(src)
    generated = convert_newlines(new_block, style)
    if not m:
        # Not found — append without rewriting existing bytes.
        return (
            src + convert_newlines("\n\n" + new_block + "\n", style),
            "appended",
        )
    i = match_brace(src, m.end() - 1)
    if i < len(src):
        replaced = src[: m.start()] + generated + src[i + 1 :]
        return replaced, "updated"
    return (
        src + convert_newlines("\n\n" + new_block + "\n", style),
        "appended",
    )


def _focus_snippet(mid, mod_entries):
    """Script to paste into focuses that add a dynamic modifier or change it."""
    snippet = [
        "# ============================================================",
        f"# Focus snippet for: {mid}",
        "# ============================================================",
        "",
        "# ── ACTIVATION focus (first time adding this modifier) ────────",
        "# Use adds_dynamic_modifier_tt when the block contains add_dynamic_modifier",
        f"\t\t\tadd_dynamic_modifier = {{ modifier = {mid} }}",
        "\t\t\tcustom_effect_tooltip = {",
        "\t\t\t\tlocalization_key = adds_dynamic_modifier_tt",
        f"\t\t\t\tMODIFIER = {mid}",
        "\t\t\t}",
        "",
        "# ── MODIFICATION focus (changing variables only, no add_dynamic_modifier) ─",
        "# Use modifies_dynamic_modifier_tt when only variables are changed",
        "\t\t\tcustom_effect_tooltip = {",
        "\t\t\t\tlocalization_key = modifies_dynamic_modifier_tt",
        f"\t\t\t\tMODIFIER = {mid}",
        "\t\t\t}",
    ]
    for _modifier, var, tooltip in mod_entries:
        tt = f" tooltip = {tooltip}" if tooltip else ""
        snippet.append(f"\t\t\tadd_to_variable = {{ {var} = 0.05{tt} }}")
    return "\n".join(snippet) + "\n"


def _idea_icon_file(catalog, mod_root):
    """The file of the mod that a new idea icon goes into, relative to the mod.

    That is the one with most of the mod's idea icons. It is never
    ``interface/ideas.gfx``: the base game has a file with that path, and one in a
    mod replaces it with all of its icons. ``*_ideas.gfx`` isn't safe for a new file
    either, since the base game has a ``pol_ideas.gfx``.
    """
    base_game_file = os.path.join("interface", "ideas.gfx")
    for path in catalog.declaring_files("GFX_idea_"):
        rel = os.path.relpath(path, mod_root)
        if rel.lower() != base_game_file:
            return rel
    folder = sanitize_component(os.path.basename(os.path.abspath(mod_root)), "mod")
    return os.path.join("interface", f"{folder}_idea_icons.gfx")


def _icon_to_declare(index, mod_root, icon, source, is_new_icon):
    """The ``.gfx`` file and the picture for ``icon``, or None if it needs neither."""
    loaded_block = (read_source(source) or {}).get("rendered", "")
    if (
        not icon
        or index.graphics_catalog.declares(icon)
        or f"\ticon = {icon}\n" in loaded_block
    ):
        return None
    gfx_rel = _idea_icon_file(index.graphics_catalog, mod_root)
    picture = resolve_mod_texture_path(mod_root, index.idea_sprites.get(icon))
    if picture:
        return gfx_rel, picture
    name = icon.replace("GFX_idea_", "").replace("GFX_", "")
    picture = f"gfx/interface/ideas/{name}.dds"
    return (gfx_rel, picture) if is_new_icon(icon, gfx_rel, picture) else None


def save_dyn_mod(
    index,
    config,
    edits,
    mod_root,
    *,
    mid,
    icon,
    name,
    desc,
    scope,
    enable,
    mod_entries,
    const_lines,
    source="",
    on_saved=lambda source: None,
    on_written=None,
    is_new_icon=lambda icon, file, picture: True,
):
    """Write one dynamic modifier, its localisation, focus snippet and icon sprite.

    ``source`` is the :mod:`_loaded` source of a modifier loaded from the mod, and
    ``on_saved`` gets the source of one that was saved, for the next save.
    ``mod_entries`` is ``(modifier, variable, tooltip)`` triples. ``is_new_icon``
    says whether an icon that the mod has neither as a sprite nor as a picture is a
    new one. The other kind belongs to the base game and is not declared. Returns
    ``(results, errors)``; each result is ``(relative path, action, note)``.
    """
    dm_rendered = render_dyn_mod_block(
        mid=mid,
        scope=scope,
        icon=icon,
        enable=enable,
        mod_entries=mod_entries,
        const_lines=const_lines,
    )
    try:
        check_records([(mid, dm_rendered)])
    except ValueError as exc:
        return [], [str(exc)]

    results = []  # (rel_path, action, note)
    errors = []
    workspace_files = notifying_workspace_files(index, mod_root, on_written)

    def full(rel):
        return os.path.join(mod_root, rel)

    def record_read_error(rel):
        message = f"Could not read existing file: {rel}"
        add_error(message)
        errors.append(message)

    def write(rel, content, encoding="utf-8"):
        p = full(rel)
        try:
            workspace_files.write_text(p, content, encoding=encoding)
            return True
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            errors.append(f"{rel}: {exc}")
            return False

    # FILE 1 — common/dynamic_modifiers/  (one file per modifier)
    # Strategy: a loaded modifier goes back to the file it came from.
    #           Otherwise, if file exists, replace the block for `mid`;
    #           if not, create it fresh.
    file_name = sanitize_component(mid)
    dm_rel = os.path.join("common", "dynamic_modifiers", f"{file_name}.txt")
    dm_loaded = source_file(source, mid, mod_root)
    if dm_loaded:
        dm_rel = os.path.relpath(dm_loaded, mod_root)
    dm_state, dm_existing, dm_encoding = _read_existing_file_with_encoding(full(dm_rel))
    dm_encoding = dm_encoding or "utf-8"

    dm_new_block = apply_source(source, dm_rendered, mid)
    dm_is_saved = False
    icon_gfx = (icon if icon.startswith("GFX_") else f"GFX_idea_{icon}") if icon else ""

    if dm_state == _READ_FAILED:
        record_read_error(dm_rel)
    else:
        if dm_state == _READ_MISSING:
            dm_final = dm_new_block + "\n"
            action = "created"
        elif dm_loaded and find_definition(dm_existing or "", mid):
            dm_final = update_definition(source, dm_existing or "", mid, dm_new_block)
            action = "updated" if dm_final != dm_existing else "unchanged"
        else:
            # Replace existing block for `mid` if present, else append
            dm_final, action = _replace_or_append_block(
                dm_existing or "", mid, dm_new_block
            )

        if action == "unchanged" or write(dm_rel, dm_final, dm_encoding):
            results.append((dm_rel, action, f"{len(mod_entries)} variable modifiers"))
            dm_is_saved = True

    # FILE 2 — localisation
    # Strategy: a tooltip gets a text only where the mod has none.
    tooltips = {"modifies_dynamic_modifier_tt": "Modifies $MODIFIER$"}
    for modifier, _var, tooltip in mod_entries:
        if tooltip:
            tooltips.setdefault(tooltip, modifier.replace("_", " ").title())
    loc_files: list[str] = []
    texts = _save_name_and_desc(
        workspace_files,
        config,
        edits,
        mod_root,
        source,
        mid,
        name_and_desc(mid, name, desc),
        loc_files,
        errors,
        errors,
        defaults=tooltips,
    )
    results.extend((line, "texts", "") for line in loc_files)
    if dm_is_saved:
        on_saved(make_source(full(dm_rel), dm_new_block, mid, dm_rendered, texts))

    # FILE 3 — focus snippet (always overwrite — it's a helper)
    snip_rel = os.path.join("_focus_snippets", f"{file_name}_focus_snippet.txt")
    if write(snip_rel, _focus_snippet(mid, mod_entries)):
        results.append((snip_rel, "created", "paste into your focus file"))

    # FILE 4 — the sprite of an icon that the mod doesn't have yet
    new_icon = _icon_to_declare(index, mod_root, icon_gfx, source, is_new_icon)
    if new_icon:
        gfx_rel, texture = new_icon
        gfx_state, gfx_existing, gfx_encoding = _read_existing_file_with_encoding(
            full(gfx_rel)
        )
        if gfx_state == _READ_FAILED:
            record_read_error(gfx_rel)
        else:
            gfx_source = None if gfx_state == _READ_MISSING else gfx_existing
            gfx_final, added_count = append_sprite_types(
                gfx_source,
                [(icon_gfx, texture)],
            )
            if added_count:
                gfx_action = (
                    "created" if gfx_state == _READ_MISSING else "appended sprite"
                )
                if write(gfx_rel, gfx_final, gfx_encoding or "utf-8"):
                    results.append(
                        (
                            gfx_rel,
                            gfx_action,
                            f"icon: {icon_gfx} → {texture}",
                        )
                    )
            else:
                results.append((gfx_rel, "skipped (icon already defined)", ""))

    return results, errors


def _rewrite_script(wf, mod_root, path, render, on_saved, saved, errs):
    """Write one rendered script file, reporting the outcome to the lists."""
    name = os.path.basename(path)
    try:
        existing, encoding = "", "utf-8"
        if os.path.isfile(path):
            existing, encoding = read_existing_file(path, f"{name} could not be read")
        text = convert_newlines(render(), newline_style(existing))
        if text != existing:
            wf.write_text(path, text, encoding=encoding)
            saved.append(shown_path(path, mod_root))
        on_saved(path)
    except (OSError, ValueError) as e:
        errs.append(str(e))
        get_logger("decision").error("save of %s failed: %s", name, e, exc_info=True)


def save_decisions(
    index,
    config,
    edits,
    mod_root,
    *,
    ns,
    records,
    scripts,
    texts,
    sloc_blocks,
    on_saved=lambda path: None,
    on_texts_saved=lambda kept: None,
    on_written=None,
):
    """Write the decisions and categories files and the changed ``texts``.

    ``records`` are the pairs that :func:`check_records` takes. ``scripts`` maps the
    path of each file to its renderer, which runs just before the file is written. A
    file that exists keeps its encoding and newline style, and one that stays as it was
    is not written. ``on_saved`` is called with the path of each file that now holds
    what was rendered, and ``on_texts_saved`` with the keys whose text the mod kept.
    Returns ``(saved, warnings, errs)`` for ``format_save_summary``.
    """
    try:
        check_records(records)
    except ValueError as exc:
        return [], [], [f"Decisions: {exc}"]

    saved: list[str] = []
    warnings: list[str] = []
    errs: list[str] = []
    wf = notifying_workspace_files(index, mod_root, on_written)
    for path, render in scripts.items():
        _rewrite_script(wf, mod_root, path, render, on_saved, saved, errs)
    kept = _save_texts(
        wf, config, edits, mod_root, f"{ns}_decisions", texts, saved, warnings, errs
    )
    if kept is not None:
        on_texts_saved(kept)
    # ── SCRIPTED LOC ─────────────────────────────────────────────────
    if edits.edit_scripted_loc_file:
        append_scripted_loc(
            edits.edit_scripted_loc_file,
            sloc_blocks,
            saved,
            errs,
            mod_root,
            require_existing=True,
        )

    return saved, warnings, errs
