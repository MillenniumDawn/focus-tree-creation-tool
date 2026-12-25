"""Wizard writes to mod files, with no Tk.

Each wizard's dialog collects its form state and resolves the target paths,
then hands plain values to one function here. Existing files keep their bytes:
content is appended, or one block is replaced, in the file's own encoding and
newline style.
"""

import json
import os
import re

from hoi4cm.core import (
    add_error,
    append_scripted_loc,
    convert_newlines,
    get_logger,
    newline_style,
    parse_loc_values,
    read_file_with_encoding,
)
from hoi4cm.core.paths import separate_line_append
from hoi4cm.focus_tree.loc import LOC_VALUE_RE
from hoi4cm.mod import (
    append_sprite_types,
    find_loc_files,
    notifying_workspace_files,
    resolve_mod_texture_path,
)
from hoi4cm.script.events import EventIndex, event_definition_ids, event_tokens
from hoi4cm.script.loc_lines import loc_key, loc_keys
from hoi4cm.script.syntax import match_brace
from hoi4cm.wizards._generators import (
    build_event_scripted_loc_blocks,
    event_namespaces,
    generate_event_loc_yml,
    keep_source,
    render_dyn_mod_block,
)
from hoi4cm.wizards._loaded import (
    apply_source,
    find_definition,
    read_source,
    source_file,
    update_definition,
)

_READ_MISSING = "missing"
_READ_FAILED = "read-failed"
_READ_CONTENT = "content"


def _duplicate_ids(ids):
    """IDs that occur more than once, each listed once in first-repeat order."""
    seen = set()
    duplicates = {}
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


