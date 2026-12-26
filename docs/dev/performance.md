# Performance

## Scale targets

The reference mod is Millennium Dawn: ~790 `.txt` files scanned under
`common/national_focus`, 1.05M total lines across them, the largest single
tree (`usa.txt`) at 40,790 lines / 776 focus blocks, 23,524 focus blocks
across all trees, and ~64k GFX image files under `gfx/`. Anything added
here should be checked against this scale, not a small test mod: a fix
that helps a 50-focus tree and does nothing for a 23,524-focus load is not
the target.

## Profiling harness

One command profiles every hot area on deterministic synthetic workloads and
writes a comparable JSON report (`src/hoi4cm/perf/tracking.py`, stdlib only,
no tkinter, no display):

```bash
python scripts/track_perf.py --preset quick --out /tmp/perf.json
python scripts/track_perf.py --preset full --areas parse,build --repeats 3
python scripts/track_perf.py --list-areas
```

| Area | What it times | Full-preset workload |
|---|---|---|
| `parse` | `parse_focus_tree` on one synthetic tree | 776 focuses (the reference largest tree's count) |
| `build` | `build_focuses` from the already-parsed tree | 776 focuses |
| `batch_load` | `batch_load_trees` over synthetic files on disk | 20 files x 25 focuses |
| `undo` | sparse push, small mutate, undo, redo on a populated `FocusDocument` | 2,000 focuses, 2 touched ids |
| `graphics_scan` | cold `GraphicsCatalog.refresh` (fresh cache dir per repeat) | 2,000 images + 1 `.gfx` |
| `scene` | `SceneIndex` rebuild, no-op `ensure`, single-focus update | 2,000 focuses, 1,999 chain edges |
| `export` | `export_main_tree` back to script text | 776 focuses |

Each entry records the workload size, the median/min/max ms over the repeats
(after one discarded warmup), and call counts where meaningful: the `undo`
entry breaks out push/mutate/undo/redo medians (it runs on the production
`FocusDocument`, so the cached id set and index maintenance are in the
numbers; entries recorded before #464 used a plain dict and are not
comparable), `graphics_scan` records the
catalog metrics (`directory_listings`, `image_stats`, `gfx_reads`), and
`scene` records the no-op `ensure` and single-focus update medians next to
the full rebuild. The canvas itself needs Tk, so `scene` is the headless
geometry work a frame depends on, not real widget calls.

How to read it: rerun the same preset on the same machine and diff the
`median_ms` values across branches. The synthetic focuses are lighter than
real mod files (no localisation, few raw blocks), so the absolute numbers are
baselines for deltas, not predictions of real-mod time; display-bound paths
(real Tk frames, Load All Trees against the reference mod) still need a
display session. Heavy timing stays out of the default suite by living in the
scripts entry point: `tests/test_perf_tracking.py` only pins the report
schema and workload determinism on a tiny preset (under a second). Example
(`--preset quick`, Python 3.14.4, Linux):

```json
{
  "areas": [
    {"area": "parse", "workload": {"focuses": 200}, "median_ms": 2.712},
    {"area": "build", "workload": {"focuses": 200}, "median_ms": 1.024},
    {"area": "batch_load", "workload": {"focuses_total": 80},
     "median_ms": 2.815},
    {"area": "undo", "workload": {"focuses": 500}, "median_ms": 0.159,
     "extra": {"push_median_ms": 0.06, "undo_median_ms": 0.057}},
    {"area": "graphics_scan", "workload": {"images": 300},
     "median_ms": 11.573},
    {"area": "scene", "workload": {"focuses": 500, "edges": 499},
     "median_ms": 3.855,
     "extra": {"ensure_noop_median_ms": 0.004,
              "update_focus_median_ms": 0.024}},
    {"area": "export", "workload": {"focuses": 200}, "median_ms": 1.11}
  ]
}
```

## Hot-path ledger

Issue #182 moved the scanner from `mod/context.py` to `mod/index.py` and
its PhotoImage LRU to `ui/sprite_images.py`. Older measurements below retain
the paths from the measured revision.

Mod-load cancellation (#186) was compared with `origin/main` at `f3a6ce1`
using the same warm synthetic mod: 64,000 images, 800 focus files, 20,000
focuses, Python 3.14, and 14 interleaved pairs after warmup. Median worker
scan time was 2087.8ms before and 2124.9ms with cancellation checks (1.8%
higher). Both accepted warm catalog snapshots without GFX reads or directory
listings. Tk-side candidate creation took 0.030ms median. This measures the
cancellation cost, not a speedup; a real-mod display session remains open.
A separate 64,000-image check with a pending graphics-cache write found
650.1ms of Tk-side adoption work. Discarding that replaced cache instead of
persisting it reduced the same check to 13.3ms. These are single-run timings;
the regression test also forbids calling the old catalog's flush on adoption.

| Finding | Location | Fix | Status | Measured delta |
|---|---|---|---|---|
| Pillow decodes uncompressed DDS files one pixel at a time in Python and holds the GIL, so icons decoded on worker threads still froze the window. 74% of the files under Millennium Dawn's `gfx/interface` and event pictures use that layout | `core/dds.py`, `core/image.py` | A decoder registered for Pillow's `dds_rgb` tiles copies BGRA and BGR data in one call and leaves other layouts to Pillow | fixed | 20.6 ms to 0.12 ms per icon over 300 focus icons, same pixels. Nudging a focus on the Ukrainian tree: longest stall from 503 ms to under 300 ms |
| A warm mod load spent most of its time rebuilding 64,000 image records from the cache and deriving their sprite names | `mod/graphics_catalog.py` | The three per-image records are named tuples, a cached image is one flat list (cache v4), and paths are joined and made relative without `os.path` | fixed | Whole warm scan of Millennium Dawn, 5 interleaved pairs, best of each: 1,925 ms to 1,198 ms. Same three sprite maps in the same order. Cache file 26.6 MB to 20.4 MB |
| Checklist dialog for "Load All Trees" built one Tk widget row per file before it could show; on ~790 files that's ~5,500 synchronous widget constructions | `hoi4_content_maker.py` (`_load_all_trees`), formerly the inline row loop | Pooled row list over a scrolling canvas: `ui/checklist.py`'s `VirtualChecklist` reuses the `_PooledList` machinery extracted from `VirtualFocusList` (`ui/focus_list.py`), so the dialog builds only the visible rows (~2 dozen) and recycles them as it scrolls | fixed in phase 9 | not yet measured, needs a display session against the real mod |
| Batch load ran a full panel refresh + `_redraw()` + `_fit_all()` per file, N times for N trees, all on the Tk thread | `hoi4_content_maker.py:6490` (`_install_extra_tree`), `_do_load` in `_load_all_trees` | `defer_redraw=True` per file; one refresh + redraw + fit-all after the whole batch | fixed in phase 2 | not yet measured, needs a display session against the real mod |
| Cross-tree `relative_position_id` resolution in `build_focuses` scanned the whole `existing_focuses` list per focus, O(T*F) across a batch load. Import-side twin of the e693a19 export fix | `focus_tree/build.py` (`resolve_abs`) | `existing_by_name` map built once, first-match-wins preserved | fixed in phase 2 | not yet measured, needs a display session against the real mod |
| The single end-of-batch redraw still walks every loaded focus with no viewport culling | `ui/canvas.py` (`_do_redraw`) | Viewport culling | fixed in phase 8 (see the viewport-culling row below for what is/isn't fixed) | not yet measured, needs a display session against the real mod |
| Main-tree export and the Code-tab preview resolve each focus's `relative_position_id` parent with `next(foc for foc in self.focuses.values() if foc.name == rel_id)`, an O(F) scan per focus, so O(F^2) overall. This is the same shape of bug e693a19 already fixed in `focus_tree/export.py` (used only for extra shared/joint trees) with a name-to-focus map built once; the fix was never ported to the monolith's own main-tree path | `focus_tree/export.py` (`export_main_tree`, the main-tree path `_export` now delegates to), `hoi4_content_maker.py:3686` (`_build_focus_code`) | Build a `name -> Focus` map once per call, same pattern as `focus_tree/export.py` | fixed in phase 4 | not yet measured, needs a display session against the real mod |
| `_import_txt`/`_import_drawio` parse synchronously on the Tk thread; a large import blocks the UI for the parse duration | `hoi4_content_maker.py:_import_txt`, `hoi4_content_maker.py:_import_drawio` | Move parse (and, for the batch loader, parse+build) off the Tk thread via `ui/tasks.py`'s `run_bg`, marshal the result back via `on_done` | fixed in phase 5 | not yet measured, needs a display session against the real mod |
| Export and Save All generated focus scripts, read localisation, and wrote every tree synchronously on the Tk thread. A full Millennium Dawn batch freezes the window for hundreds of writes | `focus_tree/export_plan.py`, `hoi4_content_maker.py:_run_export_plans` | Tk shells resolve paths and snapshot plans, then one worker renders and atomically writes each tree with modal progress. Results, dialogs, and catalog notifications return to the Tk thread | fixed in issue #27 | not yet measured, needs a display session against the real mod |
| GFX interface tree walked 3x per mod scan. The first unified cache still walked all directories and statted every image before accepting a warm hit | `mod/graphics_catalog.py` | One `os.scandir` inventory feeds every sprite map and browser query. The persistent workspace snapshot stores relative paths, directory stamps, `.gfx` file stamps, and the image inventory | fixed | old unification: cold 2128.5ms -> 1051.1ms, warm 1425.3ms -> 78.2ms (66k-file synthetic fixture). The workspace snapshot still needs a real-mod measurement |
| `_scan_files_cached` reads cache-miss files in parallel, then extracts them serially in a follow-up loop | `mod/context.py:341` | Read+extract submitted together per file to one `ThreadPoolExecutor`, so a file's read (GIL released) overlaps another file's extraction; cache put/prune/commit stay on the calling thread since the sqlite connection isn't thread-safe | fixed in phase 6 | not yet measured, needs a display session against the real mod |
| Undo deep-copied every loaded focus (`copy.deepcopy` of the whole `self.focuses` dict) on every `_push_undo`, 60 entries retained (`deque(maxlen=60)`), then `_undo` did `cv.delete("all")` and rebuilt every focus | `hoi4_content_maker.py:1561` (`_push_undo`/`_undo`) | `core/undo.py`'s `UndoStack`: each push snapshots only the focus ids the caller says it's about to mutate/delete (`touched_ids`), plus every id at push time, in order, so undo can delete ids the action created without ever snapshotting them and put deleted focuses back in their place. The few call sites that touch most of the tree anyway (draw.io import) fall back to one zlib-compressed full snapshot instead of bounding the set. `_undo` now deletes canvas items only for the ids that came back changed/removed and does one `_redraw()`, no more `cv.delete("all")` | fixed in phase 7 | not yet measured, needs a display session against the real mod |
| No canvas viewport culling: `_do_redraw` iterates every loaded `Focus` regardless of what's on screen; loading all trees puts ~329k items on the canvas | `ui/canvas.py` (`_do_redraw`, `_draw_focus`, `_draw_lines`) | Viewport rect computed once per redraw (`ui/viewport.py`'s pure `visible_world_rect`/`focus_visible`/`edge_visible`); offscreen focuses never get canvas items (lazy creation). Phase 8 hid an already-drawn focus that panned offscreen with one `itemconfig(state="hidden")` per redraw; current code deletes that focus's bundle in `_reclaim_focus_bundles` instead | fixed in phase 8 | not yet measured, needs a display session against the real mod |
| A single-focus drag rebuilt every `FocusDocument` index on each snap step (`move()`) and did a full `SceneIndex` rebuild (all edges rasterized) on each throttled line-redraw frame, O(F+E) per drag frame | `models/document.py` (`move`), `ui/scene_index.py` (`rebuild`/`update_focus`), `ui/canvas.py` (`_do_draw_lines_throttled`) | `move()` patches only `occupied_positions`; `SceneIndex.update_focus` patches the moved focus's cell and re-rasterizes only its incident edges; the drag line-redraw calls `update_focus` instead of `ensure`'s full rebuild | fixed | synthetic 2000-focus / 2860-edge tree (Python 3.14): drag-snap step (`move` + scene) median 7.8-8.3ms -> 0.029ms, p95 12-14ms -> 0.05ms, max up to 21ms -> 0.1ms. See the drag-snap note below |
| Every wizard file write rebuilt the whole graphics state: image/gfx list copies, two full goal/idea `_is_under` passes, a full `_derive_references`, a 64k-entry `_image_stamps` rebuild, a whole-snapshot SQLite store, and a flush of the decoded-image LRU | `mod/graphics_catalog.py` (`note_written`/`note_deleted`), `mod/context.py` (`_apply_graphics_maps`) | `note_written`/`note_deleted` patch `PathReference`-keyed dicts in place, re-derive only the affected sprite-map entries (per-file declaration diffs plus disk-derived claims), defer the SQLite store to the next refresh or shutdown, and evict only the changed names from the decoded-image LRU | fixed in issue #29 | 50k-image synthetic tree (Python 3.14): in-place image overwrite 1609ms -> 0.07ms, new image 1607ms -> 0.06ms, `.gfx` append+write 1324ms -> 0.84ms, image delete 3216ms -> 77ms. A reload after writes now pays the deferred store once (~0.7s) instead of once per write |
| Every launch imported all five wizards and `_wiz_shared` at monolith import time, pulling in ~12k lines of wizard code whether or not a wizard is ever opened | `hoi4_content_maker.py` (module header), `wizards/__init__.py`, `ui/mod_loading.py:28` | Imports moved into the five `_*_wizard` callbacks and `_close_app_caches`, *and* `wizards/__init__.py` made lazy through a module-level `__getattr__` (gone since #180: the callbacks import the submodules). Moving the monolith's imports alone did nothing: `ui/mod_loading.py` pulls `_shared` in at module scope, and an eager package `__init__` turned that into all five wizards. `test_startup_does_not_import_wizard_modules` pins it | fixed in issue #34 | not yet measured, needs a display session against the real mod |
| `_scan_files_cached` did one `SELECT` per file against `ScanCache` and one `INSERT OR REPLACE` per miss, so a domain covering the reference mod's ~790 focus files paid ~790 round trips | `mod/context.py` (`_scan_files_cached`), `mod/scan_cache.py` (`get_many`/`put_many`) | `get_many` pulls a domain's rows in one `SELECT` and matches them against the caller's `{path: (mtime, size)}` map; `put_many` writes the misses with one `executemany`. `prune` already holds the table to the current path set, so the whole-domain read stays proportional to the mod | fixed in issue #34 | not yet measured, needs a display session against the real mod |
| `_populate` tore down and recreated the offsets, prerequisites, mutex and effects sidebar sections on every call, even when the focus's data was unchanged. Saving a focus re-populates, so a save on a focus with a dozen effects rebuilt every card | `hoi4_content_maker.py` (`_refresh_offsets`, `_refresh_prereqs`, `_refresh_mutex`), `ui/effects_panel.py` (`_refresh_effects`) | Each section caches a signature of what it last rendered and returns early on a match, gated on `App.app_config.sidebar_refresh_skip`. `_refresh_effects(force=True)` bypasses it after a mod load, since effect cards carry mod-aware dropdowns | fixed in issue #34 | not yet measured, needs a display session against the real mod |
| `strip_comments`, `tokenize`, `match_brace`, `find_blocks` and `extract_named_block` were all `while position < len(source)` per-character Python loops, and `find_blocks`/`extract_named_block` additionally tried a regex match at *every* character. `_extract_raw_rewards` then ran eleven independent `re.search` scans of each focus block (one per raw key), most of which found nothing and paid a full scan to say so, and `parse_focus_tree` scanned the whole file three separate times for the same `focus = {` block list | `script/syntax.py`, `focus_tree/parse.py` (`_extract_raw_rewards`, `parse_focus_tree`) | Compiled alternations scanned with `findall`/`finditer`, so the character walk runs in C; the raw keys became one alternation pass per focus block; the focus-block scan is done once in `focus_block_starts` and shared. See the scanner rewrite note below. The last row of this table replaced the parts in `focus_tree/parse.py` | fixed in issue #28 | synthetic 776-focus / 23.3k-line tree (Python 3.14, interleaved A/B in one process): `strip_comments` 27.3ms -> 8.5ms, `tokenize` 41.1ms -> 23.1ms, whole-file `match_brace` 44.9ms -> 15.0ms, `parse_focus_tree` end to end 208.9ms -> 118.4ms (-43%). At 5,000 focuses / 150k lines the end-to-end delta holds at -40% (1494ms -> 901ms) |
| A malformed file with deeply nested `focus = {` blocks made both raw-reward extraction and the robust fallback rescan the same suffix once per block, so an 8,000-block input could turn one parse into quadratic work | `focus_tree/parse.py` (`_RawRescanBudget`, `parse_focus_tree`) | Share a 4,096-scan / 8,000,000-character budget across every raw-reward and fallback brace scan. This preserves raw fields for the documented largest real tree (776 focuses / 40,790 lines) while bounding the 8,000 nested-block case. Exhausting the budget rejects the current parse instead of returning a partial model, so no raw fields are silently dropped. Poll an optional event/callback throughout both passes; the batch loader drops a cancelled file instead of returning partial model data | fixed in issue #159; the reader in the last row of this table has no repeated scans left, so the budget is gone | a test with 8,000 nested blocks, closed or not, asserts that the file is refused; no timing assertion |
| Validation read and parsed the localisation file on Tk before dispatch; a shallow focus mapping also shared mutable focuses and discarded the position index | `hoi4_content_maker.py` (`_run_validation`), `focus_tree/validate.py` | Capture the localisation path and validator-only detached focus records on Tk; read the file and validate against the snapshot in the worker, retaining collision buckets from the position index | fixed in issue #161 | Python 3.14, 41 interleaved pairs against `origin/main` at `f3a6ce1`, warm 20k-key localisation file, no sprites: pre-dispatch medians at 800 / 8,000 / 20,000 focuses were 9.85 / 10.24 / 11.23ms -> 0.48 / 4.81 / 11.84ms. With no localisation file, 20k focuses cost 1.02ms -> 11.61ms median (p95 1.12ms -> 20.55ms, max 1.16ms -> 22.02ms). With 64k sprites and localisation, 20k-focus median / p95 / max were 12.78 / 13.68 / 15.22ms -> 13.49 / 24.36 / 27.37ms. The detached copy avoids live-data races but can add Tk time, especially without localisation; this is not an unconditional speedup |
| A plain focus click always ran `_autosave` → `touch()` → full `rebuild_indexes()` (and a revision-driven `SceneIndex` rebuild), then `_build_focus_code` rebuilt a throwaway name→Focus map with `build_focus_name_lookup`, so selecting one focus at Load All Trees scale paid several O(F+E)/O(F) passes even when the form was untouched | `hoi4_content_maker.py` (`_autosave`, `_apply`, `_read_sidebar_values`, `_build_focus_code`), `models/document.py` (`by_name`), `models/sidebar_form.py`, `editor/autosave_writer.py` | `_autosave` snapshots the form via `_read_sidebar_values`, no-ops when `sidebar_values_match_focus` says nothing changed, and only `touch()`es on a real name change (x/y stays on incremental `move()`). Other sidebar edits advance `content_revision` without rebuilding geometry indexes; dirty checks and recovery dedup use that revision while `SceneIndex` remains keyed to geometry. Empty name refuses to write; parse errors go through `_log_error` instead of a bare `except: pass`. Code-tab render takes `focuses.by_name` (O(1) over `first_by_name`) instead of scanning every focus | fixed in issue #25; sidebar-only autosave fix in issue #331 | synthetic 8,000-focus document (Python 3.14): matched-form path calls rebuild 0 times; 1,000 dirty-checks beat one `rebuild_indexes`; 10,000 `by_name.get` beat 10 `build_focus_name_lookup` builds (`tests/test_sidebar_form.py`). Real-mod display session still open |
| Five leftovers in the render loop still did whole-document work per frame after phase 8's culling: `SceneIndex.ensure` re-derived `signature()` on every SCENE frame, `_grow_canvas_to_focuses` walked every focus, the grid was generated across the whole canvas extent and deleted/recreated per zoom notch, `_draw_lines` re-hid the entire surplus line pool every frame, and `_get_tree_badge` did an O(extra trees) scan per visible focus per frame | `ui/scene_index.py` (`ensure`), `ui/canvas.py` (`_grow_canvas_to_focuses`, `_draw_grid`, `_draw_lines`, `_draw_canvas_legend`, `_draw_minimap_content`), `hoi4_content_maker.py` (`_get_tree_badge`) | `ensure` trusts `FocusDocument.revision` (`signature()` is now the `HOI4CM_SCENE_INDEX_VALIDATE` debug path); canvas growth offers up a revision-cached focus bbox instead of every position; the grid clips to the viewport plus a screen of margin and pools its line items; `_draw_lines` and the minimap pools track a used high-water mark and only hide newly freed slots; badges come from a `ui/tree_badges.py` table rebuilt when `_extra_trees` changes; the legend draws only the rows that fit on screen | fixed in issue #26 | synthetic 5,000-focus / 200-tree / 3,200-edge tree, 1600x900 viewport (Python 3.14): SCENE frame 34.2ms -> 22.1ms, idle VIEW frame 28.6ms -> 22.8ms, `_draw_lines` after a wide zoom-out 15.4ms -> 8.1ms, `_grow_canvas_to_focuses` 1.6ms -> 0.0ms, `_get_tree_badge` x200 0.79ms -> 0.03ms, legend 4.4ms -> 2.2ms. Grid regeneration becomes independent of canvas extent: at +-1000 cells 18.0ms -> 0.5ms. See the render-loop note below |
| After Load All, seven leftover O(F) walks still ran on common actions: code-tab restore, drag-start occupancy, RMB occupancy, per-tree export lookup copies, the prereq Listbox, universal GFX `query()` with no `under`, and single extra-tree parse on the Tk thread | `hoi4_content_maker.py` (`_apply_focus_code`, `_pick_prereq`, `_load_extra_tree`), `ui/canvas.py` (`_foc_pr`, `_rmb`), `focus_tree/export_plan.py`, `ui/gfx_browser.py`, `mod/graphics_catalog.py` (`directory_paths`) | Code-tab restore calls `_redraw_now` (visible set). Drag start and RMB use `occupied_positions` / `position_free`. Export plans share one lookup mapping. Prereq picker reuses `VirtualFocusList`. GFX folder list comes from catalog directory records. `_load_extra_tree` uses the same `run_bg` shape as `_import_txt` | fixed in issue #118 | not yet measured, needs a display session against the real mod |
| Visible full focus bundles were probed item-by-item, and unchanged line frames still updated pooled items | `ui/canvas.py` (`_render_frame`, `_draw_focus`, `_draw_lines`) | Validate one sentinel canvas item per frame and skip line redraw work when zoom, offset, scene revision and viewport are unchanged | fixed in issue #157 | Same workload (4,000 focuses, 663 visible, 680 visible edges / 1,360 line items, 1600x900, zoom 0.45, 21 no-op frames): origin/main 9,283 `cv.type` calls/frame, 12.970 ms median; branch 1 call/frame, 1.578 ms median |
| Coordinate rulers rebuilt roughly 61 canvas objects on every pan motion, and the canvas legend deleted/recreated its visible row per redraw | `ui/canvas.py` (`_draw_coord_labels`, `_draw_canvas_legend`) | Pool ruler rectangle/text/marker items and legend text rows; hide surplus, recover stale ids after `cv.delete("all")`, and key unchanged views/legend rows to skip canvas updates | fixed in issue #163 | Tk on Linux, 1600x900, 100 extra trees; isolated `_pan_mv` (bounds drawing stubbed), 750 motions: median 3.0826ms → 0.0995ms each (20,840 rectangles / 21,590 texts / 1,500 lines created, 750 deletes → zero creates/deletes); 750 unchanged legend renders: 1.8978ms → 0.0132ms each (47,250 text creates / 750 deletes → zero canvas mutations) |
| Every render-path entry re-probed for canvas-state presence: `_canvas_runtime()` (a `hasattr` chain per frame) ran at the top of `_redraw`, `_do_redraw`, `_redraw_now`, `_render_frame`, `_draw_lines`, `_draw_focus`, `_do_draw_lines_throttled` and `_draw_minimap`, and the grid, line, coordinate-label, legend and minimap pools were re-checked with `hasattr`/`getattr`-default guards on every use | `ui/canvas.py` (`_canvas_runtime` and the pool guards) | Canvas-owned state is typed and created exactly once by `_init_canvas_state` (production call: `_bind_canvas`; `AppFake` calls the same initializer), so render paths read attributes directly; genuinely optional handles (`_mm_canvas`) are typed as optional (`None` until first use) and checked with plain `None` comparisons rather than `hasattr`/`getattr` probing, and Tk-content staleness still goes through the sentinel probe | fixed in issue #167 | interleaved same-workload A/B (10-focus synthetic, Tk on Linux, 30 render/reclaim cycles per run, 3 runs per arm, `scripts/bench_canvas_callbacks.py` workload): median-of-medians 8.32ms → 8.26ms (no-cleanup arm), 8.39ms → 8.39ms (cleanup arm) — parity within run-to-run noise; registered Tcl-callback increase 0 in both arms |
| `FocusDocument.add`, `extend`, `delete_many`, `link_*`/`unlink_*` and `set_tree(s)` each rebuilt all seven indexes (O(F+E)), and `delete_many` also rewrote every survivor's prereqs and mutex. Add Focus ran `validate_indexes(rebuild=True)` and then `add()`, so three full passes ran before a pixel moved | `models/document.py`, `hoi4_content_maker.py` (`_add_focus`) | These methods patch the indexes in place, as `move()` does. `delete_many` cleans references by reading `reverse_prerequisites`/`reverse_mutex` instead of scanning survivors. `_add_focus` no longer repairs indexes first. `touch()` and `load()` still rebuild in full. See the index maintenance note below | fixed in issue #160 | 20,000 focuses / 19,999 edges (Python 3.14.4, Linux, interleaved A/B in one process, median of 31 runs): `add()` + `delete_many()` round trip 42.2ms -> 0.015ms, Add Focus path (repair + `add()`) 44.9ms -> 0.007ms, `delete_many(clean_references=True)` of one focus with a child 24.5ms -> 0.006ms, `link_prerequisite` 17.9ms -> 0.002ms, `extend` of 100 focuses 23.2ms -> 0.12ms. Unchanged by design: `touch()` 18.4ms -> 18.0ms, `extend` of 20,000 into an empty document 20.5ms -> 20.1ms. Document level only; Tk end to end not measured |
| Reading every tree took 8 s in a worker thread that competes with Tk for the GIL. A file was tokenized once for the fields and read again for each part that is kept as written: every brace, string and comment of a focus passed through a Python loop up to three times. A budget on those scans refused a file with more than 4,096 focuses and kept blocks | `focus_tree/parse.py`, `script/syntax.py` (`comment_spans`, `mask_spans`, `mask_strings`), `focus_tree/constants.py` | Find each block once in a copy of the text without comments and strings, and tokenize only what is not kept as written. See the focus tree reader note below | fixed | Millennium Dawn, 115 files with 26,408 focuses (Python 3.14, three alternating runs): `batch_load_trees` 7.7 to 8.9 s -> 1.9 to 2.4 s, of which parsing 6.7 to 7.6 s -> 1.2 to 1.5 s. The 12 largest files, best of three in one process: 2,375ms -> 413ms. Synthetic 776-focus tree: 20.5ms -> 7.5ms |
| **Save to Mod** in the Event Maker and the Decision Maker froze the window for 1.7 to 2.8 s. A save matched every line of every localisation file up to three times, read the events file it had just written, and parsed every decision of the files it updated | `wizards/_texts.py` (`save_texts`), `mod/localisation.py` (`find_loc_definitions`, `LocFinder`), `script/loc_lines.py` (`first_words`, `LOC_VALUE_RE`), `script/merge.py`, `wizards/event/records.py` (`tie_event`), `wizards/decision/records.py` (`DecisionFiles`) | Look for the keys of a save in one pass, and match the lines of a file only when one of them starts with the first word of a key. Take the script of a saved event from the save. Compare decisions with how the wizard rendered them when it read the file, and don't read them again | fixed | Millennium Dawn, Python 3.14. In the app with everything of Ukraine imported, before -> after: events 1.67 to 1.84 s -> 0.26 to 0.36 s, decisions 2.55 to 2.80 s -> 0.20 to 0.38 s. Headless, 54 saves of 18 events files 1,417ms -> 126ms each and 39 saves of 13 decisions files 1,551ms -> 141ms each, with the same 851 files afterwards. Three alternating runs: texts of a spirit or dynamic modifier 586 to 637ms -> 93 to 99ms, texts for an import 1,445 to 1,506ms -> 554 to 561ms, `LocFinder` for the 7,578 keys of Ukraine's tree 1,337 to 1,419ms -> 216 to 232ms and for one missing key 40 to 48ms -> 94 to 98ms, which runs off the Tk thread |

Which focuses `_render_frame` draws depends on the viewport. It asks
`_visible_rect()` for the world-coordinate view rect plus a card margin. With
a rect, the focus IDs come from `SceneIndex.query_focus_ids(vis_rect)`, which
walks the grid cells (8 world units on a side) that overlap the rect and
filters by position. `_draw_lines` queries edges the same way. The draw loop
therefore visits the focuses near the view, not every loaded focus. The
query cost follows the number of cells the rect covers and the focuses in
them, so it grows at low zoom. It does not follow the loaded count, and no
latency or memory figure is claimed for it here. `_reclaim_focus_bundles`
then deletes the bundle (canvas items, Tcl callbacks and image pin) of every
focus that left the visible set, so a focus outside the current view has no
focus items, whether it was never drawn or panned away. For a focus that
stays visible, `_draw_focus` returns early when its `bundle.draw_key` equals
the freshly computed `state_key`.

Two cases still touch the whole document:

- A document change bumps `FocusDocument.revision`, and the next
  `SceneIndex.ensure` pays one full O(F+E) `rebuild`.
- Before the canvas is mapped, `_visible_rect()` returns `None` (width or
  height of 1 or less). That frame draws `list(self.focuses)` and
  `_draw_lines` uses `all_edges()`, so nothing is culled. Frames after the
  canvas has a real size cull normally.

Item count is what bounds canvas size. A full card (zoom at or above
`_FOCUS_LOD_ZOOM`, 0.4) is 14 items: nine rectangles, four text items and one
image. Below 0.4, `_draw_focus` builds a compact bundle of three rectangles
(shadow, box and center dot) instead. Each visible edge adds two pooled
items in `_draw_lines`, a line and an arrow. The focus items on screen are
therefore 14 or 3 times the number of visible focuses, depending on zoom. A
zoom that crosses 0.4 deletes and recreates every visible bundle, because
`_draw_focus` drops a bundle whose `lod` differs from the current one.

Fit-all does not put every focus in view. `_fit_all` clamps the zoom to 0.3
through 2.0, so a document that does not fit the viewport at 0.3 is still
culled. The `0` key calls it for every loaded focus. Load All Trees calls
`_fit_all(tree_idx=0)`, which fits the main tree only, so the fit does not
defeat culling (#113). When a view does cover the whole document (any zoom
whose viewport spans it, down to the wheel's floor of 0.10), the visible
count equals the loaded count. The item count is then 14 or 3 per loaded
focus, by zoom, plus two per edge. That case has not been measured.

Historical, before phase 8: every loaded focus had a full 14-item card
whether or not it was on screen. That is about 10.9k items for the largest
real tree (776 focuses) and about 329k when loading all trees (23,524
focuses). Those figures are the focus count times 14, not timings, and they
were not re-measured against the current code.

Minimap dots/edges are pooled the same way `_draw_lines`' line pool already
was (reuse + hide-surplus instead of delete-and-recreate every call), and
above 2,000 focuses the minimap buckets to one dot per occupied pixel cell
and skips prereq lines, since individual dots/edges aren't legible at that
density anyway. Each minimap axis uses its requested size until Tk reports
realized geometry; the first draw does not run a nested event loop.

### Drag-snap step

Dragging one focus is the interactive hot path: `_foc_mv` calls
`FocusDocument.move()` on every grid cell crossed, and the throttled line
redraw (`_do_draw_lines_throttled`, ~60fps) has to reflect the new position.
Both used to be O(F+E): `move()` did a full index rebuild, and the redraw did
a full `SceneIndex.rebuild`. Two changes make the update cost independent of
the whole tree size: `move()` only x/y touches `occupied_positions`, so it
patches that one index instead of rebuilding all eight; and
`SceneIndex.update_focus` moves just the dragged focus between cells and
re-rasterizes only its incident edges. `move()` also adjusts the stored
offsets of the focuses placed relative to the moved one, which it finds in
`anchored`. The resulting work is O(1 + focus degree), not O(F+E).

### Index maintenance

`FocusDocument` keeps eight derived indexes (`names`, `first_by_name`,
`last_by_name`, `tree_membership`, `occupied_positions`,
`reverse_prerequisites`, `reverse_mutex`, and `anchored`: for each name, the
focuses that have it as their `relative_position_id`). Issue #160 moved `add`,
`extend`, `delete_many`, `link_*`, `unlink_*` and `set_tree(s)` from a full
rebuild to in-place patches, so each costs O(the focus and its links), not
O(F+E).

- The patched indexes equal a full build exactly: no empty sets or tuples are
  left behind, `names` tuples keep `_focuses` insertion order, and
  `add(..., replace=True)` keeps the replaced focus's slot.
  `tests/test_document.py` checks this after every step of a seeded random
  sequence of mixed operations.
- `delete_many(clean_references=True)` rewrites only the survivors that
  `reverse_prerequisites`/`reverse_mutex`/`anchored` name. That needs fresh
  reverse indexes. The delete actions already read them to choose the undo
  snapshot. One difference from the old scan: an empty prerequisite group on
  a survivor that never named a deleted id is no longer dropped as a side
  effect.
- Full builds remain for `touch()`, `load()`, `clear()`, an `extend` or
  `delete_many` batch at least as large as the rest of the document (one
  build costs less than that many patches), and replacing a focus under a new
  name (its place in the new name's tuple follows dict order). An `extend`
  that renames any replaced focus takes one build for the whole batch, so
  undoing a bulk rename does not rebuild per focus.
- Sparse undo and redo reuse the cached focus ID set when a replacement batch
  does not add any IDs. Inserting a focus still invalidates the cache.
- `validate_indexes(rebuild=True)` is a repair tool, not a step on any hot
  path. Direct edits to a focus's name, tree, prerequisites, mutex or
  `relative_position_id` still need `touch()` (position goes through
  `move()`). After a rename, `touch()` uses the old indexes to give the new
  name to the focuses placed relative to it. Call `move()` before the rename:
  under the new name it would also shift focuses that wait for that name.
  Patches tolerate a stale entry without raising, but they do not repair it.

### Render-loop bookkeeping

Phase 8 stopped the render loop *drawing* offscreen focuses. Issue #26
stopped the surrounding bookkeeping scaling with the document instead of
with the viewport. Five rules now hold on the frame path:

- **The document revision is the change signal.** `SceneIndex.ensure`
  compares the document object (by identity, not `id()`) and its
  `FocusDocument.revision`, since two documents can share a revision number.
  Re-deriving `signature()` allocated a nested tuple per focus per frame to
  confirm that nothing had changed, which is the common case. Trusting the
  revision is
  only sound because every mutation path bumps it — a `FocusDocument`
  method, or an explicit `touch()` after a direct field edit. A new path
  that skips both leaves the canvas showing stale geometry, so
  `HOI4CM_SCENE_INDEX_VALIDATE=1` restores the per-frame cross-check for
  when a canvas desync needs chasing.
- **Whole-document scans get keyed on that revision too.** Growing the
  canvas bounds to fit every focus is really "grow to fit the focus bounding
  box" — bounds only grow, and each axis grows independently — so
  `_focus_bounds` computes the bbox once per document and revision and
  `_grow_canvas_to_focuses` offers up its two corners.
- **The grid is a viewport, not a document.** Generation is clipped to the
  visible rect plus `_GRID_MARGIN_SCREENS` screens on each side, and the
  lines are pooled. The margin is what a pan (a pure `cv.move`, no
  regeneration until release) slides into. This is what makes the cost
  independent of canvas extent; the pool is what keeps a wheel notch, which
  regenerates synchronously, from deleting and recreating every line.
- **Pooled item lists track a used mark, not just a length.** `self._lines`,
  `_mm_line_pool` and `_mm_dot_pool` all grow to their high-water count — one
  zoomed-out frame on a big tree can leave tens of thousands of items — and
  hiding "everything past what this frame used" then costs a Tk call per
  surplus item per frame, forever, for items that are already hidden. Each
  pool now hides only the slots freed since the previous frame. Every user
  of these pools clamps against the pool length, because clearing a pool
  after a `cv.delete("all")` legitimately shrinks it.
- **Per-tree derivations are tables, not scans.** A focus's badge and colour
  used to be derived by counting the same-typed trees ahead of it, once per
  visible focus per frame plus once per minimap dot and legend row.
  `ui/tree_badges.py` builds the whole table in one pass;
  `_get_tree_badge` rebuilds it when the number of extra trees changes and every
  structural mutation site calls `_invalidate_tree_badges()`. The legend
  additionally draws only the rows that fit in the canvas height — with
  hundreds of trees loaded, the rest were laid out above the top edge.

A wheel notch at moderate zoom remains the notable churn in the same loop:
`_reclaim_focus_bundles` plus `_draw_focus` changes the visible set and every
surviving focus's `draw_key`, so bundles churn (14 canvas items at full
detail, or 3 below `_FOCUS_LOD_ZOOM`, created and deleted per focus crossing
the edge) and every visible card recomputes. The
coordinate ruler and legend are now pooled and unchanged keys skip their Tk
updates. Ruler pool growth restores retained axis text above its new chip;
visible CFP marker recreation invalidates legend stacking so the unchanged-row
pass raises the legend once. Frames without recreated markers keep the legend's
zero-mutation fast path. All these costs remain viewport-bounded rather than
document-bounded, so they do not grow with a Load All Trees session.

### Script scanner rewrite

The scanners in `script/syntax.py` are the hottest correctness-sensitive
code in the repo: a cold "Load All Trees" runs them over 1.05M lines, and
per the GIL note below that cost cannot be parallelized away. They are now
compiled regex alternations rather than per-character loops. The shape that
makes this work is that **every alternative consumes its whole construct**
— `"[^"]*"?` swallows a complete string, `#[^\n]*` a complete comment — so
`finditer`/`findall` skip over strings and comments on their own instead of
the loop repositioning an index by hand.

Three details are load-bearing and easy to break:

- **The closing quote is optional, and there are no escapes.** Paradox
  script treats a backslash as a literal, so `icon = "gfx\interface\"`
  closes at that final quote. `"[^"]*"?` reproduces that; anything with
  `\\.` in it does not.
- **`tokenize` captures everything except comments.** Comments are the one
  alternative left outside the capture group, so `findall` reports them as
  `""` and no real token can be empty — which is what lets the whole scan
  be a single C-level `findall` with a comprehension over the result,
  rather than a Python loop over match objects. That was worth roughly a
  further 40% on `tokenize` over the `finditer` form.
- **`strip_comments` normalizes line endings before it strips, not after.**
  `str.splitlines` also breaks on `\v`, `\f`, `\x1c`-`\x1e`, `\x85`, `\u2028`
  and `\u2029`, and drops a trailing break. Doing the substitution second
  keeps a comment-only line as an empty line instead of deleting it, which
  the raw-block dedenting in `focus_tree/parse.py` is written against.

`find_blocks`/`extract_named_block` keep a `search`-from-position loop
because they have to skip a matched block's whole body; the old
identifier-boundary guard (`source[name_start - 1].isalnum()`) is now a
`(?<!\w)` lookbehind, and `_raw_start` reproduces the leading-whitespace
that the old `\s*`-prefixed match pulled into each block's raw text.

The rewrite was validated by differential fuzzing against the pre-rewrite
implementations — 200k randomized inputs across all five scanners and 40k
whole-file `parse_focus_tree` runs, all byte-identical.
`tests/fixtures/focus_trees/scanner_edge_cases.txt`
and its golden are the committed residue of that: the golden was generated
with the *old* parser, so the fixture test asserts the rewrite changed
nothing.

### Focus tree reader

Two thirds of a focus tree file are rewards, conditions and other blocks that
the app keeps as written. `parse_focus_tree` finds where those are and
tokenizes only the rest. It holds three texts of the same length, so a position
fits all of them (`_Script` in `focus_tree/parse.py`):

- `raw`, the file as it is. Kept blocks are cut from here, so their comments
  stay (issue #372).
- `code`, with spaces for the comments. The tokenizer gets this one.
- `structure`, with the strings blanked as well. Every brace in it opens or
  closes a block and no key in it is part of a text, so blocks are found here
  with `str.find("}")` and `str.count("{")` instead of a look at every token.

What to know before you change it:

- **Put a literal at the start of a pattern.** `re` skips to a literal many
  times faster than it tries a condition at every character. That is why the
  patterns look back behind the key, as in `focus(?<!\wfocus)`, and not ahead
  of it, as in `(?<!\w)focus`.
- **A `focus` block is not always a focus.** Effects such as
  `reduce_focus_completion_cost` take a list of them. `_focus_blocks` leaves
  out everything inside another focus.
- **A missing brace must stay the problem of its own focus.** A block ends at
  the latest where the next focus with an ID starts, or the `focus_tree`.
- **Visit each character a fixed number of times.** Nothing limits the size of
  a file. A search that starts again for every block or comment has to
  remember where it was, as `_comment_targets` does.
- **Comment-only blocks** measure their indentation in `raw`, because nothing of
  them is left in `code`.

To check a change, compare all fields and all built `Focus` objects of every
file in Millennium Dawn with the ones the old code returns, and then again after
random edits to those files. The rewrite gave the same result for all 115 files.

### Sidebar refresh signatures

The four sidebar sections skip their rebuild when the signature of what they
last rendered still matches. Those signatures are keyed on the focus's own
`id` plus every value the section draws, never on `id()` of the focus or of
an effect dict. CPython hands a freed object's address straight back to the
next object of that size, so an identity-keyed signature aliases across a
tree reload: focus B lands on freed focus A's address, matches A's stale
signature, and the section keeps A's widgets. That is not cosmetic, since
`_save_offsets_to_focus` reads the offset widgets back into
`self.selected.offsets` and would write A's unsaved edit into B.

Keying on rendered values instead makes the skip safe by construction: two
signatures can only match when a rebuild would draw the same thing. Effect
field values go in as `repr`, so the signature holds no reference to the live
dicts that a live edit mutates in place. Nothing is lost by including values,
because no live-edit path calls a refresh: `_live_eff_field`,
`_live_eff_text` and the raw-block `<KeyRelease>` handler write straight into
the effect dict and leave the widgets alone.

"What the section renders" is the whole rule, and it reaches past the
selected focus. Prerequisite and mutex rows show the *target* focus's name
resolved through `self.focuses` (`_ref_name`), so those signatures hold the
resolved names, not the raw ids. Keying them on ids would leave a row stuck
on `?some_id` after a load supplies the focus it points at, since the id
never changed. Anything new added to a section has to go into its signature
too, or the section silently stops updating for it.

## GIL guidance

Threads in this codebase buy UI responsiveness and I/O overlap, not
parse concurrency. `read_file` releases the GIL during actual disk access
(`hoi4cm/core/paths.py`), so `_scan_files_cached`'s thread pool
(`min(8, cpu_count, len(paths))` workers) genuinely speeds up a cold scan.
Since phase 6, that pool runs each cache-miss file's read *and* extract
together, not read-all-then-extract-all: while one file is blocked on disk
I/O with the GIL released, another file's extraction can run. That's an
overlap win between files, not parse concurrency within one file. Parsing
itself is still pure Python (tokenizing, building `ParsedFocusTree`,
walking dict trees) and does not release the GIL, so N threads all doing
extraction at once still serializes on the GIL; the win is entirely from
interleaving with I/O waits. The phase 5 fix for import-blocking-the-UI
(`ui/tasks.py`'s `run_bg`) moves work off the Tk thread for responsiveness,
not to parallelize the parse itself: `_load_all_trees`' batch loader parses
and builds each file's focuses sequentially on one worker thread, not
fanned out across the pool, since later files' cross-tree relative
positions/prerequisites need to resolve against earlier files' newly-built
focuses, and parallelizing pure-Python parsing wouldn't help anyway per the
GIL point above.

Multiprocessing was considered and rejected when mod state lived in `MOD`.
Issue #182 separates scan data from configuration and Tk images, but does
not add multiprocessing or claim a performance improvement. Cross-process
serialization and PyInstaller-frozen worker startup remain unmeasured; the
existing thread model stays in place.

### Cross-step scan parallelism: considered and skipped

Phase 5 also asked whether the mod scan's steps (per-domain extraction,
GFX indexing, cache read/write) could overlap across steps, not just within
a step's file loop. Decided against it, for now:

- `ScanCache` opens its SQLite connection inside `scan()` and that
  connection is thread-affine; handing it to more than one worker thread
  would need its own lock or a connection-per-thread scheme.
- The extract functions are pure Python and GIL-bound (same reasoning as
  above), so running two of them concurrently on separate threads doesn't
  buy real parallelism, only interleaving.
- Read/extract overlap *within* a step already exists (phase 6): the
  cache-miss read and its extraction are submitted together per file, so
  I/O waits on one file already overlap another file's extraction.
- The dominant cold-scan cost was fixed algorithmically in phase 6 (the
  unified GFX walk and the read+extract pairing above), not by adding more
  concurrency.

If this is ever revisited, the right shape is a single `ScanCache`
connection serialized behind a lock, not one connection per thread: the
cache is small and fast enough that lock contention wouldn't be the
bottleneck, and it avoids SQLite's own cross-connection consistency
concerns on a single file.

## Cache inventory

| Cache | Scope | Keyed by | Eviction |
|---|---|---|---|
| `WorkspaceCache` graphics snapshot (SQLite, `~/.hoi4cm/scan_cache/<hash>.db`) | relative graphics inventory, sprite declarations, and configured focus/idea views | root identity, graphics path fingerprint, directory `mtime_ns`/`ctime_ns`, `.gfx` file stamps, and image stamps | one snapshot per graphics path configuration; detected stale rows rebuild. A warm load restats the known images, so an in-place image overwrite (same filename) is caught without an explicit refresh. Validation returns on the first stale directory, `.gfx`, or image stamp, so a miss does not finish the warm-cache stat pass before rescanning |
| `ScanCache` (same SQLite database) | per-file scan contribution, per domain | `(mtime, size)` | none, though `prune()` drops rows for paths no longer in the mod (no size/age cap) |
| Canvas `ImageBroker` | one application session | normalized path, file stamp, transform, and catalog generation for zero-stamp assets | bounded LRU; visible renderer bundles own bounded pins and offscreen bundles release them |
| Browser `ImageBroker` | one browser dialog | normalized path, file stamp, transform, and catalog generation for zero-stamp assets | bounded LRU; the virtual thumbnail grid pins only visible rows plus overscan |
| Sidebar section signatures (`_offsets_sig`, `_prereqs_sig`, `_mutex_sig`, `_effects_sig`) | one `App` instance | focus `id` plus every value the section renders | replaced on each rebuild |

Warm graphics loads stat known directories, `.gfx` files, and the known image
paths. They do not recursively enumerate directories or reparse `.gfx` files.
Statting the known images is what catches an in-place overwrite (the directory
mtime doesn't move when a file's content changes), and it's far cheaper than a
full rescan. `ScanCache.prune`'s stale-path removal remains its only eviction.
Before opening SQLite, `ScanCache` restricts its directory to mode `0700` on
POSIX or a protected current-user-only DACL on Windows. The Windows ACE inherits
to new files and replaces inherited access on existing cache files; explicit
child-file grants are not changed. Permission failures disable this optional
cache before SQLite opens it. Windows tests inspect actual directory and
database DACLs rather than `stat` mode bits.
The image brokers bound decoded Tk images and visible pins independently.

Wizard writes are not re-stored per file: `note_written`/`note_deleted` patch
the in-memory snapshot (dicts keyed by `PathReference`) and mark it dirty; the
SQLite store runs at the next refresh or at shutdown (`flush_cache`), so a
wizard save that writes an image plus a `.gfx` entry pays nothing per file and
the decoded-image LRU is evicted per changed sprite name, not wholesale.

A write that changes a directory's stamp lists that one directory before the
patched snapshot adopts the new stamp (#453). If the listing holds an image,
subdirectory or interface `.gfx` the snapshot does not know, the old stamp is
kept, so the next warm load sees the mismatch and rescans instead of hiding a
file added outside the app. A directory the scan never saw follows the same
rule, with a blank stamp in place of the old one. An in-place overwrite leaves
the stamp unchanged and lists nothing. Adding one image to a 10,000-file
directory took about 20 ms before and 40 ms after (median of 30 writes, three
interleaved runs).

### Sprite rewrite invalidation (#394)

A visible full-detail card kept its old pixels after an in-app overwrite or
sprite remap, because `_draw_focus` returns on an unchanged state key before it
reaches the image broker. The fix runs at write time, not per frame, and adds
nothing to the state key or the per-frame path.

`App.note_mod_file_written` hands the changed sprite names from
`ModIndex.note_file_written` to `CanvasMixin._invalidate_canvas_sprites`. It
clears `draw_key` on the visible full-detail bundles that use those names and
schedules one `VIEW` redraw, which coalesces across the writes of one wizard
save. It also calls `ImageBroker.evict_paths` for the resolved paths, so an
overwrite that leaves the file stamp unchanged cannot be served from the cache.
A write that changes no sprite name (a focus or localisation export) clears
nothing and requests no redraw. Unrelated cards keep their `draw_key` and their
warm images.

Every catalog write bumps the generation, so the broker discards older
completions even for unrelated cards. Through `on_dropped`, `drain` reports
still-interested owners on the Tk thread. The canvas clears those cards'
`draw_key` and schedules a coalesced `VIEW` frame to request current sprite
data (#416). Released or replaced requests do not trigger retries, and delivered
images stay unchanged. No per-frame lookup or state-key field is added.

### Validation deduplication (#383)

Background validation now keys dispatches on current document content and the
external validation inputs, rather than treating every scene redraw as a change.
It retains detached snapshots, bounds work to one running pass, and checks the
inputs again on completion. A changed input gets one coalesced follow-up. A
one-second metadata poll detects localisation-file changes without reading file
contents on Tk. Explicit Refresh still forces a pass.

Controlled same-workload comparison on Linux, Python 3.14.4, baseline `0d7ef48`:
20,000 focuses, 64,000 sprite entries, a warm 20,000-key localisation file, and 11
sequential unchanged validation requests. Each scheduled callback was executed
immediately and its worker completed before the next request. No GUI, coverage,
or concurrent validators ran. This isolates dispatch/copy cost, not actual Tk
timer gaps or presented-frame latency.

| Metric | Baseline | Patched |
| --- | ---: | ---: |
| Full snapshot / localisation read / validation passes | 11 | 1 |
| Median pre-dispatch request time, including copies | 9.497 ms | 0.0015 ms |
| First request, which still copies a snapshot | 12.936 ms | 10.379 ms |
| Median worker time per executed pass | 78.492 ms (11 passes) | 68.306 ms (1 pass) |

The reduced work count is the optimization. Snapshot construction is unchanged,
and the single patched worker sample does not establish a throughput improvement.
Regression tests cover content-only edits, replacement documents at equal
revisions, catalog changes, localisation file creation/replacement/deletion,
language changes, coalesced in-flight requests, stale completions, explicit
refresh, failure recovery, and shutdown. The existing detached-snapshot and
sprite-copy tests remain in place at the extracted worker seam.

### Existing-image overwrites (#384)

`GraphicsCatalog.note_written` retains the path query index when the image's
`PathReference` is already indexed. It still replaces the image record, updates
its stamp and dependent sprite maps, advances the catalog generation, and marks
the persistent snapshot dirty. New paths and deletions still rebuild the path
index. Queries read current stamps from the image records, not from the retained
path tuples.

Same-workload comparison on Linux, Python 3.14.4, baseline `0d7ef48`:
64,000 five-byte `.dds` files under `gfx/interface/goals`, one initial refresh,
then 11 same-path overwrites, 11 additions, and deletion of those 11 additions.
Each write used different revision text. Only the notification was timed; file
writes, fixture setup, and the initial refresh were excluded. Filesystem caches
were not flushed. No coverage, GUI, or concurrent validators ran during timing.

| Operation | Baseline median ms | Patched median ms | Path-index rebuilds before / after |
| --- | ---: | ---: | ---: |
| Existing-path overwrite | 60.245 | 0.060 | 11 / 0 |
| Addition | 55.396 | 52.353 | 11 / 11 |
| Deletion | 123.719 | 118.035 | 11 / 11 |

This is one synthetic notification comparison, not whole-save or presented-frame
latency. Additions and deletions are unchanged paths, not claimed improvements.
The regression forbids a rebuild for overwrites in both mod and external roots;
the seeded incremental test compares queries, stamps, and sprite maps with fresh
catalogs after writes and deletions.

### Callback lifetime follow-up (#322)

Focus bundles now release their registered Tcl callbacks on reclamation, LOD
changes, canvas reset, and undo or redo of the focus (`_undo` and `_redo` call
`_delete_focus_bundle` for each changed or removed id, #432). See [the reproducible callback benchmark](perf-322-callbacks.md).

Follow-up measured fixes and controls: [recovery serialization](perf-323-recovery.md),
[wheel coalescing](perf-324-wheel.md), [optional scene fingerprints](perf-325-scene.md),
[worker/GC investigation](perf-326-worker.md), [structured icon correctness](perf-327-icons.md),
and [changed recovery callbacks](perf-385-recovery.md).

### Project explorer snapshots

`project_index.py` precomputes case-folded display names, identifiers and paths.
The sidebar rebuilds this snapshot only when `FocusDocument.structure_revision` or
the project/tree metadata changes. That counter advances for every document change
except a pure `move()`, and for label edits through `mark_labels_changed()`, so a drag
or nudge does not rebuild the explorer even though it advances `revision`. The status
poll in `EditorChrome` checks the signature every 300 ms, so keying on `revision`
would have rebuilt every row on each tick of a drag. Search is debounced by 120 ms and
filters the existing snapshot; it does not walk mod directories or parse focus scripts
on a keystroke. Resource inventories are discovered off the Tk thread once per mod
root or explicit PROJECT refresh. Native Treeview rows avoid creating a Tk widget per
focus. Search temporarily opens matching ancestors and restores the pre-search
expansion state when cleared.

Measured on Python 3.14.4, Linux, Xvfb, one process, median of 7 runs, synthetic
focuses with unique names (the repo's `track_perf.py` harness is headless and does not
build Tk widgets, so this was timed with `perf_counter` around `ProjectSidebar.refresh()`):

| Focuses | Refresh after a pure move, before | Refresh after a pure move, after | Refresh after a structural change |
|---|---|---|---|
| 5,000 | 26.8 ms (single run) | 0.08 ms | 31.0 ms |
| 20,000 | 147.2 ms (single run) | 0.03 ms | 128.8 ms |

"Before" is one run of the same call on the previous signature, which rebuilt on every
revision change. A structural change (add, delete, rename, tree move) still rebuilds
every row; that cost is unchanged and happens once per edit, not once per tick.

The unopened focus-tree file catalog uses the same worker inventory and refresh
boundary. It reads each `.txt` under `common/national_focus` once to look for tree
declarations, which is the only content read, and parses no focus. Filtering does not
rescan files or parse every tree in the mod. Inventory
results carry a generation token so a stale refresh cannot replace a newer result.
