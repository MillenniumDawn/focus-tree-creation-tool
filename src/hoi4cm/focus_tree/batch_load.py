"""Sequential focus-tree batch load. No Tk."""

from __future__ import annotations

import os
import threading
import time
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

from hoi4cm.core.logger import get_logger
from hoi4cm.core.paths import read_existing_file
from hoi4cm.mod import hydrate_focuses_from_mod
from hoi4cm.models import Baseline, TreeFiles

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
        files = TreeFiles(
            result.pop("script"), focus_texts(result["new_focuses"]), loc_language
        )
        result["baseline"] = Baseline.of(result["path"], files)
    return results, stopped_early


__all__ = [
    "batch_load_trees",
    "make_cancel_handle",
]