def _spirit_scripted_loc(sid, loc_desc):
    """The defined_text blocks that name a spirit and its description."""
    keys = {f"GET_{sid}_name": sid, f"GET_{sid}_desc": loc_desc and f"{sid}_desc"}
    return [
        {"name": name, "texts": [], "default": key}
        for name, key in keys.items()
        if sid and key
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
    ideas_block,
    loc_name,
    loc_desc,
    source="",
    on_written=None,
):
    """Add one national spirit to the ideas and localisation files.

    Returns ``(saved, warnings, errs)`` for ``format_save_summary``.
    """
    saved = []
    errs = []
    warnings = []
    wf = notifying_workspace_files(index, mod_root, on_written)

    # ── SAFE APPEND to ideas file ─────────────────────────────────────
    try:
        os.makedirs(os.path.dirname(ideas_path), exist_ok=True)
        selected_ideas = bool(edits.edit_ideas_file)
        file_exists = os.path.isfile(ideas_path)
        if selected_ideas and not file_exists:
            raise OSError("selected ideas file no longer exists")
        ideas_encoding = "utf-8"
        if file_exists:
            existing, ideas_encoding = read_file_with_encoding(ideas_path)
            if existing is None or ideas_encoding is None:
                raise OSError("ideas file could not be read")
            # Check if spirit ID already defined
            updated = _update_loaded_spirit(
                source, sid, ideas_block, existing, ideas_path, mod_root
            )
            if updated is not None:
                if updated != existing:
                    wf.write_text(ideas_path, updated, encoding=ideas_encoding)
                    rel = os.path.relpath(ideas_path, mod_root)
                    saved.append(rel + "  (spirit updated)")
            elif re.search(r"\b" + re.escape(sid) + r"\s*=\s*\{", existing):
                warnings.append(
                    f"Spirit '{sid}' already exists in file — skipped "
                    "(edit the file manually to update it)."
                )
            else:
                # Extract the spirit's own block from ideas_block
                # ideas_block = "ideas { <slot> { <sid> = { ... } } }"
                m_spirit = re.search(r"\b" + re.escape(sid) + r"\s*=\s*\{", ideas_block)
                if m_spirit:
                    spirit_start = m_spirit.start()
                    brace_start = ideas_block.index("{", spirit_start)
                    close_pos = match_brace(ideas_block, brace_start)
                    spirit_end = (
                        close_pos + 1 if close_pos < len(ideas_block) else brace_start
                    )
                    spirit_block = "\t\t" + ideas_block[
                        spirit_start:spirit_end
                    ].replace("\n", "\n\t\t")
                else:
                    spirit_block = None

                if spirit_block:
                    # Find the slot section (e.g. "country = {") and insert
                    # before its closing }
                    slot_pat = re.compile(r"\b" + re.escape(slot) + r"\s*=\s*\{")
                    sm = slot_pat.search(existing)
                    if sm:
                        si2 = existing.index("{", sm.start())
                        close_pos = match_brace(existing, si2)
                        if close_pos >= len(existing):
                            close_pos = si2
                        inserted = convert_newlines(
                            "\n\n" + spirit_block + "\n\t",
                            newline_style(existing),
                        )
                        new_existing = (
                            existing[:close_pos] + inserted + existing[close_pos:]
                        )
                    else:
                        # Slot section not found — append full block at end
                        inserted = convert_newlines(
                            "\n\n" + ideas_block + "\n",
                            newline_style(existing),
                        )
                        new_existing = existing + inserted
                else:
                    inserted = convert_newlines(
                        "\n\n" + ideas_block + "\n", newline_style(existing)
                    )
                    new_existing = existing + inserted

                wf.write_text(ideas_path, new_existing, encoding=ideas_encoding)
                rel = os.path.relpath(ideas_path, mod_root)
                saved.append(rel + "  (spirit appended into existing file)")
        else:
            # New file — write as-is
            wf.write_text(ideas_path, ideas_block, encoding="utf-8")
            rel = os.path.relpath(ideas_path, mod_root)
            saved.append(rel + "  (new file created)")

    except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
        errs.append("Ideas: " + str(exc))

    # ── SAFE APPEND to localisation ───────────────────────────────────
    selected_loc = bool(edits.edit_loc_file)
    if selected_loc:
        loc_path = edits.edit_loc_file
    else:
        loc_target = config.loc_target
        loc_path = os.path.join(
            mod_root,
            "localisation",
            loc_target.dirname(),
            loc_target.filename(sid),
        )
    try:
        os.makedirs(os.path.dirname(loc_path), exist_ok=True)
        new_entries = {sid: loc_name, f"{sid}_desc": loc_desc}
        is_loaded = source_file(source, sid, mod_root)
        new_lines, changed = _save_edited_texts(
            wf,
            mod_root,
            config,
            _loc_entries(new_entries, loaded=is_loaded),
            new_entries if is_loaded else (),
        )
        saved.extend(_text_notes(changed, mod_root))
        existing_keys = set()
        loc_encoding = "utf-8-sig"
        loc_text = ""
        loc_exists = os.path.isfile(loc_path)
        if selected_loc and not loc_exists:
            raise OSError("selected localisation file no longer exists")
        if loc_exists:
            loc_text, loc_encoding = read_file_with_encoding(loc_path)
            if loc_text is None or loc_encoding is None:
                raise OSError("localisation file could not be read")
            existing_keys = loc_keys(loc_text)

        to_add = _new_loc_lines(
            new_lines,
            existing_keys,
            mod_root,
            config,
        )
        if to_add:
            if not loc_exists:
                wf.write_text(
                    loc_path,
                    config.loc_target.header() + "\n",
                    encoding=loc_encoding,
                )
            loc_body = "\n".join(to_add) + "\n"
            wf.append_text(
                loc_path,
                separate_line_append(loc_text, loc_body),
                encoding=loc_encoding,
            )
            rel = os.path.relpath(loc_path, mod_root)
            saved.append(rel + f"  (+{len(to_add)} keys)")
        else:
            warnings.append("Localisation keys already present — skipped.")
    except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
        errs.append("Localisation: " + str(exc))

    # ── SCRIPTED LOC ─────────────────────────────────────────────────
    if edits.edit_scripted_loc_file:
        append_scripted_loc(
            edits.edit_scripted_loc_file,
            _spirit_scripted_loc(sid, loc_desc),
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
    if not mod_root or not source.get("file") or source.get("id") != ev.eid:
        return None
    path = os.path.abspath(source["file"])
    root = os.path.abspath(mod_root) + os.sep
    return path if path.startswith(root) and os.path.isfile(path) else None


def _edited_event(ev, current, render_event):
    """The new text of a loaded event that reads ``current``, or None if unedited."""
    loaded = ev.source["text"]
    edited = render_event(ev)
    if edited == loaded:
        return None
    if current != loaded:
        # Someone else changed the event since it was loaded. Keep both edits.
        source = {"text": current, "rendered": loaded}
        edited = keep_source(source, edited, nested=("option",))
    return edited


def _update_events_in(wf, path, events, render_event):
    """Write edits of ``events`` into ``path``.

    Returns the events the file holds and how many of them changed.
    """
    text, encoding = read_file_with_encoding(path)
    if text is None or encoding is None:
        raise OSError("events file could not be read")
    index = EventIndex(text)
    held, edits = [], []
    for ev in events:
        span = index.find(ev.eid, ev.source["text"])
        if span is None:
            continue
        held.append(ev)
        current = convert_newlines(text[slice(*span)], "\n")
        edited = _edited_event(ev, current, render_event)
        if edited is not None:
            edits.append((*span, convert_newlines(edited, newline_style(text))))
    for start, end, edited in sorted(edits, reverse=True):
        text = text[:start] + edited + text[end:]
    if edits:
        wf.write_text(path, text, encoding=encoding)
    return held, len(edits)


def _update_loaded_events(wf, mod_root, events, render_event, on_saved):
    """Write edits of loaded events into the files they came from.

    Returns the events no file holds any more and the summary lines.
    """
    files = {id(ev): event_file(ev, mod_root) for ev in events}
    done, saved = set(), []
    for path in dict.fromkeys(filter(None, files.values())):
        group = [ev for ev in events if files[id(ev)] == path]
        held, count = _update_events_in(wf, path, group, render_event)
        if count:
            rel = os.path.relpath(path, mod_root)
            saved.append(f"{rel}  ({count} event{'s' if count != 1 else ''} updated)")
        for ev in held:
            done.add(id(ev))
            on_saved(ev, path)
    return [ev for ev in events if id(ev) not in done], saved


def _append_events(
    wf,
    mod_root,
    ev_file,
    events,
    render_event,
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
    event_encoding = "utf-8"
    if file_exists:
        raw, event_encoding = read_file_with_encoding(ev_file)
        if raw is None or event_encoding is None:
            raise OSError("events file could not be read")
        existing_ids = set(event_definition_ids(raw))
        declared = _declared_namespaces(raw)

    to_append = [ev for ev in events if ev.eid not in existing_ids]
    skipped = [ev.eid for ev in events if ev.eid in existing_ids]
    if skipped:
        warnings.append("Already in file (skipped): " + ", ".join(skipped))

    if to_append:
        lines = []
        missing_ns = [n for n in event_namespaces(to_append) if n not in declared]
        if not file_exists:
            lines.extend(f"add_namespace = {n}" for n in missing_ns)
            lines.append("")
        else:
            lines.append("")
            lines.append(_append_banner(event_encoding))
            lines.extend(f"add_namespace = {n}" for n in missing_ns)
        for ev in to_append:
            lines.append("")
            lines.append(render_event(ev))

        ev_content = "\n".join(lines) + "\n"
        if file_exists:
            wf.append_text(ev_file, ev_content, encoding=event_encoding)
        else:
            wf.write_text(ev_file, ev_content, encoding=event_encoding)
        rel = os.path.relpath(ev_file, mod_root)
        for ev in to_append:
            on_saved(ev, ev_file)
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
    render_yml,
    on_saved=lambda ev, path: None,
    on_written=None,
):
    """Add events to the events and localisation files.

    An event loaded from the mod is updated in its own file instead. ``on_saved``
    is called with each event written or found unchanged, and its file.
    ``events`` need an ``eid``. The two renderers run inside the error
    handling, so a failed render is reported instead of raised. Returns
    ``(saved, warnings, errs)`` for ``format_save_summary``.
    """
    duplicates = _duplicate_ids(ev.eid for ev in events)
    if duplicates:
        return [], [], ["Events: duplicate IDs in this batch: " + ", ".join(duplicates)]

    saved = []
    errs = []
    warnings = []

    selected_loc = bool(edits.edit_loc_file)
    if selected_loc:
        loc_file = edits.edit_loc_file
    else:
        loc_target = config.loc_target
        loc_file = os.path.join(
            mod_root,
            "localisation",
            loc_target.dirname(),
            loc_target.filename(ns),
        )
    wf = notifying_workspace_files(index, mod_root, on_written)

    # ── EVENTS: safe append — never touch existing content ────────────
    loaded = [ev for ev in events if event_file(ev, mod_root)]
    try:
        new_events, updated = _update_loaded_events(
            wf, mod_root, events, render_event, on_saved
        )
        saved.extend(updated)
        if new_events:
            _append_events(
                wf,
                mod_root,
                ev_file,
                new_events,
                render_event,
                on_saved,
                must_exist=bool(edits.edit_events_file),
                saved=saved,
                warnings=warnings,
            )
    except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
        errs.append("Events file: " + str(exc))

    # ── LOCALISATION: safe append — skip keys already present ─────────
    try:
        os.makedirs(os.path.dirname(loc_file), exist_ok=True)
        yml_new_lines = []
        loc_header = config.loc_target.header()
        for line in render_yml().splitlines():
            if not line.strip() or line.strip() == loc_header:
                continue
            yml_new_lines.append(line)
        loaded_keys = loc_keys(generate_event_loc_yml(loaded)) if loaded else set()
        yml_new_lines, changed = _save_edited_texts(
            wf, mod_root, config, yml_new_lines, loaded_keys
        )
        saved.extend(_text_notes(changed, mod_root))

        existing_yml_keys = set()
        yml_exists = os.path.isfile(loc_file)
        if selected_loc and not yml_exists:
            raise OSError("selected localisation file no longer exists")
        yml_encoding = "utf-8-sig"
        existing_yml_text = ""
        if yml_exists:
            existing_yml_text, yml_encoding = read_file_with_encoding(loc_file)
            if existing_yml_text is None or yml_encoding is None:
                raise OSError("localisation file could not be read")
            existing_yml_keys = loc_keys(existing_yml_text)

        # A line that defines no key (header or comment) is kept as it is.
        to_add = _new_loc_lines(yml_new_lines, existing_yml_keys, mod_root, config)

        if to_add:
            if not yml_exists:
                wf.write_text(loc_file, loc_header + "\n", encoding=yml_encoding)
            # Only add the section header if it's not already there
            needs_hdr = f"##########Events - {ns}##########" not in existing_yml_text
            loc_body = ""
            if needs_hdr:
                loc_body += f"\n ##########Events - {ns}##########\n"
            loc_body += "\n".join(to_add) + "\n"
            wf.append_text(
                loc_file,
                separate_line_append(existing_yml_text, loc_body),
                encoding=yml_encoding,
            )
            rel = os.path.relpath(loc_file, mod_root)
            saved.append(f"{rel}  (+{len(to_add)} keys)")
        else:
            warnings.append("No new localisation keys to append.")

    except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
        errs.append("Localisation: " + str(exc))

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


def _save_dyn_mod_texts(wf, mod_root, config, keys, lines, results, errors):
    """Save a loaded modifier's edited texts and return the lines still to add."""
    try:
        lines, changed = _save_edited_texts(wf, mod_root, config, lines, keys)
    except (OSError, ValueError) as exc:
        errors.append(f"Localisation: {exc}")
        return []
    results.extend(
        (os.path.relpath(path, mod_root), "updated", f"localisation, {count} changed")
        for path, count in changed
    )
    return lines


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
    on_written=None,
):
    """Write one dynamic modifier, its localisation, focus snippet and icon sprite.

    ``source`` is the :mod:`_loaded` source of a modifier loaded from the mod.
    ``mod_entries`` is ``(modifier, variable, tooltip)`` triples. Returns
    ``(results, errors)``; each result is ``(relative path, action, note)``.
    """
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

    # ════════════════════════════════════════════════════════
    # FILE 1 — common/dynamic_modifiers/  (one file per modifier)
    # Strategy: a loaded modifier goes back to the file it came from.
    #           Otherwise, if file exists, replace the block for `mid`;
    #           if not, create it fresh.
    # ════════════════════════════════════════════════════════
    dm_rel = os.path.join("common", "dynamic_modifiers", f"{mid}.txt")
    dm_loaded = source_file(source, mid, mod_root)
    if dm_loaded:
        dm_rel = os.path.relpath(dm_loaded, mod_root)
    dm_state, dm_existing, dm_encoding = _read_existing_file_with_encoding(full(dm_rel))
    dm_encoding = dm_encoding or "utf-8"

    dm_new_block = apply_source(
        source,
        render_dyn_mod_block(
            mid=mid,
            scope=scope,
            icon=icon,
            enable=enable,
            mod_entries=mod_entries,
            const_lines=const_lines,
        ),
        mid,
    )
    icon_gfx = (icon if icon.startswith("GFX_") else f"GFX_idea_{icon}") if icon else ""

    if dm_state == _READ_FAILED:
        record_read_error(dm_rel)
    else:
        if dm_state == _READ_MISSING:
            # Fresh file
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

    # ════════════════════════════════════════════════════════
    # FILE 2 — configured localisation language
    # Strategy: scan all configured-language .yml files
    # for existing keys; only add missing ones.
    # Write to the configured target filename (create or append).
    # ════════════════════════════════════════════════════════
    loc_target = config.loc_target
    named = _loc_entries({mid: name, f"{mid}_desc": desc}, loaded=dm_loaded)
    named = _save_dyn_mod_texts(
        workspace_files,
        mod_root,
        config,
        (mid, f"{mid}_desc") if dm_loaded else (),
        named,
        results,
        errors,
    )
    existing_keys = set()

    # Collect all keys already in any loc file
    # Accept both modern `key: "value"` and legacy `key:0 "value"` forms
    for loc_path in find_loc_files(mod_root, language=config.loc_language):
        try:
            content, _encoding = read_file_with_encoding(loc_path)
        except OSError, ValueError, UnicodeDecodeError:
            continue
        if not content:
            continue
        existing_keys |= loc_keys(content)

    # Build only the missing entries
    selected_loc = bool(edits.edit_loc_file)
    if selected_loc:
        loc_rel = (
            os.path.relpath(edits.edit_loc_file, mod_root)
            if mod_root
            else edits.edit_loc_file
        )
    else:
        loc_rel = os.path.join(
            "localisation",
            loc_target.dirname(),
            loc_target.filename(mid),
        )
    loc_state, loc_existing, loc_encoding = _read_existing_file_with_encoding(
        full(loc_rel)
    )
    loc_read_failed = loc_state == _READ_FAILED
    if selected_loc and loc_state == _READ_MISSING:
        loc_read_failed = True

    new_loc_lines = []

    def add_loc(key, value):
        if key not in existing_keys:
            new_loc_lines.append(f" {key}: {json.dumps(value, ensure_ascii=False)}")

    if not loc_read_failed:
        new_loc_lines.extend(ln for ln in named if loc_key(ln) not in existing_keys)
        add_loc("modifies_dynamic_modifier_tt", "Modifies $MODIFIER$")
        for modifier, _var, tooltip in mod_entries:
            if tooltip:
                add_loc(tooltip, modifier.replace("_", " ").title())

    if loc_read_failed:
        record_read_error(loc_rel)
    elif new_loc_lines:
        loc_encoding = loc_encoding or "utf-8-sig"
        if loc_state == _READ_MISSING:
            loc_final = loc_target.header() + "\n" + "\n".join(new_loc_lines) + "\n"
            loc_action = "created"
        else:
            # Append without rewriting the existing bytes.
            loc_source = loc_existing or ""
            inserted = convert_newlines(
                "\n\n"
                + f" # {mid} — added by Focus Maker\n"
                + "\n".join(new_loc_lines)
                + "\n",
                newline_style(loc_source),
            )
            loc_final = loc_source + inserted
            loc_action = f"appended {len(new_loc_lines)} new keys"
        if write(loc_rel, loc_final, loc_encoding):
            results.append((loc_rel, loc_action, f"{len(new_loc_lines)} loc keys"))
    else:
        results.append((loc_rel, "skipped", "all keys already exist"))

    # ════════════════════════════════════════════════════════
    # FILE 3 — focus snippet (always overwrite — it's a helper)
    # ════════════════════════════════════════════════════════
    snip_rel = os.path.join("_focus_snippets", f"{mid}_focus_snippet.txt")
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
    if write(snip_rel, "\n".join(snippet) + "\n"):
        results.append((snip_rel, "created", "paste into your focus file"))

    # ════════════════════════════════════════════════════════
    # FILE 4 — interface/ideas.gfx (if icon set)
    # ════════════════════════════════════════════════════════
    loaded_block = (read_source(source) or {}).get("rendered", "")
    icon_in_mod = (
        index.graphics_catalog.declares(icon_gfx)
        or f"\ticon = {icon_gfx}\n" in loaded_block
    )
    if icon_gfx and not icon_in_mod:
        icon_name = icon_gfx.replace("GFX_idea_", "").replace("GFX_", "")
        texture = (
            resolve_mod_texture_path(mod_root, index.idea_sprites.get(icon_gfx))
            or f"gfx/interface/ideas/{icon_name}.dds"
        )
        gfx_rel = os.path.join("interface", "ideas.gfx")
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


