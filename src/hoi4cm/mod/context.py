"""Localisation file discovery for a mod root.

Scan results live on :class:`hoi4cm.mod.index.ModIndex`. User settings live on
:class:`hoi4cm.core.app_config.AppConfig`. PhotoImages live on the App.
"""

from __future__ import annotations

import os
import re
from collections import Counter

_TAG_PREFIX = re.compile(r"([A-Z]{2,4})_")


def find_loc_files(mod_root, *, language="english"):
    """Return configured-language localisation files below a mod root."""
    from hoi4cm.focus_tree.loc import LocTarget

    if not mod_root:
        return []
    loc_root = os.path.join(mod_root, "localisation")
    if not os.path.isdir(loc_root):
        return []

    target = LocTarget(language)
    target_dir = target.dirname().casefold()
    target_suffix = target.filename("").casefold()
    directory_matches = []
    suffix_matches = []
    try:
        for directory, dirnames, filenames in os.walk(loc_root):
            dirnames.sort(
                key=lambda name: (name.casefold() != target_dir, name.casefold())
            )
            relative_dir = os.path.relpath(directory, loc_root)
            first_part = relative_dir.split(os.sep, 1)[0].casefold()
            in_target_dir = relative_dir != "." and first_part == target_dir
            for filename in sorted(filenames, key=str.casefold):
                lower_name = filename.casefold()
                if not lower_name.endswith(".yml"):
                    continue
                path = os.path.join(directory, filename)
                if in_target_dir:
                    directory_matches.append(path)
                elif lower_name.endswith(target_suffix):
                    suffix_matches.append(path)
    except OSError:
        return []
    return directory_matches + suffix_matches


def detect_loc_file(mod_root, focus_names, *, language="english"):
    """Guess the localisation .yml that holds an imported tree's focus names.

    A file named after the tree's most common ``TAG_`` prefix is used when it
    defines at least half of the focuses. A joint or shared tree can have its
    own file next to that one, so otherwise the file defining the most of them
    wins, and the named file is only the fallback. Returns ``""`` for no match.

    Comparing contents reads every file, so call this off the Tk thread.
    """
    from hoi4cm.focus_tree.loc import LocTarget
    from hoi4cm.focus_tree.validate import collect_loc_keys_from_file

    if not mod_root:
        return ""
    names = dict.fromkeys(focus_names)
    target = LocTarget(language)
    files = find_loc_files(mod_root, language=target.language)

    def defined(path):
        return len(names.keys() & (collect_loc_keys_from_file(path) or set()))

    named = ""
    tags = Counter(match[1] for match in map(_TAG_PREFIX.match, names) if match)
    if tags:
        [(tag, _count)] = tags.most_common(1)
        candidates = {
            target.filename(f"MD_focus_{tag}").casefold(),
            target.filename(f"{tag}_focus").casefold(),
            target.filename(f"{tag}_focuses").casefold(),
        }
        named = next(
            (path for path in files if os.path.basename(path).casefold() in candidates),
            "",
        )
    if named and 2 * defined(named) >= len(names):
        return named
    counts = {path: defined(path) for path in files}
    best = max(files, key=lambda path: (counts[path], path == named), default="")
    return best if counts.get(best) else named


__all__ = ["detect_loc_file", "find_loc_files"]
