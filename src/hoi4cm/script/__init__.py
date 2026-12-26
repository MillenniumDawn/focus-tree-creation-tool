"""Low-level HOI4 script marshalling helpers."""

import os
import re

from hoi4cm.core.paths import read_existing_file
from hoi4cm.mod.workspace_files import WorkspaceFiles

from .effects import render_effect
from .ideas import find_idea_block, iter_idea_blocks
from .syntax import (
    emit_scalar,
    extract_block,
    extract_named_block,
    find_blocks,
    mask_comments,
    match_brace,
    parse_block,
    parse_script,
    serialize_block,
    strip_comments,
    tokenize,
)

__all__ = [
    "append_scripted_loc",
    "dict_to_raw",
    "emit_scalar",
    "extract_block",
    "extract_named_block",
    "find_blocks",
    "find_idea_block",
    "iter_idea_blocks",
    "mask_comments",
    "match_brace",
    "merge_defined_text",
    "parse_block",
    "parse_script",
    "render_effect",
    "serialize_block",
    "strip_comments",
    "tokenize",
]


def dict_to_raw(d, indent="\t"):
    """Recursively convert a parsed dict back to HOI4 script lines.

    Handles nested dicts, repeated keys (lists), and bools (True→yes, False→no).
    """
    return serialize_block(d, indent=indent)


def append_scripted_loc(
    sloc_path, blocks, saved, errs, mod_root=None, *, require_existing=False
):
    """Append defined_text blocks to a scripted_localisation .txt file.

    blocks: list of dicts with keys:
        name        - the defined_text name (e.g. "GET_TAG_spirit_name")
        texts       - list of (trigger_str, localization_key) tuples
        default     - optional default text string
    """
    if not sloc_path or not blocks:
        return

    try:
        existing = ""
        encoding = "utf-8"
        file_exists = os.path.isfile(sloc_path)
        if require_existing and not file_exists:
            raise OSError("selected scripted localisation file no longer exists")
        if file_exists:
            existing, encoding = read_existing_file(
                sloc_path, "scripted localisation file could not be read"
            )
        new_blocks = []
        for blk in blocks:
            name = blk.get("name", "")
            if not name:
                continue
            # Skip if already defined
            if re.search(
                r"\bdefined_text\s*=\s*\{[^}]*\bname\s*=\s*" + re.escape(name),
                existing,
            ):
                continue
            lines = ["defined_text = {", f"\tname = {name}"]
            for trigger, loc_key in blk.get("texts", []):
                lines.append("\ttext = {")
                if trigger:
                    lines.append(f"\t\ttrigger = {{ {trigger} }}")
                lines.append(f"\t\tlocalization_key = {loc_key}")
                lines.append("\t}")
            if blk.get("default"):
                lines.append("\ttext = {")
                lines.append(f"\t\tlocalization_key = {blk['default']}")
                lines.append("\t}")
            lines.append("}")
            new_blocks.append("\n".join(lines))
        if new_blocks:
            sep = "\n\n" if existing.strip() else ""
            WorkspaceFiles().append_text(
                sloc_path,
                sep + "\n\n".join(new_blocks) + "\n",
                encoding=encoding,
            )
            rel = os.path.relpath(sloc_path, mod_root) if mod_root else sloc_path
            saved.append(rel + f"  (+{len(new_blocks)} scripted_loc blocks)")
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        errs.append("Scripted Loc: " + str(exc))


_DEFINED_TEXT_NAME = re.compile(r'\bname\s*=\s*"?([^\s"{}#]+)')


def _defined_text_blocks(source):
    """Yield ``(name, start, end)`` for each top-level named ``defined_text``.

    ``start`` and ``end`` bound the block from its key to its closing brace.
    """
    position = 0
    for key, inner, raw in find_blocks(source):
        start = source.index(raw, position) + len(raw) - len(raw.lstrip())
        position = start + len(raw.lstrip())
        match = _DEFINED_TEXT_NAME.search(mask_comments(inner))
        if key == "defined_text" and match:
            yield match.group(1), start, position


def merge_defined_text(existing, edited):
    """Apply the ``defined_text`` blocks of ``edited`` to ``existing``.

    A block whose name is already defined replaces that definition in place;
    other blocks are appended. Everything else in ``existing`` (other
    definitions, comments, spacing) is kept as it is.
    """
    spans: dict[str, tuple[int, int]] = {}
    for name, start, end in _defined_text_blocks(existing):
        spans.setdefault(name, (start, end))
    replacements = []
    appended = []
    for name, start, end in _defined_text_blocks(edited):
        block = edited[start:end]
        if name in spans:
            replacements.append((*spans.pop(name), block))
        else:
            appended.append(block)
    merged = existing
    for start, end, block in sorted(replacements, reverse=True):
        merged = merged[:start] + block + merged[end:]
    if appended:
        merged = merged.rstrip("\n") + ("\n\n" if merged.strip() else "")
        merged += "\n\n".join(appended) + "\n"
    return merged