def _loc_entries(entries, *, loaded):
    """Localisation lines for ``entries``, without blank text for a loaded record.

    A new record gets its blank keys as stubs to fill in.
    """
    return [
        f" {key}: {json.dumps(value, ensure_ascii=False)}"
        for key, value in entries.items()
        if value or not loaded
    ]


def _replace_folder_first(paths, mod_root):
    """``paths`` with the files in a ``replace`` folder ahead of the others."""

    def in_replace_folder(path):
        folder = os.path.dirname(os.path.relpath(path, mod_root))
        return "replace" in folder.lower().split(os.sep)

    return sorted(paths, key=in_replace_folder, reverse=True)


def _save_edited_texts(wf, mod_root, config, lines, loaded_keys):
    """Write edited text of loaded records over the text the mod has for it.

    ``lines`` is the wizard's localisation and ``loaded_keys`` the keys of
    records that came from the mod. Text that matches any definition is
    unedited. An edit goes to the definition the game uses, and one in a
    ``replace`` folder comes first. Returns the lines still to add and the
    ``(path, count)`` of each file changed.
    """
    wanted = {
        key: value
        for key, value in parse_loc_values("\n".join(lines)).items()
        if key in loaded_keys and value.strip() and value != key
    }
    if not wanted:
        return lines, []
    paths = _replace_folder_first(
        find_loc_files(mod_root, language=config.loc_language), mod_root
    )
    target, unedited = {}, set()
    for path in paths:
        try:
            text, _encoding = read_file_with_encoding(path)
        except OSError:
            continue
        for match in LOC_VALUE_RE.finditer(text or ""):
            key = match["key"]
            if key in wanted:
                target.setdefault(key, path)
                if match["value"].strip() == _escaped(wanted[key]).strip():
                    unedited.add(key)
    edits = {key: path for key, path in target.items() if key not in unedited}
    changed = []
    for path in dict.fromkeys(edits.values()):
        texts = {key: wanted[key] for key, where in edits.items() if where == path}

        def rewrite(match, texts=texts):
            if match["key"] not in texts:
                return match[0]
            return match["prefix"] + _escaped(texts[match["key"]]) + match["suffix"]

        text, encoding = read_file_with_encoding(path)
        wf.write_text(path, LOC_VALUE_RE.sub(rewrite, text), encoding=encoding)
        changed.append((path, len(texts)))
    return [line for line in lines if loc_key(line) not in target], changed


