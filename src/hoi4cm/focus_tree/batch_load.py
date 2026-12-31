"""Sequential focus-tree batch load. No Tk."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

from hoi4cm.core.i18n import tr
from hoi4cm.core.logger import get_logger
from hoi4cm.core.paths import read_existing_file
from hoi4cm.mod import hydrate_focuses_from_mod
from hoi4cm.models import Baseline
from hoi4cm.script.syntax import unmatched_brace

from .build import BuildContext, build_focuses
from .loc import focus_texts
from .parse import FocusTreeParseCancelled, parse_focus_tree

_log = get_logger("batch_load")


def make_cancel_handle(*, cancellable=False, on_cancel=None):
    """Return a pollable cancel flag. No Tk objects."""
    cancelled = threading.Event()

    def request_cancel():
        if not cancellable or cancelled.is_set():
            return
        cancelled.set()
        if on_cancel is not None:
            on_cancel()

    return SimpleNamespace(cancelled=cancelled, request_cancel=request_cancel)


def unmatched_brace_note(lines: Mapping[str, str]) -> str:
    """What to add to the message about loaded files with an unmatched brace, or "".

    ``lines`` has what ``unmatched_brace`` found in each file, by its path.
    """
    found = [
        f"  {os.path.basename(path)}: {line}" for path, line in lines.items() if line
    ]
    if not found:
        return ""
    return "\n\n" + tr(
        "import.unmatched_brace",
        "There is an unmatched brace or quote here:\n\n{lines}\n\n"
        "A focus near it may be read wrong or be missing. Correct it in a text editor "
        "and import the file again. Until then, an export leaves the file as it is.",
        lines="\n".join(found),
    )


def batch_load_trees(
    to_load,
    existing_seed,
    extra_trees_start_idx,
    country_tag,
    progress,
    cancelled=None,
    allocator_floor=0,
    mod_root=None,
    loc_language="",
):
    """Parse and build selected trees sequentially, stopping if cancelled.

    The names and descriptions come from the mod at ``mod_root``.
    """
    total = len(to_load)
    # Workers may resolve links into the seed while constructing a detached
    # batch. Keep those mutations off live App focus objects until Tk adoption.
    existing = deepcopy(list(existing_seed))
    build_context = BuildContext(existing, id_floor=allocator_floor, reconcile=False)
    tree_idx = extra_trees_start_idx
    results = []
    stopped_early = False
    for i, (path, ttype) in enumerate(to_load, start=1):
        if cancelled is not None and cancelled.is_set():
            stopped_early = True
            break
        progress(i, total, os.path.basename(path))
        try:
            raw, _encoding = read_existing_file(
                path, "file could not be read or exceeds the 32 MiB limit"
            )
            t0 = time.perf_counter()
            parsed = parse_focus_tree(raw, path, cancelled=cancelled)
            if cancelled is not None and cancelled.is_set():
                stopped_early = True
                break
            t1 = time.perf_counter()
            new_focuses = build_focuses(
                parsed,
                tree_idx + 1,
                country_tag=country_tag,
                context=build_context,
                register_focuses=False,
            )
            if cancelled is not None and cancelled.is_set():
                stopped_early = True
                break
            build_context.add_focuses(new_focuses, reconcile=False)
            tree_idx += 1
            t2 = time.perf_counter()
            _log.debug(
                "install tree %s: parse %.1fms build %.1fms (%d focuses)",
                path,
                (t1 - t0) * 1000,
                (t2 - t1) * 1000,
                len(new_focuses),
            )
            existing.extend(new_focuses)
            # Keep the tree metadata but not the per-focus parse data the build
            # has consumed: across a large batch it is most of the live heap,
            # and every full GC pass walks it (#326).
            results.append(
                {
                    "path": path,
                    "type": ttype,
                    "ok": True,
                    "parsed": replace(parsed, focuses_data=[], raw_rewards={}),
                    "new_focuses": new_focuses,
                    "script": raw,
                    "unmatched_brace": unmatched_brace(raw),
                }
            )
        except FocusTreeParseCancelled:
            stopped_early = True
            break
        except Exception as exc:
            results.append({"path": path, "type": ttype, "ok": False, "error": exc})
    build_context._reconcile_pending()
    loaded = [result for result in results if result["ok"]]
    # For all trees at once, because that reads the localisation of the whole mod.
    hydrate_focuses_from_mod(
        mod_root,
        [focus for result in loaded for focus in result["new_focuses"]],
        language=loc_language,
    )
    for result in loaded:
        result["baseline"] = Baseline.of(
            result["path"],
            result.pop("script"),
            {loc_language: focus_texts(result["new_focuses"])},
        )
    return results, stopped_early


__all__ = [
    "batch_load_trees",
    "make_cancel_handle",
    "unmatched_brace_note",
]