def _escaped(value):
    return json.dumps(value, ensure_ascii=False)[1:-1]


def _text_notes(changed, mod_root):
    return [
        f"{os.path.relpath(path, mod_root)}  "
        f"({count} text{'s' if count != 1 else ''} updated)"
        for path, count in changed
    ]


def _new_loc_lines(lines, existing_keys, mod_root, config):
    """The ``lines`` whose text neither the target file nor the mod holds yet.

    A key with other text elsewhere in the mod stays, because it was edited. A
    key whose text is its own name is left out, since the game shows that anyway.
    """
    missing = [line for line in lines if loc_key(line) not in existing_keys]
    keys = {loc_key(line) for line in missing} - {None}
    in_mod = set()
    for path in find_loc_files(mod_root, language=config.loc_language) if keys else ():
        try:
            source, _encoding = read_file_with_encoding(path)
        except OSError:
            continue
        for line in (source or "").splitlines():
            if loc_key(line) in keys:
                values = parse_loc_values(line)
                in_mod |= {(key, value.strip()) for key, value in values.items()}
    return [
        line
        for line in missing
        if not any(
            key == value or (key, value.strip()) in in_mod
            for key, value in parse_loc_values(line).items()
        )
    ]


def _rewrite_script(wf, mod_root, path, render, selected, what, saved, errs):
    """Write one rendered script file, reporting the outcome to the lists."""
    try:
        encoding = "utf-8"
        existing = ""
        if selected:
            existing, encoding = read_file_with_encoding(path)
            if existing is None or encoding is None:
                raise OSError(f"selected {what} file could not be read")
        text = render()
        if selected:
            text = convert_newlines(text, newline_style(existing))
            if text == existing:
                return
        wf.write_text(path, text, encoding=encoding)
        try:
            saved.append(os.path.relpath(path, mod_root))
        except ValueError:
            saved.append(path)
    except OSError as e:
        errs.append(str(e))
        get_logger("decision").error("save %s failed: %s", what, e, exc_info=True)


def save_decisions(
    index,
    config,
    edits,
    mod_root,
    *,
    ns,
    dec_path,
    cat_path,
    render_decisions,
    render_categories,
    render_yml,
    sloc_blocks,
    loaded_keys=frozenset(),
    other_files=(),
    on_written=None,
):
    """Write the decisions and categories files and append their localisation.

    A file chosen as an edit target is rewritten in its own encoding and
    newline style. Each renderer runs just before its file is written, and a
    file it leaves as it was is not written. ``render_categories`` is None when
    ``cat_path`` has nothing to hold. ``other_files`` lists further
    existing files as ``(path, renderer)``. Edited text of ``loaded_keys``, those
    of records imported from the mod, replaces the text the mod has.
    Returns ``(saved, errs)`` for ``format_save_summary``.
    """
    saved = []
    errs = []
    wf = notifying_workspace_files(index, mod_root, on_written)
    selected_dec = bool(edits.edit_decisions_file)
    selected_cat = bool(edits.edit_decisions_cat_file)
    _rewrite_script(
        wf, mod_root, dec_path, render_decisions, selected_dec, "decisions", saved, errs
    )
    if render_categories is not None:
        _rewrite_script(
            wf,
            mod_root,
            cat_path,
            render_categories,
            selected_cat,
            "decision categories",
            saved,
            errs,
        )
    for path, render in other_files:
        _rewrite_script(wf, mod_root, path, render, True, "decisions", saved, errs)
    loc_target = config.loc_target
    selected_loc = bool(edits.edit_loc_file)
    yml_path = (
        edits.edit_loc_file
        if selected_loc
        else os.path.join(
            mod_root,
            "localisation",
            loc_target.dirname(),
            loc_target.filename(f"{ns}_decisions"),
        )
    )
    try:
        new_lines = [
            line
            for line in render_yml().splitlines()
            if line.strip() and line.strip() != loc_target.header()
        ]
        new_lines, changed = _save_edited_texts(
            wf, mod_root, config, new_lines, loaded_keys
        )
        saved.extend(_text_notes(changed, mod_root))
        # Read existing keys
        existing_loc_keys = set()
        yml_exists = os.path.isfile(yml_path)
        yml_encoding = "utf-8-sig"
        existing_yml = loc_target.header() + "\n"
        if selected_loc and not yml_exists:
            raise OSError("selected localisation file no longer exists")
        if yml_exists:
            existing_yml, yml_encoding = read_file_with_encoding(yml_path)
            if existing_yml is None or yml_encoding is None:
                raise OSError("localisation file could not be read")
            existing_loc_keys = loc_keys(existing_yml)
        to_write = _new_loc_lines(new_lines, existing_loc_keys, mod_root, config)
        if to_write:
            if not yml_exists:
                wf.write_text(yml_path, existing_yml, encoding=yml_encoding)
            wf.append_text(
                yml_path,
                separate_line_append(existing_yml, "\n".join(to_write) + "\n"),
                encoding=yml_encoding,
            )
        if to_write or yml_exists:
            saved.append(
                os.path.relpath(yml_path, mod_root) + f"  (+{len(to_write)} keys)"
            )
    except OSError as e:
        errs.append(str(e))
        get_logger("decision").error("save loc failed: %s", e, exc_info=True)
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

    return saved, errs
